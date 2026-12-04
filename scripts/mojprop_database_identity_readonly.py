#!/usr/bin/env python3
"""Read-only, secret-redacted mapping of MojProp's configured DB URLs to cPanel DB sizes.

Resolves the mojprop.top document root using cPanel UAPI, reads only that root's
.env file, extracts database names from DATABASE_URL and
MPW_MOJPROP_DATABASE_URL, and compares them with UAPI Mysql::list_databases.
It never connects to MySQL, reads application rows, emits DB names or secrets,
or changes files/database state.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import urllib.parse

ACCOUNT = "zomorod2"
DOMAIN = "mojprop.top"
HOME = Path("/home/zomorod2")
MAX_UAPI = 2_000_000
MAX_ENV = 262_144
DB_ID = re.compile(r"^[A-Za-z0-9_]{1,64}$")
KEYS = ("DATABASE_URL", "MPW_MOJPROP_DATABASE_URL")


def uapi_json(*args: str) -> dict:
    exe = "/usr/local/cpanel/bin/uapi"
    if not Path(exe).is_file():
        exe = "uapi"
    p = subprocess.run(
        [exe, "--output=json", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=35,
        check=False,
        env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
             "LANG": "C", "LC_ALL": "C"},
    )
    if p.returncode or len(p.stdout) > MAX_UAPI:
        raise ValueError("uapi_unavailable_or_oversized")
    obj = json.loads(p.stdout)
    result = obj.get("result") if isinstance(obj, dict) else None
    if not isinstance(result, dict) or result.get("status") not in (1, "1", True):
        raise ValueError("uapi_status_invalid")
    return result.get("data")


def find_domain_docroot(data) -> str:
    """Extract one unambiguous domain document root from UAPI DomainInfo data."""
    matches = []

    def walk(value, depth=0):
        if depth > 10 or len(matches) > 2:
            return
        if isinstance(value, dict):
            domains = [v for k, v in value.items()
                       if isinstance(k, str) and k.lower() in ("domain", "servername")]
            if any(type(v) is str and v.strip().lower().rstrip(".") == DOMAIN
                   for v in domains):
                matches.append(value)
                return
            for k, v in value.items():
                if isinstance(k, str) and k.strip().lower().rstrip(".") == DOMAIN and isinstance(v, dict):
                    matches.append(v)
                elif isinstance(v, (dict, list)):
                    walk(v, depth + 1)
        elif isinstance(value, list):
            for item in value[:1000]:
                walk(item, depth + 1)

    walk(data)
    if len(matches) != 1:
        raise ValueError("domain_missing_or_ambiguous")
    roots = list(dict.fromkeys(
        v.strip() for k, v in matches[0].items()
        if isinstance(k, str) and k.lower() in ("documentroot", "document_root", "docroot")
        and type(v) is str and v.strip()
    ))
    if len(roots) != 1:
        raise ValueError("docroot_missing_or_ambiguous")
    return roots[0]


def domain_docroot(data) -> Path:
    raw = Path(find_domain_docroot(data))
    if not raw.is_absolute() or ".." in raw.parts or not str(raw).startswith(str(HOME) + "/"):
        raise ValueError("docroot_outside_owner_home")
    cur = HOME
    hm = HOME.lstat()
    uid = os.geteuid()
    if not stat.S_ISDIR(hm.st_mode) or stat.S_ISLNK(hm.st_mode) or hm.st_uid != uid or hm.st_mode & 0o022:
        raise ValueError("owner_home_unsafe")
    for part in raw.relative_to(HOME).parts:
        cur = cur / part
        st = cur.lstat()
        if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode) or st.st_uid != uid or st.st_mode & 0o022:
            raise ValueError("docroot_component_unsafe")
    if raw.resolve(strict=True) != raw:
        raise ValueError("docroot_alias_unsafe")
    return raw


def configured_db_names(docroot: Path) -> dict:
    env_path = docroot / ".env"
    try:
        st = env_path.lstat()
    except FileNotFoundError:
        return {"env_file_state": "missing", "configured": {}}
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid() or st.st_size > MAX_ENV
            or st.st_mode & 0o022):
        raise ValueError("env_file_unsafe")
    # Parse only the two allowlisted keys. Values are never logged or returned.
    found = {}
    seen = set()
    # Open without following symlinks, then verify the opened inode matches
    # validated metadata. This closes the lstat/open substitution window.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(env_path, flags)
    try:
        opened = os.fstat(fd)
        if (not stat.S_ISREG(opened.st_mode) or opened.st_uid != os.geteuid()
                or opened.st_nlink != 1 or opened.st_size > MAX_ENV
                or opened.st_mode & 0o022 or opened.st_ino != st.st_ino
                or opened.st_dev != st.st_dev):
            raise ValueError("env_file_unsafe")
        with os.fdopen(fd, "r", encoding="utf-8", errors="strict", closefd=False) as stream:
            for line in stream:
                match = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
                if not match or match.group(1) not in KEYS:
                    continue
                key = match.group(1)
                if key in seen:
                    raise ValueError("env_key_ambiguous")
                seen.add(key)
                raw = match.group(2).strip()
                if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
                    raw = raw[1:-1]
                try:
                    parsed = urllib.parse.urlsplit(raw)
                    if parsed.scheme.lower() not in ("mysql", "mariadb", "mysql2"):
                        continue
                    name = urllib.parse.unquote(parsed.path.lstrip("/"))
                    if DB_ID.fullmatch(name):
                        found[key] = name
                except (ValueError, TypeError):
                    continue
    finally:
        os.close(fd)
    return {"env_file_state": "read_allowlisted_keys_only", "configured": found}


def db_inventory(data) -> list:
    if not isinstance(data, list):
        raise ValueError("mysql_inventory_shape_invalid")
    rows = []
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("mysql_inventory_row_invalid")
        name, size = item.get("database"), item.get("disk_usage")
        if isinstance(size, str) and size.isdigit():
            size = int(size)
        if (not isinstance(name, str) or not DB_ID.fullmatch(name)
                or type(size) is not int or size < 0):
            raise ValueError("mysql_inventory_row_invalid")
        rows.append((size, name))
    if not rows or len(rows) != len(data):
        raise ValueError("mysql_inventory_incomplete")
    rows.sort(reverse=True)
    return rows


def match_summary(configured: dict, inventory: list) -> dict:
    by_name = {name: (rank, size) for rank, (size, name) in enumerate(inventory, 1)}
    out = {}
    for key in KEYS:
        name = configured.get(key)
        if name is None:
            out[key] = {"configured": False, "matched": False}
        elif name not in by_name:
            out[key] = {"configured": True, "matched": False}
        else:
            rank, size = by_name[name]
            out[key] = {"configured": True, "matched": True,
                        "uapi_size_rank": rank, "uapi_size_bytes": size}
    return out


def main():
    if pwd.getpwuid(os.geteuid()).pw_name != ACCOUNT:
        raise ValueError("wrong_cpanel_account")
    docroot_data = uapi_json("DomainInfo", "domains_data", "format=list")
    root = domain_docroot(docroot_data)
    env_data = configured_db_names(root)
    inventory = db_inventory(uapi_json("Mysql", "list_databases"))
    result = {
        "schema": "mojprop.database_identity.readonly.v1",
        "domain": DOMAIN,
        "docroot_verified": True,
        "env_file_state": env_data["env_file_state"],
        "database_count": len(inventory),
        "largest_two_uapi_sizes_bytes": [row[0] for row in inventory[:2]],
        "configured_database_matches": match_summary(env_data["configured"], inventory),
        "database_names_emitted": False,
        "credentials_emitted": False,
        "mysql_connection_opened": False,
        "application_rows_read": False,
        "files_modified": False,
        "database_modified": False,
        "safe_to_delete": False,
        "release_permitted": False,
    }
    print("MOJPROP_DATABASE_IDENTITY_READONLY=" + json.dumps(result, sort_keys=True), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Emit only a stable error class; never include paths, URL or secret data.
        allowed = {
            "uapi_unavailable_or_oversized", "uapi_status_invalid",
            "domain_missing_or_ambiguous", "docroot_missing_or_ambiguous",
            "docroot_outside_owner_home", "owner_home_unsafe",
            "docroot_component_unsafe", "docroot_alias_unsafe", "env_file_unsafe",
            "mysql_inventory_shape_invalid", "mysql_inventory_row_invalid",
            "mysql_inventory_incomplete", "wrong_cpanel_account", "env_key_ambiguous",
        }
        code = exc.args[0] if isinstance(exc, ValueError) and exc.args and exc.args[0] in allowed else "validation_failed"
        print("MOJPROP_DATABASE_IDENTITY_READONLY_FAILED=" + code, flush=True)
        raise SystemExit(1)
