"""C128 pure contract tests for Passenger interpreter identity diagnostics."""
import inspect
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.mojprop_passenger_worker_interpreter_readonly_c128 import (
    APP_ROOT, VENV_ROOTS, _htaccess_signals, _static_interpreter_signals,
    _virtualenv_candidates, _process_argv_signals, report,
)


class PassengerWorkerInterpreterC128Tests(unittest.TestCase):
    def test_extracts_literal_interpreter_and_reexec_guard(self):
        source = (
            "import os, sys\n"
            "INTERP = '/home/zomorod2/virtualenv/Saeit-mojprop-candidate-20261122/3.11/bin/python'\n"
            "if sys.executable != INTERP: os.execl(INTERP, INTERP, *sys.argv)\n"
            "from config.wsgi import application\n"
        ).encode()
        found = _static_interpreter_signals(source)
        self.assertTrue(found["entry_ast_valid"])
        self.assertTrue(found["entrypoint_reexec_guard"])
        self.assertEqual(found["interpreter_literals"], [
            "/home/zomorod2/virtualenv/Saeit-mojprop-candidate-20261122/3.11/bin/python"
        ])

    def test_comment_or_unrelated_variable_does_not_become_interpreter(self):
        source = (
            "# INTERP = '/tmp/not-real-python'\n"
            "description = '/tmp/not-real-python'\n"
            "application = object()\n"
        ).encode()
        found = _static_interpreter_signals(source)
        self.assertEqual(found["interpreter_literals"], [])
        self.assertFalse(found["entrypoint_reexec_guard"])

    def test_only_fixed_interpreter_variable_names_are_accepted(self):
        source = (
            "PYTHON_EXECUTABLE = '/opt/cpanel/ea-python311/root/usr/bin/python3.11'\n"
            "if True: os.execl(PYTHON_EXECUTABLE, PYTHON_EXECUTABLE)\n"
        ).encode()
        found = _static_interpreter_signals(source)
        self.assertIn(
            "/opt/cpanel/ea-python311/root/usr/bin/python3.11",
            found["interpreter_literals"],
        )
        self.assertTrue(found["entrypoint_reexec_guard"])

    def test_invalid_utf8_or_syntax_fails_closed(self):
        for source in (b"\xff", b"INTERP = [\n"):
            with self.subTest(source=source):
                found = _static_interpreter_signals(source)
                self.assertFalse(found["entry_ast_valid"])
                self.assertEqual(found["interpreter_literals"], [])

    def test_htaccess_extracts_only_allowlisted_passenger_directives(self):
        source = (
            b"PassengerAppRoot /home/zomorod2/Saeit-mojprop-candidate-20261122\n"
            b"PassengerPython /home/zomorod2/virtualenv/app/3.10/bin/python\n"
            b"PassengerAppRoot /home/zomorod2/other-app\n"
            b"PassengerPython /home/zomorod2/virtualenv/app/3.11/bin/python\n"
            b"PassengerEnabled on\n"
            b"SetEnv SECRET_TOKEN should-never-be-returned\n"
        )
        found = _htaccess_signals(source)
        self.assertTrue(found["passenger_app_root_matches"])
        self.assertTrue(found["passenger_enabled_on"])
        self.assertEqual(found["passenger_python_directives"], [
            "/home/zomorod2/virtualenv/app/3.10/bin/python",
            "/home/zomorod2/virtualenv/app/3.11/bin/python",
        ])
        self.assertEqual(found["passenger_python_directive_lines"], [
            {"line": 2, "path": "/home/zomorod2/virtualenv/app/3.10/bin/python"},
            {"line": 4, "path": "/home/zomorod2/virtualenv/app/3.11/bin/python"},
        ])
        self.assertEqual(found["passenger_app_root_directive_lines"], [
            {"line": 1, "path": "/home/zomorod2/Saeit-mojprop-candidate-20261122"},
            {"line": 3, "path": "/home/zomorod2/other-app"},
        ])
        self.assertTrue(found["htaccess_block_balance_valid"])
        self.assertEqual(found["passenger_directive_scopes"], [
            {"line": 1, "kind": "PassengerAppRoot",
             "path": "/home/zomorod2/Saeit-mojprop-candidate-20261122", "scope": []},
            {"line": 2, "kind": "PassengerPython",
             "path": "/home/zomorod2/virtualenv/app/3.10/bin/python", "scope": []},
            {"line": 3, "kind": "PassengerAppRoot",
             "path": "/home/zomorod2/other-app", "scope": []},
            {"line": 4, "kind": "PassengerPython",
             "path": "/home/zomorod2/virtualenv/app/3.11/bin/python", "scope": []},
        ])
        self.assertNotIn("SECRET_TOKEN", repr(found))
        self.assertNotIn("should-never-be-returned", repr(found))

    def test_all_live_passenger_virtualenv_roots_are_in_probe_allowlist(self):
        expected = {
            "/home/zomorod2/virtualenv/Saeit-staging",
            "/home/zomorod2/virtualenv/Saeit-mojprop-runtime-20261127",
            "/home/zomorod2/virtualenv/Saeit-mojprop-live-20261127",
            "/home/zomorod2/virtualenv/Saeit",
        }
        self.assertTrue(expected.issubset({str(path) for path in VENV_ROOTS}))

    def test_cpanel_virtualenv_probe_discovers_only_bounded_python_roots(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "Saeit"
            binary = root / "3.11" / "bin" / "python"
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            binary.chmod(0o700)
            with patch(
                "scripts.mojprop_passenger_worker_interpreter_readonly_c128.VENV_ROOTS",
                (root,),
            ):
                found = _virtualenv_candidates(os.geteuid())
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["path"], str(binary))
            self.assertTrue(found[0]["executable"])
            self.assertEqual(Path(found[0]["resolved_path"]), binary.resolve())

    def test_worker_scan_explicitly_excludes_its_own_diagnostic_pid(self):
        source = inspect.getsource(
            __import__(
                "scripts.mojprop_passenger_worker_interpreter_readonly_c128",
                fromlist=["_proc_worker_signals"],
            )._proc_worker_signals
        )
        self.assertIn("diagnostic_pid = str(os.getpid())", source)
        self.assertIn("if pid == diagnostic_pid:", source)
        self.assertIn('"diagnostic_process_excluded": True', source)

    def test_worker_interpreter_proof_requires_passenger_wsgi_identity(self):
        source = inspect.getsource(
            __import__(
                "scripts.mojprop_passenger_worker_interpreter_readonly_c128",
                fromlist=["_proc_worker_signals"],
            )._proc_worker_signals
        )
        self.assertIn('env_match and cwd == str(APP_ROOT)', source)
        self.assertIn('argv["argv_mentions_passenger_wsgi"]', source)
        self.assertIn('argv["argv0_matches_passenger_python"]', source)
        self.assertIn("owned_processes_with_full_passenger_identity", source)
        self.assertIn("python_wrapper", source)
        self.assertIn("PASSENGER_APP_ROOT", source)

    def test_process_argv_probe_matches_only_exact_allowlisted_interpreter_and_safe_identity(self):
        interpreter = "/home/zomorod2/virtualenv/Saeit-mojprop-live-20261127/3.11/bin/python"
        raw = (
            interpreter.encode() + b"\x00/home/zomorod2/Saeit-mojprop-candidate-20261122/"
            b"passenger_wsgi.py\x00--token=NEVER-RETURN-THIS\x00"
        )
        found = _process_argv_signals(raw, (interpreter,))
        self.assertTrue(found["argv_mentions_app_root"])
        self.assertTrue(found["argv_mentions_passenger_wsgi"])
        self.assertTrue(found["argv0_matches_passenger_python"])
        self.assertEqual(found["argv0_passenger_python_path"], interpreter)
        self.assertNotIn("NEVER-RETURN-THIS", repr(found))
        self.assertNotIn(str(APP_ROOT), repr(found))
        rejected = _process_argv_signals(raw, ("/different/python",))
        self.assertFalse(rejected["argv0_matches_passenger_python"])
        self.assertIsNone(rejected["argv0_passenger_python_path"])

    def test_app_root_is_fixed_and_report_is_fail_closed(self):
        self.assertEqual(
            APP_ROOT.as_posix(),
            "/home/zomorod2/Saeit-mojprop-candidate-20261122",
        )
        found = report()
        for key in (
            "database_accessed", "customer_data_accessed", "files_modified",
            "service_restarted", "payment_created", "email_sent",
            "deployment_authorized", "cost_incurred",
        ):
            self.assertIs(found[key], False)
        self.assertIs(found["live_worker_interpreter_proven"], False)

    def test_diagnostic_has_no_process_mutation_or_external_network_calls(self):
        source = inspect.getsource(report)
        self.assertNotIn("subprocess", source)
        self.assertNotIn("requests.", source)
        self.assertNotIn("socket.", source)
        self.assertNotIn("os.kill(", source)
        self.assertNotIn("os.exec", source)
        self.assertNotIn("django.setup", source)
        self.assertNotIn("connections[", source)


if __name__ == "__main__":
    unittest.main()
