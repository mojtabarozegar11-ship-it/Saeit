#!/usr/bin/env python3
"""C146: compare exact MojProp docroot source files to the checked-out PR Git blobs.

Reads only a fixed allowlist of source files and emits 16-character Git-blob
fingerprint prefixes for drift triage. Never emits source text, settings values
or secrets. No database, customer data, writes, migrations, emails, payments
or restarts.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import shutil

OWNER = "zomorod2"
DOMAIN = "mojprop.top"
HOME = Path("/home/zomorod2")
MAX_UAPI_BYTES = 2_000_000
MAX_SOURCE_BYTES = 8_000_000
ALLOWED_PATHS = (
    "passenger_wsgi.py",
    "config/wsgi.py",
    "config/urls.py",
    "config/settings.py",
    "core/mojprop_views.py",
    "core/mojprop_accessible_intake.py",
    "core/mojprop_receipts.py",
    "core/management/commands/mojprop_sales_action_queue.py",
    "core/models.py",
)
SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def load_manifest(encoded):
    if type(encoded) is not str or len(encoded) > 16_384:
        raise ValueError("manifest_missing_or_oversized")
    try:
        raw = base64.b64decode(encoded, validate=True)
        value = json.loads(raw)
    except (ValueError, UnicodeError, json.JSONDecodeError):
        raise ValueError("manifest_invalid")
    if not isinstance(value, dict) or set(value) != set(ALLOWED_PATHS):
        raise ValueError("manifest_path_set_invalid")
    for path, digest in value.items():
        if (type(path) is not str or path not in ALLOWED_PATHS
                or type(digest) is not str or not SHA_RE.fullmatch(digest)):
            raise ValueError("manifest_entry_invalid")
    return value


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
        if isinstance(key, str) and key.lower() in
        ("documentroot", "document_root", "docroot")
        and type(item) is str and item.strip()
    ]
    roots = list(dict.fromkeys(roots))
    if len(roots) != 1:
        raise ValueError("docroot_missing_or_ambiguous")
    return roots[0]


def resolve_docroot(raw_path, *, home=HOME, owner_uid=None):
    if owner_uid is None:
        owner_uid = os.geteuid()
    if type(raw_path) is not str or not raw_path.startswith(str(home) + "/"):
        raise ValueError("docroot_outside_owner_home")
    candidate = Path(raw_path)
    if ".." in candidate.parts or not candidate.is_absolute():
        raise ValueError("docroot_path_invalid")
    try:
        home_real = home.resolve(strict=True)
        home_meta = home.lstat()
        if (stat.S_ISLNK(home_meta.st_mode) or not stat.S_ISDIR(home_meta.st_mode)
                or home_meta.st_uid != owner_uid or home_meta.st_mode & 0o022):
            raise ValueError("owner_home_unsafe")
        cursor = home
        for part in candidate.relative_to(home).parts:
            cursor = cursor / part
            meta = cursor.lstat()
            if (stat.S_ISLNK(meta.st_mode) or not stat.S_ISDIR(meta.st_mode)
                    or meta.st_uid != owner_uid or meta.st_mode & 0o022):
                raise ValueError("docroot_component_unsafe")
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(home_real)
        if resolved != candidate:
            raise ValueError("docroot_symlink_or_alias")
        return candidate
    except ValueError:
        raise
    except OSError:
        raise ValueError("docroot_unavailable")


def git_blob_sha(data):
    header = b"blob " + str(len(data)).encode("ascii") + b"\0"
    return hashlib.sha1(header + data).hexdigest()


def inspect_sources(docroot, manifest, *, owner_uid=None):
    if owner_uid is None:
        owner_uid = os.geteuid()
    result = {}
    fingerprints = {}
    for relative in ALLOWED_PATHS:
        expected = manifest[relative]
        candidate = docroot.joinpath(*relative.split("/"))
        try:
            # Verify every component beneath docroot; refuse symlinks and unsafe ownership/modes.
            cursor = docroot
            bad = False
            parts = relative.split("/")
            for index, part in enumerate(parts):
                cursor = cursor / part
                meta = cursor.lstat()
                final = index == len(parts) - 1
                if stat.S_ISLNK(meta.st_mode) or meta.st_uid != owner_uid or meta.st_mode & 0o022:
                    bad = True
                    break
                if final:
                    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                        bad = True
                        break
                    if meta.st_size > MAX_SOURCE_BYTES:
                        result[relative] = "unsafe"
                        bad = True
                        break
                elif not stat.S_ISDIR(meta.st_mode):
                    bad = True
                    break
            if bad:
                result.setdefault(relative, "unsafe")
                continue
            data = candidate.read_bytes()
            if len(data) > MAX_SOURCE_BYTES:
                result[relative] = "unsafe"
            else:
                observed = git_blob_sha(data)
                fingerprints[relative] = {
                    "observed_blob_prefix": observed[:16],
                    "expected_blob_prefix": expected[:16],
                }
                if observed == expected:
                    result[relative] = "matches_pr_head"
                else:
                    result[relative] = "drifted"
        except FileNotFoundError:
            result[relative] = "missing"
        except PermissionError:
            result[relative] = "unsafe"
        except OSError:
            result[relative] = "unavailable"
    counts = {
        "matches_pr_head": sum(v == "matches_pr_head" for v in result.values()),
        "drifted": sum(v == "drifted" for v in result.values()),
        "missing": sum(v == "missing" for v in result.values()),
        "unsafe": sum(v == "unsafe" for v in result.values()),
        "unavailable": sum(v == "unavailable" for v in result.values()),
    }
    return {"files": result, "counts": counts, "fingerprints": fingerprints}


def inspect(*, manifest=None, domain_payload=None, home=HOME, owner=OWNER):
    if pwd.getpwuid(os.geteuid()).pw_name != owner:
        raise ValueError("wrong_owner")
    if manifest is None:
        manifest = load_manifest(os.environ.get("MOJPROP_SOURCE_MANIFEST_B64"))
    else:
        # Unit tests pass an already validated dictionary.
        manifest = load_manifest(base64.b64encode(
            json.dumps(manifest, sort_keys=True).encode("utf-8")
        ).decode("ascii"))
    if domain_payload is None:
        executable = shutil.which("uapi") or (
            "/usr/local/cpanel/bin/uapi"
            if Path("/usr/local/cpanel/bin/uapi").is_file() else None
        )
        if not executable:
            raise ValueError("uapi_unavailable")
        call = subprocess.run(
            [executable, "--output=json", "DomainInfo", "domains_data", "format=list"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=25, check=False,
            env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                 "LANG": "C", "LC_ALL": "C"},
        )
        if call.returncode or len(call.stdout) > MAX_UAPI_BYTES:
            raise ValueError("uapi_failed_or_oversized")
        domain_payload = json.loads(call.stdout)
    docroot = resolve_docroot(target_docroot(domain_payload), home=home)
    source = inspect_sources(docroot, manifest)
    return {
        "schema": "mojprop.pr_head_source_parity.readonly.c146.v1",
        "domain": DOMAIN,
        "read_only": True,
        "docroot_state": "safe",
        "comparison_target": "exact_checked_out_pr_head_git_blobs",
        "source_identity": source["files"],
        "source_fingerprint_prefixes": source["fingerprints"],
        "counts": source["counts"],
        "customer_data_accessed": False,
        "database_accessed": False,
        "source_text_emitted": False,
        "filesystem_paths_emitted": False,
        "environment_values_emitted": False,
        "files_modified": False,
        "passenger_restarted": False,
        "email_sent": False,
        "payment_created": False,
        "release_permitted": False,
    }


if __name__ == "__main__":
    try:
        report = inspect()
        print("MOJPROP_C146_PR_HEAD_SOURCE_PARITY_READONLY=" +
              json.dumps(report, sort_keys=True, separators=(",", ":")))
    except ValueError as exc:
        allowed = {
            "wrong_owner", "manifest_missing_or_oversized", "manifest_invalid",
            "manifest_path_set_invalid", "manifest_entry_invalid", "invalid_uapi_payload",
            "uapi_not_success", "uapi_data_missing", "domain_missing_or_ambiguous",
            "docroot_missing_or_ambiguous", "docroot_outside_owner_home",
            "docroot_path_invalid", "owner_home_unsafe", "docroot_component_unsafe",
            "docroot_symlink_or_alias", "docroot_unavailable", "uapi_unavailable",
            "uapi_failed_or_oversized",
        }
        raw = exc.args[0] if exc.args and type(exc.args[0]) is str else ""
        code = raw if raw in allowed else "validation_failed"
        print("MOJPROP_C146_PR_HEAD_SOURCE_PARITY_READONLY=" +
              json.dumps({"schema": "mojprop.pr_head_source_parity.readonly.c146.v1",
                          "read_only": True, "error_code": code,
                          "customer_data_accessed": False, "database_accessed": False,
                          "files_modified": False, "passenger_restarted": False,
                          "email_sent": False, "payment_created": False,
                          "release_permitted": False},
                         sort_keys=True, separators=(",", ":")))
