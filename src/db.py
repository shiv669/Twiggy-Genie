import os
import psycopg
from psycopg.rows import dict_row


def connect():
    options = {'row_factory': dict_row, 'connect_timeout': 5}
    if os.getenv('TWIGGY_ENV') == 'production':
        if not os.getenv('DATABASE_URL'):
            raise RuntimeError('DATABASE_URL is required in production')
        certificate = os.getenv('PGSSLROOTCERT', '/app/certs/rds-ap-southeast-2.crt')
        return psycopg.connect(os.environ['DATABASE_URL'], sslmode='verify-full',
                               sslrootcert=certificate, **options)
    if os.getenv('DATABASE_URL'):
        return psycopg.connect(os.environ['DATABASE_URL'], **options)
    return psycopg.connect(
        host=os.getenv('PGHOST', '127.0.0.1'),
        port=int(os.getenv('PGPORT', '55432')),
        user=os.getenv('PGUSER', 'twiggy'),
        password=os.getenv('PGPASSWORD'),
        dbname=os.getenv('PGDATABASE', 'postgres'),
        **options,
    )


def rows(table):
    if table not in {'restaurants', 'dishes'}:
        raise ValueError('Unsupported catalogue table')
    with connect() as conn:
        return conn.execute(f'SELECT * FROM {table}').fetchall()
