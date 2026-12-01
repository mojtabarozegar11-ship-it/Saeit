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


    def test_read_only_grants_are_classified_without_disclosing_user(self):
        calls = []
        def runner(args, **kwargs):
            calls.append((args, kwargs))
            return type("Result", (), {
                "returncode": 0,
                "stdout": b'{"result":{"status":1,"data":["SELECT","SHOW VIEW"]}}',
            })()
        result = probe.summarize_candidate_grants(
            [{"database": "zomorod2_mojprop", "users": ["zomorod2_reader"]}],
            env={"PATH": "/usr/bin"},
            runner=runner,
        )
        self.assertTrue(result["grant_inspection_complete"])
        self.assertEqual(result["read_only_user_count"], 1)
        self.assertEqual(result["write_capable_user_count"], 0)
        self.assertEqual(result["no_privilege_user_count"], 0)
        self.assertTrue(result["no_database_usernames_disclosed"])
        self.assertNotIn("zomorod2_reader", str(result))
        self.assertEqual(calls[0][0][-2:], [
            "user=zomorod2_reader", "database=zomorod2_mojprop"
        ])
        self.assertIs(calls[0][1]["capture_output"], True)
        self.assertIs(calls[0][1]["check"], False)
        self.assertEqual(calls[0][1]["timeout"], 15)

    def test_write_capable_grants_are_not_mistaken_for_read_only(self):
        def runner(args, **kwargs):
            return type("Result", (), {
                "returncode": 0,
                "stdout": b'{"result":{"status":1,"data":["SELECT","INSERT","UPDATE"]}}',
            })()
        result = probe.summarize_candidate_grants(
            [{"database": "zomorod2_mojprop", "users": ["zomorod2_app"]}],
            runner=runner,
        )
        self.assertEqual(result["write_capable_user_count"], 1)
        self.assertEqual(result["read_only_user_count"], 0)

    def test_all_privileges_are_write_capable(self):
        def runner(args, **kwargs):
            return type("Result", (), {
                "returncode": 0,
                "stdout": b'{"result":{"status":1,"data":["ALL PRIVILEGES"]}}',
            })()
        self.assertEqual(
            probe.query_user_privileges("zomorod2_mojprop", "zomorod2_app", runner=runner),
            "write_capable",
        )

    def test_empty_grant_list_is_reported_as_no_privileges(self):
        def runner(args, **kwargs):
            return type("Result", (), {
                "returncode": 0,
                "stdout": b'{"result":{"status":1,"data":[]}}',
            })()
        self.assertEqual(
            probe.query_user_privileges("zomorod2_mojprop", "zomorod2_orphan", runner=runner),
            "no_privileges",
        )

    def test_unknown_grant_fails_closed(self):
        def runner(args, **kwargs):
            return type("Result", (), {
                "returncode": 0,
                "stdout": b'{"result":{"status":1,"data":["SUPERUSER"]}}',
            })()
        with self.assertRaisesRegex(ValueError, "UAPI_PRIVILEGE_VALUE_UNRECOGNIZED"):
            probe.query_user_privileges("zomorod2_mojprop", "zomorod2_app", runner=runner)

    def test_failed_uapi_grant_query_fails_closed(self):
        def runner(args, **kwargs):
            return type("Result", (), {"returncode": 1, "stdout": b""})()
        with self.assertRaisesRegex(RuntimeError, "UAPI_PRIVILEGE_QUERY_FAILED"):
            probe.query_user_privileges("zomorod2_mojprop", "zomorod2_app", runner=runner)

    def test_invalid_user_identifier_is_rejected_before_uapi(self):
        calls = []
        def runner(args, **kwargs):
            calls.append(args)
            raise AssertionError("runner must not be called")
        with self.assertRaisesRegex(ValueError, "INVALID_DATABASE_OR_USER_IDENTIFIER"):
            probe.query_user_privileges("zomorod2_mojprop", "x;DROP", runner=runner)
        self.assertEqual(calls, [])

    def test_candidate_with_no_users_reports_complete_but_no_readonly_identity(self):
        result = probe.summarize_candidate_grants([
            {"database": "zomorod2_mojprop", "users": []},
        ])
        self.assertTrue(result["grant_inspection_complete"])
        self.assertEqual(result["candidate_database_count"], 1)
        self.assertEqual(result["inspected_user_count"], 0)
        self.assertEqual(result["read_only_user_count"], 0)


if __name__ == "__main__":
    unittest.main()
