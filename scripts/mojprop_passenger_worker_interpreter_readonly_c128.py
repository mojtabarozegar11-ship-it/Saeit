#!/usr/bin/env python3
"""C128 read-only provenance probe for the MojProp Passenger interpreter.

Inspects fixed WSGI/.htaccess metadata, only documented cPanel virtualenv
locations referenced by the checked-in bootstrap, and bounded /proc metadata
for this cPanel account's own processes. It never imports the Django app,
emits environment values, queries a database, sends HTTP, or changes a file.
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
VENV_ROOTS = (
    # Inspect every virtualenv root explicitly referenced by the live
    # .htaccess, including both MojProp-specific runtime candidates.
    Path("/home/zomorod2/virtualenv/Saeit-staging"),
    Path("/home/zomorod2/virtualenv/Saeit-mojprop-runtime-20261127"),
    Path("/home/zomorod2/virtualenv/Saeit-mojprop-live-20261127"),
    Path("/home/zomorod2/virtualenv") / APP_ROOT.name,
    Path("/home/zomorod2/virtualenv/Saeit"),
    Path("/home/zomorod2/virtualenv/repositories/Saeit"),
)
MAX_WSGI_BYTES = 32768
MAX_PROC_ENTRIES = 4096
MAX_ENV_BYTES = 262144
INTERPRETER_NAMES = {"INTERP", "PYTHON", "PYTHON_EXECUTABLE", "PASSENGER_PYTHON"}


def _safe_owned_file(path: Path, euid: int, limit: int):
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
    names, paths = set(), set()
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
                    if re.fullmatch(r"/[A-Za-z0-9_./+-]{1,511}", raw):
                        paths.add(raw)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            is_os_exec = (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == "os"
                and func.attr in {"execl", "execv", "execve", "execlp"}
            )
            if is_os_exec and node.args and isinstance(node.args[0], ast.Name):
                if node.args[0].id in names:
                    result["entrypoint_reexec_guard"] = True
    result["interpreter_literals"] = sorted(paths)[:6]
    return result


def _htaccess_signals(blob: bytes | None) -> dict:
    result = {
        "htaccess_present": blob is not None,
        "passenger_python_directives": [],
        "passenger_python_directive_lines": [],
        "passenger_app_root_directive_lines": [],
        "passenger_directive_scopes": [],
        "htaccess_block_balance_valid": False,
        "htaccess_unclosed_block_names": [],
        "htaccess_unmatched_closing_block_names": [],
        "passenger_app_root_matches": False,
        "passenger_enabled_on": False,
    }
    if blob is None:
        return result
    try:
        text = blob.decode("utf-8", "strict")
    except UnicodeError:
        return result

    # Track only Apache container names, never emit their arguments or raw lines.
    stack = []
    unmatched_closers = []
    directives = []
    for line_number, line in enumerate(text.splitlines()[:512], start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        close_match = re.match(r"(?i)^</([A-Za-z][A-Za-z0-9]*)\s*>\s*(?:#.*)?$", stripped)
        if close_match:
            name = close_match.group(1).lower()
            if stack and stack[-1] == name:
                stack.pop()
            else:
                unmatched_closers.append(name)
            continue

        open_match = re.match(r"(?i)^<([A-Za-z][A-Za-z0-9]*)\b[^>]*>\s*(?:#.*)?$", stripped)
        if open_match:
            name = open_match.group(1).lower()
            if name in {"ifmodule", "ifdefine", "directory", "directorymatch",
                        "files", "filesmatch", "location", "locationmatch",
                        "virtualhost", "if"}:
                if len(stack) < 16:
                    stack.append(name)
            continue

        scope = list(stack)
        match = re.match(r"(?i)^PassengerPython\s+([^\s#]+)", stripped)
        if match:
            value = match.group(1).strip("\"'")
            if re.fullmatch(r"/[A-Za-z0-9_./+-]{1,511}", value):
                if value not in result["passenger_python_directives"]:
                    result["passenger_python_directives"].append(value)
                result["passenger_python_directive_lines"].append({
                    "line": line_number, "path": value,
                })
                directives.append({
                    "line": line_number, "kind": "PassengerPython",
                    "path": value, "scope": scope,
                })
        match = re.match(r"(?i)^PassengerAppRoot\s+([^\s#]+)", stripped)
        if match:
            root_value = match.group(1).strip("\"'")
            if re.fullmatch(r"/home/zomorod2/[A-Za-z0-9_./+-]{1,480}", root_value):
                result["passenger_app_root_directive_lines"].append({
                    "line": line_number, "path": root_value,
                })
                directives.append({
                    "line": line_number, "kind": "PassengerAppRoot",
                    "path": root_value, "scope": scope,
                })
            if root_value == str(APP_ROOT):
                result["passenger_app_root_matches"] = True
        if re.match(r"(?i)^PassengerEnabled\s+on(?:\s|$)", stripped):
            result["passenger_enabled_on"] = True

    result["htaccess_block_balance_valid"] = not stack and not unmatched_closers
    result["htaccess_unclosed_block_names"] = stack[:16]
    result["htaccess_unmatched_closing_block_names"] = unmatched_closers[:16]
    result["passenger_directive_scopes"] = directives[:24]
    result["passenger_python_directives"] = result["passenger_python_directives"][:6]
    result["passenger_python_directive_lines"] = result["passenger_python_directive_lines"][:12]
    result["passenger_app_root_directive_lines"] = result["passenger_app_root_directive_lines"][:12]
    return result

def _virtualenv_candidates(euid: int) -> list:
    found = []
    for root in VENV_ROOTS:
        try:
            root_info = root.lstat()
            if (not stat.S_ISDIR(root_info.st_mode) or root_info.st_uid != euid
                    or root_info.st_mode & 0o022):
                continue
            with os.scandir(root) as entries:
                versions = []
                for entry in entries:
                    if not re.fullmatch(r"3\.\d{1,2}", entry.name):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if (stat.S_ISDIR(info.st_mode) and info.st_uid == euid
                            and not info.st_mode & 0o022):
                        versions.append(entry.name)
            for version in sorted(versions)[:8]:
                for binary in ("python", "python3"):
                    candidate = root / version / "bin" / binary
                    try:
                        info = candidate.lstat()
                        exists = stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)
                        resolved = candidate.resolve(strict=True)
                        target_info = resolved.stat()
                        executable = (
                            exists and stat.S_ISREG(target_info.st_mode)
                            and os.access(resolved, os.X_OK)
                            and not target_info.st_mode & 0o022
                        )
                    except OSError:
                        exists, executable, resolved = False, False, None
                    if exists:
                        found.append({
                            "path": str(candidate),
                            "executable": bool(executable),
                            "resolved_path": str(resolved) if resolved else None,
                        })
        except OSError:
            continue
    unique = {item["path"]: item for item in found}
    return [unique[key] for key in sorted(unique)][:18]


def _process_argv_signals(raw: bytes, passenger_python_directives=()) -> dict:
    """Return booleans and an already allowlisted configured interpreter path only."""
    args = [item for item in raw[:8192].split(b"\x00") if item]
    root = str(APP_ROOT).encode("utf-8")
    first_arg = args[0].decode("utf-8", "replace") if args else ""
    matched_python = next(
        (path for path in passenger_python_directives if first_arg == path),
        None,
    )
    return {
        "argv_mentions_app_root": any(root in item for item in args),
        "argv_mentions_passenger_wsgi": any(
            item.rsplit(b"/", 1)[-1] == b"passenger_wsgi.py" for item in args
        ),
        "argv0_matches_passenger_python": matched_python is not None,
        "argv0_passenger_python_path": matched_python,
    }


def _proc_worker_signals(euid: int, passenger_python_directives=()) -> dict:
    out = {
        "proc_scan_completed": False,
        "diagnostic_process_excluded": True,
        "owned_processes_scanned": 0,
        "owned_python_processes_scanned": 0,
        "owned_processes_with_app_root_cwd": 0,
        "owned_processes_with_wsgi_argv": 0,
        "owned_processes_with_passenger_app_root_env": 0,
        "owned_processes_with_env_and_app_root_cwd": 0,
        "owned_processes_with_full_passenger_identity": 0,
        "python_processes_with_app_root_cwd": 0,
        "python_processes_with_app_root_argv": 0,
        "python_processes_with_wsgi_argv": 0,
        "passenger_app_root_env_matches": 0,
        "python_processes_with_passenger_app_root_env": 0,
        "python_processes_with_passenger_root_env_and_app_root_cwd": 0,
        "candidate_worker_executable_paths": [],
        "worker_executable_paths": [],
        "worker_configured_interpreter_paths": [],
    }
    proc = Path("/proc")
    try:
        with os.scandir(proc) as iterator:
            pids = []
            for entry in iterator:
                if entry.name.isdigit():
                    pids.append(entry.name)
                if len(pids) >= MAX_PROC_ENTRIES:
                    break
        paths, candidates, configured_paths = set(), set(), set()
        diagnostic_pid = str(os.getpid())
        for pid in pids:
            if pid == diagnostic_pid:
                continue
            base = proc / pid
            try:
                status = (base / "status").read_text(
                    encoding="ascii", errors="ignore"
                )[:8192]
                match = re.search(r"(?m)^Uid:\s+\d+\s+(\d+)", status)
                if not match or int(match.group(1)) != euid:
                    continue
                out["owned_processes_scanned"] += 1
                cwd = os.readlink(base / "cwd")
                exe = os.readlink(base / "exe")
                comm = (base / "comm").read_text(
                    encoding="ascii", errors="ignore"
                ).strip()[:64].lower()
                argv_raw = (base / "cmdline").read_bytes()[:8192]
                argv = _process_argv_signals(argv_raw, passenger_python_directives)
                first_arg = argv_raw.split(b"\x00", 1)[0].rsplit(b"/", 1)[-1].lower()
                is_python = bool(
                    re.search(r"(?:^|/)python(?:\d+(?:\.\d+)*)?$", exe)
                    or re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", comm)
                    or re.fullmatch(rb"python(?:\d+(?:\.\d+)*)?", first_arg)
                )
                # CloudLinux Python selector binaries may resolve through a
                # shared python_wrapper name. Do not discard a process merely
                # because /proc/PID/exe or comm does not look like "python":
                # an exact passenger_wsgi.py argv plus owner-scoped metadata
                # is also inspected below.
                if not is_python and not argv["argv_mentions_passenger_wsgi"]:
                    continue
                if is_python:
                    out["owned_python_processes_scanned"] += 1
                if cwd == str(APP_ROOT):
                    out["owned_processes_with_app_root_cwd"] += 1
                    if is_python:
                        out["python_processes_with_app_root_cwd"] += 1
                if argv["argv_mentions_app_root"] and is_python:
                    out["python_processes_with_app_root_argv"] += 1
                if argv["argv_mentions_passenger_wsgi"]:
                    out["owned_processes_with_wsgi_argv"] += 1
                    if is_python:
                        out["python_processes_with_wsgi_argv"] += 1
                env_match = False
                try:
                    raw = (base / "environ").read_bytes()[:MAX_ENV_BYTES]
                    for item in raw.split(b"\x00"):
                        if item.startswith(b"PASSENGER_APP_ROOT="):
                            value = item.split(b"=", 1)[1].decode("utf-8", "replace")
                            env_match = value == str(APP_ROOT)
                            break
                except OSError:
                    pass
                if env_match:
                    out["owned_processes_with_passenger_app_root_env"] += 1
                    out["passenger_app_root_env_matches"] += 1
                    if is_python:
                        out["python_processes_with_passenger_app_root_env"] += 1
                    if cwd == str(APP_ROOT):
                        out["owned_processes_with_env_and_app_root_cwd"] += 1
                        if is_python:
                            out["python_processes_with_passenger_root_env_and_app_root_cwd"] += 1
                if ((env_match or argv["argv_mentions_app_root"]
                     or argv["argv_mentions_passenger_wsgi"])
                        and re.fullmatch(r"/[A-Za-z0-9_./+-]{1,511}", exe)):
                    candidates.add(exe[:512])
                # Require all four signals: owner-scoped process, Passenger's
                # exact app-root environment, exact app-root cwd, the WSGI
                # entrypoint in argv, and argv[0] equal to one exact configured
                # PassengerPython path. The matched path is a directive already
                # extracted from this app's own .htaccess; no arbitrary argv or
                # environment value is emitted.
                if (env_match and cwd == str(APP_ROOT)
                        and argv["argv_mentions_passenger_wsgi"]
                        and argv["argv0_matches_passenger_python"]
                        and argv["argv0_passenger_python_path"] in passenger_python_directives
                        and re.fullmatch(r"/[A-Za-z0-9_./+-]{1,511}", exe)):
                    out["owned_processes_with_full_passenger_identity"] += 1
                    paths.add(exe[:512])
                    configured_paths.add(argv["argv0_passenger_python_path"])
            except (OSError, ValueError, UnicodeError):
                continue
        out["proc_scan_completed"] = True
        out["candidate_worker_executable_paths"] = sorted(candidates)[:8]
        out["worker_executable_paths"] = sorted(paths)[:6]
        out["worker_configured_interpreter_paths"] = sorted(configured_paths)[:6]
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
        "passenger_python_directive_lines": [],
        "passenger_app_root_matches": False,
        "passenger_enabled_on": False,
        "cpanel_virtualenv_root_present": False,
        "cpanel_virtualenv_roots_present": [],
        "cpanel_virtualenv_candidates": [],
        "proc_scan_completed": False,
        "owned_processes_scanned": 0,
        "python_processes_with_app_root_cwd": 0,
        "passenger_app_root_env_matches": 0,
        "python_processes_with_passenger_app_root_env": 0,
        "python_processes_with_passenger_root_env_and_app_root_cwd": 0,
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
        root_info = APP_ROOT.lstat()
        if (not stat.S_ISDIR(root_info.st_mode) or root_info.st_uid != os.geteuid()
                or root_info.st_mode & 0o022):
            return out
        out["app_root_verified"] = True

        entry = _safe_owned_file(
            APP_ROOT / "passenger_wsgi.py", os.geteuid(), MAX_WSGI_BYTES
        )
        if entry is not None:
            out["entrypoint_present"] = True
            out.update(_static_interpreter_signals(entry))

        htaccess = _safe_owned_file(
            APP_ROOT / ".htaccess", os.geteuid(), 65536
        )
        out.update(_htaccess_signals(htaccess))

        present_roots = []
        for root in VENV_ROOTS:
            try:
                info = root.lstat()
                if (stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
                        and not info.st_mode & 0o022):
                    present_roots.append(str(root))
            except OSError:
                continue
        out["cpanel_virtualenv_roots_present"] = present_roots
        out["cpanel_virtualenv_root_present"] = bool(present_roots)
        out["cpanel_virtualenv_candidates"] = _virtualenv_candidates(os.geteuid())
        out.update(_proc_worker_signals(os.geteuid(), out["passenger_python_directives"]))

        possible_paths = set(out["interpreter_literals"])
        possible_paths.update(out["passenger_python_directives"])
        for item in out["cpanel_virtualenv_candidates"]:
            if item["executable"]:
                possible_paths.add(item["path"])
                if item["resolved_path"]:
                    possible_paths.add(item["resolved_path"])
        resolved_paths = set(possible_paths)
        for candidate in tuple(possible_paths):
            try:
                resolved_paths.add(str(Path(candidate).resolve(strict=True)))
            except OSError:
                continue
        live_paths = set(out["worker_executable_paths"])
        configured_live_paths = set(out["worker_configured_interpreter_paths"])
        out["live_worker_interpreter_proven"] = bool(
            out["owned_processes_with_full_passenger_identity"] > 0
            and configured_live_paths
            and configured_live_paths.issubset(set(out["passenger_python_directives"]))
            and live_paths and live_paths.issubset(resolved_paths)
        )
    except (OSError, KeyError, ValueError):
        pass
    return out


if __name__ == "__main__":
    print(
        "MOJPROP_C128_PASSENGER_WORKER_INTERPRETER_READONLY="
        + json.dumps(report(), sort_keys=True, separators=(",", ":"))
    )
