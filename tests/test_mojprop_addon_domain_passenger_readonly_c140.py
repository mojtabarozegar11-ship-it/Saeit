"""C140: exact MojProp cPanel docroot discovery and Passenger wiring, read-only."""
from __future__ import annotations

import json
import os
from pathlib import Path
import pwd
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts import mojprop_addon_domain_passenger_readonly_c140 as probe


class MojPropAddonDomainPassengerC140Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.docroot = self.home / "sites" / "mojprop"
        self.docroot.mkdir(parents=True)
        (self.docroot / ".htaccess").write_text(
            "PassengerAppRoot " + str(self.docroot) + "\\n"
            "PassengerPython /home/zomorod2/virtualenv/Saeit-staging/3.11/bin/python\\n"
            "PassengerStartupFile passenger_wsgi.py\\n"
            "RewriteEngine On\\n",
            encoding="utf-8",
        )
        (self.docroot / "passenger_wsgi.py").write_text(
            "from config.wsgi import application\\n", encoding="utf-8"
        )
        (self.docroot / "manage.py").write_text("# django command entry\\n", encoding="utf-8")
        (self.docroot / "index.html").write_text("Informational page\\n", encoding="utf-8")
        config = self.docroot / "config"
        config.mkdir()
        (config / "wsgi.py").write_text("application = object()\\n", encoding="utf-8")
        self.payload = {
            "result": {
                "status": 1,
                "data": [{"domain": "mojprop.top", "docroot": str(self.docroot)}],
            }
        }

    def _inspect(self, **kwargs):
        owner = SimpleNamespace(pw_name="zomorod2")
        with patch.object(probe.pwd, "getpwuid", return_value=owner):
            return probe.inspect(
                uapi_payload=self.payload,
                home=self.home,
                workers={"candidate_count": 2, "cwd_docroot_count": 1,
                         "cwd_app_root_count": 1},
                passenger_status_text="Application groups\\nApp root: " + str(self.docroot),
                **kwargs,
            )

    def test_exact_domain_docroot_is_found_without_exposing_the_path(self):
        report = self._inspect()
        self.assertEqual(report["domain_mapping"], "found")
        self.assertEqual(report["docroot_state"], "safe")
        self.assertEqual(report["docroot_class"], "separate_account_docroot")
        self.assertNotIn(str(self.home), json.dumps(report))
        self.assertNotIn("docroot", report)
        self.assertFalse(report["release_permitted"])

    def test_passenger_app_root_and_wsgi_are_classified(self):
        report = self._inspect()
        passenger = report["passenger"]
        self.assertEqual(passenger["app_root_state"], "one_declared")
        self.assertEqual(passenger["app_root_class"], "same_as_docroot")
        self.assertEqual(passenger["wsgi_state"], "present")
        self.assertTrue(passenger["wsgi_ast_parsed"])
        self.assertTrue(passenger["application_binding"])
        self.assertTrue(passenger["django_wsgi_entrypoint"])
        self.assertTrue(passenger["python_311"])
        self.assertTrue(passenger["python_expected_venv"])
        self.assertTrue(passenger["startup_file_is_wsgi"])
        self.assertTrue(passenger["status_app_root_matches_docroot"])

    def test_worker_and_file_evidence_is_aggregate_and_read_only(self):
        report = self._inspect()
        self.assertEqual(report["workers"]["candidate_count"], 2)
        self.assertEqual(report["workers"]["cwd_docroot_count"], 1)
        self.assertEqual(report["workers"]["cwd_app_root_count"], 1)
        self.assertEqual(report["files"]["manage_py"], "present")
        self.assertEqual(report["files"]["config_wsgi"], "present")
        for key in (
            "customer_data_accessed", "database_accessed", "email_sent",
            "payment_created", "files_modified", "passenger_restarted",
            "financial_writes", "release_permitted",
        ):
            self.assertIs(report[key], False)

    def test_unknown_domain_is_not_replaced_with_a_guessed_root(self):
        payload = {"result": {"status": 1, "data": [
            {"domain": "another.example", "docroot": str(self.docroot)}
        ]}}
        with patch.object(probe.pwd, "getpwuid", return_value=SimpleNamespace(pw_name="zomorod2")):
            report = probe.inspect(
                uapi_payload=payload, home=self.home,
                workers={"candidate_count": 0, "cwd_docroot_count": 0,
                         "cwd_app_root_count": 0},
                passenger_status_text="",
            )
        self.assertEqual(report["domain_mapping"], "not_found")
        self.assertEqual(report["docroot_state"], "unavailable")
        self.assertEqual(report["docroot_class"], "unknown")
        self.assertFalse(report["release_permitted"])

    def test_duplicate_domain_records_are_ambiguous(self):
        payload = {"result": {"status": 1, "data": [
            {"domain": "mojprop.top", "docroot": str(self.docroot)},
            {"domain": "MOJPROP.TOP", "docroot": str(self.docroot)},
        ]}}
        self.assertEqual(probe._target_docroot(payload), ("ambiguous", None))

    def test_outside_home_docroot_is_rejected(self):
        payload = {"result": {"status": 1, "data": [
            {"domain": "mojprop.top", "docroot": "/tmp/foreign"}
        ]}}
        with patch.object(probe.pwd, "getpwuid", return_value=SimpleNamespace(pw_name="zomorod2")):
            report = probe.inspect(
                uapi_payload=payload, home=self.home,
                workers={"candidate_count": 0, "cwd_docroot_count": 0,
                         "cwd_app_root_count": 0},
                passenger_status_text="",
            )
        self.assertEqual(report["domain_mapping"], "found")
        self.assertEqual(report["docroot_state"], "outside_home")
        self.assertFalse(report["release_permitted"])

    def test_symlink_docroot_is_rejected(self):
        real = self.home / "real"
        real.mkdir()
        link = self.home / "link"
        link.symlink_to(real, target_is_directory=True)
        payload = {"result": {"status": 1, "data": [
            {"domain": "mojprop.top", "docroot": str(link)}
        ]}}
        with patch.object(probe.pwd, "getpwuid", return_value=SimpleNamespace(pw_name="zomorod2")):
            report = probe.inspect(
                uapi_payload=payload, home=self.home,
                workers={"candidate_count": 0, "cwd_docroot_count": 0,
                         "cwd_app_root_count": 0},
                passenger_status_text="",
            )
        self.assertEqual(report["docroot_state"], "unsafe")
        self.assertFalse(report["release_permitted"])

    def test_symlinked_config_directory_is_not_followed_for_wsgi(self):
        target = self.home / "outside-config"
        target.mkdir()
        (target / "wsgi.py").write_text("application = object()\\n", encoding="utf-8")
        config = self.docroot / "config"
        config.rename(self.docroot / "config-real")
        config.symlink_to(target, target_is_directory=True)
        report = self._inspect()
        self.assertEqual(report["files"]["config_wsgi"], "unsafe")
        self.assertFalse(report["release_permitted"])

    def test_wrong_owner_fails_closed(self):
        with patch.object(probe.pwd, "getpwuid", return_value=SimpleNamespace(pw_name="other")):
            report = probe.inspect(uapi_payload=self.payload, home=self.home)
        self.assertFalse(report["cPanel_owner_verified"])
        self.assertEqual(report["domain_mapping"], "wrong_owner")
        self.assertFalse(report["release_permitted"])


if __name__ == "__main__":
    unittest.main()
