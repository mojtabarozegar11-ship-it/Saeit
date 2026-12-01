"""Fail-closed server-side TRON TIP-191 v2 signature recovery via pinned TronWeb."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


_MAX_MESSAGE_CHARS = 1800
_MAX_SIGNATURE_CHARS = 132
_TIMEOUT_SECONDS = 5


def recover_tron_v2_signer(message: str, signature: str) -> str:
    """Recover the Base58 signer for the exact plaintext signed by signMessageV2.

    This is identity proof only. It makes no chain request, issues no invoice,
    consumes no nonce, and never handles private keys.
    """
    if type(message) is not str or not message or len(message) > _MAX_MESSAGE_CHARS:
        raise ValueError("invalid TRON wallet proof message")
    if (
        type(signature) is not str
        or len(signature) != _MAX_SIGNATURE_CHARS
        or not signature.startswith("0x")
        or any(ch not in "0123456789abcdefABCDEF" for ch in signature[2:])
    ):
        raise ValueError("invalid TRON wallet proof signature")

    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js runtime unavailable for TRON v2 signature recovery")
    node_path = Path(node).resolve()
    root = Path(__file__).resolve().parents[1]
    script = root / "tools" / "tron-wallet-verifier" / "verify-message-v2.mjs"
    if not script.is_file():
        raise RuntimeError("pinned TRON signature verifier is missing")

    payload = json.dumps(
        {"message": message, "signature": signature},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    env = {
        "PATH": str(node_path.parent),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }
    try:
        completed = subprocess.run(
            [str(node_path), str(script)],
            input=payload,
            text=True,
            capture_output=True,
            check=False,
            timeout=_TIMEOUT_SECONDS,
            cwd=str(root),
            env=env,
            shell=False,
            close_fds=True,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("TRON signature verifier could not complete") from exc

    if completed.returncode != 0:
        raise ValueError("TRON signature verification rejected")
    if len(completed.stdout) > 1024 or completed.stderr:
        raise RuntimeError("TRON signature verifier returned unexpected output")
    try:
        result = json.loads(completed.stdout)
    except (TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("TRON signature verifier returned malformed output") from exc
    address = result.get("address") if type(result) is dict else None
    if type(address) is not str or len(address) != 34 or not address.startswith("T"):
        raise ValueError("TRON signature verifier returned an invalid signer")
    return address
