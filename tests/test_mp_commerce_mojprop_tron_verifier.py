"""Regression tests for the MojProp-only central TRON settlement adapter.

RPC calls are mocked; these tests prove evidence binding and fail-closed
behavior, not live chain connectivity or production release readiness.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from django.test import override_settings

from services.mpw_trx_walletless_core import PaymentHold, SolidifiedTransfer
from services.mojtaba_tron_owner_receiver import (
    APPROVED_NATIVE_TRX_RECIPIENT,
    owner_merchant_registry,
)

TX = "a" * 64
PAYER = "TA4Wt1DUCqz6YegbnsmqsWC5uUfbdBqPxm"
OTHER_PAYER = "TA9pkx4DFxrEw8JZzUtyDrh2uAat1LDuJL"
ISSUED = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
FINALIZED = ISSUED + timedelta(minutes=2)


def _invoice(**changes):
    values = {
        "pk": 42,
        "order_id": 501,
        "order": SimpleNamespace(customer_id=77),
        "site_key": "mojprop",
        "asset": "TRX",
        "network": "tron-mainnet",
        "recipient": APPROVED_NATIVE_TRX_RECIPIENT,
        "expected_sender": PAYER,
        "amount_atomic": "30000000",
        "total_usd": Decimal("9.90"),
        "quote_usd_per_asset": Decimal("0.000330000000"),
        "issued_at": ISSUED,
        "expires_at": ISSUED + timedelta(minutes=10),
    }
    values.update(changes)
    return SimpleNamespace(**values)


def _transfer(source_id, **changes):
    values = {
        "source_id": source_id,
        "tx_hash": TX,
        "network": "tron-mainnet",
        "recipient": APPROVED_NATIVE_TRX_RECIPIENT,
        "sender": PAYER,
        "amount_sun": 30_000_000,
        "block_time": FINALIZED,
        "solidified": True,
        "transfer_contract": True,
        "execution_success": True,
    }
    values.update(changes)
    return SolidifiedTransfer(**values)


class MojPropCommerceTronVerifierTests(TestCase):
    def setUp(self):
        self.registry = owner_merchant_registry(
            invoice_enabled=True, finality_enabled=True, include_mojprop=True,
        )
        self.flags = {
            "MPW_MOJPROP_TRX_RPC_ATTESTED": True,
            "MPW_MOJPROP_TRX_RELEASE_ENABLED": True,
            "MPW_TRX_MERCHANT_BINDINGS": self.registry,
            "MPW_MOJPROP_RPC_A_SOURCE_ID": "rpc-a",
            "MPW_MOJPROP_RPC_A_OPERATOR_ID": "operator-a",
            "MPW_MOJPROP_RPC_A_ENDPOINT": "https://rpc-a.example.com",
            "MPW_MOJPROP_RPC_A_API_KEY": "",
            "MPW_MOJPROP_RPC_B_SOURCE_ID": "rpc-b",
            "MPW_MOJPROP_RPC_B_OPERATOR_ID": "operator-b",
            "MPW_MOJPROP_RPC_B_ENDPOINT": "https://rpc-b.example.net",
            "MPW_MOJPROP_RPC_B_API_KEY": "",
        }

    def test_two_provider_proof_maps_to_central_settlement_contract(self):
        from services.mpw_commerce_mojprop_tron_verifier import verify_mojprop_tron_invoice

        first, second = _transfer("rpc-a"), _transfer("rpc-b")
        with override_settings(**self.flags):
            with patch(
                "services.mpw_tron_independent_solidified_rpc.solidified_head_height",
                return_value=1000,
            ), patch(
                "services.mpw_tron_independent_solidified_rpc.query_solidified_transfer",
                side_effect=[first, second],
            ), patch(
                "mpw_commerce.models.CommerceReceipt.objects.filter"
            ) as receipt_filter, patch(
                "core.models.LedgerEntry.objects.filter"
            ) as ledger_filter:
                receipt_filter.return_value.exists.return_value = False
                ledger_filter.return_value.exists.return_value = False
                proof = verify_mojprop_tron_invoice(_invoice(), TX)

        self.assertEqual(proof, {
            "finalized": True,
            "order_id": 501,
            "network": "tron-mainnet",
            "tx_hash": TX,
            "sender": PAYER,
            "recipient": APPROVED_NATIVE_TRX_RECIPIENT,
            "amount_atomic": 30_000_000,
            "block_timestamp": FINALIZED,
            "backend": "tron-mainnet-verified",
        })

    def test_wrong_tenant_or_asset_is_rejected_before_rpc(self):
        from services.mpw_commerce_mojprop_tron_verifier import verify_mojprop_tron_invoice

        for changes in (
            {"site_key": "mojplaywin"},
            {"asset": "ETH"},
            {"network": "shasta"},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(PaymentHold):
                    verify_mojprop_tron_invoice(_invoice(**changes), TX)

    def test_missing_mojprop_attestation_fails_closed(self):
        from services.mpw_commerce_mojprop_tron_verifier import verify_mojprop_tron_invoice

        flags = {**self.flags, "MPW_MOJPROP_TRX_RPC_ATTESTED": False}
        with override_settings(**flags):
            with self.assertRaises(PaymentHold):
                verify_mojprop_tron_invoice(_invoice(), TX)

    def test_disabled_or_missing_mojprop_host_binding_fails_closed(self):
        from services.mpw_commerce_mojprop_tron_verifier import verify_mojprop_tron_invoice

        disabled = dict(self.registry)
        disabled["www.mojprop.top"] = {
            **dict(disabled["www.mojprop.top"]), "enabled": False,
        }
        with override_settings(**{**self.flags, "MPW_TRX_MERCHANT_BINDINGS": disabled}):
            with self.assertRaises(PaymentHold):
                verify_mojprop_tron_invoice(_invoice(), TX)

    def test_invoice_receiver_must_match_owner_qr(self):
        from services.mpw_commerce_mojprop_tron_verifier import verify_mojprop_tron_invoice

        with override_settings(**self.flags):
            with self.assertRaises(PaymentHold):
                verify_mojprop_tron_invoice(
                    _invoice(recipient="TA9pkx4DFxrEw8JZzUtyDrh2uAat1LDuJL"), TX
                )

    def test_wrong_sender_is_rejected_case_sensitively(self):
        from services.mpw_commerce_mojprop_tron_verifier import verify_mojprop_tron_invoice

        first = _transfer("rpc-a", sender=OTHER_PAYER)
        second = _transfer("rpc-b", sender=OTHER_PAYER)
        with override_settings(**self.flags):
            with patch(
                "services.mpw_tron_independent_solidified_rpc.solidified_head_height",
                return_value=1000,
            ), patch(
                "services.mpw_tron_independent_solidified_rpc.query_solidified_transfer",
                side_effect=[first, second],
            ), patch(
                "mpw_commerce.models.CommerceReceipt.objects.filter"
            ) as receipt_filter, patch(
                "core.models.LedgerEntry.objects.filter"
            ) as ledger_filter:
                receipt_filter.return_value.exists.return_value = False
                ledger_filter.return_value.exists.return_value = False
                with self.assertRaises(PaymentHold):
                    verify_mojprop_tron_invoice(_invoice(), TX)

    def test_provider_disagreement_on_amount_is_rejected(self):
        from services.mpw_commerce_mojprop_tron_verifier import verify_mojprop_tron_invoice

        with override_settings(**self.flags):
            with patch(
                "services.mpw_tron_independent_solidified_rpc.solidified_head_height",
                return_value=1000,
            ), patch(
                "services.mpw_tron_independent_solidified_rpc.query_solidified_transfer",
                side_effect=[
                    _transfer("rpc-a"),
                    _transfer("rpc-b", amount_sun=29_999_999),
                ],
            ):
                with self.assertRaises(PaymentHold):
                    verify_mojprop_tron_invoice(_invoice(), TX)

    def test_replayed_transaction_is_rejected(self):
        from services.mpw_commerce_mojprop_tron_verifier import verify_mojprop_tron_invoice

        with override_settings(**self.flags):
            with patch(
                "services.mpw_tron_independent_solidified_rpc.solidified_head_height",
                return_value=1000,
            ), patch(
                "services.mpw_tron_independent_solidified_rpc.query_solidified_transfer",
                side_effect=[_transfer("rpc-a"), _transfer("rpc-b")],
            ), patch(
                "mpw_commerce.models.CommerceReceipt.objects.filter"
            ) as receipt_filter:
                receipt_filter.return_value.exists.return_value = True
                with self.assertRaises(PaymentHold):
                    verify_mojprop_tron_invoice(_invoice(), TX)

    def test_invalid_hash_is_rejected(self):
        from services.mpw_commerce_mojprop_tron_verifier import verify_mojprop_tron_invoice

        with self.assertRaises(PaymentHold):
            verify_mojprop_tron_invoice(_invoice(), "not-a-transaction")

