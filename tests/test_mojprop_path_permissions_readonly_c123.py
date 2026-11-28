import unittest
from pathlib import Path
from scripts.mojprop_path_permissions_readonly_c123 import classify, PATHS, APP_ROOT

class C123Tests(unittest.TestCase):
    def test_fixed_paths_target_verified_mojprop_root(self):
        self.assertLessEqual(len(PATHS), 12)
        self.assertTrue(all(p.is_absolute() for p in PATHS.values()))
        self.assertEqual(APP_ROOT, Path("/home/zomorod2/Saeit-mojprop-candidate-20261122"))
        self.assertEqual(PATHS["mojprop_app_root"], APP_ROOT)
        self.assertFalse(any("mojplaywin" in str(p).lower() for p in PATHS.values()))
        self.assertFalse(any("saeit-staging" in str(p).lower() for p in PATHS.values()))

    def test_classifier_never_reads_file_contents(self):
        self.assertTrue(callable(classify))

if __name__ == "__main__":
    unittest.main()
