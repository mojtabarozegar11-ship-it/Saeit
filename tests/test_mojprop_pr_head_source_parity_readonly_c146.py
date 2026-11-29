"""C146 tests for fixed allowlist, Git blob parity and path safety."""
from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path
import unittest

from scripts import mojprop_pr_head_source_parity_readonly_c146 as probe


class SourceParityC146Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.home=Path(self.tmp.name)/"home"
        self.home.mkdir()
        self.root=self.home/"public_html"
        self.root.mkdir()
        self.manifest={p:"0"*40 for p in probe.ALLOWED_PATHS}

    def tearDown(self):
        self.tmp.cleanup()

    def test_exact_blob_match_and_drift_detection(self):
        first=probe.ALLOWED_PATHS[0]
        data=b"wsgi source\n"
        (self.root/first).write_bytes(data)
        self.manifest[first]=probe.git_blob_sha(data)
        result=probe.inspect_sources(self.root,self.manifest,owner_uid=__import__("os").geteuid())
        self.assertEqual(result["files"][first],"matches_pr_head")
        self.assertEqual(result["files"][probe.ALLOWED_PATHS[1]],"missing")
        self.assertEqual(result["counts"]["matches_pr_head"],1)
        fingerprint = result["fingerprints"][first]
        self.assertEqual(fingerprint["observed_blob_prefix"], probe.git_blob_sha(data)[:16])
        self.assertEqual(fingerprint["expected_blob_prefix"], probe.git_blob_sha(data)[:16])

    def test_load_manifest_rejects_unlisted_path(self):
        import base64,json
        bad={**self.manifest,"../../etc/passwd":"0"*40}
        encoded=base64.b64encode(json.dumps(bad).encode()).decode()
        with self.assertRaises(ValueError):
            probe.load_manifest(encoded)

    def test_resolve_docroot_rejects_external_path(self):
        with self.assertRaises(ValueError):
            probe.resolve_docroot("/tmp/elsewhere",home=self.home)

    def test_resolve_docroot_rejects_symlink(self):
        link=self.home/"alias"
        link.symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(ValueError):
            probe.resolve_docroot(str(link),home=self.home)

    def test_source_symlink_is_unsafe(self):
        first=probe.ALLOWED_PATHS[0]
        target=self.root/"actual.py"
        target.write_text("value=1\n")
        (self.root/first).symlink_to(target)
        result=probe.inspect_sources(self.root,self.manifest,owner_uid=__import__("os").geteuid())
        self.assertEqual(result["files"][first],"unsafe")

    def test_source_content_never_returned(self):
        first=probe.ALLOWED_PATHS[0]
        marker="THIS_IS_SECRET_SOURCE_CONTENT"
        (self.root/first).write_text(marker)
        result=probe.inspect_sources(self.root,self.manifest,owner_uid=__import__("os").geteuid())
        self.assertNotIn(marker,str(result))
        fingerprint = result["fingerprints"][first]
        self.assertEqual(fingerprint["observed_blob_prefix"], probe.git_blob_sha(marker.encode())[:16])
        self.assertNotIn(marker, str(fingerprint))

if __name__=="__main__":
    unittest.main()
