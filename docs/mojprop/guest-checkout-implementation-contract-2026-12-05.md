# MojProp guest checkout — implementation contract

**Status:** design/acceptance contract only; no customer route or payment release.
**Tenant:** `mojprop.top` and `www.mojprop.top` only.
**Excluded:** MojPlayWin checkout, Starter30 prop-firm simulation-payment rail, signal publication, production DB activation, wallet transfers and deployment.

## 1. User journey

1. Buyer selects one fixed, published MojProp SKU and asset TRX. No quote request, registration, login or wallet-signature step.
2. Server creates/reuses a short-lived MojProp guest principal and secure browser owner cookie. Email is optional contact/recovery data, never the authentication factor.
3. Server resolves the SKU, rights, price and fulfillment class from the approved catalog. The browser cannot supply price, USD conversion, receiver, amount, fulfillment type, site identity or entitlement.
4. Server creates one idempotent pending order and a TRON invoice for the single owner-approved receive address. Invoice displays exact network, recipient, exact native TRX amount, expiry, order reference and no-refund/return handling terms as legally approved.
5. The customer sends the exact amount. The server verifies the transaction from two independent TRON data providers. Both observations must agree on Mainnet, transaction hash, sender, recipient, amount, token/native asset, block time, successful execution and solidified/finalized block identity. A provider disagreement, stale head, missing field, timeout or reorg leaves the invoice unpaid.
6. Only after independent finality verification does one DB transaction persist receipt, payment ledger entry, paid order and per-item fulfillment outbox rows.
7. Customer returns using the secure guest cookie to view order status and retrieve only their own paid deliverables. Email notifications are optional and are not a condition of payment or access.

## 2. Identity and tenant isolation

- Add a MojProp-only guest identity adapter; do not import or patch `services/mpw_trx_guest_commerce.py` because its host and route contract is MojPlayWin-specific.
- Require HTTPS, exact normalized Host allowlist, CSRF on state-changing requests, secure/HttpOnly/SameSite=Lax cookie, short bounded lifetime, `Cache-Control: private, no-store`, `Vary: Cookie`, `Referrer-Policy: same-origin`, `X-Content-Type-Options: nosniff`, and `X-Robots-Tag: noindex, nofollow`.
- Cookie token must be signed, purpose-separated, audience-bound to MojProp, expiring, rotated on guest-principal creation, and contain no email, wallet address, order amount or other PII.
- Guest principals use unusable passwords and are created/reused atomically under a unique deterministic session binding. Never trust a client-supplied user/order/site ID.
- Enforce rate limits using a fail-closed shared store. If rate-limit storage is unavailable, do not create a guest or invoice.
- Optional email is verified before it can be used for recovery or notifications. Do not expose order lookup by email alone.
- Every order, invoice, receipt, status response and fulfillment check must assert `site_key == "mojprop"` and guest-principal ownership. MojPlayWin identities and routes remain unchanged.

## 3. Invoice contract without wallet signature

The existing `CommerceInvoice` requires `expected_sender`, `sender_challenge_id` and `sender_signature_verified_at`; current `settlement._verify_evidence` rejects invoices without signed sender binding. A UI-only bypass is prohibited.

Implement an explicit immutable payer binding mode (for example `signed_wallet` or `guest_chain_sender`) with DB constraints:
- `signed_wallet`: existing fields remain mandatory and current signed-wallet semantics remain unchanged.
- `guest_chain_sender`: sender challenge/signature fields are null; sender is not guessed or supplied by the browser. The sender is derived from the independently verified finalized on-chain transfer and persisted to `CommerceReceipt.sender`.
- Invoice amount, recipient, asset/network, quote and expiry are server-generated and immutable after issue.
- Exact amount uniqueness on (network, recipient, amount) remains enforced. Invoice amount is never selected by the browser.
- A guest invoice must use native TRX on TRON Mainnet only for the first release. Do not silently include ETH or token contracts.
- Do not use a memo unless the actual receiver/indexer path demonstrably exposes and verifies it on-chain; never pretend a UI memo is chain-enforced.

## 4. Dual-provider finality and replay safety

- Build a MojProp guest verifier adapter over the existing trusted chain verification primitives; do not accept caller-supplied proof dictionaries, tx hashes as payment evidence, screenshots, wallet signatures or a single provider.
- Query two independent providers directly for the same transaction and solidified block. Require matching transaction ID, sender, recipient, native TRX amount in sun, successful receipt/result, block number/hash/timestamp, and finalized/solidified state.
- Reject internal transfers that do not meet the supported transfer type; reject wrong network, wrong recipient, wrong amount, fee-only transfers, failed/contract calls, duplicate tx hash, expired invoice, pre-issue transfer, post-expiry transfer and any provider mismatch.
- Derive sender from chain evidence. Store normalized evidence digest and both provider identities/observations; never store provider API secrets in evidence.
- Settlement must re-lock invoice, order and idempotency/replay rows; re-check invoice immutable fields and tenant; then atomically create receipt, ledger payment, paid order and fulfillment outbox. Unique constraints on (network, tx hash) and invoice receipt prevent replay.
- If the exact same transaction is submitted twice, return idempotent already-paid only when all persisted evidence and order linkage match; otherwise reject and flag review.

## 5. Status and private fulfillment

- Add a MojProp-host-bound status endpoint. Existing MojPlayWin `/commerce/trx-easy/status/` and `/reconcile/` routes must never be called by MojProp.
- Status endpoint reveals only minimal state for the cookie-owned guest principal: awaiting payment, paid/processing, delivered, expired or review-required. It must not reveal other order IDs, customer records, chain wallet balances or private evidence.
- Digital reports use existing private-file entitlement logic and per-item fulfillment; no public asset URLs. Access is denied on refund, reversal, chargeback, mismatch or tenant mismatch.
- Subscription/service fulfillment remains queued until a separately reviewed idempotent worker proves activation/delivery. A paid order alone never means a signal was delivered.
- Guest order recovery must not depend on email alone; provide a secure owner-cookie recovery flow with expiring, one-time tokens only after email verification.

## 6. Database and migration requirements

- Add explicit payer-binding mode and nullable sender challenge fields with DB constraints enforcing mutually exclusive signed/guest contracts.
- Add a guest-session model or equivalent durable binding with unique digest, tenant, principal, created/expiry/revoked timestamps; store only a keyed digest, never raw cookie token.
- Add immutable invoice fields / provider-evidence rows sufficient to persist dual observations and their common finalized block identity.
- Add tenant-scoped uniqueness and indexes for guest status/recovery lookups.
- Migration must be additive, reversible, tested against production-shaped backup restore in isolated environment; no production migration until separate release authorization and verified backup/rollback.

## 7. Mandatory test matrix

**Positive:** guest session creation; concurrent duplicate session creation; fixed SKU order; repeated idempotency key; invoice creation; both providers agree; exact native TRX transfer; sender derived from chain; atomic receipt/ledger/order/outbox; guest status; private download; retry-safe already-paid response.

**Negative/security:** no cookie; forged/expired/wrong-audience cookie; cookie replay after revocation; wrong Host; HTTP not HTTPS; CSRF failure; rate limiter unavailable; cross-tenant order/invoice; browser-supplied price/recipient/amount/sender/site key; wrong amount/recipient/network; non-native token; failed transfer; pre-issue/post-expiry transfer; one provider unavailable; providers disagree on block/hash/sender/recipient/amount/finality; unfinalized/reorged block; duplicate tx across invoices; duplicate invoice amount; concurrent settlement; refund/reversal; guest A accessing guest B; email-only enumeration; cached private status; MojPlayWin regression.

**Isolation assertions:** MojPlayWin signed-wallet purchase and existing guest checkout tests remain unchanged and pass. MojProp guest route cannot operate on MojPlayWin host; MojPlayWin guest adapter cannot operate on MojProp host.

## 8. Release gates

1. Independent code review of the schema, auth/session, chain verifier, settlement and status paths.
2. Full unit + DB integration + concurrency + security regression suite green.
3. Production-shaped DB backup/restore and rollback evidence in isolated environment.
4. Verify owner-approved receive address custody and dual-provider solidified Mainnet evidence without transferring funds.
5. Legal seller identity, jurisdiction, customer terms, privacy, refund and support terms approved.
6. Production runtime/Passenger binding and migration lineage verified.
7. Separate explicit authorization for production migration/deploy and payment enablement.

Until every gate passes, customer invoice issuance and settlement flags remain disabled. No payment, transfer, paid order or revenue may be claimed.
