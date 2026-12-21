import json
import os
import subprocess


def query(sql):
    proc = subprocess.run(
        ['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-c', sql],
        capture_output=True, text=True,
        env={**os.environ, 'PGHOST': os.getenv('PGHOST', '127.0.0.1'),
             'PGPORT': os.getenv('PGPORT', '55432'), 'PGUSER': os.getenv('PGUSER', 'twiggy'),
             'PGDATABASE': os.getenv('PGDATABASE', 'postgres')},
    )
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip())
    return proc.stdout.strip()


def rows(table):
    return json.loads(query(f"SELECT coalesce(json_agg(t), '[]'::json) FROM {table} t"))
