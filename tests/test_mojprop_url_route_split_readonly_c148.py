"""C148 tests for route path/name vs view target signature comparisons."""
from __future__ import annotations
import ast,base64,json,unittest
from pathlib import Path
from scripts import mojprop_url_route_split_readonly_c148 as probe

class UrlRouteSplitC148Tests(unittest.TestCase):
    def test_same_paths_different_views(self):
        a=probe.signatures(b"from django.urls import path\nurlpatterns=[path('x/',first,name='x')]\n")
        b=probe.signatures(b"from django.urls import path\nurlpatterns=[path('x/',second,name='x')]\n")
        self.assertEqual(probe._compare(a,b,"pattern_name")["exact_match"],True)
        self.assertFalse(probe._compare(a,b,"view_target")["exact_match"])
        self.assertEqual(probe._compare(a,b,"full_route")["added_count"],1)
    def test_different_paths_same_view(self):
        a=probe.signatures(b"from django.urls import path\nurlpatterns=[path('x/',view,name='x')]\n")
        b=probe.signatures(b"from django.urls import path\nurlpatterns=[path('y/',view,name='y')]\n")
        self.assertFalse(probe._compare(a,b,"pattern_name")["exact_match"])
        self.assertTrue(probe._compare(a,b,"view_target")["exact_match"])
    def test_output_signatures_do_not_reveal_route_values(self):
        a=probe.signatures(b"from django.urls import path\nurlpatterns=[path('secret-route/',secret_view,name='secret_name')]\n")
        self.assertNotIn("secret-route",str(a))
        self.assertNotIn("secret_view",str(a))
        self.assertNotIn("secret_name",str(a))
    def test_manifest_rejects_shape_mismatch(self):
        bad={"pattern_name":[]}
        with self.assertRaises(ValueError):probe._manifest(base64.b64encode(json.dumps(bad).encode()).decode())
    def test_expr_uses_version_neutral_ast_dump(self):
        node=ast.parse("urlpatterns = [path('x/', view)]").body[0].value
        self.assertEqual(probe._expr(node),ast.dump(node,include_attributes=False))
        self.assertNotIn("path(",probe._expr(node))
    def test_dynamic_route_classified(self):
        a=probe.signatures(b"from django.urls import re_path\nurlpatterns=[re_path(regex,view)]\n")
        self.assertEqual(a["route_kinds"],{"re_path_dynamic":1})
        self.assertEqual(a["dynamic_pattern_count"],1)

if __name__=="__main__":unittest.main()
