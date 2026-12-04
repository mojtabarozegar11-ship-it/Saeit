"""Five isolated MOJ PROP simulation models.

These models deliberately contain no relation to auth_user, legacy prop_firm
models, shared commerce tables, or the factory database.
"""

import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from .simulation_policy import SIMULATION_POLICY


class PropSimulationIdentity(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        BLOCKED = "blocked", "Blocked"
        PENDING = "pending", "Pending verification"

    provider = models.CharField(max_length=32, default="email")
    subject_key = models.CharField(max_length=160)
    email_digest = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["provider", "subject_key"], name="mp_sim_identity_provider_subject"),
            models.UniqueConstraint(fields=["email_digest"], name="mp_sim_identity_email_digest"),
        ]
        indexes = [
            models.Index(fields=["provider", "subject_key"], name="mp_sim_identity_subject"),
            models.Index(fields=["status", "-created_at"], name="mp_sim_identity_status"),
        ]


class PropSimulationInvoiceOwner(models.Model):
    identity = models.ForeignKey(
        PropSimulationIdentity, on_delete=models.PROTECT, related_name="invoice_owners"
    )
    invoice_ref = models.CharField(max_length=96, unique=True)
    buyer_email_digest = models.CharField(max_length=64)
    settlement_reference = models.CharField(max_length=128, blank=True)
    settlement_verified = models.BooleanField(default=False)
    contract_version = models.CharField(max_length=32)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["identity", "-created_at"], name="mp_sim_owner_identity"),
            models.Index(fields=["settlement_verified", "-created_at"], name="mp_sim_owner_settled"),
        ]

    def clean(self):
        super().clean()
        if self.identity_id and self.buyer_email_digest != self.identity.email_digest:
            raise ValidationError("Invoice owner email identity does not match")
        if self.settlement_verified and not self.settlement_reference:
            raise ValidationError("Settled invoice owner requires settlement reference")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class PropSimulationAccount(models.Model):
    class Kind(models.TextChoices):
        CHALLENGE = "challenge", "Challenge simulation"
        FUNDED_SIMULATION = "funded_simulation", "Funded-account simulation"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACTIVE = "active", "Active"
        PASSED = "passed", "Passed"
        BREACHED = "breached", "Breached"
        CLOSED = "closed", "Closed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    identity = models.ForeignKey(
        PropSimulationIdentity, on_delete=models.PROTECT, related_name="simulation_accounts"
    )
    invoice_owner = models.ForeignKey(
        PropSimulationInvoiceOwner, on_delete=models.PROTECT, related_name="simulation_accounts"
    )
    account_ref = models.CharField(max_length=96, unique=True)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    tier_index = models.PositiveSmallIntegerField(default=0)
    starting_capital_usd = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("1000.00")
    )
    policy_version = models.CharField(max_length=32, default=SIMULATION_POLICY.contract_version)
    opened_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(starting_capital_usd__gt=0),
                name="mp_sim_account_capital_positive",
            ),
            models.CheckConstraint(
                condition=Q(tier_index__gte=0) & Q(tier_index__lte=13),
                name="mp_sim_account_tier_range",
            )
        ]
        indexes = [
            models.Index(fields=["identity", "-created_at"], name="mp_sim_account_identity"),
            models.Index(fields=["kind", "status"], name="mp_sim_account_kind_status"),
        ]

    def clean(self):
        super().clean()
        if self.identity_id and self.invoice_owner_id:
            if self.identity_id != self.invoice_owner.identity_id:
                raise ValidationError("Simulation account identity does not match invoice owner")
        if self.invoice_owner_id and not self.invoice_owner.settlement_verified:
            raise ValidationError("Settled invoice owner required before simulation account")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class PropSimulationStageTransition(models.Model):
    """Immutable, one-level-at-a-time simulated promotion receipt."""

    account = models.ForeignKey(
        PropSimulationAccount,
        on_delete=models.PROTECT,
        related_name="stage_transitions",
    )
    transition_key = models.CharField(max_length=96)
    from_tier = models.PositiveSmallIntegerField()
    to_tier = models.PositiveSmallIntegerField()
    from_capital_usd = models.DecimalField(max_digits=18, decimal_places=2)
    to_capital_usd = models.DecimalField(max_digits=18, decimal_places=2)
    policy_version = models.CharField(max_length=32)
    performance_evidence_digest = models.CharField(max_length=64)
    capacity_evidence_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["account", "transition_key"],
                name="mp_sim_stage_account_key",
            ),
            models.CheckConstraint(
                condition=(
                    Q(from_tier__gte=0)
                    & Q(from_tier__lte=12)
                    & Q(to_tier__gte=1)
                    & Q(to_tier__lte=13)
                ),
                name="mp_sim_stage_tier_range",
            ),
            models.CheckConstraint(
                condition=(
                    Q(from_capital_usd__gt=0)
                    & Q(to_capital_usd__gt=0)
                ),
                name="mp_sim_stage_capital_positive",
            ),
        ]
        indexes = [
            models.Index(
                fields=["account", "-created_at"],
                name="mp_sim_stage_account_time",
            ),
            models.Index(
                fields=["policy_version", "-created_at"],
                name="mp_sim_stage_policy_time",
            ),
        ]

    def clean(self):
        super().clean()
        if self.to_tier != self.from_tier + 1:
            raise ValidationError("Simulation promotion must advance exactly one tier")
        if self.from_capital_usd <= 0 or self.to_capital_usd <= 0:
            raise ValidationError("Simulation tier capital must be positive")
        for value in (
            self.performance_evidence_digest,
            self.capacity_evidence_digest,
        ):
            if (
                type(value) is not str
                or len(value) != 64
                or any(char not in "0123456789abcdefABCDEF" for char in value)
            ):
                raise ValidationError("Evidence digest must be SHA-256")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class PropSimulationLoginChallenge(models.Model):
    class Purpose(models.TextChoices):
        LOGIN = "login", "Login"
        RECOVERY = "recovery", "Recovery"
        CHECKOUT = "checkout", "Verified pre-invoice email"

    identity = models.ForeignKey(
        PropSimulationIdentity, on_delete=models.PROTECT, related_name="login_challenges"
    )
    challenge_ref = models.CharField(max_length=96, unique=True)
    purpose = models.CharField(max_length=16, choices=Purpose.choices)
    code_digest = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(attempt_count__gte=0),
                name="mp_sim_login_attempts_nonnegative",
            )
        ]
        indexes = [
            models.Index(fields=["identity", "-created_at"], name="mp_sim_login_identity"),
            models.Index(fields=["expires_at", "consumed_at"], name="mp_sim_login_expiry"),
        ]


class PropSimulationEvent(models.Model):
    class EventType(models.TextChoices):
        EQUITY = "equity", "Equity mark"
        EXECUTION = "execution", "Execution"
        RISK = "risk", "Risk observation"
        STATUS = "status", "Status transition"

    account = models.ForeignKey(
        PropSimulationAccount, on_delete=models.PROTECT, related_name="events"
    )
    event_ref = models.CharField(max_length=160)
    sequence_no = models.PositiveBigIntegerField()
    event_type = models.CharField(max_length=16, choices=EventType.choices)
    source = models.CharField(max_length=64)
    occurred_at = models.DateTimeField(db_index=True)
    payload_digest = models.CharField(max_length=64)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["account", "event_ref"], name="mp_sim_event_account_ref"),
            models.UniqueConstraint(fields=["account", "sequence_no"], name="mp_sim_event_account_sequence"),
        ]
        indexes = [
            models.Index(fields=["account", "-occurred_at"], name="mp_sim_event_account_time"),
            models.Index(fields=["event_type", "-created_at"], name="mp_sim_event_type_created"),
        ]


class PropSimulationPayment(models.Model):
    """Dedicated fixed-amount TRX payment ledger on the isolated MOJ PROP DB."""

    class Status(models.TextChoices):
        AWAITING = "awaiting", "Awaiting payment"
        PAID = "paid", "Paid"
        REVIEW = "review", "Manual review"
        EXPIRED = "expired", "Expired"

    invoice_owner = models.OneToOneField(
        PropSimulationInvoiceOwner,
        on_delete=models.PROTECT,
        related_name="payment",
    )
    payment_ref = models.CharField(max_length=96, unique=True)
    product = models.CharField(max_length=48, default="MOJPROP-STARTER30")
    network = models.CharField(max_length=32, default="tron-mainnet")
    # One owner-approved receiving wallet is shared by all invoices. Invoice attribution
    # requires a cryptographically verified payer binding, collision checks and unique txids.
    recipient = models.CharField(max_length=64, unique=False)
    amount_sun = models.PositiveBigIntegerField(default=30_000_000)
    payer_hex41 = models.CharField(max_length=42, null=True, blank=True)
    wallet_proof_verified_at = models.DateTimeField(null=True, blank=True)
    wallet_proof_sender_hex41 = models.CharField(max_length=42, null=True, blank=True)
    issued_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    terms_acceptance_ref = models.CharField(max_length=128)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.AWAITING)
    txid = models.CharField(max_length=64, unique=True, null=True, blank=True)
    sender_hex41 = models.CharField(max_length=42, null=True, blank=True)
    solidified_block = models.PositiveBigIntegerField(null=True, blank=True)
    settled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_sun=30_000_000),
                name="mp_sim_payment_exact_30_trx",
            ),
            models.CheckConstraint(
                condition=Q(expires_at__gt=models.F("issued_at")),
                name="mp_sim_payment_expiry_after_issue",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "-created_at"], name="mp_sim_payment_status"),
            models.Index(fields=["payer_hex41", "status"], name="mp_sim_payment_payer"),
        ]

    def clean(self):
        super().clean()
        if self.amount_sun != 30_000_000:
            raise ValidationError("Starter30 payment must be exactly 30 TRX")
        if self.wallet_proof_verified_at is not None:
            if (
                not self.payer_hex41
                or self.wallet_proof_sender_hex41 != self.payer_hex41
            ):
                raise ValidationError("Wallet proof must match the invoice-bound payer")
        elif self.wallet_proof_sender_hex41:
            raise ValidationError("Wallet proof sender cannot exist without verification time")
        if self.invoice_owner_id and self.invoice_owner.settlement_verified and self.status != self.Status.PAID:
            raise ValidationError("Settled owner requires paid payment status")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class PropSimulationWalletProofNonce(models.Model):
    """Durable one-use TIP-191 challenge bound to one Starter30 invoice."""

    payment = models.ForeignKey(
        PropSimulationPayment,
        on_delete=models.PROTECT,
        related_name="wallet_proof_nonces",
    )
    challenge_ref = models.CharField(max_length=96, unique=True)
    nonce_digest = models.CharField(max_length=64, unique=True)
    sender_hex41 = models.CharField(max_length=42)
    message = models.TextField()
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["payment", "-created_at"],
                name="mp_sim_wallet_nonce_payment",
            ),
            models.Index(
                fields=["expires_at", "consumed_at"],
                name="mp_sim_wallet_nonce_expiry",
            ),
        ]


class PropSimulationRateLimitBucket(models.Model):
    """Atomic fixed-window throttle shared by every MojProp worker."""
    bucket_digest = models.CharField(max_length=64, unique=True)
    scope = models.CharField(max_length=40)
    window_started_at = models.DateTimeField()
    attempts = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["scope", "window_started_at"], name="mp_sim_rate_scope_window")]
        constraints = [models.CheckConstraint(condition=Q(attempts__gte=0), name="mp_sim_rate_attempts_nonnegative")]


class PropSimulationPayoutCommitment(models.Model):
    """Immutable 100% profit liability recorded after an independently verified pass."""

    class Status(models.TextChoices):
        PENDING_SETTLEMENT = "pending_settlement", "Pending treasury settlement"
        SETTLED = "settled", "Settled"
        BLOCKED = "blocked", "Blocked"
        DISPUTED = "disputed", "Disputed"

    account = models.OneToOneField(
        PropSimulationAccount,
        on_delete=models.PROTECT,
        related_name="payout_commitment",
    )
    realized_profit_usd = models.DecimalField(max_digits=18, decimal_places=2)
    trader_payout_usd = models.DecimalField(max_digits=18, decimal_places=2)
    payout_percent = models.PositiveSmallIntegerField(default=100)
    verification_ref = models.CharField(max_length=128, unique=True)
    beneficiary_digest = models.CharField(max_length=64)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.PENDING_SETTLEMENT,
    )
    settlement_reference = models.CharField(max_length=128, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    settled_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(realized_profit_usd__gt=0),
                name="mp_sim_payout_profit_positive",
            ),
            models.CheckConstraint(
                condition=Q(trader_payout_usd__gt=0),
                name="mp_sim_payout_amount_positive",
            ),
            models.CheckConstraint(
                condition=Q(payout_percent=100),
                name="mp_sim_payout_exactly_full",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "-created_at"], name="mp_sim_payout_status"),
            models.Index(fields=["account", "-created_at"], name="mp_sim_payout_account"),
        ]

    def clean(self):
        super().clean()
        if self.payout_percent != 100:
            raise ValidationError("Starter30 payout commitment must be exactly 100%")
        if self.realized_profit_usd != self.trader_payout_usd:
            raise ValidationError("Trader payout must equal 100% of realized profit")
        if len(self.beneficiary_digest) != 64:
            raise ValidationError("Beneficiary digest is required")
        if self.status == self.Status.SETTLED and not self.settlement_reference:
            raise ValidationError("Settled payout requires settlement reference")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

class PropSimulationFeedCursor(models.Model):
    """Durable, account-scoped provider sequence checkpoint.

    Cursor mutation is performed only by the authenticated feed-ingestion
    service while holding account and cursor row locks on the mojprop alias.
    This model alone does not attest a quote or authorize engine execution.
    """

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        QUARANTINED = "quarantined", "Quarantined"
        REVOKED = "revoked", "Provider key revoked"

    account = models.ForeignKey(
        PropSimulationAccount,
        on_delete=models.PROTECT,
        related_name="feed_cursors",
    )
    provider_id = models.CharField(max_length=64)
    symbol = models.CharField(max_length=32)
    key_id = models.CharField(max_length=96)
    last_provider_sequence = models.PositiveBigIntegerField(default=0)
    last_event_digest = models.CharField(max_length=64, blank=True)
    last_quote_at = models.DateTimeField(null=True, blank=True)
    last_ingested_at = models.DateTimeField(null=True, blank=True)
    policy_version = models.CharField(max_length=32)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    quarantine_reason = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["account", "provider_id", "symbol"],
                name="mp_sim_feed_cursor_scope",
            ),
            models.CheckConstraint(
                condition=Q(last_provider_sequence__gte=0),
                name="mp_sim_feed_cursor_seq_nonnegative",
            ),
        ]
        indexes = [
            models.Index(
                fields=["account", "status"],
                name="mp_sim_feed_cursor_status",
            ),
            models.Index(
                fields=["provider_id", "symbol", "status"],
                name="mp_sim_feed_cursor_provider",
            ),
        ]

    def clean(self):
        super().clean()
        if self.last_provider_sequence == 0:
            if self.last_event_digest or self.last_quote_at or self.last_ingested_at:
                raise ValidationError("Uninitialized feed cursor cannot contain event metadata")
        elif (
            len(self.last_event_digest) != 64
            or any(char not in "0123456789abcdef" for char in self.last_event_digest)
            or self.last_quote_at is None
            or self.last_ingested_at is None
        ):
            raise ValidationError("Initialized feed cursor requires digest and timestamps")
        if self.status == self.Status.QUARANTINED and not self.quarantine_reason:
            raise ValidationError("Quarantined feed cursor requires a reason")
        if self.status != self.Status.QUARANTINED and self.quarantine_reason:
            raise ValidationError("Only quarantined feed cursors may carry a quarantine reason")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)
