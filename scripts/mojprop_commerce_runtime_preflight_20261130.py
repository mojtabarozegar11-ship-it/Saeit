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
    """Return non-secret identity fields only; never expose passwords/options."""
    return tuple(
        str(config.get(key) or "")
        for key in ("ENGINE", "NAME", "HOST", "PORT", "USER")
    )


def collect_report():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        import django
        django.setup()
        from django.apps import apps
        from django.conf import settings
        from django.db import connections
        from django.db.migrations.recorder import MigrationRecorder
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
            "database_identity_matches_default": same_as_default,
            "blocking_reason": "mojprop_commerce is not installed in this runtime.",
        }

    from django.apps import apps as django_apps
    models = list(django_apps.get_app_config("mojprop_commerce").get_models())
    with alias.cursor() as cursor:
        tables = set(alias.introspection.table_names(cursor))
    required_tables = {model._meta.db_table for model in models}
    existing_tables = required_tables & tables
    applied = MigrationRecorder(alias).applied_migrations()
    app_migrations = sorted(name for app, name in applied if app == "mojprop_commerce")
    missing_tables = sorted(required_tables - tables)
    return {
        "read_only": True,
        "runtime_ready": bool(
            not same_as_default and models and not missing_tables and app_migrations
        ),
        "mojprop_alias_configured": True,
        "mojprop_app_installed": True,
        "database_alias": "mojprop",
        "database_vendor": alias.vendor,
        "database_identity_matches_default": same_as_default,
        "model_count": len(models),
        "required_table_count": len(required_tables),
        "existing_table_count": len(existing_tables),
        "missing_tables": missing_tables,
        "applied_migration_count": len(app_migrations),
        "applied_migrations": app_migrations,
        "default_database_inspected": False,
        "blocking_reason": (
            "MojProp alias points to the same configured database identity as default."
            if same_as_default else
            "Required MojProp tables or migrations are missing."
            if missing_tables or not app_migrations else None
        ),
    }


def main():
    report = collect_report()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report.get("runtime_ready") else 2


if __name__ == "__main__":
    sys.exit(main())
