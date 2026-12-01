import unittest

from scripts import mojprop_cpanel_database_catalog_readonly_20261201 as probe


class MojPropCpanelDatabaseCatalogTests(unittest.TestCase):
    def test_detects_prefixed_mojprop_database_without_disclosing_name(self):
        result = probe.summarize_rows([
            {"database": "zomorod2_mojprop", "disk_usage": "123456", "users": []},
            {"database": "zomorod2_main", "disk_usage": 987654},
        ])
        self.assertTrue(result["schema_recognized"])
        self.assertEqual(result["database_count"], 2)
        self.assertEqual(result["mojprop_candidate_count"], 1)
        self.assertEqual(result["candidates"][0]["size_bytes"], 123456)
        self.assertEqual(result["candidates"][0]["cpanel_user_count"], 0)
        self.assertEqual(result["candidates"][0]["match_class"], "canonical")
        self.assertTrue(result["no_database_names_disclosed"])
        self.assertNotIn("zomorod2_mojprop", str(result))

    def test_detects_compact_case_insensitive_name(self):
        result = probe.summarize_rows([
            {"database": "ZOMOROD2_Moj_Prop", "disk_usage": 7, "users": ["u1"]},
        ])
        self.assertEqual(result["mojprop_candidate_count"], 1)
        self.assertEqual(result["candidates"][0]["match_class"], "canonical")

    def test_no_candidate_is_explicit_zero(self):
        result = probe.summarize_rows([
            {"database": "zomorod2_main", "disk_usage": 1, "users": []},
        ])
        self.assertEqual(result["mojprop_candidate_count"], 0)
        self.assertEqual(result["candidates"], [])

    def test_invalid_identifier_fails_closed(self):
        result = probe.summarize_rows([
            {"database": "zomorod2; DROP DATABASE x", "disk_usage": 1},
        ])
        self.assertFalse(result["schema_recognized"])

    def test_invalid_row_fails_closed(self):
        result = probe.summarize_rows(["not-a-dict"])
        self.assertFalse(result["schema_recognized"])


if __name__ == "__main__":
    unittest.main()
