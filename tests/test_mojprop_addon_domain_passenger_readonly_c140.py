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
            "PassengerAppRoot " + str(self.docroot) + "\n"
            "PassengerPython /home/zomorod2/virtualenv/Saeit-staging/3.11/bin/python\n"
            "PassengerStartupFile passenger_wsgi.py\n"
            "RewriteEngine On\n",
            encoding="utf-8",
        )
        (self.docroot / "passenger_wsgi.py").write_text(
            "from config.wsgi import application\n", encoding="utf-8"
        )
        (self.docroot / "manage.py").write_text("# django command entry\n", encoding="utf-8")
        (self.docroot / "index.html").write_text("Informational page\n", encoding="utf-8")
        config = self.docroot / "config"
        config.mkdir()
        (config / "wsgi.py").write_text("application = object()\n", encoding="utf-8")
        (config / "settings.py").write_text("SECRET_KEY = 'test-only'\n", encoding="utf-8")
        self.payload = {
            "result": {
                "status": 1,
                "data": [{"domain": "mojprop.top", "documentroot": str(self.docroot)}],
            }
        }
        self.passenger_apps_payload = {
            "result": {
                "status": 1,
                "data": [{"domain": "mojprop.top", "app_root": str(self.docroot)}],
            }
        }

    @staticmethod
    def _uapi(rows):
        return {"result": {"status": 1, "data": rows}}

    def _inspect(self, **kwargs):
        owner = SimpleNamespace(pw_name="zomorod2")
        with patch.object(probe.pwd, "getpwuid", return_value=owner):
            return probe.inspect(
                uapi_domain_info_payload=self.payload,
                uapi_passenger_apps_payload=self.passenger_apps_payload,
                home=self.home,
                workers={"candidate_count": 2, "cwd_docroot_count": 1,
                         "cwd_app_root_count": 1},
                passenger_status_text="Application groups\nApp root: " + str(self.docroot),
                **kwargs,
            )

    def test_docroot_and_passenger_use_uapi_as_the_verified_cpanel_owner(self):
        domain_result = SimpleNamespace(
            returncode=0,
            stdout=b'{"result":{"status":1,"data":[]}}',
        )
        uapi_result = SimpleNamespace(
            returncode=0,
            stdout=b'{"result":{"status":1,"data":[]}}',
        )
        with patch.object(probe.shutil, "which", side_effect=["/usr/bin/uapi", "/usr/bin/uapi"]), patch.object(
            probe.subprocess, "run", side_effect=[domain_result, uapi_result]
        ) as run:
            probe._uapi_domain_info_payload()
            domain_args = run.call_args_list[0].args[0]
            self.assertEqual(domain_args, ["/usr/bin/uapi", "--output=json", "DomainInfo", "domains_data", "format=list"])
            probe._uapi_passenger_apps_payload()
            passenger_args = run.call_args_list[1].args[0]
            self.assertEqual(passenger_args, ["/usr/bin/uapi", "--output=json", "PassengerApps", "list_applications"])

    def test_domaininfo_uapi_failure_states_are_explicit_and_redacted(self):
        for state in (
            "uapi_binary_missing",
            "uapi_output_too_large",
            "uapi_command_failed",
            "uapi_invalid_json",
            "uapi_invalid_response",
            "uapi_timeout",
            "uapi_execution_error",
        ):
            with self.subTest(state=state):
                self.assertEqual(probe._target_docroot({"_c140_status": state}), (state, None))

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
        self.assertEqual(passenger["app_root_directive_count"], 1)
        self.assertEqual(passenger["app_root_unique_value_count"], 1)
        self.assertTrue(passenger["app_root_all_same"])
        self.assertEqual(passenger["python_unique_value_count"], 1)
        self.assertTrue(passenger["python_all_same"])
        self.assertEqual(passenger["startup_file_unique_value_count"], 1)
        self.assertTrue(passenger["startup_file_all_same"])
        self.assertEqual(passenger["app_root_class"], "same_as_docroot")
        self.assertTrue(passenger["uapi_apps_available"])
        self.assertTrue(passenger["uapi_apps_readable"])
        self.assertEqual(passenger["uapi_mojprop_domain_record_count"], 1)
        self.assertTrue(passenger["uapi_app_root_matches_docroot"])
        self.assertTrue(passenger["uapi_app_root_matches_declared"])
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

    def test_app_root_candidates_identify_complete_django_layout_without_paths(self):
        other = self.home / "alternate"
        other.mkdir()
        (other / "manage.py").write_text("# alternate only\n", encoding="utf-8")
        text = (
            "PassengerAppRoot " + str(self.docroot) + "\n"
            "PassengerAppRoot " + str(other) + "\n"
        )
        summary = probe._app_root_candidate_summaries(text, self.docroot, home=self.home)
        self.assertEqual(summary["candidate_count"], 2)
        self.assertEqual(summary["candidates"][0]["path_class"], "same_as_docroot")
        self.assertTrue(summary["candidates"][0]["django_layout_ready"])
        self.assertFalse(summary["candidates"][0]["intake_runtime_ready"])
        self.assertFalse(summary["candidates"][0]["signal_subscription_module_present"])
        self.assertFalse(summary["candidates"][1]["django_layout_ready"])
        self.assertNotIn(str(self.home), json.dumps(summary))

    def test_python_directive_summary_classifies_each_interpreter_without_paths(self):
        text = (
            "PassengerPython /home/zomorod2/virtualenv/Saeit-staging/3.11/bin/python\n"
            "PassengerPython /usr/bin/python3\n"
            "PassengerPython /home/zomorod2/virtualenv/Saeit/3.10/bin/python\n"
        )
        rows = probe._python_directive_summaries(text, home=Path("/home/zomorod2"))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["path_class"], "account_virtualenv")
        self.assertEqual(rows[0]["project_class"], "staging_repository")
        self.assertEqual(rows[0]["configured_venv_version"], "3.11")
        self.assertEqual(rows[1]["path_class"], "system_interpreter")
        self.assertEqual(rows[2]["project_class"], "main_repository")
        self.assertEqual(rows[2]["configured_venv_version"], "3.10")
        self.assertNotIn("/home/zomorod2", json.dumps(rows))
        self.assertNotIn("/usr/bin", json.dumps(rows))

    def test_python_directive_uses_safe_pyvenv_metadata_and_maps_root_without_paths(self):
        project = self.home / "Saeit-staging"
        project.mkdir()
        venv = self.home / "virtualenv" / "Saeit-staging" / "3.11"
        binary_dir = venv / "bin"
        binary_dir.mkdir(parents=True)
        executable = binary_dir / "python"
        executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        executable.chmod(0o755)
        (venv / "pyvenv.cfg").write_text(
            "home = /opt/alt/python311\n"
            "include-system-site-packages = false\n"
            "version = 3.11.8\n",
            encoding="utf-8",
        )
        text = (
            "PassengerAppRoot " + str(project) + "\n"
            "PassengerPython " + str(executable) + "\n"
        )
        rows = probe._python_directive_summaries(text, home=self.home)
        self.assertEqual(len(rows), 1)
        v = rows[0]["venv"]
        self.assertEqual(v["state"], "present")
        self.assertTrue(v["configured_version_matches"])
        self.assertEqual(v["runtime_version"], "3.11")
        self.assertEqual(v["base_python_home_class"], "alt_python")
        self.assertFalse(v["include_system_site_packages"])
        self.assertEqual(v["app_root_candidate_labels"], ["candidate_1"])
        self.assertEqual(len(v["config_sha256"]), 16)
        self.assertNotIn(str(self.home), json.dumps(rows))
        self.assertNotIn("/opt/alt", json.dumps(rows))

    def test_python_venv_parser_accepts_version_info_and_alt_python_home_version(self):
        project = self.home / "Saeit-staging"
        project.mkdir()
        venv = self.home / "virtualenv" / "Saeit-staging" / "3.11"
        binary_dir = venv / "bin"
        binary_dir.mkdir(parents=True)
        executable = binary_dir / "python"
        executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        executable.chmod(0o755)
        (venv / "pyvenv.cfg").write_text(
            "home = /opt/alt/python311/bin\n"
            "include-system-site-packages = false\n"
            "version_info = Python 3.11.9.final.0\n",
            encoding="utf-8",
        )
        rows = probe._python_directive_summaries(
            "PassengerAppRoot " + str(project) + "\n"
            "PassengerPython " + str(executable) + "\n",
            home=self.home,
        )
        v = rows[0]["venv"]
        self.assertEqual(v["version_key"], "version_info")
        self.assertEqual(v["runtime_version"], "3.11")
        self.assertEqual(v["base_python_version"], "3.11")
        self.assertTrue(v["configured_version_matches"])
        self.assertIn("version_info", v["config_keys"])
        self.assertNotIn(str(self.home), json.dumps(rows))

    def test_python_directive_rejects_symlinked_or_unsafe_pyvenv_config(self):
        project = self.home / "Saeit-staging"
        project.mkdir()
        venv = self.home / "virtualenv" / "Saeit-staging" / "3.11"
        binary_dir = venv / "bin"
        binary_dir.mkdir(parents=True)
        executable = binary_dir / "python"
        executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        executable.chmod(0o755)
        external = self.home / "outside.cfg"
        external.write_text("version = 3.11.8\nhome = /usr\n", encoding="utf-8")
        (venv / "pyvenv.cfg").symlink_to(external)
        rows = probe._python_directive_summaries(
            "PassengerPython " + str(executable) + "\n", home=self.home
        )
        self.assertEqual(rows[0]["venv"]["state"], "unsafe")
        self.assertIsNone(rows[0]["venv"]["runtime_version"])
        self.assertNotIn(str(self.home), json.dumps(rows))

    def test_app_root_candidate_rows_link_to_exact_directive_lines_without_paths(self):
        other = self.home / "alternate"
        other.mkdir()
        text = (
            "PassengerAppRoot " + str(self.docroot) + "\n"
            "PassengerAppRoot " + str(other) + "\n"
            "PassengerAppRoot " + str(self.docroot) + "/\n"
        )
        summary = probe._app_root_candidate_summaries(text, self.docroot, home=self.home)
        self.assertEqual(summary["candidates"][0]["directive_lines"], [1, 3])
        self.assertEqual(summary["candidates"][1]["directive_lines"], [2])
        self.assertEqual(len(summary["candidates"][0]["id"]), 12)
        self.assertNotIn(str(self.home), json.dumps(summary))

    def test_passenger_report_contains_redacted_python_mapping(self):
        text = (
            "PassengerAppRoot " + str(self.docroot) + "\n"
            "PassengerPython /home/zomorod2/virtualenv/Saeit-staging/3.11/bin/python\n"
            "PassengerPython /usr/bin/python3\n"
            "PassengerStartupFile passenger_wsgi.py\n"
        )
        (self.docroot / ".htaccess").write_text(text, encoding="utf-8")
        report = self._inspect()
        rows = report["passenger"]["python_directives"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["project_class"], "staging_repository")
        self.assertEqual(rows[1]["path_class"], "system_interpreter")
        self.assertNotIn(str(self.home), json.dumps(report))

    def test_app_root_candidate_symlink_is_rejected_without_path_disclosure(self):
        link = self.home / "linked-root"
        link.symlink_to(self.docroot, target_is_directory=True)
        text = "PassengerAppRoot " + str(link) + "\n"
        summary = probe._app_root_candidate_summaries(text, self.docroot, home=self.home)
        self.assertEqual(summary["candidate_count"], 1)
        self.assertEqual(summary["candidates"][0]["directory_state"], "unsafe")
        self.assertNotIn(str(self.home), json.dumps(summary))

    def test_inspect_reports_each_root_candidate_without_exposing_paths(self):
        other = self.home / "alternate"
        other.mkdir()
        (other / "manage.py").write_text("# alternate only\n", encoding="utf-8")
        (self.docroot / ".htaccess").write_text(
            "PassengerAppRoot " + str(self.docroot) + "\n"
            "PassengerAppRoot " + str(other) + "\n"
            "PassengerPython /home/zomorod2/virtualenv/Saeit-staging/3.11/bin/python\n"
            "PassengerStartupFile passenger_wsgi.py\n",
            encoding="utf-8",
        )
        report = self._inspect()
        passenger = report["passenger"]
        self.assertEqual(passenger["app_root_state"], "ambiguous")
        self.assertEqual(passenger["app_root_candidate_count"], 2)
        self.assertEqual(passenger["app_root_candidates"][0]["path_class"], "same_as_docroot")
        self.assertTrue(passenger["app_root_candidates"][0]["django_layout_ready"])
        self.assertFalse(passenger["app_root_candidates"][1]["django_layout_ready"])
        self.assertNotIn(str(self.home), json.dumps(report))

    def test_repeated_identical_directives_are_coalesced_without_path_disclosure(self):
        text = (
            "PassengerAppRoot " + str(self.docroot) + "\n"
            "PassengerAppRoot " + str(self.docroot) + "/\n"
            "PassengerPython /home/zomorod2/virtualenv/Saeit-staging/3.11/bin/python\n"
            "PassengerPython /home/zomorod2/virtualenv/Saeit-staging/3.11/bin/python\n"
            "PassengerStartupFile passenger_wsgi.py\n"
            "PassengerStartupFile passenger_wsgi.py\n"
        )
        directives, root = probe._passenger_directives(text)
        self.assertEqual(directives["app_root_directive_count"], 2)
        self.assertEqual(directives["app_root_unique_value_count"], 1)
        self.assertEqual(directives["app_root_state"], "one_declared")
        self.assertTrue(directives["app_root_all_same"])
        self.assertEqual(directives["python_unique_value_count"], 1)
        self.assertTrue(directives["python_all_same"])
        self.assertEqual(directives["startup_file_count"], 2)
        self.assertEqual(directives["startup_file_unique_value_count"], 1)
        self.assertTrue(directives["startup_file_all_same"])
        self.assertTrue(directives["startup_file_is_wsgi"])
        self.assertEqual(root, str(self.docroot))
        self.assertNotIn(str(self.home), json.dumps(directives))

    def test_distinct_app_roots_stay_ambiguous(self):
        other = self.home / "alternate"
        other.mkdir()
        text = (
            "PassengerAppRoot " + str(self.docroot) + "\n"
            "PassengerAppRoot " + str(other) + "\n"
        )
        directives, root = probe._passenger_directives(text)
        self.assertEqual(directives["app_root_directive_count"], 2)
        self.assertEqual(directives["app_root_unique_value_count"], 2)
        self.assertEqual(directives["app_root_state"], "ambiguous")
        self.assertFalse(directives["app_root_all_same"])
        self.assertIsNone(root)
        self.assertNotIn(str(self.home), json.dumps(directives))

    def test_passengerapps_ignores_other_domains_and_never_returns_paths(self):
        other_payload = {
            "result": {
                "status": 1,
                "data": [
                    {"domain": "different.example", "app_root": str(self.docroot)},
                    {"domain": "MOJPROP.TOP", "app_root": str(self.docroot)},
                ],
            }
        }
        summary = probe._passenger_apps_summary(other_payload, self.docroot, self.docroot)
        self.assertEqual(summary["mojprop_domain_record_count"], 1)
        self.assertTrue(summary["app_root_matches_docroot"])
        self.assertTrue(summary["app_root_matches_declared"])
        self.assertNotIn(str(self.home), json.dumps(summary))

    def test_unknown_domain_is_not_replaced_with_a_guessed_root(self):
        payload = self._uapi([
            {"domain": "another.example", "docroot": str(self.docroot)}
        ])
        with patch.object(probe.pwd, "getpwuid", return_value=SimpleNamespace(pw_name="zomorod2")):
            report = probe.inspect(
                uapi_domain_info_payload=payload, home=self.home,
                workers={"candidate_count": 0, "cwd_docroot_count": 0,
                         "cwd_app_root_count": 0},
                passenger_status_text="",
            )
        self.assertEqual(report["domain_mapping"], "not_found")
        self.assertEqual(report["docroot_state"], "unavailable")
        self.assertEqual(report["docroot_class"], "unknown")
        self.assertFalse(report["release_permitted"])

    def test_duplicate_domain_records_are_ambiguous(self):
        payload = self._uapi([
            {"domain": "mojprop.top", "docroot": str(self.docroot)},
            {"domain": "MOJPROP.TOP", "docroot": str(self.docroot)},
        ])
        self.assertEqual(probe._target_docroot(payload), ("ambiguous", None))

    def test_outside_home_docroot_is_rejected(self):
        payload = self._uapi([
            {"domain": "mojprop.top", "docroot": "/tmp/foreign"}
        ])
        with patch.object(probe.pwd, "getpwuid", return_value=SimpleNamespace(pw_name="zomorod2")):
            report = probe.inspect(
                uapi_domain_info_payload=payload, home=self.home,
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
        payload = self._uapi([
            {"domain": "mojprop.top", "docroot": str(link)}
        ])
        with patch.object(probe.pwd, "getpwuid", return_value=SimpleNamespace(pw_name="zomorod2")):
            report = probe.inspect(
                uapi_domain_info_payload=payload, home=self.home,
                workers={"candidate_count": 0, "cwd_docroot_count": 0,
                         "cwd_app_root_count": 0},
                passenger_status_text="",
            )
        self.assertEqual(report["docroot_state"], "unsafe")
        self.assertFalse(report["release_permitted"])

    def test_symlinked_config_directory_is_not_followed_for_wsgi(self):
        target = self.home / "outside-config"
        target.mkdir()
        (target / "wsgi.py").write_text("application = object()\n", encoding="utf-8")
        config = self.docroot / "config"
        config.rename(self.docroot / "config-real")
        config.symlink_to(target, target_is_directory=True)
        report = self._inspect()
        self.assertEqual(report["files"]["config_wsgi"], "unsafe")
        self.assertFalse(report["release_permitted"])

    def test_wrong_owner_fails_closed(self):
        with patch.object(probe.pwd, "getpwuid", return_value=SimpleNamespace(pw_name="other")):
            report = probe.inspect(uapi_domain_info_payload=self.payload, home=self.home)
        self.assertFalse(report["cPanel_owner_verified"])
        self.assertEqual(report["domain_mapping"], "wrong_owner")
        self.assertFalse(report["release_permitted"])


    def test_quota_uapi_uses_fixed_owner_read_only_command(self):
        payload = {
            "result": {
                "status": 1,
                "data": {
                    "megabyte_limit": 50000,
                    "megabytes_used": 12000,
                    "megabytes_remain": 38000,
                },
            }
        }
        with patch.object(probe.shutil, "which", return_value="/usr/bin/uapi"), patch.object(
            probe.subprocess, "run",
            return_value=SimpleNamespace(returncode=0, stdout=json.dumps(payload)),
        ) as run:
            observed = probe._uapi_quota_info_payload()
        self.assertEqual(observed, payload)
        self.assertEqual(
            run.call_args.args[0],
            ["/usr/bin/uapi", "--output=json", "Quota", "get_quota_info"],
        )
        self.assertTrue(run.call_args.kwargs["check"] is False)
        self.assertEqual(run.call_args.kwargs["stdout"], probe.subprocess.PIPE)
        self.assertEqual(run.call_args.kwargs["stderr"], probe.subprocess.DEVNULL)
        self.assertEqual(run.call_args.kwargs["timeout"], 20)

    def test_quota_summary_accepts_only_exact_aggregate_fields(self):
        payload = {
            "result": {
                "status": 1,
                "data": {
                    "megabyte_limit": 50000,
                    "megabytes_used": "12000.50",
                    "megabytes_remain": 37999.5,
                    "inode_limit": "200000",
                    "inodes_used": 1000,
                    "inodes_remain": "199000",
                    "under_quota_overall": 1,
                    "under_megabyte_limit": "1",
                    "under_inode_limit": 1,
                    "SECRET_database_name": "not-to-be-returned",
                },
            }
        }
        result = probe._account_quota_summary(payload)
        self.assertEqual(result["status"], "verified_finite_quota")
        self.assertEqual(result["megabyte_limit"], "50000")
        self.assertEqual(result["megabytes_used"], "12000.5")
        self.assertEqual(result["megabytes_remain"], "37999.5")
        self.assertEqual(result["inode_limit"], "200000")
        self.assertTrue(result["finite_quota_verified"])
        self.assertTrue(result["quota_status_verified"])
        self.assertNotIn("SECRET_database_name", json.dumps(result))
        self.assertNotIn("not-to-be-returned", json.dumps(result))

    def test_quota_summary_does_not_call_unlimited_or_malformed_quota_verified(self):
        unlimited = {
            "result": {
                "status": 1,
                "data": {
                    "megabyte_limit": 0,
                    "megabytes_used": 12,
                    "megabytes_remain": 0,
                    "under_quota_overall": 1,
                    "under_megabyte_limit": 1,
                    "under_inode_limit": 1,
                },
            }
        }
        result = probe._account_quota_summary(unlimited)
        self.assertEqual(result["status"], "unlimited_or_disabled_quota")
        self.assertFalse(result["finite_quota_verified"])
        self.assertTrue(result["quota_status_verified"])
        malformed = {
            "result": {
                "status": 1,
                "data": {
                    "megabyte_limit": "NaN",
                    "megabytes_used": -1,
                    "megabytes_remain": "unknown",
                    "under_quota_overall": True,
                    "under_megabyte_limit": "01",
                    "under_inode_limit": 1,
                },
            }
        }
        result = probe._account_quota_summary(malformed)
        self.assertEqual(result["status"], "partial_or_unverified_quota")
        self.assertFalse(result["finite_quota_verified"])
        self.assertFalse(result["quota_status_verified"])

    def test_statsbar_summary_keeps_only_disk_and_mysql_usage(self):
        payload = {
            "result": {
                "status": 1,
                "data": [
                    {"id": "disk_usage", "count": "12000.5", "maximum": "50000",
                     "units": "MB", "name": "Disk Usage"},
                    {"id": "mysqldiskusage", "count": 16680140800,
                     "maximum": "unlimited", "units": "bytes",
                     "database": "SECRET_database_name"},
                    {"id": "cachedmysqldiskusage", "_count": 436551680,
                     "_max": "unlimited", "units": "bytes",
                     "database": "SECRET_database_name"},
                    {"id": "email_accounts", "count": 400, "name": "Do not include"},
                ],
            }
        }
        result = probe._account_disk_usage_summary(payload)
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["items"]["disk_usage"]["usage"], "12000.5")
        self.assertEqual(result["items"]["disk_usage"]["maximum"], "50000")
        self.assertEqual(result["items"]["disk_usage"]["units"], "MB")
        self.assertEqual(
            result["items"]["cachedmysqldiskusage"]["usage"], "436551680"
        )
        self.assertIsNone(
            result["items"]["cachedmysqldiskusage"]["maximum"]
        )
        self.assertEqual(
            result["items"]["cachedmysqldiskusage"]["units"], "BYTES"
        )
        self.assertTrue(result["items"]["cachedmysqldiskusage"]["cached"])
        self.assertEqual(
            result["items"]["mysqldiskusage"]["usage"], "16680140800"
        )
        self.assertFalse(result["items"]["mysqldiskusage"]["cached"])
        encoded = json.dumps(result)
        self.assertNotIn("SECRET_database_name", encoded)
        self.assertNotIn("email_accounts", encoded)
        self.assertNotIn("Do not include", encoded)

    def test_inspection_returns_quota_evidence_without_opening_release_gate(self):
        quota = {
            "result": {
                "status": 1,
                "data": {
                    "megabyte_limit": 50000,
                    "megabytes_used": 12000,
                    "megabytes_remain": 38000,
                    "under_quota_overall": 1,
                    "under_megabyte_limit": 1,
                    "under_inode_limit": 1,
                },
            }
        }
        stats = {
            "result": {
                "status": 1,
                "data": [
                    {"id": "disk_usage", "count": 12000, "units": "MB"},
                    {"id": "cachedmysqldiskusage", "count": 436551680,
                     "units": "bytes"},
                ],
            }
        }
        report = self._inspect(
            uapi_quota_payload=quota,
            uapi_statsbar_payload=stats,
        )
        self.assertEqual(report["account_quota"]["megabytes_remain"], "38000")
        self.assertEqual(
            report["account_disk_usage"]["items"]["cachedmysqldiskusage"]["usage"],
            "436551680",
        )
        self.assertFalse(report["release_permitted"])
        self.assertFalse(report["files_modified"])
        self.assertFalse(report["passenger_restarted"])
        self.assertFalse(report["payment_created"])


if __name__ == "__main__":
    unittest.main()
