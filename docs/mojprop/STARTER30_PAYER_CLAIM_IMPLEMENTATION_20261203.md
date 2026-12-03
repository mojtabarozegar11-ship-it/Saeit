# Starter30 payer/receiver serialization — 2026-12-03

**Status: isolated implementation candidate; not merged or deployed.** The implementation was developed from Saeit commit `02cf6620202ad4ddb011643bf98a911708527ad4` and replayed onto the then-current `main` head `1453d030f6a23c57a14f5484df59e9624c6fcbc2` on branch `feature/mojprop-starter30-payer-claim-lock-20261203-main1453`. It does not open the paid-admission gate.

## Problem addressed

The current issuance path serializes retries for one email identity, but two different email identities can concurrently request invoices using the same payer wallet and the single owner receiver. The settlement-time historical-window guard prevents ambiguous attribution from being credited, but it can hold a genuine payment after it has already been sent. Issuance therefore needs a durable cross-identity serialization primitive.

## Implementation candidate

- Adds isolated model `PropSimulationPayerClaim`, routed only to the `mojprop` database.
- The unique claim key is an HMAC-SHA256 digest of the canonical payer hex address and the owner-approved receiver. Raw payer addresses are not duplicated in the claim table.
- Within the existing issuance transaction, `get_or_create` handles first-row uniqueness and `select_for_update` locks the durable row. This avoids relying on a row lock for a row that does not yet exist.
- The existing email-identity row lock remains in place. A same-email retry reuses its exact pending invoice; another email identity with the same payer/receiver pair is rejected while the first invoice is active.
- Legacy active invoices are checked before a new claim is assigned. The settlement-time overlap guard remains mandatory for old records and late chain observations.
- A claim is released only when settlement updates the exact payment it still references. Expiry is bounded by the original invoice expiry; it never extends or rewrites an invoice.
- Migration `0012_starter30_payer_claim` adds the coordination table. No existing invoice or payment row is rewritten.

## Verification performed

- Existing focused baseline before edits: 27 passed.
- Full `prop_firm` suite after edits: **78 passed, 1 skipped**. The skipped case is the MariaDB-specific concurrency test when run under SQLite.
- Django system check: no issues.
- `makemigrations --check --dry-run`: no model/migration drift.
- Dedicated isolated MariaDB: **11.8.10**, transaction isolation **READ COMMITTED**.
- Migration was applied only to isolated staging schema `zomorod2_mojprop_iso` using the separate migration administrator. The runtime account remains limited to SELECT/INSERT/UPDATE/DELETE.
- The MariaDB concurrency test was executed directly against that isolated schema in five separate runs: **5/5 passed**. It checks first-insert contention, rejection of a second active claim, same-invoice idempotent reuse, different-payer isolation and exact-claim release.
- Pre-migration staging backup: `/home/zomorod2/.mojprop-staging-backups/mojprop-staging-pre-payer-claim-20261203-144636.sql.gz`; SHA-256 `548ff70993a1509270bdf3f69a679e273067dd977def28df9395056e56ca3df0`. Gzip integrity and dump content were checked.
- The pre-existing staging payment row remains untouched: awaiting status, no TXID. Test-created claim rows were removed; claim table count was verified as zero after cleanup.

## Outstanding review and release gates

1. Review lock ordering and transaction behavior against the complete deployed code bundle; run CI and the wider integration/security suite.
2. Run MariaDB tests with process termination, deadlock/lock-timeout, retries, stale claim, invoice expiry, settlement races and backup-restore scenarios.
3. Review the migration against a fresh restore and the exact production schema before any production migration.
4. Resolve the written-terms discrepancy: the 2026-11-23 acceptance document says mailbox OTP is mandatory, while the current checkout source and UI explicitly say no mailbox OTP is required. Do not silently choose either policy. TIP-191 wallet proof remains a separate requirement.
5. Confirm the owner-approved paid rules, terms, seller eligibility, reward reserve and real payout rail through independently verifiable evidence.

## Explicit non-actions

No production source, production database, Passenger configuration, live environment flags, public checkout, receive wallet, invoice, customer payment, refund or payout was changed. No production migration or deployment was performed. No revenue is claimed. Starter30 remains closed to paid admission until all independent gates are satisfied.
