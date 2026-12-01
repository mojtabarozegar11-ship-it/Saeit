# MojProp local TRON signature verifier

This isolated Node.js package provides TIP-191 message-signature recovery for
MojProp Starter30 wallet-control challenges.

## Runtime contract

- Node.js 22.x only.
- Install exactly from the lockfile with `npm ci --ignore-scripts --no-audit --no-fund`.
- Dependency: `tronweb@6.2.2`, exact version and integrity-pinned.
- The CLI reads one JSON object from stdin: `{ "message": "...", "signature": "0x..." }`.
- It writes only the recovered Base58Check TRON address as JSON to stdout.
- It does not use RPC, a private key, wallet seed, remote API, or network access.
- Signature and message are never written to logs.

The Django wrapper invokes `verify.mjs` with an argument array (no shell),
a minimal environment, a five-second timeout, strict input/output validation,
and fail-closed behavior if Node or the pinned dependency is unavailable.

## Deployment gate

This package is source-only until an explicitly authorized MojProp runtime
deployment installs it in the dedicated MojProp application directory.
Do not install it in the shared Saeit or staging environment as a substitute.
The isolated database migration `0010_starter30_wallet_proof_nonce` must also
be applied only after a verified backup and a separate deployment approval.
