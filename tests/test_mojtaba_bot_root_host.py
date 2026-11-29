"""Root-host dispatch for the single canonical Mojtaba.bot.ai portal."""
from unittest.mock import patch

from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from config.urls import _host_aware_home


@override_settings(
    ALLOWED_HOSTS=[
        "mojtaba.bot.ai",
        "www.mojtaba.bot.ai",
        "mojprop.top",
        "www.mojprop.top",
        "mojplaywin.com",
        "testserver",
    ]
)
class MojtabaBotRootHostTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    @patch("config.urls.mojtaba_bot_portal")
    def test_canonical_bot_root_uses_the_existing_safe_portal(self, portal):
        portal.return_value = HttpResponse("bot-portal")
        request = self.factory.get("/", HTTP_HOST="mojtaba.bot.ai")
        response = _host_aware_home(request)
        self.assertEqual(response.content, b"bot-portal")
        portal.assert_called_once_with(request)

    @patch("config.urls.mojtaba_bot_portal")
    def test_www_bot_root_uses_the_same_portal(self, portal):
        portal.return_value = HttpResponse("bot-portal")
        request = self.factory.get("/", HTTP_HOST="www.mojtaba.bot.ai")
        response = _host_aware_home(request)
        self.assertEqual(response.content, b"bot-portal")
        portal.assert_called_once_with(request)

    @patch("config.urls.services")
    @patch("config.urls.TemplateView.as_view")
    def test_mojprop_root_remains_on_its_own_canonical_product_page(
        self, as_view, services
    ):
        expected_view = lambda request: HttpResponse("mojprop")
        as_view.return_value = expected_view
        request = self.factory.get("/", HTTP_HOST="mojprop.top")
        response = _host_aware_home(request)
        self.assertEqual(response.content, b"mojprop")
        as_view.assert_called_once_with(
            template_name="moj-prop-v4/index.html",
            extra_context={"canonical_url": "https://mojprop.top/"},
        )
        services.assert_not_called()

    @patch("config.urls.services")
    def test_existing_mojplaywin_root_keeps_the_existing_services_home(self, services):
        services.return_value = HttpResponse("services-home")
        request = self.factory.get("/", HTTP_HOST="mojplaywin.com")
        response = _host_aware_home(request)
        self.assertEqual(response.content, b"services-home")
        services.assert_called_once_with(request)


if __name__ == "__main__":
    import unittest
    unittest.main()
