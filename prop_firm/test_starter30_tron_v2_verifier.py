"""Integration tests for the pinned server-side TronWeb v2 recovery adapter."""
import json
import shutil
import subprocess
from pathlib import Path

from unittest.mock import patch

from django.test import SimpleTestCase

from prop_firm.starter30_wallet_proof_contract import (
    WalletProofUnavailable,
    issue_wallet_proof_challenge,
    verify_wallet_proof,
)
from services.mojprop_tron_signature import recover_tron_v2_signer


ROOT = Path(__file__).resolve().parents[1]
NODE_HELPER = ROOT / "tools" / "tron-wallet-verifier" / "verify-message-v2.mjs"


class TronV2SignatureRecoveryTests(SimpleTestCase):
    def test_pinned_tronweb_recovers_signer_for_exact_plaintext(self):
        if not shutil.which("node"):
            self.skipTest("Node.js is provisioned in CI for the pinned TronWeb verifier")
        generated = subprocess.run(
            [shutil.which("node"), str(NODE_HELPER), "--self-test"],
            cwd=str(ROOT),
            text=True,
            capture_output=True,
            check=True,
            timeout=10,
            shell=False,
        )
        vector = json.loads(generated.stdout)
        self.assertTrue(vector["ok"])
        recovered = recover_tron_v2_signer(vector["message"], vector["signature"])
        self.assertEqual(recovered, vector["expected_address"])
        tampered_recovery = recover_tron_v2_signer(vector["message"] + "!", vector["signature"])
        self.assertNotEqual(tampered_recovery, vector["expected_address"])

    def test_invalid_signature_fails_closed(self):
        with self.assertRaises(ValueError):
            recover_tron_v2_signer("invoice proof", "0x" + "00" * 65)

    def test_proof_contract_uses_pinned_recovery_and_requires_nonce_claim(self):
        if not shutil.which("node"):
            self.skipTest("Node.js is provisioned in CI for the pinned TronWeb verifier")
        vector_run = subprocess.run(
            [shutil.which("node"), str(ROOT / "tools/tron-wallet-verifier" / "verify-message-v2.mjs"), "--self-test"],
            cwd=str(ROOT), text=True, capture_output=True, check=True, timeout=10, shell=False,
        )
        vector = json.loads(vector_run.stdout)
        identity_run = subprocess.run(
            [shutil.which("node"), str(ROOT / "tools/tron-wallet-verifier" / "test-vector.mjs"), "--new-identity"],
            cwd=str(ROOT), text=True, capture_output=True, check=True, timeout=10, shell=False,
        )
        identity = json.loads(identity_run.stdout)
        invoice = "12345678-1234-4234-8234-123456789abc"
        buyer_digest = "a" * 64
        terms_digest = "b" * 64
        with patch("prop_firm.starter30_wallet_proof_contract.secrets.token_hex", return_value="c" * 64):
            ticket, message = issue_wallet_proof_challenge(
                invoice_ref=invoice,
                buyer_digest=buyer_digest,
                sender=identity["address"],
                recipient=vector["receiver_test_address"],
                terms_digest=terms_digest,
            )
        signed = subprocess.run(
            [shutil.which("node"), str(ROOT / "tools/tron-wallet-verifier" / "test-vector.mjs")],
            input=json.dumps({"message": message, "private_key": identity["private_key"]}), cwd=str(ROOT), text=True,
            capture_output=True, check=True, timeout=10, shell=False,
        )
        signature = json.loads(signed.stdout)["signature"]
        claims = []
        def claim_once(nonce_digest, invoice_ref):
            claims.append((nonce_digest, invoice_ref))
            return True
        recovered = verify_wallet_proof(
            ticket=ticket, message=message, signature=signature,
            expected_invoice=invoice, expected_buyer_digest=buyer_digest,
            expected_sender=identity["address"],
            expected_recipient=vector["receiver_test_address"],
            expected_terms_digest=terms_digest,
            claim_nonce_once=claim_once,
        )
        self.assertEqual(recovered, identity["address"])
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0][1], invoice)
        self.assertEqual(len(claims[0][0]), 64)

        with self.assertRaises(WalletProofUnavailable):
            verify_wallet_proof(
                ticket=ticket, message=message, signature=signature,
                expected_invoice=invoice, expected_buyer_digest=buyer_digest,
                expected_sender=identity["address"],
                expected_recipient=vector["receiver_test_address"],
                expected_terms_digest=terms_digest,
                claim_nonce_once=lambda _nonce, _invoice: False,
            )
