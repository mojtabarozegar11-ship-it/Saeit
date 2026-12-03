"""Fail-closed, offline regression of isolated MojProp migration lineage gate.

All data are fictional: no owner database, customer, payment, email, worker
or live service is contacted or changed.
"""
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, override_settings

from prop_firm import starter30_paid_admission as admission
from prop_firm import starter30_live


NEW = set(admission._REQUIRED_ISOLATED_MIGRATIONS)
PAYMENT = "prop_firm_propsimulationpayment"
NONCE = "prop_firm_propsimulationwalletproofnonce"
RATE_LIMIT = "prop_firm_propsimulationratelimitbucket"
PAYER_CLAIM = "prop_firm_propsimulationpayerclaim"
ROOTS = set(admission._LEGACY_SOURCE_TABLES)


def make_connection(*, applied, tables):
    cursor = Mock()
    cursor.fetchall.return_value = [(name,) for name in sorted(applied)]
    fake = SimpleNamespace(
        cursor=lambda: nullcontext(cursor),
        introspection=SimpleNamespace(table_names=lambda actual_cursor: sorted(tables)),
    )
    return fake, cursor


class MojPropPaidAdmissionMigrationLineageTests(SimpleTestCase):
    def test_01_current_new_migrations_plus_physical_payment_table_are_admissible(self):
        self.assertEqual(
            admission._isolated_migration_lineage_defects(
                applied_names=set(NEW), physical_tables={PAYMENT, NONCE, RATE_LIMIT, PAYER_CLAIM}
            ), ()
        )

    def test_02_orphaned_legacy_initial_marker_blocks(self):
        defects = admission._isolated_migration_lineage_defects(
            applied_names=NEW | {"0001_initial"}, physical_tables={PAYMENT}
        )
        self.assertIn("historical_migrations_not_backed_by_isolated_schema", defects)

    def test_03_valid_legacy_root_does_not_raise_a_false_orphan(self):
        self.assertEqual(
            admission._isolated_migration_lineage_defects(
                applied_names=NEW | {"0001_initial"},
                physical_tables=ROOTS | {PAYMENT, NONCE, RATE_LIMIT, PAYER_CLAIM},
            ), ()
        )

    def test_04_unapplied_unique_receiver_migration_refused(self):
        defects = admission._isolated_migration_lineage_defects(
            applied_names=NEW - {"0006_unique_invoice_receivers"},
            physical_tables={PAYMENT}
        )
        self.assertIn("isolated_shared_receiver_migration_lineage_incomplete", defects)

    def test_04b_shared_receiver_correction_0009_is_mandatory(self):
        defects = admission._isolated_migration_lineage_defects(
            applied_names=NEW - {"0009_single_owner_receiver"},
            physical_tables={PAYMENT}
        )
        self.assertIn("isolated_shared_receiver_migration_lineage_incomplete", defects)

    def test_05_missing_simulation_payment_table_refused(self):
        defects = admission._isolated_migration_lineage_defects(
            applied_names=set(NEW), physical_tables=set()
        )
        self.assertIn("isolated_native_trx_payment_table_missing", defects)

    def test_05b_missing_wallet_nonce_table_refused(self):
        defects = admission._isolated_migration_lineage_defects(
            applied_names=set(NEW), physical_tables={PAYMENT}
        )
        self.assertIn("isolated_wallet_proof_nonce_table_missing", defects)

    def test_05c_missing_rate_limit_bucket_table_refused(self):
        defects = admission._isolated_migration_lineage_defects(
            applied_names=set(NEW), physical_tables={PAYMENT, NONCE}
        )
        self.assertIn("isolated_rate_limit_bucket_table_missing", defects)

    def test_05d_missing_payer_claim_table_refused(self):
        defects = admission._isolated_migration_lineage_defects(
            applied_names=set(NEW), physical_tables={PAYMENT, NONCE, RATE_LIMIT}
        )
        self.assertIn("isolated_payer_claim_table_missing", defects)

    def test_05e_unapplied_payer_claim_migration_refused(self):
        defects = admission._isolated_migration_lineage_defects(
            applied_names=NEW - {"0012_starter30_payer_claim"},
            physical_tables={PAYMENT, NONCE, RATE_LIMIT, PAYER_CLAIM},
        )
        self.assertIn("isolated_shared_receiver_migration_lineage_incomplete", defects)

    def test_05f_unapplied_rate_limit_bucket_migration_refused(self):
        defects = admission._isolated_migration_lineage_defects(
            applied_names=NEW - {"0011_starter30_rate_limit_bucket"},
            physical_tables={PAYMENT, NONCE, RATE_LIMIT, PAYER_CLAIM},
        )
        self.assertIn("isolated_shared_receiver_migration_lineage_incomplete", defects)

    def test_06_non_string_or_unavailable_names_are_never_trusted(self):
        for applied, tables in ((None, set()), (set(), None), ({1}, {PAYMENT})):
            with self.subTest(applied=applied, tables=tables):
                defects = admission._isolated_migration_lineage_defects(
                    applied_names=applied, physical_tables=tables
                )
                self.assertIn("isolated_migration_provenance_unavailable", defects)

    def test_07_real_gate_reads_only_parameterized_migration_names(self):
        from config.mojprop_db_router import MOJPROP_DB_ALIAS
        db, cursor = make_connection(applied=NEW, tables={PAYMENT, NONCE, RATE_LIMIT, PAYER_CLAIM})
        with patch("django.db.connections", {MOJPROP_DB_ALIAS: db}):
            self.assertIsNone(admission.require_live_isolated_migration_lineage())
        cursor.execute.assert_called_once_with(
            "SELECT name FROM django_migrations WHERE app = %s",
            ["prop_firm"],
        )
        cursor.fetchall.assert_called_once()


    def test_07b_single_receiver_schema_rejects_unique_recipient_index(self):
        from config.mojprop_db_router import MOJPROP_DB_ALIAS
        from prop_firm.models import PropSimulationPayerClaim, PropSimulationPayment
        cursor = Mock()
        fake = SimpleNamespace(
            cursor=lambda: nullcontext(cursor),
            introspection=SimpleNamespace(
                get_constraints=lambda actual_cursor, table: (
                    {"claim_digest_unique": {"unique": True, "columns": ["claim_digest"]}}
                    if table == PropSimulationPayerClaim._meta.db_table
                    else {"recipient_unique": {"unique": True, "columns": ["recipient"]}}
                ),
                get_table_description=lambda actual_cursor, table: [
                    SimpleNamespace(name="payer_hex41"),
                    SimpleNamespace(name="wallet_proof_verified_at"),
                    SimpleNamespace(name="wallet_proof_sender_hex41"),
                ],
            ),
        )
        with patch("django.db.connections", {MOJPROP_DB_ALIAS: fake}), \
             override_settings(MPW_MOJPROP_SINGLE_RECEIVER_MODE=True):
            with self.assertRaisesRegex(
                admission.Starter30PaidAdmissionHold,
                "single-receiver mode requires a non-unique recipient column",
            ):
                admission.require_live_unique_invoice_recipient_schema()

    def test_07c_single_receiver_schema_accepts_non_unique_recipient_index(self):
        from config.mojprop_db_router import MOJPROP_DB_ALIAS
        from prop_firm.models import PropSimulationPayerClaim
        cursor = Mock()
        fake = SimpleNamespace(
            cursor=lambda: nullcontext(cursor),
            introspection=SimpleNamespace(
                get_constraints=lambda actual_cursor, table: (
                    {"claim_digest_unique": {"unique": True, "columns": ["claim_digest"]}}
                    if table == PropSimulationPayerClaim._meta.db_table
                    else {"txid_unique": {"unique": True, "columns": ["txid"]}}
                ),
                get_table_description=lambda actual_cursor, table: [
                    SimpleNamespace(name="payer_hex41"),
                    SimpleNamespace(name="wallet_proof_verified_at"),
                    SimpleNamespace(name="wallet_proof_sender_hex41"),
                ],
            ),
        )
        with patch("django.db.connections", {MOJPROP_DB_ALIAS: fake}), \
             override_settings(MPW_MOJPROP_SINGLE_RECEIVER_MODE=True):
            self.assertIsNone(admission.require_live_unique_invoice_recipient_schema())

    def test_07d_single_receiver_schema_requires_wallet_proof_columns(self):
        from config.mojprop_db_router import MOJPROP_DB_ALIAS
        from prop_firm.models import PropSimulationPayerClaim
        cursor = Mock()
        fake = SimpleNamespace(
            cursor=lambda: nullcontext(cursor),
            introspection=SimpleNamespace(
                get_constraints=lambda actual_cursor, table: (
                    {"claim_digest_unique": {"unique": True, "columns": ["claim_digest"]}}
                    if table == PropSimulationPayerClaim._meta.db_table else {}
                ),
                get_table_description=lambda actual_cursor, table: [
                    SimpleNamespace(name="payer_hex41"),
                ],
            ),
        )
        with patch("django.db.connections", {MOJPROP_DB_ALIAS: fake}), \
             override_settings(MPW_MOJPROP_SINGLE_RECEIVER_MODE=True):
            with self.assertRaisesRegex(
                admission.Starter30PaidAdmissionHold,
                "requires durable wallet-proof columns",
            ):
                admission.require_live_unique_invoice_recipient_schema()

    def test_08_false_applied_legacy_root_refuses_new_paid_invoice(self):
        from config.mojprop_db_router import MOJPROP_DB_ALIAS
        db, _ = make_connection(applied=NEW | {"0001_initial"}, tables={PAYMENT})
        with patch("django.db.connections", {MOJPROP_DB_ALIAS: db}):
            with self.assertRaisesRegex(
                admission.Starter30PaidAdmissionHold, "coherent isolated migration"
            ):
                admission.require_live_isolated_migration_lineage()

    def test_09_db_read_error_refuses_without_leaking_database_details(self):
        from config.mojprop_db_router import MOJPROP_DB_ALIAS
        db = SimpleNamespace(
            cursor=Mock(side_effect=RuntimeError("secret-internal-database-name")),
        )
        with patch("django.db.connections", {MOJPROP_DB_ALIAS: db}):
            with self.assertRaises(admission.Starter30PaidAdmissionHold) as found:
                admission.require_live_isolated_migration_lineage()
        self.assertNotIn("secret-internal-database-name", str(found.exception))

    def test_10_preinvoice_checks_migration_after_attestations_and_unique_index(self):
        def enabled(*args, **kwargs):
            return None
        with (
            patch.object(starter30_live, "require_release"),
            patch.object(starter30_live, "_provider_pair",
                         return_value=(object(), object())),
            patch.object(starter30_live, "approved_recipient",
                         return_value="offline-fictional-public-address"),
            patch.object(starter30_live, "_hex_recipient",
                         return_value="41" + "0" * 40),
            patch.object(starter30_live, "attested_receivers",
                         return_value=("offline-fictional-public-address",)),
            patch("prop_firm.starter30_checkout_email.require_email_verification_release"),
            patch.object(admission, "require_paid_admission_readiness",
                         side_effect=enabled) as financial,
            patch.object(admission, "require_live_unique_invoice_recipient_schema",
                         side_effect=enabled) as unique,
            patch.object(admission, "require_live_isolated_migration_lineage",
                         side_effect=admission.Starter30PaidAdmissionHold(
                             "migration history requires independent reconciliation")
                         ) as migration,
        ):
            with self.assertRaises(admission.Starter30PaidAdmissionHold):
                starter30_live.verify_pre_invoice_configuration()
        financial.assert_called_once_with()
        unique.assert_called_once_with()
        migration.assert_called_once_with()

    def test_11_new_gate_never_issues_or_persists_an_invoice(self):
        import inspect
        source = inspect.getsource(admission.require_live_isolated_migration_lineage)
        for token in ("schema_editor(", "MigrationExecutor(", ".save(",
                      "CREATE DATABASE", "ALTER TABLE", "DELETE FROM",
                      "UPDATE ", "INSERT INTO", "migrate(",
                      "send_mail(", "TRX", "subprocess."):
            self.assertNotIn(token, source)
        self.assertIn("SELECT name FROM django_migrations WHERE app = %s", source)


if __name__ == "__main__":
    import unittest
    unittest.main()
