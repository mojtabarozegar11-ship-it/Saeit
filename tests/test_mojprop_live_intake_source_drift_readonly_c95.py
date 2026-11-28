"""True-source contract tests for the read-only cPanel Moj Prop intake audit."""
import hashlib
import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from scripts.mojprop_live_intake_source_drift_readonly_c95 import (
    EXPECTED, MAX_SOURCE, ROOT, WEBROOT, exact_git_blob, safe_source_identity, safe_source_state, static_mojprop_route_snapshot
)


class MojPropLiveIntakeDriftTests(unittest.TestCase):
    def test_git_empty_blob_matches_standard_git(self):
        self.assertEqual(exact_git_blob(b""),
                         "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391")

    def test_nonempty_git_blob_framing_matches_independent_hash(self):
        data = b"source\n"
        expected = hashlib.sha1(
            b"blob " + str(len(data)).encode() + bytes((0,)) + data
        ).hexdigest()
        self.assertEqual(exact_git_blob(data), expected)

    def test_fails_closed_on_invalid_source_or_oversize(self):
        for item in ("abc", bytearray(), None, b"x" * (MAX_SOURCE + 1)):
            with self.subTest(what=type(item).__name__):
                with self.assertRaises(ValueError):
                    exact_git_blob(item)

    def test_exact_safe_file_and_changed_file_are_distinct(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "core").mkdir()
            target = root / "core" / "mojprop_views.py"
            data = b"clean source\n"
            target.write_bytes(data)
            target.chmod(0o600)
            ref = exact_git_blob(data)
            self.assertEqual(safe_source_state(root, "core/mojprop_views.py", ref), "matches")
            target.write_bytes(b"unreviewed changes\n")
            self.assertEqual(safe_source_state(root, "core/mojprop_views.py", ref), "drifted")

    def test_live_source_identity_returns_only_git_blob_hash_and_state(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            target = root / "core" / "mojprop_views.py"
            target.parent.mkdir()
            original = b"reviewed source\n"
            target.write_bytes(original)
            target.chmod(0o600)
            state, digest = safe_source_identity(
                root, "core/mojprop_views.py", exact_git_blob(original)
            )
            self.assertEqual(state, "matches")
            self.assertEqual(digest, exact_git_blob(original))
            target.write_bytes(b"other source\n")
            state, digest = safe_source_identity(
                root, "core/mojprop_views.py", exact_git_blob(original)
            )
            self.assertEqual(state, "drifted")
            self.assertEqual(digest, exact_git_blob(b"other source\n"))
            self.assertNotIn(b"other source", repr((state, digest)).encode())

    def test_missing_source_is_explicitly_missing_not_implicitly_matching(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(
                safe_source_state(Path(d), "core/nonexistent.py", "0" * 40),
                "missing"
            )

    def test_unreadable_existing_source_is_not_classified_as_missing(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            target = root / "existing.py"
            target.write_bytes(b"present but unreadable")
            target.chmod(0o600)
            with patch.object(Path, "open", side_effect=PermissionError):
                self.assertEqual(
                    safe_source_state(root, "existing.py",
                                      exact_git_blob(b"present but unreadable")),
                    "unavailable"
                )

    def test_nested_symlink_is_denied_without_following_content(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            outside = root / "outside"
            outside.mkdir()
            (outside / "private.py").write_text("secret")
            (root / "core").symlink_to(outside, target_is_directory=True)
            self.assertEqual(
                safe_source_state(root, "core/private.py", "0" * 40),
                "unavailable"
            )

    def test_source_world_writable_is_denied(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "core").mkdir()
            target = root / "core" / "view.py"
            target.write_text("ok")
            target.chmod(0o606)
            self.assertEqual(
                safe_source_state(root, "core/view.py", exact_git_blob(b"ok")),
                "unsafe"
            )

    def test_source_list_fixed_to_reviewed_mojprop_files(self):
        self.assertEqual(set(EXPECTED), {
            "core/mojprop_views.py",
            "core/mojprop_receipts.py",
            "core/mojprop_accessible_intake.py",
            "config/urls.py",
            "core/management/commands/mojprop_sales_action_queue.py",
        })
        self.assertTrue(all(len(value) == 40 for value in EXPECTED.values()))
        self.assertEqual(EXPECTED["core/mojprop_views.py"],
                         "d69ec8fbf2fb167e716d55ced8abf7952ddcd6aa")
        self.assertEqual(EXPECTED["core/mojprop_receipts.py"],
                         "9fe6eb1ad13857143440517b14b3f2ebcfef6db3")
        self.assertEqual(EXPECTED["core/mojprop_accessible_intake.py"],
                         "dbe747c0f451f0d173872fdd2929a71b3267fadd")
        self.assertEqual(EXPECTED["config/urls.py"],
                         "10e5b040ee0d9661ff28cc1c8498afef94c0c80e")

    def test_all_pins_match_exact_reviewed_source_bytes_in_this_commit(self):
        root = Path(__file__).resolve().parents[1]
        for relative, expected in EXPECTED.items():
            with self.subTest(source=relative):
                source = root / relative
                self.assertTrue(source.is_file(), relative)
                self.assertFalse(source.is_symlink(), relative)
                self.assertEqual(exact_git_blob(source.read_bytes()), expected)

    def test_current_intake_view_matches_current_audited_c95_pin(self):
        root = Path(__file__).resolve().parents[1]
        historical_pin = "12ee5e408f2a50e0571d5e6d91a760644ec210a9"
        archive = root / "docs/mojprop/historical-static-evidence" / (historical_pin + ".py.txt")
        current = root / "core/mojprop_views.py"
        self.assertEqual(exact_git_blob(archive.read_bytes()), historical_pin)
        self.assertEqual(exact_git_blob(current.read_bytes()),
                         EXPECTED["core/mojprop_views.py"])
        self.assertNotEqual(exact_git_blob(current.read_bytes()), historical_pin)
        src = current.read_text(encoding="utf-8")
        self.assertIn("utm_source", src)
        self.assertIn("utm_campaign", src)
        self.assertIn("record_funnel_event(request, \"lead_submit\")", src)
        self.assertIn("@csrf_protect", src)
        self.assertIn("The endpoint records a request for manual review only.", src)

    def test_current_lead_form_source_matches_current_audited_c95_pin(self):
        root = Path(__file__).resolve().parents[1]
        historical_ref = "c792eab57e13044dcb20e71a46dd378e8b946675"
        historical = root / "docs/mojprop/historical-static-evidence" / (historical_ref + ".py.txt")
        current = root / "core/mojprop_accessible_intake.py"
        self.assertEqual(exact_git_blob(historical.read_bytes()), historical_ref)
        candidate = current.read_bytes()
        self.assertEqual(exact_git_blob(candidate),
                         EXPECTED["core/mojprop_accessible_intake.py"])
        self.assertIn(b"Starter30", candidate)
        self.assertIn(b"csrfmiddlewaretoken", candidate)
        self.assertIn(b"consent", candidate)
        old_reviewed_signal = (root / "tests/fixtures/mojprop_signal_prefill_reviewed_source_c8e6de.py.txt").read_bytes()
        self.assertEqual(exact_git_blob(old_reviewed_signal),
                         "c8e6de24ce4d9573395a64222d198be48d989f1b")
        self.assertNotEqual(candidate, old_reviewed_signal)
        approved_addition = ("    if service == \"signals\" and not packages:\n        # This is user-editable suggested copy for a FREE enquiry only.\n        # The submitted CRM request still requires explicit consent,\n        # real contact details, CSRF, validation and server-side acceptance.\n        return service, (\n            \"Please send the free written terms for the educational Signal Desk: \"\n            \"covered markets, market-scenario examples, risk disclosures, \"\n            \"delivery frequency, proposed pricing and cancellation conditions. \"\n            \"I understand this is only a request for information, not a paid \"\n            \"subscription, executed trade or guaranteed trading result.\"\n        )\n").encode("utf-8")
        self.assertEqual(old_reviewed_signal.count(approved_addition), 1)
        previous = old_reviewed_signal.replace(approved_addition, b"", 1)
        self.assertEqual(exact_git_blob(previous),
                         "ee4374977fa82cf80df1244f4617dc1a689c061b")
        self.assertNotEqual(exact_git_blob(current.read_bytes()), historical_ref)

    def test_current_url_source_matches_current_audited_c95_pin(self):
        root = Path(__file__).resolve().parents[1]
        historical_pin = "bdf2b2048c6a3605808cd5029c68b931d10aeaed"
        archive = root / "docs/mojprop/historical-static-evidence" / (historical_pin + ".py.txt")
        current = root / "config/urls.py"
        self.assertEqual(exact_git_blob(archive.read_bytes()), historical_pin)
        self.assertEqual(exact_git_blob(current.read_bytes()), EXPECTED["config/urls.py"])
        source = current.read_text(encoding="utf-8")
        self.assertIn("def _host_aware_home(request):", source)
        self.assertIn('if host in {"mojprop.top", "www.mojprop.top"}:', source)
        self.assertIn('path("", _host_aware_home, name="home")', source)

    def test_live_probe_targets_only_the_discovered_mojprop_app_root(self):
        expected = Path("/home/zomorod2/Saeit-mojprop-candidate-20261122")
        self.assertEqual(ROOT, expected)
        self.assertEqual(WEBROOT, expected)
        self.assertNotIn("Saeit-staging", str(ROOT))
        self.assertNotIn("mojplaywin.com", str(WEBROOT))

    def test_static_route_snapshot_maps_only_literal_mojprop_paths_without_imports(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "config").mkdir()
            urlconf = root / "config" / "urls.py"
            urlconf.write_text(
                "from django.urls import path\n"
                "from core.mojprop_views import mojprop_intake\n"
                "urlpatterns = [\n"
                " path('moj-prop-intake/', mojprop_intake, name='canonical'),\n"
                " path('moj-prop/intake/', mojprop_intake, name='legacy'),\n"
                " path('unrelated/', other_view, name='other'),\n"
                "]\n",
                encoding="utf-8",
            )
            urlconf.chmod(0o600)
            result = static_mojprop_route_snapshot(root)
            self.assertTrue(result["available"])
            self.assertEqual(len(result["routes"]), 2)
            self.assertEqual(
                {(item["route"], item["target_module"], item["target_name"])
                 for item in result["routes"]},
                {
                    ("moj-prop-intake/", "core.mojprop_views", "mojprop_intake"),
                    ("moj-prop/intake/", "core.mojprop_views", "mojprop_intake"),
                },
            )

    def test_static_route_snapshot_fails_closed_for_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "config").mkdir()
            outside = root / "outside.py"
            outside.write_text("urlpatterns = []\n", encoding="utf-8")
            (root / "config" / "urls.py").symlink_to(outside)
            result = static_mojprop_route_snapshot(root)
            self.assertFalse(result["available"])
            self.assertEqual(result["routes"], [])

    def test_live_scan_does_not_import_django_from_unverified_staging_interpreter(self):
        source = (Path(__file__).resolve().parents[1] /
                  "scripts/mojprop_live_intake_source_drift_readonly_c95.py").read_text()
        self.assertNotIn("django.setup()", source)
        self.assertIn("django_route_map_probe_skipped_until_passenger_interpreter_verified", source)


class MojPropModuleStructureSnapshotTests(unittest.TestCase):
    def test_reports_only_allowlisted_imports_and_ast_names(self):
        from scripts.mojprop_live_intake_source_drift_readonly_c95 import (
            static_module_structure_snapshot,
        )
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "core").mkdir()
            target = root / "core" / "mojprop_views.py"
            target.write_text(
                "import os\n"
                "from django.http import JsonResponse\n"
                "from .models import MojPropRequest\n"
                "def mojprop_intake(request):\n    return None\n"
                "class Receipt:\n"
                "    def status(self):\n        return None\n"
                "SECRET = 'never emit this literal'\n",
                encoding="utf-8",
            )
            target.chmod(0o600)
            result = static_module_structure_snapshot(root, "core/mojprop_views.py")
            self.assertTrue(result["available"])
            self.assertEqual(result["imports"], [".models", "django.http"])
            self.assertEqual(result["symbols"], ["Receipt", "mojprop_intake"])
            self.assertEqual(result["methods"], ["Receipt.status"])
            self.assertNotIn("never emit", repr(result))
            self.assertNotIn("SECRET", repr(result))
            self.assertFalse(result["expected_symbols_match"])

    def test_rejects_symlink_unknown_path_and_unsafe_permissions(self):
        from scripts.mojprop_live_intake_source_drift_readonly_c95 import (
            static_module_structure_snapshot,
        )
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "core").mkdir()
            outside = root / "outside.py"
            outside.write_text("def hidden():\n    pass\n", encoding="utf-8")
            target = root / "core" / "mojprop_views.py"
            target.symlink_to(outside)
            result = static_module_structure_snapshot(root, "core/mojprop_views.py")
            self.assertFalse(result["available"])
            self.assertEqual(result["symbols"], [])
            self.assertFalse(static_module_structure_snapshot(root, "core/unknown.py")["available"])
            target.unlink()
            target.write_text("def mojprop_intake(request):\n    pass\n", encoding="utf-8")
            target.chmod(0o606)
            self.assertFalse(static_module_structure_snapshot(root, "core/mojprop_views.py")["available"])

    def test_expected_inventory_is_fixed_to_three_drifted_sources(self):
        from scripts.mojprop_live_intake_source_drift_readonly_c95 import (
            EXPECTED_TOP_LEVEL_SYMBOLS,
        )
        self.assertEqual(set(EXPECTED_TOP_LEVEL_SYMBOLS), {
            "config/urls.py",
            "core/mojprop_views.py",
            "core/mojprop_accessible_intake.py",
        })
        self.assertIn("mojprop_intake", EXPECTED_TOP_LEVEL_SYMBOLS["core/mojprop_views.py"])
        self.assertIn("request_form", EXPECTED_TOP_LEVEL_SYMBOLS["core/mojprop_accessible_intake.py"])
