"""Exercise disk failures and startup recovery without touching application data."""

import os
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QMessageBox

from najjars_dent.app import open_ledger, recover_offline
from najjars_dent.backups import automatic_backup, backup_folder, create_backup
from najjars_dent.ledger import Ledger
from najjars_dent.ui.backups import AutomaticBackups


class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.path = root / "ledger.sqlite3"
        self.copy = backup_folder(self.path) / "manual.sqlite3"
        with closing(Ledger(self.path)) as ledger:
            self.doctor = ledger.open_doctor("Demo")
            self.sheet = ledger.open_sheet(self.doctor.id, "2027-01")
            self.saved = ledger.save(
                self.sheet, ledger.revision(self.sheet), "New note", note="תודה"
            )
            create_backup(self.path, self.copy)

    def test_missing_database_does_not_open_a_new_blank_ledger(self):
        self.path.unlink()
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel
        ):
            self.assertIsNone(open_ledger(self.path))
        self.assertFalse(self.path.exists())
        with (
            patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ),
            patch("najjars_dent.app.choose_restore", return_value=self.copy),
            closing(open_ledger(self.path)) as recovered,
        ):
            self.assertEqual(recovered.revision(self.sheet), self.saved)

    def test_damaged_file_is_preserved_and_journals_are_never_detached(self):
        self.path.write_bytes(b"damaged original")
        journal = Path(f"{self.path}-journal")
        journal.write_bytes(b"do not detach")
        with self.assertRaises(OSError):
            recover_offline(self.path, self.copy)
        self.assertEqual(self.path.read_bytes(), b"damaged original")
        journal.unlink()
        with (
            patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ),
            patch.object(QMessageBox, "information"),
            patch("najjars_dent.app.choose_restore", return_value=self.copy),
            closing(open_ledger(self.path)) as recovered,
        ):
            self.assertEqual(recovered.revision(self.sheet), self.saved)
        original = next(self.copy.parent.glob("*.original"))
        self.assertEqual(original.read_bytes(), b"damaged original")

    def test_interrupted_transaction_preserves_last_commit(self):
        # A separate process exits with an uncommitted deletion and no cleanup.
        script = """
import sqlite3, os, sys
db = sqlite3.connect(sys.argv[1])
db.execute('BEGIN IMMEDIATE')
db.execute('DELETE FROM revisions')
os._exit(25)
"""
        result = subprocess.run(
            [sys.executable, "-c", script, str(self.path)], timeout=10
        )
        self.assertEqual(result.returncode, 25)
        with closing(Ledger(self.path)) as reopened:
            self.assertEqual(reopened.revision(self.sheet), self.saved)
            self.assertEqual(
                reopened.connection.execute("PRAGMA synchronous").fetchone()[0], 3
            )

    def test_quitting_during_backup_includes_last_edit(self):
        with closing(Ledger(self.path)) as ledger:
            worker = AutomaticBackups(ledger, None)
            worker.start_monitoring()
            try:
                new = ledger.save(self.sheet, self.saved, "Changed", note="Last edit")
            finally:
                worker.finish()
            self.assertFalse(worker.isRunning())
        with closing(Ledger(self.copy.parent / "latest.sqlite3")) as latest:
            self.assertEqual(latest.revision(self.sheet), new)

    def test_corrupt_content_never_replaces_good_backup_even_on_same_day(self):
        verified = set()
        automatic_backup(self.path, verified)
        latest = self.copy.parent / "latest.sqlite3"
        original = latest.read_bytes()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE revisions SET entries=x'00' WHERE number=2")
        with self.assertRaises(sqlite3.DataError):
            automatic_backup(self.path, verified)
        self.assertEqual(original, latest.read_bytes())

    def test_failed_upgrade_backup_leaves_old_schema_intact(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("ALTER TABLE doctors DROP COLUMN archived")
        with patch(
            "najjars_dent.ledger.create_backup", side_effect=OSError("Disk full")
        ):
            with self.assertRaises(OSError):
                Ledger(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertNotIn(
                "archived", [r[1] for r in db.execute("PRAGMA table_info(doctors)")]
            )
        with closing(Ledger(self.path)) as ledger:
            self.assertEqual(ledger.revision(self.sheet), self.saved)
        self.assertEqual(
            len(list(self.copy.parent.glob("before-upgrade-*.sqlite3"))), 1
        )
