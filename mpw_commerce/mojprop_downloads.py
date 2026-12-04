"""MojProp-only private report delivery; no public asset URLs.

This view remains unavailable unless the site-specific HTTP and commerce
fulfillment gates are independently enabled. It never trusts a client file
name or a paid-order flag.
"""
import os

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from core.models import OrderItem
from .downloads import mojprop_private_file
from .entitlements import has_verified_paid_order_item

MOJPROP_HOSTS = frozenset(("mojprop.top", "www.mojprop.top"))


@login_required
@never_cache
@require_GET
def download_mojprop_paid_item(request, item_id):
    if (getattr(settings, "MPW_MOJPROP_CUSTOMER_HTTP_ENABLED", False) is not True
        or getattr(settings, "MPW_COMMERCE_DOWNLOADS_ENABLED", False) is not True):
        raise Http404
    if (not request.is_secure()
        or request.get_host().split(":")[0].lower() not in MOJPROP_HOSTS):
        return HttpResponseForbidden("Secure MojProp domain required")
    if not has_verified_paid_order_item(
        item_id, request.user.pk, allowed_kinds=("digital",), site_key="mojprop"
    ):
        raise Http404
    item = OrderItem.objects.select_related("product").filter(pk=item_id).first()
    if item is None:
        raise Http404
    try:
        path = mojprop_private_file(item)
        fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
        file_handle = os.fdopen(fd, "rb")
    except (OSError, ValueError) as exc:
        raise Http404 from exc
    response = FileResponse(file_handle, as_attachment=True, filename=path.name)
    response["Cache-Control"] = "no-store, private"
    response["X-Content-Type-Options"] = "nosniff"
    return response
