#!/usr/bin/env python3
"""C130 read-only identification of owner-owned MojProp lswsgi workers.

Uses only /proc metadata for processes owned by the cPanel account. It emits
fixed booleans, counters and labels for explicitly allowlisted executables
and virtualenvs; it never emits raw argv, environment values or arbitrary paths.
No app import, network, DB, file write, restart, payment, email or deployment.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import pwd
import re

ACCOUNT = "zomorod2"
APP_ROOT = "/home/zomorod2/Saeit-mojprop-candidate-20261122"
MAX_PIDS = 4096
MAX_PROC_FILE = 262144

VENV_ALIASES = {
    "/home/zomorod2/virtualenv/Saeit-staging/3.11": ("saeit-staging-3.11", "3.11"),
    "/home/zomorod2/virtualenv/Saeit-staging": ("saeit-staging-3.11", "3.11"),
    "/home/zomorod2/virtualenv/Saeit-staging/3.11/bin": ("saeit-staging-3.11", "3.11"),
    "/home/zomorod2/virtualenv/Saeit-mojprop-runtime-20261127/3.11": ("mojprop-runtime-3.11", "3.11"),
    "/home/zomorod2/virtualenv/Saeit-mojprop-runtime-20261127": ("mojprop-runtime-3.11", "3.11"),
    "/home/zomorod2/virtualenv/Saeit-mojprop-runtime-20261127/3.11/bin": ("mojprop-runtime-3.11", "3.11"),
    "/home/zomorod2/virtualenv/Saeit-mojprop-live-20261127/3.11": ("mojprop-live-3.11", "3.11"),
    "/home/zomorod2/virtualenv/Saeit-mojprop-live-20261127": ("mojprop-live-3.11", "3.11"),
    "/home/zomorod2/virtualenv/Saeit-mojprop-live-20261127/3.11/bin": ("mojprop-live-3.11", "3.11"),
    "/home/zomorod2/virtualenv/Saeit/3.10": ("saeit-3.10", "3.10"),
    "/home/zomorod2/virtualenv/Saeit": ("saeit-3.10", "3.10"),
    "/home/zomorod2/virtualenv/Saeit/3.10/bin": ("saeit-3.10", "3.10"),
}


def _worker_minor(executable: str) -> str | None:
    match = re.fullmatch(r"/opt/alt/python(310|311)/bin/lswsgi", executable)
    if match is None:
        return None
    return "3.10" if match.group(1) == "310" else "3.11"


def _is_wsgi_argv(raw: bytes) -> bool:
    args = [item for item in raw[:8192].split(b"\x00") if item]
    return any(item.rsplit(b"/", 1)[-1] == b"passenger_wsgi.py" for item in args)


def _venv_matches(raw: bytes) -> set:
    matches = set()
    for item in raw[:MAX_PROC_FILE].split(b"\x00"):
        if b"=" not in item:
            continue
        key, value = item.split(b"=", 1)
        if key in (b"VIRTUAL_ENV", b"PYTHONHOME"):
            candidate = value.decode("utf-8", "replace").rstrip("/")
            if candidate in VENV_ALIASES:
                matches.add(VENV_ALIASES[candidate])
        elif key == b"PATH":
            for component in value.decode("utf-8", "replace").split(":"):
                candidate = component.rstrip("/")
                if candidate in VENV_ALIASES:
                    matches.add(VENV_ALIASES[candidate])
    return matches


def report() -> dict:
    out = {
        "schema": "mojprop.passenger.lswgi_worker_identity.readonly.c130.v1",
        "read_only": True,
        "owner_identity_verified": False,
        "proc_scan_completed": False,
        "owner_processes_scanned": 0,
        "owner_wsgi_processes": 0,
        "owner_wsgi_processes_with_app_root_cwd": 0,
        "owner_wsgi_lswgi_processes": 0,
        "owner_wsgi_processes_with_known_venv": 0,
        "owner_wsgi_processes_with_runtime_and_venv_match": 0,
        "app_root_cwd_matches": 0,
        "worker_python_minors": [],
        "worker_virtualenv_labels": [],
        "identified_worker_pairs": [],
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
        with os.scandir("/proc") as iterator:
            for item in iterator:
                if item.name.isdigit():
                    pids.append(item.name)
                if len(pids) >= MAX_PIDS:
                    break
        minors, labels, pairs = set(), set(), set()
        diagnostic_pid = str(os.getpid())
        for pid in pids:
            if pid == diagnostic_pid:
                continue
            base = Path("/proc") / pid
            try:
                status = (base / "status").read_text(
                    encoding="ascii", errors="ignore"
                )[:8192]
                match = re.search(r"(?m)^Uid:\s+\d+\s+(\d+)", status)
                if not match or int(match.group(1)) != os.geteuid():
                    continue
                out["owner_processes_scanned"] += 1
                argv = (base / "cmdline").read_bytes()[:8192]
                if not _is_wsgi_argv(argv):
                    continue
                out["owner_wsgi_processes"] += 1
                cwd = os.readlink(base / "cwd")
                executable = os.readlink(base / "exe")
                if cwd == APP_ROOT:
                    out["owner_wsgi_processes_with_app_root_cwd"] += 1
                    out["app_root_cwd_matches"] += 1
                minor = _worker_minor(executable)
                if minor is None:
                    continue
                out["owner_wsgi_lswgi_processes"] += 1
                minors.add(minor)
                env = (base / "environ").read_bytes()[:MAX_PROC_FILE]
                matches = _venv_matches(env)
                if matches:
                    out["owner_wsgi_processes_with_known_venv"] += 1
                for label, venv_minor in matches:
                    labels.add(label)
                    if cwd == APP_ROOT and venv_minor == minor:
                        out["owner_wsgi_processes_with_runtime_and_venv_match"] += 1
                        pairs.add(minor + ":" + label)
            except (OSError, ValueError, UnicodeError):
                continue
        out["proc_scan_completed"] = True
        out["worker_python_minors"] = sorted(minors)
        out["worker_virtualenv_labels"] = sorted(labels)
        out["identified_worker_pairs"] = sorted(pairs)
    except (OSError, KeyError, ValueError):
        pass
    return out


if __name__ == "__main__":
    print("MOJPROP_C130_LSWGI_WORKER_IDENTITY_READONLY="
          + json.dumps(report(), sort_keys=True, separators=(",", ":")))
