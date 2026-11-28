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

Therefore the next implementation is integration and controlled domain migration—not inventing a second wallet-proof design. The actual server-side TronWeb v2 verifier and durable MariaDB nonce adapter still need to be implemented and independently audited.

## Required implementation sequence

1. Reuse the existing wallet-proof contract; correct its origin binding to the official MojProp domain through a reviewed, versioned change. Do not silently accept either MojPlayWin or MojProp origins.
2. Implement a wallet-ownership challenge using a supported TRON wallet signing flow. The challenge must be server-generated, single-use, short-lived, domain-bound to `mojprop.top`, network-bound to TRON mainnet, and bound to the checkout session and buyer identity.
3. Verify the signature server-side against the claimed Base58Check address using an audited TronWeb v2 recovery adapter. Never accept a browser-supplied verification boolean or unsigned address claim.
4. Implement a durable, atomic, unique nonce-claim ledger in the isolated MojProp MariaDB. Replay protection must work across workers and restarts.
5. Require the verified sender address before issuing an invoice. Persist the canonical 0x41-prefixed sender address and proof reference with the invoice; do not persist signatures or secrets longer than necessary.
6. Wire `require_unambiguous_payer_claim` into the locked settlement transaction. Reject missing sender binding and overlapping invoice windows for the same sender/receiver. Preserve manual review for ambiguous, late, duplicate, or conflicting transactions.
7. Keep the receive address shared. Remove the incompatible assumption that every invoice must have a unique `recipient`; replace it with an explicit migration plan that preserves existing invoices and enforces uniqueness on transaction assignment and invoice references. Do not apply migrations until isolated backup and restore are independently verified.
8. Verify dual independent solidified TRON proofs against exact sender, receiver, native asset, amount, timestamp and invoice window. Only then atomically assign the transaction and create the simulated account.
9. Add offline tests for forged signatures, replayed challenges, expired challenges, wrong domain/network, wrong sender, concurrent invoices, overlapping payer windows, duplicate txids, late payments, and historical invoice recovery.
10. Keep public checkout closed until code, tests, isolated production schema, effective runtime source, seller eligibility, custody, reward reserve, payout rail, delivery and recovery gates are independently verified.

## Explicit incompatibility to resolve

Current source has a shared receiver in `starter30_receiver_pool.py`, but `0006_unique_invoice_receivers.py` makes `PropSimulationPayment.recipient` unique. That migration conflicts with repeated use of one shared receiver. Do not apply it unchanged to production. Review the existing live migration history and physical schema before preparing a forward-only correction.

## No-go actions

This decision does not authorize production deployment, database writes or migrations, Passenger repairs/restarts, customer email, invoice issuance, real TRX collection, signing, transfers, refunds, reward payouts, new spend, or changing owner wallet configuration.

## Acceptance criteria

- One approved receive wallet remains the only receiver.
- Every new invoice has a cryptographically verified sender binding.
- Every challenge is bound to mojprop.top, TRON mainnet, the exact buyer, invoice, sender, receiver, amount and terms.
- Nonces are claimed exactly once in durable shared storage.
- A sender cannot have overlapping active invoice windows for the same receiver.
- The settlement guard is invoked inside the same locked transaction that commits payment.
- Duplicate and ambiguous payments never create buyer entitlement.
- Existing records remain intact and are reconciled separately.
- Production payment remains closed until all independent release gates pass.
