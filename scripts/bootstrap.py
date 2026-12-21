"""One-time private database initialization using a temporary master connection."""
import os
import runpy
import sys
from pathlib import Path

from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from db import connect
from migrate import apply_migrations


def main():
    role = os.getenv('TWIGGY_APP_USER', 'twiggy_app')
    password = os.getenv('TWIGGY_APP_PASSWORD')
    if not password or len(password) < 32 or role != 'twiggy_app':
        raise RuntimeError('A strong TWIGGY_APP_PASSWORD and the dedicated twiggy_app role are required')
    apply_migrations()
    runpy.run_path(str(ROOT / 'scripts' / 'seed.py'), run_name='__main__')
    with connect() as connection:
        connection.execute('SELECT pg_advisory_lock(%s)', (901204682752,))
        connection.commit()
        try:
            found = connection.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', (role,)).fetchone()
            if not found:
                connection.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {}').format(
                    sql.Identifier(role), sql.Literal(password)))
            else:
                connection.execute(sql.SQL('ALTER ROLE {} PASSWORD {}').format(
                    sql.Identifier(role), sql.Literal(password)))
            connection.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(
                sql.Identifier(connection.info.dbname), sql.Identifier(role)))
            connection.execute(sql.SQL('GRANT USAGE ON SCHEMA public TO {}').format(sql.Identifier(role)))
            connection.execute(sql.SQL('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}').format(
                sql.Identifier(role)))
            connection.execute(sql.SQL('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}').format(
                sql.Identifier(role)))
            restaurants = connection.execute('SELECT count(*) AS n FROM restaurants').fetchone()['n']
            dishes = connection.execute('SELECT count(*) AS n FROM dishes').fetchone()['n']
            users = connection.execute('SELECT count(*) AS n FROM users').fetchone()['n']
            orders = connection.execute('SELECT count(*) AS n FROM orders').fetchone()['n']
            if (restaurants, dishes, users, orders) != (120, 3000, 0, 0):
                raise RuntimeError('Fresh database integrity check failed')
            connection.commit()
            print('BOOTSTRAP_COMPLETE restaurants=120 dishes=3000 users=0 orders=0', flush=True)
        finally:
            connection.rollback()
            connection.execute('SELECT pg_advisory_unlock(%s)', (901204682752,))
            connection.commit()


if __name__ == '__main__':
    main()
