"""No live DB/network: prove expired invoice writes commit before buyer rejection."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone as utc_timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, override_settings

from config.mojprop_db_router import MOJPROP_DB_ALIAS
from prop_firm import starter30_live as m


RELEASE = {
    "MPW_MOJPROP_DB_ALIAS_ENABLED": True,
    "MPW_MOJPROP_DEPLOYMENT_ENV": "production",
    "MPW_MOJPROP_PRODUCTION_RELEASE_APPROVED": True,
    "MPW_MOJPROP_TRX_RELEASE_ENABLED": True,
    "MPW_MOJPROP_TRX_RPC_ATTESTED": True,
    "MPW_MOJPROP_SELLER_ELIGIBILITY_VERIFIED": True,
    "MPW_MOJPROP_INVOICE_CUSTODY_VERIFIED": True,
    "MPW_MOJPROP_REWARD_RESERVE_VERIFIED": True,
    "MPW_MOJPROP_REWARD_SETTLEMENT_RAIL_VERIFIED": True,
    "MPW_MOJPROP_DELIVERY_RECOVERY_VERIFIED": True,
}


@override_settings(**RELEASE)
class Starter30ExpiryCommitTests(SimpleTestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 21, 12, 0, tzinfo=utc_timezone.utc)
        self.txid = "a" * 64
        self.receiver = "verified-owner-receiver"
        self.payment = MagicMock()
        self.payment.status = m.PropSimulationPayment.Status.AWAITING
        self.payment.expires_at = self.now - timedelta(seconds=1)
        self.payment.issued_at = self.now - timedelta(days=1)
        self.payment.txid = ""
        self.payment.memo_token = "MOJPROP1-" + "A" * 43
        self.payment.recipient = self.receiver
        self.payment.invoice_owner.contract_version = m.TERMS_REF
        self.payment.terms_acceptance_ref = m.TERMS_REF
        self.observation = SimpleNamespace(
            transfer=None,
            transaction_body={
                "txID": self.txid,
                "raw_data": {"data": self.payment.memo_token.encode("utf-8").hex()},
            },
            receipt={"id": self.txid},
        )
        self.transfer = SimpleNamespace(
            tx_hash=self.txid,
            network=m.NETWORK,
            sender="test-sender",
            recipient=self.receiver,
            amount_sun=m.NATIVE_AMOUNT_SUN,
            block_time=self.now,  # strictly outside the expired invoice window
            solidified=True,
        )
        self.events = []
        self.payment.save.side_effect = lambda **kw: self.events.append("saved")
        self.mock_manager = self.enterContext(
            patch("prop_firm.starter30_live.PropSimulationPayment.objects")
        )
        self.lookup = (
            self.mock_manager.using.return_value
            .select_for_update.return_value
            .select_related.return_value
            .get
        )
        self.lookup.side_effect = self._locked_row
        self.mock_atomic = self.enterContext(
            patch("prop_firm.starter30_live.transaction.atomic", side_effect=self._atomic)
        )
        self.mock_clock = self.enterContext(
            patch("prop_firm.starter30_live.timezone.now", side_effect=self._clock)
        )
        self.mock_pair = self.enterContext(
            patch("prop_firm.starter30_live._provider_pair", return_value=(object(), object()))
        )
        self.observation.transfer = self.transfer
        self.mock_manager.using.return_value.get.return_value = self.payment
        self.mock_rpc = self.enterContext(
            patch("prop_firm.starter30_live.query_solidified_observation", return_value=self.observation)
        )
        # Expiry tests use isolated fake receivers. Mock only the separate
        # receiver-pool *attestation boundary*, not the transaction's equality
        # constraint; a mismatched recipient must still fail closed.
        def _exclusive_receiver_check(*, recorded_recipient, onchain_recipient):
            if recorded_recipient != onchain_recipient:
                raise m.InvoiceAttributionUnavailable("incorrect invoice receiver")
            self.events.append("receiver_verified")
        self.mock_receiver_binding = self.enterContext(
            patch(
                "prop_firm.starter30_live.require_payment_binding",
                side_effect=_exclusive_receiver_check,
            )
        )
        self.mock_accounts = self.enterContext(
            patch("prop_firm.starter30_live.PropSimulationAccount")
        )

    def _locked_row(self, **kwargs):
        self.events.append("row_locked")
        return self.payment

    def _clock(self):
        self.events.append("clock_checked")
        return self.now

    @contextmanager
    def _atomic(self, *, using):
        self.assertEqual(using, MOJPROP_DB_ALIAS)
        before_status = self.payment.status
        self.events.append("atomic_enter")
        try:
            yield
        except BaseException:
            # Simulates a database rollback on a raised exception.
            self.payment.status = before_status
            self.events.append("rollback")
            raise
        else:
            self.events.append("commit")

    def _settle(self):
        return m.settle_invoice(invoice_ref="invoice-1", txid=self.txid)

    def test_wrong_memo_is_rejected_before_locked_settlement_or_account_creation(self):
        self.observation.transaction_body["raw_data"]["data"] = (
            ("MOJPROP1-" + "B" * 43).encode("utf-8").hex()
        )
        with self.assertRaisesRegex(m.Starter30PaymentRejected, "Memo"):
            self._settle()
        self.mock_atomic.assert_not_called()
        self.mock_accounts.assert_not_called()
        self.assertEqual(self.payment.status, m.PropSimulationPayment.Status.AWAITING)
        self.payment.save.assert_not_called()

    def test_provider_memo_disagreement_is_rejected_before_settlement(self):
        from copy import deepcopy
        other = SimpleNamespace(
            transfer=self.transfer,
            transaction_body={
                "txID": self.txid,
                "raw_data": {
                    "data": (("MOJPROP1-" + "B" * 43).encode("utf-8").hex())
                },
            },
            receipt={"id": self.txid},
        )
        self.mock_rpc.side_effect = [self.observation, other]
        with self.assertRaisesRegex(m.Starter30PaymentRejected, "Memo"):
            self._settle()
        self.mock_atomic.assert_not_called()
        self.mock_accounts.assert_not_called()
        self.assertEqual(self.payment.status, m.PropSimulationPayment.Status.AWAITING)
        self.payment.save.assert_not_called()

    def test_expired_invoice_is_committed_before_client_exception(self):
        with self.assertRaisesRegex(m.Starter30PaymentRejected, "invoice has expired"):
            self._settle()
        self.assertEqual(self.payment.status, m.PropSimulationPayment.Status.EXPIRED)
        self.payment.save.assert_called_once_with(
            using=MOJPROP_DB_ALIAS, update_fields=["status", "updated_at"]
        )
        self.assertEqual(
            self.events, ["atomic_enter", "row_locked", "receiver_verified", "clock_checked", "saved", "commit"]
        )
        self.mock_accounts.assert_not_called()
        self.mock_rpc.assert_called()
        self.assertEqual(self.mock_rpc.call_count, 2)

    def test_expiry_clock_is_read_after_locked_row(self):
        with self.assertRaises(m.Starter30PaymentRejected):
            self._settle()
        self.assertLess(self.events.index("row_locked"), self.events.index("receiver_verified"))
        self.assertLess(self.events.index("receiver_verified"), self.events.index("clock_checked"))

    def test_repeated_expired_attempt_does_not_write_again(self):
        with self.assertRaisesRegex(m.Starter30PaymentRejected, "invoice has expired"):
            self._settle()
        self.payment.save.reset_mock()
        with self.assertRaisesRegex(m.Starter30PaymentRejected, "invoice has expired"):
            self._settle()
        self.payment.save.assert_not_called()
        self.mock_accounts.assert_not_called()

    def test_out_of_invoice_transfer_window_rolls_back_and_does_not_expire_early(self):
        self.payment.expires_at = self.now + timedelta(hours=1)
        self.transfer.block_time = self.payment.issued_at - timedelta(seconds=1)
        with self.assertRaisesRegex(m.Starter30PaymentRejected, "outside the invoice window"):
            self._settle()
        self.assertEqual(self.payment.status, m.PropSimulationPayment.Status.AWAITING)
        self.payment.save.assert_not_called()
        self.assertIn("rollback", self.events)
        self.assertNotIn("commit", self.events)
        self.mock_accounts.assert_not_called()

    def test_unexpected_save_failure_does_not_claim_committed_expiry(self):
        self.payment.save.side_effect = RuntimeError("database save failed")
        with self.assertRaisesRegex(RuntimeError, "database save failed"):
            self._settle()
        self.assertEqual(self.payment.status, m.PropSimulationPayment.Status.AWAITING)
        self.assertIn("rollback", self.events)
        self.assertNotIn("commit", self.events)
        self.mock_accounts.assert_not_called()

    def test_already_paid_idempotent_reference_preserves_existing_behavior(self):
        self.payment.status = m.PropSimulationPayment.Status.PAID
        self.payment.txid = self.txid
        with patch("prop_firm.starter30_live._paid_result", return_value={"status": "paid"}) as paid:
            result = self._settle()
        self.assertEqual(result, {"status": "paid"})
        paid.assert_called_once_with(self.payment)
        self.payment.save.assert_not_called()
        self.assertIn("commit", self.events)
        self.mock_accounts.assert_not_called()

    def test_on_time_trx_without_wallet_ownership_proof_is_held_even_after_expiry(self):
        # Expiry semantics are preserved, but no unpaid invoice is credited
        # until invoice-bound cryptographic payer ownership proof exists.
        self.transfer.block_time = self.now - timedelta(minutes=5)
        self.payment.payer_hex41 = "41" + "0" * 40
        self.payment.payment_ref = "PAY-test"
        owner = MagicMock()
        owner.invoice_ref = "invoice-1"
        owner.contract_version = m.TERMS_REF
        owner.identity = MagicMock()
        self.payment.invoice_owner = owner
        self.mock_manager.using.return_value.filter.return_value.exists.return_value = False
        # A MagicMock model constructor does not populate fields from kwargs.
        self.mock_accounts.return_value.account_ref = "MOJPROP30-ACC-valid"
        with patch(
            "prop_firm.starter30_live.hex_to_tron_address",
            return_value=self.transfer.sender,
        ), patch(
            "prop_firm.starter30_live._hex_recipient",
            return_value="41" + "0" * 40,
        ), patch(
            "prop_firm.starter30_live._token",
            return_value="MOJPROP30-ACC-valid",
        ):
            with self.assertRaisesRegex(m.Starter30PaymentRejected, "sending wallet ownership has not been cryptographically verified"):
                self._settle()
        self.assertEqual(self.payment.status, m.PropSimulationPayment.Status.AWAITING)
        self.payment.save.assert_not_called()
        self.mock_accounts.assert_not_called()
        self.assertIn("rollback", self.events)

    def test_future_or_post_expiry_transfer_is_never_credited(self):
        self.transfer.block_time = self.now + timedelta(seconds=10)
        with self.assertRaisesRegex(m.Starter30PaymentRejected, "invoice has expired"):
            self._settle()
        self.payment.save.assert_called_once()
        self.assertEqual(self.payment.status, m.PropSimulationPayment.Status.EXPIRED)
        self.mock_accounts.assert_not_called()

    def test_on_time_transfer_without_prior_payer_wallet_binding_is_held(self):
        self.transfer.block_time = self.now - timedelta(minutes=5)
        self.payment.payer_hex41 = None
        self.payment.payment_ref = "PAY-walletless"
        owner = MagicMock()
        owner.invoice_ref = "invoice-1"
        owner.contract_version = m.TERMS_REF
        owner.identity = MagicMock()
        self.payment.invoice_owner = owner
        self.mock_manager.using.return_value.filter.return_value.exists.return_value = False
        self.mock_accounts.return_value.account_ref = "MOJPROP30-ACC-walletless"
        with patch("prop_firm.starter30_live.hex_to_tron_address") as decoder, patch(
            "prop_firm.starter30_live._hex_recipient",
            return_value="41" + "1" * 40,
        ) as encoder, patch(
            "prop_firm.starter30_live._token",
            return_value="MOJPROP30-ACC-walletless",
        ):
            with self.assertRaisesRegex(m.Starter30PaymentRejected, "sending wallet ownership has not been cryptographically verified"):
                self._settle()
        decoder.assert_not_called()
        encoder.assert_not_called()
        self.assertIsNone(self.payment.payer_hex41)
        self.assertEqual(self.payment.status, m.PropSimulationPayment.Status.AWAITING)
        self.payment.save.assert_not_called()
        self.mock_accounts.assert_not_called()

    def test_real_base58_to_hex41_converter_round_trips_valid_network_address(self):
        from services.mpw_tron_independent_solidified_rpc import hex_to_tron_address
        raw = "41" + "0" * 40
        address = hex_to_tron_address(raw)
        from services.mojprop_starter30_tron_settlement import _hex_recipient
        self.assertEqual(_hex_recipient(address), raw)

    def test_expired_invoice_on_time_recovery_stays_held_without_wallet_proof(self):
        # First proof is a valid unrelated 30 TRX transfer outside this invoice.
        # It must not prevent later proof evaluation, but proof cannot credit without wallet ownership.
        with self.assertRaisesRegex(m.Starter30PaymentRejected, "invoice has expired"):
            self._settle()
        self.assertEqual(self.payment.status, m.PropSimulationPayment.Status.EXPIRED)
        self.events.clear()
        self.payment.save.reset_mock()
        # Independently solidified legitimate transfer landed before expiry.
        self.txid = "b" * 64
        self.observation.transaction_body["txID"] = self.txid
        self.transfer.tx_hash = self.txid
        self.transfer.block_time = self.now - timedelta(minutes=5)
        self.payment.payer_hex41 = None
        self.payment.payment_ref = "PAY-recovered"
        owner = MagicMock()
        owner.identity = MagicMock()
        owner.invoice_ref = "invoice-1"
        owner.contract_version = m.TERMS_REF
        self.payment.invoice_owner = owner
        self.mock_accounts.return_value.account_ref = "MOJPROP30-ACC-recovered"
        self.mock_manager.using.return_value.filter.return_value.exists.return_value = False
        with patch("prop_firm.starter30_live._hex_recipient",
                   return_value="41" + "1" * 40), patch(
                "prop_firm.starter30_live._token",
                return_value="MOJPROP30-ACC-recovered"):
            with self.assertRaisesRegex(m.Starter30PaymentRejected, "sending wallet ownership has not been cryptographically verified"):
                self._settle()
        self.assertEqual(self.payment.status, m.PropSimulationPayment.Status.EXPIRED)
        self.payment.save.assert_not_called()
        self.assertIn("rollback", self.events)
        self.mock_accounts.assert_not_called()

    def test_expired_invoice_repeated_late_proofs_do_not_write_or_create_account(self):
        self.payment.status = m.PropSimulationPayment.Status.EXPIRED
        with self.assertRaisesRegex(m.Starter30PaymentRejected, "invoice has expired"):
            self._settle()
        self.payment.save.assert_not_called()
        self.mock_accounts.assert_not_called()
        self.assertIn("commit", self.events)

    def test_early_administrative_expiry_stays_closed(self):
        self.payment.status = m.PropSimulationPayment.Status.EXPIRED
        self.payment.expires_at = self.now + timedelta(hours=1)
        self.transfer.block_time = self.now - timedelta(minutes=5)
        with self.assertRaisesRegex(m.Starter30PaymentRejected, "not awaiting"):
            self._settle()
        self.payment.save.assert_not_called()
        self.mock_accounts.assert_not_called()
        self.assertIn("rollback", self.events)

    def test_other_terminal_invoice_state_is_not_reopened(self):
        self.payment.status = "cancelled"
        self.transfer.block_time = self.now - timedelta(minutes=5)
        with self.assertRaisesRegex(m.Starter30PaymentRejected, "not awaiting"):
            self._settle()
        self.payment.save.assert_not_called()
        self.mock_accounts.assert_not_called()