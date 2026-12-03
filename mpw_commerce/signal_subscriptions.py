"""Persistent subscription terms and receipt-backed access for the existing merchant.

This is an internal adapter, not a new checkout, agent, payment processor,
marketing list or signal generator. The caller must be the existing trusted
order-creation service, before invoice issuance.
"""
from datetime import timedelta
from decimal import Decimal
import json
import re

from django.db import transaction
from django.utils import timezone

from core.crown_tron_receipts import PROVIDER, verified_walletless_credit
from core.models import LedgerEntry, Order, OrderItem, PaymentIntent, PaymentWebhookEvent
from mpw_commerce.models import (
    CommerceFulfillment,
    CommerceInvoice,
    CommerceOrderRequest,
    CommerceReceipt,
    SignalSubscription,
)
from services.mojtaba_signal_catalog import get_signal_plan
from services.mojtaba_tron_owner_receiver import APPROVED_NATIVE_TRX_RECIPIENT

TERMS = {"education-weekly": 1, "education-monthly": 4, "education-quarterly": 12}


class SubscriptionRejected(ValueError):
    pass


def subscription_product_terms(product):
    """Return fixed terms from the approved server catalog, never buyer input."""
    meta = product.metadata if type(product.metadata) is dict else {}
    commerce = meta.get("mpw_commerce")
    plan_id = meta.get("signal_plan_id")
    if (type(plan_id) is not str or plan_id not in TERMS or product.pk == 1467
            or product.product_type != "subscription" or product.active is not True
            or product.currency != "USD" or meta.get("rights_cleared") is not True
            or type(commerce) is not dict or commerce.get("enabled") is not True
            or commerce.get("fulfillment") != "subscription"
            or product.price != get_signal_plan(plan_id).price_usd):
        return None
    return {"plan_id": plan_id, "term_weeks": TERMS[plan_id],
            "price_usd": get_signal_plan(plan_id).price_usd}


def subscription_sale_ready(product, *, config=None):
    """One-time release approval plus current content, not per-order approval."""
    from django.conf import settings
    from core.canonical_content_owner import get_canonical_content_owner
    from mpw_commerce.models import SignalResearchIssue
    import hashlib
    import re

    config = settings if config is None else config
    if (getattr(config, "MPW_SIGNAL_SUBSCRIPTION_RELEASE_APPROVED", False) is not True
            or product.pk not in getattr(config, "MPW_TRX_PUBLIC_PRODUCT_IDS", ())
            or subscription_product_terms(product) is None):
        return False
    owner = get_canonical_content_owner()
    if owner is None:
        return False
    now = timezone.now()
    sources = set()
    for issue in SignalResearchIssue.objects.filter(
            agent=owner, published_at__gte=now-timedelta(days=7),
            published_at__lte=now).order_by("-published_at")[:100]:
        doc = issue.record
        if type(doc) is not dict:
            continue
        digest = hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":"))
                                .encode("utf-8")).hexdigest()
        if (digest != issue.fingerprint or doc.get("author_agent") != "mojtaba.bot.ai"
                or doc.get("record_id") != issue.record_id
                or not re.fullmatch(r"[0-9a-f]{64}", issue.source_sha256)):
            continue
        if (issue.record_id.startswith("ecb_fx_") and doc.get("asset") == "EUR-FX"
                and str(doc.get("evidence_url", "")).startswith("https://www.ecb.europa.eu/")):
            sources.add("fx")
        if (issue.record_id.startswith("eia_oil_") and doc.get("asset") == "OIL-INVENTORY"
                and str(doc.get("evidence_url", "")).startswith("https://www.eia.gov/")):
            sources.add("oil")
    return sources == {"fx", "oil"}


def snapshot_subscription(item_id):
    """Freeze the actual order's selected plan before issuing any invoice.

    Only a real server-owned pending subscription product may enter this path.
    The existing one-time SKU 1467 is explicitly excluded.
    """
    if type(item_id) is not int or item_id <= 0:
        raise SubscriptionRejected("Invalid order item")
    with transaction.atomic():
        item = OrderItem.objects.select_related("product").get(pk=item_id)
        order = Order.objects.select_for_update().get(pk=item.order_id)
        item = OrderItem.objects.select_for_update().select_related("product").get(pk=item_id)
        product = item.product
        meta = product.metadata if type(product.metadata) is dict else {}
        commerce = meta.get("mpw_commerce")
        plan_id = meta.get("signal_plan_id")
        cart = CommerceOrderRequest.objects.filter(order_id=order.pk).first()
        site_key = cart.site_key if cart is not None else "mojplaywin"
        if cart is not None and (
                cart.buyer_id != order.customer_id
                or cart.requested_product_id != item.product_id):
            raise SubscriptionRejected("Subscription cart does not match its buyer and product")
        if site_key not in ("mojplaywin", "mojprop"):
            raise SubscriptionRejected("Unknown subscription tenant")
        if site_key == "mojprop":
            if (cart is None or meta.get("site_key") != "mojprop"
                    or type(commerce) is not dict
                    or commerce.get("site_key") != "mojprop"):
                raise SubscriptionRejected(
                    "MojProp subscription must be bound to a MojProp product and cart"
                )
        if (site_key == "mojplaywin" and type(commerce) is dict
                and commerce.get("site_key", "mojplaywin") != "mojplaywin"):
            raise SubscriptionRejected("Subscription product belongs to another tenant")
        if (type(plan_id) is not str or plan_id not in TERMS or product.pk == 1467
                or product.product_type != "subscription" or not product.active
                or product.currency != "USD" or meta.get("rights_cleared") is not True
                or type(commerce) is not dict or commerce.get("enabled") is not True
                or commerce.get("fulfillment") != "subscription"
                or order.status != "pending" or order.currency != "USD"
                or item.quantity != 1 or item.currency != "USD"
                or order.items.count() != 1):
            raise SubscriptionRejected("Order is not an eligible Signal Desk subscription")
        price = get_signal_plan(plan_id).price_usd
        if not item.unit_price == order.total == product.price == price:
            raise SubscriptionRejected("Order does not match the fixed plan price")
        old = SignalSubscription.objects.filter(item=item).first()
        if old is not None:
            if (old.plan_id, old.price_usd, old.term_weeks, old.site_key) != (
                    plan_id, price, TERMS[plan_id], site_key):
                raise SubscriptionRejected("Original plan terms differ")
            return old
        if (PaymentIntent.objects.filter(order=order).exists()
                or CommerceInvoice.objects.filter(order=order).exists()):
            raise SubscriptionRejected("Cannot attach a new subscription to an issued invoice")
        return SignalSubscription.objects.create(
            item=item, site_key=site_key, plan_id=plan_id,
            price_usd=price, term_weeks=TERMS[plan_id])


def existing_subscription_terms(item, intent):
    """Validate original pre-invoice terms for settlement, never create them."""
    sub = SignalSubscription.objects.filter(item=item).first()
    if (sub is None or sub.site_key != "mojplaywin"
            or item.product_id == 1467 or sub.plan_id not in TERMS
            or sub.term_weeks != TERMS[sub.plan_id]
            or sub.price_usd != get_signal_plan(sub.plan_id).price_usd
            or item.quantity != 1 or item.currency != "USD"
            or item.unit_price != sub.price_usd
            or intent.order_id != item.order_id
            or intent.amount != sub.price_usd or intent.currency != "USD"
            or intent.provider != PROVIDER or sub.created_at > intent.created_at):
        raise SubscriptionRejected("Original subscription invoice terms unavailable")
    return sub


def subscription_access(customer, item_id, *, now=None):
    """Read persisted settlement and return only the authenticated buyer's term.

    Rechecks revocation and exact receipt on each access. A queued fulfillment
    is not a delivered brief. No payment, publication or delivery is performed.
    """
    if (getattr(customer, "is_authenticated", False) is not True
            or getattr(customer, "is_active", False) is not True
            or type(getattr(customer, "pk", None)) is not int
            or type(item_id) is not int or item_id <= 0):
        return None
    current = timezone.now() if now is None else now
    if timezone.is_naive(current):
        return None
    sub = (SignalSubscription.objects.select_related("item__order")
           .filter(item_id=item_id, item__order__customer_id=customer.pk).first())
    if sub is None:
        return None
    item, order = sub.item, sub.item.order
    if sub.site_key not in ("mojplaywin", "mojprop"):
        return None
    cart = CommerceOrderRequest.objects.filter(order_id=order.pk).first()
    if cart is not None and (
            cart.buyer_id != order.customer_id
            or cart.requested_product_id != item.product_id):
        return None
    if sub.site_key == "mojprop":
        meta = item.product.metadata if type(item.product.metadata) is dict else {}
        commerce = meta.get("mpw_commerce")
        if (cart is None or cart.site_key != "mojprop"
                or meta.get("site_key") != "mojprop"
                or type(commerce) is not dict or commerce.get("site_key") != "mojprop"):
            return None
    elif cart is not None and cart.site_key != "mojplaywin":
        return None
    if (item.product_id == 1467 or sub.plan_id not in TERMS
            or sub.term_weeks != TERMS[sub.plan_id]
            or item.quantity != 1 or item.currency != "USD"
            or order.currency != "USD" or order.items.count() != 1
            or item.unit_price != sub.price_usd or order.total != sub.price_usd):
        return None
    if LedgerEntry.objects.filter(order=order, entry_type__in=(
            "refund", "reversal", "chargeback", "debit")).exists():
        return None

    # New MojProp-compatible central commerce invoices use an immutable
    # CommerceReceipt + payment ledger entry, not the legacy walletless
    # PaymentIntent/webhook contract. Accept either path only after checking
    # its complete, path-specific evidence; never infer payment from Order.status.
    invoice = CommerceInvoice.objects.filter(order=order).first()
    if invoice is not None:
        try:
            receipt = CommerceReceipt.objects.get(invoice=invoice)
        except CommerceReceipt.DoesNotExist:
            return None
        if (order.status != "paid"
                or invoice.site_key != sub.site_key
                or invoice.status != CommerceInvoice.Status.PAID
                or invoice.asset != "TRX"
                or invoice.network != "tron-mainnet"
                or invoice.recipient != APPROVED_NATIVE_TRX_RECIPIENT
                or invoice.total_usd != order.total
                or invoice.expected_sender != receipt.sender
                or invoice.network != receipt.network
                or invoice.recipient != receipt.recipient
                or invoice.amount_atomic != receipt.amount_atomic
                or receipt.backend != "tron-mainnet-verified"
                or re.fullmatch(r"[0-9a-f]{64}", receipt.evidence_digest) is None
                or re.fullmatch(r"[0-9a-f]{64}", receipt.tx_hash) is None
                or not invoice.expected_sender
                or timezone.is_naive(invoice.issued_at)
                or timezone.is_naive(invoice.expires_at)
                or timezone.is_naive(receipt.finalized_at)
                or not invoice.issued_at <= receipt.finalized_at <= invoice.expires_at):
            return None
        reference = "mpw-commerce:" + receipt.network + ":" + receipt.tx_hash
        if not LedgerEntry.objects.filter(
                order=order, payment_intent__isnull=True,
                entry_type="payment", amount=invoice.total_usd,
                currency="USD", reference=reference,
                metadata__commerce_invoice_id=invoice.pk,
                metadata__evidence_digest=receipt.evidence_digest).exists():
            return None
        start = receipt.finalized_at
    else:
        if sub.site_key != "mojplaywin":
            return None
        intent = PaymentIntent.objects.filter(order=order, provider=PROVIDER).first()
        if intent is None or not verified_walletless_credit(order, intent):
            return None
        try:
            existing_subscription_terms(item, intent)
            recipient = json.loads(intent.provider_reference)["to"]
        except (TypeError, ValueError, KeyError, SubscriptionRejected):
            return None
        if recipient != APPROVED_NATIVE_TRX_RECIPIENT:
            return None
        event = PaymentWebhookEvent.objects.filter(
            payment_intent=intent, provider=PROVIDER,
            event_type="tron_finalized", status="processed").first()
        if event is None:
            return None
        start = event.created_at
    if not CommerceFulfillment.objects.filter(
            item=item, kind=CommerceFulfillment.Kind.SUBSCRIPTION,
            status__in=(CommerceFulfillment.Status.QUEUED,
                        CommerceFulfillment.Status.COMPLETE)).exists():
        return None
    end = start + timedelta(weeks=sub.term_weeks)
    if not sub.created_at <= start <= current < end:
        return None
    return {"agent": "mojtaba.bot.ai", "plan_id": sub.plan_id,
            "starts_at": start, "expires_at": end, "term_weeks": sub.term_weeks,
            "current_week": (current - start).days // 7 + 1}
