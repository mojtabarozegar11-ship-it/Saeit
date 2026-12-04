"""Site-scoped order creation service for MojProp.

This is an internal service, not a public HTTP route. It creates pending
orders only; invoice issuance and settlement remain separate fail-closed
operations. The caller cannot set price, fulfillment kind, or site ownership.
"""
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from django.conf import settings
from django.db import transaction

from core.models import Order, OrderItem, Product
from .models import CommerceOrderRequest
from .policy import CommercePolicyError, order_snapshot


class SiteOrderRejected(ValueError):
    pass


@dataclass(frozen=True)
class SiteOrderResult:
    order_id: int
    status: str
    amount_usd: Decimal
    reused: bool
    site_key: str


def create_mojprop_order(*, buyer, product_id, quantity, asset, request_id):
    """Create one idempotent MojProp order from a server-owned product record."""
    if getattr(settings, "MPW_MOJPROP_ORDER_SERVICE_ENABLED", False) is not True:
        raise SiteOrderRejected("MojProp order service is disabled")
    if (not getattr(buyer, "is_authenticated", False)
        or getattr(buyer, "is_active", False) is not True
        or type(getattr(buyer, "pk", None)) is not int):
        raise SiteOrderRejected("Authenticated active buyer required")
    if type(product_id) is not int or product_id <= 0:
        raise SiteOrderRejected("Invalid product identifier")
    if type(quantity) is not int or not 1 <= quantity <= 10:
        raise SiteOrderRejected("Unsupported quantity")
    if asset not in ("TRX", "ETH") or type(asset) is not str:
        raise SiteOrderRejected("Unsupported payment network")
    try:
        key = UUID(request_id)
    except (ValueError, TypeError, AttributeError) as exc:
        raise SiteOrderRejected("Invalid idempotency key") from exc
    if key.version != 4 or str(key) != request_id:
        raise SiteOrderRejected("Canonical UUIDv4 idempotency key required")

    with transaction.atomic():
        cart, created = CommerceOrderRequest.objects.select_for_update().get_or_create(
            idempotency_key=key,
            defaults={"buyer": buyer, "asset": asset,
                      "requested_product_id": product_id, "site_key": "mojprop"},
        )
        if not created:
            if (cart.site_key != "mojprop" or cart.buyer_id != buyer.pk
                or cart.asset != asset or cart.requested_product_id != product_id
                or cart.order_id is None):
                raise SiteOrderRejected("Idempotency key is already bound to another request")
            order = cart.order
            return SiteOrderResult(order.pk, order.status, order.total, True, "mojprop")

        if Order.objects.filter(customer=buyer, status="pending").count() >= 5:
            raise SiteOrderRejected("Too many pending orders")
        product = Product.objects.select_for_update().select_related("knowledge_article").filter(pk=product_id).first()
        meta = product.metadata if product and isinstance(product.metadata, dict) else {}
        sale = meta.get("mpw_commerce") if isinstance(meta, dict) else None
        if (product is None or product.active is not True or product.owner_id is None
            or product.currency != "USD" or not Decimal("0.00") < product.price <= Decimal("10000.00")
            or not isinstance(sale, dict) or sale.get("enabled") is not True
            or sale.get("site_key") != "mojprop"
            or sale.get("fulfillment") not in ("digital", "subscription")
            or meta.get("factory_publication_permission") is not True
            or meta.get("asset_verified") is not True
            or meta.get("quality_approved") is not True
            or meta.get("license_verified") is not True):
            raise SiteOrderRejected("Product is not approved for MojProp sale")
        order = Order.objects.create(customer=buyer, status="pending", currency="USD",
                                     total=product.price * quantity)
        item = OrderItem.objects.create(order=order, product=product, quantity=quantity,
                                        unit_price=product.price, currency="USD")
        try:
            total, _ = order_snapshot(order, site_key="mojprop")
            if total != order.total:
                raise CommercePolicyError("Order total mismatch")
            if sale["fulfillment"] == "digital":
                if (product.knowledge_article_id is None
                    or product.knowledge_article.published is not True):
                    raise CommercePolicyError("Digital report needs a published knowledge article")
                from .downloads import mojprop_private_file
                mojprop_private_file(item)
        except (CommercePolicyError, OSError, ValueError) as exc:
            raise SiteOrderRejected("Product fulfillment is not ready") from exc
        cart.order = order
        cart.save(update_fields=["order"])
        if sale["fulfillment"] == "subscription":
            # Freeze tenant-scoped terms before any invoice can be reserved.
            from .signal_subscriptions import snapshot_subscription
            snapshot_subscription(item.pk)
        return SiteOrderResult(order.pk, order.status, order.total, False, "mojprop")
