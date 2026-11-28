#!/usr/bin/env python3
"""C129: read cPanel's documented Passenger runtime settings, without --fix."""
from __future__ import annotations
import json, os
from pathlib import Path
import pwd, re, stat, subprocess

ACCOUNT = "zomorod2"
COMMAND_CANDIDATES = (
    Path("/usr/local/bin/ea-passenger-runtime-applications-settings"),
    Path("/usr/bin/ea-passenger-runtime-applications-settings"),
)
MAX_OUTPUT = 16384
SAFE_PREFIXES = ("/usr/bin/", "/usr/local/bin/", "/opt/cpanel/",
                 "/home/zomorod2/virtualenv/")
PATH_PATTERN = re.compile(r"/(?:[A-Za-z0-9_.+-]+/){1,18}[A-Za-z0-9_.+-]+")

def _safe_python_paths(stdout: bytes) -> list[str]:
    if type(stdout) is not bytes:
        return []
    found = set()
    for line in stdout[:MAX_OUTPUT].decode("utf-8", "replace").splitlines()[:300]:
        if not re.search(r"(?i)python|passenger", line):
            continue
        for candidate in PATH_PATTERN.findall(line[:512]):
            if not re.search(r"python(?:\d+(?:\.\d+)*)?$", candidate, re.I):
                continue
            if candidate.startswith(SAFE_PREFIXES) and not any(
                part in ("", ".", "..") for part in candidate.split("/")[1:]
            ):
                found.add(candidate[:512])
    return sorted(found)[:20]

def inspect() -> dict:
    out = {
        "schema": "mojprop.passenger.runtime_settings.readonly.c129.v1",
        "read_only": True, "owner_identity_verified": False,
        "settings_command_found": False, "settings_command_safe": False,
        "settings_command_completed": False, "settings_command_exit_code": None,
        "settings_stdout_bytes": 0, "settings_stderr_bytes": 0,
        "python_path_candidates": [], "mojprop_virtualenv_path_candidates": [],
        "application_specific_interpreter_proven": False,
        "raw_provider_output_emitted": False, "database_accessed": False,
        "customer_data_accessed": False, "files_modified": False,
        "service_restarted": False, "payment_created": False,
        "email_sent": False, "deployment_authorized": False, "cost_incurred": False,
    }
    try:
        if pwd.getpwuid(os.geteuid()).pw_name != ACCOUNT:
            return out
        out["owner_identity_verified"] = True
        command = next((p for p in COMMAND_CANDIDATES if p.exists()), None)
        if command is None:
            return out
        out["settings_command_found"] = True
        info = command.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022
                or info.st_uid not in (0, os.geteuid())
                or not os.access(command, os.X_OK)):
            return out
        out["settings_command_safe"] = True
        env = {"HOME": "/home/zomorod2", "USER": ACCOUNT, "LOGNAME": ACCOUNT,
               "PATH": "/usr/bin:/usr/local/bin:/bin", "LC_ALL": "C"}
        result = subprocess.run([str(command)], capture_output=True, timeout=15,
                                check=False, env=env, cwd="/home/zomorod2")
        out["settings_command_completed"] = True
        out["settings_command_exit_code"] = int(result.returncode)
        out["settings_stdout_bytes"] = min(len(result.stdout), MAX_OUTPUT + 1)
        out["settings_stderr_bytes"] = min(len(result.stderr), MAX_OUTPUT + 1)
        if result.returncode == 0 and len(result.stdout) <= MAX_OUTPUT:
            paths = _safe_python_paths(result.stdout)
            out["python_path_candidates"] = paths
            out["mojprop_virtualenv_path_candidates"] = [
                p for p in paths if p.startswith(
                    "/home/zomorod2/virtualenv/Saeit-mojprop-"
                ) or p.startswith("/home/zomorod2/virtualenv/Saeit/")
            ]
    except (OSError, ValueError, subprocess.TimeoutExpired, KeyError):
        pass
    return out

if __name__ == "__main__":
    print("MOJPROP_C129_PASSENGER_RUNTIME_SETTINGS_READONLY=" +
          json.dumps(inspect(), sort_keys=True, separators=(",", ":")))
