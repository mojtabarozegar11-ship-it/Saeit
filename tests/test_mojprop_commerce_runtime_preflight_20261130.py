import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.mojprop_commerce_runtime_preflight_20261130 import (
    _configure_read_only_sqlite_alias,
    _database_identity,
    _physical_database_identity,
    _read_applied_migrations,
)


class FakeCursor:
    def __init__(self, rows=()):
        self.rows = rows
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, query, params=None):
        self.executed.append((query, params))

    def fetchall(self):
        return list(self.rows)

    def fetchone(self):
        return self.rows[0] if self.rows else None


class FakeIntrospection:
    def __init__(self, tables):
        self.tables = tables

    def table_names(self, cursor):
        return list(self.tables)


class FakeOperations:
    @staticmethod
    def quote_name(name):
        return '"' + name + '"'


class FakeConnection:
    def __init__(self, tables=(), rows=(), vendor="sqlite"):
        self.fake_cursor = FakeCursor(rows)
        self.introspection = FakeIntrospection(tables)
        self.ops = FakeOperations()
        self.vendor = vendor

    def cursor(self):
        return self.fake_cursor


class MojPropRuntimePreflightTests(unittest.TestCase):

    def test_missing_sqlite_file_is_rejected_without_creating_it(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.sqlite3"
            config = {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": str(missing),
            }
            with self.assertRaises(RuntimeError):
                _configure_read_only_sqlite_alias(config)
            self.assertFalse(missing.exists())

    def test_existing_sqlite_file_is_opened_with_mode_ro_and_rejects_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "existing.sqlite3"
            with sqlite3.connect(database) as connection:
                connection.execute("CREATE TABLE probe (value TEXT)")
            config = {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": str(database),
            }
            _configure_read_only_sqlite_alias(config)
            self.assertTrue(config["NAME"].startswith("file:"))
            self.assertIn("mode=ro", config["NAME"])
            self.assertIs(config["OPTIONS"]["uri"], True)
            with sqlite3.connect(config["NAME"], uri=True) as connection:
                with self.assertRaises(sqlite3.OperationalError):
                    connection.execute("CREATE TABLE forbidden (value TEXT)")

    def test_sqlite_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "real.sqlite3"
            with sqlite3.connect(database):
                pass
            link = Path(directory) / "linked.sqlite3"
            link.symlink_to(database)
            config = {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": str(link),
            }
            with self.assertRaises(RuntimeError):
                _configure_read_only_sqlite_alias(config)

    def test_server_database_backend_fails_closed_before_connection(self):
        config = {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": "mojprop",
            "HOST": "db.internal",
        }
        with self.assertRaises(RuntimeError):
            _configure_read_only_sqlite_alias(config)
        self.assertEqual(config["NAME"], "mojprop")

    def test_database_identity_ignores_credentials(self):
        default = {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": "factory",
            "HOST": "DB.INTERNAL.",
            "PORT": "5432",
            "USER": "factory_user",
            "PASSWORD": "do-not-print",
            "OPTIONS": {"sslmode": "require"},
        }
        same_database_different_login = dict(
            default, USER="mojprop_user", PASSWORD="different-secret"
        )
        self.assertEqual(
            _database_identity(default),
            _database_identity(same_database_different_login),
        )

    def test_different_database_name_is_not_same_identity(self):
        default = {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": "factory",
            "HOST": "db",
            "PORT": "5432",
        }
        tenant = dict(default, NAME="mojprop")
        self.assertNotEqual(_database_identity(default), _database_identity(tenant))

    def test_sqlite_physical_identity_uses_read_only_pragma(self):
        connection = FakeConnection(rows=[(0, "main", "/srv/db/mojprop.sqlite3")])
        identity = _physical_database_identity(connection)
        self.assertEqual(identity[0], "sqlite")
        self.assertTrue(identity[1].endswith("/srv/db/mojprop.sqlite3"))
        self.assertEqual(
            connection.fake_cursor.executed,
            [("PRAGMA database_list", None)],
        )

    def test_unknown_database_backend_fails_closed(self):
        connection = FakeConnection(vendor="oracle")
        self.assertIsNone(_physical_database_identity(connection))
        self.assertEqual(connection.fake_cursor.executed, [])

    def test_missing_migration_table_is_reported_without_creating_it(self):
        connection = FakeConnection({"mojprop_commerce_buyer"})
        result = _read_applied_migrations(connection, "mojprop_commerce")
        self.assertIsNone(result)
        self.assertEqual(connection.fake_cursor.executed, [])

    def test_existing_migration_table_is_read_with_select_only(self):
        connection = FakeConnection(
            {"django_migrations", "mojprop_commerce_buyer"},
            [("mojprop_commerce", "0001_initial")],
        )
        result = _read_applied_migrations(connection, "mojprop_commerce")
        self.assertEqual(result, {("mojprop_commerce", "0001_initial")})
        self.assertEqual(
            connection.fake_cursor.executed,
            [
                (
                    'SELECT app, name FROM "django_migrations" WHERE app = %s',
                    ["mojprop_commerce"],
                )
            ],
        )


if __name__ == "__main__":
    unittest.main()
