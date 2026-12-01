"""Public, read-only catalog surface for the independent MojProp tenant."""
from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError
from django.http import JsonResponse
from django.utils.connection import ConnectionDoesNotExist
from django.views.decorators.http import require_GET

from .models import CatalogProduct


def _unavailable():
    response = JsonResponse(
        {"ok": False, "code": "catalog_unavailable",
         "detail": "The MojProp catalog is temporarily unavailable."},
        status=503,
    )
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_GET
def public_catalog(request):
    """Expose active product facts only; never fall back to the factory DB."""
    try:
        products = list(
            CatalogProduct.objects.using("mojprop")
            .filter(active=True)
            .order_by("product_type", "sku")
            .values("sku", "title", "product_type", "price", "currency", "terms_version")
        )
    except (ConnectionDoesNotExist, ImproperlyConfigured, DatabaseError):
        return _unavailable()

    response = JsonResponse({
        "ok": True,
        "catalog": [
            {
                **product,
                "price": format(product["price"], "f"),
            }
            for product in products
        ],
        "purchasing_enabled": False,
        "payment_status": "not_available",
    })
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
