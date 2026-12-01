"""Architecture and fail-closed service tests for MojProp commerce."""
import uuid
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.apps import apps
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from django.utils.connection import ConnectionDoesNotExist
from unittest.mock import patch

from .models import Buyer, CatalogProduct, Invoice, LedgerEntry, Order, WalletChallenge, WalletNonceClaim
from .services import (PaymentEvidenceRejected, _delivery_receipt_payload_matches, claim_wallet_nonce_once, record_finalized_native_receipt, validate_invoice_receipt_match)


class MojPropModelBoundaryTests(SimpleTestCase):
    def test_models_have_no_cross_tenant_or_auth_relations(self):
        forbidden = {"core", "mpw_commerce", "auth"}
        for model in apps.get_app_config("mojprop_commerce").get_models():
            for field in model._meta.get_fields():
                remote = getattr(field, "remote_field", None)
                target = getattr(remote, "model", None)
                if target is not None and not isinstance(target, str):
                    self.assertNotIn(target._meta.app_label, forbidden)


class MojPropRouterTests(SimpleTestCase):
    @override_settings(DATABASE_ROUTERS=("config.mojprop_db_router.MojPropDatabaseRouter",))
    def test_router_routes_only_mojprop_commerce_models(self):
        from config.mojprop_db_router import MojPropDatabaseRouter
        from core.models import Product
        router = MojPropDatabaseRouter()
        self.assertEqual(router.db_for_read(Buyer), "mojprop")
        self.assertIsNone(router.db_for_read(Product))
        self.assertTrue(router.allow_relation(Buyer(), CatalogProduct()))
        self.assertFalse(router.allow_relation(Buyer(), Product()))
        self.assertFalse(router.allow_migrate("default", "mojprop_commerce", "buyer"))
        self.assertTrue(router.allow_migrate("mojprop", "mojprop_commerce", "buyer"))

    def test_commerce_models_fail_closed_when_tenant_alias_is_missing(self):
        from config.mojprop_db_router import MojPropDatabaseRouter
        router = MojPropDatabaseRouter()
        with override_settings(DATABASES={
            "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}
        }):
            with self.assertRaises(ImproperlyConfigured):
                router.db_for_read(Buyer)
            with self.assertRaises(ImproperlyConfigured):
                router.db_for_write(Buyer)

    def test_every_registered_commerce_model_is_routed_to_tenant_alias(self):
        from config.mojprop_db_router import MOJPROP_COMMERCE_MODEL_LABELS, MojPropDatabaseRouter
        models = tuple(apps.get_app_config("mojprop_commerce").get_models())
        adapter_model = apps.get_model("mojprop_commerce", "Starter30SimulationLink")
        legacy_commerce_models = tuple(model for model in models if model is not adapter_model)
        self.assertEqual(
            {m._meta.label_lower for m in legacy_commerce_models},
            set(MOJPROP_COMMERCE_MODEL_LABELS),
        )
        router = MojPropDatabaseRouter()
        for model in legacy_commerce_models:
            self.assertEqual(router.db_for_read(model), "mojprop")
            self.assertEqual(router.db_for_write(model), "mojprop")
            self.assertFalse(router.allow_migrate("default", model._meta.app_label, model._meta.model_name))
            self.assertTrue(router.allow_migrate("mojprop", model._meta.app_label, model._meta.model_name))


class MojPropLedgerTests(TestCase):
    databases = {"default", "mojprop"}

    def test_ledger_is_append_only(self):
        buyer = Buyer.objects.create()
        entry = LedgerEntry.objects.create(
            buyer=buyer, idempotency_key="unit-test-1", entry_type="credit",
            amount=Decimal("1"), currency="TRX", source_ref="test",
        )
        entry.amount = Decimal("2")
        with self.assertRaises(ValidationError):
            entry.save()
        with self.assertRaises(ValidationError):
            entry.delete()


@override_settings(DATABASE_ROUTERS=())
class MojPropPaymentServiceTests(TestCase):
    def test_wrong_database_alias_is_rejected(self):
        with self.assertRaises(PaymentEvidenceRejected):
            record_finalized_native_receipt(
                invoice_ref=uuid.uuid4(), network="tron-mainnet", txid="x",
                sender="Tsender", recipient="Treceiver", amount_atomic="30000000",
                block_number=1, evidence_digest="a" * 64, verifier="test",
                finalized_at=timezone.now(), using="default",
            )

    def test_caller_supplied_chain_fields_cannot_settle_invoice(self):
        with self.assertRaises(PaymentEvidenceRejected):
            record_finalized_native_receipt(
                invoice_ref=uuid.uuid4(), network="tron-mainnet", txid="fake-tx",
                sender="Tsender", recipient="Treceiver", amount_atomic="30000000",
                block_number=123, evidence_digest="a" * 64, verifier="claimed-verifier",
                finalized_at=timezone.now(), using="mojprop",
            )

    def test_receipt_requires_exact_invoice_and_verified_payer_binding(self):
        now = timezone.now()
        challenge_ref = uuid.uuid4()
        invoice = SimpleNamespace(
            network="tron-mainnet", recipient="Treceiver", expected_sender="Tsender",
            amount_atomic="30000000", wallet_challenge_ref=challenge_ref,
            expires_at=now + timedelta(minutes=5), status=Invoice.Status.AWAITING,
            order=SimpleNamespace(buyer_id=1),
        )
        challenge = SimpleNamespace(
            challenge_ref=challenge_ref, buyer_id=1, network="tron-mainnet", address="Tsender",
            verified_at=now, consumed_at=None, expires_at=now + timedelta(minutes=5),
        )
        validate_invoice_receipt_match(
            invoice=invoice, challenge=challenge, network="tron-mainnet", sender="Tsender",
            recipient="Treceiver", amount_atomic="30000000",
        )
        with self.assertRaises(PaymentEvidenceRejected):
            validate_invoice_receipt_match(
                invoice=invoice, challenge=challenge, network="tron-mainnet", sender="Tattacker",
                recipient="Treceiver", amount_atomic="30000000",
            )

    def test_wallet_challenge_from_another_buyer_is_rejected(self):
        now = timezone.now()
        challenge_ref = uuid.uuid4()
        invoice = SimpleNamespace(
            network="tron-mainnet", recipient="Treceiver", expected_sender="Tsender",
            amount_atomic="30000000", wallet_challenge_ref=challenge_ref,
            expires_at=now + timedelta(minutes=5), status=Invoice.Status.AWAITING,
            order=SimpleNamespace(buyer_id=1),
        )
        challenge = SimpleNamespace(
            challenge_ref=challenge_ref, buyer_id=2, network="tron-mainnet", address="Tsender",
            verified_at=now, consumed_at=None, expires_at=now + timedelta(minutes=5),
        )
        with self.assertRaises(PaymentEvidenceRejected):
            validate_invoice_receipt_match(
                invoice=invoice, challenge=challenge, network="tron-mainnet", sender="Tsender",
                recipient="Treceiver", amount_atomic="30000000",
            )

    def test_expired_invoice_is_rejected(self):
        now = timezone.now()
        challenge_ref = uuid.uuid4()
        invoice = SimpleNamespace(
            network="tron-mainnet", recipient="Treceiver", expected_sender="Tsender",
            amount_atomic="30000000", wallet_challenge_ref=challenge_ref,
            expires_at=now - timedelta(minutes=1), status=Invoice.Status.AWAITING,
            order=SimpleNamespace(buyer_id=1),
        )
        challenge = SimpleNamespace(
            challenge_ref=challenge_ref, buyer_id=1, network="tron-mainnet", address="Tsender",
            verified_at=now, consumed_at=None, expires_at=now + timedelta(minutes=5),
        )
        with self.assertRaises(PaymentEvidenceRejected):
            validate_invoice_receipt_match(
                invoice=invoice, challenge=challenge, network="tron-mainnet", sender="Tsender",
                recipient="Treceiver", amount_atomic="30000000",
            )

    def test_noncanonical_atomic_amount_is_rejected(self):
        now = timezone.now()
        challenge_ref = uuid.uuid4()
        invoice = SimpleNamespace(
            network="tron-mainnet", recipient="Treceiver", expected_sender="Tsender",
            amount_atomic="30000000", wallet_challenge_ref=challenge_ref,
            expires_at=now + timedelta(minutes=5), status=Invoice.Status.AWAITING,
            order=SimpleNamespace(buyer_id=1),
        )
        challenge = SimpleNamespace(
            challenge_ref=challenge_ref, buyer_id=1, network="tron-mainnet", address="Tsender",
            verified_at=now, consumed_at=None, expires_at=now + timedelta(minutes=5),
        )
        with self.assertRaises(PaymentEvidenceRejected):
            validate_invoice_receipt_match(
                invoice=invoice, challenge=challenge, network="tron-mainnet", sender="Tsender",
                recipient="Treceiver", amount_atomic="30_000_000",
            )

    def test_wallet_challenge_must_be_bound_to_invoice(self):
        now = timezone.now()
        invoice = SimpleNamespace(
            network="tron-mainnet", recipient="Treceiver", expected_sender="Tsender",
            amount_atomic="30000000", wallet_challenge_ref=uuid.uuid4(),
            expires_at=now + timedelta(minutes=5), status=Invoice.Status.AWAITING,
            order=SimpleNamespace(buyer_id=1),
        )
        challenge = SimpleNamespace(
            challenge_ref=uuid.uuid4(), buyer_id=1, network="tron-mainnet", address="Tsender",
            verified_at=now, consumed_at=None, expires_at=now + timezone.timedelta(minutes=5),
        )
        with self.assertRaises(PaymentEvidenceRejected):
            validate_invoice_receipt_match(
                invoice=invoice, challenge=challenge, network="tron-mainnet", sender="Tsender",
                recipient="Treceiver", amount_atomic="30000000",
            )

    def test_expired_wallet_challenge_is_rejected(self):
        now = timezone.now()
        challenge_ref = uuid.uuid4()
        invoice = SimpleNamespace(
            network="tron-mainnet", recipient="Treceiver", expected_sender="Tsender",
            amount_atomic="30000000", wallet_challenge_ref=challenge_ref,
            expires_at=now + timedelta(minutes=5), status=Invoice.Status.AWAITING,
            order=SimpleNamespace(buyer_id=1),
        )
        challenge = SimpleNamespace(
            challenge_ref=challenge_ref, buyer_id=1, network="tron-mainnet", address="Tsender",
            verified_at=now - timezone.timedelta(minutes=10), consumed_at=None,
            expires_at=now - timezone.timedelta(minutes=1),
        )
        with self.assertRaises(PaymentEvidenceRejected):
            validate_invoice_receipt_match(
                invoice=invoice, challenge=challenge, network="tron-mainnet", sender="Tsender",
                recipient="Treceiver", amount_atomic="30000000",
            )

    def test_unverified_wallet_challenge_is_rejected(self):
        now = timezone.now()
        challenge_ref = uuid.uuid4()
        invoice = SimpleNamespace(
            network="tron-mainnet", recipient="Treceiver", expected_sender="Tsender",
            amount_atomic="30000000", wallet_challenge_ref=challenge_ref,
            expires_at=now + timedelta(minutes=5), status=Invoice.Status.AWAITING,
            order=SimpleNamespace(buyer_id=1),
        )
        challenge = SimpleNamespace(
            challenge_ref=challenge_ref, buyer_id=1, network="tron-mainnet", address="Tsender",
            verified_at=None, consumed_at=None, expires_at=now + timezone.timedelta(minutes=5),
        )
        with self.assertRaises(PaymentEvidenceRejected):
            validate_invoice_receipt_match(
                invoice=invoice, challenge=challenge, network="tron-mainnet", sender="Tsender",
                recipient="Treceiver", amount_atomic="30000000",
            )


class MojPropSignalGateTests(SimpleTestCase):
    def test_signal_activation_requires_tenant_database(self):
        from .services import activate_signal_subscription
        with self.assertRaises(ValidationError):
            activate_signal_subscription(order_line_id=1, plan_code="weekly", starts_at=timezone.now(), using="default")

    def test_delivery_requires_tenant_database(self):
        from .services import record_signal_delivery
        with self.assertRaises(ValidationError):
            record_signal_delivery(
                subscription_id=1, issue_id=1, channel="portal",
                evidence_digest="a" * 64, idempotency_key="test",
                delivered_at=timezone.now(), using="default",
            )


class MojPropDeliveryIdempotencyTests(SimpleTestCase):
    def setUp(self):
        self.now = timezone.now()
        self.subject = uuid.uuid4()
        self.receipt = SimpleNamespace(
            subscription_id=7, issue_id=11, recipient_subject=self.subject,
            channel="portal", delivered_at=self.now, evidence_digest="a" * 64,
        )
        self.expected = dict(
            subscription_id=7, issue_id=11, recipient_subject=self.subject,
            channel="portal", delivered_at=self.now, evidence_digest="a" * 64,
        )

    def test_exact_delivery_retry_is_idempotent(self):
        self.assertTrue(_delivery_receipt_payload_matches(self.receipt, **self.expected))

    def test_changed_channel_is_not_idempotent(self):
        changed = dict(self.expected, channel="email")
        self.assertFalse(_delivery_receipt_payload_matches(self.receipt, **changed))

    def test_changed_delivery_evidence_is_not_idempotent(self):
        changed = dict(self.expected, evidence_digest="b" * 64)
        self.assertFalse(_delivery_receipt_payload_matches(self.receipt, **changed))

    def test_changed_recipient_is_not_idempotent(self):
        changed = dict(self.expected, recipient_subject=uuid.uuid4())
        self.assertFalse(_delivery_receipt_payload_matches(self.receipt, **changed))

    def test_changed_delivery_time_is_not_idempotent(self):
        changed = dict(self.expected, delivered_at=self.now + timedelta(seconds=1))
        self.assertFalse(_delivery_receipt_payload_matches(self.receipt, **changed))


class MojPropWalletNonceClaimTests(TestCase):
    databases = {"default", "mojprop"}

    def setUp(self):
        self.now = timezone.now()
        self.buyer = Buyer.objects.using("mojprop").create()
        self.order = Order.objects.using("mojprop").create(
            buyer=self.buyer,
            idempotency_key=uuid.uuid4(),
            currency="TRX",
            total=Decimal("30"),
            terms_snapshot={"version": "starter30-v1"},
            status=Order.Status.AWAITING,
        )
        self.challenge_ref = uuid.uuid4()
        self.nonce_digest = "a" * 64
        self.invoice = Invoice.objects.using("mojprop").create(
            order=self.order,
            network="tron-mainnet",
            asset="TRX",
            recipient="TMerchantAddress",
            expected_sender="TBuyerAddress",
            wallet_challenge_ref=self.challenge_ref,
            amount_atomic="30000000",
            expires_at=self.now + timedelta(minutes=5),
        )
        self.challenge = WalletChallenge.objects.using("mojprop").create(
            buyer=self.buyer,
            challenge_ref=self.challenge_ref,
            network="tron-mainnet",
            address="TBuyerAddress",
            nonce_digest=self.nonce_digest,
            message_digest="b" * 64,
            expires_at=self.now + timedelta(minutes=5),
        )

    def test_claim_is_invoice_bound_and_one_time(self):
        self.assertTrue(claim_wallet_nonce_once(self.nonce_digest, str(self.invoice.invoice_ref)))
        self.assertFalse(claim_wallet_nonce_once(self.nonce_digest, str(self.invoice.invoice_ref)))
        self.assertEqual(WalletNonceClaim.objects.using("mojprop").count(), 1)
        self.challenge.refresh_from_db(using="mojprop")
        self.assertIsNotNone(self.challenge.verified_at)
        # Payment settlement still needs the challenge; proof replay is tracked separately.
        self.assertIsNone(self.challenge.consumed_at)

    def test_claim_rejects_wrong_invoice_reference(self):
        self.assertFalse(claim_wallet_nonce_once(self.nonce_digest, str(uuid.uuid4())))
        self.assertEqual(WalletNonceClaim.objects.using("mojprop").count(), 0)

    def test_claim_rejects_expired_invoice(self):
        Invoice.objects.using("mojprop").filter(pk=self.invoice.pk).update(
            expires_at=self.now - timedelta(seconds=1)
        )
        self.assertFalse(claim_wallet_nonce_once(self.nonce_digest, str(self.invoice.invoice_ref)))
        self.assertEqual(WalletNonceClaim.objects.using("mojprop").count(), 0)

    def test_claim_rejects_wrong_buyer_binding(self):
        other_buyer = Buyer.objects.using("mojprop").create()
        WalletChallenge.objects.using("mojprop").filter(pk=self.challenge.pk).update(
            buyer=other_buyer
        )
        self.assertFalse(claim_wallet_nonce_once(self.nonce_digest, str(self.invoice.invoice_ref)))
        self.assertEqual(WalletNonceClaim.objects.using("mojprop").count(), 0)

    def test_claim_rejects_wrong_sender_binding(self):
        WalletChallenge.objects.using("mojprop").filter(pk=self.challenge.pk).update(
            address="TAttackerAddress"
        )
        self.assertFalse(claim_wallet_nonce_once(self.nonce_digest, str(self.invoice.invoice_ref)))
        self.assertEqual(WalletNonceClaim.objects.using("mojprop").count(), 0)

    def test_claim_rejects_wrong_database_alias(self):
        with self.assertRaises(PaymentEvidenceRejected):
            claim_wallet_nonce_once(self.nonce_digest, str(self.invoice.invoice_ref), using="default")

    def test_claim_rejects_malformed_invoice_reference(self):
        with self.assertRaises(PaymentEvidenceRejected):
            claim_wallet_nonce_once(self.nonce_digest, "not-a-uuid")


class MojPropPublicCatalogTests(TestCase):
    databases = {"default", "mojprop"}

    def test_public_catalog_returns_only_active_tenant_products(self):
        from django.urls import reverse
        CatalogProduct.objects.using("mojprop").create(
            sku="PUBLIC-SIGNAL-01", title="Research Signals",
            product_type="signal", price=Decimal("30"),
            currency="TRX", terms_version="signals-v1", active=True,
        )
        CatalogProduct.objects.using("mojprop").create(
            sku="HIDDEN-PROP-01", title="Unreleased Challenge",
            product_type="prop", price=Decimal("30"),
            currency="TRX", terms_version="prop-v1", active=False,
        )

        response = self.client.get(reverse("mojprop_commerce:catalog"))

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["purchasing_enabled"])
        self.assertEqual([item["sku"] for item in payload["catalog"]], ["PUBLIC-SIGNAL-01"])
        self.assertEqual(payload["catalog"][0]["price"], "30.000000")
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_public_catalog_is_get_only(self):
        from django.urls import reverse
        response = self.client.post(reverse("mojprop_commerce:catalog"), data={})
        self.assertEqual(response.status_code, 405)

    def test_public_catalog_never_falls_back_to_default_database(self):
        from django.urls import reverse
        # Simulate the dedicated alias disappearing at query time. The view
        # must fail closed and must never retry against the default database.
        with patch.object(
            CatalogProduct.objects,
            "using",
            side_effect=ConnectionDoesNotExist("mojprop"),
        ) as routed_manager:
            response = self.client.get(reverse("mojprop_commerce:catalog"))
        routed_manager.assert_called_once_with("mojprop")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "catalog_unavailable")
        self.assertEqual(response["Cache-Control"], "no-store")


class Starter30SimulationAdapterTests(TestCase):
    databases = {"default", "mojprop"}

    def setUp(self):
        from prop_firm.models import PropSimulationIdentity, PropSimulationInvoiceOwner, PropSimulationPayment
        from .models import OrderLine
        self.buyer = Buyer.objects.using("mojprop").create(email_digest="a" * 64)
        self.product = CatalogProduct.objects.using("mojprop").create(
            sku="mojprop-starter30", title="Starter30", product_type="prop",
            price=Decimal("30"), currency="TRX", terms_version="starter30-v1",
            terms_snapshot={"version": "starter30-v1"}, active=True,
        )
        self.order = Order.objects.using("mojprop").create(
            buyer=self.buyer, idempotency_key=uuid.uuid4(), status=Order.Status.AWAITING,
            currency="TRX", total=Decimal("30"), terms_snapshot={"version": "starter30-v1"},
        )
        self.line = OrderLine.objects.using("mojprop").create(
            order=self.order, product=self.product, quantity=1, unit_price=Decimal("30"),
            product_snapshot={"sku": "mojprop-starter30"},
        )
        self.invoice = Invoice.objects.using("mojprop").create(
            order=self.order, network="tron-mainnet", asset="TRX", recipient="T" + "R" * 33,
            expected_sender="T" + "S" * 33, wallet_challenge_ref=uuid.uuid4(),
            amount_atomic="30000000", expires_at=timezone.now() + timedelta(hours=24),
        )
        identity = PropSimulationIdentity.objects.using("mojprop").create(
            provider="email", subject_key="buyer-test", email_digest="a" * 64,
            status=PropSimulationIdentity.Status.ACTIVE,
        )
        self.owner = PropSimulationInvoiceOwner.objects.using("mojprop").create(
            identity=identity, invoice_ref="MOJPROP30-TEST-0001", buyer_email_digest="a" * 64,
            settlement_verified=False, contract_version="starter30-v1",
        )
        self.payment = PropSimulationPayment.objects.using("mojprop").create(
            invoice_owner=self.owner, payment_ref="PAY-TEST-0001", product="MOJPROP-STARTER30",
            network="tron-mainnet", recipient="T" + "R" * 33, amount_sun=30_000_000,
            issued_at=timezone.now(), expires_at=timezone.now() + timedelta(hours=24),
            terms_acceptance_ref="starter30-v1", status=PropSimulationPayment.Status.AWAITING,
        )

    def test_adapter_creates_explicit_mapping_and_is_idempotent(self):
        from .models import Starter30SimulationLink
        from .services import create_starter30_simulation_link
        first = create_starter30_simulation_link(
            invoice_ref=self.invoice.invoice_ref,
            legacy_invoice_owner_id=self.owner.pk, legacy_payment_id=self.payment.pk,
        )
        second = create_starter30_simulation_link(
            invoice_ref=str(self.invoice.invoice_ref),
            legacy_invoice_owner_id=self.owner.pk, legacy_payment_id=self.payment.pk,
        )
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Starter30SimulationLink.objects.using("mojprop").count(), 1)
        self.assertEqual(first.legacy_invoice_ref, self.owner.invoice_ref)
        self.assertEqual(first.order_line_id, self.line.pk)
        first.legacy_invoice_ref = "MOJPROP30-CHANGED"
        with self.assertRaises(ValidationError):
            first.save()

    def test_adapter_rejects_noncanonical_legacy_reference_as_invoice(self):
        from .services import PaymentEvidenceRejected, create_starter30_simulation_link
        with self.assertRaises(PaymentEvidenceRejected):
            create_starter30_simulation_link(
                invoice_ref=self.owner.invoice_ref,
                legacy_invoice_owner_id=self.owner.pk, legacy_payment_id=self.payment.pk,
            )

    def test_adapter_rejects_payment_for_another_owner(self):
        from prop_firm.models import PropSimulationIdentity, PropSimulationInvoiceOwner, PropSimulationPayment
        from .services import PaymentEvidenceRejected, create_starter30_simulation_link
        identity = PropSimulationIdentity.objects.using("mojprop").create(
            provider="email", subject_key="other-buyer", email_digest="b" * 64,
        )
        other_owner = PropSimulationInvoiceOwner.objects.using("mojprop").create(
            identity=identity, invoice_ref="MOJPROP30-TEST-0002", buyer_email_digest="b" * 64,
            contract_version="starter30-v1",
        )
        with self.assertRaises(PaymentEvidenceRejected):
            create_starter30_simulation_link(
                invoice_ref=self.invoice.invoice_ref,
                legacy_invoice_owner_id=other_owner.pk, legacy_payment_id=self.payment.pk,
            )

    def test_adapter_rejects_nonawaiting_invoice(self):
        from .services import PaymentEvidenceRejected, create_starter30_simulation_link
        self.invoice.status = Invoice.Status.PAID
        self.invoice.save(using="mojprop", update_fields=["status", "updated_at"])
        with self.assertRaises(PaymentEvidenceRejected):
            create_starter30_simulation_link(
                invoice_ref=self.invoice.invoice_ref,
                legacy_invoice_owner_id=self.owner.pk, legacy_payment_id=self.payment.pk,
            )

    def test_adapter_rejects_recipient_mismatch(self):
        from .services import PaymentEvidenceRejected, create_starter30_simulation_link
        self.payment.recipient = "T" + "X" * 33
        self.payment.save(using="mojprop", update_fields=["recipient", "updated_at"])
        with self.assertRaises(PaymentEvidenceRejected):
            create_starter30_simulation_link(
                invoice_ref=self.invoice.invoice_ref,
                legacy_invoice_owner_id=self.owner.pk, legacy_payment_id=self.payment.pk,
            )

    def test_adapter_rejects_buyer_identity_mismatch(self):
        from .services import PaymentEvidenceRejected, create_starter30_simulation_link
        self.buyer.email_digest = "c" * 64
        self.buyer.save(using="mojprop", update_fields=["email_digest", "updated_at"])
        with self.assertRaises(PaymentEvidenceRejected):
            create_starter30_simulation_link(
                invoice_ref=self.invoice.invoice_ref,
                legacy_invoice_owner_id=self.owner.pk, legacy_payment_id=self.payment.pk,
            )