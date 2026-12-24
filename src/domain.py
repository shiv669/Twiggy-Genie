import math

ALIASES = {'milk': 'dairy', 'lactose': 'dairy', 'peanuts': 'peanut',
           'nuts': 'tree_nut', 'treenut': 'tree_nut', 'soybean': 'soy',
           'wheat': 'gluten', 'eggs': 'egg', 'fish': 'fish', 'shellfish': 'shellfish'}
KNOWN = {'dairy', 'peanut', 'tree_nut', 'soy', 'gluten', 'egg', 'fish', 'shellfish', 'sesame'}


def canonical_allergens(items):
    result = set()
    for item in items:
        key = item.lower().strip().replace('-', '_').replace(' ', '_')
        if key == 'nuts':
            result.update(('peanut', 'tree_nut'))
            continue
        key = ALIASES.get(key, key)
        if key not in KNOWN:
            raise ValueError(f'Unsupported allergen: {item}')
        result.add(key)
    return result


def reference_point(restaurants, city):
    points = [(float(r['lat']), float(r['lng'])) for r in restaurants if r['city'].lower() == city.lower()]
    if not points:
        raise ValueError('Unknown city')
    return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))


def eta_minutes(dish, restaurant, location):
    lat1, lon1 = map(math.radians, location)
    lat2, lon2 = map(math.radians, (float(restaurant['lat']), float(restaurant['lng'])))
    delta_lat, delta_lon = lat2 - lat1, lon2 - lon1
    arc = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    km = 6371.0088 * 2 * math.asin(min(1, math.sqrt(arc)))
    return int(dish['prep_minutes']) + math.ceil(km * 3) + 5


def reasons(dish, restaurant, request, location):
    issues = []
    if restaurant['city'].lower() != request['city'].lower():
        issues.append('CITY_MISMATCH')
    if not restaurant['is_open']:
        issues.append('RESTAURANT_CLOSED')
    diet = request.get('diet', 'nonveg')
    kind = dish['veg_type']
    if ((diet in ('veg', 'jain') and kind != 'veg') or
            (diet == 'eggetarian' and kind == 'nonveg') or
            (diet == 'jain' and not dish['jain_friendly'])):
        issues.append('DIET_CONFLICT')
    try:
        dish_allergens = canonical_allergens(dish['allergens'])
    except ValueError:
        issues.append('UNKNOWN_ALLERGEN')
        dish_allergens = set()
    if dish_allergens & canonical_allergens(request.get('allergens', [])):
        issues.append('ALLERGEN_CONFLICT')
    if request.get('budget') is not None and int(dish['price']) * request.get('quantity', 1) > request['budget']:
        issues.append('BUDGET_EXCEEDED')
    if request.get('min_rating') is not None and (float(dish['rating']) < request['min_rating'] or float(restaurant['rating']) < request['min_rating']):
        issues.append('RATING_BELOW_MINIMUM')
    if request.get('cuisine') and request['cuisine'].lower() not in restaurant['cuisine'].lower():
        issues.append('CUISINE_MISMATCH')
    if request.get('max_spice') is not None and int(dish['spice_level']) > request['max_spice']:
        issues.append('SPICE_EXCEEDED')
    if request.get('max_prep_minutes') is not None and int(dish['prep_minutes']) > request['max_prep_minutes']:
        issues.append('PREP_TIME_EXCEEDED')
    if request.get('max_eta_minutes') is not None and eta_minutes(dish, restaurant, location) > request['max_eta_minutes']:
        issues.append('ETA_EXCEEDED')
    return issues
