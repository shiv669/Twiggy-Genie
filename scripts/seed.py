import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root / 'src'))
from db import connect

restaurants = json.loads((root / 'twiggy_genie_v1/restaurants.json').read_text(encoding='utf-8'))
dishes = json.loads((root / 'twiggy_genie_v1/dishes.json').read_text(encoding='utf-8'))

restaurant_columns = ('id','name','city','cuisine','description','lat','lng','rating','open_hours','is_open','price_band')
dish_columns = ('id','restaurant_id','name','veg_type','jain_friendly','spice_level','allergens','price','prep_minutes','rating')

restaurant_sql = '''INSERT INTO restaurants(id,name,city,cuisine,description,lat,lng,rating,open_hours,is_open,price_band)
 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
 ON CONFLICT(id) DO UPDATE SET name=EXCLUDED.name,city=EXCLUDED.city,cuisine=EXCLUDED.cuisine,
 description=EXCLUDED.description,lat=EXCLUDED.lat,lng=EXCLUDED.lng,rating=EXCLUDED.rating,
 open_hours=EXCLUDED.open_hours,is_open=EXCLUDED.is_open,price_band=EXCLUDED.price_band'''
dish_sql = '''INSERT INTO dishes(id,restaurant_id,name,veg_type,jain_friendly,spice_level,allergens,price,prep_minutes,rating)
 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
 ON CONFLICT(id) DO UPDATE SET restaurant_id=EXCLUDED.restaurant_id,name=EXCLUDED.name,
 veg_type=EXCLUDED.veg_type,jain_friendly=EXCLUDED.jain_friendly,spice_level=EXCLUDED.spice_level,
 allergens=EXCLUDED.allergens,price=EXCLUDED.price,prep_minutes=EXCLUDED.prep_minutes,rating=EXCLUDED.rating'''

with connect() as conn:
    with conn.cursor() as cursor:
        cursor.executemany(restaurant_sql, [tuple(row[column] for column in restaurant_columns) for row in restaurants])
        cursor.executemany(dish_sql, [tuple(row[column] for column in dish_columns) for row in dishes])
print(f'Seeded {len(restaurants)} restaurants and {len(dishes)} dishes')
