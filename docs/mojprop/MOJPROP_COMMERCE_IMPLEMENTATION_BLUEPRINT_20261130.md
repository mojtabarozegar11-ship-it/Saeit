# MojProp Commerce Implementation Blueprint — Independent Domain and Database

Date: 2026-11-30
Status: Source-backed implementation blueprint; no code/schema/production change.
Scope: mojprop.top and www.mojprop.top only. Existing MojPlayWin commerce behavior must remain unchanged.

## 1. Critical architecture correction

Do NOT transplant or relabel the current mpw_commerce app as MojProp commerce.

Source review establishes that mpw_commerce is MojPlayWin-specific:
- mpw_commerce/buyer_orders.py::_allowed() admits only mojplaywin.com and www.mojplaywin.com.
- It creates core.Order and core.OrderItem from core.Product.
- mpw_commerce/buyer_wallets.py uses the MojPlayWin domain in signed wallet challenges and binds challenges to core.Order and the Django auth user.
- mpw_commerce/models.py contains invoices, receipts, fulfillment, wallet challenges, order requests, subscriptions and signal research issues, but several models FK to core.Order, core.OrderItem, core.Agent and AUTH_USER_MODEL.
- services/mpw_walletless_commercial_intent.py coordinates payment, invoice, receipt, webhook, ledger and fulfillment transitions over the existing core and mpw_commerce models.
- services/mpw_trx_commercial_web.py builds its commerce flow from core.Product, core.Order, core.OrderItem and mpw_commerce models.
- The current router sends only eight prop_firm simulation/payment models to the mojprop alias; it does not isolate either brand's complete commerce graph.

Moving these existing models to the MojProp alias would risk breaking MojPlayWin and would not remove their cross-app/shared-user dependencies. The correct approach is a new MojProp-owned bounded context with a separately owned schema and service layer.

## 2. Target application boundary

Create a dedicated Django app, provisionally named mojprop_commerce, whose models have no Django FK/M2M to core, mpw_commerce or AUTH_USER_MODEL.

Minimum MojProp-owned aggregates:

| Aggregate | Minimum records | Invariants |
|---|---|---|
| Catalog | Product, immutable offer/terms snapshot | Versioned terms and price; no live dependency on MPW Product |
| Buyer identity | Buyer subject/reference, wallet ownership challenge | Opaque subject ID; no relational FK to another DB's user |
| Lead/manual service | Lead, quote/offer, acceptance evidence, delivery evidence | A lead or proposal is not a paid order |
| Order | Order, order line, immutable product/price/terms snapshot | Each order belongs to one MojProp buyer and catalog version |
| Payment | Payment intent, invoice, chain receipt, webhook/inbox event | Receiver/network/asset/amount bound to immutable invoice; unique TXID per chain/network |
| Ledger | Credit/debit/reversal/reconciliation entry | Append-only accounting; idempotent references |
| Fulfillment | Entitlement, service activation, private delivery receipt | Payment finality precedes paid entitlement |
| Signals | Plan, subscription, research issue, publication and delivery receipt | Paid access derived from verified receipt and active entitlement |
| Operations | Outbox, inbox, audit event, reconciliation batch | Idempotent processing and durable recovery |

Existing core.MojPropRequest, core.MojPropOffer and core.MojPropDeliveryEvidence are lead/offer/handoff records, not paid orders. A migration plan must decide whether to move these records into the new app or keep them read-only during a controlled transition. Never reinterpret them as orders or invoices.

## 3. Database and model rules

- Configure a dedicated mojprop database alias only for the complete new MojProp app model set.
- Give the MojProp runtime DB user access only to the MojProp database; do not reuse MojPlayWin credentials.
- Run new app migrations on the MojProp alias only. Add router tests rejecting MojProp models on default and non-MojProp models on mojprop.
- No FK/M2M may cross database aliases. Use UUID/opaque external references and validate them through a service boundary.
- Do not rely on cross-alias transaction.atomic(); a transaction is atomic only within one database connection.
- Keep buyer identity as a random opaque subject_id (or scoped identity token), plus only the minimum necessary contact snapshot. Do not FK to Django's user table.
- Store catalog, price, currency, fees, delivery, refund and risk terms snapshots on the order.
- Store a unique normalized chain transaction key scoped to network/chain and immutable invoice attribution.
- Keep ledger records append-only with unique idempotency keys. Corrections are compensating entries, not edits/deletes.
- Use a transactional outbox for post-commit actions and an inbox/idempotency table for inbound webhook/chain events.
- Use explicit repository/service APIs for any data that must be read from a shared system. No ORM joins across databases.

## 4. MojPlayWin protection boundary

Do not change or route the existing mpw_commerce models in the MojProp implementation.

Preserve:
- MojPlayWin domain admission rules and signed challenge domain text.
- Existing MPW core.Order / core.Product behavior.
- Existing MPW invoice, receipt, fulfillment, signal subscription and private-download paths.
- Existing MPW database router and migration history.

Every MojProp change must include regression tests proving MojPlayWin commerce routes remain on their existing database and continue to reject MojProp hostnames.

## 5. Dependency map discovered from source

### Existing MojPlayWin commerce models

- CommerceInvoice.order -> core.Order (one-to-one).
- CommerceReceipt.invoice -> CommerceInvoice (one-to-one).
- CommerceFulfillment.item -> core.OrderItem (one-to-one).
- BuyerWalletChallenge.order -> core.Order; customer -> AUTH_USER_MODEL.
- CommerceOrderRequest.buyer -> AUTH_USER_MODEL; order -> core.Order; requested_product_id is a scalar product reference.
- SignalSubscription.item -> core.OrderItem.
- SignalResearchIssue.agent -> core.Agent; reviewer -> AUTH_USER_MODEL.

### Existing core commerce models

- Product.owner -> AUTH_USER_MODEL; Product.knowledge_article -> core.KnowledgeArticle.
- Order.customer -> AUTH_USER_MODEL.
- OrderItem.order -> core.Order; OrderItem.product -> core.Product.
- PaymentIntent.order -> core.Order.
- LedgerEntry.order -> core.Order.
- PaymentWebhookEvent.payment_intent -> core.PaymentIntent.
- MojPropOffer.lead -> core.MojPropRequest; created_by -> AUTH_USER_MODEL.
- MojPropDeliveryEvidence.offer -> core.MojPropOffer.

### Service-level coupling

- mpw_commerce/buyer_orders.py directly creates shared core.Order / core.OrderItem.
- mpw_commerce/buyer_wallets.py queries core.Order and creates wallet challenge rows.
- mpw_commerce/signal_subscriptions.py queries core.OrderItem, PaymentIntent, CommerceInvoice, LedgerEntry, PaymentWebhookEvent and CommerceFulfillment.
- services/mpw_walletless_commercial_intent.py coordinates payment intent, invoice, receipt, webhook event, ledger, order item and fulfillment state.
- services/mpw_trx_commercial_web.py directly reads/writes core product/order/item and MPW payment models.
- Existing MPW flow uses transaction.atomic() over its active/default connection and cannot support a separate MojProp database by changing one router.

## 6. Implementation sequence

### Phase 0 — freeze and baseline
- Preserve the current MPW commerce app and current MojProp lead workflow.
- Capture current migration heads and relevant test baselines from CI.
- Establish a test-only independent MojProp DB configuration; do not configure production secrets or connect to production.

### Phase 1 — create bounded context (source-only)
- Add mojprop_commerce with new MojProp-owned models and explicit UUID identifiers.
- Add a dedicated router that routes only mojprop_commerce model labels to mojprop.
- Add settings validation: if the alias is enabled, require the dedicated URL, distinct DB identity, supported environment and explicit migration authorization.
- Add tests proving no mojprop_commerce model has a relation to core, mpw_commerce or AUTH_USER_MODEL.
- Add tests proving the router rejects cross-database relations and migrations.

### Phase 2 — services and API
- Implement separate MojProp catalog, order, invoice, receipt, ledger, wallet-proof, fulfillment and signal services.
- Make service entry points accept an explicit database alias/repository, not ambient connection.
- Add signed webhook verification, replay protection, idempotency and chain finality verification before any paid state transition.
- Add outbox/inbox and reconciliation workers explicitly bound to the MojProp tenant/database.
- Keep public invoice and paid checkout gates closed until security review.

### Phase 3 — legacy lead transition
- Decide whether legacy lead/offer records stay in shared core temporarily or migrate into new MojProp tables.
- If migrating, use stable external IDs, deterministic backfill, record-level checksums and a reversible mapping.
- Quarantine duplicate, orphaned or contradictory leads/offers.
- Never map a lead, accepted quote or handoff reference into a paid order or receipt without independent evidence.

### Phase 4 — test and operational proof
- Run model/router/migration tests, full MPW regression suite, cross-tenant isolation tests, guessed-ID tests, webhook replay tests, concurrent idempotency tests, transaction consistency tests and outbox recovery tests.
- Prove a production-like backup and restore for the dedicated DB before any live cutover.
- Verify actual deployed MojProp Passenger worker, DB alias, DB identity and host routing independently.

### Phase 5 — separately authorized cutover
- Produce a measured cutover/rollback plan.
- Require explicit approval for production DB provisioning, migration, secret installation, deployment, restart, host admission and payment activation. These are separate approvals.

## 7. Acceptance gates

1. New MojProp app models are independent from MPW/core/auth relational tables.
2. Router sends every MojProp commerce model to the dedicated alias and no other model to that alias.
3. Dedicated runtime credentials cannot read/write MPW DB; MPW credentials cannot read/write MojProp DB.
4. No cross-database FK/M2M and no hidden ORM join remain.
5. Every order contains immutable catalog and legal/commercial terms snapshots.
6. Payment receipt, ledger and entitlement changes are atomic in MojProp DB.
7. Duplicate TXID, webhook, nonce, idempotency key or task retry cannot double-credit or double-fulfill.
8. Paid signal access is impossible without finalized payment and active entitlement; delivery receipts are durable.
9. MojPlayWin regression suite remains green and its existing routes remain bound to its existing DB.
10. Independent backup/restore and rollback are demonstrated from a production-like copy.
11. Actual live Worker and DB alias are proven from host-side evidence.
12. No commercial release until wallet-signature verification, receiver custody, chain settlement and fulfillment are separately proven.

## 8. Current release blockers

- The existing mojprop alias is opt-in and disabled by default.
- Existing router only isolates eight simulation/payment model labels.
- Existing MPW commerce app is host-bound to MojPlayWin and coupled to core/auth models.
- MojProp lead/offer records are not paid orders.
- Starter30 invoice issuance remains fail-closed pending genuine wallet signature verification and durable nonce/replay controls.
- Paid signal publication/trading/delivery remain disabled.
- Authoritative live MojProp Passenger worker binding remains unproven.

## 9. Non-actions and safety

This blueprint does not create or migrate models, alter settings, change credentials, connect to production databases, run migrations, deploy code, restart Passenger, open checkout, issue invoices, contact customers or transfer TRX. All such operations remain separately gated and require explicit owner authorization.


## 8. Source implementation status — 2026-11-30

The first source implementation is now present on the PR branch; this is not a production release.

- New app: `mojprop_commerce`; registered independently in Django settings.
- Tenant-owned records: buyer, catalog product, lead, quote, order, order line, invoice, chain receipt, append-only ledger entry, wallet challenge, entitlement, transactional outbox and inbound inbox.
- Signal records: signal plan, paid-term subscription, versioned research issue and per-subscription delivery receipt.
- No relational foreign keys to `core`, `mpw_commerce` or Django auth are defined in the new app.
- New MojProp model labels are routed only to the `mojprop` alias. The router blocks their migration on `default`, even when the alias is not configured. Legacy simulation routing retains its prior opt-in behavior.
- Payment evidence primitives include a pure invoice/payer binding validator, but the settlement entry point `record_finalized_native_receipt` deliberately rejects every caller-supplied receipt because no trusted TRON verifier exists. No invoice/order can be marked paid through this implementation.
- Signal activation checks a paid order, paid invoice and stored chain receipt; delivery recording checks active subscription, published issue, plan match, term bounds and idempotency.
- Ledger model applies application-level guards against instance update/delete and queryset update/delete/bulk_create; corrections are intended to use compensating entries. Database-level immutability (triggers/privileges and bypass-path review) is not yet implemented or proven.
- Initial migrations: `0001_initial.py` for commerce core and `0002_signal_commerce.py` for signal plans/subscriptions/research/delivery.
- Tests cover cross-app relation boundaries, router behavior, ledger immutability, payer binding and fail-closed service aliases.

### Not implemented / not proven

- No cryptographic TRON message-signature verifier adapter, invoice issuance endpoint, chain RPC finality adapter, webhook authentication, worker/cron, public API, signal publisher or customer delivery channel exists yet.
- No independent MojProp database has been provisioned or migrated. The alias is intentionally absent unless explicit environment configuration is supplied.
- CI for the latest branch head is pending at the time of this update; earlier validation success does not certify later commits.
- No deployment, restart, customer checkout, invoice, payment, TRX transfer or revenue event occurred.

Release remains closed until adapter security review, tenant DB provisioning/restore proof, end-to-end tests, host/worker proof and separately authorized deployment/payment activation.
