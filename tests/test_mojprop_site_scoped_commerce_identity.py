from datetime import datetime, timezone

import pytest
from django.test import override_settings

from mpw_commerce.buyer_wallets import challenge_message, WalletLinkRejected
from mpw_commerce.invoicing import VerifiedBuyer, TrustedRate, reserve_order_invoice, InvoiceRejected
from mpw_commerce.models import BuyerWalletChallenge
from mpw_commerce.site_orders import create_mojprop_order, SiteOrderRejected


def _challenge(site_key):
    return BuyerWalletChallenge(
        pk=41, site_key=site_key, asset="TRX", sender_address="TBuyerWallet",
        order_id=71, customer_id=9, nonce="nonce-value-123456",
        issued_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
        expires_at=datetime(2026, 12, 2, 0, 5, tzinfo=timezone.utc),
    )


def test_mojprop_wallet_challenge_is_cryptographically_domain_separated():
    message = challenge_message(_challenge("mojprop"))
    assert message.startswith("MojProp Customer Wallet Link\nDomain: mojprop.top\n")
    assert "mojplaywin.com" not in message


def test_mojplaywin_wallet_challenge_keeps_legacy_domain():
    message = challenge_message(_challenge("mojplaywin"))
    assert message.startswith("MojPlayWin Customer Wallet Link\nDomain: mojplaywin.com\n")
    assert "mojprop.top" not in message


def test_unknown_site_identity_is_rejected_from_wallet_challenge():
    with pytest.raises(WalletLinkRejected):
        challenge_message(_challenge("other-site"))


def test_mojprop_order_service_fails_closed_by_default():
    class Buyer:
        is_authenticated = True
        is_active = True
        pk = 9

    with override_settings(MPW_MOJPROP_ORDER_SERVICE_ENABLED=False):
        with pytest.raises(SiteOrderRejected, match="disabled"):
            create_mojprop_order(
                buyer=Buyer(), product_id=1, quantity=1, asset="TRX",
                request_id="123e4567-e89b-42d3-a456-426614174000",
            )


@pytest.mark.django_db
def test_mojprop_subscription_order_freezes_site_scoped_terms_before_invoice():
    from uuid import uuid4
    from decimal import Decimal
    from django.contrib.auth import get_user_model
    from core.models import Product
    from mpw_commerce.models import CommerceOrderRequest, SignalSubscription

    buyer = get_user_model().objects.create_user(username="mojprop-signal-order")
    product = Product.objects.create(
        title="MojProp Monthly Research Subscription",
        product_type="subscription", price=Decimal("29.90"), currency="USD",
        active=True, owner=buyer,
        metadata={
            "site_key": "mojprop",
            "signal_plan_id": "education-monthly",
            "rights_cleared": True,
            "factory_publication_permission": True,
            "asset_verified": True,
            "quality_approved": True,
            "license_verified": True,
            "mpw_commerce": {
                "enabled": True, "site_key": "mojprop",
                "fulfillment": "subscription",
            },
        },
    )
    with override_settings(MPW_MOJPROP_ORDER_SERVICE_ENABLED=True):
        result = create_mojprop_order(
            buyer=buyer, product_id=product.pk, quantity=1, asset="TRX",
            request_id=str(uuid4()),
        )
    cart = CommerceOrderRequest.objects.get(order_id=result.order_id)
    sub = SignalSubscription.objects.get(item__order_id=result.order_id)
    assert cart.site_key == "mojprop"
    assert cart.buyer_id == buyer.pk
    assert cart.requested_product_id == product.pk
    assert sub.site_key == "mojprop"
    assert sub.plan_id == "education-monthly"
    assert result.status == "pending"


@pytest.mark.django_db
def test_mojprop_order_service_rejects_unimplemented_service_fulfillment():
    from decimal import Decimal
    from uuid import uuid4
    from django.contrib.auth import get_user_model
    from core.models import Product, Order

    buyer = get_user_model().objects.create_user(username="mojprop-service-order")
    product = Product.objects.create(
        title="Unimplemented service",
        product_type="service", price=Decimal("10.00"), currency="USD",
        active=True, owner=buyer,
        metadata={
            "site_key": "mojprop",
            "factory_publication_permission": True,
            "asset_verified": True,
            "quality_approved": True,
            "license_verified": True,
            "mpw_commerce": {
                "enabled": True, "site_key": "mojprop", "fulfillment": "service",
            },
        },
    )
    with override_settings(MPW_MOJPROP_ORDER_SERVICE_ENABLED=True):
        with pytest.raises(SiteOrderRejected, match="approved for MojProp sale"):
            create_mojprop_order(
                buyer=buyer, product_id=product.pk, quantity=1, asset="TRX",
                request_id=str(uuid4()),
            )
    assert not Order.objects.filter(customer=buyer).exists()


def test_invoice_refuses_unknown_site_even_with_valid_server_quote():
    buyer = VerifiedBuyer(
        sender="TBuyerWallet", challenge_id="nonce-value-123456",
        verified_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
        site_key="other-site",
    )
    quote = TrustedRate(
        usd_per_asset=1, source="coinbase",
        observed_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
    )
    with override_settings(MPW_COMMERCE_INVOICING_ENABLED=True):
        with pytest.raises(InvoiceRejected, match="site identity"):
            reserve_order_invoice(1, "TRX", buyer=buyer, quote=quote)


def test_paid_item_entitlement_rejects_unknown_site_scope_without_database_access():
    from mpw_commerce.entitlements import has_verified_paid_order_item
    assert has_verified_paid_order_item(1, 9, site_key="not-a-site") is False


@pytest.mark.django_db
@override_settings(ALLOWED_HOSTS=["testserver", "mojprop.top", "www.mojprop.top", "mojplaywin.com", "www.mojplaywin.com"])
def test_mojprop_download_route_is_fail_closed_by_default():
    from django.contrib.auth import get_user_model
    from django.test import Client

    user = get_user_model().objects.create_user(username="mojprop-download-gate")
    client = Client()
    client.force_login(user)
    with override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=False,
        MPW_COMMERCE_DOWNLOADS_ENABLED=False,
    ):
        response = client.get(
            "/mojprop-commerce/download/1/", secure=True,
            HTTP_HOST="mojprop.top",
        )
    assert response.status_code == 404


@pytest.mark.django_db
@override_settings(ALLOWED_HOSTS=["testserver", "mojprop.top", "www.mojprop.top", "mojplaywin.com", "www.mojplaywin.com"])
def test_mojprop_download_route_rejects_non_mojprop_host():
    from django.contrib.auth import get_user_model
    from django.test import Client

    user = get_user_model().objects.create_user(username="mojprop-wrong-host")
    client = Client()
    client.force_login(user)
    with override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_COMMERCE_DOWNLOADS_ENABLED=True,
    ):
        response = client.get(
            "/mojprop-commerce/download/1/", secure=True,
            HTTP_HOST="mojplaywin.com",
        )
    assert response.status_code == 403


@pytest.mark.django_db
@override_settings(ALLOWED_HOSTS=["testserver", "mojprop.top", "www.mojprop.top", "mojplaywin.com", "www.mojplaywin.com"])
def test_mojprop_order_endpoint_is_fail_closed_by_default():
    from django.contrib.auth import get_user_model
    from django.test import Client

    user = get_user_model().objects.create_user(username="mojprop-order-gate")
    client = Client()
    client.force_login(user)
    with override_settings(MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=False,
                           MPW_MOJPROP_ORDER_SERVICE_ENABLED=False):
        response = client.post(
            "/mojprop-commerce/orders/", data="{}", content_type="application/json",
            secure=True, HTTP_HOST="mojprop.top",
        )
    assert response.status_code == 404


@pytest.mark.django_db
@override_settings(ALLOWED_HOSTS=["testserver", "mojprop.top", "www.mojprop.top", "mojplaywin.com", "www.mojplaywin.com"])
def test_mojprop_order_endpoint_rejects_non_mojprop_host():
    from django.contrib.auth import get_user_model
    from django.test import Client

    user = get_user_model().objects.create_user(username="mojprop-order-wrong-host")
    client = Client()
    client.force_login(user)
    with override_settings(MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
                           MPW_MOJPROP_ORDER_SERVICE_ENABLED=True):
        response = client.post(
            "/mojprop-commerce/orders/", data="{}", content_type="application/json",
            secure=True, HTTP_HOST="mojplaywin.com",
        )
    assert response.status_code == 403


@pytest.mark.django_db
def test_mojprop_order_endpoint_accepts_only_registered_isolated_staging_host():
    from django.contrib.auth import get_user_model
    from django.test import Client

    user = get_user_model().objects.create_user(username="mojprop-staging-host")
    client = Client()
    client.force_login(user)
    with override_settings(
        ALLOWED_HOSTS=["testserver", "staging.zomorodmelal.ir"],
        MPW_MOJPROP_DEPLOYMENT_ENV="staging",
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_ORDER_SERVICE_ENABLED=True,
    ):
        response = client.post(
            "/mojprop-commerce/orders/", data="{}", content_type="application/json",
            secure=True, HTTP_HOST="staging.zomorodmelal.ir",
        )
    # Host passed; the deliberately malformed payload is rejected by the
    # request contract before any order or payment side effect.
    assert response.status_code == 400


@pytest.mark.django_db
def test_mojprop_staging_host_is_rejected_outside_staging_environment():
    from django.contrib.auth import get_user_model
    from django.test import Client

    user = get_user_model().objects.create_user(username="mojprop-staging-host-prod")
    client = Client()
    client.force_login(user)
    with override_settings(
        ALLOWED_HOSTS=["testserver", "staging.zomorodmelal.ir"],
        MPW_MOJPROP_DEPLOYMENT_ENV="production",
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_ORDER_SERVICE_ENABLED=True,
    ):
        response = client.post(
            "/mojprop-commerce/orders/", data="{}", content_type="application/json",
            secure=True, HTTP_HOST="staging.zomorodmelal.ir",
        )
    assert response.status_code == 403


@pytest.mark.django_db
def test_anonymous_mojprop_order_creates_guest_owner_and_signed_browser_cookie():
    import json
    from uuid import uuid4
    from decimal import Decimal
    from unittest.mock import patch

    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import AnonymousUser
    from django.middleware.csrf import get_token
    from django.test import RequestFactory, override_settings
    from core.models import KnowledgeArticle, Product, Order
    from mpw_commerce.models import CommerceOrderRequest
    from mpw_commerce.mojprop_checkout_views import mojprop_create_order
    from services.mojprop_guest_identity import COOKIE_NAME, GUEST_PREFIX

    User = get_user_model()
    owner = User.objects.create_user(username="mojprop-guest-product-owner")
    article = KnowledgeArticle.objects.create(
        title="MojProp monthly research", slug="mojprop-monthly-research-guest",
        content="Published research content", published=True,
    )
    product = Product.objects.create(
        title="MojProp Monthly Research Subscription",
        product_type="subscription", price=Decimal("29.90"), currency="USD",
        active=True, owner=owner, knowledge_article=article,
        metadata={
            "site_key": "mojprop",
            "signal_plan_id": "education-monthly",
            "rights_cleared": True,
            "factory_publication_permission": True,
            "asset_verified": True,
            "quality_approved": True,
            "license_verified": True,
            "mpw_commerce": {
                "enabled": True, "site_key": "mojprop",
                "fulfillment": "subscription",
            },
        },
    )
    request_id = str(uuid4())
    payload = json.dumps({
        "product_id": product.pk, "quantity": 1, "asset": "TRX",
        "request_id": request_id,
    })

    def post_request(*, cookie=None, csrf_secret=None):
        request = RequestFactory().post(
            "/mojprop-commerce/orders/", data=payload,
            content_type="application/json", secure=True,
            HTTP_HOST="mojprop.top", HTTP_ORIGIN="https://mojprop.top",
        )
        request.user = AnonymousUser()
        if cookie:
            request.COOKIES[COOKIE_NAME] = cookie
        if csrf_secret:
            request.META["CSRF_COOKIE"] = csrf_secret
            request.COOKIES["csrftoken"] = csrf_secret
        csrf_token = get_token(request)
        # RequestFactory does not run CsrfViewMiddleware's response phase,
        # so explicitly model the browser's csrftoken cookie for this POST.
        request.COOKIES["csrftoken"] = request.META["CSRF_COOKIE"]
        request.META["HTTP_X_CSRFTOKEN"] = csrf_token
        return request

    with override_settings(
        ALLOWED_HOSTS=["testserver", "mojprop.top", "www.mojprop.top"],
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_ORDER_SERVICE_ENABLED=True,
    ), patch("services.mojprop_guest_identity._shared_cache_is_verified", return_value=True), patch("services.mojprop_guest_identity.cache.add", return_value=True):
        first_request = post_request()
        response = mojprop_create_order(first_request)

        assert response.status_code == 201
        body = json.loads(response.content)
        assert body["status"] == "pending"
        assert body["reused"] is False
        cookie = response.cookies[COOKIE_NAME]
        assert cookie["secure"] is True
        assert cookie["httponly"] is True
        assert cookie["samesite"] == "Lax"
        assert cookie["domain"] == ""
        cache_control = {part.strip().lower() for part in response["Cache-Control"].split(",")}
        assert {"private", "no-store", "max-age=0"} <= cache_control

        order = Order.objects.get(pk=body["order_id"])
        assert order.customer_id != owner.pk
        guest_login = getattr(order.customer, User.USERNAME_FIELD)
        assert guest_login.startswith(GUEST_PREFIX)
        assert not order.customer.has_usable_password()
        cart = CommerceOrderRequest.objects.get(order=order)
        assert cart.site_key == "mojprop"
        assert cart.buyer_id == order.customer_id
        assert order.total == Decimal("29.90")

        second_request = post_request(
            cookie=cookie.value,
            csrf_secret=first_request.META["CSRF_COOKIE"],
        )
        second_response = mojprop_create_order(second_request)
        assert second_response.status_code == 200
        assert json.loads(second_response.content)["reused"] is True
        assert Order.objects.filter(customer=order.customer).count() == 1


@pytest.mark.django_db
def test_anonymous_mojprop_order_requires_csrf_before_guest_creation():
    import json
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import AnonymousUser
    from django.test import RequestFactory, override_settings
    from services.mojprop_guest_identity import GUEST_PREFIX
    from mpw_commerce.mojprop_checkout_views import mojprop_create_order

    request = RequestFactory().post(
        "/mojprop-commerce/orders/",
        data=json.dumps({
            "product_id": 1, "quantity": 1, "asset": "TRX",
            "request_id": "123e4567-e89b-42d3-a456-426614174000",
        }),
        content_type="application/json", secure=True,
        HTTP_HOST="mojprop.top", HTTP_ORIGIN="https://mojprop.top",
    )
    request.user = AnonymousUser()
    with override_settings(
        ALLOWED_HOSTS=["testserver", "mojprop.top"],
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_ORDER_SERVICE_ENABLED=True,
    ):
        response = mojprop_create_order(request)
    assert response.status_code == 403
    User = get_user_model()
    assert not User._default_manager.filter(
        **{User.USERNAME_FIELD + "__startswith": GUEST_PREFIX}
    ).exists()


@pytest.mark.django_db
def test_anonymous_mojprop_order_rejects_non_mojprop_host_before_identity_creation():
    import json
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import AnonymousUser
    from django.test import RequestFactory, override_settings
    from django.middleware.csrf import get_token
    from services.mojprop_guest_identity import GUEST_PREFIX
    from mpw_commerce.mojprop_checkout_views import mojprop_create_order

    request = RequestFactory().post(
        "/mojprop-commerce/orders/",
        data=json.dumps({
            "product_id": 1, "quantity": 1, "asset": "TRX",
            "request_id": "123e4567-e89b-42d3-a456-426614174000",
        }),
        content_type="application/json", secure=True,
        HTTP_HOST="mojplaywin.com", HTTP_ORIGIN="https://mojplaywin.com",
    )
    request.user = AnonymousUser()
    csrf_token = get_token(request)
    request.META["HTTP_X_CSRFTOKEN"] = csrf_token
    with override_settings(
        ALLOWED_HOSTS=["testserver", "mojprop.top", "mojplaywin.com"],
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_ORDER_SERVICE_ENABLED=True,
    ):
        response = mojprop_create_order(request)
    assert response.status_code == 403
    User = get_user_model()
    assert not User._default_manager.filter(
        **{User.USERNAME_FIELD + "__startswith": GUEST_PREFIX}
    ).exists()
