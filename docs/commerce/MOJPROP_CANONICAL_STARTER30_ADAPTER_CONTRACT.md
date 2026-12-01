# MojProp canonical Starter30 commerce adapter contract

Status: implementation contract; payment release remains CLOSED.
Scope: bridge the tenant commerce ledger (`mojprop_commerce`) to the legacy
simulation engine (`prop_firm`) without creating a second payment authority.

## 1. Authority and identifiers

- `mojprop_commerce.Order` and `Invoice` are the sole commercial source of truth.
- `Invoice.invoice_ref` (UUID) is the only public/canonical invoice identity and
  the only invoice identity accepted by the wallet-proof contract.
- `prop_firm.PropSimulationInvoiceOwner.invoice_ref` remains a private legacy
  simulation reference. It is not a payment invoice and must never be passed
  to `claim_wallet_nonce_once()` or wallet-proof ticket creation.
- Add an explicit, immutable adapter mapping row in the `mojprop` database:
  canonical `Invoice` (one-to-one), legacy invoice reference (unique bounded
  string), `OrderLine` (one-to-one), legacy invoice-owner PK, adapter version,
  created timestamp. Store no raw email or wallet secret in this row.
- Do not add a Django FK between commerce and legacy models unless the router's
  relation policy is deliberately redesigned and separately reviewed. The
  adapter resolves both sides by IDs on the same explicit DB alias.
- `Starter30SimulationLink` has its own narrowly scoped router in
  `mojprop_commerce/db_router.py`. It is registered before the historical
  `config/mojprop_db_router.py`, whose exact reviewed 12-file source-bundle
  hash remains unchanged. This keeps the new model tenant-routed without
  silently revising the protected production source bundle.

## 2. Database and transaction preconditions

- Every adapter read/write uses `using="mojprop"`; never fall back to `default`.
- The dedicated tenant DB must be positively identified, backed up, restorable,
  and have both app migration lineages physically verified before enabling the
  adapter. A configured alias alone is insufficient.
- `MPW_MOJPROP_DB_ALIAS_ENABLED` must be explicitly true in the intended
  environment before legacy simulation models can be routed to this DB.
- Commerce and legacy simulation rows must be on the same physical database
  connection for atomic cross-app state changes. If that cannot be proven,
  do not attempt a distributed dual-write; use a durable outbox/saga with
  reconciliation and keep paid activation closed until implemented.
- No migration, DB binding, restore, deploy, or release-flag change is part of
  this contract document.

## 3. Starter30 order and invoice creation

Within one `transaction.atomic(using="mojprop")`:

1. Validate active SKU `mojprop-starter30`, exact 30 TRX price, immutable terms
   snapshot, buyer identity and idempotency key.
2. Create/lock the tenant `Buyer`, `Order`, `OrderLine`, and canonical `Invoice`.
3. Create a persistent `WalletChallenge` bound to that buyer, canonical invoice
   UUID, `tron-mainnet`, expected sender, expiry, nonce digest and message
   digest. `Invoice.wallet_challenge_ref` must equal its `challenge_ref`.
4. Create the legacy `PropSimulationInvoiceOwner` and the private adapter map.
   The legacy reference is generated once and stored only in the mapping.
5. Commit all rows together; only then return the signed challenge ticket and
   exact plaintext message. If any step fails, roll back all records.

No TRX transfer is requested until the buyer completes server-side signature
recovery and the nonce claim is atomically accepted. The wallet signature proves
control of the payer address; it does not prove payment.

## 4. Wallet proof boundary

- **Implemented on the current PR branch:** `tronweb@6.5.2` is pinned in
  `tools/tron-wallet-verifier/package-lock.json`; Node.js 22.23.5 is provisioned
  by both CI workflows. The server-side adapter calls `Trx.verifyMessageV2`
  through a bounded, no-shell subprocess and returns only the recovered address.
  The official API is a local recovery utility and makes no chain request.
- `verify_wallet_proof()` now defaults to this pinned adapter when no test
  override is supplied. The durable nonce-claim callback remains mandatory.
- Recover the Base58Check address from the exact canonical challenge message;
  compare it to `Invoice.expected_sender` in constant time.
- Verify ticket age, site, network, amount, canonical invoice UUID, buyer
  digest, terms digest, sender and recipient before claiming the nonce.
- Persist challenge state and atomically claim the nonce on `mojprop`; a nonce
  claim is replay prevention, not cryptographic verification.
- Missing Node runtime/library, unsupported signature, wrong address, stale
  ticket, missing challenge row, DB outage or replay => hard rejection; never
  fallback to browser booleans, email verification, or a chain-observed sender.
- Local proof: TronWeb self-test and Django adapter/proof integration tests pass;
  the Node package audit reports zero vulnerabilities. Tests generate fresh
  ephemeral signing keys with the Node cryptographic RNG; keys are held only in
  the test process and are never logged or persisted.

## 5. Payment finality and activation

1. Verify the same native TRX transaction independently through two trusted
   providers; require matching mainnet transaction semantics, sender, single
   designated recipient, exact `30_000_000` SUN, invoice window, block and
   solidification/finality evidence.
2. Provider disagreement, duplicate TXID, wrong amount/recipient/sender,
   expired invoice, token transfer, unsupported transaction or unavailable
   provider => manual review; do not mark paid.
3. After provider verification, open one `transaction.atomic(using="mojprop")`,
   lock canonical invoice/order/mapping/legacy owner/payment rows, re-check all
   state, and enforce unique `(network, txid)`.
4. In that transaction, persist typed verifier-issued receipt evidence, mark
   invoice and order paid, append one idempotent immutable ledger entry, mark
   legacy payment and invoice owner settled, and create the Starter30
   simulation entitlement/account through the existing guarded engine.
5. Any partial mismatch or missing legacy row => rollback and manual review;
   never credit only one ledger or activate an unpaid account.

Caller-supplied receipt fields are not evidence. The existing
`record_finalized_native_receipt()` rejection must remain until a typed,
trusted verifier-evidence boundary exists.

## 6. Required integration test matrix

- UUID canonical invoice accepted; legacy `MOJPROP30-*` reference rejected by
  wallet-proof and nonce-claim APIs.
- Duplicate mapping, duplicate idempotency key, duplicate TXID and concurrent
  invoice issuance are race-safe and cannot create duplicate entitlements.
- Transaction rollback leaves no orphan order, invoice, wallet challenge,
  legacy owner, payment, ledger row or account.
- Wrong buyer, wrong terms, wrong network, wrong sender, wrong recipient,
  wrong atomic amount, expired ticket and replay all fail closed.
- A valid signature alone never marks paid; a valid chain transfer without
  wallet proof never marks paid.
- Provider disagreement, non-final transfer and provider outage never settle.
- Successful settlement updates commerce and simulation records atomically;
  repeat settlement returns the same result without a second ledger/account.
- Router tests prove all commerce and legacy rows resolve only to `mojprop`
  and no cross-tenant/default fallback occurs.
- Production-readiness tests prove absent DB identity, migration lineage,
  cryptographic verifier, dual-provider finality, payout attestations or release
  approval keeps invoice issuance disabled.

## 7. Explicit non-goals / release gates

This adapter does not yet create/persist buyer challenges, wire a durable
nonce-claim database callback into a live buyer route, issue invoices, verify
TRON chain transfers, settle a ledger, activate accounts, or deliver signals.
It does not authorize production release, enable invoice issuance, move TRX,
sign transactions, promise reward liquidity, or send customer communications.
Separate approvals and verified evidence remain required for DB binding,
deployment, release flags, customer terms, payout reserve and manual payout
operations. Payment release remains CLOSED.
