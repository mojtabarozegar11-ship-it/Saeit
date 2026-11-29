"""C147 tests: AST symbol parity without exposing source text or names."""
from __future__ import annotations

import base64
import json
import tempfile
from pathlib import Path
import unittest

from scripts import mojprop_docroot_ast_drift_readonly_c147 as probe


class DocrootAstDriftC147Tests(unittest.TestCase):
    def test_symbols_compare_without_values(self):
        expected=probe.symbol_manifest(
            b"import os\nSECRET_KEY='not-visible'\nFOO=1\ndef alpha(): pass\n", 
            "core/mojprop_views.py"
        )
        actual=probe.symbol_manifest(
            b"import os\nSECRET_KEY='different'\nFOO=2\ndef beta(): pass\n", 
            "core/mojprop_views.py"
        )
        diff=probe._compare(expected,actual)
        self.assertEqual(diff["functions"]["added_count"],1)
        self.assertEqual(diff["functions"]["removed_count"],1)
        self.assertTrue(diff["imports"]["exact_match"])
        self.assertTrue(diff["assignments"]["exact_match"])
        self.assertNotIn("SECRET_KEY",str(expected))
        self.assertNotIn("not-visible",str(expected))
        self.assertNotIn("different",str(actual))

    def test_url_routes_are_hashed_and_counted(self):
        source=b"from django.urls import path\nurlpatterns=[path('a/', view, name='a')]\n"
        manifest=probe.symbol_manifest(source,"config/urls.py")
        self.assertEqual(len(manifest["routes"]),1)
        self.assertNotIn("a/",str(manifest))
        self.assertNotIn("view",str(manifest))

    def test_manifest_has_exact_allowlist(self):
        expected={p:{"functions":[],"classes":[],"imports":[],"assignments":[],"routes":[]} for p in probe.PATHS}
        encoded=base64.b64encode(json.dumps({
            "schema":"mojprop.pr_ast_manifest.c147.v1","files":expected
        }).encode()).decode()
        self.assertEqual(set(probe.load_manifest(encoded)),set(probe.PATHS))
        expected["../../etc/passwd"]={"functions":[],"classes":[],"imports":[],"assignments":[],"routes":[]}
        encoded=base64.b64encode(json.dumps({
            "schema":"mojprop.pr_ast_manifest.c147.v1","files":expected
        }).encode()).decode()
        with self.assertRaises(ValueError):
            probe.load_manifest(encoded)

    def test_route_changes_detected(self):
        a=probe.symbol_manifest(b"from django.urls import path\nurlpatterns=[path('a/', view, name='a')]\n","config/urls.py")
        b=probe.symbol_manifest(b"from django.urls import path\nurlpatterns=[path('b/', view, name='b')]\n","config/urls.py")
        self.assertEqual(probe._compare(a,b)["routes"]["added_count"],1)
        self.assertEqual(probe._compare(a,b)["routes"]["removed_count"],1)

    def test_ast_parse_failure_can_be_classified(self):
        with self.assertRaises(SyntaxError):
            probe.symbol_manifest(b"def broken(:\n", "core/mojprop_views.py")

if __name__=="__main__":
    unittest.main()
