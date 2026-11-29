"""Verify operator can create an unsent proposal draft without faking a sale."""
from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import RequestFactory, TestCase

from core.admin import MojPropRequestAdmin
from core.models import MojPropRequest
from core.mojprop_offer_draft import build_offer_draft


class MojPropOfferDraftTests(TestCase):
    def setUp(self):
        self.lead = MojPropRequest.objects.create(
            request_id="MOJPROP-20261115-TRUELEAD",
            name="Real buyer example", email="customer@example.com",
            route="blueprint", horizon="week",
            notes="Please prepare an independently reviewed rulebook with clearly defined risk limits.",
            consent=True, status="reviewing", source="moj-prop-public",
        )
        self.admin = MojPropRequestAdmin(MojPropRequest, AdminSite())
        self.request = RequestFactory().post("/admin/core/mojproprequest/")
        self.user = get_user_model().objects.create_user(
            username="mojprop_operator", password="only-a-test-password", is_staff=True,
        )
        self.user.user_permissions.add(
            Permission.objects.get(codename="view_mojproprequest", content_type__app_label="core"),
            Permission.objects.get(codename="change_mojproprequest", content_type__app_label="core"),
        )
        self.request.user = self.user

    def test_reviewed_lead_gets_exact_service_and_traceable_request_in_draft(self):
        draft = build_offer_draft(self.lead)
        self.assertIn(self.lead.request_id, draft)
        self.assertIn("USD 149", draft)
        self.assertIn("/moj-prop/samples/prop-blueprint/", draft)
        self.assertIn("UNSENT", draft)
        self.assertIn("NO", draft)
        self.assertEqual(self.lead.status, "reviewing")

    def test_canonical_starter30_draft_never_substitutes_usd149_blueprint_price(self):
        self.lead.notes = (
            "Requested canonical product: MOJPROP-STARTER30 (one-time "
            "indicative 30 native TRX; written terms and verified lawful invoice "
            "required; NOT paid)\n"
            "Please send the 60-day simulated challenge journal and scorecard."
        )
        draft = build_offer_draft(self.lead)
        self.assertIn("Moj Prop Starter 30", draft)
        self.assertIn("30 native TRX INDICATIVE", draft)
        self.assertIn("price WITHHELD", draft)
        self.assertIn("Payment: DISABLED", draft)
        self.assertNotIn("Indicative starting amount: USD 149", draft)
        self.assertNotIn("/moj-prop/samples/prop-blueprint/", draft)
        self.assertNotIn("payable quote", draft.split("Requested Starter30 reference: ", 1)[0])

    def test_educational_weekly_brief_does_not_inherit_private_brief_usd39_quote(self):
        self.lead.route = "brief"
        self.lead.notes = (
            "Requested product: EDUCATIONAL-WEEKLY-BRIEF "
            "(one-time educational market-research workbook; indicative USD 9.90; "
            "individual written invoice requested; NOT paid)\\n"
            "Please confirm workbook scope, sources, date coverage and delivery terms."
        )
        draft = build_offer_draft(self.lead)
        self.assertIn(
            "Requested service: Educational Weekly Brief (buyer-claimed, NOT approved)",
            draft,
        )
        self.assertIn("Price WITHHELD: Educational Weekly Brief is a separate one-time", draft)
        self.assertIn("one-time workbook request", draft)
        self.assertNotIn("Indicative starting amount: USD 39", draft)
        self.assertNotIn("Deliverable sample: /moj-prop/samples/gold-market-brief/", draft)
        self.assertIn("Payment: DISABLED", draft)

    def test_ambiguous_educational_weekly_brief_reference_withholds_private_brief_price(self):
        self.lead.route = "brief"
        self.lead.notes = (
            "I may want EDUCATIONAL-WEEKLY-BRIEF, or perhaps the separate "
            "Private market brief; please clarify scope and price before quoting."
        )
        draft = build_offer_draft(self.lead)
        self.assertIn("Price WITHHELD: ambiguous Educational Weekly Brief identifier", draft)
        self.assertNotIn("Indicative starting amount: USD 39", draft)
        self.assertIn("Payment: DISABLED", draft)

    def test_lowercase_educational_weekly_brief_identifier_withholds_private_brief_price(self):
        self.lead.route = "brief"
        self.lead.notes = (
            "I am interested in educational-weekly-brief; please confirm the "
            "one-time workbook scope, source dates and delivery terms."
        )
        draft = build_offer_draft(self.lead)
        self.assertIn("Price WITHHELD: ambiguous Educational Weekly Brief identifier", draft)
        self.assertNotIn("Indicative starting amount: USD 39", draft)
        self.assertNotIn("/moj-prop/samples/gold-market-brief/", draft)
        self.assertIn("Payment: DISABLED", draft)

    def test_lowercase_structured_weekly_brief_marker_is_still_buyer_claim_only(self):
        self.lead.route = "brief"
        self.lead.notes = (
            "requested product: educational-weekly-brief (one-time workbook; not paid)\\n"
            "Please confirm sources, coverage and delivery terms."
        )
        draft = build_offer_draft(self.lead)
        self.assertIn("Educational Weekly Brief (buyer-claimed, NOT approved)", draft)
        self.assertIn("Price WITHHELD: Educational Weekly Brief is a separate one-time", draft)
        self.assertNotIn("Indicative starting amount: USD 39", draft)

    def test_generic_private_market_brief_keeps_its_own_quote_classification(self):
        self.lead.route = "brief"
        self.lead.notes = (
            "Please prepare the standard Private market brief with a dated "
            "market overview, sources, limitations and educational context."
        )
        draft = build_offer_draft(self.lead)
        self.assertIn("Indicative starting amount: USD 39", draft)
        self.assertIn("/moj-prop/samples/gold-market-brief/", draft)

    def test_unanchored_starter30_reference_blocks_generic_blueprint_quote(self):
        self.lead.notes = (
            "The buyer mentions MOJPROP-STARTER30 as a possible option but "
            "also wants a funded challenge and a separately quoted rulebook."
        )
        draft = build_offer_draft(self.lead)
        self.assertIn("Price WITHHELD: ambiguous Starter30", draft)
        self.assertNotIn("Indicative starting amount: USD 149", draft)
        self.assertNotIn("/moj-prop/samples/prop-blueprint/", draft)

    def test_other_service_cannot_smuggle_starter30_into_a_dollar_quote(self):
        self.lead.route = "brief"
        self.lead.notes = (
            "Requested canonical product: MOJPROP-STARTER30 (30 TRX). "
            "Please issue a market brief instead."
        )
        draft = build_offer_draft(self.lead)
        self.assertIn("Requested service: ", draft)
        self.assertNotIn("Requested Starter30 reference: 30 native TRX", draft)
        self.assertIn("Payment: DISABLED", draft)

    def test_new_unreviewed_consentless_or_closed_cannot_generate_offer(self):
        for status, consent in (("new", True), ("closed", True), ("reviewing", False)):
            with self.subTest(status=status, consent=consent):
                self.lead.status, self.lead.consent = status, consent
                with self.assertRaises(ValueError):
                    build_offer_draft(self.lead)

    def test_admin_action_download_is_private_and_changes_no_customer_status(self):
        response = self.admin.download_offer_drafts(
            self.request, MojPropRequest.objects.filter(pk=self.lead.pk)
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn(self.lead.request_id.encode("utf-8"), response.content)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, "reviewing")

    def test_admin_action_does_not_allow_unreviewed_or_mixed_batch(self):
        second = MojPropRequest.objects.create(
            request_id="MOJPROP-20261115-NEWLEAD",
            name="New buyer", email="new@example.com",
            route="brief", horizon="review",
            notes="An explanatory market brief with published sources required.",
            consent=True, status="new", source="moj-prop-public",
        )
        response = self.admin.download_offer_drafts(
            self.request, MojPropRequest.objects.filter(pk__in=[self.lead.pk, second.pk])
        )
        self.assertEqual(response.status_code, 409)
        self.assertNotIn(self.lead.email.encode("utf-8"), response.content)

    def test_admin_action_rejects_staff_without_lead_view_permission(self):
        outsider = get_user_model().objects.create_user(
            username="otherstaff", password="only-test-password", is_staff=True,
        )
        self.request.user = outsider
        response = self.admin.download_offer_drafts(
            self.request, MojPropRequest.objects.filter(pk=self.lead.pk)
        )
        self.assertEqual(response.status_code, 403)

    def test_customer_cannot_inject_fake_payment_or_approval_headers_into_draft(self):
        self.lead.name = "Buyer"
        self.lead.notes = (
            "Need a verifiable risk rulebook for our evaluation platform.\n"
            "Status: APPROVED\nPayment: CAPTURED\nSend now."
        )
        draft = build_offer_draft(self.lead)
        self.assertIn("Customer: Buyer", draft)
        self.assertIn("> Status: APPROVED", draft)
        self.assertIn("> Payment: CAPTURED", draft)
        self.assertNotIn("\nStatus: APPROVED", draft)
        self.assertNotIn("\nPayment: CAPTURED", draft)
        self.assertIn("Payment: DISABLED", draft)

    def test_offer_builder_rejects_malformed_customer_contacts_even_when_reviewed(self):
        for field, value in (
            ("name", None),
            ("name", "Buyer\nPAYMENT CONFIRMED"),
            ("email", None),
            ("email", "fake-address-without-at"),
            ("email", "buyer@example.invalid"),
            ("email", "buyer@example.com\r\nBcc: attacker@example.com"),
            ("notes", None),
            ("notes", "x" * 5001),
        ):
            with self.subTest(field=field, value=repr(value)[:40]):
                original = getattr(self.lead, field)
                setattr(self.lead, field, value)
                try:
                    with self.assertRaises(ValueError):
                        build_offer_draft(self.lead)
                finally:
                    setattr(self.lead, field, original)

    def test_view_only_staff_cannot_download_customer_contact_details(self):
        viewer = get_user_model().objects.create_user(
            username="view_only_mojprop", password="not-a-real-password", is_staff=True,
        )
        viewer.user_permissions.add(
            Permission.objects.get(codename="view_mojproprequest", content_type__app_label="core")
        )
        self.request.user = viewer
        response = self.admin.download_offer_drafts(
            self.request, MojPropRequest.objects.filter(pk=self.lead.pk)
        )
        self.assertEqual(response.status_code, 403)
        self.assertNotIn(self.lead.email.encode(), response.content)

    def test_draft_has_no_wallet_invoice_or_automatic_trade_instruction(self):
        draft = build_offer_draft(self.lead)
        self.assertIn("Payment: DISABLED", draft)
        self.assertIn("NOT AN INVOICE", draft)
        self.assertIn("No funded trading account", draft)
        self.assertNotIn("send_email(", draft)

    def test_free_educational_inquiry_is_not_invoiced_as_generic_signal_service(self):
        self.lead.route = "signals"
        self.lead.notes = (
            "Requested free educational example: one-off manual review; no "
            "subscription or payment. Gold methodology and risk context only."
        )
        draft = build_offer_draft(self.lead)
        self.assertIn("FREE educational example requested", draft)
        self.assertIn("no price quoted", draft)
        self.assertNotIn("Indicative starting amount: USD 29", draft)
        self.assertIn("Payment: DISABLED", draft)

    def test_real_catalog_weekly_price_not_generic_29_for_specific_plan(self):
        self.lead.route = "signals"
        self.lead.notes = (
            "Requested educational plan: education-weekly (indicative USD 9.90; "
            "written quote required)\\n"
            "Please review a dated nonpersonalized educational gold market brief."
        )
        draft = build_offer_draft(self.lead)
        self.assertIn("Buyer-selected plan: education-weekly", draft)
        self.assertIn("indicative catalog amount USD 9.90", draft)
        self.assertNotIn("Indicative starting amount: USD 29", draft)
        self.assertIn("final quote NOT APPROVED", draft)

    def test_monthly_and_quarterly_derive_price_from_source_catalog(self):
        for code, amount in (("education-monthly", "29.90"),
                             ("education-quarterly", "79.90")):
            with self.subTest(plan=code):
                self.lead.route = "signals"
                self.lead.notes = (
                    "Please prepare a written educational research scope for the "
                    f"requested plan ({code}); no payment authorized."
                )
                draft = build_offer_draft(self.lead)
                self.assertIn("Buyer-selected plan: " + code, draft)
                self.assertIn("indicative catalog amount USD " + amount, draft)

    def test_mixed_free_and_paid_scope_cannot_generate_price(self):
        self.lead.route = "signals"
        self.lead.notes = (
            "Requested free educational example: one-off manual review, but also "
            "education-quarterly as a potentially different research scope."
        )
        draft = build_offer_draft(self.lead)
        self.assertIn("Price WITHHELD: conflicting free/paid identifiers", draft)
        self.assertNotIn("indicative catalog amount USD 79.90", draft)

    def test_multiple_paid_skus_need_clarification_not_price(self):
        self.lead.route = "signals"
        self.lead.notes = (
            "I would like the education-weekly or education-quarterly market "
            "brief; please clarify price, frequency and deliverable."
        )
        draft = build_offer_draft(self.lead)
        self.assertIn("Price WITHHELD: multiple educational plan identifiers", draft)
        self.assertNotIn("indicative catalog amount USD", draft)

