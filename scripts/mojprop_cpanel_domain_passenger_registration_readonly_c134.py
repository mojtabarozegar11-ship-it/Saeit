#!/usr/bin/env python3
"""Read-only cPanel UAPI check for MojProp domain and Passenger registration.

Run as the cPanel owner. Emits only exact-domain booleans and fixed root labels;
never prints raw UAPI records, unrelated domains, filesystem paths or secrets.
No application import, DB access, file writes, restart, payment or deployment.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from urllib.parse import urlsplit

DOMAINS = {"mojprop.top", "www.mojprop.top"}
ROOTS = {
    "/home/zomorod2/Saeit-mojprop-candidate-20261122": "mojprop-candidate",
    "/home/zomorod2/Saeit-mojprop-runtime-20261127": "mojprop-runtime",
    "/home/zomorod2/Saeit-mojprop-live-20261127": "mojprop-live",
    "/home/zomorod2/Saeit-staging": "saeit-staging",
    "/home/zomorod2/Saeit": "saeit-main",
    "/home/zomorod2/mojplaywin.com": "mojplaywin-public",
}
HOST_KEYS = {"domain", "domain_name", "app_uri", "base_uri", "url", "uri"}
ROOT_KEYS = {"app_path", "application_root", "app_root", "document_root", "directory", "path"}


def _host(value):
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    parsed = urlsplit(raw if "://" in raw else "//" + raw)
    host = (parsed.hostname or "").lower().rstrip(".")
    return host if host in DOMAINS else None


def _walk_records(node, depth=0):
    if depth > 10:
        return
    if isinstance(node, dict):
        hosts = [_host(v) for k, v in node.items()
                 if isinstance(k, str) and k.lower() in HOST_KEYS]
        matched = any(host in DOMAINS for host in hosts)
        if matched:
            roots = [v for k, v in node.items()
                     if isinstance(k, str) and k.lower() in ROOT_KEYS and isinstance(v, str)]
            if not roots:
                yield "unknown"
            else:
                for root in roots[:3]:
                    normalized = root.strip().rstrip("/")
                    label = next((name for known, name in sorted(ROOTS.items(), key=lambda item: len(item[0]), reverse=True)
                                  if normalized == known or normalized.startswith(known + "/")), "other")
                    yield label
        for value in list(node.values())[:100]:
            if isinstance(value, (dict, list)):
                yield from _walk_records(value, depth + 1)
    elif isinstance(node, list):
        for value in node[:200]:
            yield from _walk_records(value, depth + 1)


def _uapi(module, function):
    executable = shutil.which("uapi")
    if executable is None:
        return None
    try:
        completed = subprocess.run(
            [executable, "--output=json", module, function],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=25, check=False,
        )
        if completed.returncode or len(completed.stdout) > 2_000_000:
            return None
        payload = json.loads(completed.stdout)
        if not isinstance(payload, dict):
            return None
        result = payload.get("result")
        if not isinstance(result, dict) or result.get("status") not in (1, True):
            return None
        return result.get("data")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def inspect(domain_data=None, passenger_data=None):
    if domain_data is None:
        domain_data = _uapi("DomainInfo", "list_domains")
    if passenger_data is None:
        passenger_data = _uapi("PassengerApps", "list_applications")
    domain_found = any(_host(value) in DOMAINS for value in _all_strings(domain_data))
    roots = list(_walk_records(passenger_data))
    return {
        "schema": "mojprop.cpanel_domain_passenger_registration.readonly.c134.v1",
        "read_only": True,
        "uapi_available": shutil.which("uapi") is not None,
        "domain_query_completed": domain_data is not None,
        "passenger_query_completed": passenger_data is not None,
        "mojprop_domain_registered_in_cpanel": bool(domain_found),
        "mojprop_passenger_application_registered": bool(roots),
        "matching_passenger_application_records": min(10, len(roots)),
        "matching_app_root_classes": roots[:10],
        "raw_uapi_emitted": False,
        "unrelated_domains_emitted": False,
        "filesystem_paths_emitted": False,
        "database_accessed": False,
        "customer_data_accessed": False,
        "files_modified": False,
        "service_restarted": False,
        "payment_created": False,
        "email_sent": False,
        "deployment_authorized": False,
        "cost_incurred": False,
    }


def _all_strings(node, depth=0):
    if depth > 10:
        return
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in list(node.values())[:200]:
            yield from _all_strings(value, depth + 1)
    elif isinstance(node, list):
        for value in node[:500]:
            yield from _all_strings(value, depth + 1)


if __name__ == "__main__":
    import os
    import pwd
    if pwd.getpwuid(os.geteuid()).pw_name != "zomorod2":
        raise SystemExit("WRONG_CPANEL_ACCOUNT")
    print("MOJPROP_C134_CPANEL_REGISTRATION_READONLY=" +
          json.dumps(inspect(), sort_keys=True))
