#!/usr/bin/env python3
"""Bounded, owner-only, read-only identity probe for the standalone MojProp domains.

Inspects only fixed candidate document roots under the cPanel account home.
Never reads .env, application settings, databases, customer data or arbitrary paths.
It does not import Django, make HTTP requests, write files, deploy or restart Passenger.
"""
from __future__ import annotations
import ast
import json
import os
from pathlib import Path
import pwd
import stat

HOME = Path("/home/zomorod2")
CANDIDATES = (
    HOME / "mojprop.top",
    HOME / "mojprop.top" / "public_html",
    HOME / "domains" / "mojprop.top" / "public_html",
    HOME / "public_html",
)
MAX_FILE = 65536

def safe_dir(path: Path) -> bool:
    try:
        st = path.lstat()
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and not (st.st_mode & 0o022)

def safe_file(path: Path, root: Path):
    if root not in path.parents or path.is_symlink():
        return None
    parent = path.parent
    while parent != root:
        if not safe_dir(parent):
            return None
        parent = parent.parent
    if not safe_dir(root):
        return None
    try:
        st = path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or st.st_size > MAX_FILE or st.st_mode & 0o022 or st.st_nlink != 1:
            return None
        return path.read_bytes()
    except OSError:
        return None

def inspect_root(root: Path):
    result = {"candidate": str(root.relative_to(HOME)), "directory_state": "missing",
              "passenger_wsgi_state": "missing", "wsgi_ast_valid": False,
              "wsgi_config_application_import": False, "htaccess_state": "missing",
              "passenger_directive_count": 0, "document_root_index_present": False}
    if root.is_symlink():
        result["directory_state"] = "symlink_denied"
        return result
    if not root.exists():
        return result
    if not safe_dir(root):
        result["directory_state"] = "unsafe_or_not_owner_directory"
        return result
    result["directory_state"] = "owner_directory"
    wsgi = safe_file(root / "passenger_wsgi.py", root)
    if wsgi is not None:
        result["passenger_wsgi_state"] = "owner_regular_file"
        try:
            tree = ast.parse(wsgi.decode("utf-8"), mode="exec")
            result["wsgi_ast_valid"] = True
            result["wsgi_config_application_import"] = any(
                isinstance(n, ast.ImportFrom) and n.module == "config.wsgi"
                and any(a.name == "application" for a in n.names)
                for n in ast.walk(tree)
            )
        except (SyntaxError, UnicodeDecodeError, ValueError, RecursionError, MemoryError):
            result["passenger_wsgi_state"] = "invalid_or_unreadable"
    ht = safe_file(root / ".htaccess", root)
    if ht is not None:
        result["htaccess_state"] = "owner_regular_file"
        try:
            lines = ht.decode("utf-8", "replace").splitlines()
            result["passenger_directive_count"] = sum(
                1 for line in lines[:2000]
                if line.strip().lower().startswith(("passengerapproot", "passengerpython", "passengerenabled"))
            )
        except Exception:
            result["htaccess_state"] = "unreadable"
    idx = root / "index.html"
    result["document_root_index_present"] = (
        not idx.is_symlink() and idx.is_file() and idx.stat().st_uid == os.geteuid()
        and idx.stat().st_size <= MAX_FILE
    ) if idx.exists() else False
    return result

def main():
    out = {"schema": "mojprop.top.passenger_domain_identity.readonly.c136.v1",
           "read_only": True, "owner_identity_verified": False,
           "home_directory_safe": False, "candidate_roots": [],
           "domain_mapping_proven": False, "passenger_runtime_proven": False,
           "http_public_delivery_proven": False, "customer_data_accessed": False,
           "database_accessed": False, "payment_created": False,
           "email_sent": False, "files_modified": False, "deployment_authorized": False}
    try:
        if pwd.getpwuid(os.geteuid()).pw_name != "zomorod2":
            print("MOJPROP_C136_DOMAIN_READONLY=" + json.dumps(out, sort_keys=True))
            return
        out["owner_identity_verified"] = True
        out["home_directory_safe"] = safe_dir(HOME)
        if out["home_directory_safe"]:
            out["candidate_roots"] = [inspect_root(p) for p in CANDIDATES]
    except (OSError, KeyError, ValueError):
        pass
    print("MOJPROP_C136_DOMAIN_READONLY=" + json.dumps(out, sort_keys=True))

if __name__ == "__main__":
    main()
