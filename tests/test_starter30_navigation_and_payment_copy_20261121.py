from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / "core" / "templates" / "mojplaywin" / "home.html"
MOJ_PROP = ROOT / "templates" / "moj-prop-v4" / "index.html"
STARTER30 = ROOT / "templates" / "moj-prop-v4" / "starter-30-trx" / "index.html"


class Starter30NavigationAndPaymentCopyTests(unittest.TestCase):
    def test_home_links_canonical_rules_and_free_request_not_disabled_checkout(self):
        source = HOME.read_text(encoding="utf-8")
        self.assertIn('href="/moj-prop/starter-30-trx/"', source)
        self.assertIn('id="starter30-featured"', source)
        self.assertNotIn('href="/mojprop-starter30-checkout/"', source)
        self.assertNotIn("Go to secure 30 TRX checkout", source)
        self.assertIn(
            'href="/moj-prop-intake/?format=html&amp;service=blueprint&amp;package=starter-30-trx"',
            source,
        )
        self.assertIn('href="/moj-prop/signals/"', source)
        self.assertIn("No TRX payment is available at present.", source)
        self.assertIn("The free request does not charge you", source)

    def test_home_maintains_original_layout_and_existing_store_research_routes(self):
        source = HOME.read_text(encoding="utf-8")
        for marker in (
            'class="mw-shell"',
            'class="mw-hero"',
            'class="mw-actions"',
            'href="/store/"',
            'href="/research/"',
            'id="starter30-featured"',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, source)
        self.assertEqual(source.count('id="starter30-featured"'), 1)

    def test_moj_prop_separates_plan1_prelaunch_from_starter30_payment(self):
        source = MOJ_PROP.read_text(encoding="utf-8")
        self.assertIn('href="/moj-prop/starter-30-trx/">Open the canonical Starter30 page', source)
        self.assertIn('href="/moj-prop/rules/">Read the published Starter30 rules', source)
        self.assertIn("MOJ-PROP-01 (the proposed two-stage simulated evaluation route) remains prelaunch", source)
        self.assertIn("Starter30 — Free written terms", source)
        self.assertNotIn("Starter 30 — 30 TRX</a>", source)
        self.assertIn("Starter30 payment:", source)
        self.assertNotIn("paid challenges, live accounts, KYC, automatic payment and profit guarantees are not active", source)

    def test_starter30_uses_current_closed_admission_and_reward_message(self):
        source = STARTER30.read_text(encoding="utf-8")
        self.assertIn("PAID ADMISSIONS ARE CURRENTLY CLOSED — DO NOT SEND TRX.", source)
        self.assertIn("no new invoice is being issued", source.lower())
        self.assertIn("2026-11-21/simulation-v2", source)
        self.assertIn("100% of independently verified eligible simulated net profit", source)
        self.assertIn("company-funded performance reward", source)
        self.assertIn("reward reserve and actual settlement rail are not yet independently verified", source)
        self.assertNotIn('href="/mojprop-starter30-checkout/"', source)
        self.assertNotIn("100% of every profit earned by the trader is paid", source)


if __name__ == "__main__":
    unittest.main()
