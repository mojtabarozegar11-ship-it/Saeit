#!/usr/bin/env python3
"""Read-only preflight for the dedicated MojProp commerce database alias.

This deliberately refuses to inspect the default database as a substitute.
It never migrates, writes, prints connection credentials, or changes release flags.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.parse import quote


def _database_identity(config):
    """Return non-secret configured database identity fields."""
    engine = str(config.get("ENGINE") or "")
    name = str(config.get("NAME") or "")
    host = str(config.get("HOST") or "").strip().lower().rstrip(".")
    port = str(config.get("PORT") or "")
    # Database identity is not a login identity: USER/PASSWORD/OPTIONS are excluded.
    return engine, name, host, port


def _configure_read_only_sqlite_alias(config):
    """Convert an existing SQLite file to a genuine mode=ro URI before connect.

    Server databases are deliberately rejected until a backend-specific
    read-only transaction adapter is implemented and independently tested.
    """
    engine = str(config.get("ENGINE") or "")
    if not engine.endswith("sqlite3"):
        raise RuntimeError("backend_read_only_adapter_unavailable")
    raw_name = config.get("NAME")
    if not isinstance(raw_name, str) or not raw_name or raw_name == ":memory:":
        raise RuntimeError("sqlite_database_file_required")
    path = Path(raw_name)
    if not path.is_absolute():
        raise RuntimeError("sqlite_absolute_path_required")
    try:
        if path.is_symlink() or not path.is_file():
            raise RuntimeError("sqlite_existing_regular_file_required")
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise RuntimeError("sqlite_file_preflight_failed") from exc
    # URI mode=ro prevents SQLite from creating a missing database or writing
    # to the database file. Never pass an unescaped filesystem path as a URI.
    config["NAME"] = "file:" + quote(str(resolved), safe="/") + "?mode=ro"
    options = dict(config.get("OPTIONS") or {})
    options["uri"] = True
    config["OPTIONS"] = options


def _physical_database_identity(connection):
    """Return a read-only backend identity; unknown or ephemeral DBs fail closed."""
    with connection.cursor() as cursor:
        if connection.vendor == "sqlite":
            cursor.execute("PRAGMA database_list")
            rows = cursor.fetchall()
            main = next((row for row in rows if row[1] == "main"), None)
            if not main or not main[2]:
                return None
            return ("sqlite", os.path.realpath(main[2]))
        if connection.vendor == "postgresql":
            cursor.execute(
                "SELECT current_database(), "
                "COALESCE(inet_server_addr()::text, ''), "
                "COALESCE(inet_server_port()::text, '')"
            )
            row = cursor.fetchone()
            return ("postgresql",) + tuple(str(value or "") for value in row) if row else None
        if connection.vendor == "mysql":
            cursor.execute("SELECT DATABASE(), @@hostname, @@port")
            row = cursor.fetchone()
            return ("mysql",) + tuple(str(value or "") for value in row) if row else None
    return None


def _read_applied_migrations(connection, app_label):
    """Read migration rows without MigrationRecorder's ensure_schema side effect."""
    with connection.cursor() as cursor:
        tables = set(connection.introspection.table_names(cursor))
        if "django_migrations" not in tables:
            return None
        table = connection.ops.quote_name("django_migrations")
        cursor.execute(
            f"SELECT app, name FROM {table} WHERE app = %s",
            [app_label],
        )
        return set(cursor.fetchall())


def collect_report():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        import django
        django.setup()
        from django.apps import apps
        from django.conf import settings
        from django.db import connections
        from django.db.migrations.loader import MigrationLoader
    except Exception as exc:
        return {
            "read_only": True,
            "runtime_ready": False,
            "blocking_reason": "Django runtime could not initialize: " + type(exc).__name__,
        }

    if "mojprop" not in settings.DATABASES:
        return {
            "read_only": True,
            "runtime_ready": False,
            "mojprop_alias_configured": False,
            "default_database_identity_checked_read_only": False,
            "blocking_reason": "Dedicated 'mojprop' database alias is absent; default DB was not queried.",
        }

    if "default" not in settings.DATABASES:
        return {
            "read_only": True,
            "runtime_ready": False,
            "mojprop_alias_configured": True,
            "blocking_reason": "Default database configuration is absent; identity comparison is impossible.",
        }

    try:
        # Configure both connections before either lazy Django connection opens.
        # Fail closed for PostgreSQL/MySQL until their read-only transaction
        # adapters have backend-specific tests; never inspect them optimistically.
        _configure_read_only_sqlite_alias(settings.DATABASES["default"])
        _configure_read_only_sqlite_alias(settings.DATABASES["mojprop"])
    except Exception as exc:
        return {
            "read_only": True,
            "runtime_ready": False,
            "mojprop_alias_configured": True,
            "blocking_reason": "Backend-enforced read-only connection unavailable: " + type(exc).__name__,
        }

    alias = connections["mojprop"]
    default_identity = _database_identity(settings.DATABASES["default"])
    mojprop_identity = _database_identity(settings.DATABASES["mojprop"])
    same_as_default = default_identity == mojprop_identity
    try:
        # Read-only identity probes against both aliases; neither is used as a fallback.
        default_physical_identity = _physical_database_identity(connections["default"])
        mojprop_physical_identity = _physical_database_identity(alias)
        physical_identity_verified = bool(
            default_physical_identity is not None
            and mojprop_physical_identity is not None
            and default_physical_identity != mojprop_physical_identity
        )
        same_physical_database = bool(
            default_physical_identity is not None
            and mojprop_physical_identity is not None
            and default_physical_identity == mojprop_physical_identity
        )
    except Exception:
        physical_identity_verified = False
        same_physical_database = False
    app_installed = apps.is_installed("mojprop_commerce")
    if not app_installed:
        return {
            "read_only": True,
            "runtime_ready": False,
            "mojprop_alias_configured": True,
            "mojprop_app_installed": False,
            "configured_database_identity_matches_default": same_as_default,
            "physical_database_identity_verified": physical_identity_verified,
            "blocking_reason": "mojprop_commerce is not installed in this runtime.",
        }

    try:
        models = list(apps.get_app_config("mojprop_commerce").get_models())
        with alias.cursor() as cursor:
            tables = set(alias.introspection.table_names(cursor))
        required_tables = {model._meta.db_table for model in models}
        existing_tables = required_tables & tables
        # MigrationLoader(None) reads migration files only; it does not connect to a DB.
        loader = MigrationLoader(None, ignore_no_migrations=True)
        expected_migrations = {
            key for key in loader.disk_migrations if key[0] == "mojprop_commerce"
        }
        applied_migrations = _read_applied_migrations(alias, "mojprop_commerce")
    except Exception as exc:
        return {
            "read_only": True,
            "runtime_ready": False,
            "mojprop_alias_configured": True,
            "mojprop_app_installed": True,
            "configured_database_identity_matches_default": same_as_default,
            "physical_database_identity_verified": physical_identity_verified,
            "blocking_reason": "Read-only MojProp inspection failed: " + type(exc).__name__,
        }

    if applied_migrations is None:
        applied_migrations = set()
        migration_table_present = False
    else:
        migration_table_present = True
    missing_tables = sorted(required_tables - tables)
    missing_migrations = sorted(name for app, name in expected_migrations - applied_migrations)
    applied_names = sorted(name for app, name in applied_migrations)
    runtime_ready = bool(
        not same_as_default
        and physical_identity_verified
        and not same_physical_database
        and models
        and not missing_tables
        and migration_table_present
        and not missing_migrations
        and expected_migrations
    )
    blockers = []
    if same_as_default:
        blockers.append("MojProp configured database identity matches default.")
    if same_physical_database:
        blockers.append("MojProp and default resolve to the same physical database.")
    elif not physical_identity_verified:
        blockers.append("Physical database identity could not be verified read-only for both aliases.")
    if missing_tables:
        blockers.append("Required MojProp tables are missing.")
    if not migration_table_present:
        blockers.append("django_migrations table is absent; it was not created.")
    if missing_migrations:
        blockers.append("Expected MojProp migrations are unapplied.")
    if not expected_migrations:
        blockers.append("No MojProp migration files were discovered.")
    return {
        "read_only": True,
        "runtime_ready": runtime_ready,
        "mojprop_alias_configured": True,
        "mojprop_app_installed": True,
        "database_alias": "mojprop",
        "database_vendor": alias.vendor,
        "configured_database_identity_matches_default": same_as_default,
        "physical_database_identity_verified": physical_identity_verified,
        "model_count": len(models),
        "required_table_count": len(required_tables),
        "existing_table_count": len(existing_tables),
        "missing_tables": missing_tables,
        "migration_table_present": migration_table_present,
        "expected_migration_count": len(expected_migrations),
        "applied_migration_count": len(applied_names),
        "missing_migrations": missing_migrations,
        "applied_migrations": applied_names,
        "default_database_identity_checked_read_only": True,
        "blocking_reasons": blockers,
    }


def main():
    report = collect_report()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report.get("runtime_ready") else 2


if __name__ == "__main__":
    sys.exit(main())
