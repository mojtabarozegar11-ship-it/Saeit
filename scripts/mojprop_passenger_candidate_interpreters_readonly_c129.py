#!/usr/bin/env python3
"""C129 read-only probe of the fixed MojProp Passenger Python candidates.

Runs each allowlisted cPanel virtualenv launcher with isolated mode, no site
startup, no user site, no bytecode writes and a minimal environment. It does
not import Django or the application, connect to a database, access customer
data, call the network, change host files, or restart Passenger.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import pwd
import stat
import subprocess

ACCOUNT = "zomorod2"
CANDIDATES = (
    Path("/home/zomorod2/virtualenv/Saeit-staging/3.11/bin/python"),
    Path("/home/zomorod2/virtualenv/Saeit-mojprop-runtime-20261127/3.11/bin/python"),
    Path("/home/zomorod2/virtualenv/Saeit-mojprop-live-20261127/3.11/bin/python"),
    Path("/home/zomorod2/virtualenv/Saeit/3.10/bin/python"),
)
MARKER = "MOJPROP_CANDIDATE_INTERPRETER="
MAX_STDOUT = 4096
PROBE_TIMEOUT_SECONDS = 8

CHILD_PROBE = r'''
import importlib.metadata as metadata
import json
from pathlib import Path
import sys

candidate = Path(sys.argv[1]).absolute()
root = candidate.parent.parent
version = f"{sys.version_info.major}.{sys.version_info.minor}"
possible = [
    root / "lib" / f"python{version}" / "site-packages",
    root / "lib64" / f"python{version}" / "site-packages",
]
sites = [str(path) for path in possible if path.is_dir()]
wanted = {"django", "mysqlclient", "pymysql", "cryptography"}
present = set()
try:
    for dist in metadata.distributions(path=sites):
        name = (dist.metadata.get("Name") or "").strip().lower().replace("_", "-")
        if name in wanted:
            present.add(name)
except Exception:
    present = set()
result = {
    "python_version": [sys.version_info.major, sys.version_info.minor, sys.version_info.micro],
    "executable_basename": Path(sys.executable).name,
    "site_packages_path_count": len(sites),
    "django_distribution_present": "django" in present,
    "mysqlclient_distribution_present": "mysqlclient" in present,
    "pymysql_distribution_present": "pymysql" in present,
    "cryptography_distribution_present": "cryptography" in present,
}
print("MOJPROP_CANDIDATE_INTERPRETER=" + json.dumps(result, sort_keys=True))
'''


def _safe_candidate(path: Path, euid: int) -> tuple[bool, str | None]:
    try:
        if path.is_symlink():
            # The known CloudLinux Python selector intentionally exposes
            # virtualenv launchers as symlinks to its shared python_wrapper.
            pass
        parent = path.parent.parent
        parent_info = parent.lstat()
        if (not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid != euid
                or parent_info.st_mode & 0o022):
            return False, None
        target = path.resolve(strict=True)
        info = target.stat()
        if (not stat.S_ISREG(info.st_mode) or not os.access(target, os.X_OK)
                or info.st_mode & 0o022):
            return False, None
        return True, str(target)
    except OSError:
        return False, None


def _parse_probe(stdout: str) -> dict | None:
    lines = [line for line in stdout[:MAX_STDOUT].splitlines()
             if line.startswith(MARKER)]
    if len(lines) != 1:
        return None
    try:
        data = json.loads(lines[0][len(MARKER):])
    except (TypeError, ValueError):
        return None
    expected = {
        "python_version", "executable_basename", "site_packages_path_count",
        "django_distribution_present", "mysqlclient_distribution_present",
        "pymysql_distribution_present", "cryptography_distribution_present",
    }
    if type(data) is not dict or set(data) != expected:
        return None
    version = data["python_version"]
    if (type(version) is not list or len(version) != 3
            or not all(type(v) is int and 0 <= v <= 99 for v in version)):
        return None
    if (type(data["executable_basename"]) is not str
            or len(data["executable_basename"]) > 80
            or type(data["site_packages_path_count"]) is not int
            or not 0 <= data["site_packages_path_count"] <= 4):
        return None
    for key in (
        "django_distribution_present", "mysqlclient_distribution_present",
        "pymysql_distribution_present", "cryptography_distribution_present",
    ):
        if type(data[key]) is not bool:
            return None
    return data


def _probe_candidate(path: Path, euid: int) -> dict:
    row = {"candidate": str(path), "state": "unavailable"}
    safe, resolved = _safe_candidate(path, euid)
    if not safe:
        return row
    row["resolved_target"] = resolved
    minimal_env = {
        "HOME": "/home/zomorod2",
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "VIRTUAL_ENV": str(path.parent.parent),
    }
    try:
        completed = subprocess.run(
            [str(path), "-I", "-S", "-B", "-c", CHILD_PROBE, str(path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=PROBE_TIMEOUT_SECONDS,
            check=False,
            shell=False,
            close_fds=True,
            env=minimal_env,
        )
    except subprocess.TimeoutExpired:
        row["state"] = "timeout"
        return row
    except OSError:
        row["state"] = "execution_error"
        return row
    if completed.returncode != 0:
        row["state"] = "nonzero_exit"
        return row
    result = _parse_probe(completed.stdout)
    if result is None:
        row["state"] = "unrecognized_output"
        return row
    row["state"] = "probed"
    row["runtime"] = result
    return row


def report() -> dict:
    out = {
        "schema": "mojprop.passenger.candidate_interpreters.readonly.c129.v1",
        "read_only": True,
        "owner_identity_verified": False,
        "candidate_count": len(CANDIDATES),
        "candidates": [],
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
        out["candidates"] = [
            _probe_candidate(path, os.geteuid()) for path in CANDIDATES
        ]
    except (OSError, KeyError, ValueError):
        pass
    return out


if __name__ == "__main__":
    print(MARKER + json.dumps(report(), sort_keys=True, separators=(",", ":")))
