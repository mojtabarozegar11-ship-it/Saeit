"""C131 tests for non-sensitive, allowlisted WSGI root classification."""
import unittest
from scripts.mojprop_passenger_worker_root_classification_readonly_c131 import (
    ROOTS, VENV, _environment_labels, _minor, _wsgi_argv, report,
)


class MojPropWorkerRootClassificationTests(unittest.TestCase):
    def test_only_exact_known_lswgi_executables_are_classified(self):
        self.assertEqual(_minor("/opt/alt/python311/bin/lswsgi"), "3.11")
        self.assertEqual(_minor("/opt/alt/python310/bin/lswsgi"), "3.10")
        self.assertIsNone(_minor("/tmp/lswsgi"))

    def test_wsgi_args_return_only_allowlisted_root_labels(self):
        raw = (
            b"/opt/alt/python311/bin/lswsgi\x00"
            b"/home/zomorod2/Saeit-mojprop-runtime-20261127/passenger_wsgi.py\x00"
            b"--secret=NEVER-PRINT\x00"
        )
        is_wsgi, roots = _wsgi_argv(raw)
        self.assertTrue(is_wsgi)
        self.assertEqual(roots, ["mojprop-runtime"])
        self.assertNotIn("NEVER-PRINT", repr((is_wsgi, roots)))

    def test_environment_returns_only_known_root_and_venv_labels(self):
        raw = (
            b"PASSENGER_APP_ROOT=/home/zomorod2/Saeit-mojprop-live-20261127\x00"
            b"VIRTUAL_ENV=/home/zomorod2/virtualenv/Saeit-staging/3.11\x00"
            b"API_TOKEN=NEVER-PRINT\x00"
        )
        self.assertEqual(
            _environment_labels(raw),
            ("mojprop-live", "saeit-staging-3.11"),
        )
        self.assertEqual(_environment_labels(b"VIRTUAL_ENV=/tmp/private\x00"), (None, None))
        self.assertNotIn("NEVER-PRINT", repr(_environment_labels(raw)))
        self.assertIn("/home/zomorod2/Saeit-mojprop-candidate-20261122", ROOTS)
        self.assertIn("/home/zomorod2/virtualenv/Saeit-staging/3.11", VENV)

    def test_report_fails_closed_and_has_no_side_effect_authority(self):
        result = report()
        self.assertEqual(
            result["schema"],
            "mojprop.passenger.worker_root_classification.readonly.c131.v1",
        )
        self.assertIs(result["read_only"], True)
        for key in (
            "database_accessed", "customer_data_accessed", "files_modified",
            "service_restarted", "payment_created", "email_sent",
            "network_accessed", "deployment_authorized", "cost_incurred",
        ):
            self.assertIs(result[key], False)
        self.assertIsInstance(result["proc_scan_completed"], bool)


if __name__ == "__main__":
    unittest.main()
