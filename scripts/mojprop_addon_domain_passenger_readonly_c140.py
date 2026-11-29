#!/usr/bin/env python3
"""Read-only cPanel document-root discovery and Passenger wiring inspection.

This diagnostic does not guess document roots, mutate files, restart Passenger,
import Django, read databases/customer records, or authorize a release.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import stat
import subprocess
import time

HOME = Path("/home/zomorod2")
DOMAIN = "mojprop.top"
UAPI_DOMAIN_MODULE = "DomainInfo"
UAPI_DOMAIN_FUNCTION = "domains_data"
MAX_UAPI_BYTES = 2_000_000
MAX_SOURCE_BYTES = 65_536
MAX_STATUS_BYTES = 1_000_000


def _uapi_domain_info_payload():
    """Read cPanel domain/document-root inventory through UAPI.

    Runs as the already-verified cPanel account user and follows the
    repository's existing read-only DomainInfo::domains_data pattern.
    """
    executable = shutil.which("uapi") or (
        "/usr/local/cpanel/bin/uapi"
        if Path("/usr/local/cpanel/bin/uapi").is_file()
        else None
    )
    if not executable:
        return {"_c140_status": "uapi_binary_missing"}
    try:
        result = subprocess.run(
            [executable, "--output=json", UAPI_DOMAIN_MODULE, UAPI_DOMAIN_FUNCTION, "format=list"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=25,
            check=False,
            env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                 "LANG": "C", "LC_ALL": "C"},
        )
        if len(result.stdout) > MAX_UAPI_BYTES:
            return {"_c140_status": "uapi_output_too_large"}
        if result.returncode != 0:
            return {"_c140_status": "uapi_command_failed"}
        try:
            value = json.loads(result.stdout)
        except (ValueError, UnicodeDecodeError):
            return {"_c140_status": "uapi_invalid_json"}
        return value if isinstance(value, dict) else {"_c140_status": "uapi_invalid_response"}
    except subprocess.TimeoutExpired:
        return {"_c140_status": "uapi_timeout"}
    except OSError:
        return {"_c140_status": "uapi_execution_error"}


def _target_docroot(payload):
    """Return only mojprop.top's exact docroot; never return other domain rows."""
    if not isinstance(payload, dict):
        return "uapi_invalid_response", None
    probe_status = payload.get("_c140_status")
    if isinstance(probe_status, str):
        return probe_status, None
    result = payload.get("result")
    if not isinstance(result, dict) or result.get("status") not in (1, "1", True):
        return "uapi_invalid_response", None
    data = result.get("data")
    if not isinstance(data, (list, dict)):
        return "uapi_invalid_response", None

    matches = []

    def walk(item, depth=0):
        if depth > 8 or len(matches) >= 256:
            return
        if isinstance(item, dict):
            domain_values = [
                value for key, value in item.items()
                if isinstance(key, str) and key.lower() in ("domain", "servername")
            ]
            matching_record = any(
                type(value) is str and value.strip().lower().rstrip(".") == DOMAIN
                for value in domain_values
            )
            if matching_record:
                matches.append(item)
                return
            for key, value in item.items():
                if (isinstance(key, str)
                        and key.strip().lower().rstrip(".") == DOMAIN
                        and isinstance(value, (dict, list))):
                    if isinstance(value, dict):
                        matches.append(value)
                    else:
                        walk(value, depth + 1)
                elif isinstance(value, (dict, list)):
                    walk(value, depth + 1)
        elif isinstance(item, list):
            for value in item[:256]:
                walk(value, depth + 1)

    walk(data)
    if not matches:
        return "not_found", None
    if len(matches) != 1:
        return "ambiguous", None
    row = matches[0]
    roots = [
        value.strip() for key, value in row.items()
        if isinstance(key, str)
        and key.lower() in ("documentroot", "document_root", "docroot")
        and type(value) is str and value.strip()
    ]
    if not roots:
        return "missing_docroot_field", None
    unique_roots = list(dict.fromkeys(roots))
    if len(unique_roots) != 1:
        return "ambiguous", None
    return "found", unique_roots[0]


def _safe_owned_directory(path, home=HOME):
    """No symlinks, no traversal, fixed home boundary, owner-controlled directories."""
    try:
        if not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts:
            return "unsafe"
        home_info = home.lstat()
        if (not stat.S_ISDIR(home_info.st_mode) or home_info.st_uid != os.geteuid()
                or home.is_symlink() or home_info.st_mode & 0o022):
            return "unsafe"
        if path == home or home not in path.parents:
            return "outside_home"
        cursor = home
        for part in path.relative_to(home).parts:
            cursor = cursor / part
            info = cursor.lstat()
            if (stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode)
                    or info.st_uid != os.geteuid() or info.st_mode & 0o022):
                return "unsafe"
        return "safe"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unavailable"


def _safe_file(path, max_bytes=MAX_SOURCE_BYTES, root=None):
    try:
        if root is not None:
            if path == root or root not in path.parents:
                return "unsafe", None
            cursor = path.parent
            while cursor != root:
                if cursor == cursor.parent or root not in cursor.parents:
                    return "unsafe", None
                parent_info = cursor.lstat()
                if (not stat.S_ISDIR(parent_info.st_mode)
                        or parent_info.st_uid != os.geteuid()
                        or parent_info.st_mode & 0o022):
                    return "unsafe", None
                cursor = cursor.parent
        info = path.lstat()
        if (stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid() or info.st_mode & 0o022
                or info.st_nlink != 1 or info.st_size > max_bytes):
            return "unsafe", None
        return "present", path.read_bytes()
    except FileNotFoundError:
        return "missing", None
    except OSError:
        return "unavailable", None


def _directive_values(values):
    normalized = []
    for value in values:
        item = value.strip().strip('"').strip("'").rstrip("/")
        if item and item not in normalized:
            normalized.append(item)
    return normalized


def _passenger_directives(htaccess):
    empty = {
        "app_root_state": "unavailable",
        "app_root_directive_count": 0,
        "app_root_unique_value_count": 0,
        "app_root_all_same": False,
        "python_directive_count": 0,
        "python_unique_value_count": 0,
        "python_all_same": False,
        "python_311": False,
        "python_expected_venv": False,
        "startup_file_count": 0,
        "startup_file_unique_value_count": 0,
        "startup_file_all_same": False,
        "startup_file_is_wsgi": False,
        "rewrite_rule_count": 0,
    }
    if not isinstance(htaccess, str) or len(htaccess) > MAX_SOURCE_BYTES:
        return empty, None
    roots_raw = re.findall(r"(?im)^\s*PassengerAppRoot\s+([^\r\n#]+)", htaccess)
    pythons_raw = re.findall(r"(?im)^\s*PassengerPython\s+([^\r\n#]+)", htaccess)
    startup_raw = re.findall(r"(?im)^\s*PassengerStartupFile\s+([^\r\n#]+)", htaccess)
    roots = _directive_values(roots_raw)
    pythons = _directive_values(pythons_raw)
    startup = _directive_values(startup_raw)
    root = roots[0] if len(roots) == 1 else None
    return {
        "app_root_state": "one_declared" if len(roots) == 1 else
                          "missing" if not roots_raw else "ambiguous",
        "app_root_directive_count": min(8, len(roots_raw)),
        "app_root_unique_value_count": min(8, len(roots)),
        "app_root_all_same": bool(roots_raw) and len(roots) == 1,
        "python_directive_count": min(8, len(pythons_raw)),
        "python_unique_value_count": min(8, len(pythons)),
        "python_all_same": bool(pythons_raw) and len(pythons) == 1,
        "python_311": bool(pythons) and all("/3.11/" in value for value in pythons),
        "python_expected_venv": bool(pythons) and all(
            "/virtualenv/Saeit-staging/3.11/" in value for value in pythons
        ),
        "startup_file_count": min(8, len(startup_raw)),
        "startup_file_unique_value_count": min(8, len(startup)),
        "startup_file_all_same": bool(startup_raw) and len(startup) == 1,
        "startup_file_is_wsgi": bool(startup_raw) and len(startup) == 1
                                 and Path(startup[0]).name == "passenger_wsgi.py",
        "rewrite_rule_count": min(32, len(re.findall(
            r"(?im)^\s*RewriteRule\b", htaccess
        ))),
    }, root



def _venv_config_summary(interpreter, *, configured_version, project, home=HOME,
                         app_root_values=()):
    """Inspect the fixed pyvenv.cfg beside one configured interpreter, redacted."""
    result = {
        "state": "unavailable",
        "configured_version_matches": False,
        "runtime_version": None,
        "base_python_home_class": "unknown",
        "base_python_version": None,
        "version_key": None,
        "include_system_site_packages": None,
        "config_keys": [],
        "app_root_candidate_labels": [],
        "config_sha256": None,
    }
    candidate = Path(interpreter)
    if not candidate.is_absolute() or home not in candidate.parents:
        result["state"] = "out_of_scope"
        return result
    config = candidate.parent.parent / "pyvenv.cfg"
    state, raw = _safe_file(config, max_bytes=4096, root=home)
    result["state"] = state
    if state != "present" or raw is None:
        return result
    try:
        source = raw.decode("utf-8")
    except UnicodeDecodeError:
        result["state"] = "invalid_encoding"
        return result
    values = {}
    for line in source.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().lower()
        if key in ("version", "version_info", "version-info", "python-version", "home", "include-system-site-packages"):
            values[key] = value.strip()
    result["config_keys"] = sorted(values.keys())
    for key in ("version", "version_info", "version-info", "python-version"):
        version_match = re.search(
            r"(?<![0-9])([0-9]+\.[0-9]+)(?:\.[0-9]+)?",
            values.get(key, ""),
        )
        if version_match:
            result["runtime_version"] = version_match.group(1)
            result["version_key"] = key
            break
    base = values.get("home", "").rstrip("/").lower()
    base_version = re.search(r"python(?:3[._-]?)([0-9]{2})(?:/|$)", base)
    if base_version:
        result["base_python_version"] = "3." + base_version.group(1)
    if "/opt/alt/" in base:
        result["base_python_home_class"] = "alt_python"
    elif "/opt/cpanel/ea-python" in base:
        result["base_python_home_class"] = "cpanel_ea_python"
    elif base.startswith(("/usr/", "/usr")):
        result["base_python_home_class"] = "system"
    elif base:
        result["base_python_home_class"] = "other"
    observed_version = result["runtime_version"] or result["base_python_version"]
    result["configured_version_matches"] = (
        configured_version is not None and observed_version == configured_version
    )
    flag = values.get("include-system-site-packages", "").lower()
    if flag in ("true", "false"):
        result["include_system_site_packages"] = (flag == "true")
    result["config_sha256"] = hashlib.sha256(raw).hexdigest()[:16]
    labels = []
    for index, root_value in enumerate(app_root_values[:8], start=1):
        try:
            if Path(root_value).name == project:
                labels.append("candidate_" + str(index))
        except (TypeError, ValueError):
            continue
    result["app_root_candidate_labels"] = labels
    return result


def _python_directive_summaries(htaccess, home=HOME):
    """Classify each configured interpreter and its venv without emitting paths."""
    if not isinstance(htaccess, str) or len(htaccess) > MAX_SOURCE_BYTES:
        return []
    rows = []
    pattern = r"(?im)^\s*PassengerPython\s+([^\r\n#]+)"
    root_values = _directive_values(re.findall(
        r"(?im)^\s*PassengerAppRoot\s+([^\r\n#]+)", htaccess
    ))
    for line_number, line in enumerate(htaccess.splitlines(), start=1):
        match = re.match(pattern, line)
        if not match:
            continue
        values = _directive_values([match.group(1)])
        if not values:
            continue
        value = values[0]
        configured = re.search(
            r"/virtualenv/([^/]+)/([0-9]+\.[0-9]+)/bin/python(?:[0-9.]*)?$",
            value,
        )
        if configured:
            project = configured.group(1)
            project_class = (
                "staging_repository" if project == "Saeit-staging"
                else "main_repository" if project == "Saeit"
                else "other_virtualenv"
            )
            path_class = "account_virtualenv"
            configured_version = configured.group(2)
            venv = _venv_config_summary(
                value, configured_version=configured_version, project=project,
                home=home, app_root_values=root_values,
            )
        elif value.startswith(("/usr/bin/python", "/usr/local/bin/python")):
            project_class = "system"
            path_class = "system_interpreter"
            configured_version = None
            venv = {
                "state": "not_applicable", "configured_version_matches": False,
                "runtime_version": None, "base_python_home_class": "system",
                "base_python_version": None, "version_key": None,
                "include_system_site_packages": None, "config_keys": [],
                "app_root_candidate_labels": [], "config_sha256": None,
            }
        else:
            project_class = "unknown"
            path_class = "other_interpreter"
            configured_version = None
            venv = {
                "state": "not_classified", "configured_version_matches": False,
                "runtime_version": None, "base_python_home_class": "unknown",
                "include_system_site_packages": None, "app_root_candidate_labels": [],
                "config_sha256": None,
            }
        candidate = Path(value)
        try:
            info = candidate.lstat()
            exists = True
            is_symlink = stat.S_ISLNK(info.st_mode)
            executable = os.access(candidate, os.X_OK)
        except OSError:
            exists = False
            is_symlink = False
            executable = False
        try:
            resolved = candidate.resolve(strict=True)
            if resolved == home or home in resolved.parents:
                resolved_scope = "account_home"
            elif str(resolved).startswith("/opt/alt/"):
                resolved_scope = "alt_python"
            elif str(resolved).startswith("/opt/cpanel/"):
                resolved_scope = "cpanel_python"
            elif str(resolved).startswith("/usr/"):
                resolved_scope = "system"
            else:
                resolved_scope = "other"
        except OSError:
            resolved_scope = "unresolved"
        rows.append({
            "line": line_number,
            "id": hashlib.sha256(value.encode("utf-8")).hexdigest()[:12],
            "path_class": path_class,
            "project_class": project_class,
            "configured_venv_version": configured_version,
            "exists": exists,
            "is_symlink": is_symlink,
            "executable": executable,
            "resolved_scope": resolved_scope,
            "venv": venv,
        })
    return rows[:8]

def _app_root_candidate_summaries(htaccess, docroot, home=HOME):
    """Classify every distinct PassengerAppRoot without disclosing filesystem paths."""
    if not isinstance(htaccess, str) or len(htaccess) > MAX_SOURCE_BYTES:
        return {"candidate_count": 0, "candidates": [], "truncated": False}
    raw = re.findall(r"(?im)^\s*PassengerAppRoot\s+([^\r\n#]+)", htaccess)
    values = _directive_values(raw)
    candidates = []
    checks = {
        "manage_py": "manage.py",
        "passenger_wsgi": "passenger_wsgi.py",
        "config_wsgi": "config/wsgi.py",
        "settings_py": "config/settings.py",
        "mojprop_views": "core/mojprop_views.py",
        "accessible_intake": "core/mojprop_accessible_intake.py",
        "receipts": "core/mojprop_receipts.py",
        "sales_action_queue": "core/management/commands/mojprop_sales_action_queue.py",
        "signal_subscriptions": "mpw_commerce/signal_subscriptions.py",
    }
    for index, value in enumerate(values[:8], start=1):
        directive_lines = []
        for line_number, line in enumerate(htaccess.splitlines(), start=1):
            match = re.match(r"(?i)^\s*PassengerAppRoot\s+([^\r\n#]+)", line)
            if match and _directive_values([match.group(1)]) == [value]:
                directive_lines.append(line_number)
        row = {
            "label": "candidate_" + str(index),
            "id": hashlib.sha256(value.encode("utf-8")).hexdigest()[:12],
            "directive_lines": directive_lines[:8],
            "directory_state": "unsafe",
            "path_class": "unknown",
            "files": {key: "not_checked" for key in checks},
            "django_layout_ready": False,
            "intake_runtime_ready": False,
            "signal_subscription_module_present": False,
        }
        if not value.startswith("/"):
            candidates.append(row)
            continue
        candidate = Path(value)
        state = _safe_owned_directory(candidate, home=home)
        row["directory_state"] = state
        if state == "safe":
            if candidate == docroot:
                row["path_class"] = "same_as_docroot"
            elif candidate == home / "Saeit-staging":
                row["path_class"] = "staging_repository_root"
            elif candidate == home / "Saeit":
                row["path_class"] = "main_repository_root"
            elif docroot in candidate.parents:
                row["path_class"] = "child_of_docroot"
            else:
                row["path_class"] = "separate_home_application"
            states = {
                key: _safe_file(candidate / relative, root=candidate)[0]
                for key, relative in checks.items()
            }
            row["files"] = states
            row["django_layout_ready"] = all(
                states[key] == "present"
                for key in ("manage_py", "passenger_wsgi", "config_wsgi", "settings_py")
            )
            row["intake_runtime_ready"] = all(
                states[key] == "present"
                for key in ("mojprop_views", "accessible_intake", "receipts", "sales_action_queue")
            )
            row["signal_subscription_module_present"] = (
                states["signal_subscriptions"] == "present"
            )
        candidates.append(row)
    return {
        "candidate_count": min(8, len(values)),
        "candidates": candidates,
        "truncated": len(values) > 8,
    }


def _uapi_passenger_apps_payload():
    executable = shutil.which("uapi") or (
        "/usr/local/cpanel/bin/uapi"
        if Path("/usr/local/cpanel/bin/uapi").is_file()
        else None
    )
    if not executable:
        return None
    try:
        result = subprocess.run(
            [executable, "--output=json", "PassengerApps", "list_applications"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=20, check=False,
            env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                 "LANG": "C", "LC_ALL": "C"},
        )
        if result.returncode != 0 or len(result.stdout) > MAX_UAPI_BYTES:
            return None
        value = json.loads(result.stdout)
        return value if isinstance(value, dict) else None
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError):
        return None



def _uapi_quota_info_payload():
    """Read aggregate cPanel account quota; never change limits or account state."""
    executable = shutil.which("uapi") or (
        "/usr/local/cpanel/bin/uapi"
        if Path("/usr/local/cpanel/bin/uapi").is_file()
        else None
    )
    if not executable:
        return {"_c140_status": "uapi_binary_missing"}
    try:
        result = subprocess.run(
            [executable, "--output=json", "Quota", "get_quota_info"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=20, check=False,
            env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                 "LANG": "C", "LC_ALL": "C"},
        )
        if result.returncode != 0:
            return {"_c140_status": "uapi_command_failed"}
        if len(result.stdout) > 65_536:
            return {"_c140_status": "uapi_output_too_large"}
        try:
            value = json.loads(result.stdout)
        except (ValueError, UnicodeDecodeError):
            return {"_c140_status": "uapi_invalid_json"}
        return value if isinstance(value, dict) else {"_c140_status": "uapi_invalid_response"}
    except subprocess.TimeoutExpired:
        return {"_c140_status": "uapi_timeout"}
    except OSError:
        return {"_c140_status": "uapi_execution_error"}


def _uapi_statsbar_payload():
    """Read only cPanel's aggregate filesystem/MySQL statistics through UAPI."""
    executable = shutil.which("uapi") or (
        "/usr/local/cpanel/bin/uapi"
        if Path("/usr/local/cpanel/bin/uapi").is_file()
        else None
    )
    if not executable:
        return {"_c140_status": "uapi_binary_missing"}
    try:
        result = subprocess.run(
            [executable, "--output=json", "StatsBar", "get_stats",
             "display=disk_usage|mysqldiskusage|cachedmysqldiskusage"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=30, check=False,
            env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                 "LANG": "C", "LC_ALL": "C"},
        )
        if result.returncode != 0:
            return {"_c140_status": "uapi_command_failed"}
        if len(result.stdout) > 65_536:
            return {"_c140_status": "uapi_output_too_large"}
        try:
            value = json.loads(result.stdout)
        except (ValueError, UnicodeDecodeError):
            return {"_c140_status": "uapi_invalid_json"}
        return value if isinstance(value, dict) else {"_c140_status": "uapi_invalid_response"}
    except subprocess.TimeoutExpired:
        return {"_c140_status": "uapi_timeout"}
    except OSError:
        return {"_c140_status": "uapi_execution_error"}


def _numeric_text(value):
    """Return a canonical nonnegative decimal string, or None for ambiguity."""
    from decimal import Decimal, InvalidOperation
    if type(value) not in (int, float, str):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or number < 0:
        return None
    return format(number.normalize(), "f")


def _quota_flag(value):
    """Accept only exact numeric 0/1 values from UAPI."""
    if type(value) is int and value in (0, 1):
        return value == 1
    if type(value) is str and value in ("0", "1"):
        return value == "1"
    return None


def _account_quota_summary(payload):
    """Return only allowlisted account quota fields; no usernames or database names."""
    result = {
        "source": "Quota.get_quota_info",
        "status": "not_provided" if payload is None else "unavailable",
        "megabyte_limit": None,
        "megabytes_used": None,
        "megabytes_remain": None,
        "inode_limit": None,
        "inodes_used": None,
        "inodes_remain": None,
        "under_quota_overall": None,
        "under_megabyte_limit": None,
        "under_inode_limit": None,
        "finite_quota_verified": False,
        "quota_status_verified": False,
    }
    if type(payload) is not dict:
        return result
    probe_status = payload.get("_c140_status")
    if type(probe_status) is str:
        result["status"] = probe_status
        return result
    api_result = payload.get("result")
    if type(api_result) is not dict or api_result.get("status") not in (1, "1", True):
        result["status"] = "uapi_status_unverified"
        return result
    data = api_result.get("data")
    if type(data) is not dict:
        result["status"] = "uapi_data_unavailable"
        return result
    for key in (
        "megabyte_limit", "megabytes_used", "megabytes_remain",
        "inode_limit", "inodes_used", "inodes_remain",
    ):
        result[key] = _numeric_text(data.get(key))
    for key in (
        "under_quota_overall", "under_megabyte_limit", "under_inode_limit",
    ):
        result[key] = _quota_flag(data.get(key))
    numeric_complete = all(result[key] is not None for key in (
        "megabyte_limit", "megabytes_used", "megabytes_remain",
    ))
    finite = False
    if numeric_complete:
        try:
            from decimal import Decimal
            finite = Decimal(result["megabyte_limit"]) > 0
        except Exception:
            finite = False
    flags_complete = all(result[key] is not None for key in (
        "under_quota_overall", "under_megabyte_limit", "under_inode_limit",
    ))
    result["finite_quota_verified"] = finite
    result["quota_status_verified"] = flags_complete and all(
        result[key] is True for key in (
            "under_quota_overall", "under_megabyte_limit", "under_inode_limit",
        )
    )
    result["status"] = (
        "verified_finite_quota" if finite and flags_complete
        else "unlimited_or_disabled_quota" if numeric_complete and not finite
        else "partial_or_unverified_quota"
    )
    return result


def _account_disk_usage_summary(payload):
    """Return only allowlisted aggregate cPanel disk/MySQL usage statistics."""
    result = {
        "source": "StatsBar.get_stats",
        "status": "not_provided" if payload is None else "unavailable",
        "items": {},
        "cached_statistics_are_labeled_separately": True,
    }
    if type(payload) is not dict:
        return result
    probe_status = payload.get("_c140_status")
    if type(probe_status) is str:
        result["status"] = probe_status
        return result
    api_result = payload.get("result")
    if type(api_result) is not dict or api_result.get("status") not in (1, "1", True):
        result["status"] = "uapi_status_unverified"
        return result
    rows = api_result.get("data")
    if type(rows) is not list or len(rows) > 100:
        result["status"] = "uapi_data_unavailable"
        return result
    allowed = {"disk_usage", "mysqldiskusage", "cachedmysqldiskusage"}
    allowed_units = {"b", "bytes", "kb", "mb", "gb", "tb"}
    for row in rows:
        if type(row) is not dict or row.get("id") not in allowed:
            continue
        key = row["id"]
        usage = None
        for candidate in ("usage", "count", "_count"):
            usage = _numeric_text(row.get(candidate))
            if usage is not None:
                break
        maximum = None
        for candidate in ("maximum", "max", "_max"):
            maximum = _numeric_text(row.get(candidate))
            if maximum is not None:
                break
        units = row.get("units")
        if type(units) is str and units.lower() in allowed_units:
            units = units.upper()
        else:
            units = None
        result["items"][key] = {
            "usage": usage,
            "maximum": maximum,
            "units": units,
            "cached": key == "cachedmysqldiskusage",
        }
    result["status"] = "available" if result["items"] else "no_allowlisted_statistics"
    return result


def _passenger_apps_summary(payload, docroot, declared_root):
    summary = {
        "available": isinstance(payload, dict),
        "readable": False,
        "mojprop_domain_record_count": 0,
        "app_root_value_count": 0,
        "app_root_matches_docroot": False,
        "app_root_matches_declared": False,
    }
    if not isinstance(payload, dict):
        return summary
    result = payload.get("result")
    if not isinstance(result, dict) or result.get("status") not in (1, True):
        return summary
    data = result.get("data")
    if not isinstance(data, (list, dict)):
        return summary
    summary["readable"] = True
    records = []

    def walk(item, depth=0):
        if depth > 8 or len(records) >= 256:
            return
        if isinstance(item, dict):
            domain_values = [
                value for key, value in item.items()
                if isinstance(key, str) and key.lower() in
                ("domain", "domain_name", "hostname", "website")
            ]
            if any(type(value) is str and value.strip().lower().rstrip(".") == DOMAIN
                   for value in domain_values):
                roots = [
                    value for key, value in item.items()
                    if isinstance(key, str) and key.lower() in
                    ("app_root", "app_path", "application_root", "path", "directory")
                    and type(value) is str
                ]
                records.append(roots)
            for value in item.values():
                if isinstance(value, (dict, list)):
                    walk(value, depth + 1)
        elif isinstance(item, list):
            for value in item[:256]:
                walk(value, depth + 1)

    walk(data)
    summary["mojprop_domain_record_count"] = min(8, len(records))
    root_values = _directive_values([
        value for record in records for value in record
        if value.startswith("/")
    ])
    summary["app_root_value_count"] = min(8, len(root_values))
    if root_values:
        summary["app_root_matches_docroot"] = any(
            Path(value) == docroot for value in root_values
        )
        summary["app_root_matches_declared"] = bool(declared_root) and any(
            Path(value) == declared_root for value in root_values
        )
    return summary


def _wsgi_summary(data):
    result = {
        "state": "missing",
        "sha256": None,
        "ast_parsed": False,
        "application_binding": False,
        "django_wsgi_entrypoint": False,
        "staging_literal": False,
    }
    if data is None:
        return result
    result["state"] = "unsafe"
    try:
        tree = ast.parse(data.decode("utf-8"), mode="exec")
    except (UnicodeDecodeError, SyntaxError, ValueError, RecursionError, MemoryError):
        return result
    result["ast_parsed"] = True
    result["state"] = "present"
    result["sha256"] = hashlib.sha256(data).hexdigest()
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == "application" for t in targets):
                result["application_binding"] = True
        if isinstance(node, ast.ImportFrom) and node.module == "config.wsgi":
            if any(alias.name == "application" for alias in node.names):
                result["application_binding"] = True
    strings = [n.value for n in ast.walk(tree)
               if isinstance(n, ast.Constant) and type(n.value) is str]
    result["django_wsgi_entrypoint"] = any(
        isinstance(node, ast.ImportFrom)
        and node.module in ("config.wsgi", "django.core.wsgi")
        and any(alias.name in ("application", "get_wsgi_application")
                for alias in node.names)
        for node in ast.walk(tree)
    ) or any(
        isinstance(node, ast.Call)
        and ((isinstance(node.func, ast.Name)
              and node.func.id == "get_wsgi_application")
             or (isinstance(node.func, ast.Attribute)
                 and node.func.attr == "get_wsgi_application"))
        for node in ast.walk(tree)
    )
    result["staging_literal"] = any(
        value in strings for value in (
            "/home/zomorod2/Saeit-staging",
            "/home/zomorod2/Saeit-mojprop-candidate-20261122",
        )
    )
    return result


def _worker_summary(docroot, app_root):
    result = {"candidate_count": 0, "cwd_docroot_count": 0, "cwd_app_root_count": 0}
    proc = Path("/proc")
    if not proc.is_dir():
        return result
    uid = os.geteuid()
    try:
        for entry in proc.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                if entry.stat().st_uid != uid:
                    continue
                cmd = (entry / "cmdline").read_bytes()[:4096].lower()
                if not any(marker in cmd for marker in (b"python", b"passenger", b"wsgi")):
                    continue
                result["candidate_count"] = min(100, result["candidate_count"] + 1)
                cwd = Path(os.readlink(entry / "cwd"))
                if cwd == docroot or docroot in cwd.parents:
                    result["cwd_docroot_count"] = min(100, result["cwd_docroot_count"] + 1)
                if app_root and (cwd == app_root or app_root in cwd.parents):
                    result["cwd_app_root_count"] = min(100, result["cwd_app_root_count"] + 1)
            except (OSError, ValueError):
                continue
    except OSError:
        pass
    return result


def _passenger_status_summary(docroot, app_root):
    executable = shutil.which("passenger-status")
    if not executable:
        return {"available": False, "readable": False,
                "app_root_matches_docroot": False, "app_root_matches_declared": False}
    try:
        result = subprocess.run(
            [executable], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=12, check=False,
        )
        if result.returncode or len(result.stdout) > MAX_STATUS_BYTES:
            raise ValueError("unreadable passenger status")
        text = result.stdout.decode("utf-8", "replace")
        roots = [Path(value.strip()) for value in re.findall(
            r"(?im)^\s*App root:\s*([^\r\n]+)", text
        )]
        return {
            "available": True,
            "readable": bool(roots or "Application groups" in text),
            "app_root_matches_docroot": any(v == docroot for v in roots),
            "app_root_matches_declared": bool(app_root and any(v == app_root for v in roots)),
        }
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {"available": True, "readable": False,
                "app_root_matches_docroot": False, "app_root_matches_declared": False}


def inspect(*, uapi_domain_info_payload=None, uapi_passenger_apps_payload=None,
            uapi_quota_payload=None, uapi_statsbar_payload=None, home=HOME,
            workers=None, passenger_status_text=None):
    if pwd.getpwuid(os.geteuid()).pw_name != "zomorod2":
        return {
            "schema": "mojprop.addon_domain_passenger.readonly.c140.v1",
            "read_only": True, "cPanel_owner_verified": False,
            "domain": DOMAIN, "domain_mapping": "wrong_owner",
            "docroot_state": "unavailable", "docroot_class": "unknown",
            "files": {}, "passenger": {}, "workers": {},
            "financial_writes": False, "customer_data_accessed": False,
            "release_permitted": False,
        }
    payload = (_uapi_domain_info_payload() if uapi_domain_info_payload is None
               else uapi_domain_info_payload)
    mapping_state, root_value = _target_docroot(payload)
    docroot = None
    root_state = "unavailable"
    if mapping_state == "found":
        try:
            candidate = Path(root_value)
            root_state = _safe_owned_directory(candidate, home=home)
            if root_state == "safe":
                docroot = candidate
        except (TypeError, ValueError):
            root_state = "unsafe"

    report = {
        "schema": "mojprop.addon_domain_passenger.readonly.c140.v1",
        "read_only": True,
        "cPanel_owner_verified": True,
        "domain": DOMAIN,
        "domain_mapping": mapping_state,
        "docroot_state": root_state,
        "docroot_class": "unknown",
        "files": {
            "htaccess": "not_checked", "passenger_wsgi": "not_checked",
            "manage_py": "not_checked", "index_html": "not_checked",
            "config_wsgi": "not_checked",
        },
        "passenger": {
            "app_root_state": "not_checked", "app_root_directive_count": 0,
            "app_root_unique_value_count": 0, "app_root_all_same": False,
            "python_directive_count": 0, "python_unique_value_count": 0,
            "python_all_same": False, "python_311": False,
            "python_expected_venv": False, "startup_file_count": 0,
            "startup_file_unique_value_count": 0, "startup_file_all_same": False,
            "startup_file_is_wsgi": False, "rewrite_rule_count": 0,
            "uapi_apps_available": False, "uapi_apps_readable": False,
            "uapi_mojprop_domain_record_count": 0, "uapi_app_root_value_count": 0,
            "uapi_app_root_matches_docroot": False,
            "uapi_app_root_matches_declared": False, "app_root_class": "unknown",
            "app_root_candidate_count": 0, "app_root_candidates": [],
            "app_root_candidates_truncated": False, "python_directives": [],
            "wsgi_state": "not_checked", "wsgi_sha256": None,
            "wsgi_ast_parsed": False, "application_binding": False,
            "django_wsgi_entrypoint": False, "staging_literal": False,
            "status_available": False, "status_readable": False,
            "status_app_root_matches_docroot": False,
            "status_app_root_matches_declared": False,
        },
        "workers": {"candidate_count": 0, "cwd_docroot_count": 0,
                    "cwd_app_root_count": 0},
        "customer_data_accessed": False,
        "database_accessed": False,
        "email_sent": False,
        "payment_created": False,
        "files_modified": False,
        "passenger_restarted": False,
        "release_permitted": False,
        "financial_writes": False,
        "account_quota": _account_quota_summary(uapi_quota_payload),
        "account_disk_usage": _account_disk_usage_summary(uapi_statsbar_payload),
    }
    if docroot is None:
        return report

    if docroot == home / "mojplaywin.com":
        report["docroot_class"] = "mojplaywin_public_root"
    elif docroot == home / "Saeit-staging":
        report["docroot_class"] = "staging_repository_root"
    elif docroot == home / "public_html":
        report["docroot_class"] = "account_public_html"
    else:
        report["docroot_class"] = "separate_account_docroot"

    for name, rel in (
        ("htaccess", ".htaccess"),
        ("passenger_wsgi", "passenger_wsgi.py"),
        ("manage_py", "manage.py"),
        ("index_html", "index.html"),
        ("config_wsgi", "config/wsgi.py"),
    ):
        path = docroot / rel
        state, _ = _safe_file(path, root=docroot)
        report["files"][name] = state

    ht_state, ht_bytes = _safe_file(docroot / ".htaccess")
    directives, declared_text = _passenger_directives(
        ht_bytes.decode("utf-8", "replace") if ht_bytes is not None else None
    )
    candidate_summary = _app_root_candidate_summaries(
        ht_bytes.decode("utf-8", "replace") if ht_bytes is not None else None,
        docroot, home=home,
    )
    declared_root = None
    declared_state = directives["app_root_state"]
    if declared_text:
        try:
            declared_candidate = Path(declared_text)
            declared_root_state = _safe_owned_directory(declared_candidate, home=home)
            if declared_root_state == "safe":
                declared_root = declared_candidate
            else:
                declared_state = declared_root_state
        except (TypeError, ValueError):
            declared_state = "unsafe"

    app_root_class = "unknown"
    if declared_root:
        if declared_root == docroot:
            app_root_class = "same_as_docroot"
        elif docroot in declared_root.parents:
            app_root_class = "child_of_docroot"
        elif declared_root == home / "Saeit-staging":
            app_root_class = "staging_repository_root"
        elif declared_root == home / "Saeit":
            app_root_class = "main_repository_root"
        else:
            app_root_class = "separate_home_application"

    wsgi_state, wsgi_data = _safe_file(docroot / "passenger_wsgi.py", root=docroot)
    wsgi = _wsgi_summary(wsgi_data)
    app_root_wsgi = "missing"
    app_root_manage = False
    if declared_root:
        app_root_wsgi, _ = _safe_file(declared_root / "passenger_wsgi.py", root=declared_root)
        app_root_manage = _safe_file(declared_root / "manage.py", root=declared_root)[0] == "present"

    passenger_apps = _passenger_apps_summary(
        _uapi_passenger_apps_payload() if uapi_passenger_apps_payload is None
        else uapi_passenger_apps_payload,
        docroot,
        declared_root,
    )
    status = _passenger_status_summary(docroot, declared_root)
    if passenger_status_text is not None:
        roots = [Path(value.strip()) for value in re.findall(
            r"(?im)^\s*App root:\s*([^\r\n]+)", passenger_status_text
        )]
        status = {
            "available": True, "readable": bool(roots or "Application groups" in passenger_status_text),
            "app_root_matches_docroot": any(value == docroot for value in roots),
            "app_root_matches_declared": bool(declared_root and any(value == declared_root for value in roots)),
        }
    worker_data = _worker_summary(docroot, declared_root) if workers is None else workers

    report["passenger"] = {
        **directives,
        "app_root_state": declared_state,
        "app_root_class": app_root_class,
        "uapi_apps_available": passenger_apps["available"],
        "uapi_apps_readable": passenger_apps["readable"],
        "uapi_mojprop_domain_record_count": passenger_apps["mojprop_domain_record_count"],
        "uapi_app_root_value_count": passenger_apps["app_root_value_count"],
        "uapi_app_root_matches_docroot": passenger_apps["app_root_matches_docroot"],
        "uapi_app_root_matches_declared": passenger_apps["app_root_matches_declared"],
        "app_root_has_wsgi": app_root_wsgi == "present",
        "app_root_has_manage_py": app_root_manage,
        "app_root_candidate_count": candidate_summary["candidate_count"],
        "app_root_candidates": candidate_summary["candidates"],
        "app_root_candidates_truncated": candidate_summary["truncated"],
        "python_directives": _python_directive_summaries(
            ht_bytes.decode("utf-8", "replace") if ht_bytes is not None else None,
            home=home,
        ),
        "wsgi_state": wsgi_state,
        "wsgi_sha256": wsgi["sha256"],
        "wsgi_ast_parsed": wsgi["ast_parsed"],
        "application_binding": wsgi["application_binding"],
        "django_wsgi_entrypoint": wsgi["django_wsgi_entrypoint"],
        "staging_literal": wsgi["staging_literal"],
        "status_available": status["available"],
        "status_readable": status["readable"],
        "status_app_root_matches_docroot": status["app_root_matches_docroot"],
        "status_app_root_matches_declared": status["app_root_matches_declared"],
    }
    report["workers"] = worker_data
    return report


if __name__ == "__main__":
    try:
        print("MOJPROP_C140_ADDON_DOMAIN_READONLY=" + json.dumps(
            inspect(
                uapi_quota_payload=_uapi_quota_info_payload(),
                uapi_statsbar_payload=_uapi_statsbar_payload(),
            ), sort_keys=True, separators=(",", ":")
        ))
    except Exception as exc:
        # Return only the fixed exception class; never include paths or content.
        print("MOJPROP_C140_ADDON_DOMAIN_READONLY=" + json.dumps({
            "schema": "mojprop.addon_domain_passenger.readonly.c140.v1",
            "read_only": True,
            "cPanel_owner_verified": False,
            "domain": DOMAIN,
            "domain_mapping": "probe_error",
            "probe_error_type": type(exc).__name__,
            "customer_data_accessed": False,
            "database_accessed": False,
            "email_sent": False,
            "payment_created": False,
            "files_modified": False,
            "passenger_restarted": False,
            "release_permitted": False,
            "financial_writes": False,
        }, sort_keys=True, separators=(",", ":")))
