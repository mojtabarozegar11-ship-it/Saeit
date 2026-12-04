import os
from pathlib import Path
import tempfile
import unittest

from scripts.mojprop_database_identity_readonly import (
    configured_db_names,
    find_domain_docroot,
    match_summary,
    db_inventory,
)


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

    def test_domaininfo_resolves_exact_mojprop_root(self):
        payload = {
            "result": {
                "status": 1,
                "data": {
                    "domains": [
                        {"domain": "other.example", "documentroot": "/home/zomorod2/other"},
                        {"domain": "mojprop.top", "documentroot": "/home/zomorod2/sites/mojprop"},
                    ]
                },
            }
        }
        self.assertEqual(
            find_domain_docroot(payload["result"]["data"]),
            "/home/zomorod2/sites/mojprop",
        )

    def test_domaininfo_ambiguous_root_fails_closed(self):
        payload = {"domains": [
            {"domain": "mojprop.top", "documentroot": "/home/zomorod2/a"},
            {"domain": "mojprop.top", "documentroot": "/home/zomorod2/b"},
        ]}
        with self.assertRaises(ValueError):
            find_domain_docroot(payload)

    def test_only_allowlisted_db_urls_are_parsed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env_path = root / ".env"
            env_path.write_text(
                "DATABASE_URL=mysql://user:secret@localhost/db_main\n"
                "MPW_MOJPROP_DATABASE_URL=mysql://user:secret@localhost/db_prop?charset=utf8mb4\n"
                "OTHER_SECRET=should_not_be_read\n",
                encoding="utf-8",
            )
            os.chmod(env_path, 0o600)
            result = configured_db_names(root)
            self.assertEqual(result["configured"]["DATABASE_URL"], "db_main")
            self.assertEqual(result["configured"]["MPW_MOJPROP_DATABASE_URL"], "db_prop")
            self.assertNotIn("secret", repr(result))
            self.assertNotIn("should_not_be_read", repr(result))

    def test_duplicate_allowlisted_key_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env_path = root / ".env"
            env_path.write_text(
                "MPW_MOJPROP_DATABASE_URL=mysql://u:p@localhost/db_one\n"
                "MPW_MOJPROP_DATABASE_URL=mysql://u:p@localhost/db_two\n",
                encoding="utf-8",
            )
            os.chmod(env_path, 0o600)
            with self.assertRaises(ValueError):
                configured_db_names(root)


if __name__ == "__main__":
    unittest.main()
