import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.mojprop_passenger_rpm_command_reconciliation_readonly_c133 import inspect

class PassengerRpmCommandReconciliationC133Tests(unittest.TestCase):
    def test_missing_command_never_reconciles_or_executes(self):
        def runner(argv, **kwargs):
            class R: returncode=1; stdout=""
            return R()
        with patch("scripts.mojprop_passenger_rpm_command_reconciliation_readonly_c133.pwd.getpwuid") as pw:
            pw.return_value.pw_name="zomorod2"
            d=inspect(Path("/definitely/missing/passenger-command"), 123, runner)
        self.assertFalse(d["command_path_present"])
        self.assertFalse(d["command_file_identity_reconciled"])
        self.assertFalse(d["command_executed"])
        self.assertFalse(d["files_modified"])

    def test_rpm_owner_and_verify_are_bounded_readonly_queries(self):
        calls=[]
        def runner(argv, **kwargs):
            calls.append(argv)
            class R: pass
            r=R()
            if argv[:2] == ["rpm","-qf"]:
                r.returncode=0; r.stdout="ea-passenger-runtime\n"
            else:
                r.returncode=0; r.stdout=""
            return r
        with patch("scripts.mojprop_passenger_rpm_command_reconciliation_readonly_c133.pwd.getpwuid") as pw:
            pw.return_value.pw_name="zomorod2"
            d=inspect(Path("/usr/local/bin/ea-passenger-runtime-applications-settings"), 123, runner)
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[0],["rpm","-qf","--qf","%{NAME}\\n","--","/usr/local/bin/ea-passenger-runtime-applications-settings"])
        self.assertEqual(d["rpm_owner_package"], "ea-passenger-runtime")
        self.assertEqual(calls[1],["rpm","-V","ea-passenger-runtime"])
        self.assertTrue(d["rpm_owner_query_completed"])
        self.assertTrue(d["rpm_verify_completed"])
        self.assertFalse(d["command_executed"])
        self.assertFalse(d["command_file_identity_reconciled"])  # actual file remains absent

    def test_rpm_verify_mismatch_is_not_clean(self):
        def runner(argv, **kwargs):
            class R: returncode=1; stdout=".......T. /usr/local/bin/ea-passenger-runtime-applications-settings\n"
            return R()
        with patch("scripts.mojprop_passenger_rpm_command_reconciliation_readonly_c133.pwd.getpwuid") as pw:
            pw.return_value.pw_name="zomorod2"
            d=inspect(Path("/usr/local/bin/ea-passenger-runtime-applications-settings"), 123, runner)
        self.assertFalse(d["rpm_verify_completed"])
        self.assertTrue(d["rpm_verify_target_listed"])
        self.assertFalse(d["command_file_identity_reconciled"])

if __name__ == "__main__":
    unittest.main()
