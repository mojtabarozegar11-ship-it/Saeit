#!/usr/bin/env python3
"""C144: read-only Apache/Passenger directive context audit for mojprop.top.

The exact cPanel document root is resolved from UAPI but never emitted.
No files are written, no Django code is imported, no DB/customer data is read,
and no Passenger command or restart is executed.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shlex
import shutil
import stat
import subprocess
import sys

OWNER = "zomorod2"
DOMAIN = "mojprop.top"
HOME = Path("/home/zomorod2")
MAX_UAPI_BYTES = 2_000_000
MAX_HTACCESS_BYTES = 65_536
MAX_DIRECTIVES = 24


def target_docroot(payload):
    if not isinstance(payload, dict):
        raise ValueError("invalid_uapi_payload")
    result = payload.get("result")
    if not isinstance(result, dict) or result.get("status") not in (1, "1", True):
        raise ValueError("uapi_not_success")
    data = result.get("data")
    if not isinstance(data, (dict, list)):
        raise ValueError("uapi_data_missing")
    matches = []

    def walk(value, depth=0):
        if depth > 8 or len(matches) >= 256:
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
            for item in value[:256]:
                walk(item, depth + 1)

    walk(data)
    if len(matches) != 1:
        raise ValueError("domain_missing_or_ambiguous")
    roots = [
        item.strip() for key, item in matches[0].items()
        if isinstance(key, str)
        and key.lower() in ("documentroot", "document_root", "docroot")
        and type(item) is str and item.strip()
    ]
    roots = list(dict.fromkeys(roots))
    if len(roots) != 1:
        raise ValueError("docroot_missing_or_ambiguous")
    return roots[0]


def safe_owned_directory(raw_path, *, home=HOME, owner_uid=None):
    if owner_uid is None:
        owner_uid = os.geteuid()
    if type(raw_path) is not str:
        return None
    candidate = Path(raw_path)
    if not candidate.is_absolute() or ".." in candidate.parts:
        return None
    try:
        home_real = home.resolve(strict=True)
        home_meta = home.lstat()
        if (stat.S_ISLNK(home_meta.st_mode) or not stat.S_ISDIR(home_meta.st_mode)
                or home_meta.st_uid != owner_uid or home_meta.st_mode & 0o022):
            return None
        if candidate == home or home not in candidate.parents:
            return None
        cursor = home
        for part in candidate.relative_to(home).parts:
            cursor = cursor / part
            meta = cursor.lstat()
            if (stat.S_ISLNK(meta.st_mode) or not stat.S_ISDIR(meta.st_mode)
                    or meta.st_uid != owner_uid or meta.st_mode & 0o022):
                return None
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(home_real)
        if resolved != candidate:
            return None
        return candidate
    except (OSError, ValueError):
        return None


def classify_root(raw_value, *, docroot, home=HOME, owner_uid=None):
    candidate = safe_owned_directory(raw_value, home=home, owner_uid=owner_uid)
    if candidate is None:
        return "unsafe_or_outside_home"
    if candidate == docroot:
        return "same_as_docroot"
    if candidate == home / "Saeit-staging":
        return "staging_repository_root"
    if candidate == home / "Saeit":
        return "main_repository_root"
    if docroot in candidate.parents:
        return "child_of_docroot"
    return "separate_home_application"


def python_summary(raw_value, *, home=HOME, root_values=()):
    configured = re.search(
        r"/virtualenv/([^/]+)/([0-9]+\.[0-9]+)/bin/python(?:[0-9.]*)?$",
        raw_value,
    )
    if configured:
        project = configured.group(1)
        project_class = (
            "staging_repository" if project == "Saeit-staging"
            else "main_repository" if project == "Saeit"
            else "other_virtualenv"
        )
        version = configured.group(2)
        path_class = "account_virtualenv"
    else:
        project_class = "unknown"
        version = None
        path_class = "other_interpreter"
    candidate = Path(raw_value)
    try:
        meta = candidate.lstat()
        exists = stat.S_ISREG(meta.st_mode) or stat.S_ISLNK(meta.st_mode)
        is_symlink = stat.S_ISLNK(meta.st_mode)
        executable = os.access(candidate, os.X_OK)
    except OSError:
        exists = is_symlink = executable = False
    try:
        resolved = candidate.resolve(strict=True)
        if resolved == home or home in resolved.parents:
            scope = "account_home"
        elif str(resolved).startswith("/opt/alt/"):
            scope = "alt_python"
        elif str(resolved).startswith("/opt/cpanel/"):
            scope = "cpanel_python"
        elif str(resolved).startswith("/usr/"):
            scope = "system"
        else:
            scope = "other"
    except OSError:
        scope = "unresolved"
    return {
        "path_class": path_class,
        "project_class": project_class,
        "configured_version": version,
        "exists": exists,
        "is_symlink": is_symlink,
        "executable": executable,
        "resolved_scope": scope,
    }


def _safe_argument(argument):
    return bool(re.fullmatch(r"[A-Za-z0-9_.:+-]{1,96}", argument))


def summarize_htaccess(source, *, docroot, home=HOME, owner_uid=None):
    if type(source) is not str or len(source.encode("utf-8")) > MAX_HTACCESS_BYTES:
        raise ValueError("htaccess_invalid_or_too_large")
    stack = []
    directives = []
    malformed_closes = 0
    for line_number, raw_line in enumerate(source.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        close = re.match(r"^</\s*([A-Za-z][A-Za-z0-9_-]*)\s*>$", line)
        if close:
            tag = close.group(1).lower()
            indexes = [i for i, entry in enumerate(stack) if entry["tag"] == tag]
            if not indexes:
                malformed_closes += 1
            else:
                del stack[indexes[-1]:]
            continue
        opening = re.match(r"^<\s*([A-Za-z][A-Za-z0-9_-]*)(?:\s+[^>]*)?>$", line)
        if opening:
            stack.append({"tag": opening.group(1).lower(), "line": line_number})
            continue
        directive = re.match(
            r"^(PassengerAppRoot|PassengerPython|PassengerStartupFile)\s+(.+?)\s*$",
            line, re.IGNORECASE,
        )
        if not directive:
            continue
        if len(directives) >= MAX_DIRECTIVES:
            raise ValueError("directive_limit_exceeded")
        kind = directive.group(1).lower()
        value_text = re.split(r"\s+#", directive.group(2), maxsplit=1)[0].strip()
        try:
            args = shlex.split(value_text, posix=True)
        except ValueError:
            args = []
        value = args[0] if len(args) == 1 else ""
        if not value:
            value_id = "invalid"
        else:
            value_id = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
        context = [f'{entry["tag"]}@{entry["line"]}' for entry in stack]
        context_id = hashlib.sha256("|".join(context).encode("utf-8")).hexdigest()[:12]
        row = {
            "kind": kind,
            "line": line_number,
            "value_id": value_id,
            "context": context,
            "context_id": context_id,
        }
        if kind == "passengerapproot":
            row["path_class"] = classify_root(
                value, docroot=docroot, home=home, owner_uid=owner_uid
            ) if value else "invalid"
        elif kind == "passengerpython":
            row.update(python_summary(value, home=home) if value else {
                "path_class": "invalid", "project_class": "unknown",
                "configured_version": None, "exists": False,
                "is_symlink": False, "executable": False,
                "resolved_scope": "unresolved",
            })
        else:
            row["startup_file_class"] = (
                "passenger_wsgi" if Path(value).name == "passenger_wsgi.py"
                else "other_or_invalid"
            ) if value else "invalid"
        directives.append(row)
    unclosed = len(stack)
    roots = [r for r in directives if r["kind"] == "passengerapproot"]
    pythons = [r for r in directives if r["kind"] == "passengerpython"]
    startups = [r for r in directives if r["kind"] == "passengerstartupfile"]

    def distinct(field, rows):
        return len({row[field] for row in rows})

    return {
        "schema": "mojprop.passenger_context.readonly.c144.v1",
        "read_only": True,
        "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "block_structure_valid": malformed_closes == 0 and unclosed == 0,
        "malformed_closing_block_count": malformed_closes,
        "unclosed_block_count": unclosed,
        "passenger_app_root": {
            "count": len(roots), "unique_value_count": distinct("value_id", roots),
            "unique_context_count": distinct("context_id", roots),
            "all_in_same_context": bool(roots) and distinct("context_id", roots) == 1,
        },
        "passenger_python": {
            "count": len(pythons), "unique_value_count": distinct("value_id", pythons),
            "unique_context_count": distinct("context_id", pythons),
            "all_in_same_context": bool(pythons) and distinct("context_id", pythons) == 1,
        },
        "passenger_startup_file": {
            "count": len(startups), "unique_context_count": distinct("context_id", startups),
        },
        "directives": directives,
        "customer_data_accessed": False,
        "database_accessed": False,
        "files_modified": False,
        "passenger_restarted": False,
        "email_sent": False,
        "payment_created": False,
        "release_permitted": False,
    }


def inspect(*, domain_payload=None, htaccess_text=None, home=HOME, owner=OWNER):
    if pwd.getpwuid(os.geteuid()).pw_name != owner:
        raise ValueError("wrong_owner")
    if domain_payload is None:
        executable = shutil.which("uapi") or (
            "/usr/local/cpanel/bin/uapi"
            if Path("/usr/local/cpanel/bin/uapi").is_file() else None
        )
        if not executable:
            raise ValueError("uapi_unavailable")
        result = subprocess.run(
            [executable, "--output=json", "DomainInfo", "domains_data", "format=list"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=25, check=False,
            env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                 "LANG": "C", "LC_ALL": "C"},
        )
        if result.returncode or len(result.stdout) > MAX_UAPI_BYTES:
            raise ValueError("uapi_failed_or_oversized")
        domain_payload = json.loads(result.stdout)
    raw_root = target_docroot(domain_payload)
    docroot = safe_owned_directory(raw_root, home=home)
    if docroot is None:
        raise ValueError("docroot_not_safe")
    htaccess = docroot / ".htaccess"
    meta = htaccess.lstat()
    if (stat.S_ISLNK(meta.st_mode) or not stat.S_ISREG(meta.st_mode)
            or meta.st_uid != os.geteuid() or meta.st_mode & 0o022
            or meta.st_nlink != 1 or meta.st_size > MAX_HTACCESS_BYTES):
        raise ValueError("htaccess_not_safe")
    if htaccess_text is None:
        htaccess_text = htaccess.read_text(encoding="utf-8")
    return summarize_htaccess(
        htaccess_text, docroot=docroot, home=home, owner_uid=os.geteuid()
    )


if __name__ == "__main__":
    try:
        report = inspect()
        print("MOJPROP_C144_PASSENGER_CONTEXT_READONLY=" +
              json.dumps(report, sort_keys=True, separators=(",", ":")))
    except ValueError as exc:
        allowed_codes = {
            "wrong_owner", "invalid_uapi_payload", "uapi_not_success",
            "uapi_data_missing", "domain_missing_or_ambiguous",
            "docroot_missing_or_ambiguous", "docroot_not_safe",
            "htaccess_not_safe", "htaccess_invalid_or_too_large",
            "directive_limit_exceeded",
        }
        raw_code = exc.args[0] if exc.args and type(exc.args[0]) is str else ""
        error_code = raw_code if raw_code in allowed_codes else "value_error"
        print("MOJPROP_C144_PASSENGER_CONTEXT_READONLY=" +
              json.dumps({
                  "schema": "mojprop.passenger_context.readonly.c144.v1",
                  "read_only": True, "error_class": "ValueError",
                  "error_code": error_code,
                  "customer_data_accessed": False, "database_accessed": False,
                  "files_modified": False, "passenger_restarted": False,
                  "email_sent": False, "payment_created": False,
                  "release_permitted": False,
              }, sort_keys=True, separators=(",", ":")))
    except Exception as exc:
        print("MOJPROP_C144_PASSENGER_CONTEXT_READONLY=" +
              json.dumps({
                  "schema": "mojprop.passenger_context.readonly.c144.v1",
                  "read_only": True, "error_class": type(exc).__name__,
                  "error_code": "unexpected_error",
                  "customer_data_accessed": False, "database_accessed": False,
                  "files_modified": False, "passenger_restarted": False,
                  "email_sent": False, "payment_created": False,
                  "release_permitted": False,
              }, sort_keys=True, separators=(",", ":")))
