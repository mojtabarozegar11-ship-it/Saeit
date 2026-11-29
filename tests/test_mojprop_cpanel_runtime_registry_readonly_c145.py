"""C145 tests for sanitized cPanel Passenger/WebApp registry parsing."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

from scripts import mojprop_cpanel_runtime_registry_readonly_c145 as probe


class CpanelRuntimeRegistryC145Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.docroot = self.home / "public_html"
        self.docroot.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_passenger_record_is_sanitized_and_classified(self):
        payload = {"result": {"status": 1, "data": {
            "app1": {
                "domain": "mojprop.top",
                "name": "mojprop",
                "path": str(self.docroot),
                "enabled": 1,
                "deployment_mode": "production",
                "base_uri": "/",
                "envvars": {"SECRET_KEY": "never-print"},
            }
        }}}
        summary = probe._passenger_registry(payload, docroot=self.docroot, home=self.home)
        self.assertTrue(summary["readable"])
        self.assertEqual(summary["record_count"], 1)
        row = summary["records"][0]
        self.assertTrue(row["enabled"])
        self.assertTrue(row["path_exists"])
        self.assertEqual(row["path_class"], "same_as_docroot")
        self.assertTrue(row["base_uri_is_root"])
        self.assertTrue(row["environment_variables_present"])
        self.assertNotIn("SECRET_KEY", str(summary))
        self.assertNotIn(str(self.docroot), str(summary))
        self.assertNotIn("mojprop", str(summary))

    def test_passenger_disabled_record_is_counted(self):
        payload = {"result": {"status": 1, "data": [
            {"domain": "mojprop.top", "path": str(self.docroot), "enabled": 0}
        ]}}
        summary = probe._passenger_registry(payload, docroot=self.docroot, home=self.home)
        self.assertEqual(summary["disabled_count"], 1)
        self.assertFalse(summary["records"][0]["enabled"])

    def test_multiple_records_are_not_silently_collapsed(self):
        payload = {"result": {"status": 1, "data": [
            {"domain": "mojprop.top", "path": str(self.docroot), "enabled": 1},
            {"domain": "mojprop.top", "path": str(self.home / "other"), "enabled": 1},
        ]}}
        summary = probe._passenger_registry(payload, docroot=self.docroot, home=self.home)
        self.assertEqual(summary["record_count"], 2)
        self.assertEqual(summary["enabled_count"], 2)

    def test_webapp_owned_domains_exact_match_only(self):
        payload = {"result": {"status": 1, "data": [
            {"domain": "other.example"},
            {"domain": "mojprop.top"},
        ]}}
        summary = probe._webapp_ownership(payload)
        self.assertTrue(summary["domain_owned_by_webapp"])
        self.assertEqual(summary["matching_domain_count"], 1)

    def test_webapp_nonmatching_domain(self):
        payload = {"result": {"status": 1, "data": ["other.example"]}}
        summary = probe._webapp_ownership(payload)
        self.assertFalse(summary["domain_owned_by_webapp"])

    def test_external_path_never_revealed(self):
        summary = probe._passenger_registry(
            {"result": {"status": 1, "data": [
                {"domain": "mojprop.top", "path": "/tmp/secret-project", "enabled": 1}
            ]}},
            docroot=self.docroot, home=self.home
        )
        self.assertEqual(summary["records"][0]["path_class"], "outside_account_home")
        self.assertNotIn("/tmp/secret-project", str(summary))

    def test_unknown_deployment_mode_is_normalized(self):
        summary = probe._passenger_registry(
            {"result": {"status": 1, "data": [
                {"domain": "mojprop.top", "path": str(self.docroot),
                 "enabled": "enabled", "deployment_mode": "custom"}
            ]}},
            docroot=self.docroot, home=self.home
        )
        self.assertEqual(summary["records"][0]["deployment_mode"], "other_or_unavailable")

    def test_non_registry_payload_does_not_assert_readable(self):
        summary = probe._passenger_registry({"result": {"status": 0}}, docroot=self.docroot)
        self.assertFalse(summary["readable"])

if __name__ == "__main__":
    unittest.main()
