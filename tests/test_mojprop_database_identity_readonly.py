import unittest
from scripts.mojprop_database_identity_readonly import match_summary, db_inventory


class DatabaseIdentityTests(unittest.TestCase):
    def test_maps_default_and_mojprop_without_emitting_names(self):
        inventory = db_inventory([
            {"database": "db_large_a", "disk_usage": "1000"},
            {"database": "db_mojprop", "disk_usage": "900"},
            {"database": "db_other", "disk_usage": 20},
        ])
        result = match_summary({
            "DATABASE_URL": "db_large_a",
            "MPW_MOJPROP_DATABASE_URL": "db_mojprop",
        }, inventory)
        self.assertEqual(result["DATABASE_URL"]["uapi_size_rank"], 1)
        self.assertEqual(result["MPW_MOJPROP_DATABASE_URL"]["uapi_size_rank"], 2)
        self.assertNotIn("db_mojprop", repr(result))

    def test_missing_dedicated_alias_is_not_guessed(self):
        result = match_summary({"DATABASE_URL": "db_one"}, [(100, "db_one")])
        self.assertTrue(result["DATABASE_URL"]["matched"])
        self.assertFalse(result["MPW_MOJPROP_DATABASE_URL"]["configured"])

    def test_invalid_uapi_row_fails_closed(self):
        with self.assertRaises(ValueError):
            db_inventory([{"database": "db_one", "disk_usage": "unknown"}])


if __name__ == "__main__":
    unittest.main()
