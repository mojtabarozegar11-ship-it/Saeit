# MojProp Commerce Database Isolation — Architecture Decision

Date: 2026-11-30
Status: Recommended target architecture; implementation, owner production authorization, and commercial release remain separate gates.
Scope: `mojprop.top` and `www.mojprop.top` only. MojPlayWin remains operationally and data-plane independent.

## 1. Decision and rationale

**Recommended target: a genuinely separate MojProp commerce database.**

The established MojProp requirement is independent data storage, not merely tenant labels in the existing shared database. Therefore, the existing eight-model `prop_firm` router must not be represented as complete commercial isolation, and a shared-`default`-database tenant-key design must not silently replace the separate-database requirement.

The current codebase has relational foreign keys across `core` and `mpw_commerce`, and some commercial services require `connection.alias == "default"`. Those are real refactoring constraints, not reasons to claim that partial routing is sufficient. The target architecture must move the complete MojProp-owned commerce aggregate to one independent database and remove cross-database relational assumptions.

This is a design recommendation based on the stated isolation requirement. It does **not** authorize a production migration, deployment, payment activation, invoice issuance, receiver change, or service restart.

## 2. Options considered

### Option A — shared database with immutable tenant keys

Keep all commerce tables in the existing `default` MySQL database and add immutable tenant ownership, tenant-scoped queries, same-tenant relationship checks, and adversarial isolation tests.

- Advantages: least disruptive to current Django foreign keys; fewer migration and operations changes; likely shorter route to a safe multi-tenant release.
- Disadvantages: not physical/database isolation; one database outage, backup, restore, privilege boundary, or operational mistake can affect both brands; every query and writer must preserve tenant scope; it does not meet the established separate-database requirement.
- Decision: technically viable fallback only if the owner explicitly changes the isolation requirement. It is not the selected target.

### Option B — independent MojProp commerce database

Keep MojPlayWin's current commerce graph on its existing database. Move the complete MojProp-owned commercial graph to a separate MojProp database with independent credentials, backups, restore procedure, schema migrations, and runtime connection.

- Advantages: real database-level separation of MojProp commercial records and operations; independent backup/restore and database credentials; clearer blast-radius boundary.
- Disadvantages: requires a deliberate refactor of cross-app foreign keys, authentication identity coupling, services that hard-code `default`, migrations, workers, webhooks, admin and reporting; more complex cutover and reconciliation.
- Decision: **recommended target** because it matches the established isolation requirement.

## 3. Ownership and database boundary

The minimum MojProp-owned aggregate to be stored and transacted in the MojProp database includes:

- Catalog and offer snapshots used for MojProp sales (`core.Product` equivalents or MojProp-owned catalog models).
- MojProp orders and line items (`core.Order`, `core.OrderItem` equivalents).
- Payment intents, webhook receipts/events, payment attribution, ledger entries and settlement/reconciliation records.
- Commerce order requests, invoices, receipts and fulfillment records.
- Buyer wallet challenges, signature-verification records, nonce/replay ledger and payment confirmations.
- MojProp signal subscriptions, signal entitlements, research issue/publication state and delivery receipts.
- MojProp lead and manual-service workflow records: `core.MojPropRequest`, `core.MojPropOffer` and `core.MojPropDeliveryEvidence`; these are lead/offer/handoff records, not paid orders, and their current no-payment semantics must be preserved until a separate commercial contract is approved.
- Any additional MojProp-owned entitlement, support, audit or private-file metadata that can affect payment, ownership, access or fulfillment.

The source models also expose concrete relationship edges that must be resolved in the inventory: `core.Product.owner` references the shared Django user model and `core.Product.knowledge_article` references `core.KnowledgeArticle`; `mpw_commerce.BuyerWalletChallenge` references both `core.Order` and the shared user model; `CommerceOrderRequest` references the shared user model and `core.Order` while its `requested_product_id` is a raw numeric reference; `SignalResearchIssue` references `core.Agent` and the shared user model. These cannot remain cross-database Django foreign keys. Use opaque identity references and immutable content/product snapshots or explicit service projections, with access checks at the owning service boundary.

The current eight `prop_firm` models are only a subset. The final inventory must include every model and every read/write path, not just the names listed above.

MojPlayWin-owned commerce records remain in the existing MojPlayWin database. No MojProp transaction may create or update a MojPlayWin-owned row as part of its local atomic transaction.

## 4. Cross-database relationship rules

Ordinary Django/MySQL foreign keys must **not** cross database aliases.

1. Replace cross-database FK/M2M relationships with opaque stable identifiers at service boundaries. An identifier is a reference, not a claim that a relational FK exists.
2. Where MojProp needs shared identity, use a stable opaque subject identifier or a narrowly scoped identity API. Do not require a foreign key to a user row in another database.
3. Where MojProp needs shared reference/catalog data, use a versioned immutable projection or explicit API. Persist the exact product/price/terms snapshot on the MojProp order so later edits in another tenant cannot rewrite a historical purchase.
4. Keep each payment/order/entitlement state transition inside a single MojProp database transaction.
5. For events crossing system boundaries, use transactional outbox/inbox records, idempotent consumers, durable retries and reconciliation. Never attempt a distributed transaction by assuming two Django database aliases commit atomically.
6. Blockchain transaction hashes should be globally replay-protected where the same chain transaction must never be credited to both tenants. The authoritative attribution must be checked against the persisted invoice and expected receiver/asset/amount/network.
7. Background tasks must carry an explicit tenant/database identity and must not infer it from mutable global state or an untrusted request parameter.

## 5. Implementation sequence — no production cutover in these phases

### Phase A — complete graph and dependency inventory

- Enumerate all models, FK/M2M edges, custom managers, routers, signals, serializers, forms, APIs, management commands, admin actions, scheduled tasks, webhooks, exports, private-file endpoints and reporting queries.
- Trace every writer and reader for each model.
- Classify every row as MojProp-owned, MojPlayWin-owned, or shared reference data.
- Identify every hard-coded `default` database assumption, including `_paid_read_db` and `_commercial_db`.
- Deliver a model/edge/path matrix and a no-cross-database-FK proof checklist.

### Phase B — independent schema and service boundaries

- Create a dedicated MojProp database with separate credentials and least-privilege access; keep secrets outside source control.
- Build a MojProp-specific migration history and database router only after the complete model graph is defined.
- Refactor services to accept an explicit repository/database boundary; remove hidden assumptions that all commerce rows live on `default`.
- Replace cross-database FKs with opaque references, immutable snapshots and explicit service/API contracts.
- Keep MojProp host admission, paid checkout and invoice issuance disabled.

### Phase C — deterministic data migration

- Take and verify a source backup before any migration.
- Backfill only from auditable evidence: original catalog ownership, immutable order source, invoice/product metadata and event history.
- Never infer tenant ownership from current request host or customer email alone.
- Quarantine ambiguous, orphaned or contradictory records; do not make them eligible for paid fulfillment.
- Reconcile row counts, monetary totals, transaction hashes, invoice status, entitlements and parent-child references.
- Prove rollback and restore from a production-like copy before considering cutover.

### Phase D — security, payment and operational proof

- Test guessed IDs, cross-tenant reads/writes, forged host and forwarded-host values, webhook spoofing, replayed TXIDs/nonces/idempotency keys, retry races, task queues, admin exports and private-file downloads.
- Test atomicity of order, payment, ledger, receipt and entitlement transitions within the MojProp database.
- Test outbox/inbox replay, failure recovery and reconciliation.
- Verify actual MojProp Passenger worker, effective host/vhost mapping, runtime database alias, schema head, credentials and canonical host against the deployed source.
- Verify independent backup, restore, retention, monitoring and incident access.
- Preserve existing MojPlayWin behavior with regression tests.

### Phase E — separately authorized cutover

Only after Phases A–D pass, prepare a separate cutover plan with measured downtime, rollback criteria, data reconciliation evidence and explicit owner approval. Production migration, deployment, restart, host admission and payment activation each remain separately gated actions.

## 6. Mandatory acceptance tests

For MojProp and MojPlayWin, verify all of the following:

- MojProp runtime credentials cannot read or write the MojPlayWin commerce database; MojPlayWin credentials cannot read or write the MojProp commerce database.
- Each tenant can access only its own products, orders, invoices, payment status, receipts, fulfillment, subscriptions, signal research and private files.
- Cross-database FK/M2M dependencies are absent; all remaining references are opaque IDs or documented API/projection contracts.
- Historical order price/terms snapshots are immutable.
- Duplicate webhook, TXID, nonce, idempotency key and fulfillment retry cannot produce duplicate credit or cross-tenant entitlement.
- Payment, ledger, receipt and entitlement state transitions are transactionally consistent within MojProp's database.
- Failed outbox/inbox delivery is recoverable and reconciles without duplicate effects.
- Unknown/forged hosts, forwarded-host injection, mixed-case/port variations and HTTP downgrade fail closed.
- Background workers, admin tools, exports, support views and private-file endpoints preserve explicit tenant boundaries.
- Backup restore and rollback are demonstrated from a production-like copy.
- MojPlayWin regression suite remains green and its existing live behavior is not changed.

## 7. Explicit no-go conditions

- Do not call the current eight-model router complete database separation.
- Do not move only selected models while their related commerce graph remains in another database.
- Do not add cross-database Django/MySQL foreign keys or pretend that aliases share atomic commits.
- Do not enable MojProp paid checkout, issue invoices, change receiver addresses, migrate production, deploy, restart Passenger, or send customer communications as part of this ADR.
- Do not weaken wallet-ownership signature verification or nonce/replay controls to make invoice issuance appear functional.
- Do not market the Starter30 training product as a funded account or cash-payout entitlement unless a separately approved, implemented and evidenced product contract supports that claim.
- Do not interpret the existing source-level `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` or root landing-page host dispatch as authorization to expose paid commerce routes; these entries already exist in source but do not prove the live vhost/Passenger binding or payment readiness.
- Do not claim payment readiness from source tests, a registered domain, or an unverified Passenger registration alone.

## 8. Current known blockers and evidence

- The existing `mojprop` database alias is disabled by default and requires deployment configuration.
- The source defaults already allow the MojProp hostnames and route the root landing page by host; this does not establish live Passenger binding or a payable commercial route.
- The current router sends only eight `prop_firm` model labels to `mojprop`; it does not move the complete `core` / `mpw_commerce` commerce graph.
- Some existing commerce services require `connection.alias == "default"`.
- Starter30 invoice issuance is intentionally fail-closed because wallet ownership proof is unavailable; this must be solved with a real signature-verification adapter and durable atomic nonce ledger, not bypassed.
- Paid signal publication, trading and delivery flags remain disabled.
- Authoritative live MojProp Passenger worker binding remains unproven.
- No production database migration, deployment, payment, invoice issuance or verified revenue is established by this document.

## 9. Review and release criteria

This ADR may guide implementation after review confirms:

- complete model, relationship and execution-path inventory;
- approved independent database ownership, credentials and operational responsibility;
- no cross-database relational dependency;
- deterministic migration/backfill and quarantine rules;
- transaction/outbox/idempotency design;
- security and regression test matrix;
- production-like restore/rollback evidence.

Commercial release remains **closed** until the architecture, live worker/database binding, wallet/payment attribution, chain finality, fulfillment, paid signal delivery and operational controls are independently proven and separately authorized.


## 10. MojPlayWin boundary — do not transplant MPW commerce

A source review of the existing application establishes that mpw_commerce is MojPlayWin-specific, not a reusable MojProp commerce module:

- mpw_commerce/buyer_orders.py admits only mojplaywin.com and www.mojplaywin.com and creates core.Order/core.OrderItem from core.Product.
- mpw_commerce/buyer_wallets.py signs a MojPlayWin-domain wallet challenge and binds it to core.Order and AUTH_USER_MODEL.
- CommerceInvoice, CommerceFulfillment, BuyerWalletChallenge, CommerceOrderRequest, SignalSubscription and SignalResearchIssue have relational dependencies on core.Order, core.OrderItem, core.Agent and/or AUTH_USER_MODEL.
- MPW payment services coordinate core order, payment intent, webhook event, ledger, receipt and fulfillment state.

Therefore, do not move or relabel mpw_commerce models to the MojProp database. MojProp must receive a new bounded-context application (provisionally mojprop_commerce) with its own catalog, opaque buyer subject IDs, orders, invoices, receipts, ledger, wallet challenges, fulfillment, signal entitlements/research/delivery and outbox/inbox. Its models must not FK/M2M to core, mpw_commerce or AUTH_USER_MODEL. Use immutable snapshots and explicit service contracts. Preserve all existing MPW host rules, models, migrations and commerce paths, with regression tests proving MojPlayWin remains on its existing database.

The source-backed implementation details and model/service dependency inventory are in docs/mojprop/MOJPROP_COMMERCE_IMPLEMENTATION_BLUEPRINT_20261130.md. This clarification is part of the architecture proposal; it does not authorize a production migration, deployment or payment activation.
