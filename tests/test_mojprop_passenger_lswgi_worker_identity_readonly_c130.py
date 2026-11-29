"""C130 pure contract tests for bounded lswsgi worker identification."""
import inspect
import unittest

from scripts.mojprop_passenger_lswgi_worker_identity_readonly_c130 import (
    VENV_ALIASES, _is_wsgi_argv, _venv_matches, _worker_minor, report,
)


class MojPropLswgiWorkerIdentityTests(unittest.TestCase):
    def test_only_exact_cloudlinux_lswgi_executables_are_classified(self):
        self.assertEqual(_worker_minor("/opt/alt/python311/bin/lswsgi"), "3.11")
        self.assertEqual(_worker_minor("/opt/alt/python310/bin/lswsgi"), "3.10")
        self.assertIsNone(_worker_minor("/tmp/python311/bin/lswsgi"))
        self.assertIsNone(_worker_minor("/opt/alt/python312/bin/lswsgi"))

    def test_wsgi_argv_detects_exact_entrypoint_basename_without_returning_args(self):
        raw = (
            b"/opt/alt/python311/bin/lswsgi\x00"
            b"/home/zomorod2/Saeit-mojprop-candidate-20261122/passenger_wsgi.py\x00"
            b"--token=NEVER-RETURN-THIS\x00"
        )
        self.assertTrue(_is_wsgi_argv(raw))
        self.assertFalse(_is_wsgi_argv(b"/opt/alt/python311/bin/lswsgi\x00"))
        self.assertNotIn("NEVER-RETURN-THIS", repr(_is_wsgi_argv(raw)))

    def test_only_known_virtualenv_labels_are_returned(self):
        env = (
            b"VIRTUAL_ENV=/home/zomorod2/virtualenv/Saeit-staging/3.11\x00"
            b"PATH=/usr/bin:/home/zomorod2/virtualenv/Saeit-staging/3.11/bin\x00"
            b"API_TOKEN=NEVER-RETURN-THIS\x00"
        )
        self.assertEqual(_venv_matches(env), {("saeit-staging-3.11", "3.11")})
        self.assertEqual(_venv_matches(b"VIRTUAL_ENV=/tmp/secret\x00"), set())
        self.assertNotIn("NEVER-RETURN-THIS", repr(_venv_matches(env)))
        self.assertTrue(all(isinstance(key, str) for key in VENV_ALIASES))

    def test_report_is_readonly_and_never_authorizes_release(self):
        result = report()
        self.assertEqual(
            result["schema"],
            "mojprop.passenger.lswgi_worker_identity.readonly.c130.v1",
        )
        self.assertIs(result["read_only"], True)
        for key in (
            "database_accessed", "customer_data_accessed", "files_modified",
            "service_restarted", "payment_created", "email_sent",
            "network_accessed", "deployment_authorized", "cost_incurred",
        ):
            self.assertIs(result[key], False)
        self.assertIs(result["proc_scan_completed"], False) or self.assertIs(
            result["owner_identity_verified"], True
        )

    def test_report_source_never_imports_or_executes_application(self):
        source = inspect.getsource(report)
        self.assertNotIn("django.setup", source)
        self.assertNotIn("subprocess", source)
        self.assertNotIn("requests.", source)
        self.assertNotIn("os.kill(", source)
        self.assertNotIn("connect(", source)


if __name__ == "__main__":
    unittest.main()
