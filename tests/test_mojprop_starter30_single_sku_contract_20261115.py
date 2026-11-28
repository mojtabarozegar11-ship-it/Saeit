"""Fail closed if parallel cycles give one Starter30 SKU two products/prices.

Static assertions only. This module sends no HTTP requests, mail, payments,
TRX transactions, trading orders or customer data anywhere.
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "templates/moj-prop-v4"
HOME = SITE / "index.html"
CATALOG = SITE / "catalog/index.html"
DETAIL = SITE / "starter-30-trx/index.html"
CANONICAL = ROOT / "docs/mojprop/starter30-first-product-release.md"
ARCHIVED = ROOT / "content/mojprop/starter-30-trx-delivery-manual-v1.md"
QUOTE = ROOT / "core/mojprop_offer_draft.py"


class Starter30SingleSkuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = HOME.read_text(encoding="utf-8")
        cls.catalog = CATALOG.read_text(encoding="utf-8")
        cls.detail = DETAIL.read_text(encoding="utf-8")
        cls.contract = CANONICAL.read_text(encoding="utf-8")
        cls.archived = ARCHIVED.read_text(encoding="utf-8")

    def test_one_educational_60_day_service_not_funded_prop_challenge(self):
        self.assertIn("The simulated challenge window is 60 days", self.contract)
        self.assertIn("60-day simulated journal and exercise guide", self.contract)
        self.assertIn("deterministic risk and rule-breach scorecard", self.contract)
        self.assertIn("30 native TRX", self.contract)
        self.assertIn("a 60-day simulated challenge", self.catalog)
        self.assertIn("bounded 60-day simulated challenge journal", self.home)
        self.assertIn("60-day simulated challenge journal template", self.detail)
        self.assertNotIn("two-page", self.home.lower())
        self.assertNotIn("two-page", self.catalog.lower())
        self.assertNotIn("two-page", self.detail.lower())

    def test_public_catalog_exactly_one_starter30_card_with_closed_admission(self):
        marker = '<article class="card" id="starter-30">'
        self.assertEqual(self.catalog.count(marker), 1)
        starter = self.catalog.split(marker, 1)[1].split("</article>", 1)[0]
        self.assertIn("30 native TRX", starter)
        self.assertIn("30 native TRX indicative only · paid admissions closed", starter)
        self.assertIn('href="/moj-prop-intake/?format=html&amp;service=blueprint&amp;package=starter-30-trx"', starter)
        self.assertNotIn('href="/mojprop-starter30-checkout/"', starter)
        self.assertIn("Paid admissions are currently closed", starter)
        self.assertIn("Do not send TRX", starter)
        self.assertNotIn("US$149", starter)
        self.assertIn("package=starter-30-trx#request", starter)
        self.assertIn("30 TRX", self.detail)
        self.assertIn("server-issued invoice", self.detail)
        self.assertIn("PAID ADMISSIONS ARE CURRENTLY CLOSED — DO NOT SEND TRX.", self.detail)
        self.assertIn("2026-11-21/simulation-v2", self.detail)
        self.assertIn("100% of independently verified eligible simulated net profit", self.detail)
        self.assertIn("company-funded performance reward", self.detail)
        self.assertNotIn('href="/mojprop-starter30-checkout/"', self.detail)

    def test_single_consent_based_crm_route_and_no_unmarked_149_dollar_quote(self):
        for page in (self.home, self.catalog, self.detail):
            self.assertIn("package=starter-30-trx#request", page)
        self.assertNotIn("mailto:", self.detail)
        code = QUOTE.read_text(encoding="utf-8")
        self.assertIn("MOJPROP-STARTER30", code)
        self.assertIn("Price WITHHELD: ambiguous Starter30", code)
        self.assertIn("Requested Starter30 reference: 30 native TRX INDICATIVE", code)
        self.assertIn("Payment: DISABLED", code)

    def test_archived_two_page_plan_is_never_canonical_30_trx(self):
        self.assertTrue(self.archived.startswith("# ⚠️ ARCHIVED NONCANONICAL DESIGN"))
        self.assertIn("NOT FOR BUYER OFFER OR FULFILMENT", self.archived)
        self.assertIn("**not** the unique sellable 30 TRX Starter30", self.archived)
        self.assertIn("as historical research", self.archived)
        self.assertIn("60-day simulated challenge journal", self.archived)

    def test_existing_free_signals_remain_separate_not_starter_or_paid(self):
        self.assertIn("freeTierRequested", self.home)
        self.assertIn("Requested free educational example:", self.home)
        self.assertIn("No automatic newsletter, payment or signal delivery", self.home)
        self.assertIn("starterRequested=requestedService==='blueprint'", self.home)
        self.assertIn("MOJPROP-STARTER30", self.home)

    def test_no_wallet_key_trading_or_payment_in_starter_detail(self):
        lower = self.detail.lower()
        for blocked in ("tronweb", "walletconnect", "private key", "send trx now"):
            self.assertNotIn(blocked, lower)
        self.assertEqual(self.detail.count("<script"), 3)
        self.assertEqual(self.detail.count('<script type="application/ld+json">'), 1)
        self.assertIn('<script defer src="/mpw-measure/tracker.js"></script>', self.detail)
        self.assertIn('<script defer src="/moj-prop/starter-30-trx/checkout-attribution.js"></script>', self.detail)
        self.assertIn("Any future payment, if admissions are lawfully reopened, must use only a secure server-issued invoice", self.detail)
        self.assertEqual(lower.count("<form"), 1)
        self.assertIn('<form action="/mojprop-starter30-status/" method="get"', self.detail)
        self.assertNotIn('method="post"', lower)
        self.assertIn("No real funded account or customer capital is involved", self.detail)


if __name__ == "__main__":
    unittest.main()
