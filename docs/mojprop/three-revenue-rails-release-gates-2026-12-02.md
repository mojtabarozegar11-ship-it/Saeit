# MojProp — three revenue rails and release gates

**Scope:** `mojprop.top` and `www.mojprop.top` only. The sole signal agent is `mojtaba.bot.ai`.
**Source baseline:** `f3342f650d1a03c77165ec5e27320f03fe9c4995`.
**Purpose:** prevent customer acquisition or order-taking from being treated as progress while a buyer cannot complete payment and receive the purchased product.

## Mandatory release order

1. Complete Prop / Starter30 checkout, settlement, challenge admission, simulation, eligibility, reward calculation, owner-controlled payout workflow, buyer history and recovery.
2. Complete paid signal subscriptions: approved plans, product/order creation, invoice, independent TRON finality, entitlement, reviewed feed publication, private delivery, expiry, renewal, refund/revocation and delivery recovery. One agent only: `mojtaba.bot.ai`.
3. Complete paid education and research reports: actual catalog SKUs, price/rights, order, invoice, independent settlement, private digital delivery or contracted service fulfillment, buyer history, support and recovery.
4. Complete shared reconciliation, support, audit, rate limiting, idempotency, privacy and operational monitoring.
5. Only after each rail passes end-to-end acceptance may MojProp open customer acquisition and commercial order intake.

## Reusable source components

- `core.Order`, `core.OrderItem`, `core.Product`, `core.LedgerEntry` and `core.PaymentIntent`.
- `mpw_commerce.CommerceInvoice`, `CommerceReceipt` and `CommerceFulfillment`; server-side invoice reservation and independently verified atomic settlement.
- `mpw_commerce.buyer_wallets` signed buyer-wallet challenge and server-rate adapter. These functions do not prove a customer-facing MojProp checkout route.
- `mpw_commerce.signal_subscriptions` frozen subscription terms; `services.mojtaba_signal_catalog` fixed USD plan prices; `mpw_commerce.signal_research_delivery` human-reviewed snapshots and private subscription-window rendering.
- `prop_firm/starter30_live.py` and `prop_firm` release gates for the separate Starter30 path.
- `core.academy_views` and education models for course, enrollment, progress and certificates. They do not prove a paid MojProp report order.

## Integration defect repaired in this branch

Before this change, `subscription_access()` rejected every order with a `CommerceInvoice` and only understood the legacy walletless `PaymentIntent` + processed webhook + credit-ledger contract. The central commerce settlement service instead writes `CommerceInvoice` + `CommerceReceipt` + payment ledger and creates a subscription fulfillment outbox item. A paid signal subscription settled through the central invoice rail therefore could not receive its entitlement.

The implementation now accepts the central TRON invoice rail only when authenticated buyer ownership, immutable subscription terms and fixed price, paid order and invoice, owner-approved TRON receiver, matching finalized receipt fields, valid transaction/evidence digests, finalization inside invoice validity, exact payment-ledger reference/metadata, and subscription fulfillment all match. Refund/reversal/debit/chargeback entries revoke access. The legacy walletless route remains separate. An `Order.status == "paid"` flag alone never grants access.

## Remaining hard blockers — do not bypass

### Prop / Starter30
- Production DB alias, production release approval and TRX release remain closed.
- Independent RPC providers previously did not attest the same solidified head; keep invoice/payment release fail-closed until fresh independent finality evidence passes.
- Starter30 product/SKU, production migration lineage, Passenger/Selector registration and delivery/reward-reserve evidence still require resolution.
- No production migration, deploy, paid invoice, accepted TRX or verified sale is established by this document.

### Paid signals
- Public signal plans are prelaunch offers, not a released checkout.
- Current `mpw_commerce` checkout/order views and download host checks are MojPlayWin-specific; do not expose them on MojProp by changing only a host string.
- A MojProp-only exact-host route adapter is still needed for product/order creation, signed payer identity, server invoice, independent TRON finality, entitlement, invoice status/recovery, reviewed feed publication, private delivery, expiry/renewal, refund/revocation and support.
- `publish_reviewed_issue()` is human-reviewed internal publication, not an automated live feed or buyer delivery endpoint. No live feed generator or recurring renewal worker is proven.
- No automatic trading, profit guarantee or implied execution is part of this product.

### Education / reports
- Existing academy is a course-learning subsystem. Its current paid-enrollment check is not a MojProp-specific checkout/fulfillment path.
- MojProp needs approved SKU catalog for reports, briefs and paid education; each item needs rights, fixed USD price, exact deliverable, fulfillment adapter and customer access rules.
- MojPlayWin private-download route is host-locked and must not be repurposed by weakening its domain boundary.
- Manual brief requests and proposal records are leads/quotes, not paid orders or verified revenue.

## Acceptance criteria before customer launch

For each rail, with a fresh isolated test buyer:
1. Canonical MojProp product page exposes only approved SKU/terms.
2. Buyer creates one idempotent order; browser cannot alter product or price.
3. Server issues unique expiring invoice to the one owner-approved TRON address.
4. Two independent providers verify exact transaction and solidified finality; wrong network/sender/recipient/amount, expiry, duplicate and replay are rejected.
5. Order, receipt, ledger and fulfillment outbox commit atomically exactly once.
6. Only the paying buyer receives entitlement; refund/revocation removes it; expiry/renewal boundaries are enforced.
7. Actual purchased artifact/service is delivered privately; failures can be retried idempotently without another payment.
8. Buyer can retrieve invoice, payment status, purchased items, delivery history and support/recovery reference.
9. Independent audit confirms one paid order maps to one receipt, one ledger credit and one fulfillment; unverified orders never count as revenue.
10. Repeat against the exact MojProp hostname and production-like config before separate owner-authorized release.

## Verification boundary

The focused test batch from the isolated worktree used SQLite test settings and included commerce, education, research, signal catalog/entitlement, signal subscription and Starter30 regression modules: **155 passed, 21 warnings**. Django system check passed, migration dry-run found no model changes, Python compilation passed and `git diff --check` passed. This is source/test evidence only; not live payment, production deployment, end-to-end browser purchase or revenue.
