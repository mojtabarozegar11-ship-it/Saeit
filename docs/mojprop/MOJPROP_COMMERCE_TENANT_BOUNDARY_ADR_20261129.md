# MojProp Commerce Tenant Boundary — Architecture Decision

Date: 2026-11-29
Status: Proposed; implementation and production release remain blocked pending review.
Scope: `mojprop.top` only, without changing MojPlayWin behavior.

## 1. Decision

Keep the existing relational commerce graph on the single `default` MySQL database for the first safe MojProp release, and introduce an explicit, immutable tenant boundary throughout that graph. Do not route only a subset of related commerce models to the isolated `mojprop` database.

This is the least disruptive option because current models have relational foreign keys across `core` and `mpw_commerce`, while `_paid_read_db` and `_commercial_db` currently require `connection.alias == "default"`. A separate database is a later migration project only if the complete graph is redesigned to avoid cross-database foreign keys and identity coupling.

## 2. Tenant identity

Use a server-owned tenant registry, not a request parameter:

- `mojplaywin`: exact hosts `mojplaywin.com`, `www.mojplaywin.com`.
- `mojprop`: exact hosts `mojprop.top`, `www.mojprop.top`.

Resolve host after trusted proxy/host validation and canonicalization. Unknown hosts fail closed. HTTP requests must never fall through to a legacy tenant; secure transport remains independently required for authenticated checkout.

Tenant identity must be persisted as a non-null, immutable key on every tenant-owned commercial record. The minimum graph is:

- `core.Product`
- `core.Order`, `core.OrderItem`
- `core.PaymentIntent`, `core.PaymentWebhookEvent`, `core.LedgerEntry`
- `mpw_commerce.CommerceOrderRequest`
- `mpw_commerce.CommerceInvoice`, `CommerceReceipt`, `CommerceFulfillment`
- `mpw_commerce.BuyerWalletChallenge`, `SignalSubscription`, `SignalResearchIssue`

Any additional table that stores tenant-owned catalog, invoice, settlement, entitlement, delivery, or support state must be included before release.

## 3. Ownership invariants

1. A row's tenant is assigned by trusted server code at creation and cannot be changed by customer input or ordinary update paths.
2. Every query that starts from a customer-facing request is tenant-scoped before lookup by primary key.
3. Foreign-key traversal must verify that parent and child rows have the same tenant. Database constraints should enforce this where the schema permits; service-level checks and tests must cover the remaining relationships.
4. A Product, Order, OrderItem, PaymentIntent, Invoice, Receipt, Fulfillment, Subscription, and SignalResearchIssue must never be joined across tenants.
5. Idempotency keys, webhook event IDs, invoice amount allocation, transaction hashes, and fulfillment uniqueness must be tenant-aware where identifiers are not globally unique. Blockchain transaction hashes may remain globally unique to prevent replay across both tenants.
6. Webhook tenant assignment must derive from the persisted invoice/order record and provider configuration, never from an untrusted webhook tenant field.
7. Signal publication must have explicit tenant ownership; private research reads must require both matching tenant and active paid entitlement.
8. A MojProp user must not gain access to MojPlayWin order history or vice versa, including through guessed numeric IDs, download endpoints, status endpoints, retry paths, admin exports, or background jobs.

## 4. Migration plan — expand, backfill, constrain

### Phase A — schema expansion
- Add nullable tenant key columns and indexed fields to all models in section 2.
- Add a controlled tenant registry/enum with only the two approved keys.
- Keep all public release gates closed.
- Do not alter the database router or host allowlist in this phase.

### Phase B — deterministic backfill
- Backfill historical records using auditable evidence: product ownership/catalog origin, order creation source, invoice host/product metadata, and immutable source records.
- Never infer tenant from current request host or customer email alone.
- Quarantine ambiguous rows; do not silently assign them to either tenant.
- Produce counts for assigned, ambiguous, orphaned, and inconsistent parent-child records.

### Phase C — constraints and service layer
- Make tenant key non-null only after every row is accounted for.
- Add same-tenant relational constraints where feasible. For composite references, introduce tenant-aware unique keys and corresponding foreign-key structures only after reviewing the Django migration and MySQL compatibility.
- Add a central tenant context resolver and scoped repositories/services. Avoid ambient mutable global tenant state.
- Update all commerce entry points, management commands, workers, admin views, webhook handlers, and private file access paths.

### Phase D — proof and release
- Run positive tests for both tenants and exhaustive negative cross-tenant tests.
- Verify migrations on a production-like restored backup, with rollback plan and measured restore time.
- Verify actual MojProp Passenger worker, database alias, schema head, settings and canonical host against source.
- Only then consider a separate reviewed change to admit MojProp host traffic. Payment release still requires independent wallet/payment attribution, chain finality, fulfillment and operational evidence.

## 5. Mandatory test matrix

For each tenant A/B, create a customer, product, order, item, payment intent, webhook, invoice, receipt, fulfillment, wallet challenge, subscription and research issue. Verify:

- A can read its own records and cannot read B records by direct ID.
- A cannot download B content, see B invoice/status, or activate B subscription.
- A cannot attach B's product to an order or create a child row against B's parent.
- Replayed webhook, receipt TXID, nonce, idempotency key, and fulfillment retry cannot cross tenant boundaries.
- Forged host, forwarded-host, mixed-case host, port suffix, unknown host and HTTP downgrade fail closed.
- Worker tasks and admin actions preserve explicit tenant scope.
- Existing MojPlayWin flows remain behaviorally unchanged.
- Ambiguous legacy rows remain inaccessible to paid fulfillment until resolved.

## 6. Out of scope / prohibited shortcuts

- Do not add `mojprop.top` to the current host allowlist before tenant-scoped commerce is complete.
- Do not add only selected commerce models to the `mojprop` DB router.
- Do not assume Django can enforce ordinary foreign keys across database aliases.
- Do not open paid checkout, create invoices, migrate production, change receiver settings, send customer emails, deploy, or restart Passenger as part of this architecture decision.
- Do not claim payment readiness from source tests alone.

## 7. Acceptance criteria

This proposal is ready for implementation only after reviewers confirm:
- complete inventory of tenant-owned models and every writer/reader/worker;
- migration/backfill strategy and legacy-row classification;
- constraints compatible with the deployed MySQL version;
- tenant-scoped API/service design and exact host trust model;
- test coverage for every row type and entry point;
- no cross-tenant data exposure under adversarial ID/host/replay tests.

Commercial release remains **closed** until these criteria and the separate Starter30 wallet ownership/payment release gates are independently satisfied.
