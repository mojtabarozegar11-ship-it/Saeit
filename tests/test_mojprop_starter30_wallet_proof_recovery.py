from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from django.core import signing
from django.test import SimpleTestCase
from django.utils import timezone

from prop_firm import starter30_wallet_proof as proof
from prop_firm.models import PropSimulationPayment
from prop_firm.simulation_policy import SIMULATION_POLICY


class Starter30WalletProofRecoveryTests(SimpleTestCase):
    def test_lost_success_response_can_retry_same_consumed_challenge(self):
        now = timezone.now()
        invoice_ref = "MOJPROP30-RECOVERY12345678"
        message = "exact invoice-bound signed challenge"
        payer_hex41 = "41" + "1" * 40
        sender = "T" + "1" * 33
        recipient = "T" + "2" * 33
        nonce = "c" * 64
        nonce_digest = __import__("hashlib").sha256(
            ("mojprop-starter30-wallet-control-v1:" + nonce).encode("ascii")
        ).hexdigest()

        owner = SimpleNamespace(
            buyer_email_digest="a" * 64,
            contract_version=SIMULATION_POLICY.contract_version,
        )
        payment = SimpleNamespace(
            pk=7,
            status=PropSimulationPayment.Status.AWAITING,
            product="MOJPROP-STARTER30",
            network="tron-mainnet",
            amount_sun=30_000_000,
            terms_acceptance_ref=SIMULATION_POLICY.contract_version,
            expires_at=now + timedelta(hours=1),
            payer_hex41=payer_hex41,
            recipient=recipient,
            invoice_owner=owner,
            wallet_proof_verified_at=None,
            wallet_proof_sender_hex41=None,
            memo_token=None,
            save=Mock(),
        )
        nonce_row = SimpleNamespace(
            expires_at=now + timedelta(minutes=10),
            sender_hex41=payer_hex41,
            message=message,
            consumed_at=None,
            save=Mock(),
        )

        payment_manager = MagicMock()
        payment_manager.using.return_value.select_related.return_value.get.return_value = payment
        payment_manager.using.return_value.select_for_update.return_value.get.return_value = payment
        nonce_manager = MagicMock()
        nonce_manager.using.return_value.select_for_update.return_value.filter.return_value.first.return_value = nonce_row

        @contextmanager
        def atomic(*, using):
            yield

        def verify_and_claim(**kwargs):
            claimed = kwargs["claim_nonce_once"](nonce_digest, invoice_ref)
            if not claimed:
                raise proof.Starter30WalletProofRejected("nonce claim rejected")
            return sender

        with (
            patch.object(proof.PropSimulationPayment, "objects", payment_manager),
            patch.object(proof.PropSimulationWalletProofNonce, "objects", nonce_manager),
            patch.object(proof, "hex_to_tron_address", return_value=sender),
            patch.object(proof.signing, "loads", return_value={"nonce": nonce}),
            patch.object(proof, "verify_wallet_proof", side_effect=verify_and_claim),
            patch.object(proof.transaction, "atomic", atomic),
        ):
            first = proof.verify_payment_wallet_challenge(
                invoice_ref=invoice_ref, ticket="signed-ticket", message=message, signature="signature"
            )
            self.assertEqual(first["status"], "verified")
            self.assertIsNotNone(payment.wallet_proof_verified_at)
            self.assertEqual(payment.wallet_proof_sender_hex41, payer_hex41)
            self.assertIsNotNone(nonce_row.consumed_at)

            # Simulate the HTTP response being lost after the durable commit.
            second = proof.verify_payment_wallet_challenge(
                invoice_ref=invoice_ref, ticket="signed-ticket", message=message, signature="signature"
            )
            self.assertEqual(second["status"], "verified")
            self.assertEqual(second["wallet"], sender)
            self.assertEqual(payment.wallet_proof_sender_hex41, payer_hex41)
            self.assertEqual(nonce_row.save.call_count, 1)