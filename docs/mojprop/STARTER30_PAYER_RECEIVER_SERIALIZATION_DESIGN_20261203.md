# MojProp Starter30 — payer/receiver invoice serialization design

**Status:** design proposal only; not production-approved, not implemented.  
**Scope:** current main, shared single owner receive-only TRON address, 30 TRX Starter30 invoice allocation.

## Verified current behavior
- issue_invoice() opens a transaction on MOJPROP_DB_ALIAS and locks PropSimulationIdentity with select_for_update(). This makes retries for one email identity idempotent.
- The lock key is the identity row, not normalized payer wallet + approved receiver pair. Two different email identities using the same payer wallet therefore do not serialize at issuance.
- _settle_verified_invoice() locks the individual payment row, requires invoice-bound TIP-191 proof and sender equality, then calls require_unambiguous_payer_claim().
- The ambiguity guard is a settlement-time fail-closed check; it does not reserve the payer/receiver pair at issuance.
- Existing mock tests do not prove concurrent behavior on MariaDB.
- Shared receiver is intentional under MPW_MOJPROP_SINGLE_RECEIVER_MODE; do not reintroduce a unique constraint on recipient.

## Recommended durable serialization primitive
Add a dedicated model/table, conceptually PropSimulationPayerClaim, with:
- claim_key: unique fixed-length SHA-256 digest of canonical payer_hex41 + ":" + receiver_hex41.
- payer_hex41 and recipient_hex41: canonical values retained for audit and consistency checks.
- active_payment: nullable FK to the currently allocated payment (or immutable payment reference if migration constraints require).
- active_until: timestamp copied from that payment's immutable expiry.
- created_at and updated_at; optional generation counter for audit.
Do not store raw wallet signatures or secret material.

### Atomic acquisition protocol (MariaDB)
Within one transaction.atomic(using=MOJPROP_DB_ALIAS):
1. Normalize and validate payer/receiver exactly as current code does; reject payer == receiver.
2. Ensure the claim row exists using a MariaDB-safe insert/upsert backed by unique claim_key. Do not assume select_for_update() locks a row that does not exist.
3. Fetch that exact row using select_for_update().
4. Re-read the pointed payment under the same DB alias and transaction.
5. If it references an AWAITING payment with expires_at > now, return/reuse it only if the same buyer identity and immutable contract match; otherwise reject the second identity with a deterministic conflict/support response. Do not create a second invoice.
6. If the prior claim has expired, allocate a new invoice and atomically update active_payment and active_until before commit.
7. Keep existing identity-row lock and same-identity idempotency. Document one lock order everywhere (identity row, claim row, payment row) to avoid deadlocks.
8. Keep unique TXID and all settlement-time checks. The issuance lock is additional prevention, not a replacement for settlement validation.
A competing insert must be handled through the unique-key conflict path and a fresh transaction/read; never swallow arbitrary integrity errors or retry indefinitely.

## Expiry and late-transfer semantics
- Invoice expiry remains immutable; a new invoice must never extend an old payment window.
- A transfer after expires_at is never credited to that invoice.
- A transaction solidified after expiry may be considered only if independently verified block time is inside the original invoice window and all existing sender, recipient, amount, dual-provider, wallet-proof and unique-TXID checks pass.
- Replacing the active claim after expiry must not erase the old payment row or evidence.
- A late submission for an older invoice must be checked against its exact block-time interval; it must not be assigned to a newer invoice merely because that invoice is now active.
- If evidence is ambiguous, preserve funds as manual-review liability; do not auto-credit either customer.

## Required MariaDB integration tests
Use the same MariaDB major/minor family and transaction isolation as production. SQLite or mocked querysets are insufficient.
1. Two different email identities, same payer + receiver, concurrent issuance: exactly one active invoice; loser receives deterministic conflict/reuse response.
2. Same identity, same payer, concurrent retries: one invoice/payment row; both callers receive same invoice reference.
3. Same payer, different receiver (test-only fixture): independent claims unless policy prohibits.
4. Different payer, same receiver: both issue concurrently; shared receiver is not globally unique.
5. Expired claim replacement: new invoice without modifying old invoice window/evidence.
6. Old in-window transfer submitted after replacement: only original invoice can settle, subject to all checks.
7. Out-of-window transfer: no entitlement, no status promotion, no reassignment.
8. Duplicate TXID submitted to two invoices: at most one settlement succeeds.
9. Missing wallet proof, sender mismatch, changed payer, receiver mismatch, provider disagreement: no settlement.
10. Deadlock/lock-timeout recovery: bounded retry, no duplicate payment/account rows.
11. Migration forward/backward checks on disposable clone and exact schema introspection.
12. Backup/restore round-trip with claim table and foreign keys.
Tests must use independent DB connections/processes or worker threads with separate connections and synchronization barriers; mocked managers are not concurrency evidence.

## Migration and compatibility constraints
- Additive migration only; preserve historical payment, invoice-owner, wallet-proof nonce and settlement rows.
- Do not change recipient back to unique in shared-receiver mode.
- Do not rewrite or fake migration history.
- Confirm MariaDB support for chosen upsert syntax and unique-key behavior against actual deployed version before coding.
- Confirm router placement: claim table belongs in isolated MojProp DB, never default commerce DB.
- Verify old application versions fail closed or remain compatible during deployment; do not serve mixed allocator versions where one can issue without the claim lock.
- Deploy code and migration only after a maintenance/compatibility plan prevents unguarded allocator traffic.

## Related policy discrepancy — email OTP
Current public checkout explicitly states no email OTP is required and calls issue_invoice(..., email_proof=""). Separate OTP handlers exist but are not part of ordinary public invoice path. The 2026-11-23 production acceptance document says OTP is mandatory. Owner policy must select and document one behavior. Regardless, email OTP is not a substitute for TIP-191 wallet ownership proof.

## Release decision
No-go until schema, atomic allocator, MariaDB concurrency tests, expiry/recovery semantics, migration compatibility, backup/restore, treasury reserve, payout rail, final rules and private delivery are independently proven. Do not enable live order flag, issue invoices, ask buyers to transfer TRX, or deploy this proposal as-is.

This document records a design direction, not a claim that the gap has been fixed.