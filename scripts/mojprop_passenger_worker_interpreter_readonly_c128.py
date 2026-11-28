#!/usr/bin/env python3
"""C128: read-only proof attempt for the live MojProp Passenger worker interpreter.

Reads only the fixed MojProp WSGI/.htaccess metadata, the cPanel per-app
virtualenv directory names, and bounded /proc metadata for processes owned by
the cPanel account. Never imports the app, reads app settings, dumps process
environment, opens a database, sends HTTP, restarts Passenger, or writes files.
"""
from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import pwd
import re
import stat

ACCOUNT = "zomorod2"
APP_ROOT = Path("/home/zomorod2/Saeit-mojprop-candidate-20261122")
VENV_ROOTS = (\n    Path("/home/zomorod2/virtualenv") / APP_ROOT.name,\n    Path("/home/zomorod2/virtualenv/Saeit"),\n    Path("/home/zomorod2/virtualenv/repositories/Saeit"),\n)
MAX_WSGI_BYTES = 32768
MAX_PROC_ENTRIES = 4096
MAX_ENV_BYTES = 262144
INTERPRETER_NAMES = {"INTERP", "PYTHON", "PYTHON_EXECUTABLE", "PASSENGER_PYTHON"}


def _safe_owned_file(path: Path, euid: int, limit: int) -> bytes | None:
    try:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != euid
                or info.st_mode & 0o022 or info.st_size > limit):
            return None
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        return data if len(data) <= limit else None
    except OSError:
        return None


def _static_interpreter_signals(blob: bytes) -> dict:
    result = {"entry_ast_valid": False, "interpreter_literals": [],
              "entrypoint_reexec_guard": False}
    try:
        tree = ast.parse(blob.decode("utf-8", "strict"), mode="exec")
    except (UnicodeError, SyntaxError, ValueError, RecursionError, MemoryError):
        return result
    result["entry_ast_valid"] = True
    names = set()
    paths = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name) and target.id in INTERPRETER_NAMES:
                names.add(target.id)
                value = getattr(node, "value", None)
                if isinstance(value, ast.Constant) and type(value.value) is str:
                    raw = value.value
                    if raw.startswith("/") and len(raw) <= 512 and "\x00" not in raw:
                        paths.add(raw)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            is_os_exec = (isinstance(func, ast.Attribute)
                          and isinstance(func.value, ast.Name)
                          and func.value.id == "os"
                          and func.attr in {"execl", "execv", "execve", "execlp"})
            if is_os_exec and node.args and isinstance(node.args[0], ast.Name):
                if node.args[0].id in names:
                    result["entrypoint_reexec_guard"] = True
    result["interpreter_literals"] = sorted(paths)[:6]
    return result


def _htaccess_signals(blob: bytes | None) -> dict:
    result = {"htaccess_present": blob is not None,
              "passenger_python_directives": [],
              "passenger_app_root_matches": False,
              "passenger_enabled_on": False}
    if blob is None:
        return result
    try:
        text = blob.decode("utf-8", "strict")
    except UnicodeError:
        return result
    for line in text.splitlines()[:512]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = re.match(r"(?i)^PassengerPython\s+([^\s#]+)", stripped)
        if m:
            value = m.group(1).strip('"\'')
            if value.startswith("/") and len(value) <= 512:
                result["passenger_python_directives"].append(value)
        m = re.match(r"(?i)^PassengerAppRoot\s+([^\s#]+)", stripped)
        if m and m.group(1).strip('"\'') == str(APP_ROOT):
            result["passenger_app_root_matches"] = True
        if re.match(r"(?i)^PassengerEnabled\s+on(?:\s|$)", stripped):
            result["passenger_enabled_on"] = True
    result["passenger_python_directives"] = sorted(set(result["passenger_python_directives"]))[:6]
    return result


def _virtualenv_candidates(euid: int) -> list:
    found = []
    try:
        root_info = VENV_ROOT.lstat()
        if (not stat.S_ISDIR(root_info.st_mode) or root_info.st_uid != euid
                or root_info.st_mode & 0o022):
            return found
        with os.scandir(VENV_ROOT) as entries:
            version_dirs = []
            for entry in entries:
                if re.fullmatch(r"3\.\d{1,2}", entry.name):
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISDIR(st.st_mode) and st.st_uid == euid and not st.st_mode & 0o022:
                        version_dirs.append(entry.name)
            for version in sorted(version_dirs)[:8]:
                for binary in ("python", "python3"):
                    candidate = VENV_ROOT / version / "bin" / binary
                    try:
                        lst = candidate.lstat()
                        exists = (stat.S_ISREG(lst.st_mode) or stat.S_ISLNK(lst.st_mode))
                        resolved = candidate.resolve(strict=True)
                        actual = resolved.stat()
                        executable = (exists and stat.S_ISREG(actual.st_mode)
                                      and os.access(resolved, os.X_OK)
                                      and not actual.st_mode & 0o022)
                    except OSError:
                        exists, executable, resolved = False, False, None
                    if exists:
                        found.append({"path": str(candidate), "executable": bool(executable),
                                      "resolved_path": str(resolved) if resolved else None})
    except OSError:
        pass
    unique = {}
    for item in found:
        unique[item["path"]] = item
    return [unique[k] for k in sorted(unique)][:12]


def _proc_worker_signals(euid: int) -> dict:
    out = {"proc_scan_completed": False, "owned_processes_scanned": 0,
           "python_processes_with_app_root_cwd": 0,
           "passenger_app_root_env_matches": 0,
           "python_processes_with_passenger_app_root_env": 0,
           "worker_executable_paths": []}
    proc = Path("/proc")
    try:
        entries = []
        with os.scandir(proc) as iterator:
            for entry in iterator:
                if entry.name.isdigit():
                    entries.append(entry.name)
                if len(entries) >= MAX_PROC_ENTRIES:
                    break
        paths = set()
        for pid in entries:
            base = proc / pid
            try:
                status = (base / "status").read_text(encoding="ascii", errors="ignore")[:8192]
                match = re.search(r"(?m)^Uid:\s+\d+\s+(\d+)", status)
                if not match or int(match.group(1)) != euid:
                    continue
                out["owned_processes_scanned"] += 1
                cwd = os.readlink(base / "cwd")
                exe = os.readlink(base / "exe")
                is_python = bool(re.search(r"/python(?:\d+(?:\.\d+)*)?(?:\s|$)", exe))
                if cwd == str(APP_ROOT) and is_python:
                    out["python_processes_with_app_root_cwd"] += 1
                env_match = False
                try:
                    raw = (base / "environ").read_bytes()[:MAX_ENV_BYTES]
                    for item in raw.split(b"\x00"):
                        if item.startswith(b"PASSENGER_APP_ROOT="):
                            env_match = item.split(b"=", 1)[1].decode("utf-8", "replace") == str(APP_ROOT)
                            break
                except OSError:
                    pass
                if env_match:
                    out["passenger_app_root_env_matches"] += 1
                    if is_python:
                        out["python_processes_with_passenger_app_root_env"] += 1
                        if exe.startswith("/"):
                            paths.add(exe[:512])
            except (OSError, ValueError, UnicodeError):
                continue
        out["proc_scan_completed"] = True
        out["worker_executable_paths"] = sorted(paths)[:6]
    except OSError:
        pass
    return out


def report() -> dict:
    out = {
        "schema": "mojprop.passenger.worker_interpreter.readonly.c128.v1",
        "read_only": True,
        "owner_identity_verified": False,
        "app_root_verified": False,
        "entrypoint_present": False,
        "entry_ast_valid": False,
        "interpreter_literals": [],
        "entrypoint_reexec_guard": False,
        "htaccess_present": False,
        "passenger_python_directives": [],
        "passenger_app_root_matches": False,
        "passenger_enabled_on": False,
        "cpanel_virtualenv_root_present": False,\n        "cpanel_virtualenv_roots_present": [],
        "cpanel_virtualenv_candidates": [],
        "proc_scan_completed": False,
        "owned_processes_scanned": 0,
        "python_processes_with_app_root_cwd": 0,
        "passenger_app_root_env_matches": 0,
        "python_processes_with_passenger_app_root_env": 0,
        "worker_executable_paths": [],
        "live_worker_interpreter_proven": False,
        "database_accessed": False,
        "customer_data_accessed": False,
        "files_modified": False,
        "service_restarted": False,
        "payment_created": False,
        "email_sent": False,
        "deployment_authorized": False,
        "cost_incurred": False,
    }
    try:
        if pwd.getpwuid(os.geteuid()).pw_name != ACCOUNT:
            return out
        out["owner_identity_verified"] = True
        root_stat = APP_ROOT.lstat()
        if (not stat.S_ISDIR(root_stat.st_mode) or root_stat.st_uid != os.geteuid()
                or root_stat.st_mode & 0o022):
            return out
        out["app_root_verified"] = True
        entry = _safe_owned_file(APP_ROOT / "passenger_wsgi.py", os.geteuid(), MAX_WSGI_BYTES)
        if entry is not None:
            out["entrypoint_present"] = True
            out.update(_static_interpreter_signals(entry))
        htaccess = _safe_owned_file(APP_ROOT / ".htaccess", os.geteuid(), 65536)
        out.update(_htaccess_signals(htaccess))
        present_roots = []
        for root in VENV_ROOTS:
            try:
                vstat = root.lstat()
                if (stat.S_ISDIR(vstat.st_mode) and vstat.st_uid == os.geteuid()
                        and not vstat.st_mode & 0o022):
                    present_roots.append(str(root))
            except OSError:
                continue
        out["cpanel_virtualenv_roots_present"] = present_roots
        out["cpanel_virtualenv_root_present"] = bool(present_roots)
        out["cpanel_virtualenv_candidates"] = _virtualenv_candidates(os.geteuid())
        out.update(_proc_worker_signals(os.geteuid()))
        paths = set(out["interpreter_literals"])
        paths.update(out["passenger_python_directives"])
        for item in out["cpanel_virtualenv_candidates"]:
            if item["executable"]:
                paths.add(item["path"])
                if item["resolved_path"]:
                    paths.add(item["resolved_path"])
        resolved_paths = set(paths)
        for candidate in tuple(paths):
            try:
                resolved_paths.add(str(Path(candidate).resolve(strict=True)))
            except OSError:
                pass
        paths = resolved_paths
        live = set(out["worker_executable_paths"])
        out["live_worker_interpreter_proven"] = bool(
            out["python_processes_with_passenger_app_root_env"] > 0
            and live and live.issubset(paths)
        )
    except (OSError, KeyError, ValueError):
        pass
    return out


if __name__ == "__main__":
    print("MOJPROP_C128_PASSENGER_WORKER_INTERPRETER_READONLY=" +
          json.dumps(report(), sort_keys=True, separators=(",", ":")))
