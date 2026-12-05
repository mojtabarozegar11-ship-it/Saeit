"""Order-level, provider-independent payment and fulfillment evidence.

No web routes or cron are enabled by including these models. The receiving
wallet is never asked to approve an order or sign a spending transaction.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class CommerceInvoice(models.Model):
    site_key = models.CharField(max_length=24, default="mojplaywin", db_index=True)
    class Status(models.TextChoices):
        AWAITING = "awaiting", "Awaiting blockchain verification"
        PAID = "paid", "Verified payment"
        EXPIRED = "expired", "Expired"
        REVIEW = "review", "Review required"

    order = models.OneToOneField(
        "core.Order", on_delete=models.PROTECT,
        related_name="mpw_commerce_invoice",
    )
    asset = models.CharField(max_length=3, choices=[("ETH","ETH"),("TRX","TRX")])
    network = models.CharField(max_length=32)
    recipient = models.CharField(max_length=100)
    class PayerBinding(models.TextChoices):
        SIGNED_WALLET = "signed_wallet", "Signed wallet ownership"
        GUEST_CHAIN_SENDER = "guest_chain_sender", "Sender derived from finalized chain evidence"

    payer_binding_mode = models.CharField(
        max_length=24, choices=PayerBinding.choices,
        default=PayerBinding.SIGNED_WALLET,
    )
    expected_sender = models.CharField(max_length=100, null=True, blank=True)
    amount_atomic = models.CharField(max_length=50)
    total_usd = models.DecimalField(max_digits=14, decimal_places=2)
    quote_usd_per_asset = models.DecimalField(max_digits=30, decimal_places=12)
    quote_source = models.CharField(max_length=32)
    quote_observed_at = models.DateTimeField()
    sender_challenge_id = models.CharField(max_length=128, null=True, blank=True)
    sender_signature_verified_at = models.DateTimeField(null=True, blank=True)
    issued_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.AWAITING,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["network","recipient","amount_atomic"],
                name="mpw_commerce_unique_native_amount",
            ),
            models.CheckConstraint(
                condition=Q(total_usd__gt=0),
                name="mpw_commerce_positive_usd",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        payer_binding_mode="signed_wallet",
                        expected_sender__isnull=False,
                        sender_challenge_id__isnull=False,
                        sender_signature_verified_at__isnull=False,
                    )
                    | Q(
                        payer_binding_mode="guest_chain_sender",
                        expected_sender__isnull=True,
                        sender_challenge_id__isnull=True,
                        sender_signature_verified_at__isnull=True,
                    )
                ),
                name="mpw_invoice_payer_binding_consistent",
            ),
        ]


class CommerceReceipt(models.Model):
    """Persist only an independently verified, finalized blockchain receipt."""
    invoice = models.OneToOneField(
        CommerceInvoice, on_delete=models.PROTECT,
        related_name="payment_receipt",
    )
    network = models.CharField(max_length=32)
    tx_hash = models.CharField(max_length=80)
    sender = models.CharField(max_length=100)
    recipient = models.CharField(max_length=100)
    amount_atomic = models.CharField(max_length=50)
    evidence_digest = models.CharField(max_length=64)
    backend = models.CharField(max_length=64)
    finalized_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["network","tx_hash"],
                name="mpw_commerce_unique_verified_tx",
            ),
        ]


class CommerceFulfillment(models.Model):
    """Durable, one-item-one-grant fulfillment outbox.

    'ready' is a buyer entitlement, NOT an exposed PDF URL.
    Service and subscription activations require separate idempotent adapters.
    Physical shipping requires a carrier/warehouse dispatch integration.
    """
    class Kind(models.TextChoices):
        DIGITAL = "digital", "Digital download"
        SUBSCRIPTION = "subscription", "Subscription"
        SERVICE = "service", "Service"
        PHYSICAL = "physical", "Physical goods"

    class Status(models.TextChoices):
        READY = "ready", "Digital entitlement ready"
        QUEUED = "queued", "Activation queued"
        DISPATCH = "awaiting_dispatch", "Shipment awaiting dispatch"
        COMPLETE = "complete", "Delivered"
        FAILED = "failed", "Retry required"

    item = models.OneToOneField(
        "core.OrderItem", on_delete=models.PROTECT,
        related_name="mpw_fulfillment",
    )
    kind = models.CharField(max_length=16, choices=Kind.choices)
    status = models.CharField(max_length=24, choices=Status.choices)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["status"],name="mpw_fulfill_status_idx"),
        ]


class BuyerWalletChallenge(models.Model):
    """Short-lived one-time wallet-link authorization for an authenticated buyer.

    This is a signed message only. It never authorizes fund transfers, spending
    allowances, merchant operations or order settlement.
    """
    site_key = models.CharField(max_length=24, default="mojplaywin", db_index=True)
    order = models.ForeignKey(
        "core.Order", on_delete=models.PROTECT,related_name="wallet_link_challenges",
    )
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="mpw_wallet_link_challenges",
    )
    asset = models.CharField(
        max_length=3, choices=[("ETH","ETH"),("TRX","TRX")],
    )
    sender_address = models.CharField(max_length=100)
    nonce = models.CharField(max_length=64,unique=True)
    issued_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    verified_at = models.DateTimeField(null=True,blank=True)
    used_at = models.DateTimeField(null=True,blank=True)
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)


class CommerceOrderRequest(models.Model):
    """Buyer-created cart with one UUID idempotency key and at most one order.

    This cannot mark an order paid; all coins use separate verified invoices.
    """
    site_key = models.CharField(max_length=24, default="mojplaywin", db_index=True)
    idempotency_key = models.UUIDField(unique=True)
    requested_product_id = models.PositiveBigIntegerField()
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="mpw_cart_requests",
    )
    order = models.OneToOneField(
        "core.Order", null=True, blank=True,
        on_delete=models.PROTECT, related_name="mpw_cart_request",
    )
    asset = models.CharField(
        max_length=3, choices=[("ETH", "ETH"), ("TRX", "TRX")],
    )
    created_at = models.DateTimeField(auto_now_add=True)


class SignalSubscription(models.Model):
    """Order-bound prepaid educational research terms; not a trading account.

    Tenant identity is frozen with the plan. An existing one-time digital item
    must never acquire this entitlement. Access is derived from the original
    server-settled receipt on every read.
    """
    site_key = models.CharField(max_length=24, default="mojplaywin", db_index=True)
    item = models.OneToOneField(
        "core.OrderItem", on_delete=models.PROTECT,
        related_name="mpw_signal_subscription",
    )
    plan_id = models.CharField(max_length=40)
    price_usd = models.DecimalField(max_digits=14, decimal_places=2)
    term_weeks = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(plan_id="education-weekly", term_weeks=1, price_usd="9.90")
                           | Q(plan_id="education-monthly", term_weeks=4, price_usd="29.90")
                           | Q(plan_id="education-quarterly", term_weeks=12, price_usd="79.90")),
                name="mpw_signal_fixed_terms_v1",
            ),
        ]


class SignalResearchIssue(models.Model):
    """Private dated research snapshot, not an order or delivery receipt."""
    agent = models.ForeignKey("core.Agent", on_delete=models.PROTECT)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    record_id = models.CharField(max_length=64, unique=True)
    record = models.JSONField()
    fingerprint = models.CharField(max_length=64, unique=True)
    source_sha256 = models.CharField(max_length=64)
    source_rights_reference = models.CharField(max_length=250)
    published_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["published_at"], name="mpw_signal_issue_date_idx"),
        ]



class MojPropSignalDelivery(models.Model):
    """Durable, buyer-scoped evidence that a MojProp issue was retrieved.

    Retrieval and explicit customer acknowledgement are separate facts.
    A GET creates/reuses this row but never sets acknowledged_at.
    """
    subscription = models.ForeignKey(
        SignalSubscription, on_delete=models.PROTECT,
        related_name="mojprop_deliveries",
    )
    issue = models.ForeignKey(
        SignalResearchIssue, on_delete=models.PROTECT,
        related_name="mojprop_deliveries",
    )
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="mojprop_signal_deliveries",
    )
    site_key = models.CharField(max_length=24, default="mojprop", db_index=True)
    retrieved_at = models.DateTimeField(null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["subscription", "issue"],
                name="mojprop_signal_delivery_once",
            ),
            models.CheckConstraint(
                condition=Q(site_key="mojprop"),
                name="mojprop_signal_delivery_tenant_only",
            ),
            models.CheckConstraint(
                condition=Q(acknowledged_at__isnull=True) | Q(retrieved_at__isnull=False),
                name="mojprop_signal_ack_requires_retrieval",
            ),
        ]
        indexes = [
            models.Index(fields=["buyer", "site_key", "created_at"],
                         name="mojprop_sig_deliv_buyer_idx"),
        ]


class SignalSubscriptionRevocationQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Subscription revocation records are immutable.")

    def delete(self):
        raise ValidationError("Subscription revocation records cannot be deleted.")


class SignalSubscriptionRevocationManager(models.Manager.from_queryset(
        SignalSubscriptionRevocationQuerySet)):
    pass


class SignalSubscriptionRevocation(models.Model):
    """Immutable owner decision that terminates one paid signal entitlement."""
    objects = SignalSubscriptionRevocationManager()
    subscription = models.OneToOneField(
        SignalSubscription, on_delete=models.PROTECT,
        related_name="revocation",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="signal_subscription_revocations",
    )
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["created_at"], name="signal_revoke_date_idx"),
        ]

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise ValidationError("Subscription revocation records are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Subscription revocation records cannot be deleted.")
