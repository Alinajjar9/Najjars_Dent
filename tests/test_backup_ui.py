"""Exercise the backup dialog using a temporary profile and drive."""

import os
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

from najjars_dent.backups import automatic_backup, backup_folder, create_backup
from najjars_dent.ledger import Ledger
from najjars_dent.preferences import Preferences
from najjars_dent.ui.backups import BackupDialog


class BackupDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.drive = self.root / "drive"
        self.drive.mkdir()
        self.ledger = self.enterContext(closing(Ledger(self.root / "ledger.sqlite3")))
        doctor = self.ledger.open_doctor("Demo")
        self.sheet = self.ledger.open_sheet(doctor.id, "2027-01")
        self.dialog = BackupDialog(None, self.ledger, self.preferences())
        self.addCleanup(self.dialog.close)
        self.enterContext(patch.object(QMessageBox, "information"))
        self.enterContext(
            patch.object(QMessageBox, "warning", side_effect=AssertionError)
        )

    def preferences(self):
        return Preferences(
            QSettings(str(self.root / "settings.ini"), QSettings.Format.IniFormat)
        )

    def test_manual_backup_opens_with_saved_worksheet(self):
        with patch.object(
            QFileDialog, "getExistingDirectory", return_value=str(self.drive)
        ):
            self.dialog._save_copy()
        (path,) = self.drive.glob("*.sqlite3")
        with closing(Ledger(path)) as copy:
            self.assertEqual(
                copy.revision(self.sheet), self.ledger.revision(self.sheet)
            )

    def test_open_folder_points_to_local_backups(self):
        self.assertFalse(self.dialog.open_folder.isEnabled())
        automatic_backup(self.ledger.path)
        dialog = BackupDialog(None, self.ledger, self.preferences())
        self.addCleanup(dialog.close)
        with patch.object(QDesktopServices, "openUrl", return_value=True) as opened:
            dialog.open_folder.click()
        folder = backup_folder(self.ledger.path)
        opened.assert_called_once_with(QUrl.fromLocalFile(str(folder)))

    def test_second_drive_status_fits_when_folder_is_long_or_missing(self):
        parent = self.drive / ("long-folder-name-" * 8)
        parent.mkdir()
        self.dialog.show()
        self.assertTrue(QTest.qWaitForWindowExposed(self.dialog))
        with patch.object(
            QFileDialog, "getExistingDirectory", return_value=str(parent)
        ):
            self.dialog.choose.click()
        QTest.qWait(20)  # Let the nested card and dialog finish resizing.
        folder = self.preferences().secondary_backup
        location = self.dialog.location
        self.assertEqual(location.toolTip(), str(folder))
        self.assertTrue(self.dialog.stop_copy.isVisible())
        self.assertGreaterEqual(location.height(), location.sizeHint().height())
        self.assertGreaterEqual(location.width(), location.sizeHint().width())
        folder.rename(parent / "disconnected")
        self.dialog._show_secondary()
        self.app.processEvents()
        self.assertIn("Reconnect", location.text())
        self.assertGreaterEqual(location.height(), location.sizeHint().height())
        self.dialog._stop_secondary()
        self.assertFalse(self.dialog.stop_copy.isVisible())
        self.assertEqual(location.toolTip(), "")

    def test_turning_off_second_folder_keeps_existing_backups(self):
        with patch.object(
            QFileDialog, "getExistingDirectory", return_value=str(self.drive)
        ):
            self.dialog._choose_secondary()
        folder = self.preferences().secondary_backup
        self.assertIsNotNone(folder)
        self.assertEqual(folder.parent, self.drive)
        automatic_backup(self.ledger.path, secondary=folder)
        latest = folder / "latest.sqlite3"
        saved = latest.read_bytes()
        self.dialog._stop_secondary()
        self.assertIsNone(self.preferences().secondary_backup)
        self.assertEqual(latest.read_bytes(), saved)

    def test_incorrect_restore_confirmation_preserves_newer_edits(self):
        backup = create_backup(self.ledger.path, self.drive / "old.sqlite3")
        current = self.ledger.revision(self.sheet)
        newer = self.ledger.save(self.sheet, current, "Note added", note="Keep this")
        with (
            patch.object(
                QFileDialog, "getOpenFileName", return_value=(str(backup), "")
            ),
            patch.object(QInputDialog, "getText", return_value=("restore", True)),
        ):
            self.dialog._restore()
        self.assertEqual(self.ledger.revision(self.sheet), newer)
