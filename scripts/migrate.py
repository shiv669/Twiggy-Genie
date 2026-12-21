"""Apply checked-in SQL files once, with a PostgreSQL advisory lock."""
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from db import connect

ROOT = Path(__file__).resolve().parents[1]
LOCK = 901204682752


def apply_migrations():
    with connect() as connection:
        connection.execute('SELECT pg_advisory_lock(%s)', (LOCK,))
        connection.commit()
        try:
            connection.execute('CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())')
            connection.commit()
            applied = []
            for path in sorted((ROOT / 'migrations').glob('[0-9][0-9][0-9]_*.sql')):
                source = path.read_text(encoding='utf-8')
                digest = hashlib.sha256(source.encode()).hexdigest()
                statements = source.strip()
                if statements.upper().startswith('BEGIN;'):
                    statements = statements[6:].strip()
                if statements.upper().endswith('COMMIT;'):
                    statements = statements[:-7].strip()
                with connection.transaction():
                    prior = connection.execute('SELECT sha256 FROM schema_migrations WHERE name=%s', (path.name,)).fetchone()
                    if prior:
                        if prior['sha256'] != digest:
                            raise RuntimeError(f'Migration checksum changed: {path.name}')
                    else:
                        connection.execute(statements)
                        connection.execute('INSERT INTO schema_migrations(name,sha256) VALUES (%s,%s)', (path.name,digest))
                applied.append(path.name)
            print('MIGRATIONS_OK ' + ','.join(applied), flush=True)
        finally:
            connection.execute('SELECT pg_advisory_unlock(%s)', (LOCK,))
            connection.commit()


if __name__ == '__main__':
    apply_migrations()
