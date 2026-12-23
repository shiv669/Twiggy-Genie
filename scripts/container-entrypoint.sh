#!/bin/sh
set -eu

if [ -n "${MIGRATION_DATABASE_URL:-}" ]; then
    runtime_database_url="$DATABASE_URL"
    export DATABASE_URL="$MIGRATION_DATABASE_URL"
    python /app/scripts/release_database.py
    export DATABASE_URL="$runtime_database_url"
    unset MIGRATION_DATABASE_URL TWIGGY_APP_PASSWORD TWIGGY_OLD_APP_PASSWORD runtime_database_url
fi

exec python -m uvicorn server:app --app-dir /app/src --host 0.0.0.0 \
    --port "${PORT:-8000}" --workers 1 --no-access-log
