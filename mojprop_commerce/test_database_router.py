from django.apps import apps
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from mojprop_commerce.db_router import Starter30SimulationLinkRouter


class Starter30SimulationLinkRouterTests(SimpleTestCase):
    def setUp(self):
        self.router = Starter30SimulationLinkRouter()
        self.link_model = apps.get_model("mojprop_commerce", "Starter30SimulationLink")
        self.invoice_model = apps.get_model("mojprop_commerce", "Invoice")

    @override_settings(DATABASES={
        "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"},
        "mojprop": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"},
    })
    def test_reads_and_writes_use_only_tenant_alias(self):
        self.assertEqual(self.router.db_for_read(self.link_model), "mojprop")
        self.assertEqual(self.router.db_for_write(self.link_model), "mojprop")

    @override_settings(DATABASES={
        "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"},
    })
    def test_missing_tenant_alias_fails_closed(self):
        with self.assertRaises(ImproperlyConfigured):
            self.router.db_for_read(self.link_model)

    def test_relation_allowed_only_inside_commerce_app(self):
        self.assertIs(self.router.allow_relation(self.link_model, self.invoice_model), True)
        auth_user = apps.get_model("auth", "User")
        self.assertIs(self.router.allow_relation(self.link_model, auth_user), False)

    def test_migration_allowed_only_on_tenant_database(self):
        self.assertIs(self.router.allow_migrate("mojprop", "mojprop_commerce", "starter30simulationlink"), True)
        self.assertIs(self.router.allow_migrate("default", "mojprop_commerce", "starter30simulationlink"), False)
        self.assertIsNone(self.router.allow_migrate("default", "mojprop_commerce", "invoice"))
