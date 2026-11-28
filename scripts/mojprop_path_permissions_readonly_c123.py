#!/usr/bin/env python3
"""C123: read-only ownership/mode classification for the verified MojProp app root."""
from __future__ import annotations
import json, os, pwd, stat
from pathlib import Path

APP_ROOT = Path("/home/zomorod2/Saeit-mojprop-candidate-20261122")
PATHS = {
    "home_parent": Path("/home"),
    "owner_home": Path("/home/zomorod2"),
    "mojprop_app_root": APP_ROOT,
    "mojprop_core": APP_ROOT / "core",
    "mojprop_core_management": APP_ROOT / "core/management",
    "mojprop_core_commands": APP_ROOT / "core/management/commands",
    "mojprop_config": APP_ROOT / "config",
    "mojprop_prop_firm": APP_ROOT / "prop_firm",
}

def classify(path: Path, euid: int) -> dict:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {"state":"missing"}
    except OSError:
        return {"state":"unavailable"}
    is_dir = stat.S_ISDIR(info.st_mode)
    symlink = stat.S_ISLNK(info.st_mode)
    writable = bool(info.st_mode & 0o022)
    owner = info.st_uid == euid
    reasons=[]
    if symlink: reasons.append("symlink")
    if not is_dir: reasons.append("not_directory")
    if not owner: reasons.append("owner_differs")
    if writable: reasons.append("group_or_world_writable")
    return {
        "state":"inspected",
        "directory":is_dir,
        "symlink":symlink,
        "owner_matches_effective_user":owner,
        "group_or_world_writable":writable,
        "mode_octal":format(stat.S_IMODE(info.st_mode),"04o"),
        "safe_for_c118_policy":bool(is_dir and not symlink and owner and not writable),
        "reasons":reasons,
    }

def report() -> dict:
    out={"schema":"mojprop.path_permissions.readonly.c123.v1","read_only":True,
         "target_app_root":str(APP_ROOT),
         "owner_identity_verified":False,"effective_user_is_zomorod2":False,
         "paths":{},"customer_data_accessed":False,"file_contents_read":False,
         "database_accessed":False,"files_modified":False,"payment_created":False,
         "email_sent":False,"deployment_authorized":False}
    try:
        name=pwd.getpwuid(os.geteuid()).pw_name
        out["effective_user_is_zomorod2"]=(name=="zomorod2")
        out["owner_identity_verified"]=out["effective_user_is_zomorod2"]
        if not out["owner_identity_verified"]: return out
        out["paths"]={key:classify(path,os.geteuid()) for key,path in PATHS.items()}
    except (OSError,KeyError):
        pass
    return out

if __name__=="__main__":
    print("MOJPROP_C123_PATH_PERMISSIONS_READONLY="+json.dumps(report(),sort_keys=True,separators=(",",":")))
