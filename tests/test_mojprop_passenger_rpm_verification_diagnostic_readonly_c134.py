import unittest
from unittest.mock import patch
from scripts.mojprop_passenger_rpm_verification_diagnostic_readonly_c134 import inspect

class PassengerRpmVerificationC134Tests(unittest.TestCase):
 def test_exact_fixed_readonly_queries_and_owner(self):
  calls=[]
  def runner(argv,**kwargs):
   calls.append(argv)
   class R: pass
   r=R(); r.returncode=0
   r.stdout="ea-passenger-runtime\n" if argv[1]=="-qf" else ""
   r.stderr=""
   return r
  with patch("scripts.mojprop_passenger_rpm_verification_diagnostic_readonly_c134.pwd.getpwuid") as pw:
   pw.return_value.pw_name="zomorod2"; d=inspect(runner)
  self.assertEqual(calls,[["rpm","-qf","--","/usr/local/bin/ea-passenger-runtime-applications-settings"],["rpm","-Vf","--","/usr/local/bin/ea-passenger-runtime-applications-settings"],["rpm","-V","ea-passenger-runtime"]])
  self.assertTrue(d["owner_identity_verified"])
  self.assertFalse(d["command_executed"])
  self.assertFalse(d["files_modified"])
 def test_rpm_errors_are_bounded_and_no_raw_error_leak(self):
  def runner(argv,**kwargs):
   class R: returncode=1; stdout=""; stderr="permission denied /private/path/token"
   return R()
  with patch("scripts.mojprop_passenger_rpm_verification_diagnostic_readonly_c134.pwd.getpwuid") as pw:
   pw.return_value.pw_name="zomorod2"; d=inspect(runner)
  self.assertEqual(d["rpm_verify_file_returncode"],1)
  self.assertEqual(d["rpm_verify_file_output"],[])
  self.assertFalse(d["command_executed"])
 def test_timeout_fails_closed(self):
  import subprocess
  def runner(argv,**kwargs): raise subprocess.TimeoutExpired(argv,6)
  with patch("scripts.mojprop_passenger_rpm_verification_diagnostic_readonly_c134.pwd.getpwuid") as pw:
   pw.return_value.pw_name="zomorod2"; d=inspect(runner)
  self.assertFalse(d["rpm_verify_file_available"])
  self.assertFalse(d["files_modified"])

if __name__=="__main__": unittest.main()
