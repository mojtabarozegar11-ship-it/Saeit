"""Static safety contract for the manual MojProp receipt-HMAC audit workflow."""
from pathlib import Path
import unittest


WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/mojprop-private-restore-hmac-readonly-20261201.yml"


class MojPropPrivateReceiptWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = WORKFLOW.read_text(encoding="utf-8")

    def test_manual_main_only_and_read_only_permissions(self):
        self.assertIn("workflow_dispatch:", self.source)
        self.assertIn("github.ref == 'refs/heads/main'", self.source)
        self.assertIn("permissions:\n  contents: read", self.source)
        self.assertNotIn("\n  push:", self.source)
        self.assertNotIn("\n  schedule:", self.source)

    def test_only_expected_runtime_secrets_are_referenced(self):
        self.assertIn("secrets.SAEIT_HOST_SSH_PRIVATE_KEY", self.source)
        self.assertIn("secrets.MOJPROP_INDEPENDENT_RESTORE_VERIFIER_KEY", self.source)
        self.assertNotIn("secrets.GITHUB_TOKEN", self.source)
        self.assertNotIn("persist-credentials: true", self.source)

    def test_verifier_is_called_and_sensitive_values_are_not_printed(self):
        self.assertIn("verify_database_restore_evidence(", self.source)
        self.assertIn("path.stat().st_uid != os.geteuid()", self.source)
        self.assertIn("LIVE_DATABASE_IDENTITY_MATCH=NOT_CHECKED", self.source)
        self.assertIn("INDEPENDENT_RESTORE_EXECUTION=NOT_INDEPENDENTLY_OBSERVED", self.source)
        self.assertNotIn('print(key)', self.source)
        self.assertNotIn('print(receipt)', self.source)
        self.assertNotIn('print(os.environ["VERIFIER_KEY"])', self.source)

    def test_no_production_mutation_or_release_commands(self):
        for forbidden in (
            "manage.py migrate", "Passenger restart", "systemctl restart",
            "curl -X POST", "payment_activation=true", "PRODUCTION_MUTATION=true",
        ):
            self.assertNotIn(forbidden, self.source)
        self.assertIn("REMOTE_FILES_MODIFIED=false", self.source)
        self.assertIn("PRODUCTION_MUTATION=false", self.source)

    def test_case_id_and_commit_are_pinned(self):
        self.assertIn(r"^[0-9]{1,20}$", self.source)
        self.assertIn(r"^[a-f0-9]{40}$", self.source)
        self.assertIn('git merge-base --is-ancestor "$SOURCE_COMMIT" origin/main', self.source)


if __name__ == "__main__":
    unittest.main()
