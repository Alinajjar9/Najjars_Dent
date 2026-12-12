import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMessageBox

from najjars_dent.models import Entry, Sheet
from najjars_dent.ui.dialogs import EntryDialog
from najjars_dent.ui.drafts import DraftStore
from najjars_dent.ui.monthly import NoteDialog, PaymentDialog


class DraftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.store = DraftStore(root / "ledger.sqlite3")
        self.sheet = Sheet(1, 2, "2027-01")

    def test_idle_draft_keeps_incomplete_input_and_resumes(self):
        dialog = EntryDialog(None, Entry("Demo", "Work", price=123))
        self.store.watch(dialog, self.sheet, 3, "entry", 4)
        dialog.fields["work"].setPlainText("New text\nשורה נוספת")
        dialog.fields["price"].setText("12.")
        dialog.fields["date"].setText("31/")
        self.assertIsNone(self.store.read(self.sheet))
        QTest.qWait(550)
        draft = self.store.read(self.sheet)
        self.assertEqual((draft.version, draft.kind, draft.index), (3, "entry", 4))
        self.assertIn("31/", draft.as_text())
        self.assertIsNone(self.store.read(Sheet(3, 2, "2027-02")))
        if os.name == "posix":
            path = next(self.store.folder.glob("*.json"))
            self.assertEqual(self.store.folder.stat().st_mode & 0o777, 0o700)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        reopened = EntryDialog(None, Entry("Demo", "Work", price=123))
        self.store.watch(reopened, self.sheet, 3, "entry", 4, draft)
        self.assertEqual(reopened.fields["work"].toPlainText(), "New text\nשורה נוספת")
        self.assertEqual(reopened.fields["price"].text(), "12.")
        self.assertEqual(reopened.fields["date"].text(), "31/")

    def test_clearing_existing_note_needs_confirmation_on_all_exit_paths(self):
        dialog = NoteDialog(None, "Previous note")
        self.store.watch(dialog, self.sheet, 2, "note", None)
        dialog.show()
        dialog.text.clear()
        cancel = dialog.findChild(QDialogButtonBox).button(
            QDialogButtonBox.StandardButton.Cancel
        )
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel
        ) as question:
            cancel.click()
            QTest.keyClick(dialog, Qt.Key.Key_Escape)
            dialog.close()
            self.assertEqual(question.call_count, 3)
            self.assertEqual(
                question.call_args.args[-1], QMessageBox.StandardButton.Cancel
            )
        self.assertTrue(dialog.isVisible())
        self.assertEqual(self.store.read(self.sheet).values, {"note": ""})
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Discard
        ):
            dialog.close()
        self.assertFalse(dialog.isVisible())
        self.assertIsNone(self.store.read(self.sheet))

    def test_accept_flushes_immediately_and_allows_retry_before_commit(self):
        dialog = PaymentDialog(None)
        self.store.watch(dialog, self.sheet, 4, "payment", None)
        dialog.method.setText("כרטיס")
        dialog.date.setText("05/01/2027")
        for amount in ("10.25", "15.50"):
            dialog.amount.setText(amount)
            QTimer.singleShot(0, dialog.accept)
            self.assertEqual(dialog.exec(), QDialog.DialogCode.Accepted)
            self.assertEqual(self.store.read(self.sheet).values["amount"], amount)
        self.store.discard(self.sheet)
        self.assertIsNone(self.store.read(self.sheet))

    def test_failed_write_preserves_previous_draft_and_warns_once(self):
        dialog = NoteDialog(None, "")
        self.store.watch(dialog, self.sheet, 1, "note", None)
        dialog.text.setPlainText("Saved draft")
        dialog.accept()
        with (
            patch.object(self.store, "_write", side_effect=OSError("Disk full")),
            patch.object(QMessageBox, "warning") as warning,
        ):
            dialog.text.setPlainText("Newer draft")
            dialog.accept()
            dialog.accept()
            warning.assert_called_once()
        self.assertEqual(self.store.read(self.sheet).values["note"], "Saved draft")
        dialog.accept()
        self.assertEqual(self.store.read(self.sheet).values["note"], "Newer draft")

    def test_corrupt_or_unrelated_draft_is_preserved(self):
        dialog = NoteDialog(None, "")
        self.store.watch(dialog, self.sheet, 1, "note", None)
        dialog.text.setPlainText("Draft")
        dialog.accept()
        with self.assertRaises(OSError):
            self.store.read(Sheet(self.sheet.id, 9, "2027-02"))
        path = next(self.store.folder.glob("*.json"))
        path.write_bytes(b"broken")
        with self.assertRaises(OSError):
            self.store.read(self.sheet)
        self.assertEqual(path.read_bytes(), b"broken")

    def test_conflict_after_disk_failure_allows_draft_retry(self):
        dialog = NoteDialog(None, "")
        self.store.watch(dialog, self.sheet, 2, "note", None)
        dialog.text.setPlainText("Unsaved text")
        with (
            patch.object(self.store, "_write", side_effect=OSError("Disk full")),
            patch.object(QMessageBox, "warning"),
        ):
            dialog.accept()
        with patch.object(
            QMessageBox, "exec", return_value=QMessageBox.StandardButton.Retry
        ) as retry:
            dialog.draft_guard.preserve_on_conflict()
            retry.assert_called_once()
        self.assertEqual(self.store.read(self.sheet).values["note"], "Unsaved text")
