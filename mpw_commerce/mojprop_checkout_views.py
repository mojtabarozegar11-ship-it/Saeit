"""MojProp customer checkout adapters; every release gate defaults closed.

Site identity is derived only from the verified HTTP Host, never from JSON.
These endpoints require HTTPS, an authenticated active buyer and CSRF.
"""
import json

from django.conf import settings
from django.http import JsonResponse, HttpResponseForbidden
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from .site_orders import create_mojprop_order, SiteOrderRejected
from .buyer_wallets import (
    issue_buyer_wallet_challenge, submit_buyer_wallet_signature,
    invoice_from_verified_buyer, WalletLinkRejected,
)
from .models import CommerceOrderRequest, CommerceInvoice, CommerceReceipt, CommerceFulfillment
from core.models import LedgerEntry, Order

MOJPROP_HOSTS = frozenset(("mojprop.top", "www.mojprop.top"))
MOJPROP_STAGING_HOST = "staging.zomorodmelal.ir"


def _is_mojprop_host(host: str) -> bool:
    if host in MOJPROP_HOSTS:
        return True
    # The staging hostname is accepted only by the explicitly isolated
    # staging deployment. It never becomes a production customer domain.
    return (
        host == MOJPROP_STAGING_HOST
        and getattr(settings, "MPW_MOJPROP_DEPLOYMENT_ENV", "") == "staging"
        and host in getattr(settings, "ALLOWED_HOSTS", ())
    )


def _buyer_and_host(request, feature_flag):
    if (getattr(settings, "MPW_MOJPROP_CUSTOMER_HTTP_ENABLED", False) is not True
        or getattr(settings, feature_flag, False) is not True):
        return JsonResponse({"error": "Checkout unavailable"}, status=404)
    if (not request.is_secure()
        or not _is_mojprop_host(request.get_host().split(":")[0].lower())):
        return HttpResponseForbidden("Secure MojProp domain required")
    if (not getattr(request.user, "is_authenticated", False)
        or getattr(request.user, "is_active", False) is not True):
        return JsonResponse({"error": "Authentication required"}, status=401)
    return None


def _json_body(request, expected):
    if request.content_type != "application/json" or len(request.body) > 2048:
        raise ValueError("Invalid request")
    data = json.loads(request.body.decode("utf-8"))
    if type(data) is not dict or set(data) != set(expected):
        raise ValueError("Unexpected request fields")
    return data


@never_cache
@csrf_protect
@require_POST
def mojprop_create_order(request):
    blocked = _buyer_and_host(request, "MPW_MOJPROP_ORDER_SERVICE_ENABLED")
    if blocked:
        return blocked
    try:
        data = _json_body(request, ("product_id", "quantity", "asset", "request_id"))
        result = create_mojprop_order(
            buyer=request.user, product_id=data["product_id"],
            quantity=data["quantity"], asset=data["asset"],
            request_id=data["request_id"],
        )
    except SiteOrderRejected as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid order request"}, status=400)
    return JsonResponse({
        "order_id": result.order_id, "status": result.status,
        "amount_usd": str(result.amount_usd), "site_key": result.site_key,
        "reused": result.reused,
    }, status=200 if result.reused else 201)


@never_cache
@csrf_protect
@require_POST
def mojprop_wallet_challenge(request):
    blocked = _buyer_and_host(request, "MPW_COMMERCE_BUYER_SIGNATURE_ENABLED")
    if blocked:
        return blocked
    try:
        data = _json_body(request, ("order_id", "asset", "address"))
        challenge, message = issue_buyer_wallet_challenge(
            data["order_id"], request.user, data["asset"], data["address"],
            site_key="mojprop",
        )
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
        return JsonResponse({"error": "Invalid wallet challenge request"}, status=400)
    return JsonResponse({
        "challenge_id": challenge.pk, "message": message,
        "expires_at": challenge.expires_at.isoformat(),
    }, status=201)


@never_cache
@csrf_protect
@require_POST
def mojprop_wallet_signature(request):
    blocked = _buyer_and_host(request, "MPW_COMMERCE_BUYER_SIGNATURE_ENABLED")
    if blocked:
        return blocked
    try:
        data = _json_body(request, ("challenge_id", "signature"))
        verified = submit_buyer_wallet_signature(
            request.user, data["challenge_id"], data["signature"],
        )
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
        return JsonResponse({"error": "Invalid wallet signature request"}, status=400)
    if not verified:
        return JsonResponse({"verified": False}, status=400)
    return JsonResponse({"verified": True}, status=200)


@never_cache
@csrf_protect
@require_POST
def mojprop_issue_invoice(request):
    blocked = _buyer_and_host(request, "MPW_COMMERCE_INVOICING_ENABLED")
    if blocked:
        return blocked
    try:
        data = _json_body(request, ("challenge_id",))
        invoice = invoice_from_verified_buyer(request.user, data["challenge_id"])
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
        return JsonResponse({"error": "Invoice unavailable"}, status=409)
    return JsonResponse({
        "invoice_id": invoice.pk, "site_key": invoice.site_key,
        "network": invoice.network, "recipient": invoice.recipient,
        "amount_atomic": invoice.amount_atomic, "asset": invoice.asset,
        "total_usd": str(invoice.total_usd),
        "expires_at": invoice.expires_at.isoformat(), "status": invoice.status,
    }, status=201)


@never_cache
@require_GET
def mojprop_order_status(request, order_id):
    """Read-only buyer-owned status/recovery view. It never settles a payment."""
    blocked = _buyer_and_host(request, "MPW_MOJPROP_ORDER_STATUS_ENABLED")
    if blocked:
        return blocked
    order = Order.objects.filter(pk=order_id, customer_id=request.user.pk).first()
    if order is None:
        return JsonResponse({"error": "Order not found"}, status=404)
    cart = CommerceOrderRequest.objects.filter(
        order_id=order.pk, buyer_id=request.user.pk, site_key="mojprop",
    ).first()
    if cart is None:
        return JsonResponse({"error": "Order not found"}, status=404)

    invoice = CommerceInvoice.objects.filter(
        order_id=order.pk, site_key="mojprop",
    ).first()
    invoice_data = None
    paid_verified = False
    if invoice is not None:
        receipt = CommerceReceipt.objects.filter(invoice_id=invoice.pk).first()
        ledger_exists = bool(receipt) and LedgerEntry.objects.filter(
            order=order, entry_type="payment", currency="USD",
            amount=invoice.total_usd,
            reference=f"mpw-commerce:{invoice.network}:{receipt.tx_hash}",
            metadata__commerce_invoice_id=invoice.pk,
            metadata__evidence_digest=receipt.evidence_digest,
        ).exists()
        receipt_matches_invoice = bool(receipt) and (
            receipt.network == invoice.network
            and receipt.sender == invoice.expected_sender
            and receipt.recipient == invoice.recipient
            and receipt.amount_atomic == invoice.amount_atomic
            and receipt.backend == invoice.network + "-verified"
            and len(receipt.evidence_digest) == 64
        )
        paid_verified = (
            invoice.status == CommerceInvoice.Status.PAID
            and receipt_matches_invoice and ledger_exists
            and order.status == "paid"
        )
        invoice_status = invoice.status
        if invoice.status == CommerceInvoice.Status.PAID and not paid_verified:
            invoice_status = CommerceInvoice.Status.REVIEW
        invoice_data = {
            "invoice_id": invoice.pk, "status": invoice_status,
            "asset": invoice.asset, "network": invoice.network,
            "recipient": invoice.recipient, "amount_atomic": invoice.amount_atomic,
            "total_usd": str(invoice.total_usd),
            "expires_at": invoice.expires_at.isoformat(),
        }

    fulfillment = list(
        CommerceFulfillment.objects.filter(item__order_id=order.pk)
        .order_by("pk").values("kind", "status")
    )
    public_order_status = "paid" if paid_verified else (
        "pending" if order.status == "pending" else "review"
    )
    return JsonResponse({
        "order_id": order.pk, "site_key": "mojprop",
        "status": public_order_status, "invoice": invoice_data,
        "fulfillment": fulfillment,
    })
