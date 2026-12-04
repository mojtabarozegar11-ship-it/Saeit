"""MojProp digital fulfillment must never use MojPlayWin's shared file root."""
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings

from core.models import KnowledgeArticle, Product
from mpw_commerce.downloads import mojprop_private_file
from mpw_commerce.site_orders import create_mojprop_order


class MojPropPrivateCommerceRootTests(SimpleTestCase):
    def _item(self, relative="reports/brief.pdf"):
        return SimpleNamespace(product=SimpleNamespace(metadata={
            "mpw_commerce": {"private_file": relative}
        }))

    def test_mojprop_resolves_only_from_dedicated_private_root(self):
        with TemporaryDirectory() as private, TemporaryDirectory() as shared, TemporaryDirectory() as docroot:
            private_file = Path(private) / "reports" / "brief.pdf"
            shared_file = Path(shared) / "reports" / "brief.pdf"
            private_file.parent.mkdir(parents=True)
            shared_file.parent.mkdir(parents=True)
            private_file.write_bytes(b"MojProp asset")
            shared_file.write_bytes(b"MojPlayWin asset")
            with override_settings(
                MPW_MOJPROP_PRIVATE_EDUCATION_ROOT=private,
                MPW_MOJPROP_DOCUMENT_ROOT=docroot,
                MPW_COMMERCE_PRIVATE_ASSET_ROOT=shared,
            ):
                resolved = mojprop_private_file(self._item())
            self.assertEqual(resolved, private_file.resolve())
            self.assertEqual(resolved.read_bytes(), b"MojProp asset")

    def test_mojprop_fails_closed_when_dedicated_root_is_missing_even_if_shared_root_exists(self):
        with TemporaryDirectory() as shared, TemporaryDirectory() as docroot:
            target = Path(shared) / "reports" / "brief.pdf"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"not a MojProp asset")
            with override_settings(
                MPW_MOJPROP_PRIVATE_EDUCATION_ROOT="",
                MPW_MOJPROP_DOCUMENT_ROOT=docroot,
                MPW_COMMERCE_PRIVATE_ASSET_ROOT=shared,
            ):
                with self.assertRaises(FileNotFoundError):
                    mojprop_private_file(self._item())

    def test_mojprop_rejects_private_root_nested_in_document_root(self):
        with TemporaryDirectory() as docroot:
            private = Path(docroot) / "private"
            private.mkdir()
            target = private / "reports" / "brief.pdf"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"private")
            with override_settings(
                MPW_MOJPROP_PRIVATE_EDUCATION_ROOT=str(private),
                MPW_MOJPROP_DOCUMENT_ROOT=docroot,
            ):
                with self.assertRaises(FileNotFoundError):
                    mojprop_private_file(self._item())


class MojPropPrivateCommerceOrderTests(TestCase):
    def test_mojprop_digital_order_checks_dedicated_private_delivery_root(self):
            buyer = get_user_model().objects.create_user(username="mojprop-private-root-order")
        article = KnowledgeArticle.objects.create(
            title="MojProp paid report", slug="mojprop-paid-report-root-test",
            content="Original educational report content.", published=True,
        )
        product = Product.objects.create(
            title="MojProp Educational Weekly Brief", product_type="digital",
            price=Decimal("9.90"), currency="USD", active=True,
            owner=buyer, knowledge_article=article,
            metadata={
                "factory_publication_permission": True,
                "asset_verified": True,
                "quality_approved": True,
                "license_verified": True,
                "mpw_commerce": {
                    "enabled": True, "site_key": "mojprop", "fulfillment": "digital",
                    "private_file": "reports/weekly-brief.pdf",
                },
            },
        )
        with TemporaryDirectory() as private, TemporaryDirectory() as docroot:
            asset = Path(private) / "reports" / "weekly-brief.pdf"
            asset.parent.mkdir(parents=True)
            asset.write_bytes(b"verified MojProp report")
            with override_settings(
                MPW_MOJPROP_ORDER_SERVICE_ENABLED=True,
                MPW_MOJPROP_PRIVATE_EDUCATION_ROOT=private,
                MPW_MOJPROP_DOCUMENT_ROOT=docroot,
            ):
                result = create_mojprop_order(
                    buyer=buyer, product_id=product.pk, quantity=1, asset="TRX",
                    request_id=str(uuid4()),
                )
        assert result.status == "pending"
        assert result.amount_usd == Decimal("9.90")
