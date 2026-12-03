"""Live, isolated Starter30 native-TRX checkout and settlement.

The route is English-only and uses only the dedicated mojprop database.
It accepts exactly 30 TRX, verifies a submitted transaction through two
independent SolidityNode providers, and grants a simulated account only inside
one database transaction after both proofs agree. Every new invoice requires a payer wallet address and a server-verified TIP-191 signature before any transfer can be credited. All invoices use the owner's single receive-only address.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import hashlib
import hmac
import secrets
import string

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from config.mojprop_db_router import MOJPROP_DB_ALIAS
from prop_firm.models import (
    PropSimulationAccount,
    PropSimulationIdentity,
    PropSimulationInvoiceOwner,
    PropSimulationPayment,
    PropSimulationPayerClaim,
)
from prop_firm.simulation_identity_adapter import (
    IdentityAdapterClosed,
    _identity_keys,
    normalize_email,
    register_identity,
)
from prop_firm.starter30_receiver_pool import (
    InvoiceAttributionUnavailable,
    attested_receivers,
    require_payment_binding,
)
from prop_firm.simulation_policy import SIMULATION_POLICY
from services.mojprop_starter30_tron_settlement import (
    NATIVE_AMOUNT_SUN,
    PRODUCT,
    _hex_recipient,
)
from services.mpw_tron_independent_solidified_rpc import (
    RpcProvider,
    hex_to_tron_address,
    query_solidified_transfer,
    verify_distinct_provider_config,
)
from services.mpw_trx_walletless_core import PaymentHold
from services.mojtaba_tron_owner_receiver import approved_recipient

NETWORK = "tron-mainnet"
TERMS_REF = SIMULATION_POLICY.contract_version  # Immutable new invoice policy identifier.
_RELEASE_FLAGS = (
    "MPW_MOJPROP_PRODUCTION_RELEASE_APPROVED",
    "MPW_MOJPROP_TRX_RELEASE_ENABLED",
    "MPW_MOJPROP_TRX_RPC_ATTESTED",
    # Independent commercial evidence: generic switches and RPC setup alone
    # never authorize collection of a customer fee.
    "MPW_MOJPROP_SELLER_ELIGIBILITY_VERIFIED",
    "MPW_MOJPROP_INVOICE_CUSTODY_VERIFIED",
    "MPW_MOJPROP_REWARD_RESERVE_VERIFIED",
    "MPW_MOJPROP_REWARD_SETTLEMENT_RAIL_VERIFIED",
    "MPW_MOJPROP_DELIVERY_RECOVERY_VERIFIED",
)


class Starter30ReleaseClosed(RuntimeError):
    pass


class Starter30PaymentRejected(ValueError):
    pass


def release_is_open() -> bool:
    return (
        getattr(settings, "MPW_MOJPROP_DB_ALIAS_ENABLED", False) is True
        and getattr(settings, "MPW_MOJPROP_DEPLOYMENT_ENV", "") == "production"
        and all(getattr(settings, name, False) is True for name in _RELEASE_FLAGS)
    )


def require_release() -> None:
    if not release_is_open():
        raise Starter30ReleaseClosed("Starter30 payment release is not enabled")


def _provider_pair() -> tuple[RpcProvider, RpcProvider]:
    require_release()
    first = RpcProvider(
        source_id=getattr(settings, "MPW_MOJPROP_RPC_A_SOURCE_ID", ""),
        operator_id=getattr(settings, "MPW_MOJPROP_RPC_A_OPERATOR_ID", ""),
        endpoint=getattr(settings, "MPW_MOJPROP_RPC_A_ENDPOINT", ""),
        api_key=getattr(settings, "MPW_MOJPROP_RPC_A_API_KEY", ""),
    )
    second = RpcProvider(
        source_id=getattr(settings, "MPW_MOJPROP_RPC_B_SOURCE_ID", ""),
        operator_id=getattr(settings, "MPW_MOJPROP_RPC_B_OPERATOR_ID", ""),
        endpoint=getattr(settings, "MPW_MOJPROP_RPC_B_ENDPOINT", ""),
        api_key=getattr(settings, "MPW_MOJPROP_RPC_B_API_KEY", ""),
    )
    verify_distinct_provider_config(first, second)
    return first, second


def _token(prefix: str) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return prefix + "".join(secrets.choice(alphabet) for _ in range(20))


def _payer_hex(raw: str) -> str:
    try:
        value = _hex_recipient(raw)
    except (ValueError, TypeError, OverflowError) as exc:
        raise Starter30PaymentRejected("valid TRON wallet address is required") from exc
    if value == _hex_recipient(approved_recipient()):
        raise Starter30PaymentRejected("payer wallet must differ from the receiving wallet")
    return value


def _payer_claim_digest(*, payer_hex41: str, recipient: str) -> str:
    """Return a keyed digest for one canonical payer/receiver pair."""
    secret = str(getattr(settings, "MPW_MOJPROP_IDENTITY_DIGEST_SECRET", "") or "")
    if not secret:
        raise Starter30PaymentRejected("payer-claim integrity key is unavailable")
    canonical = (
        "mojprop:starter30:payer-claim:v1:"
        + payer_hex41.lower()
        + ":"
        + _hex_recipient(recipient).lower()
    )
    return hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def _lock_payer_claim(*, payer_hex41: str, recipient: str, now, existing_payment=None):
    """Serialize invoices for a payer/receiver pair on a durable unique row.

    get_or_create handles the concurrent first insert through the unique
    digest constraint; the subsequent SELECT FOR UPDATE serializes all
    issuers on the row, including workers that arrived at the same time.
    """
    digest = _payer_claim_digest(payer_hex41=payer_hex41, recipient=recipient)
    manager = PropSimulationPayerClaim.objects.using(MOJPROP_DB_ALIAS)
    claim, _created = manager.get_or_create(claim_digest=digest)
    claim = manager.select_for_update().select_related("active_payment").get(pk=claim.pk)
    active = claim.active_payment
    if (
        active is not None
        and claim.active_until is not None
        and claim.active_until > now
        and active.expires_at > now
        and active.status in (
            PropSimulationPayment.Status.AWAITING,
            PropSimulationPayment.Status.REVIEW,
        )
    ):
        if existing_payment is not None and active.pk == existing_payment.pk:
            return claim
        raise Starter30PaymentRejected(
            "this sending wallet already has an active invoice; finish it or wait for expiry"
        )

    # Cover invoices created before this serialization table existed. The
    # settlement-time overlap guard remains as a second, fail-closed defense.
    legacy = (
        PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS)
        .filter(
            payer_hex41=payer_hex41,
            recipient=recipient,
            status__in=(
                PropSimulationPayment.Status.AWAITING,
                PropSimulationPayment.Status.REVIEW,
            ),
            expires_at__gt=now,
        )
    )
    if existing_payment is not None:
        legacy = legacy.exclude(pk=existing_payment.pk)
    if legacy.exists():
        raise Starter30PaymentRejected(
            "an earlier invoice for this sending wallet is still active; contact support if it is not yours"
        )

    if existing_payment is not None:
        if (
            existing_payment.payer_hex41 != payer_hex41
            or existing_payment.recipient != recipient
            or existing_payment.status != PropSimulationPayment.Status.AWAITING
            or existing_payment.expires_at <= now
        ):
            raise Starter30PaymentRejected("existing invoice cannot hold this payer claim")
        claim.active_payment = existing_payment
        claim.active_until = existing_payment.expires_at
    else:
        claim.active_payment = None
        claim.active_until = None
    claim.save(using=MOJPROP_DB_ALIAS, update_fields=["active_payment", "active_until", "updated_at"])
    return claim


def _release_payer_claim(payment: PropSimulationPayment, *, now) -> None:
    """Release only the claim still pointing at this exact settled invoice."""
    if not payment.payer_hex41:
        return
    secret = str(getattr(settings, "MPW_MOJPROP_IDENTITY_DIGEST_SECRET", "") or "")
    if not secret:
        # The immutable active_until remains a safe expiry fallback.
        return
    digest = _payer_claim_digest(
        payer_hex41=payment.payer_hex41, recipient=payment.recipient
    )
    PropSimulationPayerClaim.objects.using(MOJPROP_DB_ALIAS).filter(
        claim_digest=digest, active_payment_id=payment.pk
    ).update(active_payment=None, active_until=None, updated_at=now)


@dataclass(frozen=True)
class IssuedStarter30Invoice:
    payment_ref: str
    invoice_ref: str
    recipient: str
    amount_sun: int
    expires_at: object


def verify_pre_invoice_configuration() -> None:
    """Reject new invoices unless RPC, contract, reward and schema gates pass.

    This checks local configuration and performs read-only isolated payment
    table UNIQUE-index introspection. It is NOT live RPC connectivity, verified
    cash custody, a buyer transfer, full database backup or a payout receipt.
    """
    require_release()
    try:
        _provider_pair()
        # Confirm the owner's one-wallet attestation as well as its checksum.
        receivers = attested_receivers()
        if receivers != (approved_recipient(),):
            raise InvoiceAttributionUnavailable("exactly one owner receiver is required")
        _hex_recipient(receivers[0])
        # The owner has explicitly chosen not to require mailbox OTP for
        # checkout. Keep strict email syntax/digest binding below; recovery and
        # delivery must not treat an unverified address as proof of ownership.
    except (PaymentHold, ValueError, TypeError) as exc:
        raise Starter30PaymentRejected(
            "TRON verification configuration is unavailable; no invoice may be issued"
        ) from exc
    # A configured TRON receiver and working RPCs do not prove 100%-of-profit
    # payout capability. No NEW invoice is allowed until the actual evaluator,
    # immutable owner terms and externally verified cash reserve/rail all match.
    # Historical invoices are handled by separate reconciliation, not this gate.
    from prop_firm.starter30_paid_admission import (
        require_paid_admission_readiness,
        require_live_unique_invoice_recipient_schema,
        require_live_isolated_migration_lineage,
    )
    require_paid_admission_readiness()
    require_live_unique_invoice_recipient_schema()
    require_live_isolated_migration_lineage()


def issue_invoice(
    *, email: str, payer_address: str | None = None,
    terms_accepted: bool, email_proof: str = "",
) -> IssuedStarter30Invoice:
    """Allocate an invoice at the single owner-approved receive-only address.

    A payer address is mandatory. A signed TIP-191 challenge must be verified
    after invoice issuance and before any transfer may be credited. The
    normalized email digest binds repeat invoices and records.

    The email identity row is locked to make repeat issuance idempotent across
    sessions. The single receive-only address is shared; settlement attribution
    depends on the signed payer binding, collision guard and unique txid.
    """
    require_release()
    if terms_accepted is not True:
        raise Starter30PaymentRejected("simulation disclosure must be accepted")
    verify_pre_invoice_configuration()
    # Reserve the invoice first, then require a fresh server-issued,
    # invoice-bound signature before the page reveals payment instructions.
    # Wallet connection/address binding is mandatory for every new invoice.
    # The non-transfer signature is verified after invoice issuance and before
    # the customer is instructed to send the exact amount.
    # ``email_proof`` remains in the signature for compatibility with older
    # clients, but the owner policy no longer requires mailbox OTP at checkout.
    if type(payer_address) is not str or not payer_address.strip():
        raise Starter30PaymentRejected(
            "connect your TRON wallet and provide its sending address before invoice issuance"
        )
    payer_hex41 = _payer_hex(payer_address.strip())
    try:
        receivers = attested_receivers()
        if receivers != (approved_recipient(),):
            raise InvoiceAttributionUnavailable("exactly one owner receiver is required")
        recipient = receivers[0]
        _hex_recipient(recipient)
    except (ValueError, TypeError, OverflowError) as exc:
        raise Starter30PaymentRejected("owner-approved receive wallet is unavailable") from exc
    try:
        normalized = normalize_email(email)
        identity_id = register_identity(normalized)
    except IdentityAdapterClosed as exc:
        raise Starter30PaymentRejected("valid email is required") from exc
    subject_key, email_digest = _identity_keys(normalized)
    for _ in range(1):
        try:
            with transaction.atomic(using=MOJPROP_DB_ALIAS):
                # Lock the identity so retries reuse one pending invoice.
                identity = (
                    PropSimulationIdentity.objects.using(MOJPROP_DB_ALIAS)
                    .select_for_update()
                    .get(pk=identity_id, provider="email", subject_key=subject_key)
                )
                if (
                    identity.email_digest != email_digest
                    or identity.status == PropSimulationIdentity.Status.BLOCKED
                ):
                    raise Starter30PaymentRejected("email identity is unavailable")
                now = timezone.now()
                # A retried checkout for the same verified email reuses exactly
                # one non-expired pending invoice; no new address is burned.
                previous = (
                    PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS)
                    .filter(
                        invoice_owner__identity_id=identity.pk,
                        status=PropSimulationPayment.Status.AWAITING,
                        expires_at__gt=now,
                    )
                    .select_related("invoice_owner")
                    .order_by("-issued_at")
                    .first()
                )
                if previous is not None:
                    # Never reuse a prior-policy invoice for a new v2 customer.
                    if (
                        previous.invoice_owner.contract_version != TERMS_REF
                        or previous.terms_acceptance_ref != TERMS_REF
                    ):
                        raise Starter30PaymentRejected(
                            "previous invoice has a different immutable contract; contact support"
                        )
                    if previous.recipient != recipient:
                        raise Starter30PaymentRejected("previous invoice requires support")
                    if (previous.payer_hex41 or None) != payer_hex41:
                        raise Starter30PaymentRejected(
                            "existing invoice sending-wallet option differs; contact support"
                        )
                    _lock_payer_claim(
                        payer_hex41=payer_hex41,
                        recipient=recipient,
                        now=now,
                        existing_payment=previous,
                    )
                    return IssuedStarter30Invoice(
                        previous.payment_ref,
                        previous.invoice_owner.invoice_ref,
                        previous.recipient,
                        previous.amount_sun,
                        previous.expires_at,
                    )
                if payer_hex41 and payer_hex41 == _hex_recipient(recipient):
                    raise Starter30PaymentRejected("payer wallet cannot be invoice receiving wallet")
                payer_claim = _lock_payer_claim(
                    payer_hex41=payer_hex41,
                    recipient=recipient,
                    now=now,
                )
                invoice_ref = _token("MOJPROP30-")
                payment_ref = _token("PAY-")
                expires_at = now + timedelta(hours=24)
                owner = PropSimulationInvoiceOwner.objects.using(MOJPROP_DB_ALIAS).create(
                    identity=identity,
                    invoice_ref=invoice_ref,
                    buyer_email_digest=email_digest,
                    settlement_verified=False,
                    contract_version=TERMS_REF,
                )
                payment = PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS).create(
                    invoice_owner=owner,
                    payment_ref=payment_ref,
                    product=PRODUCT,
                    network=NETWORK,
                    recipient=recipient,
                    amount_sun=NATIVE_AMOUNT_SUN,
                    payer_hex41=payer_hex41,
                    issued_at=now,
                    expires_at=expires_at,
                    terms_acceptance_ref=TERMS_REF,
                    status=PropSimulationPayment.Status.AWAITING,
                )
                payer_claim.active_payment = payment
                payer_claim.active_until = expires_at
                payer_claim.save(
                    using=MOJPROP_DB_ALIAS,
                    update_fields=["active_payment", "active_until", "updated_at"],
                )
                return IssuedStarter30Invoice(
                    payment_ref, invoice_ref, recipient, NATIVE_AMOUNT_SUN, expires_at
                )
        except IntegrityError:
            # Roll back a concurrent identity/payment conflict. Never
            # silently create duplicate invoice or entitlement records.
            continue
        except ValidationError as exc:
            errors = getattr(exc, "error_dict", {})
            if set(errors) == {"recipient"} and all(
                getattr(error, "code", None) == "unique"
                for error in errors.get("recipient", ())
            ):
                # Model.full_clean checks the uniqueness constraint before the
                # DB insert. A losing allocator must retry, not return HTTP 500.
                continue
            raise Starter30PaymentRejected("invoice validation failed") from exc
        except InvoiceAttributionUnavailable as exc:
            raise Starter30PaymentRejected(str(exc)) from exc
    raise Starter30PaymentRejected(
        "invoice could not be safely committed; retry later"
    )


def settle_invoice(*, invoice_ref: str, txid: str) -> dict:
    require_release()
    try:
        first, second = _provider_pair()
    except (PaymentHold, ValueError, TypeError) as exc:
        raise Starter30PaymentRejected(
            "Independent TRON verification configuration is unavailable"
        ) from exc
    try:
        transfer_a = query_solidified_transfer(first, txid)
        transfer_b = query_solidified_transfer(second, txid)
    except Exception as exc:
        raise Starter30PaymentRejected("transaction could not be solidified by both providers") from exc
    if (
        transfer_a.tx_hash != transfer_b.tx_hash
        or transfer_a.network != NETWORK
        or transfer_b.network != NETWORK
        or transfer_a.sender != transfer_b.sender
        or transfer_a.recipient != transfer_b.recipient
        or transfer_a.amount_sun != transfer_b.amount_sun
        or transfer_a.block_time != transfer_b.block_time
        or transfer_a.solidified is not True
        or transfer_b.solidified is not True
    ):
        raise Starter30PaymentRejected("two provider proofs disagree")
    if transfer_a.amount_sun != NATIVE_AMOUNT_SUN:
        raise Starter30PaymentRejected("exact 30 native TRX transfer is required")
    outcome = _settle_verified_invoice(invoice_ref=invoice_ref, transfer_a=transfer_a)
    if outcome is _EXPIRED_INVOICE:
        raise Starter30PaymentRejected("invoice has expired")
    return outcome


_EXPIRED_INVOICE = object()


def _settle_verified_invoice(*, invoice_ref: str, transfer_a):
    """Commit expiry before error; keep all other settlement work atomic."""
    with transaction.atomic(using=MOJPROP_DB_ALIAS):
        payment = (
            PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS)
            .select_for_update()
            .select_related("invoice_owner", "invoice_owner__identity")
            .get(invoice_owner__invoice_ref=invoice_ref)
        )
        # An on-chain txid is public. Only the exclusive invoice recipient
        # identifies which buyer's invoice this transfer actually pays.
        try:
            require_payment_binding(
                recorded_recipient=payment.recipient,
                onchain_recipient=transfer_a.recipient,
            )
        except InvoiceAttributionUnavailable as exc:
            raise Starter30PaymentRejected(str(exc)) from exc
        now = timezone.now()  # sample clock only AFTER the locked row is acquired
        if payment.status == PropSimulationPayment.Status.PAID:
            if payment.txid == transfer_a.tx_hash:
                return _paid_result(payment)
            raise Starter30PaymentRejected("invoice is already settled")
        if payment.status not in (
            PropSimulationPayment.Status.AWAITING,
            PropSimulationPayment.Status.EXPIRED,
        ):
            raise Starter30PaymentRejected("invoice is not awaiting payment")
        # Existing v1 invoices require separately version-aware reconciliation.
        if (
            payment.invoice_owner.contract_version != TERMS_REF
            or payment.terms_acceptance_ref != TERMS_REF
        ):
            raise Starter30PaymentRejected(
                "invoice policy version requires manual support before settlement"
            )
        # A wrong/out-of-window txid can expire an invoice even though a genuine
        # in-window transfer may still be awaiting independent confirmation.
        # Accept only the original invoice-window proof, never a late transfer.
        # An early admin expiration is not automatically reversible.
        if payment.status == PropSimulationPayment.Status.EXPIRED and now < payment.expires_at:
            raise Starter30PaymentRejected("invoice is not awaiting payment")
        transfer_in_window = payment.issued_at <= transfer_a.block_time < payment.expires_at
        if now >= payment.expires_at and not transfer_in_window:
            if payment.status == PropSimulationPayment.Status.AWAITING:
                payment.status = PropSimulationPayment.Status.EXPIRED
                payment.save(using=MOJPROP_DB_ALIAS, update_fields=["status", "updated_at"])
            return _EXPIRED_INVOICE
        if not transfer_in_window:
            raise Starter30PaymentRejected("payment is outside the invoice window")
        if payment.payer_hex41:
            expected_sender = hex_to_tron_address(payment.payer_hex41)
            if transfer_a.sender != expected_sender:
                raise Starter30PaymentRejected("sender does not match the wallet bound to this invoice")
        # A public address alone is not proof of wallet control. Require the
        # server-verified TIP-191 signature and bind it to the actual sender.
        if (
            not payment.payer_hex41
            or payment.wallet_proof_verified_at is None
            or payment.wallet_proof_sender_hex41 != payment.payer_hex41
            or _hex_recipient(transfer_a.sender) != payment.payer_hex41
        ):
            raise Starter30PaymentRejected(
                "sending wallet ownership has not been cryptographically verified"
            )
        from prop_firm.starter30_payer_claim_guard import (
            AmbiguousPayerClaim,
            require_unambiguous_payer_claim,
        )
        try:
            require_unambiguous_payer_claim(
                payment_pk=payment.pk,
                payer_hex41=payment.payer_hex41,
                recipient=payment.recipient,
                block_time=transfer_a.block_time,
            )
        except AmbiguousPayerClaim as exc:
            raise Starter30PaymentRejected(str(exc)) from exc
        if PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS).filter(txid=transfer_a.tx_hash).exists():
            raise Starter30PaymentRejected("transaction is already assigned")
        owner = payment.invoice_owner
        identity = owner.identity
        owner.settlement_reference = transfer_a.tx_hash
        owner.settlement_verified = True
        owner.save(using=MOJPROP_DB_ALIAS, update_fields=["settlement_reference", "settlement_verified"])
        identity.status = PropSimulationIdentity.Status.ACTIVE
        identity.save(using=MOJPROP_DB_ALIAS, update_fields=["status", "updated_at"])
        account = PropSimulationAccount(
            identity=identity,
            invoice_owner=owner,
            account_ref=_token("MOJPROP30-ACC-"),
            kind=PropSimulationAccount.Kind.CHALLENGE,
            status=PropSimulationAccount.Status.ACTIVE,
            starting_capital_usd=SIMULATION_POLICY.starting_balance_usd,
            policy_version=SIMULATION_POLICY.contract_version,
            opened_at=now,
        )
        account.save(using=MOJPROP_DB_ALIAS)
        payment.status = PropSimulationPayment.Status.PAID
        payment.txid = transfer_a.tx_hash
        # Persist the verified on-chain sender in canonical 0x41-prefixed hex,
        # not its Base58Check display form, for consistent future reconciliation.
        payment.sender_hex41 = _hex_recipient(transfer_a.sender)
        payment.settled_at = now
        payment.save(using=MOJPROP_DB_ALIAS)
        _release_payer_claim(payment, now=now)
        return {
            "status": "paid",
            "payment_ref": payment.payment_ref,
            "invoice_ref": owner.invoice_ref,
            "account_ref": account.account_ref,
            "simulation_balance_usd": str(account.starting_capital_usd),
            "txid": transfer_a.tx_hash,
        }


def _paid_result(payment) -> dict:
    account = PropSimulationAccount.objects.using(MOJPROP_DB_ALIAS).filter(
        invoice_owner_id=payment.invoice_owner_id
    ).order_by("-created_at").first()
    return {
        "status": "paid",
        "payment_ref": payment.payment_ref,
        "invoice_ref": payment.invoice_owner.invoice_ref,
        "account_ref": account.account_ref if account else None,
        "simulation_balance_usd": str(account.starting_capital_usd) if account else None,
        "txid": payment.txid,
    }


def invoice_status(invoice_ref: str) -> dict:
    """Report actual time-expired invoice status without a database mutation.

    Settlement persists expiry in its own transaction. This read-only
    customer display never changes payment, extends an invoice or activates
    an account; it also withholds the receive address until wallet proof passes.
    """
    require_release()
    payment = PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS).select_related(
        "invoice_owner"
    ).get(invoice_owner__invoice_ref=invoice_ref)
    effective_status = payment.status
    if (
        effective_status == PropSimulationPayment.Status.AWAITING
        and timezone.now() >= payment.expires_at
    ):
        effective_status = PropSimulationPayment.Status.EXPIRED
    wallet_proof_verified = (
        payment.wallet_proof_verified_at is not None
        and bool(payment.payer_hex41)
        and payment.wallet_proof_sender_hex41 == payment.payer_hex41
    )
    return {
        "status": effective_status,
        "payment_ref": payment.payment_ref,
        "invoice_ref": invoice_ref,
        # Never reveal the receiving address before wallet control is
        # proven; invoice status is public and the challenge is non-transfer.
        "recipient": (
            payment.recipient if wallet_proof_verified else None
        ),
        "wallet_proof_verified": wallet_proof_verified,
        "amount_sun": payment.amount_sun,
        "expires_at": payment.expires_at,
        "txid": payment.txid,
    }