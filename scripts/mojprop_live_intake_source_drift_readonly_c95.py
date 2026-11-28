#!/usr/bin/env python3
"""Compare deployed cPanel Moj Prop intake source/URL mapping with audited main.

Owner-only stdin stream. Does not POST, connect to wallet, read buyer records,
create app files, issue an invoice, log Django settings/secrets or change host.
Git SHA-1 is for precise source identity, not a cryptographic trust signature.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import os
from pathlib import Path
import pwd
import stat
import sys

ROOT = Path("/home/zomorod2/Saeit-mojprop-candidate-20261122")
WEBROOT = ROOT
APP_USER = "zomorod2"
EXPECTED = {
    # Current audited main source hashes, independently confirmed identical on this PR branch.
    # The separate archived historical hashes remain in regression fixtures.
    # This is source identity only, not a live Passenger release.
    "core/mojprop_views.py": "d69ec8fbf2fb167e716d55ced8abf7952ddcd6aa",
    "core/mojprop_receipts.py": "9fe6eb1ad13857143440517b14b3f2ebcfef6db3",
    "core/mojprop_accessible_intake.py": "dbe747c0f451f0d173872fdd2929a71b3267fadd",
    "config/urls.py": "10e5b040ee0d9661ff28cc1c8498afef94c0c80e",
    "core/management/commands/mojprop_sales_action_queue.py":
        "095dcf51e005694f4cb24df1e39ce8a4f6a0cf08",
}
MAX_SOURCE = 128 * 1024

def exact_git_blob(data):
    if type(data) is not bytes or len(data) > MAX_SOURCE:
        raise ValueError("unexpected source")
    return hashlib.sha1(b"blob " + str(len(data)).encode() + bytes([0]) + data).hexdigest()

def safe_source_identity(root, rel, reference):
    """Return a bounded state and Git blob ID; never emit source bytes."""
    target = root / rel
    if not root.is_dir() or root.is_symlink():
        return "unavailable", None
    cursor = target
    while cursor != root:
        if cursor.is_symlink() or root not in cursor.parents:
            return "unavailable", None
        cursor = cursor.parent
    try:
        meta = target.lstat()
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid()
                or meta.st_size > MAX_SOURCE or meta.st_mode & 0o002):
            return "unsafe", None
        with target.open("rb") as handle:
            body = handle.read(MAX_SOURCE + 1)
        actual = exact_git_blob(body)
        return ("matches" if actual == reference else "drifted"), actual
    except FileNotFoundError:
        return "missing", None
    except (OSError, ValueError):
        return "unavailable", None


def safe_source_state(root, rel, reference):
    """Compatibility wrapper for the string-only source state."""
    return safe_source_identity(root, rel, reference)[0]


def read_only_route_snapshot():
    from django.urls import resolve
    result = {}
    for label, route in (
        ("canonical", "/moj-prop-intake/"),
        ("legacy", "/moj-prop/intake/"),
    ):
        try:
            match = resolve(route)
            view = inspect.unwrap(match.func)
            result[label] = (getattr(view, "__module__", "") == "core.mojprop_views"
                             and getattr(view, "__name__", "") == "mojprop_intake")
        except Exception:
            result[label] = False
    return result

def main():
    out = {
        "schema": "mojprop.intake.live_source_drift.readonly.v1",
        "read_only": True,
        "owner_identity_verified": False,
        "app_root_verified": False,
        "source_identity": {},
        "django_route_map_available": False,
        "django_route_map_probe_skipped_until_passenger_interpreter_verified": True,
        "canonical_intake_route_maps_to_mojprop_view": False,
        "legacy_intake_route_maps_to_mojprop_view": False,
        "public_wsgi_mentions_expected_app_root": False,
        "browser_public_endpoint_post_verified": False,
        "production_mysql_schema_upgrade_proven": False,
        "public_runtime_equals_cli_runtime_proven": False,
        "customer_data_accessed": False,
        "customer_lead_created": False,
        "production_release_permitted": False,
    }
    try:
        if pwd.getpwuid(os.geteuid()).pw_name != APP_USER:
            raise PermissionError("wrong app identity")
        out["owner_identity_verified"] = True
        if any(p.is_symlink() or not p.is_dir() for p in (ROOT, WEBROOT)):
            raise ValueError("app path not trusted")
        out["app_root_verified"] = True
        observations = {
            p: safe_source_identity(ROOT, p, v) for p, v in EXPECTED.items()
        }
        out["source_identity"] = {
            p: state for p, (state, _digest) in observations.items()
        }
        out["source_git_blobs"] = {
            p: digest for p, (_state, digest) in observations.items()
        }
        wsgi = WEBROOT / "passenger_wsgi.py"
        if wsgi.is_file() and not wsgi.is_symlink():
            data = wsgi.read_bytes()[:4096]
            out["public_wsgi_mentions_expected_app_root"] = str(ROOT).encode() in data
        # Do not import Django with the staging virtualenv interpreter.
        # Passenger's app-specific interpreter has not yet been proven.
        # Source identity is still collected; route binding stays explicitly unknown.
    except Exception as exc:
        out["probe_error_type"] = type(exc).__name__
    print("MOJPROP_C95_LIVE_INTAKE_SOURCE_READONLY=" + json.dumps(out, sort_keys=True))

if __name__ == "__main__":
    main()
