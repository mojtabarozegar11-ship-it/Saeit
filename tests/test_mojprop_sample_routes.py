"""Regression tests for Moj Prop's public commercial sample URLs."""
from django.test import SimpleTestCase, override_settings


@override_settings(ALLOWED_HOSTS=["mojprop.top", "testserver"])
class MojPropSampleRoutesTests(SimpleTestCase):
    samples = (
        ("prop-blueprint", "Sample Prop Blueprint"),
        ("gold-market-brief", "Gold Market Brief Sample"),
        ("educational-signal", "Educational Signal Note Sample"),
        ("commercial-gate-audit", "Commercial Gate Audit Sample"),
    )

    def test_all_catalog_samples_render_on_mojprop_host(self):
        for slug, title in self.samples:
            with self.subTest(slug=slug):
                response = self.client.get(
                    f"/moj-prop/samples/{slug}/", secure=True,
                    HTTP_HOST="mojprop.top",
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, title)
                self.assertContains(response, f"https://mojprop.top/moj-prop/samples/{slug}/")

    def test_unknown_sample_is_not_resolved_to_arbitrary_template(self):
        response = self.client.get(
            "/moj-prop/samples/not-a-catalog-item/", secure=True,
            HTTP_HOST="mojprop.top",
        )
        self.assertEqual(response.status_code, 404)
