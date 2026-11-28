#!/usr/bin/env python3
"""C130: read-only cPanel Passenger package and system-default provenance.

This checks whether the documented runtime package exists and reads only
cPanel's fixed system-wide Passenger Python setting files. A global default
is explicitly never treated as proof of MojProp's per-application worker.
"""
from __future__ import annotations
import json, os, pwd, re, stat, subprocess
from pathlib import Path

OWNER = "zomorod2"
PACKAGE_TOOL_CANDIDATES = (Path("/usr/bin/rpm"), Path("/bin/rpm"))
PACKAGE_NAMES = ("ea-passenger-runtime", "ea-apache24-mod-passenger")
SETTING_FILES = (
    Path("/etc/cpanel/ea4/passenger.python"),
    Path("/etc/cpanel/ea4/passenger.python.system-default"),
)
SAFE_PREFIXES = ("/usr/bin/", "/usr/local/bin/", "/opt/cpanel/ea-python",
                 "/home/zomorod2/virtualenv/")
PATH_RE = re.compile(r"/[A-Za-z0-9_.+-]+(?:/[A-Za-z0-9_.+-]+)*\\Z")

def parse_setting(raw: bytes) -> str | None:
    if type(raw) is not bytes or not 0 < len(raw) <= 1024:
        return None
    try:
        value = raw.decode("ascii").strip()
    except UnicodeError:
        return None
    if not PATH_RE.fullmatch(value) or any(p in ("", ".", "..") for p in value.split("/")[1:]):
        return None
    if not value.startswith(SAFE_PREFIXES):
        return None
    return value

def _safe_tool(path: Path, euid: int) -> bool:
    try:
        st = path.lstat()
        return (stat.S_ISREG(st.st_mode) and st.st_uid in (0, euid)
                and not st.st_mode & 0o022 and os.access(path, os.X_OK))
    except OSError:
        return False

def _package_installed(rpm: Path, package: str) -> bool | None:
    try:
        result = subprocess.run([str(rpm), "-q", "--quiet", package],
            capture_output=True, timeout=8, check=False,
            env={"PATH":"/usr/bin:/bin", "LC_ALL":"C", "HOME":"/home/zomorod2"},
            cwd="/home/zomorod2")
        if result.returncode == 0:
            return True
        if result.returncode == 1:
            return False
    except (OSError, subprocess.SubprocessError):
        pass
    return None

def _setting(path: Path, euid: int) -> dict:
    result = {"path":str(path), "present":False, "safe":False,
              "configured_interpreter_candidate":None, "target_executable":False}
    try:
        st = path.lstat()
        result["present"] = True
        if not (stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode)):
            return result
        if stat.S_ISLNK(st.st_mode):
            target = path.resolve(strict=True)
            target_st = target.stat()
            if target_st.st_uid not in (0, euid) or target_st.st_mode & 0o022:
                return result
        else:
            if st.st_uid not in (0, euid) or st.st_mode & 0o022:
                return result
            target = path
        raw = path.read_bytes()
        candidate = parse_setting(raw)
        result["safe"] = True
        result["configured_interpreter_candidate"] = candidate
        if candidate:
            executable = Path(candidate)
            try:
                resolved = executable.resolve(strict=True)
                target_st = resolved.stat()
                result["target_executable"] = (
                    stat.S_ISREG(target_st.st_mode) and os.access(resolved, os.X_OK)
                    and not target_st.st_mode & 0o022)
            except OSError:
                pass
    except OSError:
        pass
    return result

def inspect() -> dict:
    out = {
        "schema":"mojprop.passenger_package_defaults.readonly.c130.v1",
        "read_only":True, "owner_identity_verified":False,
        "rpm_tool_available":False, "runtime_package_installed":None,
        "passenger_module_package_installed":None, "settings_files":[],
        "global_default_is_per_app_proof":False,
        "application_specific_interpreter_proven":False,
        "database_accessed":False, "customer_data_accessed":False,
        "files_modified":False, "service_restarted":False,
        "payment_created":False, "email_sent":False,
        "deployment_authorized":False, "cost_incurred":False,
    }
    try:
        if pwd.getpwuid(os.geteuid()).pw_name != OWNER:
            return out
        out["owner_identity_verified"] = True
        rpm = next((p for p in PACKAGE_TOOL_CANDIDATES if _safe_tool(p, os.geteuid())), None)
        if rpm:
            out["rpm_tool_available"] = True
            out["runtime_package_installed"] = _package_installed(rpm, PACKAGE_NAMES[0])
            out["passenger_module_package_installed"] = _package_installed(rpm, PACKAGE_NAMES[1])
        out["settings_files"] = [_setting(p, os.geteuid()) for p in SETTING_FILES]
    except (OSError, KeyError, ValueError):
        pass
    return out

if __name__ == "__main__":
    print("MOJPROP_C130_PASSENGER_PACKAGE_DEFAULTS_READONLY=" +
          json.dumps(inspect(), sort_keys=True, separators=(",",":")))
