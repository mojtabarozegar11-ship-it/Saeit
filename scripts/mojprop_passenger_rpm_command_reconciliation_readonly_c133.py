#!/usr/bin/env python3
"""C133: reconcile the fixed Passenger command path with RPM ownership and verification."""
from __future__ import annotations
import json, os, pwd, re, stat, subprocess
from pathlib import Path

ACCOUNT = "zomorod2"
COMMAND = Path("/usr/local/bin/ea-passenger-runtime-applications-settings")
PARENTS = (Path("/usr"), Path("/usr/local"), Path("/usr/local/bin"))
PACKAGE = "ea-passenger-runtime"

def _run(argv, runner=subprocess.run):
    try:
        p = runner(argv, capture_output=True, text=True, timeout=6, check=False)
        out = (p.stdout or "")[:4096]
        return {"available": True, "returncode": p.returncode, "stdout": out}
    except (OSError, subprocess.TimeoutExpired):
        return {"available": False, "returncode": None, "stdout": ""}

def inspect(command: Path = COMMAND, euid: int | None = None, runner=subprocess.run) -> dict:
    if euid is None:
        euid = os.geteuid()
    out = {
        "schema": "mojprop.passenger_rpm_command_reconciliation.readonly.c133.v1",
        "read_only": True, "owner_identity_verified": False,
        "command_path_present": False, "command_is_symlink": False,
        "command_regular": False, "command_root_owned": False,
        "command_not_group_world_writable": False, "command_executable": False,
        "parent_metadata": [], "rpm_tool_available": False,
        "rpm_owner_query_completed": False, "rpm_owner_package": None,
        "rpm_verify_completed": False, "rpm_verify_target_listed": None,
        "command_file_identity_reconciled": False, "command_executed": False,
        "database_accessed": False, "customer_data_accessed": False,
        "files_modified": False, "service_restarted": False,
        "payment_created": False, "email_sent": False,
        "deployment_authorized": False, "cost_incurred": False
    }
    try:
        out["owner_identity_verified"] = pwd.getpwuid(euid).pw_name == ACCOUNT
    except (KeyError, OSError):
        pass
    try:
        st = command.lstat()
        out["command_path_present"] = True
        out["command_is_symlink"] = stat.S_ISLNK(st.st_mode)
        out["command_regular"] = stat.S_ISREG(st.st_mode)
        out["command_root_owned"] = st.st_uid == 0
        out["command_not_group_world_writable"] = not bool(st.st_mode & 0o022)
        out["command_executable"] = os.access(command, os.X_OK)
    except OSError:
        pass
    for p in PARENTS:
        item = {"path": str(p), "present": False, "directory": False,
                "root_owned": False, "not_group_world_writable": False}
        try:
            st = p.lstat()
            item.update(present=True, directory=stat.S_ISDIR(st.st_mode),
                        root_owned=st.st_uid == 0,
                        not_group_world_writable=not bool(st.st_mode & 0o022))
        except OSError:
            pass
        out["parent_metadata"].append(item)
    # Query only the RPM package name; plain rpm -qf emits name-version-release.arch.
    owner = _run(["rpm", "-qf", "--qf", "%{NAME}\\n", "--", str(command)], runner)
    verify = _run(["rpm", "-V", PACKAGE], runner)
    out["rpm_tool_available"] = owner["available"] or verify["available"]
    if owner["available"]:
        out["rpm_owner_query_completed"] = True
        if owner["returncode"] == 0:
            candidate = owner["stdout"].strip().splitlines()
            if len(candidate) == 1 and re.fullmatch(r"[A-Za-z0-9_.+:-]{1,160}", candidate[0]):
                out["rpm_owner_package"] = candidate[0]
    if verify["available"]:
        out["rpm_verify_completed"] = verify["returncode"] == 0
        lines = verify["stdout"].splitlines()
        out["rpm_verify_target_listed"] = any(
            line.rstrip().endswith(str(command)) for line in lines
        )
    out["command_file_identity_reconciled"] = bool(
        out["owner_identity_verified"] and out["command_path_present"]
        and out["command_regular"] and out["command_root_owned"]
        and out["command_not_group_world_writable"] and out["command_executable"]
        and out["rpm_owner_package"] == PACKAGE and out["rpm_verify_completed"]
        and out["rpm_verify_target_listed"] is False
        and all(x["present"] and x["directory"] and x["root_owned"]
                and x["not_group_world_writable"] for x in out["parent_metadata"])
    )
    return out

if __name__ == "__main__":
    print("MOJPROP_C133_PASSENGER_RPM_COMMAND_RECONCILIATION_READONLY=" +
          json.dumps(inspect(), sort_keys=True, separators=(",", ":")))
