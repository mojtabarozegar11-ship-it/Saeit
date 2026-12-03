"""Dedicated CI settings for real MariaDB-backed MojProp integration tests.

This module inherits the isolated SQLite test settings for the default database,
then replaces only the mojprop alias with an ephemeral CI MariaDB service.
Never use these settings against production credentials or databases.
"""
import os

from .test_settings import *  # noqa: F401,F403

DATABASES = {
    **DATABASES,
    "mojprop": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": os.environ["MOJPROP_CI_DB_NAME"],
        "USER": os.environ["MOJPROP_CI_DB_USER"],
        "PASSWORD": os.environ["MOJPROP_CI_DB_PASSWORD"],
        "HOST": os.environ.get("MOJPROP_CI_DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("MOJPROP_CI_DB_PORT", "3306"),
        "OPTIONS": {
            "charset": "utf8mb4",
            "connect_timeout": 10,
        },
        "TEST": {
            "CHARSET": "utf8mb4",
        },
    },
}
DATABASE_ROUTERS = ("config.mojprop_db_router.MojPropDatabaseRouter",)
