# MOJPROP-STARTER30 — single-product launch and release contract

**Status (2026-11-28): SOURCE-ONLY / NEW ADMISSIONS CLOSED / NO PAYMENT OR PAYOUT RELEASE.**

This contract describes the owner-approved `2026-11-21/simulation-v2` product policy. The product is a simulated trading evaluation with a separate, real company-funded performance-reward obligation. It is **not** a real brokerage account, customer-capital investment, or withdrawal of virtual principal. New paid admissions remain blocked until seller eligibility, written terms, reward reserve, settlement rail, isolated database, invoice custody and actual delivery are independently verified.

## Product and fulfilment

- Product: Moj Prop Starter 30; canonical operator identity: `mojtaba.bot.ai`.
- Indicative one-time entry amount: **30 native TRX = 30,000,000 sun**. It is not 30 USDT, 30 USD, or a TRC-20 token. A transfer is not a sale receipt until it is tied to a valid invoice, solidified on-chain and reconciled with delivery.
- Buyer eligibility: adults in a jurisdiction where the seller may lawfully offer this product, after required consumer, tax, privacy and crypto-payment obligations are checked.
- The **USD 1,000 reference balance is virtual simulated capital**. It is not customer money, broker equity, a funded brokerage balance, cash, or withdrawable principal. No live broker account, live order execution, investment custody or use of customer deposits is included.
- The simulated challenge window is 60 days. The policy includes 6% maximum daily simulated loss, 8% total simulated loss, 3% planned risk per trade, 4% aggregate open risk, and a 50% best-day consistency cap. The separately documented journal scorecard is educational and does not independently verify broker trades.
- Deliverables: (1) 60-day simulated journal and exercise guide; (2) deterministic risk and rule-breach scorecard; (3) individualized written educational recommendations after review of consented submissions.
- The product **does include a conditional real performance reward** under immutable policy version `2026-11-21/simulation-v2`: 100% of independently verified eligible trader-earned **simulated net profit** is allocated to the trader; the company's share of that eligible profit is 0%. This is a company-funded reward obligation, not a share of live brokerage profits, not withdrawable virtual principal and not an investment return.
- Reward request terms in the canonical policy: first request only after at least 14 qualifying activity days; later requests at intervals of at least 14 days; minimum request USD 10; transfer network fees paid by the company; the verified original 30 TRX entry fee is refunded with the first successful profit withdrawal. A passed challenge, policy entry or payout commitment is not itself proof of a completed transfer.
- Rewards are **not guaranteed**: no pass, positive simulated result, qualifying profit, or payment amount is promised. The reward calculation applies only after the exact contract-version rules, an independently verified pass, eligible net profit, beneficiary identity, and all payout checks are satisfied.
- Payout execution is a separate company obligation. The application's current mode is `manual_owner`; the commitment ledger records a pending liability and does not transfer funds. No completed reward disbursement or independently verified reward reserve is claimed in this source contract.
- **Current sales status:** no new Starter30 invoice or paid admission is available. Do not send TRX. New admission stays blocked until the real reward reserve, a lawful and tested reward settlement method, seller eligibility, accepted buyer terms, customer delivery/recovery, and all other release gates below are independently evidenced.
- For a distinct *live funded brokerage challenge*, maintain a separate legal/capital hold under Karegar #15 until seller identity, jurisdiction, capital commitments, broker agreement, customer contract, KYC/AML and live-capital safeguards are proven. It is not part of Starter30.

## Twenty-four evidence-bound commercial release gates

1. Confirm legal seller's exact legal name, registration and country.
2. Confirm countries and customers to which this educational product can lawfully be offered.
3. Document whether seller needs any registration, tax, consumer or crypto-payment compliance.
4. Approve English contract and precise simulation-v2 scope, including the conditional 100% company-funded reward obligation, qualifying-profit definition and refund timing.
5. Publish seller contact, privacy and customer complaints channel.
6. Publish cancellation/refund terms, including the 30 TRX entry-fee refund condition, network fees, payment misdirection and reward dispute process.
7. Publish service delivery deadline and buyer acceptance criteria.
8. Confirm educational exercise/journal and actual personalized report can be delivered.
9. Verify rights to every included text/template and customer-facing sample.
10. Verify main branch CI at the exact released commit; no red job ignored.
11. Verify Passenger/cPanel document root and tenant isolation read-only.
12. Preserve live files and independently test backup/restore/rollback before releasing.
13. Do NOT activate the unsafe migrating Django backend; resolve Saeit #2392
    (DB migration and post-failure restoration proof) before any backend change.
14. Verify the live root GET intake and customer receipt routes without creating fake leads.
15. Verify a consented buyer request can be uniquely identified and tracked.
16. Confirm owner-controlled TRON **mainnet** receiving address and lawful custody;
    never disclose a candidate address or private key in repo/public pages.
17. Issue a uniquely identifiable customer-specific invoice for exactly 30,000,000 sun
    on the native TRON network; prevent ambiguity between equal-value deposits.
18. Confirm recipient and native TRX amount from the actual TransferContract, uniquely
    bind transaction ID to exactly one order, and require SOLIDIFIED inclusion on
    /walletsolidity/gettransactionbyid; never treat broadcast as settlement.
19. Reconcile underpayment, overpayment, duplicate/replayed txid, expiration, refunds
    and exceptions into an immutable ledger with signed receipts.
20. Release the service **only after** 1–19 are evidenced; verify one real,
    consented buyer request -> legal invoice -> solidified settlement -> actual
    scorecard + recommendations delivery -> buyer receipt, then record real income.

### Fail-closed release decision

- Source/CI completed is not production deployment.
- Public HTTP 200 is not a lawful offer, completed order, reward-reserve proof, payment or reward settlement.
- No shared receiving address + manual "I paid" screenshot can automatically
  mark paid. The receiver, amount, txID, customer order and solidification must
  all be cross-checked; txID cannot be reused across orders.
- Do not merge this file into a public **checkout** flow merely to hit a deadline.
- Public landing is indexable as an informational, request-only English page; payment remains blocked
  commercial release; then recheck SEO, sitemap and canonical.
- No financial transaction, external message, owner fund transfer or expense
  is authorized by this runbook.
- Old commercial offer catalog (4 services in USD) must NOT silently use
  `blueprint` starting at $149 as the 30 TRX price; dedicated SKU order contract
  and manual quote provenance are required first.

## Source acceptance

`python3 -m unittest tests.test_mojprop_starter30_contract -v`

Release code can be merged only after independent CI and no-auto-deploy checks.
The sample HTML file is intentionally **not** in the existing six-file static
publisher allowlist. It must not be publicly linked as live before an approved
publisher release with exact SHA, proven host baseline and all above controls.

## Source citations and open issues

- Internal funded-capital hold: Karegar issue #15.
- Production DB migration mismatch: Saeit issue #2392.
- TRON solidification: https://developers.tron.network/docs/confirmation-semantics
- TRON native transfers: https://developers.tron.network/reference/transactions
- UK risk warning example (specific unauthorised firm, not a blanket ban):
  https://www.fca.org.uk/news/warnings/funded-trader

**Accounting:** Recognised received revenue = zero until a real,
independently confirmed settled order is reconciled and delivered.

## Actual single-SKU delivery assets (added in current cycle)

- `templates/moj-prop-v4/starter-30-trx/index.html`: public English informational page with two free download CTAs; it is indexable, request-only and not payable.
- `templates/moj-prop-v4/starter-30-trx/journal-template.csv`: bounded challenge journal template for the 60-day simulation. The template intentionally has **no invented profitable entries**.
- `templates/moj-prop-v4/starter-30-trx/journal-guide.txt`: explicit fields, legal boundaries, risk and submission instructions.
- `scripts/mojprop_starter30_journal_csv.py`: bounded UTF-8 CSV import for the challenge journal; strict identifier order, monetary decimal validation, yes/no flags and injection rejection.
- `scripts/mojprop_starter30_scorecard.py`: user-independent printable individual feedback. Case ownership must be authenticated by the actual operator before any private delivery.
- `scripts/mojprop_starter30_static_release.py`: **manual and static-only** three-asset release with tenant identity checks, explicit one-time approval, no overwrite, digest manifest, private permissions and strict rollback. No automatic workflow, migration, wallet or payment integration. Source-only until actual host access and verification.

### Precise static release procedure (NOT authorisation to run)

1. Obtain current GitHub HEAD SHA and separately verify each asset's SHA-256 against the approved source; stage all three exact assets into the dedicated per-run private cPanel staging directory. Staging source integrity is an **external prerequisite**; an untrusted staged tar is not approved by a matching CLI commit string alone.
2. Verify in a read-only cPanel session the current `/home/zomorod2/mojplaywin.com` effective docroot, expected Passenger/`.htaccess` tenant, existing `/moj-prop/` directory and sufficient space; separately record a successful independent site backup and isolated restoration rehearsal.
3. On the correctly authenticated account, execute **preflight only**: `python3 scripts/mojprop_starter30_static_release.py preflight RUN_ID REVIEWED_COMMIT`; compare every reported asset digest with the verified source record.
4. Complete legal seller, jurisdiction, customer terms, delivery owner, lawful TRX merchant and no-conflicting-automation checks. Without these, do not publish a pay-enabled page or collect funds.
5. A specific release approval must be recorded. Only then may an operator run `MOJPROP_STARTER30_OWNER_APPROVED=static-only-approved python3 scripts/mojprop_starter30_static_release.py deploy RUN_ID REVIEWED_COMMIT`. This adds three files at one exact, owner-controlled path. It never creates a payment method or changes Django.
6. Verify live HTTP 200 + exact bytes at the three expected paths and customer content; if verification fails, run `rollback RUN_ID REVIEWED_COMMIT`. Never delete user-modified files to force a rollback.
7. Keep payment, invoice and customer commitment blocked; allow this informational page to be indexed for organic discovery, while paid launch remains gated on legal and merchant evidence.

**Important:** this publisher is a one-time **new path only** installer. Subsequent revisions must use a reviewed new update protocol; do not overwrite existing customer-facing files with the initial installer.

### Added regression suites

- `python3 -m unittest tests.test_mojprop_starter30_journal_csv -v`
- `python3 -m unittest tests.test_mojprop_starter30_static_release -v`
- `python3 -m unittest tests.test_mojprop_starter30_public_offer -v`

**Not production evidence:** script and test success alone do not prove public site release or received revenue. A manual inquiry is not a completed sale.
