#!/usr/bin/env python3
"""C145: read-only cPanel app-registry and Passenger runtime metadata audit.

Reads cPanel UAPI registries and documented runtime-settings command.
No application edits, restarts, dependency installs, migrations, database or customer access.
All filesystem paths, names, environment variables and raw command output are redacted.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import stat
import subprocess

OWNER = "zomorod2"
DOMAIN = "mojprop.top"
HOME = Path("/home/zomorod2")
MAX_UAPI_BYTES = 2_000_000
MAX_TOOL_BYTES = 32_768
VERSION_RE = re.compile(r"(?<![0-9])([0-9]+\.[0-9]+(?:\.[0-9]+)?)(?![0-9])")


def _run_uapi(module, function, *parameters, timeout=20):
    executable = shutil.which("uapi") or (
        "/usr/local/cpanel/bin/uapi"
        if Path("/usr/local/cpanel/bin/uapi").is_file() else None
    )
    if not executable:
        return {"available": False, "readable": False, "payload": None}
    try:
        result = subprocess.run(
            [executable, "--output=json", module, function, *parameters],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=timeout, check=False,
            env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                 "LANG": "C", "LC_ALL": "C"},
        )
        if result.returncode != 0 or len(result.stdout) > MAX_UAPI_BYTES:
            return {"available": True, "readable": False, "payload": None}
        payload = json.loads(result.stdout)
        return {
            "available": True,
            "readable": isinstance(payload, dict)
                        and isinstance(payload.get("result"), dict)
                        and payload["result"].get("status") in (1, True),
            "payload": payload if isinstance(payload, dict) else None,
        }
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError):
        return {"available": True, "readable": False, "payload": None}


def _walk_domain_records(data, *, domain, depth=0, out=None):
    if out is None:
        out = []
    if depth > 8 or len(out) >= 128:
        return out
    if isinstance(data, dict):
        domain_values = [
            value for key, value in data.items()
            if isinstance(key, str) and key.lower() in
            ("domain", "domain_name", "hostname", "website")
        ]
        if any(type(value) is str and value.strip().lower().rstrip(".") == domain
               for value in domain_values):
            out.append(data)
            return out
        for key, value in data.items():
            if (isinstance(key, str) and key.strip().lower().rstrip(".") == domain
                    and isinstance(value, dict)):
                out.append(value)
            elif isinstance(value, (dict, list)):
                _walk_domain_records(value, domain=domain, depth=depth + 1, out=out)
    elif isinstance(data, list):
        for item in data[:256]:
            _walk_domain_records(item, domain=domain, depth=depth + 1, out=out)
    return out


def _safe_path_class(raw, *, docroot, home=HOME, owner_uid=None):
    if owner_uid is None:
        owner_uid = os.geteuid()
    if type(raw) is not str or not raw.startswith("/") or ".." in Path(raw).parts:
        return "missing_or_invalid"
    path = Path(raw)
    try:
        home_meta = home.lstat()
        if (stat.S_ISLNK(home_meta.st_mode) or not stat.S_ISDIR(home_meta.st_mode)
                or home_meta.st_uid != owner_uid or home_meta.st_mode & 0o022):
            return "unsafe_home"
        if path == docroot:
            return "same_as_docroot"
        if path == home or home not in path.parents:
            return "outside_account_home"
        cursor = home
        for part in path.relative_to(home).parts:
            cursor = cursor / part
            meta = cursor.lstat()
            if stat.S_ISLNK(meta.st_mode) or meta.st_uid != owner_uid or meta.st_mode & 0o022:
                return "unsafe_component"
        resolved = path.resolve(strict=True)
        if resolved != path:
            return "symlink_or_alias"
        if not resolved.is_dir():
            return "not_directory"
        return "separate_home_application"
    except (OSError, ValueError):
        return "missing_or_unsafe"


def _flag(value):
    if value is True or value == 1 or (type(value) is str and value.strip().lower() in ("1", "true", "enabled", "yes")):
        return True
    if value is False or value == 0 or (type(value) is str and value.strip().lower() in ("0", "false", "disabled", "no")):
        return False
    return None


def _passenger_registry(payload, *, docroot, home=HOME):
    empty = {
        "available": False, "readable": False, "record_count": 0,
        "enabled_count": 0, "disabled_count": 0, "records": [],
    }
    if not isinstance(payload, dict):
        return empty
    result = payload.get("result")
    if not isinstance(result, dict) or result.get("status") not in (1, True):
        return {**empty, "available": True}
    data = result.get("data")
    records = _walk_domain_records(data, domain=DOMAIN)
    rows = []
    for record in records[:8]:
        roots = [
            value for key, value in record.items()
            if isinstance(key, str) and key.lower() in
            ("path", "app_root", "app_path", "application_root", "directory")
            and type(value) is str
        ]
        roots = list(dict.fromkeys(roots))
        path = roots[0] if len(roots) == 1 else None
        enabled = _flag(record.get("enabled"))
        deployment = record.get("deployment_mode")
        deployment = deployment.strip().lower() if type(deployment) is str else None
        if deployment not in ("production", "development"):
            deployment = "other_or_unavailable"
        base_uri = record.get("base_uri")
        base_uri_is_root = type(base_uri) is str and base_uri.strip() in ("", "/")
        try:
            path_exists = bool(path) and Path(path).is_dir()
        except OSError:
            path_exists = False
        rows.append({
            "enabled": enabled,
            "path_class": _safe_path_class(path, docroot=docroot, home=home),
            "path_id": hashlib.sha256(path.encode("utf-8")).hexdigest()[:12] if path else None,
            "path_exists": path_exists,
            "base_uri_is_root": base_uri_is_root,
            "deployment_mode": deployment,
            "name_present": bool(record.get("name") or record.get("app_name")),
            "environment_variables_present": bool(record.get("envvars")),
        })
    enabled_count = sum(row["enabled"] is True for row in rows)
    disabled_count = sum(row["enabled"] is False for row in rows)
    return {
        "available": True, "readable": True,
        "record_count": min(8, len(records)),
        "enabled_count": enabled_count, "disabled_count": disabled_count,
        "records": rows,
    }


def _webapp_ownership(payload):
    result = {
        "available": False, "readable": False,
        "domain_owned_by_webapp": False, "matching_domain_count": 0,
    }
    if not isinstance(payload, dict):
        return result
    response = payload.get("result")
    if not isinstance(response, dict) or response.get("status") not in (1, True):
        return {**result, "available": True}
    data = response.get("data")
    found = []

    def walk(value, depth=0):
        if depth > 8 or len(found) >= 128:
            return
        if isinstance(value, str):
            if value.strip().lower().rstrip(".") == DOMAIN:
                found.append(True)
        elif isinstance(value, dict):
            for key, item in value.items():
                if isinstance(key, str) and key.lower() in (
                    "domain", "domain_name", "hostname", "website"
                ) and type(item) is str and item.strip().lower().rstrip(".") == DOMAIN:
                    found.append(True)
                elif isinstance(item, (dict, list, str)):
                    walk(item, depth + 1)
        elif isinstance(value, list):
            for item in value[:256]:
                walk(item, depth + 1)

    walk(data)
    return {
        "available": True, "readable": True,
        "domain_owned_by_webapp": bool(found),
        "matching_domain_count": min(8, len(found)),
    }


def _command_versions(command, args, *, timeout=12):
    path = shutil.which(command)
    if path is None and command.startswith("/"):
        path = command if Path(command).is_file() else None
    if not path:
        return {"available": False, "readable": False, "exit_code": None, "versions": []}
    try:
        result = subprocess.run(
            [path, *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=timeout, check=False,
            env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                 "LANG": "C", "LC_ALL": "C"},
        )
        if len(result.stdout) > MAX_TOOL_BYTES:
            return {"available": True, "readable": False,
                    "exit_code": result.returncode, "versions": []}
        text = result.stdout.decode("utf-8", "replace")
        versions = list(dict.fromkeys(VERSION_RE.findall(text)))[:8]
        return {
            "available": True, "readable": result.returncode == 0,
            "exit_code": result.returncode, "versions": versions,
        }
    except (OSError, subprocess.TimeoutExpired):
        return {"available": True, "readable": False, "exit_code": None, "versions": []}


def _default_python_config():
    path = Path("/etc/cpanel/ea4/passenger.python")
    try:
        meta = path.lstat()
        if (stat.S_ISLNK(meta.st_mode) or not stat.S_ISREG(meta.st_mode)
                or meta.st_size > 4096):
            return {"available": True, "readable": False, "python_version": None}
        data = path.read_text(encoding="utf-8").strip()
        versions = VERSION_RE.findall(data)
        return {
            "available": True, "readable": True,
            "python_version": versions[-1] if versions else None,
            "value_is_absolute_path": data.startswith("/"),
        }
    except PermissionError:
        return {"available": True, "readable": False, "python_version": None}
    except FileNotFoundError:
        return {"available": False, "readable": False, "python_version": None}
    except (OSError, UnicodeError):
        return {"available": True, "readable": False, "python_version": None}


def inspect():
    if pwd.getpwuid(os.geteuid()).pw_name != OWNER:
        raise ValueError("wrong_owner")
    domain_payload = _run_uapi("DomainInfo", "domains_data", "format=list")
    # Preserve the documented list format via a second exact call if needed.
    if not domain_payload["readable"]:
        raise ValueError("domain_uapi_unavailable")
    data = domain_payload["payload"]["result"].get("data")
    # DomainInfo list output may wrap records under the domains key.
    roots = []
    for record in _walk_domain_records(data, domain=DOMAIN):
        for key, value in record.items():
            if isinstance(key, str) and key.lower() in (
                "documentroot", "document_root", "docroot"
            ) and type(value) is str:
                roots.append(value)
    roots = list(dict.fromkeys(roots))
    if len(roots) != 1:
        raise ValueError("docroot_missing_or_ambiguous")
    docroot = Path(roots[0])
    try:
        home_meta = HOME.lstat()
        docroot_meta = docroot.lstat()
        if (stat.S_ISLNK(home_meta.st_mode) or not stat.S_ISDIR(home_meta.st_mode)
                or home_meta.st_uid != os.geteuid() or home_meta.st_mode & 0o022
                or stat.S_ISLNK(docroot_meta.st_mode) or not stat.S_ISDIR(docroot_meta.st_mode)
                or docroot_meta.st_uid != os.geteuid() or docroot_meta.st_mode & 0o022
                or HOME not in docroot.parents):
            raise ValueError("docroot_not_safe")
        if docroot.resolve(strict=True) != docroot:
            raise ValueError("docroot_symlink_or_alias")
    except OSError:
        raise ValueError("docroot_unavailable")
    passenger = _run_uapi("PassengerApps", "list_applications")
    webapps = _run_uapi("WebApp", "get_owned_domains")
    passenger_summary = _passenger_registry(passenger["payload"], docroot=docroot) \
        if passenger["readable"] else {
            "available": passenger["available"], "readable": False,
            "record_count": 0, "enabled_count": 0, "disabled_count": 0, "records": [],
        }
    webapp_summary = _webapp_ownership(webapps["payload"]) if webapps["readable"] else {
        "available": webapps["available"], "readable": False,
        "domain_owned_by_webapp": False, "matching_domain_count": 0,
    }
    passenger_config = _command_versions("passenger-config", ["--version"])
    runtime_settings = _command_versions(
        "/usr/local/bin/ea-passenger-runtime-applications-settings", []
    )
    default_python = _default_python_config()
    return {
        "schema": "mojprop.cpanel_runtime_registry.readonly.c145.v1",
        "domain": DOMAIN,
        "read_only": True,
        "docroot_state": "safe",
        "passenger_apps": passenger_summary,
        "web_apps": webapp_summary,
        "passenger_config_cli": passenger_config,
        "ea_passenger_runtime_settings_cli": runtime_settings,
        "cpanel_default_python": default_python,
        "customer_data_accessed": False,
        "database_accessed": False,
        "environment_variable_values_read": False,
        "application_files_modified": False,
        "dependencies_installed": False,
        "passenger_restarted": False,
        "email_sent": False,
        "payment_created": False,
        "release_permitted": False,
    }


if __name__ == "__main__":
    try:
        report = inspect()
        print("MOJPROP_C145_CPANEL_RUNTIME_REGISTRY_READONLY=" +
              json.dumps(report, sort_keys=True, separators=(",", ":")))
    except Exception as exc:
        print("MOJPROP_C145_CPANEL_RUNTIME_REGISTRY_READONLY=" +
              json.dumps({
                  "schema": "mojprop.cpanel_runtime_registry.readonly.c145.v1",
                  "read_only": True, "error_class": type(exc).__name__,
                  "customer_data_accessed": False, "database_accessed": False,
                  "environment_variable_values_read": False,
                  "application_files_modified": False, "dependencies_installed": False,
                  "passenger_restarted": False, "email_sent": False,
                  "payment_created": False, "release_permitted": False,
              }, sort_keys=True, separators=(",", ":")))
