#!/usr/bin/env python3
"""C131: enumerate only Passenger RPM-owned runtime-settings command paths."""
from __future__ import annotations
import json, os, pwd, re, stat, subprocess
from pathlib import Path

OWNER = "zomorod2"
RPM_CANDIDATES = (Path("/usr/bin/rpm"), Path("/bin/rpm"))
PACKAGES = ("ea-passenger-runtime", "ea-apache24-mod-passenger")
MAX_OUTPUT = 262144
PATH_RE = re.compile(r"/[A-Za-z0-9_.+-]+(?:/[A-Za-z0-9_.+-]+)*\\Z")
NAME_RE = re.compile(r"(?:ea-passenger-runtime-applications-settings|passenger.*settings|applications-settings)(?:\\.[A-Za-z0-9_.+-]+)?$", re.I)

def parse_owned_paths(raw: bytes) -> list[str]:
    if type(raw) is not bytes or len(raw) > MAX_OUTPUT:
        return []
    found = set()
    try:
        lines = raw.decode("utf-8", "strict").splitlines()
    except UnicodeError:
        return []
    for line in lines[:12000]:
        if len(line) > 512 or not PATH_RE.fullmatch(line):
            continue
        if any(part in ("", ".", "..") for part in line.split("/")[1:]):
            continue
        if NAME_RE.search(Path(line).name) and line.startswith(("/usr/", "/opt/cpanel/")):
            found.add(line)
    return sorted(found)[:30]

def _safe_rpm(path: Path, euid: int) -> bool:
    try:
        st = path.lstat()
        return (stat.S_ISREG(st.st_mode) and st.st_uid in (0, euid)
                and not st.st_mode & 0o022 and os.access(path, os.X_OK))
    except OSError:
        return False

def inspect() -> dict:
    out = {
        "schema":"mojprop.passenger_rpm_file_manifest.readonly.c131.v1",
        "read_only":True, "owner_identity_verified":False, "rpm_tool_available":False,
        "package_queries_completed":0, "package_manifest_queries_completed":0,
        "runtime_settings_command_paths":[], "package_file_manifest_overflow":False,
        "application_specific_interpreter_proven":False,
        "database_accessed":False, "customer_data_accessed":False,
        "files_modified":False, "service_restarted":False, "payment_created":False,
        "email_sent":False, "deployment_authorized":False, "cost_incurred":False,
    }
    try:
        if pwd.getpwuid(os.geteuid()).pw_name != OWNER:
            return out
        out["owner_identity_verified"] = True
        rpm = next((p for p in RPM_CANDIDATES if _safe_rpm(p, os.geteuid())), None)
        if rpm is None:
            return out
        out["rpm_tool_available"] = True
        candidates = set()
        for package in PACKAGES:
            try:
                result = subprocess.run([str(rpm), "-ql", package], capture_output=True,
                    timeout=12, check=False,
                    env={"PATH":"/usr/bin:/bin","LC_ALL":"C","HOME":"/home/zomorod2"},
                    cwd="/home/zomorod2")
            except (OSError, subprocess.SubprocessError):
                continue
            out["package_queries_completed"] += 1
            if result.returncode != 0:
                continue
            out["package_manifest_queries_completed"] += 1
            if len(result.stdout) > MAX_OUTPUT:
                out["package_file_manifest_overflow"] = True
                continue
            candidates.update(parse_owned_paths(result.stdout))
        out["runtime_settings_command_paths"] = sorted(candidates)[:30]
    except (OSError, KeyError, ValueError):
        pass
    return out

if __name__ == "__main__":
    print("MOJPROP_C131_PASSENGER_RPM_FILE_MANIFEST_READONLY=" +
          json.dumps(inspect(), sort_keys=True, separators=(",",":")))
