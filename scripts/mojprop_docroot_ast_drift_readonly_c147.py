#!/usr/bin/env python3
"""C147: redacted AST-structure comparison for the five drifted MojProp modules.

Manifest mode runs in the checked-out PR workspace and emits only a base64
manifest of Python symbol identifiers/signature digests. Remote mode reads a
fixed allowlist beneath the verified MojProp docroot and compares counts/sets.
No source code, settings values, filesystem paths, names or secrets are emitted.
"""
from __future__ import annotations

import ast
import base64
import hashlib
import json
import os
from pathlib import Path
import pwd
import stat
import subprocess
import shutil

OWNER = "zomorod2"
DOMAIN = "mojprop.top"
HOME = Path("/home/zomorod2")
MAX_UAPI_BYTES = 2_000_000
MAX_FILE_BYTES = 8_000_000
MAX_MANIFEST_BYTES = 64_000
PATHS = (
    "passenger_wsgi.py",
    "config/urls.py",
    "config/settings.py",
    "core/mojprop_accessible_intake.py",
    "core/mojprop_views.py",
)
SENSITIVE_PARTS = ("SECRET", "PASSWORD", "TOKEN", "PRIVATE", "CREDENTIAL", "API_KEY", "SIGNING")


def _target_names(node):
    out = []
    if isinstance(node, ast.Name):
        out.append(node.id)
    elif isinstance(node, (ast.Tuple, ast.List)):
        for item in node.elts:
            out.extend(_target_names(item))
    return out


def _call_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _expr_text(node):
    try:
        return ast.unparse(node)
    except Exception:
        return ast.dump(node, include_attributes=False)


def symbol_manifest(source: bytes, relative: str):
    if type(source) is not bytes or len(source) > MAX_FILE_BYTES:
        raise ValueError("source_invalid_or_oversized")
    tree = ast.parse(source.decode("utf-8"), mode="exec")
    functions = sorted(
        node.name for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
    classes = sorted(node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef))
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add("import:" + alias.name + ":" + (alias.asname or ""))
        elif isinstance(node, ast.ImportFrom):
            module = "." * node.level + (node.module or "")
            for alias in node.names:
                imports.add("from:" + module + ":" + alias.name + ":" + (alias.asname or ""))
    assignments = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        for target in targets:
            for name in _target_names(target):
                if name.isupper() and not any(part in name.upper() for part in SENSITIVE_PARTS):
                    assignments.add(name)
    routes = set()
    if relative == "config/urls.py":
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or _call_name(node.func) not in ("path", "re_path"):
                continue
            if len(node.args) < 2:
                continue
            pattern = _expr_text(node.args[0])
            view = _expr_text(node.args[1])
            route_name = ""
            for kw in node.keywords:
                if kw.arg == "name" and isinstance(kw.value, ast.Constant) and type(kw.value.value) is str:
                    route_name = kw.value.value
            routes.add(hashlib.sha256(
                (pattern + "\0" + view + "\0" + route_name).encode("utf-8")
            ).hexdigest())
    return {
        "functions": functions,
        "classes": classes,
        "imports": sorted(imports),
        "assignments": sorted(assignments),
        "routes": sorted(routes),
    }


def build_manifest(root: Path):
    files = {}
    for relative in PATHS:
        path = root.joinpath(*relative.split("/"))
        if path.is_symlink() or not path.is_file():
            raise ValueError("pr_source_missing_or_unsafe")
        data = path.read_bytes()
        if len(data) > MAX_FILE_BYTES:
            raise ValueError("pr_source_oversized")
        files[relative] = symbol_manifest(data, relative)
    result = {"schema": "mojprop.pr_ast_manifest.c147.v1", "files": files}
    raw = json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError("manifest_oversized")
    return base64.b64encode(raw).decode("ascii")


def load_manifest(encoded):
    if type(encoded) is not str or len(encoded) > MAX_MANIFEST_BYTES:
        raise ValueError("manifest_missing_or_oversized")
    try:
        raw = base64.b64decode(encoded, validate=True)
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ValueError("manifest_invalid")
    if (not isinstance(value, dict) or value.get("schema") != "mojprop.pr_ast_manifest.c147.v1"
            or not isinstance(value.get("files"), dict) or set(value["files"]) != set(PATHS)):
        raise ValueError("manifest_path_set_invalid")
    for relative, categories in value["files"].items():
        if relative not in PATHS or not isinstance(categories, dict):
            raise ValueError("manifest_entry_invalid")
        for key in ("functions", "classes", "imports", "assignments", "routes"):
            values = categories.get(key)
            if (not isinstance(values, list) or len(values) > 4000
                    or any(type(item) is not str or len(item) > 1000 for item in values)):
                raise ValueError("manifest_signature_invalid")
    return value["files"]


def _compare(expected, actual):
    result = {}
    for key in ("functions", "classes", "imports", "assignments", "routes"):
        exp, act = set(expected[key]), set(actual[key])
        result[key] = {
            "expected_count": len(exp),
            "actual_count": len(act),
            "added_count": len(act - exp),
            "removed_count": len(exp - act),
            "exact_match": exp == act,
        }
    result["all_categories_match"] = all(
        result[key]["exact_match"]
        for key in ("functions", "classes", "imports", "assignments", "routes")
    )
    return result


def _docroot_from_uapi(payload):
    if not isinstance(payload, dict):
        raise ValueError("invalid_uapi_payload")
    result = payload.get("result")
    if not isinstance(result, dict) or result.get("status") not in (1, "1", True):
        raise ValueError("uapi_not_success")
    data = result.get("data")
    if not isinstance(data, (dict, list)):
        raise ValueError("uapi_data_missing")
    matches = []

    def walk(value, depth=0):
        if depth > 8 or len(matches) >= 256:
            return
        if isinstance(value, dict):
            domain_values = [
                item for key, item in value.items()
                if isinstance(key, str) and key.lower() in ("domain", "servername")
            ]
            if any(type(item) is str and item.strip().lower().rstrip(".") == DOMAIN
                   for item in domain_values):
                matches.append(value)
                return
            for key, item in value.items():
                if (isinstance(key, str) and key.strip().lower().rstrip(".") == DOMAIN
                        and isinstance(item, dict)):
                    matches.append(item)
                elif isinstance(item, (dict, list)):
                    walk(item, depth + 1)
        elif isinstance(value, list):
            for item in value[:256]:
                walk(item, depth + 1)

    walk(data)
    if len(matches) != 1:
        raise ValueError("domain_missing_or_ambiguous")
    roots = [
        item.strip() for key, item in matches[0].items()
        if isinstance(key, str) and key.lower() in
        ("documentroot", "document_root", "docroot")
        and type(item) is str and item.strip()
    ]
    roots = list(dict.fromkeys(roots))
    if len(roots) != 1:
        raise ValueError("docroot_missing_or_ambiguous")
    return roots[0]


def _resolve_docroot(raw, *, home=HOME, uid=None):
    if uid is None:
        uid = os.geteuid()
    if type(raw) is not str or not raw.startswith(str(home) + "/"):
        raise ValueError("docroot_outside_owner_home")
    root = Path(raw)
    if ".." in root.parts:
        raise ValueError("docroot_path_invalid")
    try:
        hm = home.lstat()
        if stat.S_ISLNK(hm.st_mode) or not stat.S_ISDIR(hm.st_mode) or hm.st_uid != uid or hm.st_mode & 0o022:
            raise ValueError("owner_home_unsafe")
        cur = home
        for part in root.relative_to(home).parts:
            cur = cur / part
            meta = cur.lstat()
            if stat.S_ISLNK(meta.st_mode) or not stat.S_ISDIR(meta.st_mode) or meta.st_uid != uid or meta.st_mode & 0o022:
                raise ValueError("docroot_component_unsafe")
        if root.resolve(strict=True) != root:
            raise ValueError("docroot_symlink_or_alias")
        return root
    except ValueError:
        raise
    except OSError:
        raise ValueError("docroot_unavailable")


def _read_module(root, relative, *, uid=None):
    if uid is None:
        uid = os.geteuid()
    path = root.joinpath(*relative.split("/"))
    try:
        cursor = root
        parts = relative.split("/")
        for index, part in enumerate(parts):
            cursor = cursor / part
            meta = cursor.lstat()
            final = index == len(parts) - 1
            if stat.S_ISLNK(meta.st_mode) or meta.st_uid != uid or meta.st_mode & 0o022:
                return "unsafe", None
            if final:
                if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size > MAX_FILE_BYTES:
                    return "unsafe", None
            elif not stat.S_ISDIR(meta.st_mode):
                return "unsafe", None
        return "present", path.read_bytes()
    except FileNotFoundError:
        return "missing", None
    except PermissionError:
        return "unsafe", None
    except OSError:
        return "unavailable", None


def inspect(*, expected=None, domain_payload=None, home=HOME):
    if pwd.getpwuid(os.geteuid()).pw_name != OWNER:
        raise ValueError("wrong_owner")
    if expected is None:
        expected = load_manifest(os.environ.get("MOJPROP_AST_MANIFEST_B64"))
    else:
        raw = base64.b64encode(json.dumps({
            "schema": "mojprop.pr_ast_manifest.c147.v1", "files": expected
        }).encode("utf-8")).decode("ascii")
        expected = load_manifest(raw)
    if domain_payload is None:
        executable = shutil.which("uapi") or (
            "/usr/local/cpanel/bin/uapi"
            if Path("/usr/local/cpanel/bin/uapi").is_file() else None
        )
        if not executable:
            raise ValueError("uapi_unavailable")
        call = subprocess.run(
            [executable, "--output=json", "DomainInfo", "domains_data", "format=list"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=25, check=False,
            env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                 "LANG": "C", "LC_ALL": "C"},
        )
        if call.returncode or len(call.stdout) > MAX_UAPI_BYTES:
            raise ValueError("uapi_failed_or_oversized")
        domain_payload = json.loads(call.stdout)
    root = _resolve_docroot(_docroot_from_uapi(domain_payload), home=home)
    files = {}
    for relative in PATHS:
        state, data = _read_module(root, relative)
        if state != "present":
            files[relative] = {"state": state, "comparison": "not_compared"}
            continue
        try:
            actual = symbol_manifest(data, relative)
        except (SyntaxError, UnicodeError, ValueError, RecursionError, MemoryError):
            files[relative] = {"state": "parse_error", "comparison": "not_compared"}
            continue
        files[relative] = {
            "state": "parsed",
            "comparison": _compare(expected[relative], actual),
        }
    return {
        "schema": "mojprop.docroot_ast_drift.readonly.c147.v1",
        "domain": DOMAIN,
        "read_only": True,
        "docroot_state": "safe",
        "comparison_target": "exact_checked_out_pr_head_python_ast_symbols",
        "files": files,
        "customer_data_accessed": False,
        "database_accessed": False,
        "source_text_emitted": False,
        "setting_values_emitted": False,
        "symbol_names_emitted": False,
        "filesystem_paths_emitted": False,
        "files_modified": False,
        "passenger_restarted": False,
        "email_sent": False,
        "payment_created": False,
        "release_permitted": False,
    }


if __name__ == "__main__":
    try:
        if os.environ.get("MOJPROP_C147_BUILD_MANIFEST") == "1":
            print(build_manifest(Path.cwd()))
        else:
            report = inspect()
            print("MOJPROP_C147_DOCROOT_AST_DRIFT_READONLY=" +
                  json.dumps(report, sort_keys=True, separators=(",", ":")))
    except ValueError as exc:
        allowed = {
            "source_invalid_or_oversized", "pr_source_missing_or_unsafe",
            "pr_source_oversized", "manifest_oversized", "manifest_missing_or_oversized",
            "manifest_invalid", "manifest_path_set_invalid", "manifest_entry_invalid",
            "manifest_signature_invalid", "wrong_owner", "invalid_uapi_payload",
            "uapi_not_success", "uapi_data_missing", "domain_missing_or_ambiguous",
            "docroot_missing_or_ambiguous", "docroot_outside_owner_home",
            "docroot_path_invalid", "owner_home_unsafe", "docroot_component_unsafe",
            "docroot_symlink_or_alias", "docroot_unavailable", "uapi_unavailable",
            "uapi_failed_or_oversized",
        }
        raw = exc.args[0] if exc.args and type(exc.args[0]) is str else ""
        code = raw if raw in allowed else "validation_failed"
        print("MOJPROP_C147_DOCROOT_AST_DRIFT_READONLY=" +
              json.dumps({"schema": "mojprop.docroot_ast_drift.readonly.c147.v1",
                          "read_only": True, "error_code": code,
                          "customer_data_accessed": False, "database_accessed": False,
                          "files_modified": False, "passenger_restarted": False,
                          "email_sent": False, "payment_created": False,
                          "release_permitted": False},
                         sort_keys=True, separators=(",", ":")))
