"""Database-backed, cross-worker throttling for MojProp Starter30 endpoints.

The limiter deliberately uses the isolated MojProp database, not process-local
cache or client-supplied forwarding headers. Database failures fail closed.
"""
from __future__ import annotations

import hashlib
import hmac
import math
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from config.mojprop_db_router import MOJPROP_DB_ALIAS
from .models import PropSimulationRateLimitBucket


class Starter30RateLimitExceeded(ValueError):
    """The caller exceeded a bounded Starter30 request budget."""


class Starter30RateLimitUnavailable(RuntimeError):
    """The shared persistent limiter cannot safely make a decision."""


def _bucket_digest(scope: str, subject: str, window_seconds: int, now) -> tuple[str, object]:
    if not isinstance(scope, str) or not scope or len(scope) > 40:
        raise ValueError("invalid rate-limit scope")
    if not isinstance(subject, str) or not subject or len(subject) > 512:
        raise ValueError("invalid rate-limit subject")
    if not isinstance(window_seconds, int) or not 1 <= window_seconds <= 86400:
        raise ValueError("invalid rate-limit window")
    secret = str(settings.SECRET_KEY).encode("utf-8")
    if len(secret) < 32 or secret == b"change-me":
        raise Starter30RateLimitUnavailable("rate-limit signing secret is not configured")
    epoch = math.floor(now.timestamp() / window_seconds)
    material = f"{scope}\n{subject}\n{window_seconds}\n{epoch}".encode("utf-8")
    digest = hmac.new(secret, material, hashlib.sha256).hexdigest()
    start = timezone.datetime.fromtimestamp(epoch * window_seconds, tz=timezone.get_current_timezone())
    return digest, start


def consume_rate_limit(*, scope: str, subject: str, limit: int, window_seconds: int) -> None:
    """Atomically consume one request from a fixed shared DB time bucket."""
    if not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ValueError("invalid rate-limit threshold")
    now = timezone.now()
    digest, start = _bucket_digest(scope, subject, window_seconds, now)
    manager = PropSimulationRateLimitBucket.objects.using(MOJPROP_DB_ALIAS)
    try:
        with transaction.atomic(using=MOJPROP_DB_ALIAS):
            try:
                row = manager.select_for_update().get(bucket_digest=digest)
            except PropSimulationRateLimitBucket.DoesNotExist:
                try:
                    # Nested savepoint lets a concurrent insert win cleanly.
                    with transaction.atomic(using=MOJPROP_DB_ALIAS):
                        row = manager.create(
                            bucket_digest=digest,
                            scope=scope,
                            window_started_at=start,
                            attempts=0,
                        )
                except IntegrityError:
                    row = manager.select_for_update().get(bucket_digest=digest)
            if row.attempts >= limit:
                raise Starter30RateLimitExceeded(
                    "Too many checkout attempts. Wait for the rate-limit window to reset."
                )
            row.attempts += 1
            row.save(using=MOJPROP_DB_ALIAS, update_fields=["attempts", "updated_at"])
        # Bounded opportunistic retention: old pseudonymous buckets are
        # pruned occasionally, never on every request.
        if secrets.randbelow(100) == 0:
            try:
                manager.filter(created_at__lt=now - timedelta(hours=48)).delete()
            except Exception:
                pass
    except Starter30RateLimitExceeded:
        raise
    except Exception as exc:
        raise Starter30RateLimitUnavailable(
            "Shared checkout protection is temporarily unavailable; no invoice was issued."
        ) from exc


def consume_email_code_issue_limits(*, remote_addr: str, email: str) -> None:
    """Protect the email-code sender from address and network abuse."""
    normalized = str(email).strip().casefold()
    if not remote_addr or not normalized:
        raise Starter30RateLimitUnavailable("buyer and network identity are required")
    consume_rate_limit(scope="email-code-ip", subject=remote_addr, limit=5, window_seconds=900)
    consume_rate_limit(scope="email-code-email", subject=normalized, limit=3, window_seconds=900)


def consume_email_code_verify_limits(*, remote_addr: str) -> None:
    """Bound verification-code attempts from one network source."""
    if not remote_addr:
        raise Starter30RateLimitUnavailable("network identity is required")
    consume_rate_limit(scope="email-verify-ip", subject=remote_addr, limit=20, window_seconds=900)


def consume_invoice_issue_limits(*, remote_addr: str, email: str) -> None:
    """Limit invoice creation independently by network source and buyer email."""
    normalized = str(email).strip().casefold()
    if not remote_addr or not normalized:
        raise Starter30RateLimitUnavailable("buyer and network identity are required")
    consume_rate_limit(scope="invoice-ip", subject=remote_addr, limit=4, window_seconds=900)
    consume_rate_limit(scope="invoice-email", subject=normalized, limit=3, window_seconds=900)


def consume_wallet_challenge_limits(*, remote_addr: str, invoice_ref: str) -> None:
    """Bound challenge issuance per network source and invoice."""
    if not remote_addr or not invoice_ref:
        raise Starter30RateLimitUnavailable("network and invoice identity are required")
    consume_rate_limit(scope="challenge-ip", subject=remote_addr, limit=12, window_seconds=900)
    consume_rate_limit(scope="challenge-invoice", subject=invoice_ref, limit=5, window_seconds=600)


def consume_wallet_verify_limits(*, remote_addr: str, invoice_ref: str) -> None:
    """Bound expensive signature verification attempts per source and invoice."""
    if not remote_addr or not invoice_ref:
        raise Starter30RateLimitUnavailable("network and invoice identity are required")
    consume_rate_limit(scope="verify-ip", subject=remote_addr, limit=20, window_seconds=900)
    consume_rate_limit(scope="verify-invoice", subject=invoice_ref, limit=8, window_seconds=600)