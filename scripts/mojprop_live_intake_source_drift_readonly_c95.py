#!/usr/bin/env python3
"""Compare deployed cPanel Moj Prop intake source/URL mapping with audited main.

Owner-only stdin stream. Does not POST, connect to wallet, read buyer records,
create app files, issue an invoice, log Django settings/secrets or change host.
Git SHA-1 is for precise source identity, not a cryptographic trust signature.
"""
from __future__ import annotations

import ast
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

def static_mojprop_route_snapshot(root):
    """Parse only bounded URLconf AST; never import Django or execute project code."""
    target = root / "config/urls.py"
    try:
        if target.is_symlink() or not target.is_file():
            return {"available": False, "routes": []}
        meta = target.lstat()
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid()
                or meta.st_mode & 0o022 or meta.st_size > MAX_SOURCE):
            return {"available": False, "routes": []}
        source = target.read_bytes()
        if len(source) > MAX_SOURCE:
            return {"available": False, "routes": []}
        tree = ast.parse(source.decode("utf-8", "strict"), filename="config/urls.py")
    except (OSError, UnicodeError, SyntaxError, ValueError, RecursionError, MemoryError):
        return {"available": False, "routes": []}

    imported = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "core.mojprop_views":
            for alias in node.names:
                local = alias.asname or alias.name
                imported[local] = alias.name

    routes = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_path = isinstance(func, ast.Name) and func.id == "path"
        if not is_path or len(node.args) < 2:
            continue
        route_node = node.args[0]
        if not isinstance(route_node, ast.Constant) or type(route_node.value) is not str:
            continue
        route = route_node.value
        if not route.startswith(("moj-prop", "mojprop-starter30")):
            continue
        view_node = node.args[1]
        target_name = None
        target_module = None
        if isinstance(view_node, ast.Name):
            target_name = view_node.id
            if target_name in imported:
                target_module = "core.mojprop_views"
                target_name = imported[target_name]
        elif isinstance(view_node, ast.Call) and isinstance(view_node.func, ast.Attribute):
            if isinstance(view_node.func.value, ast.Name):
                target_name = view_node.func.value.id + "." + view_node.func.attr
        elif isinstance(view_node, ast.Attribute) and isinstance(view_node.value, ast.Name):
            target_name = view_node.value.id + "." + view_node.attr
        route_name = None
        for kw in node.keywords:
            if kw.arg == "name" and isinstance(kw.value, ast.Constant) and type(kw.value.value) is str:
                route_name = kw.value.value[:100]
        routes.append({
            "route": route[:180],
            "target_module": target_module,
            "target_name": (target_name or "dynamic")[:100],
            "name": route_name,
        })
        if len(routes) >= 80:
            break
    routes.sort(key=lambda item: (item["route"], item["name"] or "", item["target_name"]))
    return {"available": True, "routes": routes}



STRUCTURE_IMPORT_ALLOWLIST = {
    "django.conf", "django.core.exceptions", "django.core.validators",
    "django.db", "django.http", "django.middleware.csrf", "django.urls",
    "django.utils", "django.views.decorators.csrf", "django.views.decorators.http",
    "datetime", "hashlib", "hmac", "html", "ipaddress", "json", "secrets", "uuid",
    ".commerce_funnel", ".models", ".mojprop_accessible_intake",
    ".mojprop_catalog_contract", ".mojprop_receipts",
    "core.mojprop_views", "core.mojprop_receipts",
    "core.mojprop_accessible_intake", "core.mojprop_quote_views",
    "prop_firm.starter30_views", "services.mojtaba_signal_catalog",
}
EXPECTED_TOP_LEVEL_SYMBOLS = {
    "config/urls.py": ["_host_aware_home"],
    "core/mojprop_views.py": [
        "_allowlisted_self_declared_lead_source", "_text", "_unique_pairs",
        "_payload", "_client_ip", "_ip_hash", "_request_id", "_keyed_request_id",
        "_matches_keyed_retry", "_intake_success", "_rate_limited", "_json",
        "_crm_storage_unavailable", "mojprop_intake", "_mojprop_intake_api",
        "mojprop_receipt_status",
    ],
    "core/mojprop_accessible_intake.py": [
        "_safe_digital_product", "_private_html", "_safe_service_prefill",
        "_attribution_hidden_fields", "_options", "_verified_public_campaign_suffix",
        "request_form", "status_form", "status_result", "created_receipt",
    ],
}


def static_module_structure_snapshot(root, rel):
    """Emit bounded AST names only; never import or execute the inspected module."""
    if rel not in EXPECTED_TOP_LEVEL_SYMBOLS:
        return {"available": False, "imports": [], "symbols": [], "methods": []}
    target = root / rel
    try:
        if root.is_symlink() or not root.is_dir():
            raise ValueError("untrusted root")
        cursor = target
        while cursor != root:
            if cursor.is_symlink() or root not in cursor.parents:
                raise ValueError("untrusted path")
            cursor = cursor.parent
        meta = target.lstat()
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid()
                or meta.st_mode & 0o022 or meta.st_size > MAX_SOURCE):
            raise ValueError("unsafe source")
        source = target.read_bytes()
        if len(source) > MAX_SOURCE:
            raise ValueError("oversize source")
        tree = ast.parse(source.decode("utf-8", "strict"), filename=rel)
    except (OSError, UnicodeError, SyntaxError, ValueError, RecursionError, MemoryError):
        return {"available": False, "imports": [], "symbols": [], "methods": []}

    imports, symbols, methods = set(), set(), set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            imports.update(a.name for a in node.names if a.name in STRUCTURE_IMPORT_ALLOWLIST)
        elif isinstance(node, ast.ImportFrom):
            module = ("." * node.level) + (node.module or "")
            if module in STRUCTURE_IMPORT_ALLOWLIST:
                imports.add(module)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            symbols.add(node.name)
            if isinstance(node, ast.ClassDef):
                methods.update(
                    node.name + "." + child.name for child in node.body
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                )
    expected = set(EXPECTED_TOP_LEVEL_SYMBOLS[rel])
    return {
        "available": True,
        "imports": sorted(imports)[:80],
        "symbols": sorted(symbols)[:120],
        "methods": sorted(methods)[:160],
        "expected_symbols_match": symbols == expected,
        "missing_expected_symbols": sorted(expected - symbols),
        "unexpected_symbols": sorted(symbols - expected),
    }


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
        "static_route_snapshot_available": False,
        "static_route_snapshot": [],
        "canonical_static_route_maps_to_mojprop_view": False,
        "legacy_static_route_maps_to_mojprop_view": False,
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
        structure_paths = (
            "config/urls.py",
            "core/mojprop_views.py",
            "core/mojprop_accessible_intake.py",
        )
        out["module_structure_snapshot"] = {
            rel: static_module_structure_snapshot(ROOT, rel)
            for rel in structure_paths
        }
        out["module_structure_all_expected_symbols_match"] = all(
            item.get("available") is True and item.get("expected_symbols_match") is True
            for item in out["module_structure_snapshot"].values()
        )
        route_snapshot = static_mojprop_route_snapshot(ROOT)
        out["static_route_snapshot_available"] = route_snapshot["available"]
        out["static_route_snapshot"] = route_snapshot["routes"]
        for item in route_snapshot["routes"]:
            if item["target_module"] == "core.mojprop_views" and item["target_name"] == "mojprop_intake":
                if item["route"] == "moj-prop-intake/":
                    out["canonical_static_route_maps_to_mojprop_view"] = True
                if item["route"] == "moj-prop/intake/":
                    out["legacy_static_route_maps_to_mojprop_view"] = True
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
