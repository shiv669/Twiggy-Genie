"""Apply the locked release migrations and rotate the restricted runtime role."""

import os
import sys
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from db import connect
from migrate import apply_migrations


def _connect_as(user, password):
    dsn = make_conninfo(os.environ["DATABASE_URL"], user=user, password=password)
    options = {"connect_timeout": 8}
    if os.getenv("TWIGGY_ENV") == "production":
        options.update(sslmode="verify-full",
                       sslrootcert=os.getenv("PGSSLROOTCERT", "/app/certs/rds-ap-southeast-2.crt"))
    return psycopg.connect(dsn, **options)


def _authenticates(user, password):
    try:
        with _connect_as(user, password) as connection:
            connection.execute("SELECT 1").fetchone()
        return True
    except psycopg.Error as exc:
        if exc.sqlstate == "28P01" or "password authentication failed" in str(exc).casefold():
            return False
        raise


def _migration_failure_kind(exc):
    text = str(exc).casefold()
    state = getattr(exc, "sqlstate", None)
    if state == "28P01" or "password authentication failed" in text:
        return "database_authentication"
    if state == "42501" or "permission denied" in text:
        return "database_permission"
    if "certificate verify" in text or "ssl" in text:
        return "database_tls"
    if "timeout" in text or "could not translate host" in text or "connection refused" in text:
        return "database_connectivity"
    return "migration_or_database"


def release():
    role = "twiggy_app"
    password = os.environ.get("TWIGGY_APP_PASSWORD", "")
    old_password = os.environ.get("TWIGGY_OLD_APP_PASSWORD", "")
    if len(password) < 32 or not old_password or password == old_password:
        raise RuntimeError("new and previous runtime credentials are required for rotation")

    print("RELEASE_STEP stage=migrations status=begin", flush=True)
    try:
        apply_migrations()
    except Exception as exc:
        print("RELEASE_STEP stage=migrations status=failed category=" + _migration_failure_kind(exc), flush=True)
        raise RuntimeError("locked migration execution failed") from None
    print("RELEASE_STEP stage=migrations status=complete", flush=True)
    with connect() as conn:
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone()
        print("RELEASE_STEP stage=runtime_role status=" + ("existing" if exists else "create"), flush=True)
        if exists:
            attributes = conn.execute(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication "
                "FROM pg_roles WHERE rolname=%s", (role,),
            ).fetchone()
            if any(attributes.values()):
                raise RuntimeError("runtime database role has elevated attributes")
            # Rotate through the existing login itself. PostgreSQL lets a role
            # change its own password; this avoids assuming master-role ADMIN
            # membership for a role created by an earlier deployment.
            if not _authenticates(role, password):
                print("RELEASE_STEP stage=runtime_rotation status=begin", flush=True)
                with _connect_as(role, old_password) as app_conn:
                    app_conn.execute(sql.SQL("ALTER ROLE {} WITH PASSWORD {}")
                                     .format(sql.Identifier(role), sql.Literal(password)))
                    app_conn.commit()
                print("RELEASE_STEP stage=runtime_rotation status=complete", flush=True)
            else:
                print("RELEASE_STEP stage=runtime_rotation status=already_applied", flush=True)
        else:
            conn.execute(sql.SQL("CREATE ROLE {} WITH LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT")
                         .format(sql.Identifier(role), sql.Literal(password)))
        conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}")
                     .format(sql.Identifier(conn.info.dbname), sql.Identifier(role)))
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}")
                     .format(sql.Identifier(role)))
        conn.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}")
                     .format(sql.Identifier(role)))
        conn.execute(sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}")
                     .format(sql.Identifier(role)))
        conn.commit()
        counts = conn.execute("SELECT (SELECT count(*) FROM restaurants) AS restaurants, "
                              "(SELECT count(*) FROM dishes) AS dishes, "
                              "(SELECT count(*) FROM users) AS users, "
                              "(SELECT count(*) FROM orders) AS orders").fetchone()
        if (counts["restaurants"], counts["dishes"]) != (120, 3000):
            raise RuntimeError("catalogue preservation check failed")

    with _connect_as(role, password) as app_conn:
        app_conn.execute("SELECT count(*) FROM restaurants").fetchone()
    print("RELEASE_STEP stage=runtime_auth status=verified", flush=True)

    try:
        with _connect_as(role, old_password):
            raise RuntimeError("previous runtime credential still authenticates")
    except psycopg.Error as exc:
        rejected = exc.sqlstate == "28P01" or "password authentication failed" in str(exc).casefold()
        if not rejected:
            raise RuntimeError("previous credential rejection was inconclusive") from None

    with connect() as conn:
        conn.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                     "WHERE usename=%s AND pid<>pg_backend_pid()", (role,))
        conn.commit()
        survivors = conn.execute("SELECT count(*) AS n FROM pg_stat_activity "
                                 "WHERE usename=%s", (role,)).fetchone()["n"]
        if survivors:
            raise RuntimeError("previous application sessions remain connected")
    print("RELEASE_DATABASE_OK restaurants=120 dishes=3000 runtime_auth=ok old_auth=rejected old_sessions=0 "
          f"users={counts['users']} orders={counts['orders']}", flush=True)


if __name__ == "__main__":
    release()
