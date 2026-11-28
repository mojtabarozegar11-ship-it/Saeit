import unittest
from scripts.mojprop_passenger_package_defaults_readonly_c130 import parse_setting

class PassengerPackageDefaultsC130Tests(unittest.TestCase):
    def test_accepts_only_allowlisted_absolute_interpreter_paths(self):
        self.assertEqual(parse_setting(b"/usr/bin/python3\n"), "/usr/bin/python3")
        self.assertEqual(parse_setting(b"/opt/cpanel/ea-python311/root/usr/bin/python3.11"),
                         "/opt/cpanel/ea-python311/root/usr/bin/python3.11")
    def test_rejects_traversal_and_untrusted_paths(self):
        for raw in (b"/tmp/python", b"/home/other/venv/bin/python",
                    b"/home/zomorod2/virtualenv/../outside/bin/python",
                    b"python3", b"/usr/bin/python3\nsecret"):
            self.assertIsNone(parse_setting(raw))
    def test_rejects_non_bytes_and_oversize(self):
        self.assertIsNone(parse_setting(" /usr/bin/python3 "))
        self.assertIsNone(parse_setting(b"x" * 1025))

if __name__ == "__main__":
    unittest.main()
