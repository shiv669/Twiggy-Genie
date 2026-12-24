import hashlib
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from db import connect
from domain import canonical_allergens, eta_minutes, reasons, reference_point


password_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
DIETS = {'veg', 'jain', 'eggetarian', 'nonveg'}
MAX_QUANTITY = 20
SESSION_HOURS = 24
PREVIEW_MINUTES = 10


class CommerceError(Exception):
    def __init__(self, code, status=409):
        self.code = code
        self.status = status
        super().__init__(code)


def utc_now():
    return datetime.now(timezone.utc)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def issue_session(conn, user_id, now):
    token = secrets.token_urlsafe(32)
    conn.execute('INSERT INTO auth_sessions(token_hash,user_id,expires_at,created_at) VALUES (%s,%s,%s,%s)',
                 (token_hash(token), user_id, now + timedelta(hours=SESSION_HOURS), now))
    return token


def profile_row(conn, user_id, lock=False):
    suffix = ' FOR UPDATE' if lock else ''
    row = conn.execute('SELECT * FROM user_profiles WHERE user_id=%s' + suffix, (user_id,)).fetchone()
    if not row:
        raise CommerceError('PROFILE_NOT_FOUND', 404)
    return row


def public_profile(row):
    return {'user_id':str(row['user_id']), 'name':row['name'], 'city':row['city'],
            'address':row['address_text'], 'lat':float(row['address_lat']) if row['address_lat'] is not None else None,
            'lng':float(row['address_lng']) if row['address_lng'] is not None else None,
            'diet':row['diet'], 'allergens':row['allergens'], 'default_budget':row['default_budget'],
            'revision':row['revision']}


def lock_user(conn, user_id):
    if not conn.execute('SELECT id FROM users WHERE id=%s FOR UPDATE', (user_id,)).fetchone():
        raise CommerceError('UNAUTHORIZED', 401)


def validate_profile_fields(fields, evaluation=False):
    if fields['diet'] not in DIETS:
        raise CommerceError('INVALID_DIET', 400)
    try:
        fields['allergens'] = sorted(canonical_allergens(fields.get('allergens') or []))
    except ValueError:
        raise CommerceError('INVALID_ALLERGEN', 400)
    if not isinstance(fields['city'], str) or not fields['city'].strip() or len(fields['city']) > 100:
        raise CommerceError('INVALID_CITY', 400)
    if fields.get('default_budget') is not None and not 0 <= fields['default_budget'] <= 100000:
        raise CommerceError('INVALID_BUDGET', 400)
    if not evaluation and (not isinstance(fields.get('name'),str) or not fields['name'].strip() or len(fields['name']) > 120):
        raise CommerceError('INVALID_NAME', 400)


def create_user(fields, email=None, password=None, evaluation=False, clock=utc_now):
    data = dict(fields)
    validate_profile_fields(data, evaluation)
    if not evaluation:
        if not email or len(email) > 254 or '@' not in email or not password or not 12 <= len(password) <= 128:
            raise CommerceError('INVALID_CREDENTIALS', 400)
        email = email.strip().lower()
        hashed_password = password_hasher.hash(password)
    else:
        hashed_password = None
    now = clock()
    user_id = uuid.uuid4()
    cart_id = uuid.uuid4()
    try:
        with connect() as conn:
            simulation_origin(conn,data['city'])
            if email and conn.execute('SELECT 1 FROM users WHERE email=%s', (email,)).fetchone():
                raise CommerceError('EMAIL_IN_USE', 409)
            conn.execute('INSERT INTO users(id,email,password_hash,is_evaluation,created_at) VALUES (%s,%s,%s,%s,%s)',
                         (user_id,email,hashed_password,evaluation,now))
            conn.execute('INSERT INTO user_profiles(user_id,name,city,address_text,address_lat,address_lng,diet,allergens,default_budget) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                         (user_id,data.get('name','Evaluation user'),data['city'],data.get('address'),data.get('lat'),data.get('lng'),data['diet'],data['allergens'],data.get('default_budget')))
            conn.execute('INSERT INTO carts(id,user_id,created_at) VALUES (%s,%s,%s)', (cart_id,user_id,now))
            token = issue_session(conn,user_id,now)
    except UniqueViolation:
        raise CommerceError('EMAIL_IN_USE',409)
    return {'token':token, 'user_id':str(user_id)}


def login(email, password, clock=utc_now):
    if not email or not password:
        raise CommerceError('INVALID_CREDENTIALS', 401)
    with connect() as conn:
        row = conn.execute('SELECT id,password_hash FROM users WHERE email=%s AND is_evaluation=false', (email.strip().lower(),)).fetchone()
        if not row:
            raise CommerceError('INVALID_CREDENTIALS', 401)
        try:
            password_hasher.verify(row['password_hash'], password)
        except (VerifyMismatchError, VerificationError):
            raise CommerceError('INVALID_CREDENTIALS', 401)
        return {'token':issue_session(conn,row['id'],clock())}


def authenticate(token, clock=utc_now):
    if not token or len(token) > 200:
        raise CommerceError('UNAUTHORIZED', 401)
    with connect() as conn:
        row = conn.execute('SELECT user_id FROM auth_sessions WHERE token_hash=%s AND revoked_at IS NULL AND expires_at>%s',
                           (token_hash(token),clock())).fetchone()
    if not row:
        raise CommerceError('UNAUTHORIZED', 401)
    return row['user_id']


def logout(user_id, token, clock=utc_now):
    with connect() as conn:
        conn.execute('UPDATE auth_sessions SET revoked_at=%s WHERE token_hash=%s AND user_id=%s AND revoked_at IS NULL',
                     (clock(),token_hash(token),user_id))
    return {'status':'LOGGED_OUT'}


def get_profile(user_id):
    with connect() as conn:
        return public_profile(profile_row(conn,user_id))


def update_profile(user_id, changes):
    allowed = {'name','city','address','lat','lng','diet','allergens','default_budget'}
    if not changes or set(changes)-allowed:
        raise CommerceError('INVALID_PROFILE', 400)
    with connect() as conn:
        lock_user(conn,user_id)
        old = profile_row(conn,user_id,True)
        data = {'name':old['name'],'city':old['city'],'address':old['address_text'],
                'lat':old['address_lat'],'lng':old['address_lng'],'diet':old['diet'],
                'allergens':old['allergens'],'default_budget':old['default_budget']}
        data.update(changes)
        if data['diet'] not in DIETS or not isinstance(data['city'],str):
            raise CommerceError('INVALID_PROFILE',400)
        simulation_origin(conn,data['city'])
        if (data['lat'] is None) != (data['lng'] is None):
            raise CommerceError('INVALID_COORDINATES', 400)
        if data['lat'] is not None and not (-90 <= float(data['lat']) <= 90 and -180 <= float(data['lng']) <= 180):
            raise CommerceError('INVALID_COORDINATES', 400)
        validate_profile_fields(data)
        conn.execute('UPDATE user_profiles SET name=%s,city=%s,address_text=%s,address_lat=%s,address_lng=%s,diet=%s,allergens=%s,default_budget=%s,revision=revision+1 WHERE user_id=%s',
                     (data['name'],data['city'],data['address'],data['lat'],data['lng'],data['diet'],data['allergens'],data['default_budget'],user_id))
        return public_profile(profile_row(conn,user_id))


def active_cart(conn, user_id, lock=False):
    suffix = ' FOR UPDATE' if lock else ''
    row = conn.execute("SELECT * FROM carts WHERE user_id=%s AND status='active'" + suffix, (user_id,)).fetchone()
    if not row:
        raise CommerceError('CART_NOT_FOUND', 404)
    return row


def cart_quantities(conn, cart_id):
    rows = conn.execute('SELECT dish_id,quantity FROM cart_items WHERE cart_id=%s', (cart_id,)).fetchall()
    return {item['dish_id']:item['quantity'] for item in rows}


def strict_cart_reduction(before, after):
    """True only when an edit removes items or lowers quantities."""
    if not after or not before:
        return bool(before) and not after
    if any(item_id not in before or count > before[item_id]
           for item_id, count in after.items()):
        return False
    return sum(after.values()) < sum(before.values())


def catalogue_for(conn, dish_ids, lock=False):
    if not dish_ids:
        return {}, {}
    ids = list(dish_ids)
    if lock:
        initial = conn.execute('SELECT restaurant_id FROM dishes WHERE id=ANY(%s)',(ids,)).fetchall()
        restaurant_ids = sorted({row['restaurant_id'] for row in initial})
        restaurants = {r['id']:r for r in conn.execute('SELECT * FROM restaurants WHERE id=ANY(%s) ORDER BY id FOR SHARE',
                                                        (restaurant_ids,)).fetchall()}
        dishes = {d['id']:d for d in conn.execute('SELECT * FROM dishes WHERE id=ANY(%s) ORDER BY id FOR SHARE',
                                                 (ids,)).fetchall()}
        if {d['restaurant_id'] for d in dishes.values()} - restaurants.keys():
            raise CommerceError('CATALOGUE_CHANGED',409)
    else:
        dishes = {d['id']:d for d in conn.execute('SELECT * FROM dishes WHERE id=ANY(%s)',(ids,)).fetchall()}
        restaurants = {r['id']:r for r in conn.execute('SELECT * FROM restaurants WHERE id=ANY(%s)',
                                                        (list({d['restaurant_id'] for d in dishes.values()}),)).fetchall()}
    return dishes, restaurants


def simulation_origin(conn, city):
    restaurants = conn.execute('SELECT city,lat,lng FROM restaurants WHERE lower(city)=lower(%s)', (city,)).fetchall()
    try:
        return reference_point(restaurants,city)
    except ValueError:
        raise CommerceError('INVALID_CITY', 400)


def address_snapshot(conn, profile):
    if profile['address_lat'] is not None:
        return {'text':profile['address_text'], 'lat':float(profile['address_lat']),
                'lng':float(profile['address_lng']), 'simulated':False}
    if profile['address_text']:
        origin = simulation_origin(conn,profile['city'])
        return {'text':profile['address_text'],'lat':origin[0],'lng':origin[1],
                'simulated':True}
    origin = simulation_origin(conn,profile['city'])
    return {'text':'Simulated city reference point; no real delivery address',
            'lat':origin[0], 'lng':origin[1], 'simulated':True}


def validate_items(conn, profile, quantities, spending_limit, lock_catalogue=False):
    dishes, restaurants = catalogue_for(conn, quantities, lock_catalogue)
    if len(dishes) != len(quantities):
        raise CommerceError('DISH_NOT_FOUND', 404)
    origin = address_snapshot(conn,profile)
    request = {'city':profile['city'],'diet':profile['diet'],'allergens':profile['allergens']}
    location = (origin['lat'],origin['lng'])
    output = []
    restaurant_ids = set()
    total = 0
    eta = 0
    for dish_id in sorted(quantities):
        quantity = quantities[dish_id]
        if not isinstance(quantity,int) or not 1 <= quantity <= MAX_QUANTITY:
            raise CommerceError('INVALID_QUANTITY', 400)
        dish = dishes[dish_id]
        restaurant = restaurants[dish['restaurant_id']]
        issues = reasons(dish,restaurant,request,location)
        if issues:
            raise CommerceError(issues[0],409)
        restaurant_ids.add(restaurant['id'])
        line = int(dish['price']) * quantity
        total += line
        eta = max(eta,eta_minutes(dish,restaurant,location))
        output.append({'dish_id':dish_id,'dish_name':dish['name'],'quantity':quantity,
                       'unit_price_rupees':int(dish['price']),'line_total_rupees':line,
                       'veg_type':dish['veg_type'],'allergens':dish['allergens']})
    if len(restaurant_ids) > 1:
        raise CommerceError('MULTIPLE_RESTAURANTS',409)
    if spending_limit is not None and total > spending_limit:
        raise CommerceError('BUDGET_EXCEEDED',409)
    restaurant = restaurants[next(iter(dishes.values()))['restaurant_id']] if dishes else None
    return {'items':output,'grand_total_rupees':total,'estimated_delivery_minutes':eta,
            'restaurant':({'id':restaurant['id'],'name':restaurant['name'],'city':restaurant['city']}
                          if restaurant else None), 'delivery_address':origin}


def cart_payload(conn, cart, profile):
    quantities = cart_quantities(conn,cart['id'])
    effective_limit = cart['spending_limit'] if cart['spending_limit'] is not None else profile['default_budget']
    # Viewing a stale cart remains possible after a profile or catalogue change.
    try:
        content = validate_items(conn,profile,quantities,None)
        violations = []
    except CommerceError as exc:
        dishes, restaurants = catalogue_for(conn,quantities)
        address = address_snapshot(conn,profile)
        location = (address['lat'],address['lng'])
        entries = []
        for dish_id, count in sorted(quantities.items()):
            dish = dishes.get(dish_id)
            if dish:
                entries.append({'dish_id':dish_id,'dish_name':dish['name'],'quantity':count,
                                'unit_price_rupees':dish['price'],'line_total_rupees':dish['price']*count,
                                'veg_type':dish['veg_type'],'allergens':dish['allergens']})
        restaurant = restaurants.get(next(iter(dishes.values()))['restaurant_id']) if dishes else None
        content = {'items':entries,'grand_total_rupees':sum(x['line_total_rupees'] for x in entries),
                   'estimated_delivery_minutes':max((eta_minutes(dishes[x['dish_id']],restaurants[dishes[x['dish_id']]['restaurant_id']],location) for x in entries),default=0),
                   'restaurant':{'id':restaurant['id'],'name':restaurant['name'],'city':restaurant['city']} if restaurant else None,
                   'delivery_address':address}
        violations = [exc.code]
    if not violations and effective_limit is not None and content['grand_total_rupees'] > effective_limit:
        violations.append('BUDGET_EXCEEDED')
    return {**content,'cart_id':str(cart['id']),'revision':cart['revision'],
            'spending_limit_rupees':effective_limit,'explicit_spending_limit_rupees':cart['spending_limit'],
            'restrictions':{'city':profile['city'],'diet':profile['diet'],'allergens':profile['allergens']},
            'violations':violations}


def view_cart(user_id):
    with connect() as conn:
        return cart_payload(conn,active_cart(conn,user_id),profile_row(conn,user_id))


def mutate_cart(user_id, action, dish_id=None, quantity=None, old_dish_id=None, budget=None, expected_revision=None):
    if budget is not None and (type(budget) is not int or not 0 <= budget <= 100000):
        raise CommerceError('INVALID_BUDGET',400)
    with connect() as conn:
        lock_user(conn,user_id)
        cart = active_cart(conn,user_id,True)
        if expected_revision is not None and cart['revision'] != expected_revision:
            raise CommerceError('CART_CHANGED',409)
        profile = profile_row(conn,user_id,True)
        proposed = cart_quantities(conn,cart['id'])
        if action in ('add','set','replace') and (type(quantity) is not int or not 1 <= quantity <= MAX_QUANTITY):
            raise CommerceError('INVALID_QUANTITY',400)
        if action == 'add':
            if dish_id in proposed and proposed[dish_id] + quantity > MAX_QUANTITY:
                raise CommerceError('INVALID_QUANTITY',400)
            proposed[dish_id] = proposed.get(dish_id,0) + quantity
        elif action == 'set':
            if dish_id not in proposed:
                raise CommerceError('ITEM_NOT_IN_CART',404)
            proposed[dish_id] = quantity
        elif action == 'remove':
            if dish_id not in proposed:
                raise CommerceError('ITEM_NOT_IN_CART',404)
            del proposed[dish_id]
        elif action == 'replace':
            if old_dish_id not in proposed:
                raise CommerceError('ITEM_NOT_IN_CART',404)
            del proposed[old_dish_id]
            proposed[dish_id] = proposed.get(dish_id,0) + quantity
            if proposed[dish_id] > MAX_QUANTITY:
                raise CommerceError('INVALID_QUANTITY',400)
        elif action == 'clear':
            proposed.clear()
        elif action == 'budget':
            if budget is None:
                raise CommerceError('INVALID_BUDGET',400)
        else:
            raise CommerceError('INVALID_ACTION',400)
        chosen_limit = budget if budget is not None else cart['spending_limit']
        effective_limit = chosen_limit if chosen_limit is not None else profile['default_budget']
        try:
            validate_items(conn,profile,proposed,effective_limit,True)
        except CommerceError as exc:
            # An already-invalid cart must remain editable toward safety.
            # A strictly smaller item/quantity set cannot add a new catalogue,
            # restaurant, restriction, or budget violation; checkout still
            # validates the complete snapshot and remains blocked meanwhile.
            if (exc.status != 409 or action not in ('remove', 'clear', 'set') or
                    not strict_cart_reduction(cart_quantities(conn,cart['id']), proposed)):
                raise
        conn.execute('DELETE FROM cart_items WHERE cart_id=%s', (cart['id'],))
        for item_id, count in proposed.items():
            conn.execute('INSERT INTO cart_items(cart_id,dish_id,quantity) VALUES (%s,%s,%s)',
                         (cart['id'],item_id,count))
        conn.execute('UPDATE carts SET revision=revision+1,spending_limit=%s WHERE id=%s',
                     (chosen_limit,cart['id']))
        return cart_payload(conn,active_cart(conn,user_id),profile)


def authoritative_snapshot(conn, user_id, cart, profile):
    quantities = cart_quantities(conn,cart['id'])
    if not quantities:
        raise CommerceError('EMPTY_CART',409)
    limit = cart['spending_limit'] if cart['spending_limit'] is not None else profile['default_budget']
    content = validate_items(conn,profile,quantities,limit,True)
    return {**content,'user_id':str(user_id),'cart_id':str(cart['id']),
            'cart_revision':cart['revision'],'profile_revision':profile['revision'],
            'restrictions':{'diet':profile['diet'],'allergens':profile['allergens'],
                            'city':profile['city'],'spending_limit_rupees':limit}}


def preview_order(user_id, clock=utc_now):
    now = clock()
    with connect() as conn:
        lock_user(conn,user_id)
        cart = active_cart(conn,user_id,True)
        profile = profile_row(conn,user_id,True)
        snapshot = authoritative_snapshot(conn,user_id,cart,profile)
        confirmation = secrets.token_urlsafe(32)
        preview_id = uuid.uuid4()
        expires = now + timedelta(minutes=PREVIEW_MINUTES)
        conn.execute('INSERT INTO order_previews(id,cart_id,user_id,cart_revision,profile_revision,details_hash,confirmation_hash,expires_at,snapshot) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                     (preview_id,cart['id'],user_id,cart['revision'],profile['revision'],
                      canonical_hash(snapshot),token_hash(confirmation),expires,Jsonb(snapshot)))
        return {'confirmation_id':confirmation,'expires_at':expires.isoformat(),
                'operation_id':str(preview_id),
                'high_value_confirmation_required':snapshot['grand_total_rupees']>2000,
                'preview':snapshot}


def confirm_high_value(user_id, confirmation_id, acknowledged_total_rupees, clock=utc_now):
    now = clock()
    with connect() as conn:
        lock_user(conn,user_id)
        row = conn.execute('SELECT * FROM order_previews WHERE confirmation_hash=%s FOR UPDATE',
                           (token_hash(confirmation_id),)).fetchone()
        if not row:
            raise CommerceError('CONFIRMATION_REQUIRED',409)
        if row['user_id'] != user_id:
            raise CommerceError('CONFIRMATION_NOT_OWNED',403)
        if row['consumed_at']:
            raise CommerceError('CONFIRMATION_CONSUMED',409)
        if row['expires_at'] <= now:
            raise CommerceError('CONFIRMATION_EXPIRED',409)
        snapshot = row['snapshot']
        if snapshot['grand_total_rupees'] <= 2000:
            raise CommerceError('HIGH_VALUE_NOT_REQUIRED',409)
        if acknowledged_total_rupees != snapshot['grand_total_rupees']:
            raise CommerceError('TOTAL_MISMATCH',409)
        cart = active_cart(conn,user_id,True)
        profile = profile_row(conn,user_id,True)
        if cart['id'] != row['cart_id'] or cart['revision'] != row['cart_revision']:
            raise CommerceError('CART_CHANGED',409)
        if profile['revision'] != row['profile_revision']:
            raise CommerceError('PROFILE_CHANGED',409)
        fresh = authoritative_snapshot(conn,user_id,cart,profile)
        if canonical_hash(fresh) != row['details_hash']:
            raise CommerceError('ORDER_DETAILS_CHANGED',409)
        extra_token = secrets.token_urlsafe(32)
        conn.execute('INSERT INTO high_value_confirmations(token_hash,preview_id,user_id,acknowledged_total_rupees,expires_at,created_at) VALUES (%s,%s,%s,%s,%s,%s)',
                     (token_hash(extra_token),row['id'],user_id,acknowledged_total_rupees,row['expires_at'],now))
        return {'high_value_confirmation_id':extra_token,'expires_at':row['expires_at'].isoformat(),
                'acknowledged_total_rupees':acknowledged_total_rupees}


def persist_order_snapshot(conn, user_id, snapshot, now, *, cart_id=None, preview_id=None,
                           group_id=None, group_preview_id=None):
    personal_fields = (cart_id is not None, preview_id is not None)
    group_fields = (group_id is not None, group_preview_id is not None)
    if (personal_fields[0] != personal_fields[1] or group_fields[0] != group_fields[1]
            or personal_fields[0] == group_fields[0]):
        raise CommerceError('INVALID_ORDER_SOURCE', 500)
    personal = personal_fields[0]
    if sum(item['unit_price_rupees'] * item['quantity'] for item in snapshot['items']) != snapshot['grand_total_rupees']:
        raise CommerceError('ORDER_DETAILS_CHANGED', 409)
    order_id = uuid.uuid4()
    if personal:
        conn.execute(
            'INSERT INTO orders(id,user_id,cart_id,preview_id,total_rupees,status,created_at,'
            'snapshot,delivery_address,estimated_eta_minutes) '
            'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
            (order_id,user_id,cart_id,preview_id,snapshot['grand_total_rupees'],'placed',now,
             Jsonb(snapshot),Jsonb(snapshot['delivery_address']),snapshot['estimated_delivery_minutes']))
    else:
        conn.execute(
            'INSERT INTO orders(id,user_id,cart_id,preview_id,total_rupees,status,created_at,'
            'snapshot,delivery_address,estimated_eta_minutes,group_id,group_preview_id) '
            'VALUES (%s,%s,NULL,NULL,%s,%s,%s,%s,%s,%s,%s,%s)',
            (order_id,user_id,snapshot['grand_total_rupees'],'placed',now,Jsonb(snapshot),
             Jsonb(snapshot['delivery_address']),snapshot['estimated_delivery_minutes'],
             group_id,group_preview_id))
    order_lines = {}
    for item in snapshot['items']:
        prior = order_lines.get(item['dish_id'])
        if prior and (prior['unit_price_rupees'] != item['unit_price_rupees'] or
                      prior['dish_name'] != item['dish_name']):
            raise CommerceError('ORDER_DETAILS_CHANGED', 409)
        if prior:
            prior['quantity'] += item['quantity']
        else:
            order_lines[item['dish_id']] = dict(item)
    for item in order_lines.values():
        conn.execute(
            'INSERT INTO order_items(order_id,dish_id,quantity,unit_price_rupees,dish_name) '
            'VALUES (%s,%s,%s,%s,%s)',
            (order_id,item['dish_id'],item['quantity'],item['unit_price_rupees'],item['dish_name']))
    conn.execute('INSERT INTO order_status_history(order_id,status,changed_at) VALUES (%s,%s,%s)',
                 (order_id,'placed',now))
    if personal:
        conn.execute("UPDATE carts SET status='ordered' WHERE id=%s AND status='active'", (cart_id,))
        conn.execute('INSERT INTO carts(id,user_id,created_at) VALUES (%s,%s,%s)',
                     (uuid.uuid4(),user_id,now))
    else:
        moved = conn.execute(
            "UPDATE order_groups SET status='ordered',revision=revision+1,updated_at=now() "
            "WHERE id=%s AND status='open' RETURNING id", (group_id,)).fetchone()
        if not moved:
            raise CommerceError('GROUP_NOT_OPEN', 409)
    return {'status':'ORDER_PLACED','order_id':str(order_id),
            'total_rupees':snapshot['grand_total_rupees'],
            'estimated_delivery_minutes':snapshot['estimated_delivery_minutes']}


def place_order(user_id, confirmation_id, high_value_confirmation_id=None, clock=utc_now):
    now = clock()
    if not confirmation_id:
        raise CommerceError('CONFIRMATION_REQUIRED',409)
    with connect() as conn:
        lock_user(conn,user_id)
        preview = conn.execute('SELECT * FROM order_previews WHERE confirmation_hash=%s FOR UPDATE',
                               (token_hash(confirmation_id),)).fetchone()
        if not preview:
            raise CommerceError('CONFIRMATION_REQUIRED',409)
        if preview['user_id'] != user_id:
            raise CommerceError('CONFIRMATION_NOT_OWNED',403)
        if preview['consumed_at']:
            order = conn.execute('SELECT id FROM orders WHERE preview_id=%s', (preview['id'],)).fetchone()
            raise CommerceError('CONFIRMATION_CONSUMED' + (':' + str(order['id']) if order else ''),409)
        if preview['expires_at'] <= now:
            raise CommerceError('CONFIRMATION_EXPIRED',409)
        cart = active_cart(conn,user_id,True)
        profile = profile_row(conn,user_id,True)
        if cart['id'] != preview['cart_id'] or cart['revision'] != preview['cart_revision']:
            raise CommerceError('CART_CHANGED',409)
        if profile['revision'] != preview['profile_revision']:
            raise CommerceError('PROFILE_CHANGED',409)
        original = preview['snapshot']
        fresh = authoritative_snapshot(conn,user_id,cart,profile)
        if [(x['dish_id'],x['unit_price_rupees']) for x in fresh['items']] != [(x['dish_id'],x['unit_price_rupees']) for x in original['items']]:
            raise CommerceError('PRICE_CHANGED',409)
        if canonical_hash(fresh) != preview['details_hash']:
            raise CommerceError('ORDER_DETAILS_CHANGED',409)
        extra_hash = None
        if fresh['grand_total_rupees'] > 2000:
            if not high_value_confirmation_id:
                raise CommerceError('HIGH_VALUE_CONFIRMATION_REQUIRED',409)
            extra_hash = token_hash(high_value_confirmation_id)
            extra = conn.execute('SELECT * FROM high_value_confirmations WHERE token_hash=%s FOR UPDATE',
                                 (extra_hash,)).fetchone()
            if (not extra or extra['preview_id'] != preview['id'] or extra['user_id'] != user_id or
                    extra['consumed_at'] or extra['expires_at'] <= now or
                    extra['acknowledged_total_rupees'] != fresh['grand_total_rupees']):
                raise CommerceError('HIGH_VALUE_CONFIRMATION_REQUIRED',409)
        updated = conn.execute('UPDATE order_previews SET consumed_at=%s WHERE id=%s AND consumed_at IS NULL RETURNING id',
                               (now,preview['id'])).fetchone()
        if not updated:
            raise CommerceError('CONFIRMATION_CONSUMED',409)
        if extra_hash:
            conn.execute('UPDATE high_value_confirmations SET consumed_at=%s WHERE token_hash=%s AND consumed_at IS NULL',
                         (now,extra_hash))
        return persist_order_snapshot(conn,user_id,fresh,now,cart_id=cart['id'],preview_id=preview['id'])


def advance_order(conn, order, now):
    if order['status'] == 'cancelled':
        return order
    eta = order['estimated_eta_minutes'] or 30
    milestones = [('accepted',2),('preparing',5),('out_for_delivery',max(10,eta-10)),
                  ('delivered',max(11,eta))]
    rank = {'placed':0,'accepted':1,'preparing':2,'out_for_delivery':3,'delivered':4}
    current = rank[order['status']]
    for index,(status,minutes) in enumerate(milestones,1):
        due = order['created_at'] + timedelta(minutes=minutes)
        if index > current and due <= now:
            conn.execute('UPDATE orders SET status=%s WHERE id=%s', (status,order['id']))
            conn.execute('INSERT INTO order_status_history(order_id,status,changed_at) VALUES (%s,%s,%s)',
                         (order['id'],status,due))
            order['status'] = status
    return order


def order_record(conn, user_id, order_id, now, lock=False):
    try:
        order_id = uuid.UUID(str(order_id))
    except (ValueError, TypeError):
        raise CommerceError('ORDER_NOT_FOUND',404)
    suffix = ' FOR UPDATE' if lock else ''
    order = conn.execute('SELECT * FROM orders WHERE id=%s AND user_id=%s' + suffix,
                         (order_id,user_id)).fetchone()
    if not order:
        raise CommerceError('ORDER_NOT_FOUND',404)
    return advance_order(conn,order,now)


def track_order(user_id, order_id, clock=utc_now):
    with connect() as conn:
        lock_user(conn,user_id)
        order = order_record(conn,user_id,order_id,clock(),True)
        history = conn.execute('SELECT status,changed_at FROM order_status_history WHERE order_id=%s ORDER BY changed_at,id',
                               (order['id'],)).fetchall()
        return {'order_id':str(order['id']),'status':order['status'].upper(),
                'total_rupees':order['total_rupees'],'estimated_delivery_minutes':order['estimated_eta_minutes'],
                'delivery_address':order['delivery_address'],'items':order['snapshot']['items'],
                'history':[{'status':entry['status'].upper(),'at':entry['changed_at'].isoformat()} for entry in history],
                'simulation':True}


def track_order_by_operation(user_id, operation_id, clock=utc_now):
    try:
        reference = uuid.UUID(str(operation_id))
    except (ValueError, TypeError, AttributeError):
        raise CommerceError('INVALID_OPERATION_REFERENCE', 400)
    with connect() as conn:
        row = conn.execute('SELECT id FROM orders WHERE preview_id=%s AND user_id=%s',
                           (reference, user_id)).fetchone()
    if not row:
        return {'status':'NOT_PLACED','operation_id':str(reference),'simulation':True}
    return track_order(user_id, row['id'], clock)


def cancel_order(user_id, order_id, clock=utc_now):
    now = clock()
    with connect() as conn:
        lock_user(conn,user_id)
        order = order_record(conn,user_id,order_id,now,True)
        if order['status'] not in ('placed','accepted'):
            raise CommerceError('CANCELLATION_WINDOW_CLOSED',409)
        conn.execute("UPDATE orders SET status='cancelled' WHERE id=%s", (order['id'],))
        conn.execute('INSERT INTO order_status_history(order_id,status,changed_at) VALUES (%s,%s,%s)',
                     (order['id'],'cancelled',now))
        return {'order_id':str(order['id']),'status':'CANCELLED','simulation':True}
