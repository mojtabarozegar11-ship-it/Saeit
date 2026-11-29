"""C141 keeps Signal Desk runtime and product inventory probes read-only."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/mojprop-live-intake-source-readonly-c95.yml"
PROJECT_ROOT_PROBE = ROOT / "scripts/mojprop_signal_project_root_readonly_c142.py"
RUNTIME = ROOT / "scripts/mpw_signal_runtime_preflight_20261126.py"
PRODUCTS = ROOT / "scripts/mpw_signal_product_runtime_preflight_20261126.py"


class MojPropSignalPreflightWorkflowC141Tests(unittest.TestCase):
    def test_runtime_preflight_is_read_only_and_never_enables_public_sales(self):
        source = RUNTIME.read_text(encoding="utf-8")
        self.assertIn("Read-only runtime preflight", source)
        self.assertIn('"runtime_source_ready": True', source)
        self.assertIn('"public_signal_subscription_enabled": False', source)
        self.assertIn("no payment or delivery is authorized", source)
        self.assertNotIn("migrate(", source)
        self.assertNotIn("objects.create(", source)
        self.assertNotIn("send_mail(", source)
        self.assertNotIn("MPW_COMMERCE_RELEASE_READY = True", source)

    def test_product_inventory_reads_only_expected_public_subscription_skus(self):
        source = PRODUCTS.read_text(encoding="utf-8")
        for sku in ("education-weekly", "education-monthly", "education-quarterly"):
            self.assertIn(sku, source)
        self.assertIn('"public_signal_subscription_enabled": False', source)
        self.assertIn('"public_sale_changed": False', source)
        self.assertIn("runtime_source_ready", source)
        self.assertIn("missing_module", source)
        self.assertIn("runtime_error_type", source)
        self.assertNotIn("traceback.format_exc", source)
        self.assertNotIn("objects.create(", source)
        self.assertNotIn("objects.update(", source)
        self.assertNotIn("send_mail(", source)

    def test_project_root_probe_is_read_only_and_owner_scoped(self):
        source = PROJECT_ROOT_PROBE.read_text(encoding="utf-8")
        for marker in (
            '"DomainInfo", "domains_data", "format=list"',
            'DOMAIN = "mojprop.top"',
            'OWNER = "zomorod2"',
            "def select_docroot(payload):",
            "def validate_project_root(",
            '"config/settings.py"',
            '"mpw_commerce/signal_subscriptions.py"',
            '"services/mojtaba_signal_catalog.py"',
            "stderr=subprocess.DEVNULL",
            "MAX_UAPI_BYTES",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, source)
        for forbidden in (
            "MigrationRecorder", "django.setup(", "objects.all()",
            "send_mail(", "os.environ.items()", "print(payload)",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)

    def test_project_root_probe_selects_one_exact_domain_and_fails_closed(self):
        source = PROJECT_ROOT_PROBE.read_text(encoding="utf-8")
        self.assertIn("if len(matches) != 1:", source)
        self.assertIn("if len(roots) != 1:", source)
        self.assertIn("resolved != candidate", source)
        self.assertIn("meta.st_uid != owner_uid", source)
        self.assertIn("meta.st_mode & 0o022", source)

    def test_secure_cpanel_workflow_runs_both_probes_from_verified_project_root(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        for marker in (
            "scripts/mojprop_signal_project_root_readonly_c142.py",
            "Resolve exact MojProp project root for read-only Signal preflights",
            'root="$(timeout 40s ssh',
            'cd \'$signal_root\'',
            "export PYTHONPATH='$signal_root'",
            'chmod 600 "$work/mojprop-signal-project-root"',
            "scripts/mpw_signal_runtime_preflight_20261126.py",
            "scripts/mpw_signal_product_runtime_preflight_20261126.py",
            "MOJPROP_SIGNAL_SCHEMA_PREFLIGHT=",
            '"runtime_source_ready":d.get("runtime_source_ready") is True',
            "MOJPROP_SIGNAL_PRODUCT_PREFLIGHT=",
            'd.get("runtime_source_ready") is True',
            '"missing_module":missing',
            '"runtime_error_type":error_type',
            '"available":False',
            "candidate_count",
            "exact_active_product_count",
            "ready_for_adapter",
            "public_sale_changed",
            "No customer records queried; counts and readiness booleans only.",
            "READ_ONLY_NO_MIGRATION_NO_PAYMENT",
            "READ_ONLY_PRODUCT_METADATA_ONLY",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, source)
        inventory_step = source.split(
            "      - name: Inventory paid Signal Desk product records without customer rows — read only",
            1,
        )[1].split("      - name: Classify store database backup scope", 1)[0]
        for forbidden in (
            '"customer_id"', '"email"', '"wallet_address"', '"private_key"',
            "objects.all()", "send_mail(", "migrate --run-syncdb",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, inventory_step)


if __name__ == "__main__":
    unittest.main()
