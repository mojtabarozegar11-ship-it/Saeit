#!/usr/bin/env python3
"""Exact, reversible, content-only homepage correction for Zomorodmelal.

Only /home/zomorod2/public_html/index.html is changed. No application code,
Passenger configuration, database, orders, internal pages, CSS or JavaScript
are modified. The release is pinned to the live SHA256 observed on 2026-11-30.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import pwd
import re
import stat
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path("/home/zomorod2/public_html")
HOME = ROOT / "index.html"
BACKUP_ROOT = Path("/home/zomorod2/.backups/zomorod-homepage-content-20261130")
LOCK = Path("/home/zomorod2/.backups/.zomorod-homepage-content.lock")
EXPECTED_OLD = "09bab9ab32bb574050664455cca9ff031db8f2b8b919adac2d0d860354db42da"
INSERT_BEFORE = b'<section class="fields-row" id="fields"'
OLD_LAB_CARD = (
    '<a class="mini-card" href="/research/"><img decoding="async" width="100" height="54" loading="lazy" src="/assets/zm-v3-lab.webp" alt="پژوهش‌های آزمایشگاهی"><span>پژوهش و خدمات آزمایشگاهی</span></a>'
).encode("utf-8")
OLD_LAB_CARD_PATTERN = re.compile(
    rb'<a class="mini-card" href="/research/"><img decoding="async" width="100" height="54" loading="lazy" src="/assets/zm-v3-lab\.webp" alt="[^"]*"><span>[^<]*</span></a>'
)
NEW_LAB_CARD = (
    '<a class="mini-card" href="/research/"><img decoding="async" width="100" height="54" '
    'loading="lazy" src="/assets/zm-v3-genetics.webp" alt="پژوهش و توسعه علمی">'
    '<span>زیست‌فناوری و پژوهش کاربردی</span></a>'
).encode("utf-8")
CARD_REPLACEMENTS = (
    ("مدیریت مزرعه، تولید و منابع", "زراعت، باغبانی، دام و مدیریت منابع"),
    ("تحقیق و توسعه کاربردی", "ژنتیک، اصلاح نباتات، ژنومیک و زیست‌فناوری"),
    ("تولید، فناوری و ارزش افزوده", "فرآوری و کیفیت مواد غذایی و غذاهای عملکردی"),
    ("تحلیل، مدیریت و توسعه", "هوش مصنوعی، اتوماسیون، تجارت و صادرات"),
)
SECTION = """<section class="standards neon-panel" id="zomorod-strategic-domains-20261130" aria-labelledby="zomorod-strategic-title-20261130">
<div class="standards-inner">
<h2 id="zomorod-strategic-title-20261130">حوزه‌های راهبردی و زمینه‌های توسعه زمرد ملل</h2>
<p>ده محور راهبردی برای پژوهش، توسعه و همکاری تخصصی:</p>
<div class="method-icons" aria-label="ده حوزه راهبردی زمرد ملل">
<span>۰۱ · کشاورزی و سامانه‌های هوشمند تولید</span>
<span>۰۲ · ژنتیک، اصلاح نباتات و ژنومیک</span>
<span>۰۳ · علوم دام و طیور</span>
<span>۰۴ · فرآوری و کیفیت مواد غذایی</span>
<span>۰۵ · سوپرفودها و غذاهای عملکردی</span>
<span>۰۶ · گیاهان دارویی و ترکیبات طبیعی</span>
<span>۰۷ · زیست‌فناوری و فناوری‌های دارویی</span>
<span>۰۸ · هوش مصنوعی، رباتیک و اتوماسیون</span>
<span>۰۹ · آب، انرژی و محیط زیست</span>
<span>۱۰ · تجارت، بازار و صادرات</span>
</div>
<p>شفافیت وضعیت: این محورها حوزه‌های مطالعاتی، برنامه‌های راهبردی و زمینه‌های توسعه‌اند؛ به‌خودی‌خود به معنی وجود آزمایشگاه، کارخانه، تجهیزات، مجوز، ظرفیت تولید یا دستاورد محقق‌شده نیستند. هر خدمت یا توانمندی اجرایی فقط پس از احراز امکانات، نیروی متخصص، مجوزهای لازم و شرایط قرارداد معرفی می‌شود.</p>
</div>
</section>
""".encode("utf-8")
MARKER = b'id="zomorod-strategic-domains-20261130"'
DOMAINS = (
    "کشاورزی و سامانه‌های هوشمند تولید",
    "ژنتیک، اصلاح نباتات و ژنومیک",
    "علوم دام و طیور",
    "فرآوری و کیفیت مواد غذایی",
    "سوپرفودها و غذاهای عملکردی",
    "گیاهان دارویی و ترکیبات طبیعی",
    "زیست‌فناوری و فناوری‌های دارویی",
    "هوش مصنوعی، رباتیک و اتوماسیون",
    "آب، انرژی و محیط زیست",
    "تجارت، بازار و صادرات",
)
PROTECTED = (
    ".htaccess", "sitemap.xml", "agriculture/index.html", "research/index.html",
    "industry/index.html", "services/index.html", "company/index.html",
    "contact/index.html", "store/index.php", "games/index.html",
    "apps/index.html", "assets/zm-v3-genetics.webp", "site-heritage/home-before-nexus-20261112/index.html",
)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_regular(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise RuntimeError("Missing or symlinked protected file: " + str(path))
    return path.read_bytes()


def identity() -> None:
    if pwd.getpwuid(os.geteuid()).pw_name != "zomorod2":
        raise RuntimeError("Refuse unexpected cPanel account")
    if ROOT != Path("/home/zomorod2/public_html") or ROOT.is_symlink() or not ROOT.is_dir():
        raise RuntimeError("Refuse unexpected public_html root")
    if (ROOT / "assets").is_symlink() or not (ROOT / "assets").is_dir():
        raise RuntimeError("Refuse unexpected assets directory")
    if BACKUP_ROOT.parent.is_symlink() or not BACKUP_ROOT.parent.is_dir():
        raise RuntimeError("Private backup parent unavailable")
    if LOCK.is_symlink() or BACKUP_ROOT.is_symlink():
        raise RuntimeError("Unsafe backup or lock symlink")


def transform(raw: bytes, enforce_live_pin: bool = True) -> bytes:
    if enforce_live_pin and digest(raw) != EXPECTED_OLD:
        raise RuntimeError("Live homepage changed since audit; fail closed")
    if b'<title>\xd8\xb2\xd9\x85\xd8\xb1\xd8\xaf \xd9\x85\xd9\x84\xd9\x84' not in raw:
        raise RuntimeError("Unexpected live homepage title")
    lab_cards = list(OLD_LAB_CARD_PATTERN.finditer(raw))
    if len(lab_cards) != 1 or "آزمایشگاهی".encode("utf-8") not in lab_cards[0].group(0):
        raise RuntimeError("Unique unverified laboratory card not found")
    if raw.count(INSERT_BEFORE) != 1:
        raise RuntimeError("Unique strategic-section insertion point missing")
    if raw.count("آزمایشگاه".encode("utf-8")) != 2:
        raise RuntimeError("Unexpected laboratory wording count")
    if MARKER in raw:
        raise RuntimeError("Strategic content already exists; refuse duplicate")

    output = OLD_LAB_CARD_PATTERN.sub(NEW_LAB_CARD, raw, count=1)
    for old, new in CARD_REPLACEMENTS:
        old_b, new_b = old.encode("utf-8"), new.encode("utf-8")
        if output.count(old_b) != 1:
            raise RuntimeError("Homepage card text changed unexpectedly: " + old)
        output = output.replace(old_b, new_b, 1)
    output = output.replace(INSERT_BEFORE, SECTION + INSERT_BEFORE, 1)

    if output.count(MARKER) != 1:
        raise RuntimeError("Strategic section not inserted exactly once")
    if any(term.encode("utf-8") in output for term in (
        "پژوهش و خدمات آزمایشگاهی", "پژوهش‌های آزمایشگاهی", "آزمایشگاه و علوم کاربردی",
    )):
        raise RuntimeError("Unverified laboratory service claim remains")
    if output.count("آزمایشگاه".encode("utf-8")) != 1:
        raise RuntimeError("Only the explicit factual disclaimer may mention laboratories")
    for domain in DOMAINS:
        if SECTION.count(domain.encode("utf-8")) != 1 or domain.encode("utf-8") not in output:
            raise RuntimeError("Strategic domain missing from approved section: " + domain)
    if output.count(b"data-field-carousel=") != 1:
        raise RuntimeError("Existing homepage carousel was changed")
    if output.count(b"zm-reference-v3.css?v=20261113-all1") != 1:
        raise RuntimeError("Existing stylesheet reference changed")
    if output.count(b"zm-reference-v3.js?v=20261113-all1") != 1:
        raise RuntimeError("Existing JavaScript reference changed")
    return output


def protected_fingerprints() -> dict[str, str]:
    result: dict[str, str] = {}
    for rel in PROTECTED:
        path = ROOT / rel
        if path.exists() or path.is_symlink():
            result[rel] = digest(read_regular(path))
    if len(result) < 8:
        raise RuntimeError("Too few protected site files for safe release")
    return result


def atomic(path: Path, data: bytes, mode: int) -> None:
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".zm-home-content-", delete=False) as handle:
            temp = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp, mode)
        os.replace(temp, path)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()


@contextmanager
def release_lock():
    with open(LOCK, "a+b") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def release_dir(run: str) -> Path:
    if not re.fullmatch(r"homepage-[0-9]{4,20}", run):
        raise RuntimeError("Invalid release identifier")
    return BACKUP_ROOT / run


def preflight() -> dict:
    identity()
    before = read_regular(HOME)
    after = transform(before)
    return {
        "before_sha256": digest(before),
        "after_sha256": digest(after),
        "homepage_bytes_before": len(before),
        "homepage_bytes_after": len(after),
        "protected_files": len(protected_fingerprints()),
        "changed_files": ["public_html/index.html"],
        "database_changes": 0,
        "passenger_restarts": 0,
        "css_js_changes": 0,
    }


def load(run: str):
    folder = release_dir(run)
    if folder.is_symlink() or not folder.is_dir():
        raise RuntimeError("Private release backup folder missing or unsafe")
    manifest = json.loads(read_regular(folder / "manifest.json").decode("utf-8"))
    before = read_regular(folder / "index.before.html")
    if digest(before) != manifest["before_sha256"]:
        raise RuntimeError("Private backup checksum mismatch")
    return folder, manifest, before


def verify(run: str) -> None:
    identity()
    folder, manifest, before = load(run)
    if digest(read_regular(HOME)) != manifest["after_sha256"]:
        raise RuntimeError("Published homepage hash mismatch")
    if digest(before) != EXPECTED_OLD:
        raise RuntimeError("Original homepage backup does not match audited baseline")
    if protected_fingerprints() != manifest["protected"]:
        raise RuntimeError("Protected internal site files changed")
    content = read_regular(HOME)
    transform_reverse_check = (
        MARKER in content and
        all(domain.encode("utf-8") in content for domain in DOMAINS) and
        "پژوهش و خدمات آزمایشگاهی".encode("utf-8") not in content and
        "پژوهش‌های آزمایشگاهی".encode("utf-8") not in content
    )
    if not transform_reverse_check:
        raise RuntimeError("Published factual content contract failed")
    print("ZOMOROD_HOMEPAGE_CONTENT=VERIFIED")
    print("ZOMOROD_TEN_STRATEGIC_DOMAINS=VERIFIED")
    print("ZOMOROD_LAB_CLAIM_REMOVED=VERIFIED")
    print("ZOMOROD_FACTUAL_DISCLAIMER=VERIFIED")
    print("ZOMOROD_INTERNAL_FILES_UNCHANGED=VERIFIED")


def apply(run: str) -> None:
    identity()
    with release_lock():
        before = read_regular(HOME)
        after = transform(before)
        protected = protected_fingerprints()
        folder = release_dir(run)
        if folder.exists() or folder.is_symlink():
            raise RuntimeError("Release backup already exists")
        folder.mkdir(parents=True, mode=0o700)
        mode = stat.S_IMODE(HOME.stat().st_mode)
        atomic(folder / "index.before.html", before, 0o600)
        manifest = {
            "before_sha256": digest(before),
            "after_sha256": digest(after),
            "mode": mode,
            "protected": protected,
            "changed_files": ["public_html/index.html"],
        }
        atomic(folder / "manifest.json", json.dumps(manifest, sort_keys=True).encode("utf-8"), 0o600)
        if digest(read_regular(HOME)) != manifest["before_sha256"]:
            raise RuntimeError("Concurrent homepage change before publish")
        try:
            atomic(HOME, after, mode)
            verify(run)
        except BaseException:
            current = digest(read_regular(HOME))
            if current == manifest["after_sha256"]:
                atomic(HOME, before, mode)
            raise
        print("ZOMOROD_HOMEPAGE_CONTENT_APPLIED=YES")
        print("ZOMOROD_HOMEPAGE_BACKUP=PRIVATE_AND_CHECKSUMMED")


def rollback(run: str) -> None:
    identity()
    with release_lock():
        folder, manifest, before = load(run)
        current = digest(read_regular(HOME))
        if current == manifest["before_sha256"]:
            print("ZOMOROD_HOMEPAGE_ALREADY_RESTORED=YES")
            return
        if current != manifest["after_sha256"]:
            raise RuntimeError("Concurrent homepage edit; refuse rollback")
        atomic(HOME, before, manifest["mode"])
        if digest(read_regular(HOME)) != manifest["before_sha256"]:
            raise RuntimeError("Rollback checksum mismatch")
        if protected_fingerprints() != manifest["protected"]:
            raise RuntimeError("Protected internal files changed during rollback")
        print("ZOMOROD_HOMEPAGE_ROLLBACK=VERIFIED")


def selftest() -> None:
    old_card = OLD_LAB_CARD
    sample = (
        b'<link href="zm-reference-v3.css?v=20261113-all1"><script src="zm-reference-v3.js?v=20261113-all1"></script><div data-field-carousel="fields-carousel"></div>' +
        b'<title>\xd8\xb2\xd9\x85\xd8\xb1\xd8\xaf \xd9\x85\xd9\x84\xd9\x84</title>' +
        old_card +
        b'<strong>\xd9\x85\xd8\xaf\xdb\x8c\xd8\xb1\xdb\x8c\xd8\xaa \xd9\x85\xd8\xb2\xd8\xb1\xd8\xb9\xd9\x87\xd8\x8c \xd8\xaa\xd9\x88\xd9\x84\xdb\x8c\xd8\xaf \xd9\x88 \xd9\x85\xd9\x86\xd8\xa7\xd8\xa8\xd8\xb9</strong>' +
        b'<strong>\xd8\xaa\xd8\xad\xd9\x82\xdb\x8c\xd9\x82 \xd9\x88 \xd8\xaa\xd9\x88\xd8\xb3\xd8\xb9\xd9\x87 \xda\xa9\xd8\xa7\xd8\xb1\xd8\xa8\xd8\xb1\xd8\xaf\xdb\x8c</strong>' +
        b'<strong>\xd8\xaa\xd9\x88\xd9\x84\xdb\x8c\xd8\xaf\xd8\x8c \xd9\x81\xd9\x86\xd8\xa7\xd9\x88\xd8\xb1\xdb\x8c \xd9\x88 \xd8\xa7\xd8\xb1\xd8\xb2\xd8\xb4 \xd8\xa7\xd9\x81\xd8\xb2\xd9\x88\xd8\xaf\xd9\x87</strong>' +
        b'<strong>\xd8\xaa\xd8\xad\xd9\x84\xdb\x8c\xd9\x84\xd8\x8c \xd9\x85\xd8\xaf\xdb\x8c\xd8\xb1\xdb\x8c\xd8\xaa \xd9\x88 \xd8\xaa\xd9\x88\xd8\xb3\xd8\xb9\xd9\x87</strong>' +
        INSERT_BEFORE + b' aria-labelledby="fields-title">'
    )
    result = transform(sample, enforce_live_pin=False)
    assert MARKER in result and result.count(MARKER) == 1
    assert result.count("آزمایشگاه".encode("utf-8")) == 1
    assert "پژوهش و خدمات آزمایشگاهی".encode("utf-8") not in result
    assert all(domain.encode("utf-8") in result for domain in DOMAINS)
    assert b"zm-reference-v3.css?v=20261113-all1" in result
    assert b"zm-reference-v3.js?v=20261113-all1" in result
    print("ZOMOROD_HOMEPAGE_CONTENT_SELFTEST=PASS")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "selftest":
        selftest()
    elif len(sys.argv) == 2 and sys.argv[1] == "preflight":
        print(json.dumps(preflight(), sort_keys=True))
    elif len(sys.argv) == 3 and sys.argv[1] in ("apply", "verify", "rollback"):
        {"apply": apply, "verify": verify, "rollback": rollback}[sys.argv[1]](sys.argv[2])
    else:
        raise SystemExit("Usage: selftest | preflight | apply RUN | verify RUN | rollback RUN")
