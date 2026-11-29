"""C132 tests for safe, redacted Passenger app-group/worker correlation."""
import unittest

from scripts.mojprop_passenger_appgroup_worker_binding_readonly_c132 import (
    classify_app_env,
    classify_app_group,
    classify_app_type,
    classify_executable,
    classify_parent_role,
    classify_root,
    classify_startup,
    classify_venv,
    is_wsgi_argv,
    read_allowed_environment,
)


class MojPropPassengerAppgroupWorkerTests(unittest.TestCase):
    def test_root_classification_is_fixed_and_redacted(self):
        self.assertEqual(
            classify_root("/home/zomorod2/Saeit-mojprop-candidate-20261122"),
            "docroot",
        )
        self.assertEqual(classify_root("/home/zomorod2/Saeit"), "saeit-main")
        self.assertEqual(classify_root("/tmp/private-path"), "other")

    def test_app_group_only_matches_mojprop_domain(self):
        self.assertEqual(classify_app_group("mojprop.top"), "mojprop-domain")
        self.assertEqual(classify_app_group("MojProp.top:app"), "mojprop-domain")
        self.assertEqual(classify_app_group("other.example"), "other")
        self.assertEqual(classify_app_group(None), "unavailable")

    def test_environment_classifiers_return_categories_only(self):
        self.assertEqual(classify_app_env("production"), "production")
        self.assertEqual(classify_app_env("staging"), "staging")
        self.assertEqual(classify_app_env("secret-value"), "other")
        self.assertEqual(classify_app_type("wsgi"), "wsgi")
        self.assertEqual(classify_app_type("ruby"), "other")
        self.assertEqual(classify_startup("passenger_wsgi.py"), "passenger-wsgi")
        self.assertEqual(classify_startup("/private/anything.py"), "other")
        self.assertEqual(classify_venv(
            "/home/zomorod2/virtualenv/Saeit-staging/3.11"
        ), "saeit-staging-3.11")

    def test_only_allowlisted_environment_keys_are_parsed(self):
        raw = (
            b"PASSENGER_APP_ROOT=/home/zomorod2/Saeit-mojprop-candidate-20261122\0"
            b"PASSENGER_APP_GROUP_NAME=mojprop.top\0"
            b"VIRTUAL_ENV=/home/zomorod2/virtualenv/Saeit-staging/3.11\0"
            b"API_TOKEN=NEVER-RETURN-THIS\0"
            b"DATABASE_URL=mysql://secret\0"
        )
        result = read_allowed_environment(raw)
        self.assertEqual(set(result), {
            "PASSENGER_APP_ROOT", "PASSENGER_APP_GROUP_NAME", "VIRTUAL_ENV"
        })
        self.assertNotIn("NEVER-RETURN-THIS", repr(result))
        self.assertNotIn("mysql://secret", repr(result))

    def test_wsgi_argv_only_returns_root_categories(self):
        raw = (
            b"/opt/alt/python311/bin/lswsgi\0"
            b"/home/zomorod2/Saeit-mojprop-candidate-20261122/passenger_wsgi.py\0"
            b"--token=NEVER-RETURN-THIS\0"
        )
        matched, root = is_wsgi_argv(raw)
        self.assertTrue(matched)
        self.assertEqual(root, "docroot")
        self.assertNotIn("NEVER-RETURN-THIS", root)

    def test_process_and_parent_roles_are_normalized(self):
        self.assertEqual(
            classify_executable("/opt/alt/python311/bin/lswsgi"),
            "lswsgi-3.11",
        )
        self.assertEqual(classify_parent_role("PassengerAgent"), "passenger")
        self.assertEqual(classify_parent_role("httpd"), "web-server")
        self.assertEqual(classify_parent_role("unknown-parent"), "other")


if __name__ == "__main__":
    unittest.main()

    def test_duplicate_worker_rows_preserve_real_process_counts(self):
        from scripts.mojprop_passenger_appgroup_worker_binding_readonly_c132 import (
            summarize_worker_rows,
        )
        row = {
            "worker_executable": "lswsgi-3.11",
            "worker_python_minor": "3.11",
            "worker_cwd": "docroot",
            "worker_argv_root": "docroot",
            "passenger_app_root": "docroot",
            "passenger_app_group": "mojprop-domain",
        }
        summary = summarize_worker_rows([row, row, row])
        self.assertEqual(summary["owner_wsgi_workers"], 3)
        self.assertEqual(summary["mojprop_app_group_workers"], 3)
        self.assertEqual(summary["docroot_bound_workers"], 3)
        self.assertEqual(summary["complete_mojprop_docroot_worker_matches"], 3)
        self.assertEqual(summary["worker_rows"][0]["process_count"], 3)

