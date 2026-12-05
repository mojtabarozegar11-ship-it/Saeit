from types import SimpleNamespace

from django.test import SimpleTestCase

from mpw_commerce.models import CommerceInvoice
from mpw_commerce.settlement import SettlementRejected, _verify_evidence


class InvoicePayerBindingModeContractTests(SimpleTestCase):
    def test_existing_invoice_contract_defaults_to_signed_wallet(self):
        field = CommerceInvoice._meta.get_field("payer_binding_mode")
        self.assertEqual(field.default, CommerceInvoice.PayerBinding.SIGNED_WALLET)
        self.assertEqual(
            {value for value, _label in field.choices},
            {"signed_wallet", "guest_chain_sender"},
        )

    def test_sender_proof_columns_are_nullable_for_explicit_guest_mode(self):
        for name in (
            "expected_sender",
            "sender_challenge_id",
            "sender_signature_verified_at",
        ):
            with self.subTest(field=name):
                self.assertTrue(CommerceInvoice._meta.get_field(name).null)

    def test_database_constraint_enforces_mutually_exclusive_binding_modes(self):
        names = {constraint.name for constraint in CommerceInvoice._meta.constraints}
        self.assertIn("mpw_invoice_payer_binding_consistent", names)

    def test_guest_mode_is_rejected_by_current_signed_wallet_settlement(self):
        invoice = SimpleNamespace(
            asset="TRX",
            payer_binding_mode=CommerceInvoice.PayerBinding.GUEST_CHAIN_SENDER,
        )
        with self.assertRaisesMessage(
            SettlementRejected, "Guest-chain settlement verifier is not released"
        ):
            _verify_evidence(invoice, "0" * 64, {})
