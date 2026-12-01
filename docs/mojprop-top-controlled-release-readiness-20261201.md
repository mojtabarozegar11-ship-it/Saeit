# MojProp.top — Controlled Release Readiness Plan
Date: 2026-12-01
Scope: `mojprop.top` only. This document is a release-control record, not authorization to deploy.

## Current verified state

- PR #3054 code-validation baseline before this documentation-only update: `a85fb1852d2334383d90c79bafc630d7033c3b5c`. This document is a documentation-only addition; it does not change application code or authorize release. The PR remains Draft.
- Live cPanel checkout HEAD: `fe1e448b263e3164149a3c56f608316f0350a640`; it is not the PR candidate.
- Live checkout does not register `mojprop_commerce` in `INSTALLED_APPS`, does not include its API URL route, and has no database router configured.
- PR candidate registers `mojprop_commerce` and its URL route, and retains fail-closed database alias behavior.
- Current live candidate environment has a tenant database URL present but `MPW_MOJPROP_DB_ALIAS_ENABLED=false`. Django currently exposes only the `default` database alias and an empty router list.
- A fresh direct metadata-only connection to the tenant URL identified database `zomorod2_mojprop_iso` using database principal `zomorod2_mojprop_rt@localhost`. This connection was created only for SELECT/SHOW metadata inspection and closed afterward; no data was written.
- The tenant database currently contains 9 tables: `django_migrations` and 8 legacy `prop_firm` simulation tables. It contains no `mojprop_commerce` tables. Its migration history contains only `prop_firm` migrations through `0009_single_owner_receiver`.
- Exact row counts from that tenant DB: simulation account 0; simulation event 0; simulation identity 2; simulation invoice owner 1; login challenge 1; payment 1; payout commitment 0; stage transition 0. These rows are evidence of partial legacy simulation state, not proof of a populated, usable commercial tenant or complete restore. No row contents or identifiers were read.
- The tenant DB server reports `@@read_only=0`; the database principal has SELECT/INSERT/UPDATE/DELETE grants on that database. The audit itself issued only SELECT and SHOW statements. This is not a read-only DB credential; keep the release gate closed until a least-privilege read-only audit identity or equivalent control is established.
- Existing archive integrity is not equivalent to a usable restore. The available backup manifest says isolated restore is not verified; a separate restore audit had zero rows in the listed business/simulation tables. That earlier restore evidence is not sufficient to certify this currently inspected tenant database.
- The cPanel `.cpanel.yml` deploy hook is prohibited for this scope: its script runs migrations, modifies crontab, and deletes/replaces `public_html/faremah`.
- Existing release-gate workflow `mojprop-backend-gate-readonly-20261126.yml` audits a private signal-runtime archive, not the current MojProp commerce candidate. Its boolean repository variables do not prove tenant DB contents, runtime alias binding, or application migration state.

## Non-negotiable safety boundaries

1. Never deploy from the current live checkout or from a moving branch name; pin an exact approved commit SHA.
2. Never execute `.cpanel.yml` or `deploy/cpanel_deploy.sh` for MojProp.top.
3. Never alter, reset, clean, overwrite, or reuse the live checkout's uncommitted working tree.
4. Never modify Faremah, MojPlayWin, other domains, public_html siblings, crontab, DNS, or unrelated Passenger applications.
5. Never run migrations against the production tenant until an isolated populated restore, schema ownership, rollback, and exact target DB identity have been proven.
6. Never enable payment, invoice issuance, customer email, buyer portal, or signal delivery as a side effect of code deployment.
7. Do not expose DB URLs, credentials, API keys, wallet secrets, or private SSH material in logs or artifacts.
8. No production deploy, restart, migration, payment activation, DNS change, or customer communication without separate explicit approval.

## Required gates, in order

### Gate A — Source and runtime identity
- Verify the exact candidate SHA and repository identity.
- Verify active Passenger application root, interpreter, and WSGI module from the running worker and cPanel registration.
- Verify candidate Python 3.10 virtualenv dependency set and Django settings load.
- Verify `mojprop_commerce` is installed and URL resolution includes the MojProp API in the isolated candidate runtime.
- Verify all checks are read-only and do not import production secrets into logs.

### Gate B — Tenant database identity and recoverability
- Identify the intended tenant database using non-secret database metadata (server identity, database name, owner/grants, schema fingerprint).
- Prove it is not the factory/default database and not another site's database.
- Produce a consistent logical backup and verify its checksum.
- Restore that backup into a new isolated scratch database, never over the source.
- Verify expected tables, migrations, constraints, indexes, and non-zero representative row counts.
- Run a tenant-isolation test proving isolated models route only to `mojprop` and unrelated models remain on `default`.
- Record evidence references and cleanup only the newly created scratch database after review; never clean pre-existing DBs.

### Gate C — MojProp-only release package
- Build an immutable package from the approved SHA into a new versioned release directory.
- Use the verified Python 3.10 runtime and a release-local dependency check.
- Exclude `.env`, private keys, backups, user uploads, and all unrelated site assets.
- Prove package manifest and file hashes before any switch.
- Do not use shared deployment hooks or shared static/public_html cleanup routines.

### Gate D — Rollback and health verification
- Prove a rollback rehearsal in an isolated environment, including code pointer, static assets, and DB compatibility.
- Ensure the release procedure can restore the prior code pointer without deleting user data.
- Run pre-switch health checks and post-switch smoke tests for the root page, MojProp pages, catalog API, checkout status, and database isolation.
- Keep payment and buyer access disabled until their own independent gates pass.

### Gate E — Commercial readiness (separate from deployment)
- Complete persisted buyer wallet challenge and cryptographic signature verification.
- Complete dual-source TRON finality verification, unique TXID handling, atomic invoice settlement, and append-only ledger credit in the tenant DB.
- Complete Starter30 entitlement activation only after verified settlement.
- Complete paid signal entitlement, outbox consumer, actual delivery worker, and immutable delivery receipt.
- Provide a functioning customer brief/order intake route with privacy and consent handling.
- Verify commercial terms, seller eligibility, reward reserve, and manual payout process.
- Confirm a real successful customer payment before reporting revenue.

## Release decision

**HOLD — not releasable.** Current blockers are: live source is behind PR #3054; current candidate runtime has no tenant alias/router; the identified tenant DB contains only partial legacy simulation schema/state and no commerce tables; no populated isolated restore or least-privilege read-only audit identity is proven; no MojProp-specific safe release path is approved; TRON settlement, signal delivery, and customer intake remain incomplete.

The next permissible engineering work is isolated preflight and test construction. Production gates remain closed.


## 2026-12-01 follow-up verification (PR head `062bdaa4a59d5a4ec892c6766161e459a1489a6a`)

### CI and read-only workflow outcomes
- GitHub Actions CI run `46589951547` completed successfully; its single `test` job completed successfully.
- Django CI run `46589951576` completed successfully; its single `test` job completed successfully.
- MojProp first-customer source gate `46589951495` completed successfully. This is source-only evidence and explicitly not a production release.
- MojProp public reachability read-only run `46589951765` completed successfully. This confirms only that the probe workflow completed; it does not mean checkout or payment is live.
- MojProp live intake/source drift diagnostic `46589951494` completed successfully. Its job is explicitly read-only; it does not repair the live checkout.
- Unrelated workflow runs were excluded from this scope.

### Source-level buyer-path findings
- Candidate `mojprop_commerce/urls.py` currently exposes only `GET catalog/`; no public order, invoice, checkout, or lead-submission endpoint is registered there.
- Candidate `mojprop_commerce/views.py` implements a read-only catalog. It explicitly queries `CatalogProduct.objects.using("mojprop")`, returns HTTP 503 when the dedicated alias is unavailable, and hard-codes `purchasing_enabled=false` and `payment_status=not_available`. This is fail-closed behavior, not a payable checkout.
- Candidate `config/urls.py` includes `api/mojprop/`; the live checkout did not. This explains the previously observed live catalog API 404 as source drift. If the route is deployed without the tenant alias/schema, expected behavior is a controlled 503, not successful product retrieval.
- Candidate settings register `mojprop_commerce` and the MojProp routers, but the live environment's current alias flag remains disabled and the observed live Django settings expose only `default`. Candidate source therefore does not prove live runtime configuration.
- The candidate source contains Buyer, Lead, Order, Invoice, WalletChallenge, LedgerEntry, Entitlement and Outbox models, but the actual tenant database inspected earlier has no commerce tables. Source models are not persisted production capability.

### Current engineering decision
- CI success improves confidence in the candidate source only; it does not clear database, runtime, release, or commercial gates.
- Do not merge/deploy this candidate as a revenue fix. The only customer-safe state today is explicitly non-payable.
- Next code milestone must be a complete, tested MojProp-only buyer journey on an isolated populated tenant restore: lead intake (privacy/consent + spam/rate controls), catalog-to-order, persisted wallet challenge and server-side signature verification, dual-provider TRON finality, idempotent settlement/ledger, entitlement activation, and auditable manual fulfillment/delivery.
- No workflow was dispatched, no production environment value was changed, no migration or deploy was run, no customer message was sent, and no payment was enabled during this follow-up.


## Follow-up review of the read-only preflight safety comment

- The PR review history contains two COMMENTED reviews and no approving review; no inline review threads were returned. The reviews explicitly say to keep PR #3054 Draft and unmerged.
- Reinspection of `scripts/mojprop_commerce_runtime_preflight_20261130.py` shows the current source now has a backend-enforced SQLite read-only path: it rejects missing, non-regular, symlink, relative, and in-memory DB paths, then configures SQLite URI `mode=ro` before Django opens either connection.
- PostgreSQL and MySQL are explicitly rejected with `backend_read_only_adapter_unavailable`; the script does not optimistically inspect server databases using ordinary writable credentials. This satisfies the fail-closed branch of the earlier review request at source level.
- The script uses metadata/SELECT-only probes, does not call MigrationRecorder.ensure_schema(), and does not create missing migration tables. Its report contains counts, booleans and blocker labels rather than database paths, hosts, usernames, credentials or row contents.
- Remaining evidence gap: this review cycle inspected the implementation source but did not locate and independently execute the matching unit tests for the SQLite read-only adapter. Therefore this is a source-level improvement, not a fully validated read-only preflight certification.
- The actual identified MojProp database is MySQL, so this script correctly refuses to inspect it until a tested MySQL read-only session adapter exists or an independently controlled least-privilege read-only credential/session is supplied.
- Decision remains HOLD. No DB connection, production environment change, workflow dispatch, migration, deploy, service restart, or customer-facing action was performed in this cycle.
