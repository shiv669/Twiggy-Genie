import json
import os
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
restaurants = json.loads((root / 'twiggy_genie_v1/restaurants.json').read_text(encoding='utf-8'))
dishes = json.loads((root / 'twiggy_genie_v1/dishes.json').read_text(encoding='utf-8'))


def literal(value):
    if value is None:
        return 'NULL'
    if isinstance(value, bool):
        return 'TRUE' if value else 'FALSE'
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return 'ARRAY[' + ','.join(literal(v) for v in value) + ']::text[]'
    return "'" + str(value).replace("'", "''") + "'"


def insert(table, item):
    cols = ','.join(item)
    values = ','.join(literal(v) for v in item.values())
    updates = ','.join(f'{key}=EXCLUDED.{key}' for key in item if key != 'id')
    return f'INSERT INTO {table} ({cols}) VALUES ({values}) ON CONFLICT(id) DO UPDATE SET {updates};\n'


sql = 'BEGIN;\n' + ''.join(insert('restaurants', item) for item in restaurants)
sql += ''.join(insert('dishes', item) for item in dishes) + 'COMMIT;\n'
env = {**os.environ, 'PGHOST': os.getenv('PGHOST', '127.0.0.1'), 'PGPORT': os.getenv('PGPORT', '55432'), 'PGUSER': os.getenv('PGUSER', 'twiggy'), 'PGDATABASE': os.getenv('PGDATABASE', 'postgres')}
result = subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1'], input=sql, text=True, capture_output=True, env=env)
if result.returncode:
    raise SystemExit(result.stderr)
print(f'Seeded {len(restaurants)} restaurants and {len(dishes)} dishes')
