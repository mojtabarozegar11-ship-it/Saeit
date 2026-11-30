#!/usr/bin/env python3
"""Read-only preflight for the dedicated MojProp commerce database alias.

This deliberately refuses to inspect the default database as a substitute.
It never migrates, writes, prints connection credentials, or changes release flags.
"""
from __future__ import annotations

import json
import os
import sys


def _database_identity(config):
    """Return non-secret configured database identity fields."""
    engine = str(config.get("ENGINE") or "")
    name = str(config.get("NAME") or "")
    host = str(config.get("HOST") or "").strip().lower().rstrip(".")
    port = str(config.get("PORT") or "")
    # Database identity is not a login identity: USER/PASSWORD/OPTIONS are excluded.
    return engine, name, host, port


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
            "default_database_inspected": False,
            "blocking_reason": "Dedicated 'mojprop' database alias is absent; default DB was not queried.",
        }

    if "default" not in settings.DATABASES:
        return {
            "read_only": True,
            "runtime_ready": False,
            "mojprop_alias_configured": True,
            "blocking_reason": "Default database configuration is absent; identity comparison is impossible.",
        }

    alias = connections["mojprop"]
    default_identity = _database_identity(settings.DATABASES["default"])
    mojprop_identity = _database_identity(settings.DATABASES["mojprop"])
    same_as_default = default_identity == mojprop_identity
    app_installed = apps.is_installed("mojprop_commerce")
    if not app_installed:
        return {
            "read_only": True,
            "runtime_ready": False,
            "mojprop_alias_configured": True,
            "mojprop_app_installed": False,
            "configured_database_identity_matches_default": same_as_default,
            "physical_database_identity_verified": False,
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
            "physical_database_identity_verified": False,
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
        and models
        and not missing_tables
        and migration_table_present
        and not missing_migrations
        and expected_migrations
    )
    blockers = []
    if same_as_default:
        blockers.append("MojProp configured database identity matches default.")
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
        "physical_database_identity_verified": False,
        "model_count": len(models),
        "required_table_count": len(required_tables),
        "existing_table_count": len(existing_tables),
        "missing_tables": missing_tables,
        "migration_table_present": migration_table_present,
        "expected_migration_count": len(expected_migrations),
        "applied_migration_count": len(applied_names),
        "missing_migrations": missing_migrations,
        "applied_migrations": applied_names,
        "default_database_inspected": False,
        "blocking_reasons": blockers,
    }


def main():
    report = collect_report()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report.get("runtime_ready") else 2


if __name__ == "__main__":
    sys.exit(main())
