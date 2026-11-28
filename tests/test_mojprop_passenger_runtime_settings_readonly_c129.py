"""C129 pure tests for sanitized cPanel Passenger settings inspection."""
import unittest
from scripts.mojprop_passenger_runtime_settings_readonly_c129 import _safe_python_paths

class PassengerRuntimeSettingsC129Tests(unittest.TestCase):
    def test_extracts_only_allowlisted_python_paths(self):
        raw = (
            b"Passenger Python: /usr/bin/python3\n"
            b"Python executable: /opt/cpanel/ea-python311/root/usr/bin/python3.11\n"
            b"Application interpreter: /home/zomorod2/virtualenv/Saeit-mojprop-live-20261127/3.11/bin/python\n"
            b"SECRET_TOKEN=/tmp/NEVER-RETURN-THIS\n"
        )
        self.assertEqual(_safe_python_paths(raw), [
            "/home/zomorod2/virtualenv/Saeit-mojprop-live-20261127/3.11/bin/python",
            "/opt/cpanel/ea-python311/root/usr/bin/python3.11",
            "/usr/bin/python3",
        ])
        self.assertNotIn("NEVER-RETURN-THIS", repr(_safe_python_paths(raw)))

    def test_rejects_untrusted_paths_and_non_python_paths(self):
        raw = (
            b"Python: /tmp/secret/python\n"
            b"Python: /home/otheruser/virtualenv/app/bin/python\n"
            b"Python: /home/zomorod2/virtualenv/../outside/bin/python\n"
            b"Passenger log: /usr/local/bin/passenger-log\n"
        )
        self.assertEqual(_safe_python_paths(raw), [])

    def test_bounds_output_and_line_count(self):
        self.assertEqual(_safe_python_paths(b"x" * 20000), [])

    def test_non_bytes_input_fails_closed(self):
        self.assertEqual(_safe_python_paths("Python: /usr/bin/python3"), [])

if __name__ == "__main__":
    unittest.main()
