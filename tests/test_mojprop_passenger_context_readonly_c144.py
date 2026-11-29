"""C144 unit tests: Apache/Passenger context parsing and privacy."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest

from scripts import mojprop_passenger_context_readonly_c144 as probe


class PassengerContextC144Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name) / "home"
        self.home.mkdir()
        self.docroot = self.home / "sites" / "mojprop"
        self.docroot.mkdir(parents=True)
        self.staging = self.home / "Saeit-staging"
        self.staging.mkdir()
        self.owner_uid = os.geteuid()

    def tearDown(self):
        self.temp.cleanup()

    def test_target_docroot_selects_exact_domain(self):
        payload = {"result": {"status": 1, "data": [
            {"domain": "other.example", "documentroot": str(self.home / "other")},
            {"domain": "MOJPROP.TOP", "documentroot": str(self.docroot)},
        ]}}
        self.assertEqual(probe.target_docroot(payload), str(self.docroot))

    def test_target_docroot_rejects_ambiguous_mapping(self):
        payload = {"result": {"status": 1, "data": [
            {"domain": "mojprop.top", "documentroot": str(self.docroot)},
            {"domain": "mojprop.top", "documentroot": str(self.staging)},
        ]}}
        with self.assertRaises(ValueError):
            probe.target_docroot(payload)

    def test_directives_in_distinct_blocks_are_not_mixed(self):
        text = (
            "<IfModule mod_passenger.c>\n"
            f"PassengerAppRoot {self.docroot}\n"
            f"PassengerPython {self.home}/virtualenv/site/3.11/bin/python\n"
            "PassengerStartupFile passenger_wsgi.py\n"
            "</IfModule>\n"
            "<IfModule mod_passenger.c>\n"
            f"PassengerAppRoot {self.staging}\n"
            f"PassengerPython {self.home}/virtualenv/Saeit-staging/3.11/bin/python\n"
            "</IfModule>\n"
        )
        report = probe.summarize_htaccess(
            text, docroot=self.docroot, home=self.home, owner_uid=self.owner_uid
        )
        roots = [x for x in report["directives"] if x["kind"] == "passengerapproot"]
        pythons = [x for x in report["directives"] if x["kind"] == "passengerpython"]
        self.assertTrue(report["block_structure_valid"])
        self.assertEqual(roots[0]["path_class"], "same_as_docroot")
        self.assertEqual(roots[1]["path_class"], "staging_repository_root")
        self.assertNotEqual(roots[0]["context_id"], roots[1]["context_id"])
        self.assertNotEqual(pythons[0]["context_id"], pythons[1]["context_id"])
        serialized = json.dumps(report)
        self.assertNotIn(str(self.home), serialized)
        self.assertNotIn(str(self.docroot), serialized)
        self.assertNotIn(str(self.staging), serialized)

    def test_directives_in_same_block_share_context(self):
        text = (
            "<IfModule passenger_module>\n"
            f"PassengerAppRoot {self.docroot}\n"
            f"PassengerPython {self.home}/virtualenv/site/3.11/bin/python\n"
            "</IfModule>\n"
        )
        report = probe.summarize_htaccess(
            text, docroot=self.docroot, home=self.home, owner_uid=self.owner_uid
        )
        self.assertTrue(report["passenger_app_root"]["all_in_same_context"])
        self.assertTrue(report["passenger_python"]["all_in_same_context"])
        self.assertEqual(report["directives"][0]["context_id"],
                         report["directives"][1]["context_id"])

    def test_comments_are_ignored_and_bad_blocks_are_flagged(self):
        text = (
            "# PassengerAppRoot /should/not/be/read\n"
            f"PassengerAppRoot {self.docroot}\n"
            "</IfModule>\n"
            "<IfModule passenger_module>\n"
        )
        report = probe.summarize_htaccess(
            text, docroot=self.docroot, home=self.home, owner_uid=self.owner_uid
        )
        self.assertEqual(report["passenger_app_root"]["count"], 1)
        self.assertFalse(report["block_structure_valid"])
        self.assertEqual(report["malformed_closing_block_count"], 1)
        self.assertEqual(report["unclosed_block_count"], 1)

    def test_outside_home_app_root_is_redacted_and_rejected(self):
        report = probe.summarize_htaccess(
            "PassengerAppRoot /tmp/external-root\n",
            docroot=self.docroot, home=self.home, owner_uid=self.owner_uid
        )
        self.assertEqual(report["directives"][0]["path_class"],
                         "unsafe_or_outside_home")
        self.assertNotIn("/tmp/external-root", json.dumps(report))

    def test_release_and_side_effect_flags_are_false(self):
        report = probe.summarize_htaccess(
            f"PassengerAppRoot {self.docroot}\n",
            docroot=self.docroot, home=self.home, owner_uid=self.owner_uid
        )
        for key in ("customer_data_accessed", "database_accessed", "files_modified",
                    "passenger_restarted", "email_sent", "payment_created",
                    "release_permitted"):
            self.assertIs(report[key], False)


if __name__ == "__main__":
    unittest.main()
