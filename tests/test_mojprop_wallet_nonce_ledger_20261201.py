"""Tests for the isolated Starter30 wallet nonce replay ledger."""
from unittest.mock import Mock, patch

from django.db import IntegrityError, OperationalError
from django.test import SimpleTestCase

from prop_firm.models import PropSimulationWalletNonce
from prop_firm.starter30_wallet_nonce_ledger import claim_wallet_proof_nonce_once


class Starter30WalletNonceLedgerTests(SimpleTestCase):
    def setUp(self):
        self.digest = "a" * 64
        self.invoice = "MOJPROP30-EXACTINV12345678"
        self.buyer = "b" * 64
        self.manager = Mock()
        self.manager.create.return_value = object()

    def invoke_with(self, create_side_effect=None):
        if create_side_effect is not None:
            self.manager.create.side_effect = create_side_effect
        with patch.object(
            PropSimulationWalletNonce.objects,
            "using",
            return_value=self.manager,
        ), patch(
            "prop_firm.starter30_wallet_nonce_ledger.transaction.atomic"
        ):
            return claim_wallet_proof_nonce_once(
                self.digest, self.invoice, self.buyer
            )

    def test_valid_claim_stores_only_digest_and_binding_fields(self):
        self.assertIs(self.invoke_with(), True)
        self.manager.create.assert_called_once_with(
            nonce_digest=self.digest,
            invoice_ref=self.invoice,
            buyer_digest=self.buyer,
        )

    def test_unique_collision_is_a_rejected_replay(self):
        self.assertIs(self.invoke_with(IntegrityError("duplicate")), False)

    def test_database_outage_propagates_for_fail_closed_caller(self):
        with self.assertRaises(OperationalError):
            self.invoke_with(OperationalError("database unavailable"))

    def test_invalid_claim_fields_are_rejected_before_database_access(self):
        for values in (
            ("A" * 64, self.invoice, self.buyer),
            (self.digest, "short", self.buyer),
            (self.digest, self.invoice, "not-a-digest"),
        ):
            with self.subTest(values=values):
                with self.assertRaises(ValueError):
                    claim_wallet_proof_nonce_once(*values)
        self.manager.create.assert_not_called()
