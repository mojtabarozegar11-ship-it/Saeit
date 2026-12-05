"""Offline Starter30 buyer UX and truthful fulfilment event regression.

Does not send any POST, native TRX, email, payment, customer data or DB write.
"""
from pathlib import Path
from unittest.mock import patch
from django.test import SimpleTestCase, override_settings
from prop_firm.starter30_views import _buyer_portal_link

ROOT = Path(__file__).resolve().parents[1]
CHECKOUT = ROOT / "prop_firm/starter30_views.py"
OPEN = {
    "ALLOWED_HOSTS": ["testserver", "mojprop.top"],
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
PORTAL_FLAGS = {
    "MPW_MOJPROP_BUYER_PORTAL_APPROVED": True,
    "MPW_MOJPROP_BUYER_TRANSACTIONAL_EMAIL_APPROVED": True,
    "MPW_MOJPROP_BUYER_SHARED_RATE_LIMIT_VERIFIED": True,
    "MPW_MOJPROP_BUYER_DELIVERY_RECOVERY_VERIFIED": True,
}


class Starter30LiveMobileAndDeliveryIntegrityTests(SimpleTestCase):
    @override_settings(**OPEN)
    def test_get_has_normal_checkbox_and_full_disclosure_links(self):
        with patch("prop_firm.starter30_views.verify_pre_invoice_configuration"):
            with patch("prop_firm.starter30_views._record_funnel_event") as telemetry:
                response = self.client.get(
                    "/mojprop-starter30-checkout/",
                    HTTP_HOST="mojprop.top",
                )
        self.assertEqual(response.status_code, 200)
        page = response.content.decode()
        self.assertIn("input:not([type=checkbox])", page)
        self.assertIn("input[type=checkbox]{width:auto;", page)
        # Guest checkout is payable after syntax-valid email and terms only.
        self.assertNotIn("name='action' value='request_email_code'", page)
        self.assertNotIn("Email a one-time verification code", page)
        self.assertIn("name='terms' value='yes' required", page)
        self.assertIn("name='email' type='email' required", page)
        self.assertIn("name='payer_address'", page)
        self.assertIn("Create 30 TRX invoice", page)
        self.assertIn("href='/moj-prop/rules/'", page)
        self.assertIn("href='/moj-prop/payment/'", page)
        self.assertNotIn("href='/mojprop-buyer-portal/'", page)
        telemetry.assert_called_once()

    def test_private_buyer_account_link_never_bypasses_owner_hold(self):
        with override_settings(**PORTAL_FLAGS):
            self.assertIn("/mojprop-buyer-portal/", _buyer_portal_link())
        for flag in PORTAL_FLAGS:
            with self.subTest(flag=flag):
                with override_settings(**{**PORTAL_FLAGS, flag: False}):
                    self.assertEqual(_buyer_portal_link(), "")

    @override_settings(ALLOWED_HOSTS=["testserver", "mojprop.top", "mojplaywin.com"])
    def test_legacy_head_requests_redirect_before_invoice_or_status_logic(self):
        with patch("prop_firm.starter30_views.issue_invoice") as issue:
            with patch("prop_firm.starter30_views.invoice_status") as status:
                checkout = self.client.head(
                    "/mojprop-starter30-checkout/?utm_source=legacy",
                    HTTP_HOST="mojplaywin.com",
                )
                invoice_status = self.client.head(
                    "/mojprop-starter30-status/?invoice=MOJPROP30-TEST1234567890123456",
                    HTTP_HOST="mojplaywin.com",
                )
        self.assertEqual(checkout.status_code, 302)
        self.assertEqual(
            checkout["Location"],
            "https://mojprop.top/mojprop-starter30-checkout/?utm_source=legacy",
        )
        self.assertEqual(invoice_status.status_code, 302)
        self.assertTrue(
            invoice_status["Location"].startswith(
                "https://mojprop.top/mojprop-starter30-status/?"
            )
        )
        issue.assert_not_called()
        status.assert_not_called()

    def test_payment_is_not_misreported_as_educational_delivery(self):
        src = CHECKOUT.read_text(encoding="utf8")
        self.assertIn('_record_funnel_event(request, "payment_confirmed")', src)
        self.assertNotIn('_record_funnel_event(request, "delivery_success")', src)
        self.assertIn("Do not manufacture delivery_success", src)
        self.assertIn("<h1>Payment confirmed</h1>", src)
        self.assertIn("are not confirmed by this payment receipt", src)
        self.assertIn("Do not send a second payment for this invoice", src)
        self.assertNotIn("<h1>Simulation activated</h1>", src)
        self.assertIn("settle_invoice(", src)
        self.assertIn("_buyer_portal_link()", src)
        self.assertNotIn("send_mail(", src)
        self.assertNotIn("triggerSmartContract(", src)


if __name__ == "__main__":
    import unittest
    unittest.main()
