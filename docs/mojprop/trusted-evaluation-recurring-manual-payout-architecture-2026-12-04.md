# MojProp — Trusted evaluation and recurring manual reward settlement

**Status:** architecture/acceptance specification only; not implementation or release authorization.  
**Reviewed baseline:** main `1453d030f6a23c57a14f5484df59e9624c6fcbc2`; Starter30 source at PR #3080 head `8bad76df2c07089eed435fcfce1dbf37a9bbeaf9`.  
**Owner-confirmed method (2026-12-04):** eligible rewards are paid manually by the owner from the company's secure wallet.

## 1. Product and accounting boundary

Starter30 is a simulated trading challenge and simulated post-pass account. It does not execute real broker orders, hold customer deposits, or make simulated principal withdrawable. Any reward is a separate company-funded contractual obligation, denominated in USD for calculation and manually settled in the approved payout asset/network.

The application must never hold a treasury private key/seed, initiate automatic wallet transfers, treat self-reported journals/screenshots as proof of eligible profit, equate virtual principal with withdrawable funds, or create a payable liability from HTTP input or a caller-supplied boolean.

Manual owner settlement is the approved operational model. It does not replace verified eligibility, reserve evidence, or an auditable receipt.

## 2. End-to-end state machine

1. **Evidence collection:** capture simulation events/trade records with account, policy version, source, timestamps, sequence and immutable evidence digest.
2. **Evidence validation:** validate schema, chronology, duplicate IDs, opening/closing balances, closed-position state, fees, risk fields, source provenance and missing/conflicting events.
3. **Evaluation:** calculate contractual risk and performance metrics deterministically from validated events.
4. **Independent review:** reviewer confirms exceptions and evidence provenance; persist immutable evaluation record with evaluator version and evidence digest.
5. **Pass decision:** pass only when every contractual rule and activity requirement is met; persist rule-by-rule outcomes, policy version and reviewer reference.
6. **Reward accrual:** calculate eligible realized simulated profit under immutable contract version; exclude virtual principal, unrealized positions, deposits, unsupported fees and previously claimed profit.
7. **Claim creation:** customer submits claim for an eligible 14-day period. Server derives amount and period; client cannot set amount, eligibility or beneficiary.
8. **Commitment reservation:** atomically create one immutable request for account/period/idempotency key. Reject overlap, replay and over-claim.
9. **Owner review:** show evidence references, calculated USD amount, beneficiary digest, reserve status and policy basis. Owner approves/rejects with reason.
10. **Manual settlement:** owner transfers outside the application using secure company wallet. No key material or signing capability enters the app.
11. **Receipt recording:** authorized operator records TXID/reference, asset, network, amount, destination digest, timestamp and operator/reviewer references.
12. **Reconciliation:** independently verify transaction finality and exact recipient, asset, amount and network. Only then mark SETTLED.
13. **Customer status:** expose only customer's own sanitized request/receipt state.
14. **Audit:** append immutable events for every transition. Corrections are compensating events, never destructive edits.

## 3. Evaluation contract

The evaluator must be a deterministic domain service, separate from HTTP views and the journal renderer. It consumes validated, ordered, immutable simulation events, not client-supplied totals.

Minimum inputs: account and immutable contract version; event/trade IDs and source provenance; open/close timestamps and position state; entry/exit prices, quantity, direction, fees and calculated P&L; equity/balance snapshots and peak equity; per-trade and aggregate open risk; daily/total drawdown series; activity days and closed-position evidence; evaluator version and evidence-set digest.

Minimum outputs: PASS / FAIL / REVIEW (not a boolean alone); rule-by-rule observed value, threshold and result; verified closed P&L, unrealized P&L, fees and eligible profit separately; activity-day count; policy/evaluator version; evidence digest; timestamp; stable reason codes and reviewer reference.

A CSV or manual journal may be learning input, but is not independently authenticated evidence by itself. Imported files require source attribution, validation, duplicate detection and explicit evidence grade. Insufficient provenance means REVIEW/NOT VERIFIED and cannot create payout entitlement. No real brokerage execution is implied. The contract must define authoritative simulation event source and what constitutes a closed simulated trade before implementation.

## 4. Reward and recurring-period rules

Current source policy advertises 100% of eligible realized profit; first request after at least 14 eligible activity days; subsequent requests every 14 days; minimum USD 10; company-paid network fees; and entry-fee refund with first successful withdrawal. Freeze these rules per customer at enrollment using immutable contract version. Never silently recalculate historical accounts after policy changes.

Calculation invariants:
- Server derives eligible amount from evaluator output and approved policy.
- No negative or unrealized profit is payable.
- Cumulative claims cannot exceed cumulative eligible realized profit, net of reserved/settled claims.
- First and subsequent period windows cannot overlap.
- Minimum USD 10 applies after exclusions and previous claims.
- Entry-fee refund is a separately itemized component, once only, if that contract version provides it.
- Company-paid network fees do not reduce customer reward.
- Any USD-to-TRX conversion requires disclosed, versioned rate source and timestamp in the contract; no rate is invented at settlement.

Existing account-level OneToOne payout commitment is incompatible with recurring claims and must be replaced with a per-period append-only ledger.

## 5. Target data model

### EvaluationRecord
Account FK (PROTECT); contract/evaluator version; evidence-set digest; result PASS/FAIL/REVIEW; schema-validated metrics; verified realized profit USD; activity days; closed-position count; reviewer reference/time; creation time. Idempotency uniqueness: account + evidence digest + evaluator version + contract version.

### PayoutRequest
Account FK (PROTECT); evaluation FK (PROTECT); period start/end and sequence; idempotency key; eligible profit, payout percent and requested reward; optional one-time entry-fee refund; beneficiary digest (never raw address); status PENDING_REVIEW / APPROVED / REJECTED / SETTLEMENT_RECORDED / SETTLED / DISPUTED / CANCELLED; owner decision reference/time; timestamps.

Constraints: unique account+period sequence, account+idempotency key, account+period boundaries; positive amount and end > start; immutable period/calculation/policy/evidence/beneficiary after creation; permitted state transitions only; no overlapping periods, enforced transactionally while locking account row.

### ManualSettlement
PayoutRequest FK (PROTECT); asset, network, amount, transaction reference, destination digest, operator and independent reviewer references, recorded time, chain verification time/finality reference, reconciliation status/reason. No private key, seed, raw secret or treasury balance. Corrections/reversals use separate compensating records.

### PayoutAuditEvent
Payout request FK; event type, actor reference, timestamp, prior/new state, evidence/reference digest and reason code. Append-only.

## 6. Migration and compatibility

1. Inspect deployed migration graph and physical isolated DB schema before designing operations.
2. Add new tables/indexes; preserve historical `PropSimulationPayoutCommitment` rows.
3. Backfill a legacy period only where dates/evidence are provable. Otherwise mark LEGACY_UNMAPPED and exclude from new-period accounting pending reconciliation.
4. Never fabricate dates, evaluation evidence, TXIDs, beneficiary data or paid status.
5. Dual-read reconcile old/new records during controlled transition; block new claims if unresolved legacy commitment exists.
6. Test supported MariaDB versions with populated DB, rollback rehearsal, deadlock, lock timeout, interruption, restart and restore.
7. No production migration before schema parity, independent backup/restore proof and owner-approved deployment window.

## 7. Manual wallet controls

Company secure wallet remains outside application custody. Store only beneficiary digest and approved settlement metadata. Owner approves each liability. A second independent check confirms beneficiary, amount, asset, network and request reference before execution. Operator records TXID after transfer; separate reconciliation verifies chain finality and exact recipient/amount. Duplicate TXIDs, wrong network, partial/under/overpayment or replacement transfer enter DISPUTED/REVIEW, never auto-settle. A submitted TXID alone cannot mark SETTLED. Reserve sufficiency must be checked before paid admission and each approval; forecasts are not proof of funds.

## 8. Buyer portal and security

Customer may claim only their own eligible account/period. Server recomputes all values and rejects browser-supplied amount, period, status, beneficiary or policy. Use idempotency, account row locking, rate limits, CSRF, HTTPS, no-store, exact tenant host and noindex. Customer sees sanitized status only. Treasury wallet, operator identities, private evidence references, other customers, reviewer notes and raw evidence remain private. Reviewer and operator roles are separate; owner approval explicit and auditable.

## 9. Required tests

- Evaluator: valid pass; every rule breach; boundary values; malformed/missing/duplicate/out-of-order events; inconsistent balances; open positions; fees; negative/zero P&L.
- Provenance: self-reported-only, CSV-only, tampered digest, repeated import, missing source and reviewer disagreement.
- Contract immutability and historical parity.
- First eligibility day 14 vs 13; subsequent interval 14 vs 13; min USD 10 boundary; 100% calculation; prior/reserved/settled claims; refund exactly once.
- Concurrency: same-period simultaneous claims, adjacent/different periods, replayed key, deadlock and lock timeout.
- Manual settlement: approval/rejection, missing/duplicate TXID, wrong network/recipient/amount, partial payment, finality delay, reconciliation and compensating correction.
- Tenant isolation, cross-buyer denial, session expiry, CSRF, rate limits, no-store and secret redaction.
- Migration backfill, rollback rehearsal and independent restore.

## 10. Fail-closed release gates

No paid admission until independently evidenced: approved paid rules and immutable terms; evaluator and scoring-contract parity; real reserve proof; manual settlement SOP and verified settlement evidence; recurring ledger migration and production schema parity; trusted evidence provenance and reviewer controls; buyer claim/status/recovery; isolated production DB and independent restore; live Passenger worker/runtime and exact public source parity; independent TRON mainnet verification if checkout uses TRX; legal seller eligibility and receiver custody; explicit owner authorization for each production change/deployment.

CI success, source presence, a feature flag, forecast, local test or manual assertion alone is not production proof.

## 11. Implementation sequence

A. Evaluator domain service + deterministic unit tests.  
B. Evidence ingestion/provenance + immutable evidence records.  
C. Evaluation record + independent reviewer workflow.  
D. Recurring request schema + migration/backfill + MariaDB concurrency tests.  
E. Claim service + 14-day period engine + cumulative accounting/idempotency.  
F. Buyer portal claim/status/recovery + tenant/security tests.  
G. Manual settlement record/reconciliation + operator separation + receipt tests.  
H. Commercial copy/terms parity and paid-admission gate update.  
I. Production-readiness evidence and separately authorized deployment.

No partial feature may open checkout or represent reward as available.

## 12. Current blockers carried forward

Buyer portal remains educational-only and has no payout claim action. Journal scorecard is self-reported and cannot prove trades or eligibility. Stage ledger trusts internal booleans but is not connected to an authoritative evaluator. Existing payout commitment is one-to-one per account and cannot support repeated 14-day claims. Owner-approved manual settlement method is clear, but reserve attestation and settlement evidence remain unverified. PR #3080 remains Draft due to historical email-OTP acceptance-contract conflict. Production runtime, isolated DB migration lineage, independent backup/restore, live payment finality and paid-admission gates remain unproven.

**This specification is not an implementation, does not activate the product, create payout liabilities, authorize paid admissions, or authorize wallet transfers.**
