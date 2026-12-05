#!/usr/bin/env python3
"""Owner-gated, one-file MojProp.top static storefront release.

This replaces only the Apache-served /moj-prop/index.html after rendering the
reviewed Django template to static HTML. It never changes .htaccess, Passenger,
the database, checkout flags, DNS, invoices, wallets or payment state.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import stat
import sys
import tempfile

ACCOUNT = "zomorod2"
HOME = Path("/home/zomorod2")
ROOT = HOME / "Saeit-mojprop-candidate-20261122"
# Keep the reviewed template in a private staging directory outside the live
# DocumentRoot. The cPanel checkout does not contain this source file.
SOURCE = HOME / ".mojprop-top-static-release/source/mojprop-top-commercial.html"
TARGET = ROOT / "moj-prop/index.html"
BACKUP_DIR = HOME / ".mojprop-top-static-backups"
BACKUP = BACKUP_DIR / "moj-prop-index-before-commercial-20261205.html"
LOCK = BACKUP_DIR / ".release.lock"

# Read-only live GET and on-host file were byte-identical on 2026-12-05.
ORIGINAL_SHA256 = "a94f2aa42146125386637c6744b861abb386841c48d5c9094a9a3b1ac0fdba4d"
ORIGINAL_SIZE = 53681
# Git blob SHA-1 pins the reviewed source file, including its exact bytes.
SOURCE_GIT_BLOB = "9855e420085c7f6532bcd48eaf1fd2127bf917fe"
CANONICAL = b"https://mojprop.top/"
VARIABLE = b"{{ canonical_url|default:'https://mojprop.top/' }}"
LOAD_TAG = b"{% load static %}"
MAX_BYTES = 200_000


class ReleaseGate(RuntimeError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_blob(data: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + bytes([0]) + data).hexdigest()


def render_static(source: bytes) -> bytes:
    if type(source) is not bytes or len(source) > MAX_BYTES:
        raise ReleaseGate("SOURCE_SIZE_INVALID")
    if git_blob(source) != SOURCE_GIT_BLOB:
        raise ReleaseGate("SOURCE_NOT_REVIEWED_GIT_BLOB")
    if source.count(LOAD_TAG) != 1 or source.count(VARIABLE) != 2:
        raise ReleaseGate("UNEXPECTED_TEMPLATE_BOUNDARIES")
    rendered = source.replace(LOAD_TAG, b"", 1).replace(VARIABLE, CANONICAL)
    if b"{%" in rendered or b"{{" in rendered or b"}}" in rendered:
        raise ReleaseGate("UNRESOLVED_TEMPLATE_SYNTAX")
    lowered = rendered.lower()
    required = (
        b"mojprop.top",
        b"starter30",
        b"9.90",
        b"29.90",
        b"79.90",
        b"direct checkout is not yet released",
        b"/mojprop-starter30-checkout/",
        b"custom-services",
    )
    if not all(token in lowered for token in required):
        raise ReleaseGate("RENDERED_COMMERCIAL_CONTENT_INCOMPLETE")
    if b"manual invoice" in lowered or b"moj-prop-01" in lowered:
        raise ReleaseGate("LEGACY_OR_MANUAL_INVOICE_COPY_PRESENT")
    if not rendered.lstrip().lower().startswith(b"<!doctype html>"):
        raise ReleaseGate("OUTPUT_NOT_HTML_DOCUMENT")
    return rendered


def _safe_dir(path: Path, *, uid: int, mode_mask: int = 0o022) -> None:
    meta = path.lstat()
    if (not stat.S_ISDIR(meta.st_mode) or meta.st_uid != uid
            or meta.st_mode & mode_mask or path.is_symlink()):
        raise ReleaseGate("UNSAFE_DIRECTORY")


def _safe_file(path: Path, *, uid: int, private: bool = False) -> tuple[bytes, os.stat_result]:
    meta = path.lstat()
    if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != uid
            or meta.st_nlink != 1 or path.is_symlink()
            or meta.st_mode & 0o022 or (private and meta.st_mode & 0o077)
            or meta.st_size > MAX_BYTES):
        raise ReleaseGate("UNSAFE_FILE_IDENTITY_OR_MODE")
    fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        opened = os.fstat(fd)
        if opened.st_ino != meta.st_ino or opened.st_dev != meta.st_dev:
            raise ReleaseGate("FILE_CHANGED_DURING_OPEN")
        chunks = []
        while True:
            block = os.read(fd, 65536)
            if not block:
                break
            chunks.append(block)
        data = b"".join(chunks)
    finally:
        os.close(fd)
    if len(data) != meta.st_size:
        raise ReleaseGate("FILE_CHANGED_DURING_READ")
    return data, meta


def _ensure_backup_dir(path: Path, uid: int) -> None:
    parent = path.parent
    _safe_dir(parent, uid=uid)
    if not path.exists():
        path.mkdir(mode=0o700)
    _safe_dir(path, uid=uid, mode_mask=0o077)


def _paths(source: Path, target: Path, backup: Path, uid: int, *, need_backup: bool) -> None:
    _safe_dir(HOME, uid=uid)
    _safe_dir(source.parent.parent, uid=uid)
    _safe_dir(source.parent.parent.parent, uid=uid)
    _safe_dir(source.parent, uid=uid)
    _safe_dir(target.parent.parent, uid=uid)
    _safe_dir(target.parent, uid=uid)
    if need_backup:
        _ensure_backup_dir(backup.parent, uid)


def _atomic_replace(target: Path, payload: bytes, expected_sha: str, *, uid: int) -> None:
    current, old_meta = _safe_file(target, uid=uid)
    if sha256(current) != expected_sha:
        raise ReleaseGate("TARGET_CHANGED_SINCE_PREFLIGHT")
    fd, temp_name = tempfile.mkstemp(prefix=".mojprop-top-release-", dir=str(target.parent))
    temp = Path(temp_name)
    try:
        os.fchmod(fd, stat.S_IMODE(old_meta.st_mode))
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        latest, latest_meta = _safe_file(target, uid=uid)
        if (sha256(latest) != expected_sha or latest_meta.st_ino != old_meta.st_ino
                or latest_meta.st_mtime_ns != old_meta.st_mtime_ns):
            raise ReleaseGate("TARGET_RACE_BEFORE_SWAP")
        os.replace(temp, target)
        dirfd = os.open(str(target.parent), os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
        installed, installed_meta = _safe_file(target, uid=uid)
        if (sha256(installed) != sha256(payload)
                or stat.S_IMODE(installed_meta.st_mode) != stat.S_IMODE(old_meta.st_mode)):
            raise ReleaseGate("POST_SWAP_VERIFICATION_FAILED")
    finally:
        if temp.exists():
            temp.unlink()


def transact(mode: str, *, source: Path = SOURCE, target: Path = TARGET,
             backup: Path = BACKUP, uid: int | None = None) -> dict:
    if mode not in {"preflight", "apply", "rollback"}:
        raise ReleaseGate("UNKNOWN_MODE")
    uid = os.geteuid() if uid is None else uid
    if pwd.getpwuid(uid).pw_name != ACCOUNT:
        raise ReleaseGate("WRONG_TENANT_ACCOUNT")
    _paths(source, target, backup, uid, need_backup=(mode != "preflight"))
    source_bytes, _ = _safe_file(source, uid=uid)
    rendered = render_static(source_bytes)
    current, _ = _safe_file(target, uid=uid)
    current_sha = sha256(current)
    rendered_sha = sha256(rendered)

    if mode == "preflight":
        if current_sha != ORIGINAL_SHA256 or len(current) != ORIGINAL_SIZE:
            raise ReleaseGate("LIVE_TARGET_NOT_EXACT_AUDITED_ORIGINAL")
        return {"mode": mode, "writes": False, "status": "ready",
                "original_sha256": ORIGINAL_SHA256, "rendered_sha256": rendered_sha,
                "rendered_bytes": len(rendered)}

    if os.environ.get("MOJPROP_TOP_STATIC_OWNER_APPROVED") != "static-only-approved":
        raise ReleaseGate("EXPLICIT_PER_RELEASE_APPROVAL_MISSING")

    lockfd = os.open(str(backup.parent / LOCK.name),
                     os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        lock_meta = os.fstat(lockfd)
        if (not stat.S_ISREG(lock_meta.st_mode) or lock_meta.st_uid != uid
                or lock_meta.st_mode & 0o077 or lock_meta.st_nlink != 1):
            raise ReleaseGate("UNSAFE_RELEASE_LOCK")
        fcntl.flock(lockfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        current, _ = _safe_file(target, uid=uid)
        current_sha = sha256(current)
        if mode == "apply":
            if current_sha != ORIGINAL_SHA256 or len(current) != ORIGINAL_SIZE:
                raise ReleaseGate("LIVE_TARGET_NOT_EXACT_AUDITED_ORIGINAL")
            if backup.exists() or backup.is_symlink():
                saved, saved_meta = _safe_file(backup, uid=uid, private=True)
                if sha256(saved) != ORIGINAL_SHA256 or saved_meta.st_mode & 0o077:
                    raise ReleaseGate("EXISTING_BACKUP_NOT_EXACT_PRIVATE")
            else:
                fd = os.open(str(backup), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(current)
                    stream.flush()
                    os.fsync(stream.fileno())
                saved, saved_meta = _safe_file(backup, uid=uid, private=True)
                if sha256(saved) != ORIGINAL_SHA256:
                    raise ReleaseGate("BACKUP_VERIFICATION_FAILED")
            _atomic_replace(target, rendered, ORIGINAL_SHA256, uid=uid)
            return {"mode": mode, "writes": True, "status": "installed",
                    "sha256": rendered_sha, "backup_sha256": ORIGINAL_SHA256}
        if current_sha == ORIGINAL_SHA256:
            return {"mode": mode, "writes": False, "status": "already_original"}
        if current_sha != rendered_sha:
            raise ReleaseGate("ROLLBACK_REFUSES_UNKNOWN_TARGET")
        saved, saved_meta = _safe_file(backup, uid=uid, private=True)
        if sha256(saved) != ORIGINAL_SHA256 or saved_meta.st_mode & 0o077:
            raise ReleaseGate("ROLLBACK_BACKUP_INVALID")
        _atomic_replace(target, saved, rendered_sha, uid=uid)
        return {"mode": mode, "writes": True, "status": "original_restored",
                "sha256": ORIGINAL_SHA256}
    finally:
        os.close(lockfd)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: mojprop_top_static_atomic_release.py preflight|apply|rollback")
    try:
        result = transact(sys.argv[1])
    except (OSError, KeyError, ReleaseGate, BlockingIOError) as exc:
        raise SystemExit("MOJPROP_TOP_STATIC_SAFE_ABORT_" + type(exc).__name__) from None
    print("MOJPROP_TOP_STATIC_STATE=" + json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
