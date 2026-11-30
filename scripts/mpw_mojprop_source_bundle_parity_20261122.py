#!/usr/bin/env python3
"""Read-only Moj Prop source parity gate for the manually routed owner cPanel app.

This is deliberately NOT a deployer and is NOT a financial admission gate.
It reads twelve selected source files and direct source dependencies to expose a *known* class of mixed-version
release that could make the live rules and the buyer's promised terms diverge.
A source match does NOT prove active LSWSGI processes reloaded, legal eligibility,
an invoice, company reward reserves, settled blockchain transfers or delivery.

Usage (on the authorized owner cPanel account): python3 -B - --check
No subprocesses, HTTP, writes, crontab changes, payments or app restarts.
"""
from __future__ import annotations

import hashlib
import json
import stat
import sys
from pathlib import Path

PUBLIC_EFFECTIVE_ROOT = Path("/home/zomorod2/Saeit-mojprop-candidate-20261122")
PUBLIC_WSGI = Path("/home/zomorod2/mojplaywin.com/passenger_wsgi.py")

# Historical receiver-pool source blobs: 60d413881e61cad3b31902acb73b7188a52f0394, 1562410bf3a569e2e132190764896fe3841a74e5
# Updated 2026-11-23 ONLY for source-exactness of the reviewed new single-
# owner receiving-wallet policy; NOT proof of live WSGI, historical receipts,
# finance approval, any wallet balance or permission to issue invoices.
# Pinned reviewed source bundles; never guess current
# mainline parity from a runtime environment variable or a Django release flag.
REQUIRED = {
    "prop_firm/simulation_policy.py": "15c5771e340315ebd649f92224ddd9bce138a256",
    "prop_firm/rules.py": "550269ebf2de3e2f1b50ade0939680597845e224",
    "prop_firm/simulation_payout.py": "fcb94c6bed91554aa58ad8943bebc71061748924",
    "prop_firm/starter30_paid_admission.py": "0570ea018d29be2f3541ff850ad9e64da494f073",
    "prop_firm/policy_integrity.py": "68dfaf2a31e6f63f2c25f8eea93843f27f73d7d8",
    "prop_firm/starter30_live.py": "3ea04c899ebefbe52675c731eb5cf0d4d722059a",
    "prop_firm/customer_portal_views.py": "7d4d087a0ac03d6b445b495cf6702db5a00579d5",
    "prop_firm/models.py": "5576f0d29347e4ee41af6d63cb385583815bd03e",
    "prop_firm/simulation_identity_adapter.py": "0b4e6bf2050634816314b0ced5b8e424f5a5d2ad",
    "prop_firm/starter30_checkout_email.py": "dc6cdf6daae0b3649a1db4811f4aa3834e37df38",
    "prop_firm/starter30_receiver_pool.py": "505a78b499d1f2f41f77de1c3396f80c826261bd",
    # Updated 2026-11-30 for the reviewed tenant-router extension adding the WalletNonceClaim model label. This pins source identity only; it does not authorize a live cPanel copy or production release.
    "config/mojprop_db_router.py": "f19703ca56e988102190d9115aa0bd391542ba06",
}
EXPECTED_COUNT = 12


def git_blob(raw: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()


def check_bundle(root: Path) -> dict:
    """No side effects: inspect only file existence, type and exact Git blobs."""
    rows = []
    for relative, expected in REQUIRED.items():
        path = root / relative
        status = "MISSING"
        actual = None
        try:
            if path.is_symlink() or path.parent.is_symlink():
                status = "UNSAFE_LINK"
            elif path.is_file():
                info = path.stat()
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    status = "UNSAFE_FILE"
                else:
                    actual = git_blob(path.read_bytes())
                    status = "MATCH" if actual == expected else "DRIFT"
        except OSError:
            status = "UNREADABLE"
        rows.append({
            "file": relative,
            "status": status,
            "expected_blob": expected,
            "actual_blob": actual,
        })
    match_count = sum(row["status"] == "MATCH" for row in rows)
    summary = {
        "scope": "exactly_twelve_production_source_files_only",
        "source_root": str(root),
        "checked": len(rows),
        "matched": match_count,
        "missing": sum(row["status"] == "MISSING" for row in rows),
        "drift": sum(row["status"] == "DRIFT" for row in rows),
        "unsafe_or_unreadable": sum(row["status"] in ("UNSAFE_LINK", "UNSAFE_FILE", "UNREADABLE") for row in rows),
        "source_bundle_matches": (len(rows) == EXPECTED_COUNT and match_count == EXPECTED_COUNT),
        "worker_reload_proven": False,
        "financial_release_proven": False,
        "written_live_changes": 0,
        "components": rows,
    }
    return summary


def wsgi_root_matches(wsgi: Path, expected: Path) -> bool:
    """Fail closed if the actual public Passenger shim points elsewhere."""
    try:
        if wsgi.is_symlink() or not wsgi.is_file() or expected.is_symlink():
            return False
        lines = wsgi.read_text(encoding="utf-8").splitlines()
        return (
            lines.count("APP='" + str(expected) + "'") == 1
            and "os.chdir(APP)" in lines
            and any("sys.path.insert(0, APP)" in item for item in lines)
        )
    except (OSError, UnicodeError):
        return False


def main(args: list[str]) -> int:
    if args != ["--check"]:
        print("Only read-only --check is supported.", file=sys.stderr)
        return 64
    if not wsgi_root_matches(PUBLIC_WSGI, PUBLIC_EFFECTIVE_ROOT):
        print(json.dumps({
            "source_bundle_matches": False,
            "reason": "effective_public_wsgi_root_unverified",
            "written_live_changes": 0,
        }, sort_keys=True))
        return 2
    report = check_bundle(PUBLIC_EFFECTIVE_ROOT)
    print(json.dumps(report, sort_keys=True, ensure_ascii=True))
    return 0 if report["source_bundle_matches"] else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
