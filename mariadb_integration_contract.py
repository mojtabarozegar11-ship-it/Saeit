"""Real MariaDB integration contract for the isolated MojProp database.

Run only with config.mariadb_test_settings and an ephemeral MariaDB service.
These tests deliberately use independent worker-thread connections for the
row-lock test; SQLite mirror tests cannot substitute for this coverage.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TransactionTestCase
from django.utils import timezone
from django.db.migrations.recorder import MigrationRecorder

from prop_firm.models import (
    PropSimulationAccount,
    PropSimulationEvent,
    PropSimulationFeedCursor,
    PropSimulationIdentity,
    PropSimulationInvoiceOwner,
)

DB = "mojprop"
DIGEST = "a" * 64


class MojPropMariaDBIntegrationTests(TransactionTestCase):
    # Include the default alias because Django declares mojprop -> default
    # as a test database dependency; both databases are isolated CI databases.
    databases = {"default", DB}
    reset_sequences = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        connection = connections[DB]
        connection.ensure_connection()
        if connection.vendor != "mysql":
            raise AssertionError(
                f"MariaDB integration suite requires MySQL/MariaDB, got {connection.vendor}"
            )
        if not getattr(connection, "mysql_is_mariadb", False):
            raise AssertionError("This integration suite must run against MariaDB, not generic MySQL")
        if not connection.features.has_select_for_update:
            raise AssertionError("MariaDB backend must support SELECT FOR UPDATE")

    def make_account(self):
        identity = PropSimulationIdentity.objects.using(DB).create(
            provider="email",
            subject_key="mariadb-ci-subject",
            email_digest="b" * 64,
            status=PropSimulationIdentity.Status.ACTIVE,
        )
        owner = PropSimulationInvoiceOwner.objects.using(DB).create(
            identity=identity,
            invoice_ref="mariadb-ci-invoice",
            buyer_email_digest=identity.email_digest,
            settlement_reference="ci-fixture-settlement",
            settlement_verified=True,
            contract_version="starter30-ci-v1",
        )
        return PropSimulationAccount.objects.using(DB).create(
            identity=identity,
            invoice_owner=owner,
            account_ref="mariadb-ci-account",
            kind=PropSimulationAccount.Kind.CHALLENGE,
            status=PropSimulationAccount.Status.ACTIVE,
        )

    def test_feed_cursor_migration_is_applied_on_mariadb(self):
        recorder = MigrationRecorder(connections[DB])
        self.assertIn(
            ("prop_firm", "0012_simulation_feed_cursor"),
            recorder.applied_migrations(),
        )
        tables = connections[DB].introspection.table_names()
        self.assertIn(PropSimulationFeedCursor._meta.db_table, tables)

    def test_scope_uniqueness_is_enforced_by_mariadb(self):
        account = self.make_account()
        values = {
            "account": account,
            "provider_id": "provider-a",
            "symbol": "EURUSD",
            "key_id": "key-v1",
            "policy_version": "starter30-v1",
        }
        PropSimulationFeedCursor.objects.using(DB).create(**values)
        # bulk_create bypasses model.save()/full_clean(), proving the database
        # unique index itself rejects a duplicate scope.
        with self.assertRaises(IntegrityError):
            with transaction.atomic(using=DB):
                PropSimulationFeedCursor.objects.using(DB).bulk_create(
                    [PropSimulationFeedCursor(**values)]
                )

    def test_cursor_and_event_append_roll_back_atomically(self):
        account = self.make_account()
        cursor = PropSimulationFeedCursor.objects.using(DB).create(
            account=account,
            provider_id="provider-a",
            symbol="EURUSD",
            key_id="key-v1",
            policy_version="starter30-v1",
        )
        now = timezone.now()
        with self.assertRaisesRegex(RuntimeError, "force transaction rollback"):
            with transaction.atomic(using=DB):
                cursor.last_provider_sequence = 1
                cursor.last_event_digest = DIGEST
                cursor.last_quote_at = now
                cursor.last_ingested_at = now
                cursor.save(using=DB)
                PropSimulationEvent.objects.using(DB).create(
                    account=account,
                    event_ref="provider-a:EURUSD:1",
                    sequence_no=1,
                    event_type=PropSimulationEvent.EventType.EQUITY,
                    source="provider-a",
                    occurred_at=now,
                    payload_digest=DIGEST,
                    payload={"symbol": "EURUSD"},
                )
                raise RuntimeError("force transaction rollback")
        cursor.refresh_from_db(using=DB)
        self.assertEqual(cursor.last_provider_sequence, 0)
        self.assertFalse(
            PropSimulationEvent.objects.using(DB).filter(account=account).exists()
        )

    def test_select_for_update_serializes_independent_worker_connections(self):
        account = self.make_account()
        first_lock_acquired = Event()
        second_lock_attempting = Event()
        second_lock_acquired = Event()
        release_first_lock = Event()

        def first_worker():
            close_old_connections()
            try:
                with transaction.atomic(using=DB):
                    PropSimulationAccount.objects.using(DB).select_for_update().get(
                        pk=account.pk
                    )
                    first_lock_acquired.set()
                    if not release_first_lock.wait(15):
                        raise TimeoutError("timed out waiting to release first MariaDB lock")
            finally:
                connections[DB].close()

        def second_worker():
            close_old_connections()
            try:
                second_lock_attempting.set()
                with transaction.atomic(using=DB):
                    PropSimulationAccount.objects.using(DB).select_for_update().get(
                        pk=account.pk
                    )
                    second_lock_acquired.set()
            finally:
                connections[DB].close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(first_worker)
            self.assertTrue(first_lock_acquired.wait(10), "first worker did not acquire row lock")
            second = pool.submit(second_worker)
            self.assertTrue(second_lock_attempting.wait(5), "second worker did not start")
            try:
                self.assertFalse(
                    second_lock_acquired.wait(1),
                    "second worker passed SELECT FOR UPDATE while first transaction held the row",
                )
            finally:
                release_first_lock.set()
            first.result(timeout=15)
            second.result(timeout=15)
        self.assertTrue(second_lock_acquired.is_set())
