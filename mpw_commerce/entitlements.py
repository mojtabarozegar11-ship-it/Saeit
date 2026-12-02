"""Read-only per-item access validation for paid orders across the store.

This authorizes a buyer's entitlement; a separate authenticated endpoint must
serve private files securely. Physical shipping / service activations are
queued and are not represented as automatically delivered here.
"""
from core.models import LedgerEntry, OrderItem
from django.utils import timezone
from decimal import Decimal
import re
from .models import CommerceFulfillment, CommerceInvoice, CommerceReceipt


def can_access_purchased_digital_item(item_id,customer_id):
    if type(item_id) is not int or type(customer_id) is not int:
        return False
    item=(OrderItem.objects.select_related("order","product")
          .filter(pk=item_id,order__customer_id=customer_id,
                  order__status="paid").first())
    if item is None:
        return False
    # Native walletless TRX uses PaymentIntent + finalized event + credit,
    # not the signed CommerceInvoice receipt format. Keep both paths separate.
    from core.models import PaymentIntent
    from core.crown_tron_receipts import verified_walletless_credit
    intent = PaymentIntent.objects.filter(order=item.order, provider="mpw_walletless_trx_v1").first()
    if intent is not None:
        if CommerceInvoice.objects.filter(order=item.order).exists():
            return False
        if not verified_walletless_credit(item.order, intent):
            return False
        return CommerceFulfillment.objects.filter(
            item=item, kind=CommerceFulfillment.Kind.DIGITAL,
            status__in=(CommerceFulfillment.Status.READY, CommerceFulfillment.Status.COMPLETE),
        ).exists()
    # Existing paid buyer rights are keyed to the durable grant; unpublishing
    # a product afterwards does not silently revoke an already-paid download.
    try:
        invoice=item.order.mpw_commerce_invoice
        grant=item.mpw_fulfillment
        receipt=invoice.payment_receipt
    except (CommerceInvoice.DoesNotExist,CommerceFulfillment.DoesNotExist,
            CommerceReceipt.DoesNotExist):
        return False
    if (invoice.status!=CommerceInvoice.Status.PAID
        or invoice.total_usd!=item.order.total
        or grant.kind!="digital"
        or grant.status not in (CommerceFulfillment.Status.READY,
                                CommerceFulfillment.Status.COMPLETE)
        or receipt.network!=invoice.network
        or receipt.recipient.lower()!=invoice.recipient.lower()
        or receipt.amount_atomic!=invoice.amount_atomic):
        return False
    return LedgerEntry.objects.filter(
        order=item.order,entry_type="payment",
        payment_intent__isnull=True,amount=invoice.total_usd,
        currency="USD",reference="mpw-commerce:"+receipt.network+":"+receipt.tx_hash,
        metadata__commerce_invoice_id=invoice.pk,
        metadata__evidence_digest=receipt.evidence_digest,
    ).exists()


def has_verified_paid_order_item(item_id, customer_id, *, allowed_kinds=("digital",), site_key=None):
    """Return true only for a buyer-owned item backed by a durable paid receipt.

    This is the shared admission predicate for paid education and other
    non-download services. Order.status alone is never payment evidence.
    """
    if (type(item_id) is not int or type(customer_id) is not int
            or site_key not in (None, "mojplaywin", "mojprop")
            or not isinstance(allowed_kinds, (tuple, list, set))
            or not allowed_kinds or any(k not in ("digital", "service", "subscription")
                                         for k in allowed_kinds)):
        return False
    item = (OrderItem.objects.select_related("order", "product")
            .filter(pk=item_id, order__customer_id=customer_id,
                    order__status="paid", order__currency="USD").first())
    if item is None:
        return False
    order = item.order
    order_items = list(order.items.all())
    if (not order_items
            or any(line.currency != "USD" or line.quantity < 1 or line.unit_price <= 0
                   for line in order_items)
            or sum((line.unit_price * line.quantity for line in order_items), Decimal("0.00"))
                   != order.total):
        return False
    # Any later debit, refund, reversal or chargeback revokes the admission.
    if LedgerEntry.objects.filter(
            order=order, entry_type__in=("refund", "reversal", "chargeback", "debit")
    ).exists():
        return False
    try:
        invoice = order.mpw_commerce_invoice
        receipt = invoice.payment_receipt
        grant = item.mpw_fulfillment
    except (CommerceInvoice.DoesNotExist, CommerceReceipt.DoesNotExist,
            CommerceFulfillment.DoesNotExist):
        return False
    if site_key is not None:
        from .models import CommerceOrderRequest
        cart = CommerceOrderRequest.objects.filter(order_id=order.pk).first()
        product_sale = item.product.metadata.get("mpw_commerce") if isinstance(item.product.metadata, dict) else None
        if (cart is None or cart.site_key != site_key or invoice.site_key != site_key
                or not isinstance(product_sale, dict)
                or product_sale.get("site_key", "mojplaywin") != site_key):
            return False
    if (invoice.status != CommerceInvoice.Status.PAID
            or invoice.asset != "TRX" or invoice.network != "tron-mainnet"
            or invoice.total_usd != order.total
            or invoice.recipient != receipt.recipient
            or invoice.expected_sender != receipt.sender
            or invoice.network != receipt.network
            or invoice.amount_atomic != receipt.amount_atomic
            or receipt.backend != "tron-mainnet-verified"
            or re.fullmatch(r"[0-9a-f]{64}", receipt.tx_hash or "") is None
            or re.fullmatch(r"[0-9a-f]{64}", receipt.evidence_digest or "") is None
            or timezone.is_naive(invoice.issued_at)
            or timezone.is_naive(invoice.expires_at)
            or timezone.is_naive(receipt.finalized_at)
            or not invoice.issued_at <= receipt.finalized_at <= invoice.expires_at
            or grant.kind not in allowed_kinds
            or grant.status not in (CommerceFulfillment.Status.QUEUED,
                                    CommerceFulfillment.Status.READY,
                                    CommerceFulfillment.Status.COMPLETE)):
        return False
    reference = "mpw-commerce:" + receipt.network + ":" + receipt.tx_hash
    credits = LedgerEntry.objects.filter(
        order=order, entry_type="payment", payment_intent__isnull=True,
        amount=invoice.total_usd, currency="USD", reference=reference,
        metadata__commerce_invoice_id=invoice.pk,
        metadata__evidence_digest=receipt.evidence_digest,
    )
    return credits.count() == 1
