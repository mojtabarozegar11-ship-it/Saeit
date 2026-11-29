#!/usr/bin/env python3
"""C131 bounded read-only classification of owner-owned MojProp WSGI process roots."""
from __future__ import annotations
import json
import os
from pathlib import Path
import pwd
import re

ACCOUNT = "zomorod2"
MAX_PIDS = 4096
MAX_BYTES = 262144
ROOTS = {
    "/home/zomorod2/Saeit-mojprop-candidate-20261122": "mojprop-candidate",
    "/home/zomorod2/Saeit-mojprop-runtime-20261127": "mojprop-runtime",
    "/home/zomorod2/Saeit-mojprop-live-20261127": "mojprop-live",
    "/home/zomorod2/Saeit-staging": "saeit-staging",
    "/home/zomorod2/Saeit": "saeit-main",
    "/home/zomorod2": "owner-home",
}
VENV = {
    "/home/zomorod2/virtualenv/Saeit-staging/3.11": "saeit-staging-3.11",
    "/home/zomorod2/virtualenv/Saeit-mojprop-runtime-20261127/3.11": "mojprop-runtime-3.11",
    "/home/zomorod2/virtualenv/Saeit-mojprop-live-20261127/3.11": "mojprop-live-3.11",
    "/home/zomorod2/virtualenv/Saeit/3.10": "saeit-3.10",
}
LSWGI = {
    "/opt/alt/python311/bin/lswsgi": "3.11",
    "/opt/alt/python310/bin/lswsgi": "3.10",
}


def _wsgi_argv(raw: bytes) -> tuple[bool, list[str]]:
    args = [item for item in raw[:8192].split(b"\x00") if item]
    roots = []
    for item in args:
        for path, label in sorted(ROOTS.items(), key=lambda entry: len(entry[0]), reverse=True):
            marker = path.encode("utf-8")
            if item == marker or item.startswith(marker + b"/"):
                roots.append(label)
                break
    is_wsgi = any(item.rsplit(b"/", 1)[-1] == b"passenger_wsgi.py" for item in args)
    return is_wsgi, sorted(set(roots))


def _environment_labels(raw: bytes) -> tuple[str | None, str | None]:
    passenger_root = None
    venv_label = None
    for item in raw[:MAX_BYTES].split(b"\x00"):
        if b"=" not in item:
            continue
        key, value = item.split(b"=", 1)
        candidate = value.decode("utf-8", "replace").rstrip("/")
        if key == b"PASSENGER_APP_ROOT":
            passenger_root = ROOTS.get(candidate)
        elif key in (b"VIRTUAL_ENV", b"PYTHONHOME"):
            venv_label = VENV.get(candidate, venv_label)
        elif key == b"PATH":
            for part in candidate.split(":"):
                clean = part.rstrip("/")
                for root, label in VENV.items():
                    if clean == root + "/bin":
                        venv_label = label
    return passenger_root, venv_label


def _minor(executable: str) -> str | None:
    return LSWGI.get(executable)


def report() -> dict:
    out = {
        "schema": "mojprop.passenger.worker_root_classification.readonly.c131.v1",
        "read_only": True,
        "owner_identity_verified": False,
        "proc_scan_completed": False,
        "owner_processes_scanned": 0,
        "owner_wsgi_processes": 0,
        "worker_cwd_labels": [],
        "worker_passenger_app_root_labels": [],
        "worker_argv_root_labels": [],
        "worker_virtualenv_labels": [],
        "worker_python_minors": [],
        "worker_summary_rows": [],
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
        with os.scandir("/proc") as iterator:
            pids = []
            for entry in iterator:
                if entry.name.isdigit():
                    pids.append(entry.name)
                if len(pids) >= MAX_PIDS:
                    break
        cwd_labels, passenger_labels = set(), set()
        argv_labels, venv_labels, minors, rows = set(), set(), set(), set()
        current_pid = str(os.getpid())
        for pid in pids:
            if pid == current_pid:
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
                is_wsgi, arg_roots = _wsgi_argv(argv)
                if not is_wsgi:
                    continue
                out["owner_wsgi_processes"] += 1
                cwd_label = ROOTS.get(os.readlink(base / "cwd"), "other")
                executable = os.readlink(base / "exe")
                minor = _minor(executable)
                env_raw = (base / "environ").read_bytes()[:MAX_BYTES]
                passenger_label, venv_label = _environment_labels(env_raw)
                if cwd_label != "other":
                    cwd_labels.add(cwd_label)
                if passenger_label:
                    passenger_labels.add(passenger_label)
                if venv_label:
                    venv_labels.add(venv_label)
                argv_labels.update(arg_roots)
                if minor:
                    minors.add(minor)
                rows.add(
                    "python=" + (minor or "unknown")
                    + "|cwd=" + cwd_label
                    + "|passenger_root=" + (passenger_label or "unavailable")
                    + "|venv=" + (venv_label or "unavailable")
                    + "|argv_root=" + (",".join(sorted(arg_roots)) or "unavailable")
                )
            except (OSError, ValueError, UnicodeError):
                continue
        out["proc_scan_completed"] = True
        out["worker_cwd_labels"] = sorted(cwd_labels)
        out["worker_passenger_app_root_labels"] = sorted(passenger_labels)
        out["worker_argv_root_labels"] = sorted(argv_labels)
        out["worker_virtualenv_labels"] = sorted(venv_labels)
        out["worker_python_minors"] = sorted(minors)
        out["worker_summary_rows"] = sorted(rows)[:8]
    except (OSError, KeyError, ValueError):
        pass
    return out


if __name__ == "__main__":
    print("MOJPROP_C131_WORKER_ROOT_CLASSIFICATION_READONLY="
          + json.dumps(report(), sort_keys=True, separators=(",", ":")))
