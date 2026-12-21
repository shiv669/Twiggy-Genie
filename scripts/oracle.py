import json
import math
import random
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'src'))
from api import search

source_restaurants = json.loads((root / 'twiggy_genie_v1/restaurants.json').read_text(encoding='utf-8'))
source_dishes = json.loads((root / 'twiggy_genie_v1/dishes.json').read_text(encoding='utf-8'))
restaurant_map = {r['id']:r for r in source_restaurants}


def reference(request):
    places = [r for r in source_restaurants if r['city'] == request['city']]
    position = (sum(r['lat'] for r in places) / len(places), sum(r['lng'] for r in places) / len(places))
    eligible = set()
    for d in source_dishes:
        r = restaurant_map[d['restaurant_id']]
        if r['city'] != request['city'] or not r['is_open']:
            continue
        diet = request['diet']
        if diet == 'jain' and (d['veg_type'] != 'veg' or not d['jain_friendly']):
            continue
        if diet == 'veg' and d['veg_type'] != 'veg':
            continue
        if diet == 'eggetarian' and d['veg_type'] == 'nonveg':
            continue
        if any(a in d['allergens'] for a in request.get('allergens',[])):
            continue
        if d['price'] * request.get('quantity',1) > request.get('budget',999999):
            continue
        if d['spice_level'] > request.get('max_spice',5):
            continue
        if d['prep_minutes'] > request.get('max_prep_minutes',999999):
            continue
        if d['rating'] < request.get('min_rating',0) or r['rating'] < request.get('min_rating',0):
            continue
        if request.get('cuisine','').lower() not in r['cuisine'].lower():
            continue
        a = math.radians(position[0]); b = math.radians(r['lat'])
        da = b-a; db = math.radians(r['lng']-position[1])
        distance = 2*6371.0088*math.asin(min(1,math.sqrt(math.sin(da/2)**2+math.cos(a)*math.cos(b)*math.sin(db/2)**2)))
        eta = d['prep_minutes'] + math.ceil(distance * 3) + 5
        if eta > request.get('max_eta_minutes',999999):
            continue
        eligible.add(d['id'])
    return eligible


randomizer = random.Random(20261227)
cities = sorted({r['city'] for r in source_restaurants})
allergens = ['dairy','egg','gluten','peanut','shellfish','soy','tree_nut']
requests = []
for city in cities:
    for diet in ('veg','jain','eggetarian','nonveg'):
        requests.append({'city':city,'diet':diet,'budget':500,'quantity':1})
for _ in range(176):
    request = {'city':randomizer.choice(cities),'diet':randomizer.choice(('veg','jain','eggetarian','nonveg')),
               'budget':randomizer.choice((0,92,250,500,706,2000)), 'quantity':randomizer.choice((1,2,5)),
               'allergens':randomizer.sample(allergens,randomizer.randrange(0,4)),
               'max_spice':randomizer.randrange(0,6), 'max_eta_minutes':randomizer.choice((0,15,30,60,120))}
    requests.append(request)

mismatches = permitted = rejected = nonempty = 0
for request in requests:
    expected = reference(request)
    actual = {item['dish']['id'] for item in search(request)}
    if actual:
        nonempty += 1
    if actual != expected:
        mismatches += 1
        permitted += len(actual - expected)
        rejected += len(expected - actual)
duplicate_groups = {}
for dish in source_dishes:
    duplicate_groups.setdefault((dish['restaurant_id'],dish['name']),set()).add(dish['id'])
duplicates = sum(len(group)>1 for group in duplicate_groups.values())
print(json.dumps({'comparisons':len(requests),'mismatched_candidate_sets':mismatches,
                  'incorrectly_permitted_dishes':permitted,'incorrectly_rejected_dishes':rejected,
                  'nonempty_requests':nonempty,'duplicate_name_groups_with_distinct_ids':duplicates},indent=2))
if mismatches or not nonempty:
    raise SystemExit(1)
