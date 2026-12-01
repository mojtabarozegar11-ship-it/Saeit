"""MojProp-owned commerce records. No FK/M2M to core, MPW or Django auth."""
import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class TimestampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Buyer(TimestampedModel):
    """Tenant-local buyer identity; subject_id is opaque and never an auth FK."""
    subject_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    email_digest = models.CharField(max_length=64, blank=True, db_index=True)
    status = models.CharField(max_length=16, default="pending", choices=[("pending", "Pending"), ("active", "Active"), ("blocked", "Blocked")])
    contact_snapshot = models.JSONField(default=dict, blank=True)

    def clean(self):
        super().clean()
        if self.email_digest and (len(self.email_digest) != 64 or any(c not in "0123456789abcdef" for c in self.email_digest)):
            raise ValidationError({"email_digest": "Expected a lowercase SHA-256 digest."})


class CatalogProduct(TimestampedModel):
    sku = models.CharField(max_length=64, unique=True)
    title = models.CharField(max_length=240)
    product_type = models.CharField(max_length=32, choices=[("prop", "Prop challenge"), ("signal", "Research signals"), ("education", "Education"), ("report", "Report"), ("service", "Service")])
    price = models.DecimalField(max_digits=18, decimal_places=6)
    currency = models.CharField(max_length=12, default="TRX")
    terms_version = models.CharField(max_length=32)
    terms_snapshot = models.JSONField(default=dict)
    active = models.BooleanField(default=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(price__gt=0), name="mpc_product_price_pos")]


class Lead(TimestampedModel):
    buyer = models.ForeignKey(Buyer, null=True, blank=True, on_delete=models.PROTECT, related_name="leads")
    lead_ref = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    request_type = models.CharField(max_length=32)
    request_snapshot = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default="received", choices=[("received", "Received"), ("review", "Under review"), ("quoted", "Quoted"), ("closed", "Closed")])


class Quote(TimestampedModel):
    lead = models.ForeignKey(Lead, on_delete=models.PROTECT, related_name="quotes")
    quote_ref = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    amount = models.DecimalField(max_digits=18, decimal_places=6)
    currency = models.CharField(max_length=12)
    terms_version = models.CharField(max_length=32)
    terms_snapshot = models.JSONField(default=dict)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="mpc_quote_amount_pos")]


class Order(TimestampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        AWAITING = "awaiting_payment", "Awaiting payment"
        PAID = "paid", "Paid"
        CANCELLED = "cancelled", "Cancelled"
        REVIEW = "review", "Manual review"

    buyer = models.ForeignKey(Buyer, on_delete=models.PROTECT, related_name="orders")
    order_ref = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    idempotency_key = models.UUIDField(unique=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    currency = models.CharField(max_length=12)
    total = models.DecimalField(max_digits=18, decimal_places=6)
    terms_snapshot = models.JSONField(default=dict)
    placed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(total__gt=0), name="mpc_order_total_pos")]


class OrderLine(TimestampedModel):
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="lines")
    product = models.ForeignKey(CatalogProduct, on_delete=models.PROTECT, related_name="order_lines")
    quantity = models.PositiveIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=18, decimal_places=6)
    product_snapshot = models.JSONField(default=dict)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="mpc_line_qty_pos"), models.CheckConstraint(condition=Q(unit_price__gt=0), name="mpc_line_price_pos")]


class Invoice(TimestampedModel):
    class Status(models.TextChoices):
        AWAITING = "awaiting", "Awaiting finality"
        PAID = "paid", "Finalized payment"
        EXPIRED = "expired", "Expired"
        REVIEW = "review", "Manual review"

    order = models.OneToOneField(Order, on_delete=models.PROTECT, related_name="invoice")
    invoice_ref = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    network = models.CharField(max_length=32)
    asset = models.CharField(max_length=12)
    recipient = models.CharField(max_length=100)
    expected_sender = models.CharField(max_length=100)
    wallet_challenge_ref = models.UUIDField()
    amount_atomic = models.CharField(max_length=80)
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.AWAITING)


class ChainReceipt(models.Model):
    invoice = models.OneToOneField(Invoice, on_delete=models.PROTECT, related_name="receipt")
    network = models.CharField(max_length=32)
    txid = models.CharField(max_length=80)
    sender = models.CharField(max_length=100)
    recipient = models.CharField(max_length=100)
    amount_atomic = models.CharField(max_length=80)
    block_number = models.PositiveBigIntegerField()
    evidence_digest = models.CharField(max_length=64)
    verifier = models.CharField(max_length=64)
    finalized_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["network", "txid"], name="mpc_receipt_network_tx")]


class ImmutableLedgerQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Ledger entries are append-only; post a compensating entry.")

    def delete(self):
        raise ValidationError("Ledger entries cannot be deleted.")

    def bulk_create(self, *args, **kwargs):
        raise ValidationError("Use the validated append-only ledger service.")


class LedgerEntry(models.Model):
    objects = models.Manager.from_queryset(ImmutableLedgerQuerySet)()

    class EntryType(models.TextChoices):
        CREDIT = "credit", "Credit"
        DEBIT = "debit", "Debit"
        REVERSAL = "reversal", "Reversal"
        ADJUSTMENT = "adjustment", "Adjustment"

    buyer = models.ForeignKey(Buyer, on_delete=models.PROTECT, related_name="ledger_entries")
    order = models.ForeignKey(Order, null=True, blank=True, on_delete=models.PROTECT, related_name="ledger_entries")
    entry_ref = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    idempotency_key = models.CharField(max_length=128, unique=True)
    entry_type = models.CharField(max_length=16, choices=EntryType.choices)
    amount = models.DecimalField(max_digits=18, decimal_places=6)
    currency = models.CharField(max_length=12)
    source_ref = models.CharField(max_length=128)
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="mpc_ledger_amount_pos")]
        ordering = ["created_at", "id"]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Ledger entries are append-only; post a compensating entry.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Ledger entries cannot be deleted.")


class WalletChallenge(models.Model):
    buyer = models.ForeignKey(Buyer, on_delete=models.PROTECT, related_name="wallet_challenges")
    challenge_ref = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    network = models.CharField(max_length=32)
    address = models.CharField(max_length=100)
    nonce_digest = models.CharField(max_length=64, unique=True)
    message_digest = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    verified_at = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)


class WalletNonceClaim(models.Model):
    """One-time, invoice-bound wallet proof claim; separate from payment consumption."""
    challenge = models.OneToOneField(
        WalletChallenge, on_delete=models.PROTECT, related_name="nonce_claim"
    )
    invoice = models.OneToOneField(
        Invoice, on_delete=models.PROTECT, related_name="wallet_nonce_claim"
    )
    buyer = models.ForeignKey(
        Buyer, on_delete=models.PROTECT, related_name="wallet_nonce_claims"
    )
    nonce_digest = models.CharField(max_length=64, unique=True)
    claimed_at = models.DateTimeField()

class Entitlement(TimestampedModel):
    order_line = models.OneToOneField(OrderLine, on_delete=models.PROTECT, related_name="entitlement")
    buyer = models.ForeignKey(Buyer, on_delete=models.PROTECT, related_name="entitlements")
    entitlement_ref = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    kind = models.CharField(max_length=24, choices=[("simulation", "Simulation"), ("signals", "Signals"), ("education", "Education"), ("report", "Report"), ("service", "Service")])
    status = models.CharField(max_length=16, default="pending", choices=[("pending", "Pending"), ("active", "Active"), ("suspended", "Suspended"), ("expired", "Expired"), ("revoked", "Revoked")])
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    delivery_snapshot = models.JSONField(default=dict)

    def clean(self):
        super().clean()
        if self.order_line_id and self.buyer_id and self.order_line.order.buyer_id != self.buyer_id:
            raise ValidationError("Entitlement buyer must match the order buyer.")


class OutboxEvent(models.Model):
    event_ref = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    aggregate_type = models.CharField(max_length=64)
    aggregate_ref = models.CharField(max_length=128)
    event_type = models.CharField(max_length=64)
    idempotency_key = models.CharField(max_length=128, unique=True)
    payload = models.JSONField(default=dict)
    available_at = models.DateTimeField()
    processed_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    last_error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["processed_at", "available_at"], name="mpc_outbox_pending")]


class InboxEvent(models.Model):
    provider = models.CharField(max_length=64)
    external_event_id = models.CharField(max_length=160)
    payload_digest = models.CharField(max_length=64)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=24, default="received")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["provider", "external_event_id"], name="mpc_inbox_provider_event")]



class SignalPlan(TimestampedModel):
    code = models.CharField(max_length=48, unique=True)
    title = models.CharField(max_length=160)
    duration_days = models.PositiveSmallIntegerField()
    price = models.DecimalField(max_digits=18, decimal_places=6)
    currency = models.CharField(max_length=12)
    terms_version = models.CharField(max_length=32)
    active = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(duration_days__gt=0), name="mpc_signal_days_pos"),
            models.CheckConstraint(condition=Q(price__gt=0), name="mpc_signal_price_pos"),
        ]


class SignalSubscription(TimestampedModel):
    buyer = models.ForeignKey(Buyer, on_delete=models.PROTECT, related_name="signal_subscriptions")
    order_line = models.OneToOneField(OrderLine, on_delete=models.PROTECT, related_name="signal_subscription")
    plan = models.ForeignKey(SignalPlan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=16, default="pending", choices=[("pending", "Pending"), ("active", "Active"), ("suspended", "Suspended"), ("expired", "Expired"), ("revoked", "Revoked")])
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)

    def clean(self):
        super().clean()
        if self.order_line_id and self.buyer_id and self.order_line.order.buyer_id != self.buyer_id:
            raise ValidationError("Signal subscription buyer must match the paid order buyer.")
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError("Signal subscription end must follow its start.")


class ResearchIssue(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        REVIEW = "review", "Under review"
        PUBLISHED = "published", "Published"
        WITHDRAWN = "withdrawn", "Withdrawn"

    plan = models.ForeignKey(SignalPlan, on_delete=models.PROTECT, related_name="issues")
    issue_ref = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    version = models.PositiveIntegerField()
    headline = models.CharField(max_length=240)
    payload = models.JSONField(default=dict)
    source_digest = models.CharField(max_length=64)
    source_rights_reference = models.CharField(max_length=240)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["plan", "version"], name="mpc_issue_plan_version")]

    def clean(self):
        super().clean()
        if len(self.source_digest) != 64 or any(c not in "0123456789abcdef" for c in self.source_digest):
            raise ValidationError({"source_digest": "Expected lowercase SHA-256."})
        if self.status == self.Status.PUBLISHED and (not self.published_at or not self.source_rights_reference.strip()):
            raise ValidationError("Published research requires a publication time and source-rights evidence.")


class SignalDeliveryReceipt(models.Model):
    subscription = models.ForeignKey(SignalSubscription, on_delete=models.PROTECT, related_name="delivery_receipts")
    issue = models.ForeignKey(ResearchIssue, on_delete=models.PROTECT, related_name="delivery_receipts")
    delivery_ref = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    idempotency_key = models.CharField(max_length=128, unique=True)
    channel = models.CharField(max_length=32)
    recipient_subject = models.UUIDField()
    delivered_at = models.DateTimeField()
    evidence_digest = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["subscription", "issue"], name="mpc_delivery_once")]


class Starter30SimulationLink(TimestampedModel):
    """Immutable identity bridge; legacy IDs are scalar references, not cross-app FKs."""
    invoice = models.OneToOneField(Invoice, on_delete=models.PROTECT, related_name="starter30_simulation_link")
    order_line = models.OneToOneField(OrderLine, on_delete=models.PROTECT, related_name="starter30_simulation_link")
    legacy_invoice_ref = models.CharField(max_length=96, unique=True)
    legacy_invoice_owner_id = models.PositiveBigIntegerField(unique=True)
    legacy_payment_id = models.PositiveBigIntegerField(unique=True)
    adapter_version = models.PositiveSmallIntegerField(default=1)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(legacy_invoice_owner_id__gt=0), name="mpc_link_owner_id_pos"),
            models.CheckConstraint(condition=Q(legacy_payment_id__gt=0), name="mpc_link_payment_id_pos"),
            models.CheckConstraint(condition=Q(adapter_version__gt=0), name="mpc_link_version_pos"),
        ]

    def clean(self):
        super().clean()
        if self.invoice_id and self.order_line_id:
            invoice = self.invoice
            if invoice.order_id != self.order_line.order_id:
                raise ValidationError("Starter30 adapter line must belong to the canonical invoice order.")
            if self.order_line.product.sku != "mojprop-starter30":
                raise ValidationError("Starter30 adapter only accepts the Starter30 SKU.")
        if not self.legacy_invoice_ref.startswith("MOJPROP30-"):
            raise ValidationError({"legacy_invoice_ref": "Expected a legacy Starter30 simulation reference."})

    def save(self, *args, **kwargs):
        self.full_clean()
        alias = kwargs.get("using") or self._state.db or "mojprop"
        if self.pk and type(self).objects.using(alias).filter(pk=self.pk).exists():
            raise ValidationError("Starter30 identity mappings are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Starter30 identity mappings cannot be deleted.")