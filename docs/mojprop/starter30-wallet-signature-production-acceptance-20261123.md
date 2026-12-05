# Starter30 — safe single-owner-wallet invoice signature release contract

**Status:** source-only. This document is a mandatory release contract, not evidence of production readiness.

## Hard boundaries
- Exactly one owner-approved receive-only TRON address. No alternative receiving wallets, shared reserve wallet, test payees, hardcoded secrets or automatic sweeping.
- Exactly **30 native TRX = 30,000,000 SUN**, TRON mainnet, only for a server-issued Starter30 invoice. No unique dust amount or unverified deposit.
- Challenge and simulated account stages (eventual progression up to the marketed virtual limits) use **simulation balances**, not live funded broker accounts; performance payouts, when earned, are real company obligations and must remain separately funded and legally reviewed.
- Never solicit seed phrases, private keys or password / signing device custody.

## Trust boundaries
1. Verify buyer's email with existing short-lived OTP; create at most one accountable pending invoice per legitimate buyer session under a dedicated isolated MariaDB transaction.
2. Record an immutable invoice: identity digest, terms hash, allowed sender address, sole receiver, 30 TRX, network, issued/expiry and state.
3. Server generates a random 32-byte nonce, HMAC/Django-signed ticket and canonical literal plaintext covering invoice ID, buyer identity digest, payer, receiver, amount/network, legal terms and official origin; return ticket and message.
4. Buyer optionally connects a compatible TRON signing wallet (e.g. TronLink, `trx.signMessageV2`) for **message signing only, not a TRX transfer**. Warn that exchanges may not offer this function.
5. **A trusted server verifier**, e.g. pinned TronWeb `Trx.verifyMessageV2(message, signature)`, recovers the TRON Base58 signer from the raw signed message; server compares it against invoice sender. The browser cannot send an unverified yes/no token.
6. After successful signature recovery, atomically insert/claim a nonce hash in *shared durable MariaDB* under a **unique nonce constraint**, bound to the invoice and identity, for no longer than 10 minutes; collision / timeout / verifier unavailability = HOLD, never PAID.
7. Concurrency: serialize invoice authorization per verified identity+sender. Reject any second active overlapping invoice for the same sender/owner-recipient unless both are directly resolved with authenticated wallet control and verified unique correlation. Never let public TXID alone choose an invoice owner.
8. Only thereafter give the buyer an invoice with the exact receiver and amount; complete transfer in user's own wallet. Two *independent* TRON solidity providers verify finalized network, native TRX transfer contract, on-chain sender, receiver, 30,000,000 SUN, transaction success and block-time validity.
9. Within isolated DB atomic transaction, lock invoice and enforce one unique global TXID, matching source wallet proof and no competing prior claimed transfer; only then assign account, mark PAID, publish unique receipt and download credentials.
10. Exchange/custodial wallet unable to sign: support evidence-led **human review** with strict no-automatic-entitlement policy and customer-safe instruction *not to send* before buyer's feasible reconciliation route is accepted. Never falsely promise walletless automated proof.
11. Preserve all old paid/expired invoices and recovery procedures. No backfill or rewriting historical evidence; any new required proof applies prospectively after compatible migration.
12. Restore/test backup and check exact production source-bundle parity, independent finance reserve proof, SMTP deliverability and safe worker reload on controlled production release. No one should declare financial go-live from release flags alone.

## Evidence gates
- Server cryptographic recovery not client JS; independently verified v2 input string. Never mix legacy `verifyMessage` with v2 `signMessageV2`.
- Unique index across nonce hash and across network+txid; prove concurrent claim under MariaDB.
- Automated negative tests: stolen public TXID, fake sender text, wrong signer, cross-invoice and cross-email, modified site/chain/price/recipient, expired ticket, replays, concurrent buyers, payment after expiry, historical invoice recovery, exchange sender manual hold, network-provider disagree, missing reserve proof.
- Explicit dynamic buyer state machine: EMAIL_VERIFIED → WALLET_PROVED → INVOICE_READY → CHAIN_FINAL → PAID → SIM_ACCOUNT_DELIVERED, with separate MANUAL_REVIEW and EXPIRED paths.
- No secret, customer raw email, raw IP, private seed or unmasked wallet set in public logs/GitHub. Use audited production-only config.

### Technical source — current main-branch cross-check (2026-12-05)
- `prop_firm/starter30_wallet_proof.py` is used by the live checkout view to issue and verify the invoice-bound wallet challenge. The customer signs a non-transfer message before payment instructions are shown; the signature remains mandatory for automatic credit.
- `prop_firm/starter30_live.py::_settle_verified_invoice` currently checks the finalized on-chain sender against the payer address, requires the persisted wallet-proof timestamp and sender binding, and calls `require_unambiguous_payer_claim()` before marking the invoice owner settled. The regression test `tests/test_mojprop_invoice_unique_receiver_attribution_20261121.py` asserts these integrations. The older statement that the payer-claim guard is “not integrated” is superseded.
- The owner-selected shared receive address is implemented by `prop_firm/starter30_receiver_pool.py`. Automatic admission additionally requires `MPW_MOJPROP_SINGLE_RECEIVER_MODE=True`, a private control evidence reference, migration `0009_single_owner_receiver`, durable payer/wallet-proof columns, a physically non-unique `recipient` column, and coherent isolated migration lineage through `0011_starter30_rate_limit_bucket`.
- The current candidate module `services/mojprop_starter30_tron_settlement.py` does **not** parse or validate TRON `raw_data.data` memo. Memo-bound invoice attribution is not implemented and is not an approved replacement for the wallet signature.
- The checkout's current email flow accepts a syntax-valid email for receipt/recovery; it does not require mailbox OTP. The earlier OTP requirement in this acceptance note is therefore not a description of the current checkout behavior. Email syntax or possession must not be treated as proof of wallet ownership.
- All of the above are source/test facts only. They do not prove that the independent MojProp Passenger app is deployed, that the isolated cPanel MariaDB schema/migrations match, that RPC credentials work, or that legal seller, reserve, manual payout, delivery and restore evidence has been independently accepted.

No production deployment, database migration, payment activation, wallet transfer, or financial release is authorized by this source correction.

Official docs:
- https://docs.tronlink.org/dapp/message-signing/
- https://tronweb.network/docu/docs/dapp/sign-in-with-tron
- https://tronweb.network/docu/docs/6.1.0/API%20List/trx/verifyMessageV2

No deployment/financial release claimed.
