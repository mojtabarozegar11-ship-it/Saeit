"""Ensure accessible research enquiries preserve canonical plan and quote scope."""
from django.test import RequestFactory, SimpleTestCase

from core.mojprop_accessible_intake import BRIEF_PRICE_USD, _safe_service_prefill, request_form
from core.mojprop_catalog_contract import SERVICES
from services.mojtaba_signal_catalog import PLANS


class SignalAccessiblePlanIntakeTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_all_plans_use_server_catalog_prices(self):
        for code, plan in PLANS.items():
            with self.subTest(code=code):
                request = self.factory.get(
                    "/moj-prop-intake/", {"service": "signals", "plan": code, "price": "0.01"}
                )
                selected, notes = _safe_service_prefill(request)
                self.assertEqual(selected, "signals")
                self.assertEqual(
                    notes.splitlines()[0],
                    f"Requested educational plan: {code} (indicative USD {plan.price_usd:.2f}; written quote required)",
                )
                self.assertNotIn("0.01", notes)
                self.assertIn("unpaid request", notes)

    def test_unknown_duplicate_and_free_hint_never_quote_paid_plan(self):
        for suffix in ("plan=bad", "plan=education-weekly&plan=education-monthly",
                       "plan=education-weekly&tier=free"):
            request = self.factory.get("/moj-prop-intake/?service=signals&" + suffix)
            selected, notes = _safe_service_prefill(request)
            self.assertEqual(selected, "signals")
            self.assertNotIn("Requested educational plan:", notes)

    def test_direct_form_has_plan_links_and_one_time_purchase_link(self):
        request = self.factory.get("/moj-prop-intake/?service=signals")
        response = request_form(request)
        html = response.content.decode()
        for code in PLANS:
            self.assertIn("service=signals&amp;plan=" + code, html)
        self.assertIn(
            "/moj-prop-intake/?format=html&amp;service=brief&amp;package=educational-weekly-brief",
            html,
        )
        self.assertNotIn("/moj-prop/brief/", html)
        self.assertNotIn("/commerce/book/1467/", html)
        self.assertIn("csrfmiddlewaretoken", html)
        self.assertIn("no charge", html)
        self.assertNotIn("/commerce/trx-easy/start/", html)


    def test_one_time_weekly_brief_keeps_its_own_product_identity(self):
        request = self.factory.get(
            "/moj-prop-intake/?format=html&service=brief&package=educational-weekly-brief",
            secure=True,
        )
        selected, notes = _safe_service_prefill(request)
        self.assertEqual(selected, "brief")
        self.assertIn("EDUCATIONAL-WEEKLY-BRIEF", notes)
        self.assertIn(f"USD {BRIEF_PRICE_USD}", notes)
        self.assertEqual(BRIEF_PRICE_USD, next(item.from_usd for item in SERVICES if item.route == "brief"))
        self.assertIn("NOT paid", notes)
        self.assertIn("not a live signal subscription", notes)
        html = request_form(request).content.decode("utf-8")
        self.assertIn('action="/moj-prop-intake/?format=html&amp;service=brief&amp;package=educational-weekly-brief"', html)
        self.assertIn(f"Educational Weekly Brief — USD {BRIEF_PRICE_USD} indicative price", html)
        self.assertNotIn("USD 9.90", html)
        self.assertIn('name="service"', html)
        self.assertIn("no payment", html.lower())
        self.assertNotIn("/commerce/book/1467/", html)

    def test_unknown_or_duplicate_brief_package_fails_closed(self):
        for query in (
            "service=brief&package=unknown",
            "service=brief&package=educational-weekly-brief&package=educational-weekly-brief",
            "service=signals&package=educational-weekly-brief",
            "service=blueprint&package=educational-weekly-brief",
        ):
            with self.subTest(query=query):
                request = self.factory.get("/moj-prop-intake/?" + query)
                self.assertEqual(_safe_service_prefill(request), (None, ""))

    def test_brief_validation_retry_preserves_fixed_product_without_echoing_pii(self):
        request = self.factory.post(
            "/moj-prop-intake/?format=html&service=brief&package=educational-weekly-brief",
            data={"service": "brief", "name": "Sensitive Person",
                  "notes": "PRIVATE CUSTOMER NOTES", "consent": "on"},
            secure=True,
        )
        self.assertEqual(_safe_service_prefill(request), (None, ""))
        selected, notes = _safe_service_prefill(
            request, allow_brief_post_retry=True
        )
        self.assertEqual(selected, "brief")
        self.assertIn("EDUCATIONAL-WEEKLY-BRIEF", notes)
        html = request_form(
            request, error="Please review the submission."
        ).content.decode("utf-8")
        self.assertIn("EDUCATIONAL-WEEKLY-BRIEF", html)
        self.assertIn("service=brief&amp;package=educational-weekly-brief", html)
        self.assertNotIn("Sensitive Person", html)
        self.assertNotIn("PRIVATE CUSTOMER NOTES", html)

    def test_other_service_does_not_gain_signal_checkout_link(self):
        request = self.factory.get("/moj-prop-intake/?service=brief&plan=education-weekly")
        self.assertNotIn("/commerce/book/1467/", request_form(request).content.decode())
