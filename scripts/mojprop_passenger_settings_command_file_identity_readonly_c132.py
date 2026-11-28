#!/usr/bin/env python3
"""C132: inspect only the fixed Passenger settings command's file identity."""
from __future__ import annotations
import json, os, pwd, stat
from pathlib import Path

ACCOUNT = "zomorod2"
COMMAND = Path("/usr/local/bin/ea-passenger-runtime-applications-settings")
ALLOWED_TARGET_PREFIXES = ("/usr/local/", "/usr/bin/", "/opt/cpanel/")

def classify(command: Path, euid: int) -> dict:
    result = {"path_present": False, "is_symlink": False, "link_owner_safe": False,
              "target_resolved": False, "target_path": None, "target_regular": False,
              "target_owner_safe": False, "target_not_group_world_writable": False,
              "target_executable": False, "command_safe_to_execute": False}
    try:
        link = command.lstat()
        result["path_present"] = True
        result["is_symlink"] = stat.S_ISLNK(link.st_mode)
        result["link_owner_safe"] = link.st_uid in (0, euid) and not link.st_mode & 0o022
        target = command.resolve(strict=True)
        result["target_resolved"] = True
        target_s = target.as_posix()
        if target_s.startswith(ALLOWED_TARGET_PREFIXES):
            result["target_path"] = target_s
        st = target.stat()
        result["target_regular"] = stat.S_ISREG(st.st_mode)
        result["target_owner_safe"] = st.st_uid == 0
        result["target_not_group_world_writable"] = not bool(st.st_mode & 0o022)
        result["target_executable"] = os.access(target, os.X_OK)
        result["command_safe_to_execute"] = bool(
            result["target_path"] and result["target_regular"]
            and result["target_owner_safe"] and result["target_not_group_world_writable"]
            and result["target_executable"]
            and (not result["is_symlink"] or result["link_owner_safe"])
        )
    except OSError:
        pass
    return result

def inspect() -> dict:
    out = {"schema":"mojprop.passenger_settings_command_file_identity.readonly.c132.v1",
           "read_only":True, "owner_identity_verified":False, **classify(COMMAND, os.geteuid()),
           "command_executed":False, "database_accessed":False, "customer_data_accessed":False,
           "files_modified":False, "service_restarted":False, "payment_created":False,
           "email_sent":False, "deployment_authorized":False, "cost_incurred":False}
    try:
        out["owner_identity_verified"] = pwd.getpwuid(os.geteuid()).pw_name == ACCOUNT
        if not out["owner_identity_verified"]:
            out.update(classify(Path("/nonexistent/mojprop-command"), os.geteuid()))
    except (OSError, KeyError):
        pass
    return out

if __name__ == "__main__":
    print("MOJPROP_C132_PASSENGER_SETTINGS_COMMAND_FILE_IDENTITY_READONLY=" +
          json.dumps(inspect(), sort_keys=True, separators=(",", ":")))
