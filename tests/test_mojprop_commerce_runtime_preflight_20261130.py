import unittest

from scripts.mojprop_commerce_runtime_preflight_20261130 import _database_identity


class MojPropRuntimePreflightTests(unittest.TestCase):
    def test_database_identity_uses_only_non_secret_connection_fields(self):
        default = {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": "factory",
            "HOST": "db.internal",
            "PORT": "5432",
            "USER": "factory_user",
            "PASSWORD": "do-not-print",
            "OPTIONS": {"sslmode": "require"},
        }
        same = dict(default, PASSWORD="different-secret")
        self.assertEqual(_database_identity(default), _database_identity(same))

    def test_different_database_name_is_not_same_identity(self):
        default = {"ENGINE": "django.db.backends.postgresql", "NAME": "factory", "HOST": "db", "PORT": "5432", "USER": "app"}
        tenant = dict(default, NAME="mojprop")
        self.assertNotEqual(_database_identity(default), _database_identity(tenant))


if __name__ == "__main__":
    unittest.main()
