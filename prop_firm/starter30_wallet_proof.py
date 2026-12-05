"""Persisted Starter30 wallet challenge issuance and one-time verification."""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from django.core import signing
from django.db import transaction
from django.utils import timezone

from config.mojprop_db_router import MOJPROP_DB_ALIAS
from prop_firm.models import PropSimulationPayment, PropSimulationWalletProofNonce
from prop_firm.simulation_policy import SIMULATION_POLICY
from prop_firm.starter30_tron_signature import recover_tron_signer
from prop_firm.starter30_wallet_proof_contract import (
    WalletProofUnavailable,
    issue_wallet_proof_challenge,
    verify_wallet_proof,
)
from services.mpw_tron_independent_solidified_rpc import hex_to_tron_address

_TAG = "mojprop-starter30-wallet-control-v1"
_TTL = 600
_PRODUCT = "MOJPROP-STARTER30"
_NETWORK = "tron-mainnet"
_AMOUNT_SUN = 30_000_000


class Starter30WalletProofRejected(ValueError):
    """The invoice wallet has not been cryptographically proven."""


def _require_current_invoice_terms(payment, now) -> None:
    if (
        payment.product != _PRODUCT
        or payment.network != _NETWORK
        or payment.amount_sun != _AMOUNT_SUN
        or payment.terms_acceptance_ref != SIMULATION_POLICY.contract_version
        or payment.invoice_owner.contract_version != payment.terms_acceptance_ref
        or now >= payment.expires_at
    ):
        raise Starter30WalletProofRejected(
            "invoice product, network, terms or expiry is not eligible for wallet proof"
        )


def issue_payment_wallet_challenge(invoice_ref: str) -> dict:
    try:
        with transaction.atomic(using=MOJPROP_DB_ALIAS):
            payment = (
                PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS)
                .select_for_update()
                .select_related("invoice_owner", "invoice_owner__identity")
                .get(invoice_owner__invoice_ref=invoice_ref)
            )
            now = timezone.now()
            if payment.status != PropSimulationPayment.Status.AWAITING:
                raise Starter30WalletProofRejected("invoice is not awaiting payment")
            _require_current_invoice_terms(payment, now)
            if payment.wallet_proof_verified_at is not None:
                raise Starter30WalletProofRejected("wallet ownership is already verified for this invoice")
            if not payment.payer_hex41:
                raise Starter30WalletProofRejected(
                    "enter the sending TRON wallet address before requesting proof"
                )
            sender = hex_to_tron_address(payment.payer_hex41)
            buyer_digest = payment.invoice_owner.buyer_email_digest
            terms_digest = hashlib.sha256(
                payment.terms_acceptance_ref.encode("utf-8")
            ).hexdigest()
            ticket, message = issue_wallet_proof_challenge(
                invoice_ref=invoice_ref,
                buyer_digest=buyer_digest,
                sender=sender,
                recipient=payment.recipient,
                terms_digest=terms_digest,
            )
            payload = signing.loads(ticket, salt=_TAG, max_age=_TTL)
            nonce = payload["nonce"]
            nonce_digest = hashlib.sha256((_TAG + ":" + nonce).encode("ascii")).hexdigest()
            # Supersede older unconsumed challenges for this invoice.
            (
                PropSimulationWalletProofNonce.objects.using(MOJPROP_DB_ALIAS)
                .filter(payment=payment, consumed_at__isnull=True)
                .update(consumed_at=now)
            )
            challenge_ref = "WALLET-" + secrets.token_urlsafe(24)
            row = PropSimulationWalletProofNonce.objects.using(MOJPROP_DB_ALIAS).create(
                payment=payment,
                challenge_ref=challenge_ref,
                nonce_digest=nonce_digest,
                sender_hex41=payment.payer_hex41,
                message=message,
                expires_at=now + timedelta(seconds=_TTL),
            )
            return {
                "challenge_ref": row.challenge_ref,
                "ticket": ticket,
                "message": message,
                "expires_at": row.expires_at.isoformat(),
            }
    except PropSimulationPayment.DoesNotExist as exc:
        raise Starter30WalletProofRejected("invoice not found") from exc
    except WalletProofUnavailable as exc:
        raise Starter30WalletProofRejected(str(exc)) from exc


def verify_payment_wallet_challenge(
    *, invoice_ref: str, ticket: str, message: str, signature: str
) -> dict:
    try:
        payment = (
            PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS)
            .select_related("invoice_owner")
            .get(invoice_owner__invoice_ref=invoice_ref)
        )
    except PropSimulationPayment.DoesNotExist as exc:
        raise Starter30WalletProofRejected("invoice not found") from exc
    now = timezone.now()
    if payment.status != PropSimulationPayment.Status.AWAITING:
        raise Starter30WalletProofRejected("invoice is not awaiting payment")
    _require_current_invoice_terms(payment, now)
    if not payment.payer_hex41:
        raise Starter30WalletProofRejected("invoice has no bound sending wallet")

    expected_sender = hex_to_tron_address(payment.payer_hex41)
    buyer_digest = payment.invoice_owner.buyer_email_digest
    terms_digest = hashlib.sha256(
        payment.terms_acceptance_ref.encode("utf-8")
    ).hexdigest()

    def claim_nonce_once(nonce_digest: str, expected_invoice: str) -> bool:
        # This transaction commits independently. The outer verifier never
        # wraps it in an atomic block, so a failed signature cannot roll it back.
        with transaction.atomic(using=MOJPROP_DB_ALIAS):
            row = (
                PropSimulationWalletProofNonce.objects.using(MOJPROP_DB_ALIAS)
                .select_for_update()
                .filter(
                    nonce_digest=nonce_digest,
                    payment_id=payment.pk,
                    payment__invoice_owner__invoice_ref=expected_invoice,
                )
                .first()
            )
            now = timezone.now()
            if (
                row is None
                or now >= row.expires_at
                or row.sender_hex41 != payment.payer_hex41
            ):
                return False
            if row.consumed_at is not None:
                # Idempotent recovery is permitted only after the successful
                # proof result was durably committed to this exact payment.
                # The contract still revalidates the signed ticket/message and
                # cryptographically recovers the signer on every retry.
                return bool(
                    payment.wallet_proof_verified_at is not None
                    and payment.wallet_proof_sender_hex41 == payment.payer_hex41
                    and row.message == message
                )
            row.consumed_at = now
            row.save(using=MOJPROP_DB_ALIAS, update_fields=["consumed_at"])
            # Consume even if the durable message record differs; never allow
            # a mismatched persisted challenge to be retried.
            return row.message == message

    try:
        recovered = verify_wallet_proof(
            ticket=ticket,
            message=message,
            signature=signature,
            expected_invoice=invoice_ref,
            expected_buyer_digest=buyer_digest,
            expected_sender=expected_sender,
            expected_recipient=payment.recipient,
            expected_terms_digest=terms_digest,
            recover_signer=recover_tron_signer,
            claim_nonce_once=claim_nonce_once,
        )
    except WalletProofUnavailable as exc:
        raise Starter30WalletProofRejected(str(exc)) from exc

    with transaction.atomic(using=MOJPROP_DB_ALIAS):
        locked = (
            PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS)
            .select_for_update()
            .get(pk=payment.pk)
        )
        if (
            locked.status != PropSimulationPayment.Status.AWAITING
            or timezone.now() >= locked.expires_at
            or locked.payer_hex41 != payment.payer_hex41
            or locked.recipient != payment.recipient
            or locked.product != payment.product
            or locked.network != payment.network
            or locked.amount_sun != payment.amount_sun
            or locked.terms_acceptance_ref != payment.terms_acceptance_ref
        ):
            raise Starter30WalletProofRejected(
                "invoice changed while wallet proof was being verified; request a new invoice"
            )
        locked.wallet_proof_verified_at = timezone.now()
        locked.wallet_proof_sender_hex41 = payment.payer_hex41
        locked.save(
            using=MOJPROP_DB_ALIAS,
            update_fields=[
                "wallet_proof_verified_at",
                "wallet_proof_sender_hex41",
                "updated_at",
            ],
        )
    return {
        "status": "verified",
        "invoice_ref": invoice_ref,
        "wallet": recovered,
        "recipient": locked.recipient,
        "memo_token": locked.memo_token,
        "amount_sun": locked.amount_sun,
        "expires_at": locked.expires_at.isoformat(),
        "verified_at": locked.wallet_proof_verified_at.isoformat(),
    }