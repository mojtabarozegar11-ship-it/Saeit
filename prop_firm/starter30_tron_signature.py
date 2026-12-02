"""Offline TRON TIP-191 signature recovery through pinned TronWeb.

No RPC, private key, shell, or signature/message logging is used.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from services.mpw_trx_merchant_binding import validate_tron_recipient


class TronSignatureUnavailable(RuntimeError):
    """The pinned local cryptographic verifier is unavailable or invalid."""


def recover_tron_signer(message: str, signature: str) -> str:
    if type(message) is not str or not 1 <= len(message) <= 1800:
        raise TronSignatureUnavailable("invalid signed message")
    if type(signature) is not str or re.fullmatch(r"0x[a-fA-F0-9]{130}", signature) is None:
        raise TronSignatureUnavailable("invalid signature encoding")

    node = shutil.which("node")
    package_dir = Path(__file__).resolve().with_name("tron_signature_verifier")
    script = package_dir / "verify.mjs"
    module_entry = package_dir / "node_modules" / "tronweb" / "package.json"
    if not node or not script.is_file() or not module_entry.is_file():
        raise TronSignatureUnavailable("pinned local TronWeb verifier is not installed")

    safe_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "LANG": "C.UTF-8",
        "NODE_ENV": "production",
    }
    try:
        completed = subprocess.run(
            [node, str(script)],
            input=json.dumps(
                {"message": message, "signature": signature},
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            text=True,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=str(package_dir),
            env=safe_env,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TronSignatureUnavailable("local TRON signature verifier unavailable") from exc
    if completed.returncode != 0 or len(completed.stdout) > 256:
        raise TronSignatureUnavailable("TRON signature recovery failed")
    try:
        result = json.loads(completed.stdout)
        address = result["address"]
        if type(address) is not str:
            raise ValueError("invalid address type")
        return validate_tron_recipient(address)
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise TronSignatureUnavailable("TRON verifier returned invalid output") from exc
