"""C149 tests critical MojProp route contract matching and redaction."""
from __future__ import annotations
import ast,base64,json,unittest,tempfile
from pathlib import Path
from scripts import mojprop_critical_routes_readonly_c149 as probe

class CriticalRoutesC149Tests(unittest.TestCase):
    def setUp(self):
        self.source=b"""
from django.urls import path
from core.mojprop_views import mojprop_intake, mojprop_receipt_status
urlpatterns = [
 path('moj-prop-intake/', mojprop_intake, name='mojprop_intake'),
 path('moj-prop-status/', mojprop_receipt_status, name='mojprop_receipt_status'),
]
"""
    def test_route_map_detects_view_change(self):
        a,_=probe._route_map(self.source)
        b,_=probe._route_map(self.source.replace(b"path('moj-prop-intake/', mojprop_intake,",b"path('moj-prop-intake/', other_intake,"))
        self.assertNotEqual(a["mojprop_intake"][0]["view"],b["mojprop_intake"][0]["view"])
    def test_route_map_does_not_emit_source(self):
        a,_=probe._route_map(self.source)
        serialized=json.dumps(a)
        self.assertNotIn("moj-prop-intake",serialized)
        signature_only=json.dumps(a["mojprop_intake"])
        self.assertNotIn("moj-prop-intake",signature_only)
        self.assertNotIn("mojprop_intake",signature_only)
    def test_manifest_requires_all_contracts(self):
        bad={"schema":"mojprop.critical_routes.c149.v1","routes":{}}
        with self.assertRaises(ValueError):
            probe._load_manifest(base64.b64encode(json.dumps(bad).encode()).decode())
    def test_route_contract_inventory_is_fixed(self):
        self.assertEqual(len(probe.ROUTES),11)
        self.assertEqual(len({x[0] for x in probe.ROUTES}),11)
    def test_manifest_builds_expected_critical_route_set(self):
        lines=["from django.urls import path"]
        for route_id,name in probe.ROUTES:
            lines.append(f"path('{route_id}/', view_{route_id}, name='{name}')")
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); (root/"config").mkdir()
            (root/"config"/"urls.py").write_text("\n".join(lines))
            encoded=probe.build_manifest(root)
            decoded=probe._load_manifest(encoded)
            self.assertEqual(set(decoded["routes"]),{x[0] for x in probe.ROUTES})

if __name__=="__main__":unittest.main()
