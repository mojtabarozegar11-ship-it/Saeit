"""MojProp customer checkout adapters; every release gate defaults closed.

Site identity is derived only from the verified HTTP Host, never from JSON.
Order creation supports the MojProp-only signed browser guest identity; wallet
challenge and invoice endpoints remain authenticated/signature-gated.
"""
import json

from django.conf import settings
from django.http import JsonResponse, HttpResponseForbidden
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from .site_orders import create_mojprop_order, SiteOrderRejected
from .buyer_wallets import (
    issue_buyer_wallet_challenge, submit_buyer_wallet_signature,
    invoice_from_verified_buyer, WalletLinkRejected,
)
from services.mojprop_guest_identity import (
    MojPropGuestIdentityRejected,
    install_mojprop_guest_cookie,
    resolve_mojprop_guest,
)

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


def _buyer_and_host(request, feature_flag, *, allow_guest=False):
    if (getattr(settings, "MPW_MOJPROP_CUSTOMER_HTTP_ENABLED", False) is not True
        or getattr(settings, feature_flag, False) is not True):
        return JsonResponse({"error": "Checkout unavailable"}, status=404)
    if (not request.is_secure()
        or not _is_mojprop_host(request.get_host().split(":")[0].lower())):
        return HttpResponseForbidden("Secure MojProp domain required")
    if not allow_guest and (
        not getattr(request.user, "is_authenticated", False)
        or getattr(request.user, "is_active", False) is not True
    ):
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
    blocked = _buyer_and_host(
        request, "MPW_MOJPROP_ORDER_SERVICE_ENABLED", allow_guest=True,
    )
    if blocked:
        return blocked

    try:
        # Parse and validate the strict request shape before provisioning a
        # guest principal. Product price and eligibility remain server-owned.
        data = _json_body(request, ("product_id", "quantity", "asset", "request_id"))
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid order request"}, status=400)

    try:
        buyer, guest_cookie = resolve_mojprop_guest(request, create=True)
    except MojPropGuestIdentityRejected as exc:
        return JsonResponse({"error": str(exc)}, status=403)

    try:
        result = create_mojprop_order(
            buyer=buyer, product_id=data["product_id"],
            quantity=data["quantity"], asset=data["asset"],
            request_id=data["request_id"],
        )
    except SiteOrderRejected as exc:
        response = JsonResponse({"error": str(exc)}, status=409)
        return install_mojprop_guest_cookie(response, guest_cookie)
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
        response = JsonResponse({"error": "Invalid order request"}, status=400)
        return install_mojprop_guest_cookie(response, guest_cookie)

    response = JsonResponse({
        "order_id": result.order_id, "status": result.status,
        "amount_usd": str(result.amount_usd), "site_key": result.site_key,
        "reused": result.reused,
    }, status=200 if result.reused else 201)
    return install_mojprop_guest_cookie(response, guest_cookie)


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
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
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
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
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
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invoice unavailable"}, status=409)
    return JsonResponse({
        "invoice_id": invoice.pk, "site_key": invoice.site_key,
        "network": invoice.network, "recipient": invoice.recipient,
        "amount_atomic": invoice.amount_atomic, "asset": invoice.asset,
        "total_usd": str(invoice.total_usd),
        "expires_at": invoice.expires_at.isoformat(), "status": invoice.status,
    }, status=201)
