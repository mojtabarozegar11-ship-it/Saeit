"""Focused contract tests for payer-binding modes in central settlement."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase

from mpw_commerce.invoicing import RECEIVERS
from mpw_commerce.models import CommerceInvoice
from mpw_commerce.settlement import SettlementRejected, _verify_evidence

TX = "a" * 64
SENDER = "TA4Wt1DUCqz6YegbnsmqsWC5uUfbdBqPxm"
ISSUED = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
FINALIZED = ISSUED + timedelta(minutes=2)


def invoice(**overrides):
    network, recipient, _ = RECEIVERS["TRX"]
    values = {
        "asset": "TRX",
        "network": network,
        "recipient": recipient,
        "total_usd": 9.90,
        "payer_binding_mode": CommerceInvoice.PayerBinding.GUEST_CHAIN_SENDER,
        "expected_sender": None,
        "sender_challenge_id": None,
        "sender_signature_verified_at": None,
        "site_key": "mojprop",
        "issued_at": ISSUED,
        "expires_at": ISSUED + timedelta(minutes=10),
        "order_id": 501,
        "amount_atomic": "30000000",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def proof(**overrides):
    network, recipient, _ = RECEIVERS["TRX"]
    values = {
        "finalized": True,
        "order_id": 501,
        "network": network,
        "tx_hash": TX,
        "sender": SENDER,
        "recipient": recipient,
        "amount_atomic": 30_000_000,
        "block_timestamp": FINALIZED,
        "backend": network + "-verified",
    }
    values.update(overrides)
    return values


class PayerBindingSettlementContractTests(TestCase):
    def test_guest_sender_is_derived_and_returned_for_receipt(self):
        digest, finalized_at, verified_sender = _verify_evidence(
            invoice(), TX, proof()
        )
        self.assertEqual(len(digest), 64)
        self.assertEqual(finalized_at, FINALIZED)
        self.assertEqual(verified_sender, SENDER)

    def test_guest_sender_mode_is_mojprop_trx_only(self):
        with self.assertRaises(SettlementRejected):
            _verify_evidence(invoice(site_key="mojplaywin"), TX, proof())
        with self.assertRaises(SettlementRejected):
            _verify_evidence(
                invoice(asset="ETH", network="ethereum-mainnet"), TX, proof()
            )

    def test_guest_sender_requires_null_signed_wallet_fields(self):
        with self.assertRaises(SettlementRejected):
            _verify_evidence(
                invoice(expected_sender=SENDER), TX, proof()
            )

    def test_guest_sender_must_be_present_and_case_preserved(self):
        with self.assertRaises(SettlementRejected):
            _verify_evidence(invoice(), TX, proof(sender=""))
        digest, _, sender = _verify_evidence(
            invoice(), TX, proof(sender=SENDER)
        )
        self.assertEqual(sender, SENDER)
        self.assertEqual(len(digest), 64)

    def test_signed_wallet_mode_remains_supported(self):
        network, recipient, _ = RECEIVERS["TRX"]
        signed = invoice(
            payer_binding_mode=CommerceInvoice.PayerBinding.SIGNED_WALLET,
            expected_sender=SENDER,
            sender_challenge_id="challenge-12345678",
            sender_signature_verified_at=ISSUED,
        )
        digest, finalized_at, verified_sender = _verify_evidence(
            signed, TX, proof(sender=SENDER.lower())
        )
        self.assertEqual(len(digest), 64)
        self.assertEqual(finalized_at, FINALIZED)
        self.assertEqual(verified_sender, SENDER.lower())
