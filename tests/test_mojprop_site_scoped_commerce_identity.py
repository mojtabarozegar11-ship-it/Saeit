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
@override_settings(ALLOWED_HOSTS=["testserver", "mojprop.top", "www.mojprop.top", "mojplaywin.com"])
def test_mojprop_order_status_is_fail_closed_by_default():
    from django.contrib.auth import get_user_model
    from django.test import Client

    user = get_user_model().objects.create_user(username="mojprop-status-disabled")
    client = Client()
    client.force_login(user)
    with override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=False,
        MPW_MOJPROP_ORDER_STATUS_ENABLED=False,
    ):
        response = client.get(
            "/mojprop-commerce/orders/1/status/", secure=True,
            HTTP_HOST="mojprop.top",
        )
    assert response.status_code == 404
    assert "no-store" in response.headers.get("Cache-Control", "")


@pytest.mark.django_db
@override_settings(ALLOWED_HOSTS=["testserver", "mojprop.top", "www.mojprop.top", "mojplaywin.com"])
def test_mojprop_order_status_hides_other_buyers_and_other_tenants():
    from decimal import Decimal
    from uuid import uuid4
    from django.contrib.auth import get_user_model
    from django.test import Client
    from core.models import Order
    from mpw_commerce.models import CommerceOrderRequest

    owner = get_user_model().objects.create_user(username="mojprop-status-owner")
    other = get_user_model().objects.create_user(username="mojprop-status-other")
    order = Order.objects.create(
        customer=owner, status="pending", total=Decimal("12.50"), currency="USD",
    )
    CommerceOrderRequest.objects.create(
        site_key="mojprop", idempotency_key=uuid4(), requested_product_id=1,
        buyer=owner, order=order, asset="TRX",
    )
    client = Client()
    client.force_login(other)
    with override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_ORDER_STATUS_ENABLED=True,
    ):
        response = client.get(
            f"/mojprop-commerce/orders/{order.pk}/status/",
            secure=True, HTTP_HOST="mojprop.top",
        )
    assert response.status_code == 404

    client.force_login(owner)
    with override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_ORDER_STATUS_ENABLED=True,
    ):
        response = client.get(
            f"/mojprop-commerce/orders/{order.pk}/status/",
            secure=True, HTTP_HOST="mojplaywin.com",
        )
    assert response.status_code == 403


@pytest.mark.django_db
@override_settings(ALLOWED_HOSTS=["testserver", "mojprop.top", "www.mojprop.top"])
def test_mojprop_order_status_returns_buyer_owned_pending_order_without_payment_secrets():
    from decimal import Decimal
    from uuid import uuid4
    from django.contrib.auth import get_user_model
    from django.test import Client
    from core.models import Order
    from mpw_commerce.models import CommerceOrderRequest

    buyer = get_user_model().objects.create_user(username="mojprop-status-pending")
    order = Order.objects.create(
        customer=buyer, status="pending", total=Decimal("12.50"), currency="USD",
    )
    CommerceOrderRequest.objects.create(
        site_key="mojprop", idempotency_key=uuid4(), requested_product_id=1,
        buyer=buyer, order=order, asset="TRX",
    )
    client = Client()
    client.force_login(buyer)
    with override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_ORDER_STATUS_ENABLED=True,
    ):
        first = client.get(
            f"/mojprop-commerce/orders/{order.pk}/status/",
            secure=True, HTTP_HOST="mojprop.top",
        )
        second = client.get(
            f"/mojprop-commerce/orders/{order.pk}/status/",
            secure=True, HTTP_HOST="mojprop.top",
        )
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["status"] == "pending"
    assert first.json()["invoice"] is None
    assert first.json()["site_key"] == "mojprop"
    assert "no-store" in first.headers.get("Cache-Control", "")
    assert "expected_sender" not in first.content.decode()
    assert "sender_challenge_id" not in first.content.decode()


@pytest.mark.django_db
@override_settings(ALLOWED_HOSTS=["testserver", "mojprop.top", "www.mojprop.top"])
@pytest.mark.parametrize("invoice_status,order_status,receipt,expected", [
    ("awaiting", "pending", False, "awaiting"),
    ("expired", "pending", False, "expired"),
    ("review", "pending", False, "review"),
    ("paid", "paid", True, "paid"),
    ("paid", "paid", False, "review"),
])
def test_mojprop_order_status_reports_invoice_state_only_with_verified_receipt(
    invoice_status, order_status, receipt, expected,
):
    from datetime import timedelta
    from decimal import Decimal
    from uuid import uuid4
    from django.contrib.auth import get_user_model
    from django.test import Client
    from django.utils import timezone
    from core.models import Order
    from core.models import LedgerEntry
    from mpw_commerce.models import (
        CommerceOrderRequest, CommerceInvoice, CommerceReceipt,
    )

    buyer = get_user_model().objects.create_user(
        username=f"mojprop-status-{invoice_status}-{expected}-{int(receipt)}",
    )
    order = Order.objects.create(
        customer=buyer, status=order_status, total=Decimal("12.50"), currency="USD",
    )
    CommerceOrderRequest.objects.create(
        site_key="mojprop", idempotency_key=uuid4(), requested_product_id=1,
        buyer=buyer, order=order, asset="TRX",
    )
    now = timezone.now()
    invoice = CommerceInvoice.objects.create(
        order=order, site_key="mojprop", asset="TRX",
        network="tron-mainnet", recipient="TMerchantReceiver",
        expected_sender="TBuyerSender", amount_atomic="12500000",
        total_usd=Decimal("12.50"), quote_usd_per_asset=Decimal("0.000001000000"),
        quote_source="coinbase", quote_observed_at=now,
        sender_challenge_id="challenge-12345678",
        sender_signature_verified_at=now, issued_at=now,
        expires_at=now + timedelta(minutes=10), status=invoice_status,
    )
    if receipt:
        CommerceReceipt.objects.create(
            invoice=invoice, network=invoice.network, tx_hash="a" * 64,
            sender=invoice.expected_sender, recipient=invoice.recipient,
            amount_atomic=invoice.amount_atomic, evidence_digest="b" * 64,
            backend="tron-mainnet-verified", finalized_at=now,
        )
        LedgerEntry.objects.create(
            order=order, payment_intent=None, entry_type="payment",
            amount=invoice.total_usd, currency="USD",
            reference=f"mpw-commerce:{invoice.network}:" + "a" * 64,
            metadata={"commerce_invoice_id": invoice.pk, "evidence_digest": "b" * 64},
        )
    client = Client()
    client.force_login(buyer)
    with override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_ORDER_STATUS_ENABLED=True,
    ):
        response = client.get(
            f"/mojprop-commerce/orders/{order.pk}/status/",
            secure=True, HTTP_HOST="mojprop.top",
        )
    assert response.status_code == 200
    assert response.json()["invoice"]["status"] == expected
    expected_order_status = (
        "paid" if expected == "paid"
        else "review" if invoice_status == "paid" and not receipt
        else "pending"
    )
    assert response.json()["status"] == expected_order_status
    assert "expected_sender" not in response.content.decode()
    assert "sender_challenge_id" not in response.content.decode()


def test_mojprop_wallet_signature_gate_is_independent_from_legacy_commerce():
    from mpw_commerce.buyer_wallets import issue_buyer_wallet_challenge

    class Buyer:
        is_authenticated = True
        is_active = True
        pk = 9

    with override_settings(
        MPW_MOJPROP_BUYER_SIGNATURE_ENABLED=False,
        MPW_COMMERCE_BUYER_SIGNATURE_ENABLED=True,
    ):
        with pytest.raises(WalletLinkRejected, match="disabled"):
            issue_buyer_wallet_challenge(
                1, Buyer(), "TRX", "TBuyerWallet", site_key="mojprop",
            )


def test_mojprop_invoice_gate_is_independent_from_legacy_commerce():
    buyer = VerifiedBuyer(
        sender="TBuyerWallet", challenge_id="nonce-value-123456",
        verified_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
        site_key="mojprop",
    )
    quote = TrustedRate(
        usd_per_asset=1, source="coinbase",
        observed_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
    )
    with override_settings(
        MPW_MOJPROP_INVOICING_ENABLED=False,
        MPW_COMMERCE_INVOICING_ENABLED=True,
    ):
        with pytest.raises(InvoiceRejected, match="Site-specific"):
            reserve_order_invoice(1, "TRX", buyer=buyer, quote=quote)


@pytest.mark.django_db
@override_settings(ALLOWED_HOSTS=["testserver", "mojprop.top"])
def test_mojprop_wallet_signature_endpoint_uses_its_own_release_gate():
    from django.contrib.auth import get_user_model
    from django.test import Client

    buyer = get_user_model().objects.create_user(username="mojprop-signature-route-own-gate")
    client = Client()
    client.force_login(buyer)
    with override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_BUYER_SIGNATURE_ENABLED=True,
        MPW_COMMERCE_BUYER_SIGNATURE_ENABLED=False,
    ):
        response = client.post(
            "/mojprop-commerce/wallet-signature/", data="{}",
            content_type="application/json", secure=True, HTTP_HOST="mojprop.top",
        )
    # The MojProp gate admits the route; malformed payload is rejected before
    # any challenge lookup or signature verification.
    assert response.status_code == 400


@pytest.mark.django_db
@override_settings(ALLOWED_HOSTS=["testserver", "mojprop.top"])
def test_legacy_signature_flag_cannot_open_mojprop_wallet_signature_endpoint():
    from django.contrib.auth import get_user_model
    from django.test import Client

    buyer = get_user_model().objects.create_user(username="mojprop-signature-route-legacy-flag")
    client = Client()
    client.force_login(buyer)
    with override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_BUYER_SIGNATURE_ENABLED=False,
        MPW_COMMERCE_BUYER_SIGNATURE_ENABLED=True,
    ):
        response = client.post(
            "/mojprop-commerce/wallet-signature/", data="{}",
            content_type="application/json", secure=True, HTTP_HOST="mojprop.top",
        )
    assert response.status_code == 404
