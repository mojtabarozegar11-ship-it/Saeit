# MojProp Starter30 — shared receiver attribution decision

Date: 2026-11-28
Status: architecture decision only; runtime implementation and production release are not approved by this document.

## Owner constraint

Use only the one owner-approved receive-only TRON wallet for incoming Starter30 fees. Do not introduce per-invoice receiving wallets, secondary collection wallets, private-key custody, sweeping, or automated transfers.

## Decision

Keep the shared receiver, but do not enable automatic invoice issuance or automatic buyer activation until the sender has been cryptographically bound to the invoice.

A user-typed TRON address is not proof of wallet ownership. A public transaction ID is not proof that the person submitting it controls the sender wallet. The existing optional payer field and conditional sender comparison are insufficient.

## Existing wallet-proof work discovered

The repository already contains `prop_firm/starter30_wallet_proof_contract.py` and a dedicated offline test suite. The contract generates a server-signed, invoice-bound nonce and canonical message, and fails closed unless both a trusted server-side signer-recovery adapter and durable one-time nonce-claim callback are supplied. This is useful prior work and must be reused rather than rebuilt.

However, the contract currently hardcodes `_DOMAIN = "mojplaywin.com"`, while this commercial product is now `mojprop.top`. It is not connected to checkout, invoice issuance, durable nonce storage, or live settlement. The existing wallet-proof production acceptance document also explicitly describes it as source-only and says the pinned production source bundle must not change until the listed finance, backup/restore, and compatibility controls are proven.

The current `requirements.txt` does not declare a server-side TronWeb dependency. Repository search finds references to `verifyMessageV2` in documentation and browser-side TronWeb usage elsewhere, but no implemented server-side recovery adapter. Existing wallet-proof unit tests inject mock recovery callbacks; they do not prove real signature recovery.

Therefore the next implementation is integration and controlled domain migration—not inventing a second wallet-proof design. The actual server-side TronWeb v2 verifier and durable MariaDB nonce adapter still need to be implemented and independently audited.

## Required implementation sequence

1. Reuse the existing wallet-proof contract; correct its origin binding to the official MojProp domain through a reviewed, versioned change. Do not silently accept either MojPlayWin or MojProp origins.
2. Implement a wallet-ownership challenge using a supported TRON wallet signing flow. The challenge must be server-generated, single-use, short-lived, domain-bound to `mojprop.top`, network-bound to TRON mainnet, and bound to the checkout session and buyer identity.
3. Verify the signature server-side against the claimed Base58Check address using an audited TronWeb v2 recovery adapter. Never accept a browser-supplied verification boolean or unsigned address claim.
4. Implement a durable, atomic, unique nonce-claim ledger in the isolated MojProp MariaDB. Replay protection must work across workers and restarts. Do not reuse `banknew.LoginChallenge`: its module documentation says it is not installed/routed in the shared application and it serves a separate Google-login flow.
5. Require the verified sender address before issuing an invoice. Persist the canonical 0x41-prefixed sender address and proof reference with the invoice; do not persist signatures or secrets longer than necessary.
6. Wire `require_unambiguous_payer_claim` into the locked settlement transaction. Reject missing sender binding and overlapping invoice windows for the same sender/receiver. Preserve manual review for ambiguous, late, duplicate, or conflicting transactions.
7. Keep the receive address shared. The migration history contains both `0006_unique_invoice_receivers.py` (makes recipient unique) and `0009_single_owner_receiver.py` (reverts recipient to non-unique). The latter is the intended forward correction; do not apply 0006 alone for a shared receiver. Critically, the current `starter30_paid_admission.py` required-migration set includes 0006 but omits 0009, while its single-receiver schema branch checks the payer column and returns without verifying that the physical recipient index is non-unique. This is a source-level release-gate gap: a database that has 0006 but not 0009 may pass the current lineage check yet reject a second invoice using the shared receiver. Require 0009 in the forward migration lineage and verify the actual physical schema before any release. Preserve existing invoices; do not rewrite or deduplicate customer records.
8. Verify dual independent solidified TRON proofs against exact sender, receiver, native asset, amount, timestamp and invoice window. Only then atomically assign the transaction and create the simulated account.
9. Add offline tests for forged signatures, replayed challenges, expired challenges, wrong domain/network, wrong sender, concurrent invoices, overlapping payer windows, duplicate txids, late payments, and historical invoice recovery. Add a regression proving that single-receiver mode rejects the 0006-without-0009 schema.
10. Keep public checkout closed until code, tests, isolated production schema, effective runtime source, seller eligibility, custody, reward reserve, payout rail, delivery and recovery gates are independently verified.

## Migration and nonce findings

- Migration 0009 exists in the current main source and reverses the unique-recipient field introduced by 0006. This corrects the model's shared-wallet intent at the migration-file level; it does not prove that production has applied 0009.
- The paid-admission migration lineage currently requires 0006 but not 0009. Its single-receiver physical-schema branch does not check the recipient index. This must be corrected before the release gate can certify the shared-receiver schema.
- A separate `banknew.LoginChallenge` table has a unique nonce digest, but the module states it is not installed/routed in the shared application and it belongs to a separate Google-login flow. It is not a valid MojProp wallet-proof nonce store.
- No live production migration state or actual physical recipient index is established by this source review.

## No-go actions

This decision does not authorize production deployment, database writes or migrations, Passenger repairs/restarts, customer email, invoice issuance, real TRX collection, signing, transfers, refunds, reward payouts, new spend, or changing owner wallet configuration.

## Acceptance criteria

- One approved receive wallet remains the only receiver.
- Every new invoice has a cryptographically verified sender binding.
- Every challenge is bound to mojprop.top, TRON mainnet, the exact buyer, invoice, sender, receiver, amount and terms.
- Nonces are claimed exactly once in durable shared storage.
- A sender cannot have overlapping active invoice windows for the same receiver.
- The settlement guard is invoked inside the same locked transaction that commits payment.
- The migration lineage includes the shared-receiver correction and the physical recipient index is non-unique when single-receiver mode is enabled.
- Duplicate and ambiguous payments never create buyer entitlement.
- Existing records remain intact and are reconciled separately.
- Production payment remains closed until all independent release gates pass.
