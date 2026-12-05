from pathlib import Path
import importlib.util

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/mojprop_top_static_atomic_release.py"
SOURCE = ROOT / "templates/moj-prop-v4/mojprop-top-commercial.html"

SPEC = importlib.util.spec_from_file_location("mojprop_top_static_release", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


def test_commercial_template_is_the_pinned_reviewed_git_blob():
    source = SOURCE.read_bytes()
    assert MODULE.git_blob(source) == MODULE.SOURCE_GIT_BLOB


def test_static_renderer_resolves_only_the_expected_django_tokens():
    rendered = MODULE.render_static(SOURCE.read_bytes())
    assert rendered.lstrip().startswith(b"<!doctype html>")
    assert b"{{" not in rendered
    assert b"{%" not in rendered
    assert b".navlinks{gap:12px}}" in rendered  # CSS closing braces are valid HTML content
    assert b"https://mojprop.top/" in rendered


def test_static_catalog_has_fixed_products_and_keeps_signal_gate_closed():
    rendered = MODULE.render_static(SOURCE.read_bytes()).lower()
    for marker in (b"starter30", b"9.90", b"29.90", b"79.90",
                   b"direct checkout is not yet released",
                   b"/mojprop-starter30-checkout/"):
        assert marker in rendered
    assert b"manual invoice" not in rendered
    assert b"moj-prop-01" not in rendered


def test_renderer_refuses_unreviewed_source_bytes():
    source = SOURCE.read_bytes().replace(b"Starter30", b"Starter 30", 1)
    try:
        MODULE.render_static(source)
    except MODULE.ReleaseGate as exc:
        assert str(exc) == "SOURCE_NOT_REVIEWED_GIT_BLOB"
    else:
        raise AssertionError("unreviewed source was accepted")
