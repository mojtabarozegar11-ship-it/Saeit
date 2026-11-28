import unittest
from scripts.mojprop_passenger_rpm_file_manifest_readonly_c131 import parse_owned_paths

class PassengerRpmManifestC131Tests(unittest.TestCase):
    def test_selects_only_expected_passenger_settings_commands(self):
        raw = (b"/usr/bin/ea-passenger-runtime-applications-settings\n"
               b"/opt/cpanel/ea-passenger-runtime/bin/passenger-settings\n"
               b"/usr/share/doc/irrelevant.txt\n")
        self.assertEqual(parse_owned_paths(raw), [
            "/opt/cpanel/ea-passenger-runtime/bin/passenger-settings",
            "/usr/bin/ea-passenger-runtime-applications-settings"])

    def test_rejects_traversal_and_untrusted_paths(self):
        raw = (b"/tmp/ea-passenger-runtime-applications-settings\n"
               b"/usr/bin/../bin/ea-passenger-runtime-applications-settings\n"
               b"/usr/bin/not-a-settings-command\n")
        self.assertEqual(parse_owned_paths(raw), [])

    def test_rejects_non_bytes_oversize_and_malformed_output(self):
        self.assertEqual(parse_owned_paths(""), [])
        self.assertEqual(parse_owned_paths(b"x" * (262144 + 1)), [])
        self.assertEqual(parse_owned_paths(b"/usr/bin/ea-passenger-runtime-applications-settings\xff"), [])

if __name__ == "__main__":
    unittest.main()
