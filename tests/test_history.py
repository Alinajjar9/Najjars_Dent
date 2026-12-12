import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from najjars_dent.ledger import Ledger
from najjars_dent.models import Entry, Payment
from najjars_dent.ui.history import HistoryDialog


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.ledger = Ledger(root / "ledger.sqlite3")
        self.addCleanup(self.ledger.close)
        doctor = self.ledger.open_doctor("Demo")
        self.sheet = self.ledger.open_sheet(doctor.id, "2027-01")
        self.previous = self.ledger.save(
            self.sheet,
            self.ledger.revision(self.sheet),
            "Filled worksheet",
            entries=(Entry("Demo", "כתר", price=10000),),
            note="January",
            payments=(Payment(1000, "Card", "2027-01-03"),),
        )
        self.current = self.ledger.save(
            self.sheet, self.previous, "Cleared", entries=(), note="", payments=()
        )
        self.dialog = HistoryDialog(None, self.ledger, self.sheet, doctor.name)
        self.addCleanup(self.dialog.close)

    def test_only_changed_version_can_be_confirmed_and_dialog_never_writes(self):
        dialog = self.dialog
        self.assertFalse(dialog.restore_button.isEnabled())
        dialog.versions.setCurrentRow(2)  # Original blank sheet matches current data.
        self.assertFalse(dialog.restore_button.isEnabled())
        dialog.versions.setCurrentRow(1)
        self.assertTrue(dialog.restore_button.isEnabled())
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.No
        ):
            dialog.restore_button.click()
        self.assertIsNone(dialog.restore_revision)
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ):
            dialog.restore_button.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.restore_revision, self.previous)
        self.assertEqual(self.ledger.revision(self.sheet), self.current)

    def test_unreadable_version_clears_all_preview_data(self):
        dialog = self.dialog
        dialog.versions.setCurrentRow(1)
        with self.ledger.connection as db:
            db.execute("UPDATE revisions SET entries = ? WHERE number = 1", (b"bad",))
        dialog.versions.setCurrentRow(2)
        self.assertEqual(dialog.table.rowCount(), 0)
        self.assertEqual(dialog.summary.text(), "")
        self.assertTrue(dialog.details.isHidden())
        self.assertFalse(dialog.restore_button.isEnabled())
        dialog.versions.setCurrentRow(1)
        self.assertFalse(dialog.details.isHidden())
        self.assertTrue(dialog.restore_button.isEnabled())

    def test_concurrent_edit_prevents_restore(self):
        self.dialog.versions.setCurrentRow(1)
        self.ledger.save(self.sheet, self.current, "Note added", note="New edit")
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ):
            self.dialog.restore_button.click()
        self.assertIsNone(self.dialog.restore_revision)
        self.assertFalse(self.dialog.restore_button.isEnabled())
        self.assertEqual(self.ledger.revision(self.sheet).note, "New edit")
