#!/usr/bin/env python3
"""C132: correlate owner WSGI worker metadata with MojProp Passenger app group.

Only fixed labels and counters are emitted. Raw process IDs, argv, environment
values, paths, source, DB records, and secrets are never returned.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import pwd
import re

ACCOUNT = "zomorod2"
MAX_PIDS = 4096
MAX_PROC_BYTES = 262144
ROOTS = {
    "/home/zomorod2/Saeit-mojprop-candidate-20261122": "docroot",
    "/home/zomorod2/Saeit-mojprop-runtime-20261127": "runtime",
    "/home/zomorod2/Saeit-mojprop-live-20261127": "live",
    "/home/zomorod2/Saeit-staging": "saeit-staging",
    "/home/zomorod2/Saeit": "saeit-main",
    "/home/zomorod2": "owner-home",
}
VENVS = {
    "/home/zomorod2/virtualenv/Saeit-staging/3.11": "saeit-staging-3.11",
    "/home/zomorod2/virtualenv/Saeit-mojprop-runtime-20261127/3.11": "mojprop-runtime-3.11",
    "/home/zomorod2/virtualenv/Saeit-mojprop-live-20261127/3.11": "mojprop-live-3.11",
    "/home/zomorod2/virtualenv/Saeit/3.10": "saeit-3.10",
}
LSWGI = {
    "/opt/alt/python311/bin/lswsgi": "3.11",
    "/opt/alt/python310/bin/lswsgi": "3.10",
}
ENV_ALLOWLIST = {
    "PASSENGER_APP_ROOT",
    "PASSENGER_APP_GROUP_NAME",
    "PASSENGER_APP_ENV",
    "PASSENGER_APP_TYPE",
    "PASSENGER_APP_STARTUP_FILE",
    "PASSENGER_INSTANCE_REGISTRY_DIR",
    "VIRTUAL_ENV",
    "PYTHONHOME",
    "PATH",
    "PWD",
    "PYTHONPATH",
    "DJANGO_SETTINGS_MODULE",
}


def classify_root(value: str | None) -> str:
    if not value:
        return "unavailable"
    candidate = value.strip().rstrip("/")
    for root, label in sorted(ROOTS.items(), key=lambda item: len(item[0]), reverse=True):
        if candidate == root or candidate.startswith(root + "/"):
            return label
    return "other"


def classify_app_group(value: str | None) -> str:
    if not value:
        return "unavailable"
    text = value.strip().lower()
    if "mojprop.top" in text or "www.mojprop.top" in text:
        return "mojprop-domain"
    if not text:
        return "unavailable"
    return "other"


def classify_app_env(value: str | None) -> str:
    if not value:
        return "unavailable"
    value = value.strip().lower()
    if value == "production":
        return "production"
    if value in {"staging", "stage"}:
        return "staging"
    if value in {"development", "dev"}:
        return "development"
    return "other"


def classify_app_type(value: str | None) -> str:
    if not value:
        return "unavailable"
    return "wsgi" if value.strip().lower() in {"wsgi", "python", "rack"} else "other"


def classify_startup(value: str | None) -> str:
    if not value:
        return "unavailable"
    return "passenger-wsgi" if value.strip().rstrip("/").rsplit("/", 1)[-1] == "passenger_wsgi.py" else "other"


def classify_venv(value: str | None) -> str:
    if not value:
        return "unavailable"
    candidate = value.strip().rstrip("/")
    for root, label in sorted(VENVS.items(), key=lambda item: len(item[0]), reverse=True):
        if candidate == root or candidate == root + "/bin":
            return label
    return "other"


def classify_path_env(value: str | None) -> str:
    if not value:
        return "unavailable"
    labels = set()
    for part in value.split(":"):
        label = classify_venv(part)
        if label not in {"unavailable", "other"}:
            labels.add(label)
    return ",".join(sorted(labels)) if labels else "other"


def read_allowed_environment(raw: bytes) -> dict[str, str]:
    """Return only explicitly allowlisted keys to the in-memory classifier."""
    result = {}
    for item in raw[:MAX_PROC_BYTES].split(b"\x00"):
        if b"=" not in item:
            continue
        key, value = item.split(b"=", 1)
        try:
            name = key.decode("ascii", "strict")
        except UnicodeError:
            continue
        if name not in ENV_ALLOWLIST:
            continue
        result[name] = value.decode("utf-8", "replace")[:4096]
    return result


def classify_executable(value: str | None) -> str:
    if not value:
        return "unavailable"
    if value in LSWGI:
        return "lswsgi-" + LSWGI[value]
    basename = value.rsplit("/", 1)[-1].lower()
    if basename in {"python", "python3", "python3.10", "python3.11"}:
        return "python-other"
    if "passenger" in basename:
        return "passenger"
    return "other"


def classify_parent_role(value: str | None) -> str:
    if not value:
        return "unavailable"
    name = value.strip().lower()
    if "passenger" in name or "lswsgi" in name:
        return "passenger"
    if name in {"httpd", "apache2"}:
        return "web-server"
    if "python" in name:
        return "python"
    return "other"


def is_wsgi_argv(raw: bytes) -> tuple[bool, str]:
    argv = [part for part in raw[:8192].split(b"\x00") if part]
    found = any(part.rsplit(b"/", 1)[-1] == b"passenger_wsgi.py" for part in argv)
    roots = set()
    for part in argv:
        text = part.decode("utf-8", "replace")
        label = classify_root(text)
        if label != "other":
            roots.add(label)
    return found, ",".join(sorted(roots)) if roots else "unavailable"


def _uid_and_parent(proc_dir: Path) -> tuple[bool, str | None]:
    try:
        status = (proc_dir / "status").read_text(
            encoding="ascii", errors="ignore"
        )[:8192]
    except OSError:
        return False, None
    uid = re.search(r"(?m)^Uid:\s+\d+\s+(\d+)", status)
    parent = re.search(r"(?m)^PPid:\s+(\d+)", status)
    return bool(uid and int(uid.group(1)) == os.geteuid()), parent.group(1) if parent else None


def _worker_row(proc_dir: Path) -> dict | None:
    owned, parent_pid = _uid_and_parent(proc_dir)
    if not owned:
        return None
    try:
        argv = (proc_dir / "cmdline").read_bytes()[:8192]
        wsgi, argv_root = is_wsgi_argv(argv)
        if not wsgi:
            return None
        cwd = os.readlink(proc_dir / "cwd")
        executable = os.readlink(proc_dir / "exe")
        environment = read_allowed_environment(
            (proc_dir / "environ").read_bytes()[:MAX_PROC_BYTES]
        )
    except OSError:
        return None

    passenger_root = classify_root(environment.get("PASSENGER_APP_ROOT"))
    passenger_cwd = classify_root(cwd)
    pwd_env = classify_root(environment.get("PWD"))
    group = classify_app_group(environment.get("PASSENGER_APP_GROUP_NAME"))
    venv = classify_venv(
        environment.get("VIRTUAL_ENV") or environment.get("PYTHONHOME")
    )
    if venv == "unavailable":
        venv = classify_path_env(
            environment.get("PATH") or environment.get("PYTHONPATH")
        )
    app_type = classify_app_type(environment.get("PASSENGER_APP_TYPE"))
    app_env = classify_app_env(environment.get("PASSENGER_APP_ENV"))
    startup = classify_startup(environment.get("PASSENGER_APP_STARTUP_FILE"))
    instance_dir = classify_root(environment.get("PASSENGER_INSTANCE_REGISTRY_DIR"))
    settings_module = (
        "config-settings" if environment.get("DJANGO_SETTINGS_MODULE") == "config.settings"
        else "other-or-unavailable" if environment.get("DJANGO_SETTINGS_MODULE")
        else "unavailable"
    )

    parent_role = "unavailable"
    parent_cwd = "unavailable"
    parent_executable = "unavailable"
    if parent_pid and parent_pid.isdigit() and parent_pid != "0":
        parent_dir = Path("/proc") / parent_pid
        try:
            parent_owned, _ = _uid_and_parent(parent_dir)
            if parent_owned:
                try:
                    parent_comm = (parent_dir / "comm").read_text(
                        encoding="ascii", errors="ignore"
                    )[:128].strip()
                except OSError:
                    parent_comm = ""
                try:
                    parent_cwd = classify_root(os.readlink(parent_dir / "cwd"))
                except OSError:
                    parent_cwd = "unavailable"
                try:
                    parent_executable = classify_executable(os.readlink(parent_dir / "exe"))
                except OSError:
                    parent_executable = "unavailable"
                parent_role = classify_parent_role(parent_comm)
            else:
                parent_role = "non-owner-parent"
        except OSError:
            parent_role = "unavailable"

    return {
        "worker_executable": classify_executable(executable),
        "worker_python_minor": LSWGI.get(executable, "unavailable"),
        "worker_cwd": passenger_cwd,
        "worker_argv_root": argv_root,
        "passenger_app_root": passenger_root,
        "passenger_app_group": group,
        "passenger_app_env": app_env,
        "passenger_app_type": app_type,
        "passenger_startup": startup,
        "passenger_instance_dir": instance_dir,
        "pwd_env_root": pwd_env,
        "virtualenv": venv,
        "django_settings_module": settings_module,
        "parent_role": parent_role,
        "parent_cwd": parent_cwd,
        "parent_executable": parent_executable,
    }


def summarize_worker_rows(rows: list[dict]) -> dict:
    counts = {}
    for row in rows:
        key = tuple(sorted(row.items()))
        counts[key] = counts.get(key, 0) + 1
    normalized = [
        {"process_count": count, "worker": dict(row)}
        for row, count in sorted(counts.items())
    ]
    return {
        "owner_wsgi_workers": sum(counts.values()),
        "mojprop_app_group_workers": sum(
            item["process_count"] for item in normalized
            if item["worker"]["passenger_app_group"] == "mojprop-domain"
        ),
        "docroot_bound_workers": sum(
            item["process_count"] for item in normalized
            if item["worker"]["passenger_app_root"] == "docroot"
        ),
        "complete_mojprop_docroot_worker_matches": sum(
            item["process_count"] for item in normalized
            if item["worker"]["passenger_app_group"] == "mojprop-domain"
            and item["worker"]["passenger_app_root"] == "docroot"
            and item["worker"]["worker_cwd"] == "docroot"
            and item["worker"]["worker_argv_root"] in {"docroot", "docroot,owner-home"}
        ),
        "worker_rows": normalized[:16],
    }


def report() -> dict:
    out = {
        "schema": "mojprop.passenger.appgroup_worker_binding.readonly.c132.v1",
        "read_only": True,
        "owner_identity_verified": False,
        "proc_scan_completed": False,
        "owner_processes_scanned": 0,
        "owner_wsgi_workers": 0,
        "mojprop_app_group_workers": 0,
        "docroot_bound_workers": 0,
        "complete_mojprop_docroot_worker_matches": 0,
        "worker_rows": [],
        "raw_environment_values_emitted": False,
        "raw_argv_emitted": False,
        "process_ids_emitted": False,
        "database_accessed": False,
        "customer_data_accessed": False,
        "files_modified": False,
        "service_restarted": False,
        "payment_created": False,
        "email_sent": False,
        "network_accessed": False,
        "deployment_authorized": False,
        "cost_incurred": False,
    }
    try:
        if pwd.getpwuid(os.geteuid()).pw_name != ACCOUNT:
            return out
        out["owner_identity_verified"] = True
        pids = []
        with os.scandir("/proc") as entries:
            for item in entries:
                if item.name.isdigit():
                    pids.append(item.name)
                if len(pids) >= MAX_PIDS:
                    break
        rows = []
        current_pid = str(os.getpid())
        for pid in pids:
            if pid == current_pid:
                continue
            try:
                owned, _parent = _uid_and_parent(Path("/proc") / pid)
                if not owned:
                    continue
                out["owner_processes_scanned"] += 1
                row = _worker_row(Path("/proc") / pid)
                if row is not None:
                    rows.append(row)
            except (OSError, ValueError, UnicodeError):
                continue
        out["proc_scan_completed"] = True
        out.update(summarize_worker_rows(rows))
    except (OSError, KeyError, ValueError):
        pass
    return out

if __name__ == "__main__":
    print(
        "MOJPROP_C132_PASSENGER_APPGROUP_WORKER_BINDING_READONLY="
        + json.dumps(report(), sort_keys=True, separators=(",", ":"))
    )
