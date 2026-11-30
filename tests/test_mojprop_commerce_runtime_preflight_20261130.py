import unittest

from scripts.mojprop_commerce_runtime_preflight_20261130 import (
    _database_identity,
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

    def execute(self, query, params):
        self.executed.append((query, params))

    def fetchall(self):
        return list(self.rows)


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
    def __init__(self, tables, rows=()):
        self.fake_cursor = FakeCursor(rows)
        self.introspection = FakeIntrospection(tables)
        self.ops = FakeOperations()

    def cursor(self):
        return self.fake_cursor


class MojPropRuntimePreflightTests(unittest.TestCase):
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
