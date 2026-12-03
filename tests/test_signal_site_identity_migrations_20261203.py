"""Prove 0006/0007 preserve legacy MojPlayWin identity on existing rows."""
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone


class LegacyCommerceTenantMigrationTests(TransactionTestCase):
    reset_sequences = True

    def test_existing_commerce_rows_receive_legacy_mojplaywin_site_key(self):
        executor = MigrationExecutor(connection)
        latest_targets = executor.loader.graph.leaf_nodes()
        executor.migrate([("mpw_commerce", "0005_align_weekly_signal_terms")])

        try:
            old_apps = MigrationExecutor(connection).loader.project_state(
                [("mpw_commerce", "0005_align_weekly_signal_terms")]
            ).apps
            User = get_user_model()
            buyer = User.objects.create_user(username=f"migration-{uuid4().hex[:12]}")
            Order = old_apps.get_model("core", "Order")
            Product = old_apps.get_model("core", "Product")
            OrderItem = old_apps.get_model("core", "OrderItem")
            order = Order.objects.create(
                customer_id=buyer.pk, total=Decimal("29.90"), currency="USD",
                status="pending",
            )
            product = Product.objects.create(
                title="Legacy monthly signal plan", product_type="subscription",
                price=Decimal("29.90"), currency="USD", active=True, metadata={},
            )
            item = OrderItem.objects.create(
                order_id=order.pk, product_id=product.pk, quantity=1,
                unit_price=Decimal("29.90"), currency="USD",
            )

            now = timezone.now()
            expires = now + timedelta(minutes=10)
            Cart = old_apps.get_model("mpw_commerce", "CommerceOrderRequest")
            Challenge = old_apps.get_model("mpw_commerce", "BuyerWalletChallenge")
            Invoice = old_apps.get_model("mpw_commerce", "CommerceInvoice")
            Subscription = old_apps.get_model("mpw_commerce", "SignalSubscription")

            cart = Cart.objects.create(
                idempotency_key=uuid4(), requested_product_id=product.pk,
                buyer_id=buyer.pk, order_id=order.pk, asset="TRX",
            )
            challenge = Challenge.objects.create(
                order_id=order.pk, customer_id=buyer.pk, asset="TRX",
                sender_address="TLegacyBuyerAddress", nonce=uuid4().hex,
                issued_at=now, expires_at=expires,
            )
            invoice = Invoice.objects.create(
                order_id=order.pk, asset="TRX", network="tron-mainnet",
                recipient="TLegacyMerchantAddress",
                expected_sender="TLegacyBuyerAddress", amount_atomic="1000000",
                total_usd=Decimal("1.00"),
                quote_usd_per_asset=Decimal("1.000000000000"),
                quote_source="migration-test", quote_observed_at=now,
                sender_challenge_id=challenge.nonce,
                sender_signature_verified_at=now, issued_at=now,
                expires_at=expires,
            )
            subscription = Subscription.objects.create(
                item_id=item.pk, plan_id="education-monthly",
                price_usd=Decimal("29.90"), term_weeks=4,
            )

            MigrationExecutor(connection).migrate(
                [("mpw_commerce", "0007_signal_subscription_site_identity")]
            )
            new_apps = MigrationExecutor(connection).loader.project_state(
                [("mpw_commerce", "0007_signal_subscription_site_identity")]
            ).apps
            for model_name, row_id in (
                ("CommerceOrderRequest", cart.pk),
                ("BuyerWalletChallenge", challenge.pk),
                ("CommerceInvoice", invoice.pk),
                ("SignalSubscription", subscription.pk),
            ):
                with self.subTest(model=model_name):
                    migrated = new_apps.get_model("mpw_commerce", model_name)
                    self.assertEqual(
                        migrated.objects.get(pk=row_id).site_key, "mojplaywin"
                    )
        finally:
            MigrationExecutor(connection).migrate(latest_targets)
