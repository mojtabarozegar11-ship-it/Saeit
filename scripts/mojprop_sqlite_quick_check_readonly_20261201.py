#!/usr/bin/env python3
"""Read-only, bounded SQLite quick_check for two fixed VPS backup candidates.

Opens only the two pinned regular files using SQLite URI mode=ro&immutable=1.
No copy, extraction, temporary file, journal, database write, row-data query,
or production service interaction is performed. Metadata output is bounded.
"""
from __future__ import annotations

import hashlib
import json
import os
import pwd
import sqlite3
import stat
import time
from pathlib import Path
from urllib.parse import quote

ROOT = Path("/home/githubops/factory-runtime/operations/backups")
MAX_SECONDS_PER_DB = 300
EXPECTED = (
    ("master-before-20261105T154953Z.sqlite3",
     1_408_634_880,
     "a9fd2175f9ace1a81d67cf7145e54b8621fd44cc06b0b2739bdc9345e21750e2"),
    ("master-before-20261105T210434Z.sqlite3",
     1_408_634_880,
     "402c16b67d430132701435eb4b3f79de88cd5c2479bb07c741c6674708a931be"),
)
MAGIC = b"SQLite format 3\x00"
BLOCK = 2 * 1024 * 1024


def _identity(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _sha256_fd(fd, expected_size, deadline):
    digest = hashlib.sha256()
    total = 0
    with os.fdopen(os.dup(fd), "rb", buffering=0) as stream:
        if stream.read(16) != MAGIC:
            raise ValueError("SQLITE_HEADER_INVALID")
        stream.seek(0)
        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError("HASH_DEADLINE")
            chunk = stream.read(BLOCK)
            if not chunk:
                break
            total += len(chunk)
            if total > expected_size:
                raise ValueError("SOURCE_SIZE_CHANGED")
            digest.update(chunk)
    if total != expected_size:
        raise ValueError("SOURCE_SIZE_CHANGED")
    return digest.hexdigest()


def inspect_one(name, expected_size, expected_digest):
    started = time.monotonic()
    deadline = started + MAX_SECONDS_PER_DB
    path = ROOT / name
    before = path.lstat()
    if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
            or before.st_uid != os.geteuid()):
        raise ValueError("SOURCE_NOT_OWNER_CONTROLLED_REGULAR_FILE")
    if before.st_size != expected_size:
        raise ValueError("SOURCE_SIZE_MISMATCH")
    if any((ROOT / (name + suffix)).exists()
           for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("SQLITE_SIDECAR_PRESENT")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        opened = os.fstat(fd)
        if _identity(opened) != _identity(before):
            raise ValueError("SOURCE_CHANGED_BEFORE_HASH")
        actual_digest = _sha256_fd(fd, expected_size, deadline)
        if actual_digest != expected_digest:
            raise ValueError("SOURCE_SHA256_MISMATCH")
        if _identity(os.fstat(fd)) != _identity(opened):
            raise ValueError("SOURCE_CHANGED_DURING_HASH")

        # Keep the no-follow descriptor open for SQLite; /proc/self/fd binds
        # SQLite to this already-verified inode rather than reopening the path.
        uri = f"file:/proc/self/fd/{fd}?mode=ro&immutable=1"
        connection = sqlite3.connect(uri, uri=True, timeout=2.0)
        try:
            connection.execute("PRAGMA query_only=ON")
            connection.set_progress_handler(
                lambda: 1 if time.monotonic() >= deadline else 0, 10000
            )
            def pragma_int(sql):
                row = connection.execute(sql).fetchone()
                if not row or type(row[0]) is not int:
                    raise ValueError("SQLITE_METADATA_INVALID")
                return row[0]

            metadata = {
                "application_id": pragma_int("PRAGMA application_id"),
                "user_version": pragma_int("PRAGMA user_version"),
                "page_count": pragma_int("PRAGMA page_count"),
                "page_size": pragma_int("PRAGMA page_size"),
                "freelist_count": pragma_int("PRAGMA freelist_count"),
            }
            rows = connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                "ORDER BY name LIMIT 201"
            ).fetchall()
            if len(rows) > 200:
                raise ValueError("TABLE_METADATA_LIMIT_EXCEEDED")
            table_names = [r[0] for r in rows if type(r[0]) is str]
            if len(table_names) != len(rows):
                raise ValueError("TABLE_METADATA_INVALID")
            quick_rows = connection.execute("PRAGMA quick_check").fetchmany(11)
            quick = [r[0] for r in quick_rows if r and type(r[0]) is str]
            if not quick or len(quick) > 10:
                raise ValueError("QUICK_CHECK_ERROR_OUTPUT_LIMIT")
            if quick != ["ok"]:
                raise ValueError("SQLITE_QUICK_CHECK_FAILED")
            if time.monotonic() >= deadline:
                raise TimeoutError("SQLITE_CHECK_DEADLINE")
        finally:
            connection.close()

        after_fd = os.fstat(fd)
        after_path = path.lstat()
        if (_identity(after_fd) != _identity(opened)
                or _identity(after_path) != _identity(opened)):
            raise ValueError("SOURCE_CHANGED_DURING_CHECK")
        return {
            "file_token": hashlib.sha256(name.encode()).hexdigest()[:16],
            "size_bytes": expected_size,
            "sha256_verified": True,
            "sqlite_quick_check": "ok",
            "sqlite_metadata": metadata,
            "user_table_count": len(table_names),
            "user_table_names": table_names,
            "source_unchanged": True,
            "elapsed_seconds": round(time.monotonic() - started, 2),
        }
    finally:
        os.close(fd)


def main():
    out = {
        "schema": "mojprop.sqlite.quick_check.readonly.v1",
        "read_only": True,
        "sqlite_uri_mode": "ro&immutable=1",
        "query_only_enabled": True,
        "customer_rows_read": False,
        "files_created": 0,
        "files_deleted": 0,
        "production_services_touched": False,
        "production_release_authorized": False,
        "snapshots": [],
        "all_checks_passed": False,
        "error_category": None,
    }
    try:
        if pwd.getpwuid(os.geteuid()).pw_name != "githubops":
            raise PermissionError("WRONG_ACCOUNT")
        root_stat = ROOT.lstat()
        if (not stat.S_ISDIR(root_stat.st_mode) or ROOT.is_symlink()
                or root_stat.st_uid != os.geteuid()):
            raise PermissionError("BACKUP_ROOT_NOT_OWNER_CONTROLLED")
        for item in EXPECTED:
            out["snapshots"].append(inspect_one(*item))
        out["all_checks_passed"] = len(out["snapshots"]) == 2
        out["error_category"] = "NONE"
    except TimeoutError as exc:
        out["error_category"] = str(exc)
    except PermissionError as exc:
        out["error_category"] = str(exc)
    except (OSError, sqlite3.Error, ValueError) as exc:
        out["error_category"] = str(exc)[:80]
    return out


if __name__ == "__main__":
    print("MOJPROP_SQLITE_QUICK_CHECK_READONLY=" +
          json.dumps(main(), sort_keys=True, separators=(",", ":")), flush=True)
