import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

root = Path(__file__).resolve().parents[1] / 'twiggy_genie_v1'
files = [root / name for name in ('restaurants.json', 'restaurants.csv', 'dishes.json', 'dishes.csv')]
restaurants = json.loads(files[0].read_text(encoding='utf-8'))
dishes = json.loads(files[2].read_text(encoding='utf-8'))
errors = []


def check(condition, message):
    if not condition:
        errors.append(message)


def csv_rows(path, booleans, integers, decimals):
    with path.open(newline='', encoding='utf-8-sig') as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        for field in booleans:
            check(row[field] in ('True', 'False'), f'{path.name}: invalid boolean {field}')
            row[field] = row[field] == 'True'
        for field in integers:
            try:
                row[field] = int(row[field])
            except ValueError:
                errors.append(f'{path.name}: invalid integer {field}')
        for field in decimals:
            try:
                row[field] = float(row[field])
            except ValueError:
                errors.append(f'{path.name}: invalid decimal {field}')
        if 'allergens' in row:
            row['allergens'] = row['allergens'].split(';') if row['allergens'] else []
    return rows


csv_restaurants = csv_rows(files[1], ['is_open'], ['price_band'], ['lat', 'lng', 'rating'])
csv_dishes = csv_rows(files[3], ['jain_friendly'], ['spice_level', 'price', 'prep_minutes'], ['rating'])
check(restaurants == csv_restaurants, 'restaurant JSON/CSV mismatch')
check(dishes == csv_dishes, 'dish JSON/CSV mismatch')
check(len(restaurants) == len({r['id'] for r in restaurants}), 'duplicate restaurant ID')
check(len(dishes) == len({d['id'] for d in dishes}), 'duplicate dish ID')
restaurant_ids = {r['id'] for r in restaurants}
allergens = set()
for r in restaurants:
    check(all(k in r and r[k] not in (None, '') for k in ('id','name','city','cuisine','description','lat','lng','rating','open_hours','is_open','price_band')), f"missing restaurant field: {r.get('id')}")
    check(isinstance(r['is_open'], bool) and isinstance(r['price_band'], int) and 1 <= r['price_band'] <= 4, f"restaurant type/range: {r['id']}")
    check(-90 <= r['lat'] <= 90 and -180 <= r['lng'] <= 180 and 0 <= r['rating'] <= 5, f"restaurant coordinate/rating: {r['id']}")
    match = re.fullmatch(r'(\d\d):(\d\d)-(\d\d):(\d\d)', r['open_hours'])
    check(bool(match) and int(match[1]) < 24 and int(match[2]) < 60 and int(match[3]) < 24 and int(match[4]) < 60, f"restaurant hours: {r['id']}")
for d in dishes:
    check(all(k in d and d[k] not in (None, '') for k in ('id','restaurant_id','name','veg_type','jain_friendly','spice_level','allergens','price','prep_minutes','rating')), f"missing dish field: {d.get('id')}")
    check(d['restaurant_id'] in restaurant_ids, f"missing restaurant FK: {d['id']}")
    check(d['veg_type'] in {'veg','egg','nonveg'} and isinstance(d['jain_friendly'], bool), f"invalid diet: {d['id']}")
    check(type(d['spice_level']) is int and 0 <= d['spice_level'] <= 5, f"invalid spice: {d['id']}")
    check(type(d['price']) is int and 0 <= d['price'] <= 100000, f"invalid price: {d['id']}")
    check(type(d['prep_minutes']) is int and 0 <= d['prep_minutes'] <= 1440 and 0 <= d['rating'] <= 5, f"dish timing/rating: {d['id']}")
    check(isinstance(d['allergens'], list) and all(isinstance(x, str) and x for x in d['allergens']), f"invalid allergens: {d['id']}")
    allergens.update(d['allergens'])
check(allergens <= {'dairy','peanut','tree_nut','soy','gluten','egg','fish','shellfish','sesame'}, 'unknown catalogue allergen')
names = Counter((d['restaurant_id'], d['name']) for d in dishes)
digest = hashlib.sha256()
for path in files:
    digest.update(path.name.encode()); digest.update(b'\0'); digest.update(path.read_bytes())
report = {'restaurants':len(restaurants),'dishes':len(dishes),'cities':sorted({r['city'] for r in restaurants}),
          'closed_restaurants':sum(not r['is_open'] for r in restaurants),
          'duplicate_restaurant_dish_name_groups':sum(n > 1 for n in names.values()),
          'diet_counts':dict(Counter(d['veg_type'] for d in dishes)),
          'jain_friendly':sum(d['jain_friendly'] for d in dishes),
          'allergens':sorted(allergens), 'spice_range':[min(d['spice_level'] for d in dishes),max(d['spice_level'] for d in dishes)],
          'price_range':[min(d['price'] for d in dishes),max(d['price'] for d in dishes)],
          'sha256':digest.hexdigest(),'errors':errors}
print(json.dumps(report, indent=2))
if errors:
    raise SystemExit(1)
