# MojProp cPanel grants and snapshot audit — 2026-12-01

## Scope and evidence

This record documents the successful owner-only, read-only GitHub Actions runs on PR #3055 head `39510b21c40a0163b59fdfa3df6fe5a8c4e1babd`.

- cPanel catalog/grants workflow run: `46596605065` — success.
- Immutable SQLite integrity workflow run: `46596605111` — success.
- CI run: `46596605170` — success.
- Django CI run: `46596605027` — success.
- Factory evidence quality tests: `46596605299` — success.

## cPanel metadata and grants

The pinned VPS-to-cPanel SSH relay and account identity checks succeeded. cPanel UAPI catalog and grant inspection completed with no error.

Sanitized results:
- cPanel databases enumerated: 7.
- MojProp candidate databases: 2 (one canonical match and one extended match).
- Candidate metadata complete: true.
- cPanel database-user associations inspected: 4.
- Read-only users: 0.
- Write-capable users: 4.
- Users with no privileges: 0.
- Grant inspection complete: true.
- Database names, usernames, credentials, application rows and raw privilege lists were not disclosed.
- No database connection was opened; no SQL changes, file changes, backup, restore, or production release occurred.
- No cost incurred.

**Interpretation:** none of the four associated database users is least-privilege read-only. This is a security and auditability gap. Do not change grants or create users without separate owner approval. This catalog result does not establish which candidate database is bound to the live Django runtime, nor does it prove either candidate contains a complete restored MojProp commerce schema.

## SQLite snapshots

Both fixed snapshots passed immutable read-only SQLite `quick_check`:
- SHA-256 verified for both.
- Source files unchanged.
- `sqlite_quick_check=ok` for both.
- Each snapshot contains 81 tables, with generic Saeit core/auth/Django schema.
- No customer/application rows were read.
- No files created/deleted and no production services touched.

**Interpretation:** these are healthy generic Saeit snapshots, not proof of a dedicated MojProp commerce database backup or populated isolated restore.

## CI

- CI and Django CI completed successfully.
- The cPanel grants test module ran 13 tests; all passed.
- Factory evidence policy tests completed successfully.

## Release decision

**HOLD — not production-ready.** This evidence does not authorize deployment, migrations, database grant changes, payment activation, TRON settlement, or customer-facing checkout. PR #3054 and PR #3055 remain draft/unmerged.

## Required next actions

1. Obtain owner-approved least-privilege database access or an independently verifiable read-only account, without changing existing grants until authorized.
2. Establish exact candidate database identity and prove its ownership/association to MojProp.
3. Produce and verify a populated isolated restore of the canonical `mojprop_commerce` schema, not merely a generic Saeit snapshot.
4. Prove candidate Django runtime alias binding to that verified tenant DB using a read-only, scoped check.
5. Keep deployment/payment gates closed until rollback, runtime, settlement, and signal-delivery gates are independently evidenced.

No production data or configuration was changed during this audit.
