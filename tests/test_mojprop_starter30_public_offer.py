"""Consumer-scope and printable-output tests for the one-product launch branch.

No live site requests, email, wallet, financial account or checkout.
"""
from pathlib import Path
import unittest

from scripts.mojprop_starter30_scorecard import render_private_scorecard
from scripts.mojprop_starter30 import InvalidJournal

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "templates/moj-prop-v4/starter-30-trx/index.html"
RUNBOOK = ROOT / "docs/mojprop/starter30-first-product-release.md"
HISTORICAL = ROOT / "docs/mojprop/historical-static-evidence/9a979b820ac6477b35ab772cf4f6f33ad4c3b035.html"


def journal():
    return [{"session": i, "closing_equity_usd": "1000.00",
             "risk_plan_recorded": True, "reflection_recorded": True}
            for i in range(1, 11)]


class Starter30PublicOfferTests(unittest.TestCase):
    def test_self_contained_english_html(self):
        html = PUBLIC.read_text("utf-8")
        self.assertIn("<!doctype html>", html.lower())
        self.assertIn('lang="en" dir="ltr"', html)

    def test_historical_exact_indicative_30_trx(self):
        text = HISTORICAL.read_text("utf-8")
        self.assertIn("30 TRX", text)
        self.assertIn("indicative one-time price", text)

    def test_historical_paid_checkout_explicitly_disabled(self):
        page = HISTORICAL.read_text("utf-8")
        self.assertIn("Payment not enabled", page)
        self.assertIn("Do not send TRX", page)
        self.assertNotIn('type="submit"', page)

    def test_historical_no_funded_account_claim(self):
        page = HISTORICAL.read_text("utf-8")
        for required in ("No funded account is included", "no live brokerage account",
                         "$1,000", "imaginary", "index,follow"):
            self.assertIn(required.lower(), page.lower())

    def test_no_wallet_or_unreviewed_external_script(self):
        page = PUBLIC.read_text("utf-8")
        self.assertEqual(page.count("<script"), 3)
        self.assertEqual(page.count('<script type="application/ld+json">'), 1)
        self.assertIn('<script defer src="/mpw-measure/tracker.js"></script>', page)
        self.assertIn('<script defer src="/moj-prop/starter-30-trx/checkout-attribution.js"></script>', page)
        self.assertNotIn("tronlink", page.lower())
        self.assertNotIn("tronweb", page.lower())
        self.assertNotIn("walletconnect", page.lower())
        self.assertNotIn("window.location=", page)

    def test_historical_manual_inquiry_is_product_specific(self):
        page = HISTORICAL.read_text("utf-8")
        self.assertIn("MOJPROP-STARTER30", page)
        self.assertIn("/moj-prop/?service=blueprint&amp;package=starter-30-trx#request", page)
        self.assertNotIn("mailto:", page)
        self.assertIn("not an order", page.lower())
        self.assertIn("educational simulation only", page.lower())
        self.assertIn("does not create an order or a paid agreement", page.lower())
        self.assertIn("cancellation and refund rules", page.lower())
        self.assertIn("Current status:", page)

    def test_current_exact_price_and_invoice_boundary(self):
        page = PUBLIC.read_text("utf-8")
        for required in ("30 TRX", "indicative entry fee · admissions closed",
                         'href="/moj-prop-intake/?format=html&amp;service=blueprint&amp;package=starter-30-trx&amp;utm_source=moj_prop&amp;utm_medium=onsite&amp;utm_campaign=starter30_lead&amp;utm_content=free_terms"',
                         "server-issued invoice", "PAID ADMISSIONS ARE CURRENTLY CLOSED",
                         "DO NOT SEND TRX", "no new invoice is being issued"):
            self.assertIn(required, page)
        self.assertEqual(page.lower().count("<form"), 1)
        self.assertIn('<form action="/mojprop-starter30-status/" method="get"', page)
        self.assertNotIn('method="post"', page.lower())
        self.assertNotIn('name="txid"', page.lower())

    def test_current_simulation_and_reward_disclosure(self):
        page = PUBLIC.read_text("utf-8")
        for required in ("No real funded account or customer capital is involved",
                         "$1,000", "60 days", "100%",
                         "2026-11-21/simulation-v2",
                         "company-funded performance reward",
                         "14 qualifying activity days", "USD 10",
                         "reward reserve", "no pass, profit or payout is guaranteed",
                         "no real brokerage account or live trade execution",
                         "index,follow"):
            self.assertIn(required, page)


    def test_current_paid_admission_is_visibly_closed_and_checkout_link_is_absent(self):
        page = PUBLIC.read_text("utf-8")
        self.assertIn("PAID ADMISSIONS ARE CURRENTLY CLOSED — DO NOT SEND TRX.", page)
        self.assertIn("no new invoice is being issued", page.lower())
        self.assertIn("company-funded reward policy", page.lower())
        self.assertNotIn('href="/mojprop-starter30-checkout/"', page)
        self.assertNotIn("Payment is available only through the server-issued invoice", page)

    def test_current_manual_inquiry_remains_distinct_from_checkout(self):
        page = PUBLIC.read_text("utf-8")
        for required in ("MOJPROP-STARTER30",
                         "?service=blueprint&amp;package=starter-30-trx#request",
                         "not a CRM request ID, order, invoice, receipt or authorization",
                         "does not create an order or a paid agreement",
                         "Cancellation and refund:", "Current status:"):
            self.assertIn(required, page)
        self.assertNotIn("mailto:", page)

    def test_product_not_misrouted_to_149_usd_blueprint(self):
        page = PUBLIC.read_text("utf-8")
        # The first-party route carries an explicit canonical package marker;
        # the private CRM proposal generator must not quote the generic USD149
        # Blueprint tariff for this buyer-selected training product.
        self.assertIn("?service=blueprint&amp;package=starter-30-trx#request", page)
        self.assertNotIn("?service=blueprint#request", page)
        self.assertNotIn("?service=audit", page)

    def test_release_document_exists_and_covers_receipts(self):
        text = RUNBOOK.read_text("utf-8")
        for term in ("30,000,000 sun", "Karegar #15", "Saeit #2392",
                     "SOLIDIFIED", "refund", "customer-specific invoice"):
            self.assertIn(term, text)

    def test_downloadable_csv_and_guide_really_exist(self):
        page = PUBLIC.read_text("utf-8")
        for filename in ("journal-template.csv", "journal-guide.txt"):
            self.assertIn('href="./' + filename + '"', page)
            self.assertTrue((PUBLIC.parent / filename).is_file())

    def test_customer_csv_has_ten_empty_sessions(self):
        from scripts.mojprop_starter30_journal_csv import empty_journal_csv
        expected = empty_journal_csv()
        actual = (PUBLIC.parent / "journal-template.csv").read_text("utf-8")
        self.assertEqual(actual, expected)

    def test_journal_guide_contains_no_entitlement_to_real_funding(self):
        guide = (PUBLIC.parent / "journal-guide.txt").read_text("utf-8").lower()
        for phrase in ("not funded", "not withdrawable", "no", "payment"):
            self.assertIn(phrase, guide)

    def test_static_release_does_not_ship_account_or_payment_api(self):
        from scripts.mojprop_starter30_static_release import FILES
        self.assertEqual(set(FILES),
                         {"index.html", "journal-template.csv", "journal-guide.txt", "checkout-attribution.js"})

    def test_starter30_is_in_manual_only_atomic_bundle_not_auto_deployed(self):
        from scripts.update_mojplaywin_moj_prop_catalog import FILES, MANIFEST_SCHEMA
        self.assertIn(Path("starter-30-trx/index.html"), FILES)
        self.assertIn(Path("starter-30-trx/journal-template.csv"), FILES)
        self.assertIn(Path("starter-30-trx/journal-guide.txt"), FILES)
        self.assertEqual(MANIFEST_SCHEMA, "mojprop.static.starter30.v3-preserve-signals")
        from scripts.update_mojplaywin_moj_prop_catalog import PRESERVED_LIVE_FILES
        self.assertEqual(PRESERVED_LIVE_FILES, (Path("signals/index.html"),))
        self.assertNotIn(Path("signals/index.html"), FILES)
        workflow = (ROOT / ".github/workflows/mojplaywin-moj-prop-deploy.yml").read_text("utf-8")
        self.assertIn("github.event_name == 'workflow_dispatch'", workflow)
        self.assertIn("MOJ_PROP_API_PREFLIGHT=PASS", workflow)
        self.assertIn("approved_release_sha:", workflow)
        for required in (
            "inputs.owner_approved_static_release == true",
            "MOJPROP_FULL_DB_APP_MEDIA_RESTORE_VERIFIED",
            "MOJPROP_PASSENGER_TENANT_ISOLATION_VERIFIED",
            "MOJPROP_STATIC_ROLLBACK_VERIFIED",
            "inputs.approved_release_sha == github.sha",
        ):
            self.assertIn(required, workflow)
        self.assertIn("MOJ_PROP_STATUS_API_PREFLIGHT=PASS", workflow)


class Starter30ScorecardTests(unittest.TestCase):
    def test_private_report_is_actual_complete_document(self):
        html = render_private_scorecard(journal(), "MPS30-ABCD1234")
        self.assertIn("<!doctype html>", html.lower())
        self.assertIn("Educational scorecard", html)
        self.assertIn("MPS30-ABCD1234", html)
        self.assertIn("Individual learning recommendations", html)
        self.assertIn("1000.00", html)

    def test_scoring_does_not_claim_funds(self):
        html = render_private_scorecard(journal(), "MPS30-ABCD1234")
        self.assertIn("not owned, funded or withdrawable", html)
        self.assertIn("does not", html)

    def test_specific_loss_recommendation(self):
        rows = journal()
        rows[0]["closing_equity_usd"] = "95.00"
        for r in rows[1:]:
            r["closing_equity_usd"] = "95.00"
        html = render_private_scorecard(rows, "MPS30-ABCD1234")
        self.assertIn("Reduce simulated exposure", html)
        self.assertIn("Session 1: daily loss", html)

    def test_missing_reflection_recommendation(self):
        rows = journal()
        rows[0]["reflection_recorded"] = False
        html = render_private_scorecard(rows, "MPS30-ABCD1234")
        self.assertIn("end-of-session reflection", html)

    def test_case_reference_must_not_accept_html_or_pii(self):
        for value in ("<script>alert(1)</script>", "MPS30-X", "buyer@example.com",
                      "MPS30-ABCD1234?token=secret", "MPS30-abcdefgh"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                render_private_scorecard(journal(), value)

    def test_report_never_turns_bad_journal_into_success(self):
        with self.assertRaises(InvalidJournal):
            render_private_scorecard(journal() + journal(), "MPS30-ABCD1234")

    def test_report_has_no_external_tracking(self):
        html = render_private_scorecard(journal(), "MPS30-ABCD1234")
        self.assertNotIn("<script", html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)

    def test_incomplete_training_is_not_funding_eligibility(self):
        html = render_private_scorecard(journal()[:2], "MPS30-ABCD1234")
        self.assertIn("incomplete_training", html)
        self.assertIn("does not", html)


if __name__ == "__main__":
    unittest.main()
