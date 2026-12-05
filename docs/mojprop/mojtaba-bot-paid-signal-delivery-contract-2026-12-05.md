# MojProp paid-signal publication and delivery contract

**Status:** implementation contract; not a release authorization  
**Owner service:** `mojtaba.bot.ai` only  
**Products:** fixed weekly, monthly and quarterly subscriptions  
**Current commercial state:** prelaunch; payment, publication and customer delivery remain disabled

## 1. Purpose and non-goals

This contract defines the minimum verifiable lifecycle required before MojProp may sell paid signals. It closes the gap between a priced subscription, an entitlement record, and actual delivery of a reviewed research issue.

The signal service is not an investment adviser, broker, custodian, execution venue or profit-guarantee service. It must not place trades, control customer wallets, promise returns, or describe a research alert as a guaranteed outcome. Every issue must carry its research timestamp, source provenance, methodology/version, risk disclosure, and correction/supersession state.

Only `mojtaba.bot.ai` is the canonical signal agent. Legacy bots, duplicate feeds, and site-specific signal generators must not independently publish or sell the same feed.

## 2. Fixed product catalog

The existing indicative plan identifiers and prices are:

| Plan ID | Term | Price |
|---|---:|---:|
| `education-weekly` | 7 days | USD 9.90 |
| `education-monthly` | 4 weeks (28 days) | USD 29.90 |
| `education-quarterly` | 12 weeks (84 days) | USD 79.90 |

These are fixed products, not quote requests. A customer selects a plan; the server resolves the price and term. The browser must never set price, currency, entitlement duration, owner, or delivery scope.

The persisted entitlement implementation defines these terms in weeks: weekly = 1 week, monthly = 4 weeks (28 days), quarterly = 12 weeks (84 days). The server must use those persisted week counts; it must not substitute calendar-month durations. These plan identifiers and prices remain indicative only and are not proof of an approved signal SKU. Before charge-bearing publication, the owner must approve the product name, exact scope, delivery frequency/limits, source rights, cancellation/refund policy, and customer-facing risk disclosures. Existing indicative education plan identifiers must not be silently relabelled as a live signal product.

## 3. Required lifecycle and state model

The implementation must distinguish these independent states; one state must never imply another:

1. **Order:** created, awaiting payment, paid, cancelled, expired, refunded, disputed.
2. **Entitlement:** pending, active, expired, revoked, suspended.
3. **Research issue:** draft, source-verified, reviewed, published, corrected, superseded, withdrawn.
4. **Delivery:** queued, attempted, acknowledged, retryable-failure, dead-letter, revoked.

A paid receipt does not prove entitlement activation. An active entitlement does not prove an issue was delivered. A queued/complete generic fulfillment row does not prove a specific issue was received.

## 4. Source ingestion, provenance and rights

Every candidate issue must reference immutable source evidence:
- provider/source identity and retrieval timestamp;
- canonical source URL or provider event identifier;
- raw-source digest and normalized-record digest;
- instrument/market and observation interval;
- source licensing/redistribution rights reference and permitted audience;
- ingestion adapter version and validation result.

A URL syntax check, manually typed quote, model-generated summary, or a single uncorroborated source must not set `independent_source_verified=true`.

Where the methodology requires corroboration, the policy must require independent providers and record their identities, observation times, and normalized values. Provider disagreement, stale data, missing rights, clock skew, malformed values, or unavailable sources must fail closed and prevent publication.

Do not store provider credentials or private keys in issue content, logs, customer payloads, or source-control files.

## 5. Review and publication

Publication requires all of the following:
- source provenance and rights checks pass;
- methodology and risk policy version are pinned;
- issue is reviewed by an authorized human reviewer;
- reviewer identity, timestamp, decision and review digest are immutable;
- issue content digest is computed after review;
- no unresolved correction, source-integrity or policy warning exists.

A published issue is immutable. Corrections create a new version linked to the prior issue; they do not overwrite historical customer-visible content. Withdrawal prevents new delivery and marks existing copies with a clear withdrawal/correction notice where technically possible.

The publication service must not fetch providers or send customer notifications as an implicit side effect of a review-only storage helper. Ingestion, review, publication and delivery are separate auditable operations.

## 6. Entitlement and customer isolation

Entitlement creation and changes must be server-side and receipt-backed. The verifier must confirm:
- exact MojProp host/tenant;
- authenticated buyer principal or explicitly approved guest principal;
- exact fixed SKU, amount, asset, chain and invoice;
- unique finalized transaction and authoritative receipt/ledger;
- no refund, reversal, dispute or duplicate transaction;
- start/end timestamps derived from server policy;
- cancellation, expiry, suspension and revocation semantics.

Every read and delivery query must scope by tenant, buyer, active entitlement, plan scope and issue eligibility. Never accept buyer ID, tenant, plan, expiry or entitlement state from an untrusted request body. Cross-tenant identifiers must return no data and must not reveal whether another buyer or issue exists.

## 7. Durable delivery and acknowledgement

Each delivery is a durable record with a unique idempotency key over tenant, buyer, entitlement, issue and delivery channel. Minimum evidence:
- queued timestamp and policy decision;
- attempt number and channel/provider;
- payload/issue digest;
- provider message or delivery identifier, when available;
- accepted/failed response and normalized error class;
- acknowledgement evidence or explicit limitation of the channel;
- retry schedule, terminal state and operator action history.

A provider's HTTP 202/accepted response is not a customer acknowledgement. The system must use channel-appropriate receipt evidence and must label the distinction accurately.

Retries must be idempotent and bounded. Transient errors may retry with backoff; permanent errors go to a dead-letter state and alert the operator. Duplicate webhooks, worker restarts and concurrent retries must not produce duplicate paid entitlements or unbounded duplicate customer messages.

Private in-site retrieval must verify the buyer's current entitlement at request time, use no-store caching, avoid public indexing, and record a successful authenticated content retrieval separately from an email/push provider acceptance. Do not expose private issue bodies in public pages, logs, analytics or unauthenticated previews.

The authenticated MojProp inbox must list only currently eligible, published issues for the buyer's active subscription and canonical `mojtaba.bot.ai` feed. It must enforce the same HTTPS host, customer HTTP and delivery gates as retrieval, revalidate issue fingerprints, return no-store private responses, and reveal no issue identifiers or metadata to unauthenticated, expired, unpaid, cross-buyer or non-MojProp requests. Listing is discovery only; a list response is not a retrieval receipt or acknowledgement.

## 8. Expiry, cancellation, refund and recovery

At expiry, cancellation, refund, reversal, dispute or owner revocation:
- prevent new issue delivery immediately;
- invalidate cached access and active delivery tokens;
- preserve immutable financial and delivery evidence;
- prevent renewal unless a new valid order/receipt exists;
- define how already-sent issues are handled without pretending they can be recalled;
- provide a support/recovery path for failed delivery without requiring duplicate payment.

A customer must be able to see subscription term, current status, last delivered issue, delivery timestamp and support/recovery instructions.

## 9. Required tests

Before release, automated tests must prove at minimum:

**Positive paths**
- approved source evidence -> human review -> immutable publication;
- valid paid receipt -> one active entitlement with correct plan term;
- active entitlement -> private issue retrieval -> durable delivery receipt;
- transient delivery failure -> bounded idempotent retry -> acknowledgement;
- correction/withdrawal creates a new immutable version and blocks stale future delivery.

**Negative/security paths**
- no source provenance, stale source, missing rights or provider disagreement blocks publication;
- unreviewed issue cannot publish;
- unpaid, expired, refunded, reversed, disputed or revoked customer cannot retrieve new issues;
- forged buyer/tenant/plan/expiry fields are ignored or rejected;
- cross-tenant access and identifier enumeration reveal no data;
- duplicate txID, webhook, worker retry or concurrent request cannot double-grant or double-deliver;
- delivery provider acceptance is not misreported as customer acknowledgement;
- public pages, search indexing, logs and analytics contain no private issue content;
- MojPlayWin routes, cookies, payment behavior and entitlements remain unchanged.

Tests must include database-backed transaction/concurrency cases, not only mocked policy helpers.

## 10. Release gates

Keep all paid signal payment, publication and delivery switches false until:
1. owner-approved signal SKU and customer terms exist;
2. independent provider ingestion and source rights are evidenced;
3. human review and immutable publication lifecycle pass;
4. durable delivery, acknowledgement, retries and dead-letter recovery pass;
5. receipt-backed entitlement, expiry/refund/revocation pass;
6. tenant isolation and MojPlayWin non-regression tests pass;
7. production runtime, database migrations, backup/restore and monitoring are verified;
8. the production release receives separate explicit authorization.

CI success, a public price card, a valid HTTPS source URL, an active subscription row, or an HTTP 202 response is not sufficient evidence to open sales.

## 11. Current source-audit baseline (2026-12-05)

The current source audit found:
- policy validation deliberately reports source verification, publication, delivery and payment as false;
- reviewed issue storage records a snapshot/digest/rights reference but is not an ingestion scheduler or customer delivery worker;
- private research rendering does not create durable attempt/acknowledgement or retry/dead-letter evidence;
- subscription access rechecks buyer, receipt/ledger, reversal and expiry, but generic fulfillment state does not prove delivery of a particular issue;
- the entitlement transition helper requires trusted verifiers but does not itself persist entitlement state or deliver content.

This document is a technical acceptance contract only. It does not activate a product, approve legal terms, authorize customer charges, deploy code, change production data, or move funds.
