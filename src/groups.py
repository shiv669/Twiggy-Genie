"""Shared group-cart operations. Checkout is intentionally not exposed here."""
from datetime import timedelta
import hashlib
import secrets
import uuid

from commerce import CommerceError, profile_row, validate_items
from db import connect

INVITE_HOURS = 48
INVITE_USES = 20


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
        "SELECT i.user_id,i.dish_id,i.quantity,d.restaurant_id,d.price,r.name AS restaurant_name, "
        "p.name AS member_name "
        "FROM order_group_items i JOIN dishes d ON d.id=i.dish_id "
        "JOIN restaurants r ON r.id=d.restaurant_id JOIN user_profiles p ON p.user_id=i.user_id "
        "WHERE i.group_id=%s "
        "ORDER BY i.user_id,i.dish_id", (group_id,)).fetchall()


def _checked_snapshot(conn, group, records):
    by_member = {}
    restaurant_ids = set()
    total = 0
    for record in records:
        by_member.setdefault(record['user_id'], {})[record['dish_id']] = record['quantity']
        restaurant_ids.add(record['restaurant_id'])
        total += int(record['price']) * record['quantity']
    if len(restaurant_ids) > 1:
        raise CommerceError('MULTIPLE_RESTAURANTS', 409)
    for member_id in sorted(by_member, key=str):
        profile = profile_row(conn, member_id, True)
        if profile['city'].casefold() != group['city'].casefold():
            raise CommerceError('GROUP_CITY_MISMATCH', 409)
        validate_items(conn, profile, by_member[member_id], None, True)
    limit = group['budget_rupees']
    if limit is not None and total > limit:
        raise CommerceError('BUDGET_EXCEEDED', 409)
    return {
        'group_id': str(group['id']), 'revision': group['revision'],
        'items': [{
            'dish_id': row['dish_id'], 'quantity': row['quantity'],
            'unit_price_rupees': int(row['price']),
            'line_total_rupees': int(row['price']) * row['quantity'],
            'restaurant_id': row['restaurant_id'],
            'restaurant_name': row['restaurant_name'],
            'selected_by_name': row['member_name'] or 'Group member'
        } for row in records],
        'grand_total_rupees': total, 'budget_rupees': limit,
        'restaurant_id': next(iter(restaurant_ids), None),
        'checkout_available': False,
        'checkout_unavailable_reason': 'GROUP_CHECKOUT_TRANSACTION_NOT_INTEGRATED'
    }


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
