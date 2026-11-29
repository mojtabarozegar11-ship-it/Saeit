"""C129 pure-contract tests for safe Passenger virtualenv probing."""
import inspect
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.mojprop_passenger_candidate_interpreters_readonly_c129 import (
    CANDIDATES, CHILD_PROBE, _parse_probe, _probe_candidate, report,
)


class MojPropPassengerCandidateProbeTests(unittest.TestCase):
    def test_allowlist_contains_only_the_four_reviewed_passenger_python_paths(self):
        self.assertEqual({str(path) for path in CANDIDATES}, {
            "/home/zomorod2/virtualenv/Saeit-staging/3.11/bin/python",
            "/home/zomorod2/virtualenv/Saeit-mojprop-runtime-20261127/3.11/bin/python",
            "/home/zomorod2/virtualenv/Saeit-mojprop-live-20261127/3.11/bin/python",
            "/home/zomorod2/virtualenv/Saeit/3.10/bin/python",
        })

    def test_probe_parser_rejects_raw_or_unexpected_fields(self):
        self.assertIsNone(_parse_probe("secret=never"))
        self.assertIsNone(_parse_probe(
            'MOJPROP_CANDIDATE_INTERPRETER={"unexpected":"secret"}'
        ))

    def test_probe_parser_accepts_only_bounded_version_and_boolean_fields(self):
        import json
        result = {
            "python_version": [3, 11, 8],
            "executable_basename": "python_wrapper",
            "site_packages_path_count": 2,
            "django_distribution_present": True,
            "mysqlclient_distribution_present": True,
            "pymysql_distribution_present": False,
            "cryptography_distribution_present": True,
        }
        self.assertEqual(
            _parse_probe("MOJPROP_CANDIDATE_INTERPRETER=" + json.dumps(result)),
            result,
        )
        result["python_version"] = [3, -1, 8]
        self.assertIsNone(
            _parse_probe("MOJPROP_CANDIDATE_INTERPRETER=" + json.dumps(result))
        )

    def test_child_probe_uses_metadata_without_importing_django_or_app(self):
        self.assertIn("importlib.metadata", CHILD_PROBE)
        self.assertNotIn("import django", CHILD_PROBE)
        self.assertNotIn("django.setup", CHILD_PROBE)
        self.assertNotIn("connect(", CHILD_PROBE)
        self.assertNotIn("requests.", CHILD_PROBE)

    def test_subprocess_is_fixed_isolated_noninteractive_no_shell_and_timed(self):
        source = inspect.getsource(_probe_candidate)
        self.assertIn('"-I", "-S", "-B"', source)
        self.assertIn("shell=False", source)
        self.assertIn("stdin=subprocess.DEVNULL", source)
        self.assertIn("timeout=PROBE_TIMEOUT_SECONDS", source)
        self.assertIn("minimal_env", source)

    def test_report_is_explicitly_read_only_and_fail_closed(self):
        result = report()
        self.assertEqual(
            result["schema"],
            "mojprop.passenger.candidate_interpreters.readonly.c129.v1",
        )
        self.assertIs(result["read_only"], True)
        for key in (
            "database_accessed", "customer_data_accessed", "files_modified",
            "service_restarted", "payment_created", "email_sent",
            "network_accessed", "deployment_authorized", "cost_incurred",
        ):
            self.assertIs(result[key], False)
        self.assertEqual(result["candidate_count"], 4)


if __name__ == "__main__":
    unittest.main()
