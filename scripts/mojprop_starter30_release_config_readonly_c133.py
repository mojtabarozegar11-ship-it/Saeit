#!/usr/bin/env python3
"""C133: redacted MojProp config and Starter30 release-gate audit.

Reads only an explicit allowlist of non-secret release switches, enum values,
and database URL schemes from known candidate .env files and owner WSGI process
environments. Never returns raw env values, credentials, paths, IDs, or DB data.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import pwd
import re

ACCOUNT = "zomorod2"
MAX_ENV_BYTES = 300_000
MAX_PROC_BYTES = 262_144
MAX_PROCESSES = 4096
HOME = Path("/home/zomorod2")
ROOTS = {
    "DOCROOT": HOME / "Saeit-mojprop-candidate-20261122",
    "RUNTIME": HOME / "Saeit-mojprop-runtime-20261127",
    "LIVE": HOME / "Saeit-mojprop-live-20261127",
    "MAIN": HOME / "Saeit",
    "STAGING": HOME / "Saeit-staging",
}
VENVS = {
    "saeit-staging-3.11": HOME / "virtualenv/Saeit-staging/3.11",
    "mojprop-runtime-3.11": HOME / "virtualenv/Saeit-mojprop-runtime-20261127/3.11",
    "mojprop-live-3.11": HOME / "virtualenv/Saeit-mojprop-live-20261127/3.11",
    "saeit-3.10": HOME / "virtualenv/Saeit/3.10",
}

RELEASE_FLAGS = (
    "MPW_MOJPROP_PRODUCTION_RELEASE_APPROVED",
    "MPW_MOJPROP_TRX_RELEASE_ENABLED",
    "MPW_MOJPROP_TRX_RPC_ATTESTED",
    "MPW_MOJPROP_SELLER_ELIGIBILITY_VERIFIED",
    "MPW_MOJPROP_INVOICE_CUSTODY_VERIFIED",
    "MPW_MOJPROP_REWARD_RESERVE_VERIFIED",
    "MPW_MOJPROP_REWARD_SETTLEMENT_RAIL_VERIFIED",
    "MPW_MOJPROP_DELIVERY_RECOVERY_VERIFIED",
)
PAID_ADMISSION_FLAGS = (
    "MPW_MOJPROP_PAID_RULES_FINALLY_APPROVED",
    "MPW_MOJPROP_WRITTEN_PAID_TERMS_VERIFIED",
    "MPW_MOJPROP_QUALIFIED_PAYOUT_RESERVE_VERIFIED",
    "MPW_MOJPROP_REAL_REWARD_SETTLEMENT_VERIFIED",
)
BUYER_PORTAL_FLAGS = (
    "MPW_MOJPROP_BUYER_PORTAL_APPROVED",
    "MPW_MOJPROP_BUYER_TRANSACTIONAL_EMAIL_APPROVED",
    "MPW_MOJPROP_BUYER_SHARED_RATE_LIMIT_VERIFIED",
    "MPW_MOJPROP_BUYER_DELIVERY_RECOVERY_VERIFIED",
)
EVIDENCE_REFS = (
    "MPW_MOJPROP_PAID_TERMS_EVIDENCE_REF",
    "MPW_MOJPROP_REWARD_RESERVE_EVIDENCE_REF",
    "MPW_MOJPROP_REWARD_SETTLEMENT_EVIDENCE_REF",
)
BOOL_KEYS = set(RELEASE_FLAGS) | set(PAID_ADMISSION_FLAGS) | set(BUYER_PORTAL_FLAGS) | {
    "MPW_MOJPROP_DB_ALIAS_ENABLED",
    "MPW_MOJPROP_SINGLE_RECEIVER_MODE",
    "MPW_MOJPROP_INVOICE_ADDRESS_POOL_VERIFIED",
    "MPW_MOJPROP_PREINVOICE_TRANSACTIONAL_EMAIL_APPROVED",
    "TRADE_EMAIL_ENABLED",
}
ENUM_KEYS = {
    "MPW_MOJPROP_DEPLOYMENT_ENV",
    "MPW_MOJPROP_REWARD_SETTLEMENT_MODE",
}
DB_KEYS = {"DATABASE_URL", "MPW_MOJPROP_DATABASE_URL"}
ALLOW_KEYS = BOOL_KEYS | ENUM_KEYS | DB_KEYS | set(EVIDENCE_REFS)
EVIDENCE_PATTERN = re.compile(r"[A-Za-z0-9._:/-]{16,128}\Z")
TRUE_VALUES = {"true", "1", "yes", "on"}
FALSE_VALUES = {"false", "0", "no", "off"}


def normalize_bool(value: str | None) -> str:
    if value is None or value == "":
        return "unavailable"
    lowered = value.strip().lower()
    if lowered in TRUE_VALUES:
        return "true"
    if lowered in FALSE_VALUES:
        return "false"
    return "invalid"


def normalize_deployment(value: str | None) -> str:
    if not value:
        return "unavailable"
    lowered = value.strip().lower()
    return lowered if lowered in {"production", "staging"} else "other"


def normalize_settlement_mode(value: str | None) -> str:
    if not value:
        return "unavailable"
    lowered = value.strip().lower()
    return lowered if lowered in {"manual_owner", "automatic_provider"} else "other"


def database_scheme(value: str | None, *, default_sqlite: bool = False) -> str:
    if not value:
        return "sqlite-default" if default_sqlite else "unavailable"
    value = value.strip()
    match = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*)://", value)
    if not match:
        return "unrecognized"
    scheme = match.group(1).lower()
    if scheme in {"sqlite", "sqlite3"}:
        return "sqlite"
    if scheme in {"mysql", "mariadb"}:
        return "mysql"
    if scheme in {"postgres", "postgresql", "pgsql"}:
        return "postgresql"
    return "other"


def required_driver(database_kind: str) -> str:
    if database_kind == "mysql":
        return "mysqlclient"
    if database_kind == "postgresql":
        return "psycopg"
    if database_kind in {"sqlite", "sqlite-default"}:
        return "stdlib-sqlite"
    return "unknown"


def clean_env_value(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        value = value[1:-1]
    return value[:8192]


def parse_env_lines(lines) -> dict[str, str]:
    result = {}
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key not in ALLOW_KEYS:
            continue
        result[key] = clean_env_value(value)
    return result


def read_env_allowlist(path: Path, root: Path) -> tuple[str, dict[str, str]]:
    try:
        if (HOME.is_symlink() or root.is_symlink() or not root.is_dir()
                or path.is_symlink() or not path.is_file()):
            return "missing-or-unsafe", {}
        relative = path.relative_to(root)
        current = root
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                return "missing-or-unsafe", {}
        stat = path.stat()
        if stat.st_uid != os.geteuid() or stat.st_size < 0 or stat.st_size > MAX_ENV_BYTES:
            return "ownership-or-size-rejected", {}
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            values = parse_env_lines(handle)
        return "read-allowlisted-values", values
    except (OSError, ValueError):
        return "unavailable", {}


def bool_map(values: dict[str, str], keys) -> dict[str, str]:
    return {key: normalize_bool(values.get(key)) for key in keys}


def evidence_map(values: dict[str, str]) -> dict[str, str]:
    return {
        key: (
            "valid-format"
            if isinstance(values.get(key), str)
            and EVIDENCE_PATTERN.fullmatch(values.get(key, "")) is not None
            else "missing-or-invalid"
        )
        for key in EVIDENCE_REFS
    }


def _all_true(mapped: dict[str, str]) -> bool:
    return bool(mapped) and all(value == "true" for value in mapped.values())


def release_gate(values: dict[str, str]) -> bool:
    db_enabled = normalize_bool(values.get("MPW_MOJPROP_DB_ALIAS_ENABLED")) == "true"
    production = normalize_deployment(values.get("MPW_MOJPROP_DEPLOYMENT_ENV")) == "production"
    flags = bool_map(values, RELEASE_FLAGS)
    return db_enabled and production and _all_true(flags)


def paid_admission_config_gate(values: dict[str, str]) -> bool:
    flags = bool_map(values, PAID_ADMISSION_FLAGS)
    evidence = evidence_map(values)
    mode = normalize_settlement_mode(values.get("MPW_MOJPROP_REWARD_SETTLEMENT_MODE"))
    return (
        _all_true(flags)
        and all(value == "valid-format" for value in evidence.values())
        and mode in {"manual_owner", "automatic_provider"}
    )


def buyer_portal_config_gate(values: dict[str, str]) -> bool:
    return _all_true(bool_map(values, BUYER_PORTAL_FLAGS))


def classify_settings(values: dict[str, str]) -> dict:
    db_alias = normalize_bool(values.get("MPW_MOJPROP_DB_ALIAS_ENABLED"))
    default_db = database_scheme(values.get("DATABASE_URL"), default_sqlite=not bool(values.get("DATABASE_URL")))
    mojprop_db = database_scheme(values.get("MPW_MOJPROP_DATABASE_URL"))
    invoice_pool = normalize_bool(values.get("MPW_MOJPROP_INVOICE_ADDRESS_POOL_VERIFIED"))
    single_receiver = normalize_bool(values.get("MPW_MOJPROP_SINGLE_RECEIVER_MODE"))
    return {
        "deployment_env": normalize_deployment(values.get("MPW_MOJPROP_DEPLOYMENT_ENV")),
        "db_alias_enabled": db_alias,
        "default_database_scheme": default_db,
        "mojprop_database_scheme": mojprop_db,
        "default_database_required_driver": required_driver(default_db),
        "mojprop_database_required_driver": required_driver(mojprop_db),
        "release_flags": bool_map(values, RELEASE_FLAGS),
        "release_gate_open_by_config": release_gate(values),
        "paid_admission_flags": bool_map(values, PAID_ADMISSION_FLAGS),
        "paid_admission_evidence_refs": evidence_map(values),
        "reward_settlement_mode": normalize_settlement_mode(
            values.get("MPW_MOJPROP_REWARD_SETTLEMENT_MODE")
        ),
        "paid_admission_config_gate_open": paid_admission_config_gate(values),
        "buyer_portal_flags": bool_map(values, BUYER_PORTAL_FLAGS),
        "buyer_portal_config_gate_open": buyer_portal_config_gate(values),
        "invoice_pool_verified": invoice_pool,
        "single_receiver_mode": single_receiver,
        "preinvoice_transactional_email_approved": normalize_bool(
            values.get("MPW_MOJPROP_PREINVOICE_TRANSACTIONAL_EMAIL_APPROVED")
        ),
        "trade_email_enabled": normalize_bool(values.get("TRADE_EMAIL_ENABLED")),
        "live_db_schema_gate_evaluated": False,
        "live_migration_lineage_gate_evaluated": False,
        "full_payment_readiness_proven": False,
    }


def _root_label(path: str | None) -> str:
    if not path:
        return "unavailable"
    candidate = path.strip().rstrip("/")
    for name, root in sorted(ROOTS.items(), key=lambda item: len(str(item[1])), reverse=True):
        if candidate == str(root) or candidate.startswith(str(root) + "/"):
            return name.lower()
    return "other"


def _venv_label(value: str | None, path_value: str | None = None) -> str:
    candidates = [value, path_value]
    for candidate in candidates:
        if not candidate:
            continue
        cleaned = candidate.strip().rstrip("/")
        for label, root in sorted(VENVS.items(), key=lambda item: len(str(item[1])), reverse=True):
            if cleaned == str(root) or cleaned.startswith(str(root) + "/"):
                return label
        for part in cleaned.split(":"):
            for label, root in VENVS.items():
                if part == str(root / "bin") or part == str(root):
                    return label
    return "other" if any(candidates) else "unavailable"


def _process_environment(raw: bytes) -> dict[str, str]:
    return parse_env_lines(
        item.decode("utf-8", "replace")
        for item in raw[:MAX_PROC_BYTES].split(b"\x00")
        if b"=" in item
    )


def _is_wsgi_argv(raw: bytes) -> bool:
    return any(
        item.rsplit(b"/", 1)[-1] == b"passenger_wsgi.py"
        for item in raw[:8192].split(b"\x00") if item
    )


def _uid_status(proc_dir: Path) -> bool:
    try:
        status = (proc_dir / "status").read_text(encoding="ascii", errors="ignore")[:8192]
        match = re.search(r"(?m)^Uid:\s+\d+\s+(\d+)", status)
        return bool(match and int(match.group(1)) == os.geteuid())
    except (OSError, ValueError):
        return False


def _driver_metadata(venv_label: str) -> dict[str, str]:
    root = VENVS.get(venv_label)
    if root is None or root.is_symlink() or not root.is_dir():
        return {name: "unavailable" for name in ("Django", "mysqlclient", "psycopg", "djangorestframework")}
    try:
        lib = root / "lib"
        sites = []
        if not lib.is_symlink() and lib.is_dir():
            for child in list(lib.iterdir())[:10]:
                site = child / "site-packages"
                if not child.is_symlink() and site.is_dir() and not site.is_symlink():
                    sites.append(site)
        if not sites:
            return {name: "unavailable" for name in ("Django", "mysqlclient", "psycopg", "djangorestframework")}
        found = {}
        for package in ("Django", "mysqlclient", "psycopg", "djangorestframework"):
            wanted = package.lower().replace("_", "-")
            version = "missing"
            for entry in list(sites[0].iterdir())[:600]:
                if entry.is_symlink() or not entry.is_dir() or not entry.name.lower().endswith(".dist-info"):
                    continue
                metadata = entry / "METADATA"
                if metadata.is_symlink() or not metadata.is_file() or metadata.stat().st_size > 20000:
                    continue
                text = metadata.read_text(encoding="utf-8", errors="replace")
                name_match = re.search(r"(?im)^Name:\s*([^\r\n]+)", text)
                version_match = re.search(r"(?im)^Version:\s*([^\r\n]+)", text)
                if name_match and name_match.group(1).strip().lower().replace("_", "-") == wanted:
                    ver = version_match.group(1).strip() if version_match else ""
                    version = ver if re.fullmatch(r"[A-Za-z0-9.+!_-]{1,48}", ver) else "unparseable"
                    break
            found[package] = version
        return found
    except (OSError, ValueError):
        return {name: "unavailable" for name in ("Django", "mysqlclient", "psycopg", "djangorestframework")}


def _worker_rows() -> list[dict]:
    rows = {}
    try:
        with os.scandir("/proc") as entries:
            pids = [entry.name for entry in entries if entry.name.isdigit()][:MAX_PROCESSES]
    except OSError:
        return []
    for pid in pids:
        proc = Path("/proc") / pid
        if not _uid_status(proc):
            continue
        try:
            argv = (proc / "cmdline").read_bytes()[:8192]
            if not _is_wsgi_argv(argv):
                continue
            cwd = os.readlink(proc / "cwd")
            env = _process_environment((proc / "environ").read_bytes()[:MAX_PROC_BYTES])
            venv = _venv_label(
                env.get("VIRTUAL_ENV") or env.get("PYTHONHOME"),
                env.get("PATH") or env.get("PYTHONPATH"),
            )
            row = {
                "cwd_root": _root_label(cwd),
                "passenger_app_root": _root_label(env.get("PASSENGER_APP_ROOT")),
                "app_group": (
                    "mojprop-domain"
                    if "mojprop.top" in env.get("PASSENGER_APP_GROUP_NAME", "").lower()
                    else "other" if env.get("PASSENGER_APP_GROUP_NAME") else "unavailable"
                ),
                "venv": venv,
                "release_gate_open_by_config": release_gate(env),
                "paid_admission_config_gate_open": paid_admission_config_gate(env),
                "default_database_scheme": database_scheme(
                    env.get("DATABASE_URL"), default_sqlite=not bool(env.get("DATABASE_URL"))
                ),
                "mojprop_database_scheme": database_scheme(env.get("MPW_MOJPROP_DATABASE_URL")),
            }
            key = tuple(sorted(row.items()))
            rows[key] = rows.get(key, 0) + 1
        except (OSError, ValueError, UnicodeError):
            continue
    return [
        {"process_count": count, "worker": dict(row)}
        for row, count in sorted(rows.items())
    ][:16]


def report() -> dict:
    result = {
        "schema": "mojprop.starter30_release_config.readonly.c133.v1",
        "read_only": True,
        "owner_identity_verified": False,
        "candidate_root_reports": [],
        "worker_config_reports": [],
        "raw_env_values_emitted": False,
        "raw_database_urls_emitted": False,
        "credentials_emitted": False,
        "database_contents_read": False,
        "customer_data_read": False,
        "files_modified": False,
        "dependencies_installed": False,
        "passenger_restarted": False,
        "order_created": False,
        "payment_created": False,
        "email_sent": False,
        "network_accessed": False,
        "deployment_authorized": False,
        "cost_incurred": False,
    }
    try:
        if pwd.getpwuid(os.geteuid()).pw_name != ACCOUNT:
            return result
        result["owner_identity_verified"] = True
        for label, root in ROOTS.items():
            state, values = read_env_allowlist(root / ".env", root)
            result["candidate_root_reports"].append({
                "root": label.lower(),
                "env_file_state": state,
                **classify_settings(values),
            })
        for item in _worker_rows():
            worker = item["worker"]
            result["worker_config_reports"].append({
                "process_count": item["process_count"],
                "worker": worker,
                "installed_packages": _driver_metadata(worker["venv"]),
            })
    except (OSError, KeyError, ValueError):
        pass
    return result


if __name__ == "__main__":
    print(
        "MOJPROP_C133_STARTER30_RELEASE_CONFIG_READONLY="
        + json.dumps(report(), sort_keys=True, separators=(",", ":"))
    )
