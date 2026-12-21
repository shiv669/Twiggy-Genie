import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from db import rows
from domain import canonical_allergens, eta_minutes, reasons, reference_point


def parse_request(query):
    raw = {k: v[-1] for k, v in parse_qs(query, keep_blank_values=True).items()}
    allowed = {'city','diet','allergens','budget','quantity','max_spice','min_rating','cuisine',
               'max_prep_minutes','max_eta_minutes','lat','lng'}
    if set(raw) - allowed:
        raise ValueError('Unsupported query parameter')
    value = {'city': raw.get('city', 'Bengaluru'), 'diet': raw.get('diet', 'nonveg')}
    if value['diet'] not in ('veg','jain','eggetarian','nonveg'):
        raise ValueError('Invalid diet')
    value['allergens'] = sorted(canonical_allergens(raw.get('allergens', '').split(',') if raw.get('allergens') else []))
    for key in ('budget','quantity','max_spice','max_prep_minutes','max_eta_minutes'):
        if key in raw:
            value[key] = int(raw[key])
            if value[key] < (1 if key == 'quantity' else 0):
                raise ValueError(f'Invalid {key}')
    if value.get('max_spice', 0) > 5:
        raise ValueError('Invalid max_spice')
    if 'min_rating' in raw:
        value['min_rating'] = float(raw['min_rating'])
        if not 0 <= value['min_rating'] <= 5:
            raise ValueError('Invalid min_rating')
    if 'cuisine' in raw:
        value['cuisine'] = raw['cuisine']
    if ('lat' in raw) != ('lng' in raw):
        raise ValueError('Both lat and lng are required')
    if 'lat' in raw:
        value['lat'], value['lng'] = float(raw['lat']), float(raw['lng'])
        if not -90 <= value['lat'] <= 90 or not -180 <= value['lng'] <= 180:
            raise ValueError('Invalid coordinates')
    return value


def search(criteria, restaurant_id=None):
    restaurants = rows('restaurants')
    dishes = rows('dishes')
    by_id = {r['id']: r for r in restaurants}
    location = ((criteria['lat'], criteria['lng']) if 'lat' in criteria else reference_point(restaurants, criteria['city']))
    output = []
    for dish in dishes:
        restaurant = by_id[dish['restaurant_id']]
        if restaurant_id and restaurant['id'] != restaurant_id:
            continue
        if reasons(dish, restaurant, criteria, location):
            continue
        output.append({'restaurant': {'id':restaurant['id'],'name':restaurant['name'],'city':restaurant['city'],
                                      'cuisine':restaurant['cuisine'],'rating':float(restaurant['rating']),
                                      'is_open':restaurant['is_open']},
                       'dish': {'id':dish['id'],'name':dish['name'],'price_rupees':dish['price'],
                                'veg_type':dish['veg_type'],'jain_friendly':dish['jain_friendly'],
                                'allergens':dish['allergens'],'spice_level':dish['spice_level'],
                                'rating':float(dish['rating']),'prep_minutes':dish['prep_minutes']},
                       'eta_minutes':eta_minutes(dish, restaurant, location), 'applicable_constraints':criteria})
    output.sort(key=lambda x: (x['eta_minutes'], x['dish']['price_rupees'], x['dish']['id']))
    return output


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        try:
            if parsed.path == '/health':
                payload = {'status':'ok','database':'postgresql','restaurant_count':len(rows('restaurants'))}
            elif parsed.path == '/api/catalogue/search':
                criteria = parse_request(parsed.query)
                items = search(criteria)
                payload = {'count':len(items),'items':items, 'rejection_reason':None if items else 'NO_MATCHING_DISH'}
            elif parsed.path.startswith('/api/restaurants/') and parsed.path.endswith('/menu'):
                restaurant_id = parsed.path.split('/')[3]
                if restaurant_id not in {r['id'] for r in rows('restaurants')}:
                    return self.send_json(404, {'error':'Restaurant not found'})
                criteria = parse_request(parsed.query)
                items = search(criteria, restaurant_id)
                payload = {'restaurant_id':restaurant_id,'count':len(items),'items':items,
                           'rejection_reason':None if items else 'NO_MATCHING_DISH'}
            else:
                return self.send_json(404, {'error':'Route not found'})
            self.send_json(200, payload)
        except (ValueError, OverflowError) as exc:
            self.send_json(400, {'error':str(exc)})
        except RuntimeError:
            self.send_json(503, {'error':'Database unavailable'})

    def send_json(self, status, payload):
        body = json.dumps(payload, separators=(',', ':')).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', int(os.getenv('PORT','3000'))), Handler).serve_forever()
