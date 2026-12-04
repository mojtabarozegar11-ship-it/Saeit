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
                self.assertNotIn("/moj-prop/metrics/click.php", html)
                self.assertNotIn("mojprop-global-cta-events-20261121", html)

    def test_french_and_spanish_customer_copy_is_localized(self):
        localized_pages = {
            "fr": (
                "FORMATION INDÉPENDANTE AU TRADING",
                "Durée de simulation indicative",
                "Solde virtuel de référence",
                "Risque et perte maximale",
                "Comment se préparer",
                "Avant de participer",
                "L’achat de Starter30 est actuellement désactivé.",
                "20 langues · choisir une autre version",
            ),
            "es": (
                "FORMACIÓN INDEPENDIENTE EN TRADING",
                "Duración orientativa de la simulación",
                "Saldo virtual de referencia",
                "Riesgo y límites de pérdidas",
                "Cómo prepararse",
                "Antes de participar",
                "La compra de Starter30 está actualmente deshabilitada.",
                "20 idiomas · elige otra versión",
            ),
        }
        forbidden_english = (
            "INDEPENDENT TRADING EDUCATION",
            "SIMULATED TRADING EDUCATION",
            "Day simulation reference",
            "Virtual reference balance",
            "Illustrative demo risk",
            "02 / Risk &amp; drawdown",
            "03 / How to prepare",
            "04 / Before you join",
            "Starter30 checkout is currently closed.",
            "20 languages · choose another version",
            "The English official page governs program availability and terms.",
        )
        root = Path(settings.BASE_DIR) / "moj-prop" / "languages"
        for locale, anchors in localized_pages.items():
            html = (root / locale / "index.html").read_text(encoding="utf-8")
            with self.subTest(locale=locale):
                self.assertIn(f'<html lang="{locale}"', html)
                for anchor in anchors:
                    self.assertIn(anchor, html)
                for phrase in forbidden_english:
                    self.assertNotIn(phrase, html)


    def test_portuguese_and_turkish_locale_customer_copy_is_localized(self):
        localized_pages = {
            "pt": (
                "FORMAÇÃO INDEPENDENTE EM TRADING",
                "Duração de referência da simulação",
                "Saldo virtual de referência",
                "02 / Risco e limite de perdas",
                "03 / Como se preparar",
                "04 / Antes de participar",
                "A compra do Starter30 está atualmente desativada.",
                "20 idiomas · escolha outra versão",
            ),
            "tr": (
                "BAĞIMSIZ İŞLEM EĞİTİMİ",
                "Simülasyon süresi referansı",
                "Sanal referans bakiyesi",
                "02 / Risk ve kayıp sınırları",
                "03 / Nasıl hazırlanmalı",
                "04 / Katılmadan önce",
                "Starter30 satın alma işlemi şu anda kapalıdır.",
                "20 dil · başka bir sürüm seçin",
            ),
        }
        forbidden_english = (
            "INDEPENDENT TRADING EDUCATION",
            "SIMULATED TRADING EDUCATION",
            "Day simulation reference",
            "Virtual reference balance",
            "Illustrative demo risk",
            "02 / Risk &amp; drawdown",
            "03 / How to prepare",
            "04 / Before you join",
            "Starter30 checkout is currently closed.",
            "20 languages · choose another version",
            "The English official page governs program availability and terms.",
        )
        root = Path(settings.BASE_DIR) / "moj-prop" / "languages"
        for locale, anchors in localized_pages.items():
            html = (root / locale / "index.html").read_text(encoding="utf-8")
            with self.subTest(locale=locale):
                self.assertIn(f'<html lang="{locale}"', html)
                for anchor in anchors:
                    self.assertIn(anchor, html)
                for phrase in forbidden_english:
                    self.assertNotIn(phrase, html)


    def test_egyptian_arabic_locale_customer_copy_is_localized(self):
        path = Path(settings.BASE_DIR) / "moj-prop" / "languages" / "ar-eg" / "index.html"
        html = path.read_text(encoding="utf-8")
        self.assertIn('<html lang="ar-EG" dir="rtl">', html)
        localized = (
            "تعليم مستقل للتداول",
            "تعليم التداول بالمحاكاة",
            "مدة المحاكاة المرجعية بالأيام",
            "الرصيد الافتراضي المرجعي",
            "مخاطر توضيحية في الحساب التجريبي",
            "02 / المخاطر وحدود الخسارة",
            "03 / كيفية الاستعداد",
            "04 / قبل الاشتراك",
            "Starter30 · رسوم دخول 30 TRX · الشروط بالإنجليزية",
            "شراء Starter30 غير متاح حاليًا.",
            "20 لغة · اختر إصدارًا آخر",
            "اختيار اللغة",
            "الصفحة الرسمية الإنجليزية هي المرجع لتوافر البرنامج وشروطه.",
        )
        forbidden_english = (
            "INDEPENDENT TRADING EDUCATION",
            "Moj Prop English edition",
            "SIMULATED TRADING EDUCATION",
            "Example reference metrics",
            "Day simulation reference",
            "Virtual reference balance",
            "Illustrative demo risk",
            "02 / Risk &amp; drawdown",
            "03 / How to prepare",
            "04 / Before you join",
            "Starter30 · 30 TRX entry · English terms",
            "Starter30 checkout is currently closed.",
            "20 languages · choose another version",
            "Choose language",
            "The English official page governs program availability and terms.",
        )
        for phrase in localized:
            self.assertIn(phrase, html)
        for phrase in forbidden_english:
            self.assertNotIn(phrase, html)

    def test_german_locale_customer_copy_is_localized(self):
        path = Path(settings.BASE_DIR) / "moj-prop" / "languages" / "de" / "index.html"
        html = path.read_text(encoding="utf-8")
        self.assertIn('<html lang="de"', html)
        self.assertIn("Tage als Simulationszeitraum", html)
        self.assertIn("Virtuelles Referenzguthaben", html)
        self.assertIn("Risiko und Verlustgrenzen", html)
        self.assertIn("So bereiten Sie sich vor", html)
        self.assertIn("Vor der Teilnahme", html)
        self.assertIn("20 Sprachen", html)
        for untranslated in (
            "Day simulation reference",
            "Virtual reference balance",
            "Illustrative demo risk",
            "02 / Risk &amp; drawdown",
            "03 / How to prepare",
            "04 / Before you join",
            "20 languages · choose another version",
            "Starter30 · 30 TRX entry · English terms",
        ):
            with self.subTest(untranslated=untranslated):
                self.assertNotIn(untranslated, html)
