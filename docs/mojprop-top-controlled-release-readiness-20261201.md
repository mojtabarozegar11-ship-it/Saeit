# MojProp.top — Controlled Release Readiness Plan
Date: 2026-12-01
Scope: `mojprop.top` only. This document is a release-control record, not authorization to deploy.

## Current verified state

- PR #3054 code-validation baseline before this documentation-only commit: `a85fb1852d2334383d90c79bafc630d7033c3b5c`. Current PR head after the documentation corrections: `9d28ea77fc4176682906ac731200f6b3239db65d` (documentation-only delta; PR remains Draft).
- Live cPanel checkout HEAD: `fe1e448b263e3164149a3c56f608316f0350a640`; it is not the PR candidate.
- Live checkout does not register `mojprop_commerce` in `INSTALLED_APPS`, does not include its API URL route, and has no database router configured.
- PR candidate registers `mojprop_commerce` and its URL route, and retains fail-closed database alias behavior.
- Current live candidate environment has a tenant database URL present but `MPW_MOJPROP_DB_ALIAS_ENABLED=false`. Django currently exposes only the `default` database alias and an empty router list.
- Existing archive integrity is not equivalent to a usable restore. The available backup manifest says isolated restore is not verified; a separate restore audit had zero rows in the listed business/simulation tables.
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

**HOLD — not releasable.** Current blockers are: live source is behind PR #3054; current candidate runtime has no tenant alias/router; tenant restore is not proven populated and recoverable; no MojProp-specific safe release path is approved; TRON settlement, signal delivery, and customer intake remain incomplete.

The next permissible engineering work is isolated preflight and test construction. Production gates remain closed.