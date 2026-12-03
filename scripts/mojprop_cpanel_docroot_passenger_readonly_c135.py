#!/usr/bin/env python3
"""Read-only mapping of MojProp cPanel docroot to its Passenger directives.

Uses DomainInfo::domains_data as the authoritative docroot source. Emits only
fixed labels and booleans. Never changes files, configuration, services, DB,
payments, mail, or deployment state.
"""
from __future__ import annotations

import json
import os
import pwd
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath

DOMAINS = {"mojprop.top", "www.mojprop.top"}
HOME = Path("/home/zomorod2")
ROOTS = {
    "/home/zomorod2/Saeit-mojprop-candidate-20261122": "mojprop-candidate",
    "/home/zomorod2/Saeit-mojprop-runtime-20261127": "mojprop-runtime",
    "/home/zomorod2/Saeit-mojprop-live-20261127": "mojprop-live",
    "/home/zomorod2/Saeit-staging": "saeit-staging",
    "/home/zomorod2/Saeit": "saeit-main",
    "/home/zomorod2/mojplaywin.com": "mojplaywin-public",
}
DIRECTIVE = re.compile(r"^\s*(PassengerAppRoot|PassengerPython|PassengerStartupFile)\s+([^#\s]+)", re.I)


def _root_label(value):
    if not isinstance(value, str) or not value.startswith("/"):
        return "unknown"
    normalized = value.rstrip("/")
    for known, label in sorted(ROOTS.items(), key=lambda item: len(item[0]), reverse=True):
        if normalized == known or normalized.startswith(known + "/"):
            return label
    return "other"


def _entries(node, depth=0):
    if depth > 12:
        return
    if isinstance(node, dict):
        domain = node.get("domain") or node.get("servername")
        if isinstance(domain, str) and domain.lower().rstrip(".") in DOMAINS:
            yield node
        for value in list(node.values())[:150]:
            if isinstance(value, (dict, list)):
                yield from _entries(value, depth + 1)
    elif isinstance(node, list):
        for value in node[:300]:
            yield from _entries(value, depth + 1)


def _uapi_domains_data():
    exe = shutil.which("uapi")
    if not exe:
        return None
    try:
        p = subprocess.run(
            [exe, "--output=json", "DomainInfo", "domains_data", "format=list"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=25, check=False,
        )
        if p.returncode or len(p.stdout) > 2_000_000:
            return None
        payload = json.loads(p.stdout)
        result = payload.get("result") if isinstance(payload, dict) else None
        if not isinstance(result, dict) or result.get("status") not in (1, True):
            return None
        return result.get("data")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def _safe_docroot(value):
    if not isinstance(value, str) or not value.startswith(str(HOME) + "/"):
        return None
    candidate = Path(value)
    try:
        if candidate.is_symlink() or not candidate.is_dir():
            return None
        resolved = candidate.resolve(strict=True)
        if resolved == HOME or HOME not in resolved.parents:
            return None
        return resolved
    except (OSError, RuntimeError):
        return None



def _passenger_app_root_token_class(app_root):
    """Classify syntax only; never expand variables or resolve relative paths."""
    if not isinstance(app_root, str) or not app_root.strip():
        return "unavailable"
    token = app_root.strip()
    if token.startswith("/"):
        return "absolute"
    if token.startswith("~") or re.search(r"\\$[A-Za-z_][A-Za-z0-9_]*|\\$\\{[^}]+\\}|%[A-Za-z_][A-Za-z0-9_]*%", token):
        return "variable-or-home-relative"
    return "relative-literal"


def _passenger_root_relation(docroot, app_root):
    """Compare normalized owner-local paths without emitting either path."""
    if docroot is None or not isinstance(app_root, str) or not app_root.strip():
        return "unavailable"
    # Do not expand variables or resolve a relative token against an assumed base.
    if not app_root.startswith("/"):
        return "relative-or-variable"
    if ".." in PurePosixPath(app_root).parts:
        return "unsafe"
    normalized = Path(os.path.normpath(app_root))
    home = Path(str(HOME))
    if normalized == home or home not in normalized.parents:
        return "outside-owner-home"
    doc = Path(os.path.normpath(str(docroot)))
    if normalized == doc:
        return "same"
    if normalized in doc.parents:
        return "passenger-root-ancestor"
    if doc in normalized.parents:
        return "passenger-root-descendant"
    return "unrelated-owner-local-path"

def inspect(domain_data=None):
    if domain_data is None:
        domain_data = _uapi_domains_data()
    matched = list(_entries(domain_data))
    reports = []
    for entry in matched[:4]:
        raw_root = entry.get("documentroot")
        label = _root_label(raw_root)
        docroot = _safe_docroot(raw_root)
        htaccess = docroot / ".htaccess" if docroot else None
        readable = False
        directives = {}
        if htaccess and htaccess.exists() and not htaccess.is_symlink():
            try:
                if htaccess.is_file() and htaccess.stat().st_size <= 262144:
                    content = htaccess.read_text(encoding="utf-8", errors="replace")
                    readable = True
                    for line in content.splitlines()[:5000]:
                        match = DIRECTIVE.match(line)
                        if match:
                            key, value = match.groups()
                            directives[key.lower()] = value
            except OSError:
                pass
        app_root = directives.get("passengerapproot")
        reports.append({
            "docroot_class": label,
            "docroot_inside_owner_home": docroot is not None,
            "htaccess_readable": readable,
            "passenger_app_root_present": app_root is not None,
            "passenger_app_root_class": _root_label(app_root) if app_root else "absent",
            "passenger_app_root_token_class": _passenger_app_root_token_class(app_root),
            "passenger_app_root_relation": _passenger_root_relation(docroot, app_root),
            "passenger_python_directive_present": "passengerpython" in directives,
            "passenger_startup_directive_present": "passengerstartupfile" in directives,
            "docroot_matches_passenger_root": bool(
                docroot and app_root and
                (str(docroot) == app_root.rstrip("/") or str(docroot).startswith(app_root.rstrip("/") + "/"))
            ),
        })
    return {
        "schema": "mojprop.cpanel_docroot_passenger_directives.readonly.c135.v2",
        "read_only": True,
        "uapi_query_completed": domain_data is not None,
        "matching_domain_records": min(4, len(matched)),
        "domains": reports,
        "raw_uapi_emitted": False,
        "filesystem_paths_emitted": False,
        "htaccess_content_emitted": False,
        "database_accessed": False,
        "customer_data_accessed": False,
        "files_modified": False,
        "service_restarted": False,
        "payment_created": False,
        "email_sent": False,
        "deployment_authorized": False,
        "cost_incurred": False,
    }


if __name__ == "__main__":
    if pwd.getpwuid(os.geteuid()).pw_name != "zomorod2":
        raise SystemExit("WRONG_CPANEL_ACCOUNT")
    print("MOJPROP_C135_DOCROOT_PASSENGER_READONLY=" + json.dumps(inspect(), sort_keys=True))
