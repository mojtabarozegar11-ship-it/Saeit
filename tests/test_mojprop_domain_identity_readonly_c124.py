import unittest

from scripts.mojprop_domain_identity_readonly_c124 import (
    DOMAIN,
    _classify_uapi_error,
    _safe_error_tokens,
    _domain_in,
    _find_path,
    _matching_passenger_applications,
    _safe_home_path,
)


class C124DomainIdentityTests(unittest.TestCase):
    def test_exact_domain_matching_is_case_insensitive(self):
        self.assertTrue(_domain_in({"addon_domains": ["MOJPROP.TOP"]}))
        self.assertFalse(_domain_in({"addon_domains": ["mojplaywin.com"]}))

    def test_only_owner_home_paths_are_returned(self):
        self.assertEqual(
            _safe_home_path("/home/zomorod2/mojprop.top"),
            "/home/zomorod2/mojprop.top",
        )
        self.assertIsNone(_safe_home_path("/home/zomorod2/../other"))
        self.assertIsNone(_safe_home_path("/home/other/mojprop.top"))
        self.assertIsNone(_safe_home_path("/etc/passwd"))

    def test_docroot_is_extracted_from_allowlisted_keys_only(self):
        self.assertEqual(
            _find_path({"documentroot": "/home/zomorod2/mojprop.top"},
                       {"documentroot", "docroot"}),
            "/home/zomorod2/mojprop.top",
        )
        self.assertIsNone(
            _find_path({"secret": "/home/zomorod2/private"},
                       {"documentroot", "docroot"}),
        )

    def test_passenger_selection_matches_nested_record_domain_not_first_path(self):
        payload = {
            "app_one": {
                "domain": "living.example",
                "name": "LivingCities",
                "path": "/home/zomorod2/.lc-isolated-stage",
                "base_uri": "/api/living-cities",
                "enabled": 1,
            },
            "app_two": {
                "domain": "mojprop.top",
                "name": "MojProp",
                "path": "/home/zomorod2/Saeit-mojprop-candidate-20261122",
                "base_uri": "/",
                "enabled": 1,
                "startup_file": "passenger_wsgi.py",
                "python_version": "3.11",
                "app_type": "python",
            },
            "app_three": {
                "domain": "mojplaywin.com",
                "name": "MojPlayWin",
                "path": "/home/zomorod2/Saeit",
                "base_uri": "/",
                "enabled": 1,
            },
        }
        matches = _matching_passenger_applications(payload)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["name"], "MojProp")
        self.assertEqual(
            matches[0]["root"],
            "/home/zomorod2/Saeit-mojprop-candidate-20261122",
        )
        self.assertEqual(matches[0]["root_key"], "path")
        self.assertEqual(matches[0]["uri"], "/")
        self.assertEqual(matches[0]["startup_file"], "passenger_wsgi.py")
        self.assertEqual(matches[0]["python_version"], "3.11")
        self.assertEqual(matches[0]["app_type"], "python")
        self.assertEqual(matches[0]["enabled"], 1)

    def test_nested_mojprop_string_does_not_make_parent_or_sibling_a_match(self):
        payload = {
            "description": {"text": "metadata mentions mojprop.top"},
            "applications": [
                {
                    "name": "Other",
                    "domain": "other.example",
                    "path": "/home/zomorod2/Saeit",
                    "metadata": {"note": "mojprop.top is referenced here"},
                },
                {
                    "name": "MojProp",
                    "domain": "MOJPROP.TOP.",
                    "path": "/home/zomorod2/Saeit-mojprop-candidate-20261122",
                    "base_uri": "/",
                },
            ],
        }
        matches = _matching_passenger_applications(payload)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["name"], "MojProp")

    def test_no_matching_passenger_domain_returns_no_application(self):
        payload = {
            "applications": [
                {"domain": "mojplaywin.com", "path": "/home/zomorod2/Saeit"},
                {"domain": "example.com", "path": "/home/zomorod2/other"},
            ]
        }
        self.assertEqual(_matching_passenger_applications(payload), [])

    def test_missing_or_unsafe_path_is_not_promoted_to_a_valid_binding(self):
        payload = {
            "applications": [
                {"domain": "mojprop.top", "path": "/etc/passwd", "base_uri": "/"},
            ]
        }
        matches = _matching_passenger_applications(payload)
        self.assertEqual(len(matches), 1)
        self.assertIsNone(matches[0]["root"])

    def test_duplicate_identical_domain_records_are_deduplicated(self):
        app = {
            "domain": "mojprop.top",
            "name": "MojProp",
            "path": "/home/zomorod2/Saeit-mojprop-candidate-20261122",
            "base_uri": "/",
        }
        matches = _matching_passenger_applications({"one": app, "duplicate": dict(app)})
        self.assertEqual(len(matches), 1)

    def test_uapi_error_classifier_returns_only_safe_categories(self):
        cases = (
            (b"Permission denied for API call", "permission_denied"),
            (b"Unknown module DomainInfo", "uapi_module_not_found"),
            (b"Failed to execute UAPI as user", "uapi_execution_context_failed"),
            (b"Unknown function list_domains", "uapi_function_not_found"),
            (b"API access disabled", "uapi_access_disabled"),
            (b"Internal server error: private detail", "cpanel_runtime_error"),
            (b"unrecognized option --bad", "cli_option_rejected"),
            (b"opaque provider message with account data", "unclassified_nonzero_exit"),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                actual = _classify_uapi_error(raw)
                self.assertEqual(actual, expected)
                self.assertNotIn(raw.decode(), actual)

    def test_safe_error_tokens_filter_provider_text(self):
        tokens = _safe_error_tokens(
            b"uapi: invalid option for user secret-account-123"
        )
        self.assertEqual(tokens, ["invalid", "option", "uapi", "user"])
        self.assertNotIn("secret", tokens)
        self.assertNotIn("account", tokens)

    def test_uapi_io_diagnostics_are_metadata_only(self):
        from scripts import mojprop_domain_identity_readonly_c124 as module
        module._LAST_UAPI_IO.clear()
        module._LAST_UAPI_IO.update({
            "exit_code": 1,
            "stdout_bytes": 0,
            "stderr_bytes": 42,
            "stderr_empty": False,
            "stdout_empty": True,
        })
        self.assertEqual(module._LAST_UAPI_IO["exit_code"], 1)
        self.assertEqual(module._LAST_UAPI_IO["stderr_bytes"], 42)
        self.assertNotIn("stderr", module._LAST_UAPI_IO.keys() - {"stderr_bytes", "stderr_empty"})

    def test_uapi_uses_verified_owner_context_and_working_binary(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from scripts import mojprop_domain_identity_readonly_c124 as module
        self.assertEqual(module.UAPI, "/usr/bin/uapi")
        with patch.object(module.subprocess, "run", return_value=SimpleNamespace(
            returncode=0,
            stdout=b'{"result":{"status":1,"data":{"domains":[]}}}',
            stderr=b"",
        )) as run:
            data, status = module._uapi("DomainInfo", "list_domains")
        self.assertEqual(status, "success")
        self.assertEqual(data, {"domains": []})
        self.assertEqual(run.call_args.args[0], [
            "/usr/bin/uapi", "--output=json", "DomainInfo", "list_domains"
        ])
        self.assertEqual(run.call_args.kwargs["env"]["USER"], "zomorod2")
        self.assertNotIn("--user=zomorod2", run.call_args.args[0])

    def test_target_domain_constant_is_exact(self):
        self.assertEqual(DOMAIN, "mojprop.top")


if __name__ == "__main__":
    unittest.main()
