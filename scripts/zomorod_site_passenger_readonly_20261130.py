#!/usr/bin/env python3
"""Owner-triggered, strictly read-only Zomorodmelal cPanel/Passenger identity audit.

This program runs on the authenticated cPanel account. It reads only UAPI
metadata, Passenger directives, file-presence metadata and public HTTP GET
responses. It never reads secrets, environment-file values, database contents,
logs, customer records, or writes/restarts/deploys anything.
"""
from __future__ import annotations

import hashlib
import html as html_lib
import json
import os
import re
import pwd
import shutil
import subprocess
from pathlib import Path
from typing import Any

DOMAIN = "zomorodmelal.ir"
DOMAINS = {DOMAIN, "www." + DOMAIN}
EXPECTED_USER = "zomorod2"
CANDIDATES = ("Saeit", "zomorodmelal-app", "zomorodmelal-codex",
              "repositories/Saeit", "repositories/zomorodmelal-codex")


def uapi(*args: str) -> Any | None:
    command = shutil.which("uapi")
    if not command:
        return None
    try:
        result = subprocess.run(
            [command, "--output=json", *args],
            capture_output=True, timeout=18, check=False,
        )
        if result.returncode != 0 or len(result.stdout) > 2_000_000:
            return None
        document = json.loads(result.stdout)
        if not isinstance(document, dict):
            return None
        status = document.get("result", {}).get("status") if isinstance(document.get("result"), dict) else document.get("status")
        if status not in (1, True, "1", None):
            return None
        return document
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def walk(node: Any):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


def domain_records(document: Any, root_fields: tuple[str, ...]) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in walk(document):
        domain = next((item.get(k) for k in ("domain", "domain_name", "domainname", "name")
                       if isinstance(item.get(k), str)), None)
        root = next((item.get(k) for k in root_fields if isinstance(item.get(k), str)), None)
        if isinstance(domain, str) and domain.lower().strip() in DOMAINS and isinstance(root, str) and root.strip():
            key = (domain.lower().strip(), root.strip())
            if key not in seen:
                seen.add(key)
                found.append({"domain": key[0], "root": key[1]})
    return found


def safe_path(home: Path, value: str) -> Path | None:
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = home / candidate
    try:
        resolved = candidate.resolve(strict=False)
        if resolved != home and home not in resolved.parents:
            return None
        return resolved
    except (OSError, RuntimeError):
        return None


def file_flags(root: Path) -> dict[str, bool]:
    names = ("manage.py", "passenger_wsgi.py", "requirements-host.txt",
             "requirements.txt", "config/settings.py", "tmp/restart.txt")
    return {name: (root / name).is_file() and not (root / name).is_symlink()
            for name in names}


def main() -> int:
    if pwd.getpwuid(os.geteuid()).pw_name != EXPECTED_USER:
        print("ZOMOROD_CPanel_IDENTITY=REJECTED")
        return 2

    home = Path.home().resolve()
    print("ZOMOROD_CPanel_IDENTITY=VERIFIED")
    print("ZOMOROD_READ_ONLY=TRUE")
    print("ZOMOROD_EXPECTED_DOMAIN=" + DOMAIN)

    domains = uapi("DomainInfo", "domains_data", "format=hash")
    if domains is None:
        domains = uapi("DomainInfo", "list_domains")
    domain_roots = domain_records(
        domains, ("documentroot", "document_root", "docroot",
                  "document_root_directory", "root")
    ) if domains is not None else []
    print("ZOMOROD_DOMAININFO=" + ("OK" if domains is not None else "UNAVAILABLE"))
    if domain_roots:
        for record in domain_roots:
            path = safe_path(home, record["root"])
            print("ZOMOROD_DOMAIN_DOCROOT=" + record["domain"] + "|" +
                  (str(path) if path else "OUTSIDE_ACCOUNT_HOME"))
    else:
        print("ZOMOROD_DOMAIN_DOCROOT=NO_MATCH")

    passenger = uapi("PassengerApps", "list_applications")
    passenger_roots = domain_records(
        passenger, ("app_root", "application_root", "app_path", "path")
    ) if passenger is not None else []
    print("ZOMOROD_PASSENGER_UAPI=" + ("OK" if passenger is not None else "UNAVAILABLE"))
    if passenger_roots:
        for record in passenger_roots:
            path = safe_path(home, record["root"])
            if path is None:
                print("ZOMOROD_PASSENGER_ROOT=" + record["domain"] + "|OUTSIDE_ACCOUNT_HOME")
                continue
            print("ZOMOROD_PASSENGER_ROOT=" + record["domain"] + "|" + str(path))
            print("ZOMOROD_PASSENGER_FILES=" + json.dumps(file_flags(path), sort_keys=True))
    else:
        print("ZOMOROD_PASSENGER_ROOT=NO_MATCH")

    webroot = home / "public_html"
    htaccess = webroot / ".htaccess"
    directives: dict[str, str] = {}
    if htaccess.is_file() and not htaccess.is_symlink():
        try:
            for raw in htaccess.read_text(encoding="utf-8", errors="replace").splitlines():
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split(None, 1)
                if len(parts) == 2 and parts[0].lower() in {
                    "passengerapproot", "passengerbaseuri", "passengerpython",
                    "passengerstartupfile", "passengerenabled",
                }:
                    directives[parts[0].lower()] = parts[1].strip().strip('"').strip("'")
        except OSError:
            directives = {}
    live_index = webroot / "index.html"
    if live_index.is_file() and not live_index.is_symlink():
        try:
            digest = hashlib.sha256(live_index.read_bytes()).hexdigest()
            print("ZOMOROD_PUBLIC_INDEX_SHA256=" + digest)
            print("ZOMOROD_PUBLIC_INDEX_BYTES=" + str(live_index.stat().st_size))
        except OSError:
            print("ZOMOROD_PUBLIC_INDEX_SHA256=UNAVAILABLE")
    else:
        print("ZOMOROD_PUBLIC_INDEX_SHA256=NOT_FOUND")
    print("ZOMOROD_PUBLIC_HTML_PRESENT=" + str(webroot.is_dir()).lower())
    print("ZOMOROD_HTACCESS_PRESENT=" + str(htaccess.is_file() and not htaccess.is_symlink()).lower())
    for key in ("passengerapproot", "passengerbaseuri", "passengerpython",
                "passengerstartupfile", "passengerenabled"):
        value = directives.get(key)
        if value is None:
            state = "ABSENT"
        elif key == "passengerpython":
            state = ("CLOUDLINUX_SELECTOR" if "lswsgi" in value.lower()
                     else "VIRTUALENV" if "/virtualenv/" in value
                     else "OTHER")
        elif key == "passengerapproot":
            path = safe_path(home, value)
            state = str(path) if path else "OUTSIDE_ACCOUNT_HOME"
        else:
            state = value[:180]
        print("ZOMOROD_HTACCESS_" + key.upper() + "=" + state)

    for relative in CANDIDATES:
        path = home / relative
        if path.is_dir() and not path.is_symlink():
            print("ZOMOROD_CANDIDATE_ROOT=" + str(path) + "|" +
                  json.dumps(file_flags(path), sort_keys=True))

    for route in ("/", "/api/health/", "/admin/login/"):
        try:
            result = subprocess.run(
                ["curl", "--silent", "--show-error", "--location",
                 "--connect-timeout", "5", "--max-time", "15",
                 "--output", "/dev/null", "--write-out", "%{http_code}",
                 "https://" + DOMAIN + route],
                capture_output=True, text=True, timeout=18, check=False,
            )
            code = result.stdout.strip() if result.returncode == 0 else "000"
            if len(code) != 3 or not code.isdigit():
                code = "000"
        except (OSError, subprocess.TimeoutExpired):
            code = "000"
        print("ZOMOROD_PUBLIC_GET=" + route + "|" + code)

    try:
        homepage = subprocess.run(
            ["curl", "--silent", "--show-error", "--location",
             "--connect-timeout", "5", "--max-time", "15",
             "--max-filesize", "2000000", "https://" + DOMAIN + "/"],
            capture_output=True, timeout=18, check=False,
        )
        body = homepage.stdout.decode("utf-8", "replace") if homepage.returncode == 0 else ""
        marker = "زمرد ملل؛ هوش زنده زمین"
        present = marker in body
        print("ZOMOROD_HOME_MARKER=" + ("FOUND" if present else "MISSING"))
        for tag, label in (("title", "ZOMOROD_HOME_TITLE"), ("h1", "ZOMOROD_HOME_H1")):
            match = re.search(r"<" + tag + r"\b[^>]*>(.*?)</" + tag + r">", body, re.I | re.S)
            value = html_lib.unescape(re.sub(r"<[^>]+>", " ", match.group(1))).strip() if match else "NOT_FOUND"
            value = re.sub(r"\s+", " ", value)[:180]
            print(label + "=" + value)
        card_matches = re.finditer(r"(<a\b(?=[^>]*\bclass=[\"'][^\"']*\bfield-card\b)[^>]*>)(.*?)</a>", body, re.I | re.S)
        card_count = 0
        for card_match in card_matches:
            attrs, card = card_match.group(1), card_match.group(2)
            href = re.search(r"\bhref=[\"']([^\"']+)", attrs, re.I)
            title = re.search(r"<strong\b[^>]*>(.*?)</strong>", card, re.I | re.S)
            description = re.search(r"<small\b[^>]*>(.*?)</small>", card, re.I | re.S)
            clean = lambda value: re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", value or ""))).strip()
            print("ZOMOROD_LIVE_FIELD_CARD=" + clean(title.group(1) if title else "") + "|" +
                  clean(description.group(1) if description else "") + "|" +
                  (href.group(1) if href else "NO_HREF"))
            card_count += 1
            raw_card = re.sub(r"\s+", " ", card_match.group(1) + card_match.group(2) + "</a>").strip()
            print("ZOMOROD_LIVE_CARD_HTML=" + raw_card[:3500])

        print("ZOMOROD_LIVE_FIELD_CARD_COUNT=" + str(card_count))
        fields_pos = body.find('<section class="fields-row"')
        if fields_pos >= 0:
            print("ZOMOROD_LIVE_FIELDS_PRE_CONTEXT=" + re.sub(r"\s+", " ", body[max(0, fields_pos-450):fields_pos]))
            print("ZOMOROD_LIVE_FIELDS_OPEN_TAG=" + re.sub(r"\s+", " ", body[fields_pos:fields_pos+450]))
        for heading in re.findall(r"<h[23]\b[^>]*>(.*?)</h[23]>", body, re.I | re.S):
            print("ZOMOROD_LIVE_SECTION_HEADING=" +
                  re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", heading))).strip()[:150])
        for css in re.findall(r"<link\b[^>]*\bhref=[\"']([^\"']+\.css(?:\?[^\"']*)?)[\"']", body, re.I):
            print("ZOMOROD_LIVE_CSS=" + css[:220])
        for js in re.findall(r"<script\b[^>]*\bsrc=[\"']([^\"']+\.js(?:\?[^\"']*)?)[\"']", body, re.I):
            print("ZOMOROD_LIVE_JS=" + js[:220])
        for match in re.finditer("آزمایشگاه", body):
            context = re.sub(r"\s+", " ", body[max(0, match.start()-180):min(len(body), match.end()+180)])
            print("ZOMOROD_LIVE_LAB_CONTEXT=" + context[:500])
        for term in ("آزمایشگاه", "کارخانه", "مجوز", "ظرفیت تولید", "دستاورد",
                     "خدمات آزمایشگاهی", "سوپرفود", "ژنومیک", "اصلاح نباتات",
                     "صنایع غذایی", "گیاهان دارویی", "زیست‌فناوری", "رباتیک"):
            print("ZOMOROD_LIVE_TERM=" + term + "|" + str(body.count(term)))
    except (OSError, subprocess.TimeoutExpired):
        print("ZOMOROD_HOME_MARKER=UNAVAILABLE")

    print("ZOMOROD_MUTATIONS=NONE")
    print("ZOMOROD_RESTARTS=NONE")
    print("ZOMOROD_DATABASE_CONTENT_READ=NONE")
    print("ZOMOROD_SECRETS_READ=NONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
