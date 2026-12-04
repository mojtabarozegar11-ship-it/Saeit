"""Guard active MojProp commercial templates against cross-brand leakage."""
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class MojPropBrandIsolationTests(SimpleTestCase):
    templates = (
        "index.html",
        "catalog/index.html",
        "payment/index.html",
        "signals/index.html",
        "starter-30-trx/index.html",
    )

    def test_active_commercial_pages_use_mojprop_identity_only(self):
        root = Path(settings.BASE_DIR) / "templates" / "moj-prop-v4"
        for relative in self.templates:
            with self.subTest(template=relative):
                html = (root / relative).read_text(encoding="utf-8")
                self.assertNotIn("MojPlayWin", html)
                self.assertNotIn("MOJPLAYWIN", html)
                self.assertNotIn("mojplaywin.com", html)
                self.assertIn("mojprop.top", html)

    def test_main_page_does_not_send_buyers_to_mojplaywin_product_1467(self):
        path = Path(settings.BASE_DIR) / "templates" / "moj-prop-v4" / "index.html"
        html = path.read_text(encoding="utf-8")
        self.assertNotIn("/commerce/book/1467/", html)
        self.assertIn("/moj-prop/signals/", html)

    def test_all_twenty_localized_pages_are_independent_mojprop_editions(self):
        root = Path(settings.BASE_DIR) / "moj-prop" / "languages"
        pages = sorted(root.glob("*/index.html"))
        self.assertEqual(len(pages), 20)
        for page in pages:
            with self.subTest(locale=page.parent.name):
                html = page.read_text(encoding="utf-8")
                self.assertNotIn("MojPlayWin", html)
                self.assertNotIn("MOJPLAYWIN", html)
                self.assertNotIn("mojplaywin.com", html)
                self.assertNotIn("Official English program", html)
                self.assertIn("https://mojprop.top/moj-prop/languages/", html)

[executed on device: zohal.pws-dns.net (360939f1-13d4-4ff7-8484-098de9e1118d)]