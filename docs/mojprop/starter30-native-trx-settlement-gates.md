# Moj Prop Starter30 — native TRX implementation and production gates

**Product:** `MOJPROP-STARTER30`, a 60-day simulated challenge with a virtual USD 1,000 reference balance. **Configured price:** exactly **30 native TRX = 30,000,000 sun**; not USDT, USD or TRC-20. The virtual balance is not customer capital or a real broker account.

This document distinguishes source implementation from production activation. A merged function, passing test, or configured-looking environment variable is not proof that the live service is safely deployed or legally/commercially ready.

## Source implementation already present

The current main branch contains a dedicated MojProp checkout implementation; do not build a duplicate order/payment model or route Starter30 through MojPlayWin's generic Product IDs.

- `prop_firm.PropSimulationPayment` is the isolated payment ledger. It stores a unique payment reference, product, network, recipient, exact sun amount, payer binding, wallet-proof timestamps/sender, issue/expiry, terms reference, status, txID and settlement metadata.
- `prop_firm.PropSimulationInvoiceOwner` binds the immutable invoice reference and contract version to the isolated simulation identity.
- `prop_firm/starter30_live.py` implements `issue_invoice`, `settle_invoice`, invoice status and the pre-invoice readiness checks. Invoice creation is server-side, host-specific, tied to the configured owner receiver and a fixed 24-hour validity window. Existing pending invoices are reused only when the identity, contract, receiver and payer all match.
- `prop_firm/starter30_wallet_proof.py` and `starter30_wallet_proof_contract.py` implement the invoice-bound non-transfer wallet ownership challenge. The customer must prove control of the same payer wallet before payment instructions are shown.
- `services/mpw_tron_independent_solidified_rpc.py` is used by settlement to query two configured providers. The service compares network, txID, sender, recipient, exact amount, block time and solidification result before attempting database settlement.
- `_settle_verified_invoice` locks the invoice row and performs payment/owner/identity/account state changes inside one isolated-database transaction. The payment model has a unique txID field; the settlement code also checks for an already-assigned txID.
- `prop_firm/starter30_paid_admission.py` is a separate fail-closed commercial gate. It checks the current 100% reward policy, effective scoring contract, payout calculator, owner attestations, evidence references, physical schema and the complete isolated migration lineage through migration 0011.
- `prop_firm/starter30_views.py` exposes the custom MojProp checkout route. It does not depend on the absent `services/mpw_trx_public_catalog.py`; that module belongs to the separate MojPlayWin generic-store path and must not be treated as the missing MojProp sales catalog. **Important host-isolation gap:** the route is globally registered and, at the reviewed main-branch revision, neither the checkout view nor status view independently rejects non-MojProp request hosts. The dedicated WSGI bootstrap narrows Django host/origin settings only when that bootstrap is actually deployed; it is not a substitute for request-level host enforcement in a shared app. PR #3066 was merged into `main` on 2026-12-02 (merge commit `f3342f650d1a03c77165ec5e27320f03fe9c4995`). The request-level allowlist is present in main-branch source: only the two MojProp domains execute checkout/status logic, legacy MojPlayWin GET/HEAD links redirect to the canonical MojProp host, legacy POSTs are rejected, and unrelated hosts receive 404. **Production deployment and live-host verification remain unproven and are still required.**

These are source-level capabilities only. Their presence does not establish production runtime, legal seller eligibility, cash reserve, wallet custody, working live RPC credentials, delivery, or revenue.

## Deployment-target and recovery-scope correction (2026-12-04)

The repository script `scripts/deploy_mojplaywin_moj_prop_backend.py` is explicitly pinned to the legacy shared application paths `/home/zomorod2/Saeit-staging` and `/home/zomorod2/mojplaywin.com`. It is not, by itself, proof of deployment to the independent `mojprop.top` Passenger application. Do not treat a successful run of that legacy backend workflow as MojProp-domain deployment evidence.

The C28 owner-gated restore workflow is explicitly a **private two-public-file rehearsal**. Its own output asserts `database_backup_or_restore=false`, `all_site_backup_proven=false`, `subsite_isolation_proven=false`, `release_permitted=false` and `payment_permitted=false`. It must not be used as evidence that the full MojProp application, media, or isolated MariaDB database can be restored.

The full release preflight separately requires a fresh private full-database snapshot, a signed independent non-production restore receipt bound to exact run/commit/database identity, fresh independently measured destination capacity including tenant byte and inode quotas, and explicit owner authorization. These are evidence-validation gates; the scripts do not themselves perform or independently witness the external database restore.

PR #3066 source host-isolation fix is merged. The remaining host-isolation task is production runtime deployment and live request verification, not re-implementing the same allowlist in source.
## Why the live customer checkout remains closed

The checkout route returns the closed-payment message unless the release gate and all pre-invoice checks pass. The source requires all of the following production switches to be explicitly true:

- `MPW_MOJPROP_DB_ALIAS_ENABLED` with `MPW_MOJPROP_DEPLOYMENT_ENV=production`
- `MPW_MOJPROP_PRODUCTION_RELEASE_APPROVED`
- `MPW_MOJPROP_TRX_RELEASE_ENABLED`
- `MPW_MOJPROP_TRX_RPC_ATTESTED`
- `MPW_MOJPROP_SELLER_ELIGIBILITY_VERIFIED`
- `MPW_MOJPROP_INVOICE_CUSTODY_VERIFIED`
- `MPW_MOJPROP_REWARD_RESERVE_VERIFIED`
- `MPW_MOJPROP_REWARD_SETTLEMENT_RAIL_VERIFIED`
- `MPW_MOJPROP_DELIVERY_RECOVERY_VERIFIED`

The paid-admission gate separately requires:
- Final approval of the paid challenge rules and written paid terms.
- The effective scoring engine and payout calculator to match the published 100% eligible-profit commitment.
- A verified qualified reward reserve and real settlement rail, with private evidence references.
- The isolated production DB to contain the payment, wallet-proof nonce and rate-limit tables and all required migrations through `0011_starter30_rate_limit_bucket`.
- Physical recipient uniqueness/schema rules to match the one-owner-receiver mode.

The following production items are still independently unproven in the current release record:
1. Correct MojProp-only cPanel Passenger registration, app root, Python 3.11 interpreter and dedicated `mojprop_passenger_wsgi.py` startup. The inspected live .htaccess had conflicting Passenger declarations; cPanel UAPI from the ordinary VPS user was denied. Do not edit the live .htaccess by guess.
2. Applied and physically verified isolated production database migrations/schema. Staging SQLite evidence is not production evidence.
3. PR #3066 is already merged into `main` (merge commit `f3342f650d1a03c77165ec5e27320f03fe9c4995`) and the request-level host allowlist is present in main source. The remaining requirement is to deploy that exact reviewed source to the **independent MojProp Passenger application** and verify checkout/status behavior on the live MojProp hosts; legacy MojPlayWin GET/HEAD requests must redirect, legacy POSTs must be rejected, and unrelated hosts must receive 404.
4. Two independently operated, authenticated TRON-mainnet SolidityNode endpoints and their production credentials/attestation.
5. Seller legal eligibility, owner wallet custody and invoice collection authority.
6. Final approved customer terms, refund/manual-review process, verified reward reserve and actual payout rail.
7. Verified delivery and recovery after payment, including buyer portal/transactional email approvals where required.
8. Independent backup and restore evidence for the live site and isolated database.
9. Explicit owner authorization for production Passenger changes, production DB migration and payment activation.

## Required invariants for the implemented payment path

- A payable invoice must be created by the server, not from a browser-provided amount or recipient.
- Merchant attribution must remain strictly bound to `mojprop.top` / `www.mojprop.top`, the MojProp merchant identity, `tron-mainnet`, the one owner-approved receiver and exactly 30,000,000 sun.
- A new invoice requires explicit terms acceptance and a payer address. Before the UI displays transfer instructions, the same payer must pass the invoice-bound non-transfer wallet signature challenge.
- The two RPC providers must be independently configured and authenticated. A mismatch, incomplete proof, wrong sender/receiver/amount, failed execution, non-solidified transaction or out-of-window block time must not credit payment.
- Database settlement must remain atomic and idempotent. A repeated same txID for an already paid invoice may return the existing paid result; a txID assigned to another invoice must be rejected.
- A successful payment creates a simulated challenge account only. It must never be described as a real funded brokerage account or a guaranteed profit.
- Payment confirmation is not proof of learning-material delivery. Do not report revenue or successful delivery until the corresponding durable records and customer outcome are independently verified.
- Historical paid invoices, refunds and manual-review cases require reconciliation; never silently rewrite their contract version or settlement state.

## Operational rule

Keep the live checkout closed while any gate above is missing. Do not invent evidence references, set production flags, create invoices, request transfers, deploy Passenger changes, migrate the production database, or transfer TRX without the required evidence and separate owner authorization. No production payment or revenue is claimed by this document.

Official TRON references:
- https://developers.tron.network/docs/confirmation-semantics
- https://developers.tron.network/reference/gettransactionbyid
- https://developers.tron.network/reference/gettransactioninfobyid-1
- https://developers.tron.network/docs/tron-contracttype
