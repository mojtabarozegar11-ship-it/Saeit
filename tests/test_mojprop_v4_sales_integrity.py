"""Keep MojProp's public sales CTAs tenant-safe and checkout status truthful."""
from pathlib import Path
import unittest


TEMPLATE = (
    Path(__file__).resolve().parents[1]
    / "templates/moj-prop-v4/index.html"
)


class MojPropV4SalesIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = TEMPLATE.read_text(encoding="utf-8")

    def test_educational_brief_stays_on_mojprop_owned_request_route(self):
        self.assertIn('href="/moj-prop-intake/?format=html&amp;service=brief&amp;package=educational-weekly-brief"', self.text)
        self.assertNotIn('href="/moj-prop/brief/"', self.text)
        self.assertNotIn("/commerce/book/1467/", self.text)
        self.assertNotIn("Buy Weekly Brief", self.text)
        self.assertIn("request a written quote (no invoice or payment)", self.text)
        self.assertNotIn("request written invoice", self.text)

    def test_starter30_invoice_and_payment_are_explicitly_closed(self):
        self.assertIn(
            "Checkout and invoice issuance are currently closed",
            self.text,
        )
        self.assertIn("no invoice or TRX is accepted", self.text)
        for stale in (
            "secure 30 TRX invoice issuance is open",
            "invoices are issued only after email and payer-wallet verification",
            "pay only against a unique server-issued 30 TRX invoice",
        ):
            with self.subTest(stale=stale):
                self.assertNotIn(stale, self.text)


if __name__ == "__main__":
    unittest.main()
