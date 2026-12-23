"""Shared group-cart operations with owner-bound order authorization."""
from datetime import timedelta
import hashlib
import secrets
import uuid

from commerce import (CommerceError, address_snapshot, canonical_hash,
                      persist_order_snapshot, profile_row, token_hash,
                      track_order, validate_items, utc_now)
from db import connect
from psycopg.types.json import Jsonb
from domain import eta_minutes

INVITE_HOURS = 48
INVITE_USES = 20
GROUP_PREVIEW_MINUTES = 10


def _digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _membership(conn, group_id, user_id, lock=False):
    suffix = ' FOR UPDATE' if lock else ''
    row = conn.execute(
        "SELECT m.role,g.* FROM order_group_members m JOIN order_groups g ON g.id=m.group_id "
        "WHERE m.group_id=%s AND m.user_id=%s AND m.left_at IS NULL" + suffix,
        (group_id, user_id)).fetchone()
    if not row:
        raise CommerceError('GROUP_ACCESS_DENIED', 403)
    return row


def _items(conn, group_id):
    return conn.execute(
        "SELECT i.user_id,i.dish_id,i.quantity,d.name AS dish_name,d.restaurant_id,d.price,d.prep_minutes, "
        "r.name AS restaurant_name,r.lat AS restaurant_lat,r.lng AS restaurant_lng, "
        "p.name AS member_name "
        "FROM order_group_items i JOIN dishes d ON d.id=i.dish_id "
        "JOIN restaurants r ON r.id=d.restaurant_id JOIN user_profiles p ON p.user_id=i.user_id "
        "WHERE i.group_id=%s "
        "ORDER BY i.user_id,i.dish_id", (group_id,)).fetchall()


def _checked_snapshot(conn, group, records, include_delivery=False):
    by_member = {}
    restaurant_ids = set()
    total = 0
    for record in records:
        by_member.setdefault(record['user_id'], {})[record['dish_id']] = record['quantity']
        restaurant_ids.add(record['restaurant_id'])
        total += int(record['price']) * record['quantity']
    if len(restaurant_ids) > 1:
        raise CommerceError('MULTIPLE_RESTAURANTS', 409)
    owner_profile = None
    for member_id in sorted(by_member, key=str):
        profile = profile_row(conn, member_id, True)
        if member_id == group['owner_id']:
            owner_profile = profile
        if profile['city'].casefold() != group['city'].casefold():
            raise CommerceError('GROUP_CITY_MISMATCH', 409)
        validate_items(conn, profile, by_member[member_id], None, True)
    if owner_profile is None:
        owner_profile = profile_row(conn, group['owner_id'], True)
    owner_address = address_snapshot(conn, owner_profile)
    location = (owner_address['lat'], owner_address['lng'])
    eta = max((eta_minutes(
        {'prep_minutes': row['prep_minutes']},
        {'id': row['restaurant_id'], 'name': row['restaurant_name'], 'city': group['city'],
         'lat': row['restaurant_lat'], 'lng': row['restaurant_lng']}, location)
        for row in records), default=0)
    limit = group['budget_rupees']
    if limit is not None and total > limit:
        raise CommerceError('BUDGET_EXCEEDED', 409)
    result = {
        'group_id': str(group['id']), 'revision': group['revision'],
        'items': [{
            'dish_id': row['dish_id'], 'quantity': row['quantity'],
            'dish_name': row['dish_name'],
            'unit_price_rupees': int(row['price']),
            'line_total_rupees': int(row['price']) * row['quantity'],
            'restaurant_id': row['restaurant_id'],
            'restaurant_name': row['restaurant_name'],
            'selected_by_name': row['member_name'] or 'Group member'
        } for row in records],
        'grand_total_rupees': total, 'budget_rupees': limit,
        'restaurant_id': next(iter(restaurant_ids), None),
        'estimated_delivery_minutes': eta,
        'checkout_available': False,
        'checkout_unavailable_reason': 'GROUP_CHECKOUT_TRANSACTION_NOT_INTEGRATED'
    }
    if include_delivery:
        result['delivery_address'] = owner_address
    return result


def _locked_group_state(conn, group_id, owner_id, include_delivery=False):
    group = _membership(conn, group_id, owner_id, True)
    if group['role'] != 'owner':
        raise CommerceError('GROUP_OWNER_REQUIRED', 403)
    if group['status'] != 'open':
        raise CommerceError('GROUP_NOT_OPEN', 409)
    records = _items(conn, group_id)
    if not records:
        raise CommerceError('EMPTY_CART', 409)
    member_ids = conn.execute(
        "SELECT user_id FROM order_group_members WHERE group_id=%s AND left_at IS NULL "
        "ORDER BY user_id FOR UPDATE", (group_id,)).fetchall()
    profile_revisions = {}
    for member in member_ids:
        user_id = member['user_id']
        profile = profile_row(conn, user_id, True)
        if profile['city'].casefold() != group['city'].casefold():
            raise CommerceError('GROUP_CITY_MISMATCH', 409)
        profile_revisions[str(user_id)] = profile['revision']
    snapshot = _checked_snapshot(conn, group, records, include_delivery)
    snapshot['profile_revisions'] = profile_revisions
    return group, snapshot


def preview_group_order(owner_id, group_id, clock=utc_now):
    now = clock()
    with connect() as conn:
        group, snapshot = _locked_group_state(conn, group_id, owner_id, include_delivery=True)
        revisions = snapshot.pop('profile_revisions')
        binding = {'snapshot': snapshot, 'profile_revisions': revisions,
                   'group_revision': group['revision']}
        confirmation = secrets.token_urlsafe(32)
        preview_id = uuid.uuid4()
        expires = now + timedelta(minutes=GROUP_PREVIEW_MINUTES)
        conn.execute(
            "INSERT INTO group_order_previews(id,group_id,owner_id,group_revision,profile_revisions,"
            "details_hash,confirmation_hash,snapshot,expires_at,created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (preview_id, group_id, owner_id, group['revision'],
             Jsonb(revisions), canonical_hash(binding),
             token_hash(confirmation), Jsonb(snapshot), expires, now))
        return {'confirmation_id': confirmation, 'operation_id': str(preview_id),
                'expires_at': expires.isoformat(),
                'high_value_confirmation_required': snapshot['grand_total_rupees'] > 2000,
                'preview': snapshot, 'checkout_available': True}


def _validated_group_preview(conn, preview, owner_id, now):
    if str(preview['owner_id']) != str(owner_id):
        raise CommerceError('CONFIRMATION_NOT_OWNED', 403)
    if preview['consumed_at'] is not None:
        raise CommerceError('CONFIRMATION_CONSUMED', 409)
    if preview['expires_at'] <= now:
        raise CommerceError('CONFIRMATION_EXPIRED', 409)
    group, current = _locked_group_state(conn, preview['group_id'], owner_id,
                                         include_delivery='delivery_address' in preview['snapshot'])
    if group['revision'] != preview['group_revision']:
        raise CommerceError('CART_CHANGED', 409)
    revisions = current.pop('profile_revisions')
    if revisions != preview['profile_revisions']:
        raise CommerceError('PROFILE_CHANGED', 409)
    binding = {'snapshot': current, 'profile_revisions': revisions,
               'group_revision': group['revision']}
    if canonical_hash(binding) != preview['details_hash']:
        raise CommerceError('ORDER_DETAILS_CHANGED', 409)
    return group, current


def acknowledge_group_high_value(owner_id, confirmation_id, acknowledged_total_rupees,
                                 clock=utc_now):
    now = clock()
    with connect() as conn:
        preview = conn.execute(
            "SELECT * FROM group_order_previews WHERE confirmation_hash=%s FOR UPDATE",
            (token_hash(confirmation_id),)).fetchone()
        if not preview:
            raise CommerceError('CONFIRMATION_REQUIRED', 409)
        _group, snapshot = _validated_group_preview(conn, preview, owner_id, now)
        total = snapshot['grand_total_rupees']
        if total <= 2000:
            raise CommerceError('HIGH_VALUE_NOT_REQUIRED', 409)
        if type(acknowledged_total_rupees) is not int or acknowledged_total_rupees != total:
            raise CommerceError('TOTAL_MISMATCH', 409)
        token = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO group_high_value_confirmations(token_hash,preview_id,owner_id,"
            "acknowledged_total_rupees,expires_at,created_at) VALUES (%s,%s,%s,%s,%s,%s)",
            (token_hash(token), preview['id'], owner_id, total, preview['expires_at'], now))
        return {'high_value_confirmation_id': token, 'acknowledged_total_rupees': total,
                'expires_at': preview['expires_at'].isoformat()}


def place_group_order(owner_id, confirmation_id, high_value_confirmation_id=None,
                      clock=utc_now):
    if not confirmation_id:
        raise CommerceError('CONFIRMATION_REQUIRED', 409)
    now = clock()
    with connect() as conn:
        preview = conn.execute(
            "SELECT * FROM group_order_previews WHERE confirmation_hash=%s FOR UPDATE",
            (token_hash(confirmation_id),)).fetchone()
        if not preview:
            raise CommerceError('CONFIRMATION_REQUIRED', 409)
        group, snapshot = _validated_group_preview(conn, preview, owner_id, now)
        high_hash = None
        if snapshot['grand_total_rupees'] > 2000:
            if not high_value_confirmation_id:
                raise CommerceError('HIGH_VALUE_CONFIRMATION_REQUIRED', 409)
            high_hash = token_hash(high_value_confirmation_id)
            high = conn.execute(
                "SELECT * FROM group_high_value_confirmations WHERE token_hash=%s FOR UPDATE",
                (high_hash,)).fetchone()
            if (not high or high['preview_id'] != preview['id'] or
                    str(high['owner_id']) != str(owner_id) or high['consumed_at'] is not None or
                    high['expires_at'] <= now or
                    high['acknowledged_total_rupees'] != snapshot['grand_total_rupees']):
                raise CommerceError('HIGH_VALUE_CONFIRMATION_REQUIRED', 409)
        consumed = conn.execute(
            "UPDATE group_order_previews SET consumed_at=%s WHERE id=%s AND consumed_at IS NULL RETURNING id",
            (now, preview['id'])).fetchone()
        if not consumed:
            raise CommerceError('CONFIRMATION_CONSUMED', 409)
        if high_hash:
            changed = conn.execute(
                "UPDATE group_high_value_confirmations SET consumed_at=%s "
                "WHERE token_hash=%s AND consumed_at IS NULL RETURNING token_hash",
                (now, high_hash)).fetchone()
            if not changed:
                raise CommerceError('HIGH_VALUE_CONFIRMATION_REQUIRED', 409)
        result = persist_order_snapshot(
            conn, owner_id, snapshot, now, group_id=group['id'],
            group_preview_id=preview['id'])
        if result['total_rupees'] != preview['snapshot']['grand_total_rupees']:
            raise CommerceError('ORDER_DETAILS_CHANGED', 409)
        return result


def group_order_by_operation(owner_id, operation_id, clock=utc_now):
    try:
        reference = uuid.UUID(str(operation_id))
    except (ValueError, TypeError, AttributeError):
        raise CommerceError('INVALID_OPERATION_REFERENCE', 400)
    with connect() as conn:
        row = conn.execute(
            'SELECT o.id FROM group_order_previews p JOIN orders o ON o.group_preview_id=p.id '
            'WHERE p.id=%s AND p.owner_id=%s AND o.user_id=%s',
            (reference, owner_id, owner_id)).fetchone()
    if not row:
        return {'status': 'NOT_PLACED', 'operation_id': str(reference), 'simulation': True}
    return track_order(owner_id, row['id'], clock)


def create_group(owner_id, budget_rupees=None):
    if budget_rupees is not None and (type(budget_rupees) is not int or not 0 <= budget_rupees <= 100000):
        raise CommerceError('INVALID_BUDGET', 400)
    group_id = uuid.uuid4()
    with connect() as conn:
        profile = profile_row(conn, owner_id, True)
        chosen_budget = profile['default_budget'] if budget_rupees is None else budget_rupees
        conn.execute(
            "INSERT INTO order_groups(id,owner_id,city,budget_rupees) VALUES (%s,%s,%s,%s)",
            (group_id, owner_id, profile['city'], chosen_budget))
        conn.execute(
            "INSERT INTO order_group_members(group_id,user_id,role) VALUES (%s,%s,'owner')",
            (group_id, owner_id))
        return {'group_id': str(group_id), 'owner_id': str(owner_id),
                'city': profile['city'], 'budget_rupees': chosen_budget, 'revision': 1}


def create_invitation(owner_id, group_id, clock=None):
    if clock is None:
        from commerce import utc_now
        clock = utc_now
    token = secrets.token_urlsafe(32)
    with connect() as conn:
        group = _membership(conn, group_id, owner_id, True)
        if group['role'] != 'owner' or group['status'] != 'open':
            raise CommerceError('GROUP_OWNER_REQUIRED', 403)
        invite_id = uuid.uuid4()
        expiry = clock() + timedelta(hours=INVITE_HOURS)
        conn.execute(
            "INSERT INTO order_group_invites(id,group_id,token_hash,created_by,expires_at,max_uses) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (invite_id, group_id, _digest(token), owner_id, expiry, INVITE_USES))
        return {'invitation_id': str(invite_id), 'token': token,
                'expires_at': expiry.isoformat(), 'max_uses': INVITE_USES}


def revoke_invitation(owner_id, group_id, invitation_id):
    with connect() as conn:
        group = _membership(conn, group_id, owner_id, True)
        if group['role'] != 'owner':
            raise CommerceError('GROUP_OWNER_REQUIRED', 403)
        changed = conn.execute(
            "UPDATE order_group_invites SET revoked_at=now() WHERE id=%s AND group_id=%s "
            "AND revoked_at IS NULL RETURNING id", (invitation_id, group_id)).fetchone()
        if not changed:
            raise CommerceError('INVITATION_UNAVAILABLE', 409)
        return {'invitation_id': str(invitation_id), 'revoked': True}


def join_group(user_id, token, clock=None):
    if not isinstance(token, str) or not 32 <= len(token) <= 128:
        raise CommerceError('INVITATION_UNAVAILABLE', 404)
    if clock is None:
        from commerce import utc_now
        clock = utc_now
    with connect() as conn:
        invite = conn.execute(
            "SELECT i.*,g.city,g.status,g.revision FROM order_group_invites i "
            "JOIN order_groups g ON g.id=i.group_id WHERE i.token_hash=%s FOR UPDATE OF i,g",
            (_digest(token),)).fetchone()
        if (not invite or invite['revoked_at'] is not None or invite['expires_at'] <= clock()
                or invite['use_count'] >= invite['max_uses'] or invite['status'] != 'open'):
            raise CommerceError('INVITATION_UNAVAILABLE', 404)
        profile = profile_row(conn, user_id, True)
        if profile['city'].casefold() != invite['city'].casefold():
            raise CommerceError('GROUP_CITY_MISMATCH', 409)
        existing = conn.execute(
            "SELECT left_at FROM order_group_members WHERE group_id=%s AND user_id=%s FOR UPDATE",
            (invite['group_id'], user_id)).fetchone()
        if existing and existing['left_at'] is None:
            raise CommerceError('ALREADY_GROUP_MEMBER', 409)
        if existing:
            conn.execute("UPDATE order_group_members SET role='member',joined_at=%s,left_at=NULL "
                         "WHERE group_id=%s AND user_id=%s", (clock(), invite['group_id'], user_id))
        else:
            conn.execute("INSERT INTO order_group_members(group_id,user_id,role) "
                         "VALUES (%s,%s,'member')", (invite['group_id'], user_id))
        conn.execute("UPDATE order_group_invites SET use_count=use_count+1 WHERE id=%s", (invite['id'],))
        conn.execute("UPDATE order_groups SET revision=revision+1,updated_at=now() WHERE id=%s",
                     (invite['group_id'],))
        return {'group_id': str(invite['group_id']), 'role': 'member',
                'revision': invite['revision'] + 1}


def list_groups(user_id):
    with connect() as conn:
        return conn.execute(
            "SELECT g.id AS group_id,g.owner_id,g.city,g.budget_rupees,g.revision,g.status,m.role "
            "FROM order_group_members m JOIN order_groups g ON g.id=m.group_id "
            "WHERE m.user_id=%s AND m.left_at IS NULL ORDER BY g.created_at DESC", (user_id,)
        ).fetchall()


def view_group(group_id, user_id):
    with connect() as conn:
        group = _membership(conn, group_id, user_id)
        return _checked_snapshot(conn, group, _items(conn, group_id))


def list_members(group_id, user_id):
    with connect() as conn:
        _membership(conn, group_id, user_id)
        return conn.execute(
            "SELECT m.user_id,m.role,m.joined_at FROM order_group_members m "
            "WHERE m.group_id=%s AND m.left_at IS NULL ORDER BY m.joined_at,m.user_id",
            (group_id,)).fetchall()


def mutate_group_item(group_id, user_id, action, dish_id=None, quantity=None,
                      old_dish_id=None, expected_revision=None):
    if action not in {'add', 'set', 'remove', 'replace', 'clear_mine'}:
        raise CommerceError('INVALID_ACTION', 400)
    if action in {'add', 'set', 'replace'} and (type(quantity) is not int or not 1 <= quantity <= 20):
        raise CommerceError('INVALID_QUANTITY', 400)
    if action in {'add', 'set', 'remove'} and (not isinstance(dish_id, str) or not dish_id):
        raise CommerceError('INVALID_DISH_ID', 400)
    if action == 'replace' and (not isinstance(dish_id, str) or not dish_id or
                                not isinstance(old_dish_id, str) or not old_dish_id):
        raise CommerceError('INVALID_DISH_ID', 400)
    with connect() as conn:
        group = _membership(conn, group_id, user_id, True)
        if group['status'] != 'open':
            raise CommerceError('GROUP_NOT_OPEN', 409)
        if expected_revision is not None and group['revision'] != expected_revision:
            raise CommerceError('CART_CHANGED', 409)
        own = {row['dish_id']: row['quantity'] for row in conn.execute(
            "SELECT dish_id,quantity FROM order_group_items WHERE group_id=%s AND user_id=%s FOR UPDATE",
            (group_id, user_id)).fetchall()}
        if action == 'add':
            own[dish_id] = own.get(dish_id, 0) + quantity
        elif action == 'set':
            if dish_id not in own:
                raise CommerceError('ITEM_NOT_IN_CART', 404)
            own[dish_id] = quantity
        elif action == 'remove':
            if dish_id not in own:
                raise CommerceError('ITEM_NOT_IN_CART', 404)
            del own[dish_id]
        elif action == 'replace':
            if old_dish_id not in own:
                raise CommerceError('ITEM_NOT_IN_CART', 404)
            del own[old_dish_id]
            own[dish_id] = own.get(dish_id, 0) + quantity
        else:
            own.clear()
        if any(type(count) is not int or not 1 <= count <= 20 for count in own.values()):
            raise CommerceError('INVALID_QUANTITY', 400)
        all_rows = _items(conn, group_id)
        prior = [row for row in all_rows if row['user_id'] != user_id]
        if own:
            profile = profile_row(conn, user_id, True)
            if profile['city'].casefold() != group['city'].casefold():
                raise CommerceError('GROUP_CITY_MISMATCH', 409)
            validate_items(conn, profile, own, None, True)
            dishes = conn.execute("SELECT id,restaurant_id FROM dishes WHERE id=ANY(%s) FOR SHARE",
                                  (list(own),)).fetchall()
            if len(dishes) != len(own):
                raise CommerceError('DISH_NOT_FOUND', 404)
        conn.execute("DELETE FROM order_group_items WHERE group_id=%s AND user_id=%s", (group_id, user_id))
        for item_id, count in own.items():
            conn.execute("INSERT INTO order_group_items(group_id,user_id,dish_id,quantity) "
                         "VALUES (%s,%s,%s,%s)", (group_id, user_id, item_id, count))
        new_rows = _items(conn, group_id)
        combined = prior + [row for row in new_rows if row['user_id'] == user_id]
        _checked_snapshot(conn, group, combined)
        conn.execute("UPDATE order_groups SET revision=revision+1,updated_at=now() WHERE id=%s",
                     (group_id,))
        updated = _membership(conn, group_id, user_id)
        return _checked_snapshot(conn, updated, new_rows)


def leave_group(group_id, user_id):
    with connect() as conn:
        group = _membership(conn, group_id, user_id, True)
        if group['role'] == 'owner':
            raise CommerceError('OWNER_CANNOT_LEAVE', 409)
        conn.execute("DELETE FROM order_group_items WHERE group_id=%s AND user_id=%s", (group_id, user_id))
        conn.execute("UPDATE order_group_members SET left_at=now() WHERE group_id=%s AND user_id=%s",
                     (group_id, user_id))
        conn.execute("UPDATE order_groups SET revision=revision+1,updated_at=now() WHERE id=%s",
                     (group_id,))
        return {'group_id': str(group_id), 'left': True}


def remove_member(owner_id, group_id, member_id):
    with connect() as conn:
        group = _membership(conn, group_id, owner_id, True)
        if group['role'] != 'owner':
            raise CommerceError('GROUP_OWNER_REQUIRED', 403)
        if str(owner_id) == str(member_id):
            raise CommerceError('OWNER_CANNOT_BE_REMOVED', 409)
        changed = conn.execute("UPDATE order_group_members SET left_at=now() WHERE group_id=%s "
                               "AND user_id=%s AND left_at IS NULL RETURNING user_id",
                               (group_id, member_id)).fetchone()
        if not changed:
            raise CommerceError('GROUP_MEMBER_NOT_FOUND', 404)
        conn.execute("DELETE FROM order_group_items WHERE group_id=%s AND user_id=%s", (group_id, member_id))
        conn.execute("UPDATE order_groups SET revision=revision+1,updated_at=now() WHERE id=%s",
                     (group_id,))
        return {'group_id': str(group_id), 'removed_user_id': str(member_id)}
