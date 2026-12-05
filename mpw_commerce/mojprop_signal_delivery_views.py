"""MojProp-only buyer retrieval and explicit acknowledgement for paid research."""
import hashlib
import json
import re

from django.conf import settings
from django.db import transaction
from django.http import Http404, HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from mpw_commerce.models import (
    MojPropSignalDelivery, SignalResearchIssue, SignalSubscription,
)
from mpw_commerce.signal_subscriptions import subscription_access

MOJPROP_HOSTS = frozenset(("mojprop.top", "www.mojprop.top"))
_REQUIRED_FIELDS = ("asset", "as_of", "scenario", "invalidation",
                    "risk_statement", "evidence_url")


def _buyer_gate(request):
    if (getattr(settings, "MPW_MOJPROP_CUSTOMER_HTTP_ENABLED", False) is not True
            or getattr(settings, "MPW_MOJPROP_SIGNAL_DELIVERY_ENABLED", False) is not True):
        raise Http404
    if (not request.is_secure()
            or request.get_host().split(":")[0].lower() not in MOJPROP_HOSTS):
        return HttpResponseForbidden("Secure MojProp domain required")
    if (getattr(request.user, "is_authenticated", False) is not True
            or getattr(request.user, "is_active", False) is not True):
        return JsonResponse({"error": "Authentication required"}, status=401)
    return None


def _validated_issue(issue):
    doc = issue.record
    if type(doc) is not dict:
        return None
    digest = hashlib.sha256(json.dumps(
        doc, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")).hexdigest()
    if (digest != issue.fingerprint
            or doc.get("author_agent") != "mojtaba.bot.ai"
            or doc.get("record_id") != issue.record_id
            or re.fullmatch(r"[0-9a-f]{64}", issue.source_sha256) is None
            or any(type(doc.get(key)) is not str for key in _REQUIRED_FIELDS)):
        return None
    return {key: doc[key] for key in _REQUIRED_FIELDS}


def _active_mojprop_access(user, item_id, *, now=None):
    access = subscription_access(user, item_id, now=now)
    if access is None:
        return None
    sub = SignalSubscription.objects.select_related("item__order").filter(
        item_id=item_id, item__order__customer_id=user.pk, site_key="mojprop"
    ).first()
    if sub is None or sub.item.order.customer_id != user.pk:
        return None
    return sub, access


@never_cache
@require_GET
def mojprop_signal_issue_list(request, item_id):
    """List currently eligible MojProp issues without exposing private data publicly."""
    blocked = _buyer_gate(request)
    if blocked:
        return blocked
    now = timezone.now()
    active = _active_mojprop_access(request.user, item_id, now=now)
    if active is None:
        raise Http404
    _sub, access = active
    raw_page = request.GET.get("page", "1")
    if not raw_page.isascii() or not raw_page.isdigit():
        return HttpResponseBadRequest("Invalid page")
    page = int(raw_page)
    if page < 1 or page > 100:
        return HttpResponseBadRequest("Invalid page")
    offset = (page - 1) * 50
    candidates = list(SignalResearchIssue.objects.filter(
        agent__code="mojtaba-bot-ai",
        published_at__gte=access["starts_at"],
        published_at__lt=access["expires_at"],
        published_at__lte=now,
    ).order_by("-published_at", "-pk")[offset:offset + 51])
    # Page 100 is the hard pagination ceiling; never advertise page 101.
    has_more = page < 100 and len(candidates) > 50
    entries = []
    for issue in candidates[:50]:
        content = _validated_issue(issue)
        if content is None:
            continue
        entries.append({
            "issue_id": issue.pk,
            "record_id": issue.record_id,
            "published_at": issue.published_at.isoformat(),
            "asset": content["asset"],
            "as_of": content["as_of"],
            "scenario": content["scenario"],
        })
    response = JsonResponse({
        "site": "mojprop",
        "item_id": item_id,
        "count": len(entries),
        "page": page,
        "has_more": has_more,
        "next_page": page + 1 if has_more else None,
        "issues": entries,
    })
    response["Cache-Control"] = "no-store, private"
    response["Pragma"] = "no-cache"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@require_GET
def mojprop_signal_retrieve(request, item_id, issue_id):
    blocked = _buyer_gate(request)
    if blocked:
        return blocked
    now = timezone.now()
    active = _active_mojprop_access(request.user, item_id, now=now)
    if active is None:
        raise Http404
    sub, access = active
    issue = SignalResearchIssue.objects.filter(
        pk=issue_id, agent__code="mojtaba-bot-ai",
        published_at__gte=access["starts_at"],
        published_at__lt=access["expires_at"],
        published_at__lte=now,
    ).first()
    if issue is None:
        raise Http404
    content = _validated_issue(issue)
    if content is None:
        raise Http404
    with transaction.atomic():
        delivery, _ = MojPropSignalDelivery.objects.get_or_create(
            subscription=sub, issue=issue,
            defaults={"buyer": request.user, "site_key": "mojprop",
                      "retrieved_at": now},
        )
        delivery = MojPropSignalDelivery.objects.select_for_update().get(pk=delivery.pk)
        if delivery.buyer_id != request.user.pk or delivery.site_key != "mojprop":
            raise Http404
        if delivery.retrieved_at is None:
            delivery.retrieved_at = now
            delivery.save(update_fields=("retrieved_at", "updated_at"))
    response = JsonResponse({
        "delivery_id": delivery.pk,
        "issue_id": issue.pk,
        "record_id": issue.record_id,
        "published_at": issue.published_at.isoformat(),
        "retrieved_at": delivery.retrieved_at.isoformat(),
        "acknowledged": delivery.acknowledged_at is not None,
        "research": content,
        "notice": "Retrieval is recorded separately; it is not customer acknowledgement.",
    })
    response["Cache-Control"] = "no-store, private"
    response["Pragma"] = "no-cache"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@csrf_protect
@require_POST
def mojprop_signal_acknowledge(request, item_id, delivery_id):
    blocked = _buyer_gate(request)
    if blocked:
        return blocked
    now = timezone.now()
    active = _active_mojprop_access(request.user, item_id, now=now)
    if active is None:
        raise Http404
    sub, _access = active
    with transaction.atomic():
        delivery = MojPropSignalDelivery.objects.select_for_update().filter(
            pk=delivery_id, subscription=sub, buyer=request.user,
            site_key="mojprop", subscription__item_id=item_id,
        ).first()
        if delivery is None or delivery.retrieved_at is None:
            raise Http404
        if delivery.acknowledged_at is None:
            delivery.acknowledged_at = now
            delivery.save(update_fields=("acknowledged_at", "updated_at"))
    response = JsonResponse({
        "delivery_id": delivery.pk,
        "acknowledged": True,
        "acknowledged_at": delivery.acknowledged_at.isoformat(),
    })
    response["Cache-Control"] = "no-store, private"
    response["Pragma"] = "no-cache"
    response["X-Content-Type-Options"] = "nosniff"
    return response
