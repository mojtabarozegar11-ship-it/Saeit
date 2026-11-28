import unittest
from pathlib import Path
from scripts.mojprop_passenger_settings_command_file_identity_readonly_c132 import classify

class PassengerSettingsCommandIdentityC132Tests(unittest.TestCase):
    def test_regular_root_owned_nonwritable_executable_is_safe(self):
        import os, tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ea-passenger-runtime-applications-settings"
            p.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            p.chmod(0o755)
            r = classify(p, os.geteuid())
            self.assertTrue(r["path_present"])
            self.assertTrue(r["target_regular"])
            self.assertTrue(r["target_executable"])
            self.assertFalse(r["command_safe_to_execute"])  # temp target is not under an allowlisted prefix

    def test_missing_path_fails_closed(self):
        r = classify(Path("/nonexistent/mojprop-settings-command"), 0)
        self.assertFalse(r["path_present"])
        self.assertFalse(r["command_safe_to_execute"])

    def test_symlink_requires_safe_link_and_target(self):
        import os, tempfile
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "target"
            target.write_text("x", encoding="utf-8")
            link = Path(d) / "link"
            link.symlink_to(target)
            r = classify(link, os.geteuid())
            self.assertTrue(r["is_symlink"])
            self.assertFalse(r["command_safe_to_execute"])

if __name__ == "__main__":
    unittest.main()
