#!/usr/bin/env python3
"""Read-only cPanel UAPI inventory: determine whether a MojProp DB exists.

Uses only Mysql::list_databases. Never prints database names, credentials,
paths, UAPI raw output, table names or customer data. No DB connection,
SQL query, file write, DDL, backup, restore or production change.
"""
from __future__ import annotations

import hashlib
import json
import os
import pwd
import re
import stat
import subprocess

ACCOUNT = "zomorod2"
UAPI = "/usr/bin/uapi"
NAME = re.compile(r"^[A-Za-z0-9_]{1,64}$")
MAX_OUTPUT = 65536
MAX_ROWS = 500


def summarize_rows(rows):
    if type(rows) is not list or len(rows) > MAX_ROWS:
        return {"schema_recognized": False, "reason": "INVALID_DATABASE_LIST"}
    tokens = []
    sizes = []
    for row in rows:
        if type(row) is not dict:
            return {"schema_recognized": False, "reason": "INVALID_DATABASE_ROW"}
        name = row.get("database")
        if type(name) is not str or not NAME.fullmatch(name):
            return {"schema_recognized": False, "reason": "INVALID_DATABASE_IDENTIFIER"}
        normalized = name.casefold().replace("_", "").replace("-", "")
        if "mojprop" in normalized:
            token = hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]
            raw_size = row.get("disk_usage")
            size = None
            if type(raw_size) is int and not isinstance(raw_size, bool) and raw_size >= 0:
                size = raw_size
            elif type(raw_size) is str and raw_size.isdecimal():
                size = int(raw_size)
            tokens.append(token)
            sizes.append(size)
    return {
        "schema_recognized": True,
        "database_count": len(rows),
        "mojprop_candidate_count": len(tokens),
        "candidate_name_sha256_prefixes": sorted(tokens),
        "candidate_size_bytes": sizes,
        "candidate_size_complete": all(x is not None for x in sizes),
        "no_database_names_disclosed": True,
    }


def inspect():
    out = {
        "schema": "mojprop.cpanel.database_catalog.readonly.v1",
        "read_only": True,
        "account_identity_verified": False,
        "uapi_binary_verified": False,
        "uapi_query_completed": False,
        "database_catalog_recognized": False,
        "database_count": 0,
        "mojprop_candidate_count": 0,
        "candidate_name_sha256_prefixes": [],
        "candidate_size_bytes": [],
        "candidate_size_complete": False,
        "no_database_names_disclosed": True,
        "no_database_credentials_read": True,
        "no_database_connection_opened": True,
        "no_application_rows_read": True,
        "sql_changes": 0,
        "files_created": 0,
        "files_deleted": 0,
        "backup_or_restore_performed": False,
        "production_release_authorized": False,
        "cost_incurred": False,
        "error_category": None,
    }
    try:
        if pwd.getpwuid(os.geteuid()).pw_name != ACCOUNT:
            raise PermissionError("WRONG_CPANEL_ACCOUNT")
        out["account_identity_verified"] = True
        st = os.lstat(UAPI)
        if (not stat.S_ISREG(st.st_mode) or st.st_mode & 0o022
                or st.st_uid not in (0, os.geteuid())):
            raise PermissionError("UAPI_BINARY_NOT_SAFE")
        out["uapi_binary_verified"] = True
        env = {
            "LC_ALL": "C",
            "PATH": "/usr/bin:/bin:/usr/local/bin",
            "HOME": "/home/zomorod2",
            "USER": ACCOUNT,
            "LOGNAME": ACCOUNT,
        }
        proc = subprocess.run(
            [UAPI, "--output=json", "Mysql", "list_databases"],
            capture_output=True,
            timeout=30,
            check=False,
            env=env,
        )
        if proc.returncode != 0:
            raise RuntimeError("UAPI_QUERY_FAILED")
        if not 0 < len(proc.stdout) <= MAX_OUTPUT:
            raise RuntimeError("UAPI_OUTPUT_SIZE_INVALID")
        parsed = json.loads(proc.stdout)
        if type(parsed) is not dict:
            raise ValueError("UAPI_ENVELOPE_INVALID")
        result = parsed.get("result")
        if (type(result) is not dict or result.get("status") != 1
                or type(result.get("data")) is not list):
            raise ValueError("UAPI_SCHEMA_UNRECOGNIZED")
        summary = summarize_rows(result["data"])
        if not summary["schema_recognized"]:
            raise ValueError(summary["reason"])
        out.update(summary)
        out["database_catalog_recognized"] = True
        out["uapi_query_completed"] = True
        out["error_category"] = "NONE"
    except subprocess.TimeoutExpired:
        out["error_category"] = "UAPI_TIMEOUT"
    except PermissionError as exc:
        out["error_category"] = str(exc)
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        out["error_category"] = str(exc)[:80]
    return out


if __name__ == "__main__":
    print("MOJPROP_CPANEL_DATABASE_CATALOG_READONLY=" +
          json.dumps(inspect(), sort_keys=True, separators=(",", ":")), flush=True)
