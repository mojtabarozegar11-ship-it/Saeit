#!/usr/bin/env python3
"""Resolve exact MojProp Django root for read-only Signal preflights.

Emits only a verified project-root path. Reads cPanel UAPI and bounded
filesystem metadata; never imports Django, connects to a DB, or writes files.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import pwd
import shutil
import stat
import subprocess
import sys

DOMAIN = "mojprop.top"
OWNER = "zomorod2"
HOME = Path("/home/zomorod2")
MAX_UAPI_BYTES = 2_000_000
MAX_ROWS = 256
MAX_DEPTH = 8
REQUIRED_PATHS = (
    ("manage.py", "file"),
    ("config", "dir"),
    ("config/__init__.py", "file"),
    ("config/settings.py", "file"),
    ("core", "dir"),
    ("core/models.py", "file"),
    ("services", "dir"),
)


def select_docroot(payload):
    """Select one exact mojprop.top entry from nested cPanel UAPI data."""
    if not isinstance(payload, dict):
        raise ValueError("invalid_payload")
    result = payload.get("result")
    if not isinstance(result, dict) or result.get("status") not in (1, "1", True):
        raise ValueError("uapi_not_success")
    data = result.get("data")
    if not isinstance(data, (list, dict)):
        raise ValueError("uapi_data_missing")
    matches = []

    def walk(value, depth=0):
        if depth > MAX_DEPTH or len(matches) >= MAX_ROWS:
            return
        if isinstance(value, dict):
            domains = [
                item for key, item in value.items()
                if isinstance(key, str) and key.lower() in ("domain", "servername")
            ]
            if any(type(item) is str and item.strip().lower().rstrip(".") == DOMAIN
                   for item in domains):
                matches.append(value)
                return
            for key, item in value.items():
                if (isinstance(key, str) and key.strip().lower().rstrip(".") == DOMAIN
                        and isinstance(item, dict)):
                    matches.append(item)
                elif isinstance(item, (dict, list)):
                    walk(item, depth + 1)
        elif isinstance(value, list):
            for item in value[:MAX_ROWS]:
                walk(item, depth + 1)

    walk(data)
    if len(matches) != 1:
        raise ValueError("domain_missing_or_ambiguous")
    row = matches[0]
    roots = [
        item.strip() for key, item in row.items()
        if isinstance(key, str)
        and key.lower() in ("documentroot", "document_root", "docroot")
        and type(item) is str and item.strip()
    ]
    roots = list(dict.fromkeys(roots))
    if len(roots) != 1:
        raise ValueError("docroot_missing_or_ambiguous")
    return roots[0]


def validate_project_root(raw_path, *, home=HOME, owner_uid=None):
    """Require an owner-owned, non-symlink, non-group/world-writable project."""
    if type(raw_path) is not str or not raw_path.startswith(str(home) + "/"):
        raise ValueError("docroot_outside_owner_home")
    candidate = Path(raw_path)
    if not candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("docroot_path_invalid")
    try:
        resolved = candidate.resolve(strict=True)
        home_resolved = home.resolve(strict=True)
    except OSError as exc:
        raise ValueError("docroot_unavailable") from exc
    try:
        resolved.relative_to(home_resolved)
    except ValueError as exc:
        raise ValueError("docroot_symlink_or_scope_invalid") from exc
    if resolved != candidate or resolved == home_resolved:
        raise ValueError("docroot_symlink_or_scope_invalid")
    if owner_uid is None:
        owner_uid = os.geteuid()

    def check(path, expected):
        try:
            meta = path.lstat()
        except OSError as exc:
            raise ValueError("required_source_missing") from exc
        if stat.S_ISLNK(meta.st_mode):
            raise ValueError("required_source_symlink")
        if expected == "dir" and not stat.S_ISDIR(meta.st_mode):
            raise ValueError("required_directory_invalid")
        if expected == "file" and not stat.S_ISREG(meta.st_mode):
            raise ValueError("required_file_invalid")
        if meta.st_uid != owner_uid or meta.st_mode & 0o022:
            raise ValueError("required_source_owner_or_mode_invalid")

    check(resolved, "dir")
    for relative, expected in REQUIRED_PATHS:
        check(resolved / relative, expected)
    return str(resolved)


def main():
    try:
        if pwd.getpwuid(os.geteuid()).pw_name != OWNER:
            raise ValueError("wrong_owner")
        executable = shutil.which("uapi") or (
            "/usr/local/cpanel/bin/uapi"
            if Path("/usr/local/cpanel/bin/uapi").is_file()
            else None
        )
        if not executable:
            raise ValueError("uapi_unavailable")
        result = subprocess.run(
            [executable, "--output=json", "DomainInfo", "domains_data", "format=list"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=25,
            check=False,
            env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                 "LANG": "C", "LC_ALL": "C"},
        )
        if result.returncode != 0 or len(result.stdout) > MAX_UAPI_BYTES:
            raise ValueError("uapi_failed_or_oversized")
        verified = validate_project_root(select_docroot(json.loads(result.stdout)))
        sys.stdout.write(verified + "\n")
        return 0
    except ValueError as exc:
        reason = exc.args[0] if exc.args and isinstance(exc.args[0], str) else "validation_failed"
        allowed = {
            "wrong_owner", "uapi_unavailable", "uapi_failed_or_oversized",
            "invalid_payload", "uapi_not_success", "uapi_data_missing",
            "domain_missing_or_ambiguous", "docroot_missing_or_ambiguous",
            "docroot_outside_owner_home", "docroot_path_invalid", "docroot_unavailable",
            "docroot_symlink_or_scope_invalid", "required_source_missing",
            "required_source_symlink", "required_directory_invalid",
            "required_file_invalid", "required_source_owner_or_mode_invalid",
        }
        sys.stderr.write("MOJPROP_C142_RESOLUTION_FAILED=" +
                         (reason if reason in allowed else "validation_failed") + "\\n")
        return 2
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        sys.stderr.write("MOJPROP_C142_RESOLUTION_FAILED=runtime_probe_error\\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
