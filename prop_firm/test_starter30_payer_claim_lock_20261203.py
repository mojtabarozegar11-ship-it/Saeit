"""MariaDB integration test for shared-receiver Starter30 payer serialization.

Run against an isolated MariaDB test database. SQLite is intentionally skipped:
its write-lock semantics do not establish MariaDB SELECT FOR UPDATE behavior.
"""
from __future__ import annotations

import hashlib
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest import skipUnless

from django.conf import settings
from django.db import close_old_connections, connections, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from config.mojprop_db_router import MOJPROP_DB_ALIAS
from prop_firm.models import (
    PropSimulationIdentity,
    PropSimulationInvoiceOwner,
    PropSimulationPayment,
    PropSimulationPayerClaim,
)
from prop_firm.simulation_policy import SIMULATION_POLICY
from prop_firm.starter30_live import (
    Starter30PaymentRejected,
    _lock_payer_claim,
    _payer_claim_digest,
    _release_payer_claim,
)
from services.mojtaba_tron_owner_receiver import approved_recipient


# CI may not configure the isolated MojProp database alias at all. Avoid
# resolving that connection during pytest collection; only MariaDB runs this
# integration test. SQLite and alias-less CI skip it cleanly.
_HAS_MOJPROP_DB = MOJPROP_DB_ALIAS in settings.DATABASES
_MOJPROP_IS_MARIADB = (
    _HAS_MOJPROP_DB and connections[MOJPROP_DB_ALIAS].vendor == "mysql"
)


@override_settings(MPW_MOJPROP_IDENTITY_DIGEST_SECRET="mariadb-payer-claim-test-secret-2026")
class Starter30PayerClaimMariaDBTests(TransactionTestCase):
    databases = {MOJPROP_DB_ALIAS} if _HAS_MOJPROP_DB else {"default"}

    @skipUnless(
        _MOJPROP_IS_MARIADB,
        "MariaDB row-lock semantics must be tested on MariaDB, not SQLite",
    )
    def test_concurrent_first_claim_allows_only_one_active_invoice(self):
        suffix = uuid.uuid4().hex
        payer = "41" + hashlib.sha1(suffix.encode()).hexdigest()[:40]
        recipient = approved_recipient()
        now = timezone.now()
        expires = now + timedelta(hours=2)
        digest = _payer_claim_digest(payer_hex41=payer, recipient=recipient)
        other_payer = "41" + hashlib.sha1((suffix + "-other").encode()).hexdigest()[:40]
        other_digest = _payer_claim_digest(payer_hex41=other_payer, recipient=recipient)
        first_has_claim = threading.Event()
        second_attempting = threading.Event()

        def first_issuer():
            close_old_connections()
            try:
                with transaction.atomic(using=MOJPROP_DB_ALIAS):
                    claim = _lock_payer_claim(
                        payer_hex41=payer, recipient=recipient, now=now
                    )
                    first_has_claim.set()
                    if not second_attempting.wait(timeout=10):
                        raise AssertionError("second issuer did not start")
                    time.sleep(0.35)
                    email_digest = hashlib.sha256((suffix + "-one").encode()).hexdigest()
                    identity = PropSimulationIdentity.objects.using(MOJPROP_DB_ALIAS).create(
                        provider="email",
                        subject_key="claim-test-one-" + suffix,
                        email_digest=email_digest,
                    )
                    owner = PropSimulationInvoiceOwner.objects.using(MOJPROP_DB_ALIAS).create(
                        identity=identity,
                        invoice_ref="MOJPROP30-CLAIM-" + suffix[:16].upper(),
                        buyer_email_digest=email_digest,
                        contract_version=SIMULATION_POLICY.contract_version,
                    )
                    payment = PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS).create(
                        invoice_owner=owner,
                        payment_ref="PAY-CLAIM-" + suffix[:16].upper(),
                        product="MOJPROP-STARTER30",
                        network="tron-mainnet",
                        recipient=recipient,
                        amount_sun=30_000_000,
                        payer_hex41=payer,
                        issued_at=now,
                        expires_at=expires,
                        terms_acceptance_ref=SIMULATION_POLICY.contract_version,
                        status=PropSimulationPayment.Status.AWAITING,
                    )
                    claim.active_payment = payment
                    claim.active_until = expires
                    claim.save(
                        using=MOJPROP_DB_ALIAS,
                        update_fields=["active_payment", "active_until", "updated_at"],
                    )
                return "issued"
            finally:
                close_old_connections()

        def second_issuer():
            close_old_connections()
            try:
                if not first_has_claim.wait(timeout=10):
                    raise AssertionError("first issuer did not establish the claim")
                with transaction.atomic(using=MOJPROP_DB_ALIAS):
                    second_email_digest = hashlib.sha256((suffix + "-two").encode()).hexdigest()
                    PropSimulationIdentity.objects.using(MOJPROP_DB_ALIAS).create(
                        provider="email",
                        subject_key="claim-test-two-" + suffix,
                        email_digest=second_email_digest,
                    )
                    second_attempting.set()
                    try:
                        _lock_payer_claim(
                            payer_hex41=payer, recipient=recipient, now=now
                        )
                    except Starter30PaymentRejected:
                        return "blocked"
                    return "unexpectedly-issued"
            finally:
                close_old_connections()

        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(first_issuer)
                second = pool.submit(second_issuer)
                self.assertEqual(first.result(timeout=20), "issued")
                self.assertEqual(second.result(timeout=20), "blocked")
            self.assertEqual(
                PropSimulationPayerClaim.objects.using(MOJPROP_DB_ALIAS)
                .filter(claim_digest=digest)
                .count(),
                1,
            )
            claim = PropSimulationPayerClaim.objects.using(MOJPROP_DB_ALIAS).get(
                claim_digest=digest
            )
            payment = claim.active_payment
            self.assertIsNotNone(payment)
            self.assertEqual(payment.payer_hex41, payer)
            self.assertEqual(payment.status, PropSimulationPayment.Status.AWAITING)

            # The same invoice can be recovered idempotently; another payer
            # gets a different key and cannot collide with this active claim.
            with transaction.atomic(using=MOJPROP_DB_ALIAS):
                same = _lock_payer_claim(
                    payer_hex41=payer,
                    recipient=recipient,
                    now=now,
                    existing_payment=payment,
                )
                self.assertEqual(same.pk, claim.pk)
                other = _lock_payer_claim(
                    payer_hex41=other_payer,
                    recipient=recipient,
                    now=now,
                )
                self.assertNotEqual(other.pk, claim.pk)

            # Settlement releases only the exact invoice's active claim.
            with transaction.atomic(using=MOJPROP_DB_ALIAS):
                _release_payer_claim(payment, now=timezone.now())
            claim.refresh_from_db(using=MOJPROP_DB_ALIAS)
            self.assertIsNone(claim.active_payment_id)
            self.assertIsNone(claim.active_until)
        finally:
            # Remove only this test's rows; never touch existing staging records.
            PropSimulationPayerClaim.objects.using(MOJPROP_DB_ALIAS).filter(
                claim_digest__in=(digest, other_digest)
            ).delete()
            PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS).filter(
                payment_ref="PAY-CLAIM-" + suffix[:16].upper()
            ).delete()
            PropSimulationInvoiceOwner.objects.using(MOJPROP_DB_ALIAS).filter(
                invoice_ref="MOJPROP30-CLAIM-" + suffix[:16].upper()
            ).delete()
            PropSimulationIdentity.objects.using(MOJPROP_DB_ALIAS).filter(
                subject_key__in=("claim-test-one-" + suffix, "claim-test-two-" + suffix)
            ).delete()


    @skipUnless(
        _MOJPROP_IS_MARIADB,
        "MariaDB row-lock semantics must be tested on MariaDB, not SQLite",
    )
    def test_expired_claim_is_reclaimed_and_stale_release_cannot_clear_new_invoice(self):
        suffix = uuid.uuid4().hex
        payer = "41" + hashlib.sha1((suffix + "-payer").encode()).hexdigest()[:40]
        recipient = approved_recipient()
        now = timezone.now()
        digest = _payer_claim_digest(payer_hex41=payer, recipient=recipient)
        old_identity = None
        new_identity = None
        old_owner = None
        new_owner = None
        old_payment = None
        new_payment = None
        claim = None

        try:
            old_email_digest = hashlib.sha256((suffix + "-old").encode()).hexdigest()
            old_identity = PropSimulationIdentity.objects.using(MOJPROP_DB_ALIAS).create(
                provider="email",
                subject_key="claim-expired-old-" + suffix,
                email_digest=old_email_digest,
            )
            old_owner = PropSimulationInvoiceOwner.objects.using(MOJPROP_DB_ALIAS).create(
                identity=old_identity,
                invoice_ref="MOJPROP30-OLD-" + suffix[:16].upper(),
                buyer_email_digest=old_email_digest,
                contract_version=SIMULATION_POLICY.contract_version,
            )
            old_payment = PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS).create(
                invoice_owner=old_owner,
                payment_ref="PAY-OLD-" + suffix[:16].upper(),
                product="MOJPROP-STARTER30",
                network="tron-mainnet",
                recipient=recipient,
                amount_sun=30_000_000,
                payer_hex41=payer,
                issued_at=now - timedelta(hours=2),
                expires_at=now - timedelta(minutes=1),
                terms_acceptance_ref=SIMULATION_POLICY.contract_version,
                status=PropSimulationPayment.Status.AWAITING,
            )
            claim = PropSimulationPayerClaim.objects.using(MOJPROP_DB_ALIAS).create(
                claim_digest=digest,
                active_payment=old_payment,
                active_until=old_payment.expires_at,
            )

            # An expired invoice must not permanently reserve the payer/receiver pair.
            with transaction.atomic(using=MOJPROP_DB_ALIAS):
                reclaimed = _lock_payer_claim(
                    payer_hex41=payer, recipient=recipient, now=now
                )
            self.assertEqual(reclaimed.pk, claim.pk)
            self.assertIsNone(reclaimed.active_payment_id)
            self.assertIsNone(reclaimed.active_until)

            new_email_digest = hashlib.sha256((suffix + "-new").encode()).hexdigest()
            new_identity = PropSimulationIdentity.objects.using(MOJPROP_DB_ALIAS).create(
                provider="email",
                subject_key="claim-expired-new-" + suffix,
                email_digest=new_email_digest,
            )
            new_owner = PropSimulationInvoiceOwner.objects.using(MOJPROP_DB_ALIAS).create(
                identity=new_identity,
                invoice_ref="MOJPROP30-NEW-" + suffix[:16].upper(),
                buyer_email_digest=new_email_digest,
                contract_version=SIMULATION_POLICY.contract_version,
            )
            new_payment = PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS).create(
                invoice_owner=new_owner,
                payment_ref="PAY-NEW-" + suffix[:16].upper(),
                product="MOJPROP-STARTER30",
                network="tron-mainnet",
                recipient=recipient,
                amount_sun=30_000_000,
                payer_hex41=payer,
                issued_at=now,
                expires_at=now + timedelta(hours=2),
                terms_acceptance_ref=SIMULATION_POLICY.contract_version,
                status=PropSimulationPayment.Status.AWAITING,
            )
            claim.active_payment = new_payment
            claim.active_until = new_payment.expires_at
            claim.save(
                using=MOJPROP_DB_ALIAS,
                update_fields=["active_payment", "active_until", "updated_at"],
            )

            # A delayed release for the expired invoice must not clear its successor.
            with transaction.atomic(using=MOJPROP_DB_ALIAS):
                _release_payer_claim(old_payment, now=timezone.now())
            claim.refresh_from_db(using=MOJPROP_DB_ALIAS)
            self.assertEqual(claim.active_payment_id, new_payment.pk)
            self.assertEqual(claim.active_until, new_payment.expires_at)
        finally:
            PropSimulationPayerClaim.objects.using(MOJPROP_DB_ALIAS).filter(
                claim_digest=digest
            ).delete()
            if old_payment is not None:
                PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS).filter(
                    pk=old_payment.pk
                ).delete()
            if new_payment is not None:
                PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS).filter(
                    pk=new_payment.pk
                ).delete()
            if old_owner is not None:
                PropSimulationInvoiceOwner.objects.using(MOJPROP_DB_ALIAS).filter(
                    pk=old_owner.pk
                ).delete()
            if new_owner is not None:
                PropSimulationInvoiceOwner.objects.using(MOJPROP_DB_ALIAS).filter(
                    pk=new_owner.pk
                ).delete()
            if old_identity is not None:
                PropSimulationIdentity.objects.using(MOJPROP_DB_ALIAS).filter(
                    pk=old_identity.pk
                ).delete()
            if new_identity is not None:
                PropSimulationIdentity.objects.using(MOJPROP_DB_ALIAS).filter(
                    pk=new_identity.pk
                ).delete()
