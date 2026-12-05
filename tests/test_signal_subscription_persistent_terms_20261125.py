"""Persistent Signal Desk terms use the real merchant receipt contract."""
import hashlib
import json
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone
from django.urls import reverse

from core.crown_tron_receipts import PROVIDER
from core.models import Product, Order, OrderItem, PaymentIntent, PaymentWebhookEvent, LedgerEntry, AuditLog
from mpw_commerce.models import (
    CommerceFulfillment, CommerceInvoice, CommerceOrderRequest, CommerceReceipt,
    MojPropSignalDelivery, SignalSubscriptionRevocation,
)
from mpw_commerce.signal_subscriptions import (
    snapshot_subscription, subscription_access, existing_subscription_terms,
    SubscriptionRejected, revoke_subscription,
)
from services.mojtaba_tron_owner_receiver import APPROVED_NATIVE_TRX_RECIPIENT


class SignalSubscriptionTests(TestCase):
    def setUp(self):
        self.buyer = get_user_model().objects.create_user(username="signal_sub_buyer")
        self.other = get_user_model().objects.create_user(username="signal_sub_other")
        self.product = Product.objects.create(
            title="Monthly educational research", product_type="subscription",
            price=Decimal("29.90"), currency="USD", active=True,
            metadata={"signal_plan_id": "education-monthly", "rights_cleared": True,
                      "mpw_commerce": {"enabled": True, "fulfillment": "subscription"}},
        )
        self.order = Order.objects.create(customer=self.buyer, total=self.product.price,
                                          currency="USD", status="pending")
        self.item = OrderItem.objects.create(order=self.order, product=self.product,
                                             quantity=1, unit_price=self.product.price,
                                             currency="USD")

    def test_terms_snapshot_is_idempotent_and_unpaid_access_denied(self):
        from uuid import uuid4
        cart = CommerceOrderRequest.objects.create(
            idempotency_key=uuid4(), requested_product_id=self.product.pk,
            buyer=self.buyer, order=self.order, asset="TRX",
        )
        self.assertEqual(cart.site_key, "mojplaywin")
        sub = snapshot_subscription(self.item.pk)
        self.assertEqual(sub.term_weeks, 4)
        self.assertEqual(sub.site_key, "mojplaywin")
        self.assertEqual(snapshot_subscription(self.item.pk).pk, sub.pk)
        self.assertIsNone(subscription_access(self.buyer, self.item.pk))

    def _bind_mojprop_subscription(self):
        from uuid import uuid4
        self.product.metadata = {
            "site_key": "mojprop",
            "signal_plan_id": "education-monthly",
            "rights_cleared": True,
            "mpw_commerce": {
                "enabled": True, "site_key": "mojprop",
                "fulfillment": "subscription",
            },
        }
        self.product.save(update_fields=["metadata"])
        CommerceOrderRequest.objects.create(
            idempotency_key=uuid4(), requested_product_id=self.product.pk,
            buyer=self.buyer, order=self.order, asset="TRX", site_key="mojprop",
        )

    def test_mojprop_subscription_requires_tenant_bound_cart_and_product(self):
        from uuid import uuid4
        CommerceOrderRequest.objects.create(
            idempotency_key=uuid4(), requested_product_id=self.product.pk,
            buyer=self.buyer, order=self.order, asset="TRX", site_key="mojprop",
        )
        with self.assertRaises(SubscriptionRejected):
            snapshot_subscription(self.item.pk)

    def test_mojprop_subscription_freezes_site_identity(self):
        self._bind_mojprop_subscription()
        sub = snapshot_subscription(self.item.pk)
        self.assertEqual(sub.site_key, "mojprop")
        self.assertEqual(snapshot_subscription(self.item.pk).pk, sub.pk)

    def test_mojprop_subscription_accepts_only_matching_site_receipt(self):
        self._bind_mojprop_subscription()
        sub = snapshot_subscription(self.item.pk)
        issued = timezone.now()
        finalized = issued + timedelta(seconds=2)
        now = finalized + timedelta(seconds=1)
        invoice = CommerceInvoice.objects.create(
            order=self.order, site_key="mojprop", asset="TRX",
            network="tron-mainnet", recipient=APPROVED_NATIVE_TRX_RECIPIENT,
            expected_sender="TBuyerWalletProofAddress", amount_atomic="9900000",
            total_usd=Decimal("29.90"), quote_usd_per_asset=Decimal("0.250000000000"),
            quote_source="coinbase", quote_observed_at=issued,
            sender_challenge_id="buyer-proof-challenge-mojprop-0001",
            sender_signature_verified_at=issued, issued_at=issued,
            expires_at=now + timedelta(minutes=5),
            status=CommerceInvoice.Status.PAID,
        )
        tx_hash, digest = "e" * 64, "f" * 64
        receipt = CommerceReceipt.objects.create(
            invoice=invoice, network=invoice.network, tx_hash=tx_hash,
            sender=invoice.expected_sender, recipient=invoice.recipient,
            amount_atomic=invoice.amount_atomic, evidence_digest=digest,
            backend="tron-mainnet-verified", finalized_at=finalized,
        )
        self.order.status = "paid"
        self.order.save(update_fields=["status"])
        LedgerEntry.objects.create(
            order=self.order, payment_intent=None, entry_type="payment",
            amount=invoice.total_usd, currency="USD",
            reference="mpw-commerce:" + receipt.network + ":" + tx_hash,
            metadata={"commerce_invoice_id": invoice.pk,
                      "network": invoice.network, "tx_hash": tx_hash,
                      "evidence_digest": digest},
        )
        CommerceFulfillment.objects.create(
            item=self.item, kind="subscription", status="queued")
        access = subscription_access(self.buyer, self.item.pk, now=now)
        self.assertEqual(sub.site_key, "mojprop")
        self.assertIsNotNone(access)
        self.assertEqual(access["plan_id"], "education-monthly")
        self.assertEqual(access["starts_at"], finalized)

    def test_mojprop_subscription_rejects_mojplaywin_invoice_receipt(self):
        self._bind_mojprop_subscription()
        sub = snapshot_subscription(self.item.pk)
        issued = timezone.now()
        CommerceInvoice.objects.create(
            order=self.order, site_key="mojplaywin", asset="TRX",
            network="tron-mainnet", recipient=APPROVED_NATIVE_TRX_RECIPIENT,
            expected_sender="TBuyerWalletProofAddress", amount_atomic="9900000",
            total_usd=Decimal("29.90"), quote_usd_per_asset=Decimal("0.250000000000"),
            quote_source="coinbase", quote_observed_at=issued,
            sender_challenge_id="buyer-proof-challenge-tenant-mismatch",
            sender_signature_verified_at=issued, issued_at=issued,
            expires_at=issued + timedelta(minutes=5),
            status=CommerceInvoice.Status.PAID,
        )
        self.order.status = "paid"
        self.order.save(update_fields=["status"])
        CommerceFulfillment.objects.create(
            item=self.item, kind="subscription", status="queued")
        self.assertEqual(sub.site_key, "mojprop")
        self.assertIsNone(subscription_access(self.buyer, self.item.pk))

    def test_digital_product_never_becomes_subscription(self):
        self.product.product_type = "digital"
        self.product.save(update_fields=["product_type"])
        with self.assertRaises(SubscriptionRejected):
            snapshot_subscription(self.item.pk)

    def test_new_subscription_invoice_remains_unavailable(self):
        from services.mpw_walletless_commercial_intent import _ready_order
        from services.mpw_trx_walletless_core import PaymentHold
        snapshot_subscription(self.item.pk)
        with self.assertRaises(PaymentHold):
            _ready_order(self.order, buyer_id=self.buyer.pk)

    def test_existing_invoice_cannot_gain_late_subscription_terms(self):
        intent = PaymentIntent.objects.create(
            order=self.order, amount=self.order.total, currency="USD",
            provider=PROVIDER, idempotency_key="existing-no-terms",
        )
        with self.assertRaises(SubscriptionRejected):
            snapshot_subscription(self.item.pk)
        with self.assertRaises(SubscriptionRejected):
            existing_subscription_terms(self.item, intent)

    def test_central_commerce_receipt_unlocks_only_matching_subscription(self):
        """The generalized invoice rail must activate the same frozen terms."""
        sub = snapshot_subscription(self.item.pk)
        issued = timezone.now()
        finalized = issued + timedelta(seconds=2)
        now = finalized + timedelta(seconds=1)
        invoice = CommerceInvoice.objects.create(
            order=self.order, asset="TRX", network="tron-mainnet",
            recipient=APPROVED_NATIVE_TRX_RECIPIENT,
            expected_sender="TBuyerWalletProofAddress",
            amount_atomic="9900000", total_usd=Decimal("29.90"),
            quote_usd_per_asset=Decimal("0.250000000000"),
            quote_source="coinbase", quote_observed_at=issued,
            sender_challenge_id="buyer-proof-challenge-0001",
            sender_signature_verified_at=issued, issued_at=issued,
            expires_at=now + timedelta(minutes=5),
            status=CommerceInvoice.Status.PAID,
        )
        tx_hash = "c" * 64
        digest = "d" * 64
        receipt = CommerceReceipt.objects.create(
            invoice=invoice, network=invoice.network, tx_hash=tx_hash,
            sender=invoice.expected_sender, recipient=invoice.recipient,
            amount_atomic=invoice.amount_atomic, evidence_digest=digest,
            backend="tron-mainnet-verified", finalized_at=finalized,
        )
        self.order.status = "paid"
        self.order.save(update_fields=["status"])
        LedgerEntry.objects.create(
            order=self.order, payment_intent=None, entry_type="payment",
            amount=invoice.total_usd, currency="USD",
            reference="mpw-commerce:" + receipt.network + ":" + tx_hash,
            metadata={"commerce_invoice_id": invoice.pk,
                      "network": invoice.network, "tx_hash": tx_hash,
                      "evidence_digest": digest},
        )
        CommerceFulfillment.objects.create(
            item=self.item, kind="subscription", status="queued")

        access = subscription_access(self.buyer, self.item.pk, now=now)
        self.assertIsNotNone(access)
        self.assertEqual(access["plan_id"], sub.plan_id)
        self.assertEqual(access["starts_at"], finalized)
        self.assertIsNone(subscription_access(self.other, self.item.pk, now=now))

        LedgerEntry.objects.filter(order=self.order, entry_type="payment").delete()
        self.assertIsNone(subscription_access(self.buyer, self.item.pk, now=now))

    def test_paid_order_flag_without_independent_commerce_receipt_is_not_access(self):
        snapshot_subscription(self.item.pk)
        self.order.status = "paid"
        self.order.save(update_fields=["status"])
        CommerceFulfillment.objects.create(
            item=self.item, kind="subscription", status="queued")
        self.assertIsNone(subscription_access(self.buyer, self.item.pk))

    def test_real_receipt_contract_expiry_buyer_and_refund(self):
        snapshot_subscription(self.item.pk)
        receiver = APPROVED_NATIVE_TRX_RECIPIENT
        sun = 123456789
        intent = PaymentIntent.objects.create(
            order=self.order, amount=self.order.total, currency="USD", status="paid",
            provider=PROVIDER, idempotency_key="wltrx1:" +
            hashlib.sha256(receiver.encode("ascii")).hexdigest() + ":" + str(sun),
            provider_reference=json.dumps({"v": 1, "to": receiver, "sun": sun,
                                           "rate": "0.25", "at": timezone.now().isoformat()}),
        )
        self.assertEqual(existing_subscription_terms(self.item, intent).plan_id,
                         "education-monthly")
        event = PaymentWebhookEvent.objects.create(
            payment_intent=intent, provider=PROVIDER, event_type="tron_finalized",
            event_id="a" * 64, payload_hash="b" * 64, status="processed",
        )
        LedgerEntry.objects.create(
            order=self.order, payment_intent=intent, entry_type="credit",
            amount=self.order.total, currency="USD",
            reference="walletless:tron-mainnet:" + event.event_id,
            metadata={"payment_method": PROVIDER, "network": "tron-mainnet",
                      "tx_hash": event.event_id, "evidence_digest": event.payload_hash,
                      "sender": receiver, "walletless_receipt_event_id": event.pk},
        )
        self.order.status = "paid"
        self.order.save(update_fields=["status"])
        CommerceFulfillment.objects.create(item=self.item, kind="subscription", status="queued")
        access = subscription_access(self.buyer, self.item.pk)
        self.assertEqual(access["current_week"], 1)
        from core.models import Agent
        from mpw_commerce.signal_research_delivery import publish_reviewed_issue, private_research_html
        from services.mojtaba_signal_policy import EducationalSignal, RISK_DISCLAIMER
        Agent.objects.create(code="mojtaba-bot-ai", name="Mojtaba.bot.ai",
                             mission="Educational research", active=True)
        reviewer = get_user_model().objects.create_user(
            username="signal_reviewer", is_staff=True, is_superuser=True)
        moment = timezone.now()
        record = EducationalSignal(
            record_id="test_week_one", asset="XAUUSD", timeframe="1d",
            scenario="Illustrative research scenario with no promised outcome or trade.",
            invalidation="The educational scenario is invalid if its assumptions change.",
            evidence_url="https://example.com/research", observed_at=moment,
            reviewed_at=moment, reviewer_id=reviewer.username,
            risk_statement=RISK_DISCLAIMER, as_of=moment)
        with self.assertRaises(SubscriptionRejected):
            publish_reviewed_issue(record, reviewer=self.other, source_bytes=b"fixture",
                                   rights_reference="Test fixture only")
        issue = publish_reviewed_issue(record, reviewer=reviewer, source_bytes=b"fixture",
                                       rights_reference="Test fixture only")
        self.assertEqual(publish_reviewed_issue(
            record, reviewer=reviewer, source_bytes=b"fixture",
            rights_reference="Test fixture only").pk, issue.pk)
        self.assertIn("XAUUSD", private_research_html(self.buyer, self.item.pk))
        self.assertIsNone(private_research_html(self.other, self.item.pk))
        self.assertIsNone(subscription_access(self.other, self.item.pk))
        self.assertIsNone(subscription_access(self.buyer, self.item.pk,
                                              now=event.created_at + timedelta(weeks=4)))
        LedgerEntry.objects.create(order=self.order, payment_intent=intent,
                                   entry_type="refund", amount=Decimal("1.00"),
                                   currency="USD", reference="signal-test-refund")
        self.assertIsNone(subscription_access(self.buyer, self.item.pk))
        self.assertIsNone(private_research_html(self.buyer, self.item.pk))


    def _prepare_paid_mojprop_signal_delivery(self):
        from uuid import uuid4
        from core.models import Agent
        from mpw_commerce.signal_research_delivery import publish_reviewed_issue
        from services.mojtaba_signal_policy import EducationalSignal, RISK_DISCLAIMER

        self.product.metadata = {
            "site_key": "mojprop", "signal_plan_id": "education-monthly",
            "rights_cleared": True,
            "mpw_commerce": {"enabled": True, "site_key": "mojprop",
                             "fulfillment": "subscription"},
        }
        self.product.save(update_fields=["metadata"])
        CommerceOrderRequest.objects.create(
            idempotency_key=uuid4(), requested_product_id=self.product.pk,
            buyer=self.buyer, order=self.order, asset="TRX", site_key="mojprop",
        )
        sub = snapshot_subscription(self.item.pk)
        finalized = timezone.now()
        issued = finalized - timedelta(seconds=1)
        invoice = CommerceInvoice.objects.create(
            order=self.order, site_key="mojprop", asset="TRX",
            network="tron-mainnet", recipient=APPROVED_NATIVE_TRX_RECIPIENT,
            expected_sender="TBuyerWalletProofAddress", amount_atomic="9900000",
            total_usd=Decimal("29.90"), quote_usd_per_asset=Decimal("0.250000000000"),
            quote_source="coinbase", quote_observed_at=issued,
            sender_challenge_id="buyer-proof-challenge-delivery-0001",
            sender_signature_verified_at=issued, issued_at=issued,
            expires_at=finalized + timedelta(minutes=5),
            status=CommerceInvoice.Status.PAID,
        )
        tx_hash, digest = "a" * 64, "b" * 64
        receipt = CommerceReceipt.objects.create(
            invoice=invoice, network=invoice.network, tx_hash=tx_hash,
            sender=invoice.expected_sender, recipient=invoice.recipient,
            amount_atomic=invoice.amount_atomic, evidence_digest=digest,
            backend="tron-mainnet-verified", finalized_at=finalized,
        )
        self.order.status = "paid"
        self.order.save(update_fields=["status"])
        LedgerEntry.objects.create(
            order=self.order, payment_intent=None, entry_type="payment",
            amount=invoice.total_usd, currency="USD",
            reference="mpw-commerce:" + receipt.network + ":" + tx_hash,
            metadata={"commerce_invoice_id": invoice.pk,
                      "network": invoice.network, "tx_hash": tx_hash,
                      "evidence_digest": digest},
        )
        CommerceFulfillment.objects.create(
            item=self.item, kind="subscription", status="queued")
        Agent.objects.create(code="mojtaba-bot-ai", name="Mojtaba.bot.ai",
                             mission="Educational research", active=True)
        reviewer = get_user_model().objects.create_user(
            username="delivery_reviewer", is_staff=True, is_superuser=True)
        moment = timezone.now()
        record = EducationalSignal(
            record_id="delivery_issue_0001", asset="XAUUSD", timeframe="1d",
            scenario="Illustrative educational scenario; no promised outcome.",
            invalidation="Invalid if the stated assumptions materially change.",
            evidence_url="https://example.com/research", observed_at=moment,
            reviewed_at=moment, reviewer_id=reviewer.username,
            risk_statement=RISK_DISCLAIMER, as_of=moment)
        issue = publish_reviewed_issue(
            record, reviewer=reviewer, source_bytes=b"source evidence fixture",
            rights_reference="Licensed research fixture for automated test",
        )
        access = subscription_access(self.buyer, self.item.pk)
        self.assertIsNotNone(access, msg="Paid MojProp subscription fixture must be active")
        self.assertEqual(issue.agent.code, "mojtaba-bot-ai")
        self.assertGreaterEqual(issue.published_at, access["starts_at"])
        return sub, issue, finalized

    @override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_SIGNAL_DELIVERY_ENABLED=True,
        ALLOWED_HOSTS=["mojprop.top", "example.com"],
    )
    def test_mojprop_retrieval_is_idempotent_and_ack_is_explicit(self):
        from django.test import Client
        from django.urls import reverse

        sub, issue, finalized = self._prepare_paid_mojprop_signal_delivery()
        client = Client()
        client.force_login(self.buyer)
        url = reverse("mojprop_signal_retrieve",
                      kwargs={"item_id": self.item.pk, "issue_id": issue.pk})
        first = client.get(url, secure=True, HTTP_HOST="mojprop.top")
        self.assertEqual(first.status_code, 200)
        payload = first.json()
        self.assertFalse(payload["acknowledged"])
        self.assertEqual(payload["research"]["asset"], "XAUUSD")
        self.assertIn("no-store", first["Cache-Control"])
        self.assertIn("private", first["Cache-Control"])
        self.assertEqual(MojPropSignalDelivery.objects.filter(
            subscription=sub, issue=issue, buyer=self.buyer).count(), 1)

        second = client.get(url, secure=True, HTTP_HOST="mojprop.top")
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["delivery_id"], payload["delivery_id"])
        self.assertIsNone(MojPropSignalDelivery.objects.get(pk=payload["delivery_id"])
                          .acknowledged_at)

        ack_url = reverse("mojprop_signal_acknowledge",
                          kwargs={"item_id": self.item.pk,
                                  "delivery_id": payload["delivery_id"]})
        ack = client.post(ack_url, secure=True, HTTP_HOST="mojprop.top")
        self.assertEqual(ack.status_code, 200)
        self.assertTrue(ack.json()["acknowledged"])
        acknowledged_at = MojPropSignalDelivery.objects.get(
            pk=payload["delivery_id"]).acknowledged_at
        self.assertIsNotNone(acknowledged_at)

        repeated = client.post(ack_url, secure=True, HTTP_HOST="mojprop.top")
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(MojPropSignalDelivery.objects.get(
            pk=payload["delivery_id"]).acknowledged_at, acknowledged_at)

        client.force_login(self.other)
        denied = client.get(url, secure=True, HTTP_HOST="mojprop.top")
        self.assertEqual(denied.status_code, 404)
        wrong_host = client.get(url, secure=True, HTTP_HOST="example.com")
        self.assertEqual(wrong_host.status_code, 403)



    @override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_SIGNAL_DELIVERY_ENABLED=True,
        ALLOWED_HOSTS=["mojprop.top", "example.com"],
    )
    def test_mojprop_signal_inbox_lists_only_eligible_buyer_issues(self):
        from django.test import Client
        from django.urls import reverse

        _sub, issue, _finalized = self._prepare_paid_mojprop_signal_delivery()
        client = Client()
        client.force_login(self.buyer)
        url = reverse("mojprop_signal_issue_list", kwargs={"item_id": self.item.pk})
        response = client.get(url, secure=True, HTTP_HOST="mojprop.top")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["site"], "mojprop")
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["issues"][0]["issue_id"], issue.pk)
        self.assertEqual(payload["issues"][0]["asset"], "XAUUSD")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("private", response["Cache-Control"])
        self.assertEqual(payload["page"], 1)
        self.assertIsNone(payload["next_page"])
        invalid_page = client.get(url + "?page=0", secure=True, HTTP_HOST="mojprop.top")
        self.assertEqual(invalid_page.status_code, 400)

        last_page = client.get(url + "?page=100", secure=True, HTTP_HOST="mojprop.top")
        self.assertEqual(last_page.status_code, 200)
        self.assertFalse(last_page.json()["has_more"])
        self.assertIsNone(last_page.json()["next_page"])

        client.logout()
        unauthenticated = client.get(url, secure=True, HTTP_HOST="mojprop.top")
        self.assertEqual(unauthenticated.status_code, 401)

        client.force_login(self.other)
        denied = client.get(url, secure=True, HTTP_HOST="mojprop.top")
        self.assertEqual(denied.status_code, 404)
        wrong_host = client.get(url, secure=True, HTTP_HOST="example.com")
        self.assertEqual(wrong_host.status_code, 403)


    @override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_SIGNAL_DELIVERY_ENABLED=True,
        ALLOWED_HOSTS=["mojprop.top"],
    )
    def test_mojprop_inbox_and_retrieval_deny_refunded_subscription(self):
        from django.test import Client
        from django.urls import reverse

        _sub, issue, _finalized = self._prepare_paid_mojprop_signal_delivery()
        LedgerEntry.objects.create(
            order=self.order, payment_intent=None, entry_type="refund",
            amount=Decimal("29.90"), currency="USD",
            reference="mojprop-refund-gate-test",
        )
        client = Client()
        client.force_login(self.buyer)
        inbox = reverse("mojprop_signal_issue_list", kwargs={"item_id": self.item.pk})
        retrieve = reverse("mojprop_signal_retrieve",
                           kwargs={"item_id": self.item.pk, "issue_id": issue.pk})
        self.assertEqual(client.get(inbox, secure=True, HTTP_HOST="mojprop.top").status_code, 404)
        self.assertEqual(client.get(retrieve, secure=True, HTTP_HOST="mojprop.top").status_code, 404)

    @override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_SIGNAL_DELIVERY_ENABLED=True,
        ALLOWED_HOSTS=["mojprop.top"],
    )
    def test_mojprop_inbox_and_retrieval_deny_expired_subscription(self):
        from django.test import Client
        from django.urls import reverse

        _sub, issue, finalized = self._prepare_paid_mojprop_signal_delivery()
        client = Client()
        client.force_login(self.buyer)
        inbox = reverse("mojprop_signal_issue_list", kwargs={"item_id": self.item.pk})
        retrieve = reverse("mojprop_signal_retrieve",
                           kwargs={"item_id": self.item.pk, "issue_id": issue.pk})
        expired_at = finalized + timedelta(weeks=4, seconds=1)
        with patch("mpw_commerce.mojprop_signal_delivery_views.timezone",
                   SimpleNamespace(now=lambda: expired_at)):
            self.assertEqual(client.get(inbox, secure=True, HTTP_HOST="mojprop.top").status_code, 404)
            self.assertEqual(client.get(retrieve, secure=True, HTTP_HOST="mojprop.top").status_code, 404)


    def test_owner_revocation_is_audited_idempotent_and_blocks_access(self):
        sub, _issue, _finalized = self._prepare_paid_mojprop_signal_delivery()
        self.assertIsNotNone(subscription_access(self.buyer, self.item.pk))
        with self.assertRaises(SubscriptionRejected):
            revoke_subscription(sub.pk, self.other, "Unauthorized staff action")

        owner = get_user_model().objects.create_superuser(
            username="signal_subscription_owner", email="owner@example.test",
            password="unused-test-password",
        )
        revocation = revoke_subscription(
            sub.pk, owner, "Owner-approved permanent access termination after review",
        )
        repeated = revoke_subscription(
            sub.pk, owner, "A later duplicate request must not overwrite the original record",
        )
        self.assertEqual(repeated.pk, revocation.pk)
        self.assertEqual(revocation.reason,
                         "Owner-approved permanent access termination after review")
        with self.assertRaises(ValidationError):
            revocation.save()
        with self.assertRaises(ValidationError):
            revocation.delete()
        with self.assertRaises(ValidationError):
            SignalSubscriptionRevocation.objects.filter(pk=revocation.pk).update(reason="tampered")
        with self.assertRaises(ValidationError):
            SignalSubscriptionRevocation.objects.filter(pk=revocation.pk).delete()
        self.assertEqual(SignalSubscriptionRevocation.objects.filter(
            subscription=sub).count(), 1)
        self.assertEqual(AuditLog.objects.filter(
            action="signal_subscription.revoked", target_id=str(sub.pk)).count(), 1)
        self.assertIsNone(subscription_access(self.buyer, self.item.pk))

    def test_owner_revocation_requires_a_meaningful_reason(self):
        sub, _issue, _finalized = self._prepare_paid_mojprop_signal_delivery()
        owner = get_user_model().objects.create_superuser(
            username="signal_subscription_owner_reason", email="owner2@example.test",
            password="unused-test-password",
        )
        with self.assertRaises(SubscriptionRejected):
            revoke_subscription(sub.pk, owner, "too short")
        self.assertFalse(SignalSubscriptionRevocation.objects.filter(
            subscription=sub).exists())
        self.assertIsNotNone(subscription_access(self.buyer, self.item.pk))


    @override_settings(
        MPW_MOJPROP_CUSTOMER_HTTP_ENABLED=True,
        MPW_MOJPROP_SIGNAL_DELIVERY_ENABLED=True,
        ALLOWED_HOSTS=["mojprop.top", "example.com"],
    )
    def test_owner_revocation_blocks_all_buyer_signal_delivery_surfaces(self):
        from django.test import Client
        from django.urls import reverse
        from mpw_commerce.signal_research_delivery import private_research_html

        sub, issue, _finalized = self._prepare_paid_mojprop_signal_delivery()
        self.assertIn("XAUUSD", private_research_html(self.buyer, self.item.pk))
        client = Client()
        client.force_login(self.buyer)
        inbox = reverse("mojprop_signal_issue_list", kwargs={"item_id": self.item.pk})
        retrieve = reverse("mojprop_signal_retrieve", kwargs={
            "item_id": self.item.pk, "issue_id": issue.pk,
        })
        self.assertEqual(client.get(inbox, secure=True, HTTP_HOST="mojprop.top").status_code, 200)
        self.assertEqual(client.get(retrieve, secure=True, HTTP_HOST="mojprop.top").status_code, 200)
        owner = get_user_model().objects.create_superuser(
            username="signal_subscription_delivery_owner", email="owner3@example.test",
            password="unused-test-password",
        )
        revoke_subscription(sub.pk, owner,
                            "Owner revokes this subscription after documented policy review")
        self.assertIsNone(private_research_html(self.buyer, self.item.pk))
        self.assertEqual(client.get(inbox, secure=True, HTTP_HOST="mojprop.top").status_code, 404)
        self.assertEqual(client.get(retrieve, secure=True, HTTP_HOST="mojprop.top").status_code, 404)
