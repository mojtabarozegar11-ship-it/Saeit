import unittest

from scripts.mojprop_cpanel_domain_passenger_registration_readonly_c134 import inspect


class MojPropCPanelRegistrationReadOnlyC134Tests(unittest.TestCase):
    def test_exact_domain_and_passenger_app_are_classified_without_paths(self):
        report = inspect(
            domain_data={
                "main_domain": "example.test",
                "addon_domains": ["mojprop.top", "unrelated.example"],
            },
            passenger_data={
                "applications": [
                    {
                        "app_uri": "https://www.mojprop.top/",
                        "app_path": "/home/zomorod2/Saeit-staging",
                    },
                    {
                        "app_uri": "https://unrelated.example/",
                        "app_path": "/home/other/app",
                    },
                ]
            },
        )
        self.assertTrue(report["mojprop_domain_registered_in_cpanel"])
        self.assertTrue(report["mojprop_passenger_application_registered"])
        self.assertEqual(report["matching_passenger_application_records"], 1)
        self.assertEqual(report["matching_app_root_classes"], ["saeit-staging"])
        self.assertFalse(report["raw_uapi_emitted"])
        self.assertFalse(report["unrelated_domains_emitted"])
        self.assertFalse(report["filesystem_paths_emitted"])
        self.assertFalse(report["database_accessed"])
        self.assertFalse(report["files_modified"])
        self.assertFalse(report["service_restarted"])

    def test_domain_without_passenger_application_is_distinguished(self):
        report = inspect(
            domain_data={"addon_domains": ["mojprop.top"]},
            passenger_data={"applications": [
                {"app_uri": "https://another.example/", "app_path": "/home/other/app"}
            ]},
        )
        self.assertTrue(report["mojprop_domain_registered_in_cpanel"])
        self.assertFalse(report["mojprop_passenger_application_registered"])
        self.assertEqual(report["matching_passenger_application_records"], 0)

    def test_unknown_root_is_not_mistaken_for_staging(self):
        report = inspect(
            domain_data={"addon_domains": ["mojprop.top"]},
            passenger_data={"applications": [
                {"domain": "mojprop.top", "app_path": "/home/zomorod2/unknown"}
            ]},
        )
        self.assertEqual(report["matching_app_root_classes"], ["other"])

    def test_known_mojprop_candidate_runtime_live_and_main_roots_are_distinguished(self):
        for path, expected in (
            ("/home/zomorod2/Saeit-mojprop-candidate-20261122", "mojprop-candidate"),
            ("/home/zomorod2/Saeit-mojprop-runtime-20261127", "mojprop-runtime"),
            ("/home/zomorod2/Saeit-mojprop-live-20261127", "mojprop-live"),
            ("/home/zomorod2/Saeit", "saeit-main"),
            ("/home/zomorod2/Saeit-mojprop-runtime-20261127/app", "mojprop-runtime"),
        ):
            with self.subTest(expected=expected):
                report = inspect(
                    domain_data={"addon_domains": ["mojprop.top"]},
                    passenger_data={"applications": [
                        {"domain": "mojprop.top", "app_path": path}
                    ]},
                )
                self.assertEqual(report["matching_app_root_classes"], [expected])

    def test_missing_root_is_reported_as_unknown(self):
        report = inspect(
            domain_data={"addon_domains": ["mojprop.top"]},
            passenger_data={"applications": [
                {"domain": "mojprop.top", "app_name": "MojProp"}
            ]},
        )
        self.assertEqual(report["matching_app_root_classes"], ["unknown"])


if __name__ == "__main__":
    unittest.main()
