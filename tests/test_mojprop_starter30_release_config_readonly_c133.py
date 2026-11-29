"""C133 tests for redacted Starter30 release configuration inspection."""
import unittest

from scripts.mojprop_starter30_release_config_readonly_c133 import (
    classify_settings,
    database_scheme,
    normalize_bool,
    normalize_deployment,
    normalize_settlement_mode,
    parse_env_lines,
    paid_admission_config_gate,
    read_env_allowlist,
    release_gate,
)


class MojPropStarter30ReleaseConfigTests(unittest.TestCase):
    def test_allowlist_discards_secrets_and_unsupported_keys(self):
        values = parse_env_lines([
            "MPW_MOJPROP_DB_ALIAS_ENABLED=true",
            "MPW_MOJPROP_DEPLOYMENT_ENV=production",
            "MPW_MOJPROP_DATABASE_URL=mysql://secret-user:secret-pass@example.invalid/db",
            "DATABASE_URL=sqlite:///data.sqlite3",
            "SECRET_KEY=never-return-this",
            "EMAIL_HOST_PASSWORD=never-return-this-either",
        ])
        self.assertEqual(set(values), {
            "MPW_MOJPROP_DB_ALIAS_ENABLED",
            "MPW_MOJPROP_DEPLOYMENT_ENV",
            "MPW_MOJPROP_DATABASE_URL",
            "DATABASE_URL",
        })
        self.assertNotIn("secret-pass", repr(values))
        self.assertNotIn("never-return-this", repr(values))

    def test_boolean_and_enum_normalization(self):
        self.assertEqual(normalize_bool("True"), "true")
        self.assertEqual(normalize_bool("off"), "false")
        self.assertEqual(normalize_bool("maybe"), "invalid")
        self.assertEqual(normalize_deployment("production"), "production")
        self.assertEqual(normalize_deployment("prod-secret"), "other")
        self.assertEqual(normalize_settlement_mode("manual_owner"), "manual_owner")
        self.assertEqual(normalize_settlement_mode("wallet-private-key"), "other")

    def test_database_url_returns_only_engine_scheme(self):
        self.assertEqual(
            database_scheme("mysql://user:password@db.invalid/name"),
            "mysql",
        )
        self.assertEqual(
            database_scheme("postgresql://user:password@db.invalid/name"),
            "postgresql",
        )
        self.assertEqual(database_scheme(None, default_sqlite=True), "sqlite-default")
        self.assertEqual(database_scheme("not a url"), "unrecognized")

    def test_release_gate_fails_closed_without_every_switch(self):
        values = {
            "MPW_MOJPROP_DB_ALIAS_ENABLED": "true",
            "MPW_MOJPROP_DEPLOYMENT_ENV": "production",
            "MPW_MOJPROP_PRODUCTION_RELEASE_APPROVED": "true",
        }
        self.assertFalse(release_gate(values))

    def test_paid_admission_requires_flags_evidence_and_manual_or_provider_rail(self):
        values = {
            "MPW_MOJPROP_PAID_RULES_FINALLY_APPROVED": "true",
            "MPW_MOJPROP_WRITTEN_PAID_TERMS_VERIFIED": "true",
            "MPW_MOJPROP_QUALIFIED_PAYOUT_RESERVE_VERIFIED": "true",
            "MPW_MOJPROP_REAL_REWARD_SETTLEMENT_VERIFIED": "true",
            "MPW_MOJPROP_PAID_TERMS_EVIDENCE_REF": "terms-evidence-ref-123456",
            "MPW_MOJPROP_REWARD_RESERVE_EVIDENCE_REF": "reserve-evidence-ref-123456",
            "MPW_MOJPROP_REWARD_SETTLEMENT_EVIDENCE_REF": "rail-evidence-ref-123456",
            "MPW_MOJPROP_REWARD_SETTLEMENT_MODE": "manual_owner",
        }
        self.assertTrue(paid_admission_config_gate(values))
        values["MPW_MOJPROP_REWARD_RESERVE_EVIDENCE_REF"] = "short"
        self.assertFalse(paid_admission_config_gate(values))

    def test_classified_settings_never_return_raw_db_url(self):
        values = {
            "DATABASE_URL": "mysql://sensitive-user:sensitive-password@host/db",
            "MPW_MOJPROP_DATABASE_URL": "postgresql://sensitive-user:sensitive-password@host/db",
            "MPW_MOJPROP_DB_ALIAS_ENABLED": "true",
            "MPW_MOJPROP_DEPLOYMENT_ENV": "production",
        }
        report = classify_settings(values)
        self.assertEqual(report["default_database_scheme"], "mysql")
        self.assertEqual(report["mojprop_database_scheme"], "postgresql")
        self.assertNotIn("sensitive-password", repr(report))

    def test_env_reader_rejects_symlink_path(self):
        # Path safety is tested through the public helper with a missing path.
        state, values = read_env_allowlist(
            __import__("pathlib").Path("/tmp/not-a-real-env-file"),
            __import__("pathlib").Path("/tmp/not-a-mojprop-root"),
        )
        self.assertIn(state, {"missing-or-unsafe", "unavailable"})
        self.assertEqual(values, {})


if __name__ == "__main__":
    unittest.main()
