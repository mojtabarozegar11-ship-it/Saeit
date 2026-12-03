"""Offline checkout gate regression coverage; no customer, DB or TRON access."""
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from django.utils import timezone


OPEN = {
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
PATH = "/mojprop-starter30-checkout/"


@override_settings(ALLOWED_HOSTS=["testserver", "mojprop.top", "www.mojprop.top", "mojplaywin.com", "other.example"])
class Starter30CheckoutBoundaryTests(SimpleTestCase):
    def test_each_verified_release_prerequisite_is_necessary(self):
        from prop_firm.starter30_live import release_is_open
        for key in OPEN:
            with self.subTest(flag=key), override_settings(**{
                **OPEN, key: "staging" if key.endswith("_ENV") else False
            }):
                self.assertFalse(release_is_open())
                response = self.client.get(PATH, HTTP_HOST="mojprop.top")
                self.assertContains(response, "Payment is not available")
                self.assertNotContains(response, "Create 30 TRX invoice")
                self.assertNotContains(response, "<form")

    @override_settings(**OPEN)
    def test_open_get_exposes_simple_guest_invoice_form(self):
        with patch("prop_firm.starter30_views.issue_invoice") as issue, \
             patch("prop_firm.starter30_views.settle_invoice") as settle, \
             patch("prop_firm.starter30_views.verify_pre_invoice_configuration") as preflight:
            response = self.client.get(PATH, HTTP_HOST="mojprop.top")
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, "Email a one-time verification code")
            self.assertContains(response, "Create 30 TRX invoice")
            self.assertContains(response, "30 TRX")
            self.assertContains(response, "simulated challenge")
            self.assertContains(response, "after verification under the published payout rules")
            self.assertContains(response, "A sending wallet address and a cryptographic TronLink signature are required")
            self.assertContains(response, "Wallet ownership must be proven with a non-transfer signature")
            self.assertContains(response, "csrfmiddlewaretoken")
            self.assertNotContains(response, "Send to:")
            self.assertContains(response, "name='payer_address'")
            self.assertContains(response, "connectTronLink")
            issue.assert_not_called()
            settle.assert_not_called()
            preflight.assert_called_once_with()

    @override_settings(**OPEN)
    def test_invoice_reservation_hides_receive_address_until_wallet_proof(self):
        receiver = "T" + "1" * 33
        issued = SimpleNamespace(
            recipient=receiver,
            invoice_ref="MOJPROP30-TEST123456789",
            expires_at=timezone.now() + timedelta(hours=1),
        )
        with patch("prop_firm.starter30_views.consume_invoice_issue_limits"), \
             patch("prop_firm.starter30_views.issue_invoice", return_value=issued) as issue:
            response = self.client.post(PATH, {
                "action": "issue",
                "email": "buyer@example.com",
                "payer_address": "T" + "2" * 33,
                "terms": "yes",
            }, HTTP_HOST="mojprop.top")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Do not transfer TRX yet")
        self.assertContains(response, "Create wallet ownership challenge")
        self.assertNotContains(response, receiver)
        issue.assert_called_once()

    @override_settings(**OPEN)
    def test_legacy_mojplaywin_gets_redirect_to_canonical_mojprop(self):
        with patch("prop_firm.starter30_views.issue_invoice") as issue, \
             patch("prop_firm.starter30_views.invoice_status") as status:
            checkout = self.client.get(PATH + "?utm_source=legacy", HTTP_HOST="mojplaywin.com")
            invoice_status = self.client.get(
                "/mojprop-starter30-status/",
                {"invoice": "MOJPROP30-TEST1234567890123456"},
                HTTP_HOST="mojplaywin.com",
            )
            legacy_post = self.client.post(
                PATH, {"action": "issue"}, HTTP_HOST="mojplaywin.com"
            )
        self.assertEqual(checkout.status_code, 302)
        self.assertEqual(
            checkout["Location"],
            "https://mojprop.top" + PATH + "?utm_source=legacy",
        )
        self.assertEqual(invoice_status.status_code, 302)
        self.assertTrue(invoice_status["Location"].startswith(
            "https://mojprop.top/mojprop-starter30-status/?"
        ))
        self.assertEqual(legacy_post.status_code, 404)
        issue.assert_not_called()
        status.assert_not_called()

    @override_settings(**OPEN)
    def test_unrelated_host_is_rejected_before_business_logic(self):
        with patch("prop_firm.starter30_views.issue_invoice") as issue, \
             patch("prop_firm.starter30_views.invoice_status") as status:
            checkout = self.client.get(PATH, HTTP_HOST="other.example")
            invoice_status = self.client.get(
                "/mojprop-starter30-status/",
                {"invoice": "MOJPROP30-TEST1234567890123456"},
                HTTP_HOST="other.example",
            )
        self.assertEqual(checkout.status_code, 404)
        self.assertEqual(invoice_status.status_code, 404)
        issue.assert_not_called()
        status.assert_not_called()

    def test_www_mojprop_host_remains_valid_for_closed_checkout(self):
        response = self.client.get(
            PATH,
            HTTP_HOST="www.mojprop.top",
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No transfer should be sent")

    def test_closed_post_refuses_before_identity_or_network_access(self):
        from prop_firm.starter30_live import issue_invoice, settle_invoice, Starter30ReleaseClosed
        with override_settings(**{**OPEN, "MPW_MOJPROP_TRX_RELEASE_ENABLED": False}):
            with self.assertRaises(Starter30ReleaseClosed):
                issue_invoice(email="invalid", payer_address="invalid", terms_accepted=True)
            with self.assertRaises(Starter30ReleaseClosed):
                settle_invoice(invoice_ref="invalid", txid="invalid")

    def test_public_product_is_not_a_payment_form(self):
        response = self.client.get("/moj-prop/starter-30-trx/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "MOJPROP-STARTER30")
        self.assertContains(response, 'href="/moj-prop-intake/?format=html&amp;service=blueprint&amp;package=starter-30-trx&amp;utm_source=moj_prop&amp;utm_medium=onsite&amp;utm_campaign=starter30_lead&amp;utm_content=free_terms"')
        self.assertNotContains(response, 'href="/mojprop-starter30-checkout/"')
        self.assertContains(response, "New paid admissions and invoice issuance are currently closed")
        self.assertContains(response, "Do not send TRX")
        self.assertContains(response, "No real funded account or customer capital is involved")
        self.assertContains(response, "server-issued invoice")
        self.assertContains(response, '<form action="/mojprop-starter30-status/" method="get"')
        self.assertNotContains(response, 'method="post"')
        self.assertNotContains(response, 'name="txid"')
        self.assertNotContains(response, "private key")
        self.assertNotContains(response, "tronweb")

    @override_settings(**OPEN)
    def test_open_flags_but_invalid_rpc_configuration_hide_invoice_form(self):
        from prop_firm.starter30_live import Starter30PaymentRejected
        with patch(
            "prop_firm.starter30_views.verify_pre_invoice_configuration",
            side_effect=Starter30PaymentRejected("RPC config invalid"),
        ):
            response = self.client.get(PATH, HTTP_HOST="mojprop.top")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Payment is not available")
        self.assertNotContains(response, "Create 30 TRX invoice")
        self.assertNotContains(response, "<form")

    @override_settings(**OPEN)
    def test_invoice_refuses_invalid_provider_configuration_before_db_or_identity_writes(self):
        from services.mpw_trx_walletless_core import PaymentHold
        from prop_firm.starter30_live import (
            Starter30PaymentRejected,
            issue_invoice,
        )
        with patch("prop_firm.starter30_live._provider_pair", side_effect=PaymentHold("misconfigured")), \
             patch("prop_firm.starter30_live.normalize_email") as normalize, \
             patch("prop_firm.starter30_live.PropSimulationIdentity.objects") as identities:
            with self.assertRaisesRegex(Starter30PaymentRejected, "no invoice"):
                issue_invoice(
                    email="buyer@example.com",
                    payer_address="not-validated-yet",
                    terms_accepted=True,
                )
            normalize.assert_not_called()
            identities.assert_not_called()

    @override_settings(**OPEN)
    def test_settlement_configuration_failure_is_controlled_buyer_rejection(self):
        from services.mpw_trx_walletless_core import PaymentHold
        from prop_firm.starter30_live import (
            Starter30PaymentRejected,
            settle_invoice,
        )
        with patch("prop_firm.starter30_live._provider_pair", side_effect=PaymentHold("bad config")), \
             patch("prop_firm.starter30_live.PropSimulationPayment.objects") as payments:
            with self.assertRaisesRegex(Starter30PaymentRejected, "configuration"):
                settle_invoice(invoice_ref="unused", txid="0" * 64)
            payments.assert_not_called()