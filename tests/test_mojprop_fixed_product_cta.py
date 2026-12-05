from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "templates/moj-prop-v4/mojprop-top-commercial.html"


def test_starter30_fixed_product_uses_direct_checkout_route():
    html = TEMPLATE.read_text(encoding="utf-8")
    assert 'href="/mojprop-starter30-checkout/"' in html
    assert "Continue to Starter30 checkout" in html
    assert 'href="/moj-prop-intake/?format=html&amp;service=blueprint&amp;package=starter-30-trx"' not in html


def test_signal_fixed_plans_are_not_routed_to_manual_quote_forms():
    html = TEMPLATE.read_text(encoding="utf-8")
    assert "education-weekly" not in html
    assert "education-monthly" not in html
    assert "education-quarterly" not in html
    assert "Direct checkout is not yet released" in html


def test_custom_enquiry_is_separate_and_optional():
    html = TEMPLATE.read_text(encoding="utf-8")
    assert 'id="custom-services"' in html
    assert "not a prerequisite for purchasing any fixed catalog product" in html
    assert 'href="#custom-services">Custom services</a>' in html


def test_buyer_journey_describes_server_created_order_after_selection():
    html = TEMPLATE.read_text(encoding="utf-8")
    assert "DIRECT PRODUCT PURCHASE" in html
    assert "server creates the buyer-bound order and invoice after product selection" in html
    assert "No pre-sale request is required" in html


def test_sales_footer_does_not_route_fixed_product_buyers_to_a_lead_form():
    html = TEMPLATE.read_text(encoding="utf-8")
    footer_match = re.search(r"<footer\b[^>]*>(.*?)</footer>", html, flags=re.IGNORECASE | re.DOTALL)
    assert footer_match is not None, "commercial footer must exist"
    footer = footer_match.group(1)
    footer_links = re.findall(r'<a\b[^>]*href="([^"]+)"', footer, flags=re.IGNORECASE)
    assert footer_links == ["#custom-services"]
    assert "/moj-prop-intake/" not in footer
    assert "service=blueprint&horizon=review" not in footer
    assert "service=blueprint&amp;horizon=review" not in footer
    assert "No manual enquiry is required to buy a fixed product once its checkout is released." in html


from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import resolve


@override_settings(ALLOWED_HOSTS=["*"])
class MojPropHostAwareCatalogRouteTests(SimpleTestCase):
    def test_mojprop_legacy_path_serves_canonical_commercial_catalog(self):
        request = RequestFactory().get("/moj-prop/", HTTP_HOST="mojprop.top")
        response = resolve("/moj-prop/").func(request)
        self.assertEqual(
            response.template_name,
            "moj-prop-v4/mojprop-top-commercial.html",
        )
        self.assertEqual(
            response.context_data["canonical_url"],
            "https://mojprop.top/",
        )

    def test_mojplaywin_legacy_path_keeps_legacy_catalog(self):
        request = RequestFactory().get("/moj-prop/", HTTP_HOST="mojplaywin.com")
        response = resolve("/moj-prop/").func(request)
        self.assertEqual(response.template_name, "moj-prop-v4/index.html")
        self.assertNotIn("canonical_url", response.context_data)
