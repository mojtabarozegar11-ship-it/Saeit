import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import mojprop_cpanel_docroot_passenger_readonly_c135 as c135


class MojPropCPanelDocrootPassengerC135Tests(unittest.TestCase):
    def test_exact_domain_docroot_is_classified_without_paths(self):
        with patch.object(c135, "_safe_docroot", return_value=None):
            report = c135.inspect({"addon_domains": [
                {"domain": "mojprop.top", "documentroot": "/home/zomorod2/Saeit-mojprop-candidate-20261122"},
                {"domain": "other.test", "documentroot": "/home/zomorod2/other"},
            ]})
        self.assertEqual(report["matching_domain_records"], 1)
        self.assertEqual(report["domains"][0]["docroot_class"], "mojprop-candidate")
        self.assertFalse(report["filesystem_paths_emitted"])
        self.assertFalse(report["htaccess_content_emitted"])

    def test_www_domain_and_unknown_root_are_not_guessed(self):
        with patch.object(c135, "_safe_docroot", return_value=None):
            report = c135.inspect({"addon_domains": [
                {"domain": "www.mojprop.top", "documentroot": "/home/zomorod2/unmapped"},
            ]})
        self.assertEqual(report["domains"][0]["docroot_class"], "other")
        self.assertEqual(report["domains"][0]["passenger_app_root_class"], "absent")

    def test_actual_docroot_htaccess_directives_are_classified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "docroot"
            root.mkdir()
            (root / ".htaccess").write_text(
                f"PassengerAppRoot {root}\n"
                "PassengerPython /home/zomorod2/venv/bin/python\n"
                "PassengerStartupFile passenger_wsgi.py\n",
                encoding="utf-8",
            )
            with patch.object(c135, "HOME", Path(tmp)), patch.object(
                c135, "ROOTS", {str(root): "mojprop-candidate"}
            ):
                report = c135.inspect({"domains": [
                    {"domain": "mojprop.top", "documentroot": str(root)}
                ]})
        item = report["domains"][0]
        self.assertTrue(item["htaccess_readable"])
        self.assertEqual(item["passenger_app_root_class"], "mojprop-candidate")
        self.assertTrue(item["passenger_python_directive_present"])
        self.assertTrue(item["passenger_startup_directive_present"])
        self.assertTrue(item["docroot_matches_passenger_root"])
        self.assertEqual(item["passenger_app_root_relation"], "same")

    def test_passenger_app_root_token_syntax_is_classified_without_expansion(self):
        self.assertEqual(c135._passenger_app_root_token_class("/home/zomorod2/app"), "absolute")
        self.assertEqual(c135._passenger_app_root_token_class("Saeit-mojprop-candidate"), "relative-literal")
        self.assertEqual(c135._passenger_app_root_token_class("$HOME/mojprop"), "variable-or-home-relative")
        self.assertEqual(c135._passenger_app_root_token_class("${HOME}/mojprop"), "variable-or-home-relative")
        self.assertEqual(c135._passenger_app_root_token_class("~/mojprop"), "variable-or-home-relative")
        self.assertEqual(c135._passenger_app_root_token_class(""), "unavailable")

    def test_passenger_root_relationship_is_classified_without_paths(self):
        docroot = Path("/home/zomorod2/site/public")
        self.assertEqual(c135._passenger_root_relation(docroot, "/home/zomorod2/site"), "passenger-root-ancestor")
        self.assertEqual(c135._passenger_root_relation(docroot, "/home/zomorod2/site/public/app"), "passenger-root-descendant")
        self.assertEqual(c135._passenger_root_relation(docroot, "/home/zomorod2/other-app"), "unrelated-owner-local-path")
        self.assertEqual(c135._passenger_root_relation(docroot, "/etc/passenger"), "outside-owner-home")
        self.assertEqual(c135._passenger_root_relation(docroot, "/home/zomorod2/../etc"), "unsafe")
        self.assertEqual(c135._passenger_root_relation(docroot, "Saeit-mojprop-candidate"), "relative-or-variable")
        self.assertEqual(c135._passenger_root_relation(docroot, "$HOME/mojprop"), "relative-or-variable")
    def test_missing_domain_data_is_unavailable_not_success(self):
        with patch.object(c135, "_uapi_domains_data", return_value=None):
            report = c135.inspect(None)
        self.assertFalse(report["uapi_query_completed"])
        self.assertEqual(report["matching_domain_records"], 0)

    def test_read_only_contract_is_explicit(self):
        with patch.object(c135, "_safe_docroot", return_value=None):
            report = c135.inspect({"domains": [
                {"domain": "mojprop.top", "documentroot": "/home/zomorod2/x"}
            ]})
        for key in ("database_accessed", "customer_data_accessed", "files_modified",
                    "service_restarted", "payment_created", "email_sent",
                    "deployment_authorized", "cost_incurred"):
            self.assertFalse(report[key])


if __name__ == "__main__":
    unittest.main()
