#!/usr/bin/env python3
"""Owner-only read-only cPanel docroot and Passenger identity probe for MojProp.

Uses the documented cPanel UAPI DomainInfo::domains_data read-only operation
as the authoritative domain-to-document-root source. It inspects only the exact
docroots returned for mojprop.top/www.mojprop.top, plus fixed fallback candidates.
Never reads .env, Django settings, databases, customer data or arbitrary files.
No HTTP, POST, file writes, deployment, restart, email or financial operations.
"""
from __future__ import annotations
import ast
import json
import hashlib
import os
from pathlib import Path
import pwd
import stat
import subprocess

HOME = Path("/home/zomorod2")
UAPI = "/usr/bin/uapi"
TARGETS = {"mojprop.top", "www.mojprop.top"}
FALLBACKS = (
    HOME / "mojprop.top",
    HOME / "mojprop.top" / "public_html",
    HOME / "domains" / "mojprop.top" / "public_html",
    HOME / "public_html",
)
MAX_FILE = 65536
MAX_UAPI = 65536
EXPECTED_GIT_BLOBS = {
    "config/urls.py": "10e5b040ee0d9661ff28cc1c8498afef94c0c80e",
    "core/mojprop_views.py": "d69ec8fbf2fb167e716d55ced8abf7952ddcd6aa",
    "core/mojprop_receipts.py": "9fe6eb1ad13857143440517b14b3f2ebcfef6db3",
    "core/mojprop_accessible_intake.py": "dbe747c0f451f0d173872fdd2929a71b3267fadd",
    "core/management/commands/mojprop_sales_action_queue.py": "095dcf51e005694f4cb24df1e39ce8a4f6a0cf08",
    "templates/moj-prop-v4/index.html": "cc035333d70ce0008df7d746bc35c8d290e7b7ef",
}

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
    result = {"document_root": str(root.relative_to(HOME)), "directory_state": "missing",
              "passenger_wsgi_state": "missing", "wsgi_ast_valid": False,
              "wsgi_config_application_import": False, "htaccess_state": "missing",
              "passenger_directive_count": 0, "document_root_index_present": False, "source_identity": {}}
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
    try:
        result["document_root_index_present"] = (
            not idx.is_symlink() and idx.is_file() and idx.stat().st_uid == os.geteuid()
            and idx.stat().st_size <= MAX_FILE
        )
    except OSError:
        result["document_root_index_present"] = False
    for rel, expected_blob in EXPECTED_GIT_BLOBS.items():
        target = root / rel
        data = safe_file(target, root)
        if data is None:
            state = "unsafe" if target.exists() or target.is_symlink() else "missing"
            result["source_identity"][rel] = {"state": state}
            continue
        blob = hashlib.sha1(
            b"blob " + str(len(data)).encode("ascii") + bytes([0]) + data
        ).hexdigest()
        result["source_identity"][rel] = {
            "state": "matches_main" if blob == expected_blob else "drifted",
            "git_blob_sha": blob,
        }
    return result

def extract_domain_rows(data):
    rows = []
    if type(data) is list:
        rows.extend(x for x in data if type(x) is dict)
    elif type(data) is dict:
        for key in ("main_domain", "addon_domains", "sub_domains", "parked_domains"):
            value = data.get(key)
            if type(value) is dict:
                rows.append(value)
            elif type(value) is list:
                rows.extend(x for x in value if type(x) is dict)
    return rows

def query_docroots():
    info = os.lstat(UAPI)
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or info.st_uid not in (0, os.geteuid()):
        return False, []
    env = {"LC_ALL": "C", "PATH": "/usr/bin:/bin:/usr/local/bin",
           "HOME": str(HOME), "USER": "zomorod2", "LOGNAME": "zomorod2"}
    for args in (
        [UAPI, "--output=json", "--user=zomorod2", "DomainInfo", "domains_data"],
        [UAPI, "--output=json", "DomainInfo", "domains_data"],
    ):
        try:
            p = subprocess.run(args, capture_output=True, timeout=15, check=False, env=env)
        except (OSError, subprocess.SubprocessError):
            continue
        if p.returncode != 0 or not 0 < len(p.stdout) <= MAX_UAPI:
            continue
        try:
            payload = json.loads(p.stdout)
        except (UnicodeError, ValueError, TypeError):
            continue
        envelope = payload.get("result") if type(payload) is dict else None
        if type(envelope) is not dict or envelope.get("status") != 1:
            continue
        rows = []
        for row in extract_domain_rows(envelope.get("data")):
            domain = row.get("domain")
            docroot = row.get("documentroot", row.get("docroot", row.get("document_root")))
            if type(domain) is str and domain.lower() in TARGETS and type(docroot) is str:
                path = Path(docroot)
                if path.is_absolute() and ".." not in path.parts and HOME in path.parents:
                    rows.append((domain.lower(), path))
        return True, rows
    return False, []

def main():
    out = {"schema": "mojprop.top.passenger_domain_identity.readonly.c136.v1",
           "read_only": True, "owner_identity_verified": False,
           "home_directory_safe": False, "uapi_query_completed": False,
           "domain_mapping_proven": False, "domain_docroots": [],
           "candidate_roots": [], "passenger_runtime_proven": False,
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
            ok, rows = query_docroots()
            out["uapi_query_completed"] = ok
            unique = {}
            for domain, root in rows:
                unique[(domain, str(root))] = root
            out["domain_mapping_proven"] = bool(unique)
            out["domain_docroots"] = [
                {"domain": domain, "document_root": str(root.relative_to(HOME))}
                for domain, root in sorted(unique.items())
            ]
            roots = list(dict.fromkeys(unique.values())) or list(FALLBACKS)
            out["candidate_roots"] = [inspect_root(p) for p in roots]
    except (OSError, KeyError, ValueError, subprocess.SubprocessError):
        pass
    print("MOJPROP_C136_DOMAIN_READONLY=" + json.dumps(out, sort_keys=True))

if __name__ == "__main__":
    main()
