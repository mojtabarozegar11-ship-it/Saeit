# MojProp — three revenue rails and release gates

**Scope:** `mojprop.top` and `www.mojprop.top` only. The sole signal agent is `mojtaba.bot.ai`.
**Source baseline:** `f3342f650d1a03c77165ec5e27320f03fe9c4995`.
**Purpose:** prevent customer acquisition or order-taking from being treated as progress while a buyer cannot complete payment and receive the purchased product.

## Release order (mandatory)

1. Complete Prop / Starter30 checkout, settlement, challenge admission, simulation, eligibility, reward calculation, owner-controlled payout workflow, buyer history and recovery.
2. Complete paid signal subscriptions: approved plans, product/order creation, invoice, independent TRON finality, entitlement, reviewed feed publication, private delivery, expiry, renewal, refund/revocation and delivery recovery. One agent only: `mojtaba.bot.ai`.
3. Complete paid education and research reports: actual catalog SKUs, price/rights, order, invoice, independent settlement, private digital delivery or contracted service fulfillment, buyer history, support and recovery.
4. Complete shared cross-rail reconciliation, support, audit, rate limiting, idempotency, privacy and operational monitoring.
5. Only after each rail passes its end-to-end acceptance suite may MojProp open customer acquisition and commercial order intake.

## Existing reusable components (source-level only)

- `core.Order`, `core.OrderItem`, `core.Product`, `core.LedgerEntry` and `core.PaymentIntent` provide shared order/accounting primitives.
- `mpw_commerce.CommerceInvoice`, `CommerceReceipt` and `CommerceFulfillment` provide an independent invoice/receipt/outbox schema. `mpw_commerce.invoicing` and `mpw_commerce.settlement` contain server-side invoice reservation and independently verified, atomic settlement logic.
- `mpw_commerce.buyer_wallets` contains a signed buyer-wallet challenge and server-rate adapter. MojProp-specific, exact-host customer adapters now exist in `mpw_commerce.mojprop_checkout_views` for order creation, wallet challenge/signature and invoice issuance; source registration is in `config/urls.py`. These are source-level integrations only, not proof of live runtime or a released checkout.
- `mpw_commerce.signal_subscriptions` stores frozen weekly/monthly/quarterly plan terms; `services.mojtaba_signal_catalog` defines the current USD prices; `mpw_commerce.signal_research_delivery` supports human-reviewed research snapshots and private subscription-window rendering.
- `prop_firm/starter30_live.py` and the `prop_firm` release gates provide the separate Starter30 invoice/settlement path.
- `core.academy_views` and the education models provide course, enrollment, progress and certificate primitives. They do not by themselves establish a paid MojProp report/course order.

## Confirmed integration defect repaired in this source branch

Before this change, `subscription_access()` rejected every order with a `CommerceInvoice` and only understood the legacy walletless `PaymentIntent` + processed webhook + credit-ledger contract. The central commerce settlement service, however, writes `CommerceInvoice` + `CommerceReceipt` + a payment ledger entry and creates a subscription fulfillment outbox item. A paid signal subscription settled through that central invoice rail therefore could not receive the subscription entitlement.

The implementation now accepts the central TRON invoice rail only when all of the following match: authenticated buyer ownership, immutable subscription terms and fixed price, paid order and invoice, owner-approved TRON receiver, matching finalized receipt fields, valid transaction/evidence digests, finalization inside the invoice validity window, exact payment-ledger reference and metadata, and a subscription fulfillment record. Refund/reversal/debit/chargeback entries continue to revoke access. The existing legacy walletless route remains supported with its own evidence checks. An `Order.status == "paid"` flag alone never grants access.

## Remaining hard blockers — do not bypass

### Prop / Starter30

- Production DB alias, production release approval and TRX release remain closed.
- Independent RPC providers previously did not attest the same solidified head; invoice/payment release must remain fail-closed until fresh independent finality evidence passes.
- Starter30 already has a dedicated source-level SKU identity (MOJPROP-STARTER30) and a separate prop_firm.PropSimulationPayment invoice/settlement path; do NOT create a duplicate generic MojPlayWin Product SKU or reuse product 1467. What remains unproven is production activation: isolated DB migration lineage and physical schema through 0011, safe backup/restore and rollback, MojProp Passenger/WSGI registration, live two-provider TRON finality, legal seller/terms, verified reward reserve and real payout rail, private delivery/recovery, and explicit release approval.
- No production migration, deploy, paid invoice, accepted TRX or verified sale is established by this document.

### Starter30 catalog and payment identity clarification (2026-12-04)

The current main-branch source already defines the single Starter30 product identity as MOJPROP-STARTER30, fixed at 30 native TRX (30,000,000 sun), and uses a dedicated isolated payment ledger and custom MojProp checkout route:
- prop_firm/starter30_live.py issues and settles immutable invoice records in the dedicated mojprop database alias.
- prop_firm.PropSimulationPayment stores the product identity, mainnet, owner-approved receiver, exact amount, payer wallet proof, expiry, txID and settlement status.
- prop_firm/starter30_views.py is the MojProp-specific customer route and enforces the MojProp host allowlist in source.
- services/mojprop_starter30_tron_settlement.py validates the product identity, merchant, amount and solidified native-TRX transfer evidence.

This is a custom isolated product path, not a generic shared-catalog core.Product record. The release issue is therefore not simply 'missing SKU': it is whether the isolated production database, runtime, legal merchant, two independent TRON providers, payout reserve/rail and private fulfillment are proven and authorized. Do not solve this by inserting a duplicate generic product, borrowing MojPlayWin product 1467, or weakening tenant boundaries.

The current main source has explicit closed-by-default admission gates. The dedicated checkout returns its closed state unless production, seller, custody, settlement, reward reserve, delivery recovery and owner-approved flags pass; the separate paid-admission gate also checks the effective rules/scorer, 100% reward calculator, owner evidence references, physical schema and migration lineage through 0011_starter30_rate_limit_bucket.

Issue #2392 remains a P0 operational blocker: prior evidence recorded no complete, independently verified isolated restore and incomplete DB capacity/backup proof. Do not run production migrations or enable checkout until the required two-database backup/restore, schema reconciliation, failure-injection rollback proof and explicit release authorization are complete.
## Paid signals

- The public signal plans are prelaunch offers, not a released checkout.
- MojPlayWin's generic checkout URLs remain tenant-specific and must not be reused by changing only a host string. MojProp has its own exact-host route adapters and independent release flags; do not treat their presence in source as production availability.
- MojProp's source route adapters now bind buyer/order/tenant identity, enforce HTTPS, exact host, authentication, CSRF and independent flags for order, wallet challenge/signature and invoice creation. PR #3078 adds a read-only buyer-owned order/invoice status endpoint with no-store responses, cross-tenant 404 isolation and receipt-backed paid-state reporting. Exact-head CI and full integration acceptance are still required; shared rate-limit verification, production worker/runtime binding, live database/backup evidence and end-to-end settlement/delivery remain hard blockers.
- `publish_reviewed_issue()` is a human-reviewed internal publication function, not an automated live feed or buyer delivery endpoint. No signal generation, recurring renewal worker, paid feed publisher or complete support/revocation portal is proven.
- No automatic trading, profit guarantee or implied execution is part of this product.

### Education / reports

- The existing academy is a course-learning subsystem, not a MojProp-specific commercial checkout. A prior defect allowed `Order.status == "paid"` to unlock enrollment without independent receipt evidence. This branch now requires a buyer-owned USD order with an exact item-total reconciliation, paid TRON `CommerceInvoice`, matching finalized `CommerceReceipt`, exact payment ledger record, digital fulfillment grant and no later refund/reversal/debit/chargeback. The same predicate is rechecked on lesson access, lesson completion, assessments and certificate issuance. This repairs entitlement admission only; it does not create the missing MojProp product checkout or catalog.
- MojProp needs a distinct approved SKU catalog for reports, research briefs and paid education; each item needs rights, fixed USD price, exact deliverable, fulfillment adapter and customer access rules.
- The MojPlayWin private-download route is host-locked and must not be repurposed by weakening its domain boundary.
- Manual brief requests and proposal records are leads/quotes, not paid orders or verified revenue.

## Acceptance criteria before any customer launch

For each of the three rails, use a fresh isolated test buyer and prove the complete sequence:

1. Public MojProp product page resolves on canonical host and exposes only the intended SKU/terms.
2. Authenticated or securely guest-bound buyer creates one idempotent order; price and product cannot be altered by the browser.
3. Server issues a unique, expiring invoice to the one owner-approved TRON receive address; no arbitrary wallet/amount/recipient is accepted.
4. Two independent providers verify the exact transaction and solidified finality; duplicate, wrong-network, wrong-sender, wrong-recipient, wrong-amount, expired and replayed transactions are rejected.
5. Order, receipt, ledger and fulfillment outbox commit atomically exactly once.
6. Only the paying buyer receives the entitlement; refund/reversal/revocation removes it; expiry and renewal boundaries are enforced.
7. Actual purchased artifact/service is delivered privately; delivery failure can be retried idempotently without another payment.
8. Buyer can retrieve invoice, payment status, purchased items, delivery history and support/recovery reference.
9. Independent audit confirms one paid order maps to one receipt, one ledger credit and one fulfillment; no unverified order is counted as revenue.
10. Repeat the test against the exact MojProp hostname and production-like configuration before owner-authorized release.

## Current verification boundary

The focused test batch run from this worktree used the isolated SQLite test settings and included commerce, education, research, signal catalog/entitlement, signal subscription and Starter30 regression modules. Result: **155 passed, 21 warnings**. Django system check passed, migration dry-run reported no model changes, Python compilation passed and `git diff --check` passed. This is source/test evidence only; it is not a live payment, production deployment, end-to-end browser purchase or revenue result.

## Education entitlement repair (this cycle)

- Added `has_verified_paid_order_item()` as a shared read-only predicate for paid digital entitlements. It checks buyer ownership, paid order, USD line-item total reconciliation, TRON mainnet invoice and approved receiver, sender/receipt match, finalization inside the invoice validity window, transaction/evidence digest shape, exact payment-ledger record, digital fulfillment grant, and absence of refund/reversal/debit/chargeback entries.
- Paid education enrollment now rejects a bare paid order flag or an unverified IRR/legacy row. Only a verified digital CommerceInvoice receipt unlocks the course.
- The same paid entitlement is rechecked at lesson read, lesson completion, assessment read/submission and certificate issuance, so a later refund or reversal closes access. Free course and free-preview behavior remains unchanged.
- Added tests for paid-flag-only rejection, verified TRON receipt admission and refund-triggered revocation.
- Focused validation after the repair: 31 passed, 14 warnings; prior broader cycle batch: 155 passed, 21 warnings. No schema change required.
