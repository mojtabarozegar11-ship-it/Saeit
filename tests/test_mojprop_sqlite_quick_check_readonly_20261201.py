import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import mojprop_sqlite_quick_check_readonly_20261201 as probe


class ReadOnlySQLiteQuickCheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root / "sample.sqlite3"
        connection = sqlite3.connect(self.path)
        try:
            connection.executescript(
                "CREATE TABLE ledger (id INTEGER PRIMARY KEY, amount INTEGER);"
                "CREATE INDEX ledger_amount_idx ON ledger(amount);"
                "INSERT INTO ledger(amount) VALUES (10), (20), (30);"
            )
            connection.commit()
        finally:
            connection.close()
        self.before = self.path.stat()

    def tearDown(self):
        self.temp.cleanup()

    def _inspect(self, path=None):
        target = path or self.path
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        with patch.object(probe, "ROOT", self.root):
            return probe.inspect_one(
                target.name, target.stat().st_size, digest
            )

    def test_quick_check_and_metadata_are_read_only(self):
        result = self._inspect()
        self.assertEqual(result["sqlite_quick_check"], "ok")
        self.assertEqual(result["user_table_names"], ["ledger"])
        self.assertTrue(result["sha256_verified"])
        self.assertTrue(result["source_unchanged"])
        after = self.path.stat()
        self.assertEqual(
            (self.before.st_ino, self.before.st_size, self.before.st_mtime_ns),
            (after.st_ino, after.st_size, after.st_mtime_ns),
        )

    def test_hash_mismatch_fails_closed(self):
        with patch.object(probe, "ROOT", self.root):
            with self.assertRaisesRegex(ValueError, "SOURCE_SHA256_MISMATCH"):
                probe.inspect_one(
                    self.path.name, self.path.stat().st_size, "0" * 64
                )

    def test_sqlite_sidecar_fails_closed(self):
        (self.root / (self.path.name + "-wal")).write_bytes(b"")
        with patch.object(probe, "ROOT", self.root):
            with self.assertRaisesRegex(ValueError, "SQLITE_SIDECAR_PRESENT"):
                probe.inspect_one(
                    self.path.name,
                    self.path.stat().st_size,
                    hashlib.sha256(self.path.read_bytes()).hexdigest(),
                )

    def test_symlink_is_rejected(self):
        link = self.root / "linked.sqlite3"
        link.symlink_to(self.path)
        with patch.object(probe, "ROOT", self.root):
            with self.assertRaisesRegex(ValueError, "SOURCE_NOT_OWNER_CONTROLLED_REGULAR_FILE"):
                probe.inspect_one(
                    link.name, self.path.stat().st_size,
                    hashlib.sha256(self.path.read_bytes()).hexdigest(),
                )


if __name__ == "__main__":
    unittest.main()
