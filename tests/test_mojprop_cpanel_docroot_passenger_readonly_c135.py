import unittest
from unittest.mock import patch

from scripts.mojprop_cpanel_docroot_passenger_readonly_c135 import inspect


class MojPropCPanelDocrootPassengerC135Tests(unittest.TestCase):
    def test_exact_domain_docroot_is_classified_without_paths(self):
        with patch("scripts.mojprop_cpanel_docroot_passenger_readonly_c135._safe_docroot", return_value=None):
            report = inspect({"addon_domains": [
                {"domain": "mojprop.top", "documentroot": "/home/zomorod2/Saeit-mojprop-candidate-20261122"},
                {"domain": "other.test", "documentroot": "/home/zomorod2/other"},
            ]})
        self.assertEqual(report["matching_domain_records"], 1)
        self.assertEqual(report["domains"][0]["docroot_class"], "mojprop-candidate")
        self.assertFalse(report["filesystem_paths_emitted"])
        self.assertFalse(report["htaccess_content_emitted"])

    def test_www_domain_and_unknown_root_are_not_guessed(self):
        with patch("scripts.mojprop_cpanel_docroot_passenger_readonly_c135._safe_docroot", return_value=None):
            report = inspect({"addon_domains": [
                {"domain": "www.mojprop.top", "documentroot": "/home/zomorod2/unmapped"},
            ]})
        self.assertEqual(report["domains"][0]["docroot_class"], "other")
        self.assertEqual(report["domains"][0]["passenger_app_root_class"], "absent")

    def test_missing_domain_data_is_unavailable_not_success(self):
        report = inspect(None)
        self.assertFalse(report["uapi_query_completed"])
        self.assertEqual(report["matching_domain_records"], 0)

    def test_read_only_contract_is_explicit(self):
        with patch("scripts.mojprop_cpanel_docroot_passenger_readonly_c135._safe_docroot", return_value=None):
            report = inspect({"domains": [{"domain": "mojprop.top", "documentroot": "/home/zomorod2/x"}]})
        for key in ("database_accessed", "customer_data_accessed", "files_modified",
                    "service_restarted", "payment_created", "email_sent",
                    "deployment_authorized", "cost_incurred"):
            self.assertFalse(report[key])


if __name__ == "__main__":
    unittest.main()
