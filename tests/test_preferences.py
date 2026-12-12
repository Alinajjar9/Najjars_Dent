"""Preference reads and writes use disposable INI files."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from najjars_dent.models import DEFAULT_VAT_RATE
from najjars_dent.preferences import DEFAULT_SCALE, Preferences
from najjars_dent.ui.settings import SettingsDialog


class PreferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "settings.ini"

    def load(self):
        return Preferences(QSettings(str(self.path), QSettings.Format.IniFormat))

    def test_old_ini_values_survive_restart(self):
        self.path.write_text(
            "[General]\ntheme=dark\n[vat]\nenabled=false\nrate=1725\n"
            "[worksheet]\nscreen_scale=125\nprint_scale=85\n"
            "print_language=hebrew\nblack_and_white=true\n",
            encoding="utf-8",
        )
        prefs = self.load()
        self.assertEqual(prefs.theme, "dark")
        self.assertEqual(prefs.vat_rate, 1725)
        self.assertEqual((prefs.screen_scale, prefs.print_scale), (125, 85))
        self.assertEqual(prefs.print_language, "hebrew")
        self.assertTrue(prefs.black_and_white)

    def test_malformed_values_fall_back_to_defaults(self):
        prefs = self.load()
        prefs.settings.setValue("theme", "purple")
        prefs.settings.setValue("worksheet/print_language", ["hebrew", "english"])
        prefs.settings.setValue("worksheet/black_and_white", "unknown")
        self.assertEqual(prefs.theme, "light")
        self.assertEqual(prefs.print_language, "both")
        self.assertFalse(prefs.black_and_white)
        for value in (True, "not a number", 123.5, ["bad"], None):
            with self.subTest(value=value):
                prefs.settings.setValue("vat/rate", value)
                prefs.settings.setValue("worksheet/screen_scale", value)
                self.assertEqual(prefs.vat_rate, DEFAULT_VAT_RATE)
                self.assertEqual(prefs.screen_scale, DEFAULT_SCALE)

    def test_secondary_backup_selection_persists_and_can_be_disabled(self):
        folder = self.root / "Najjar Dent backups-123456789abc"
        self.load().set_secondary_backup(folder)
        self.assertEqual(self.load().secondary_backup, folder)
        self.load().set_secondary_backup(None)
        self.assertIsNone(self.load().secondary_backup)

    def blocked_dialog(self):
        # A regular file in place of the parent directory forces a real sync failure.
        self.path.write_text("occupied", encoding="utf-8")
        self.path = self.path / "blocked.ini"
        prefs = self.load()
        return SettingsDialog(None, prefs, self.root / "ledger.sqlite3")

    def test_failed_theme_sync_resets_switch_and_warns_once(self):
        dialog = self.blocked_dialog()
        with patch.object(QMessageBox, "warning") as warn:
            dialog.theme.click()
        warn.assert_called_once()
        self.assertFalse(dialog.theme.isChecked())
        self.assertEqual(dialog.preferences.theme, "light")

    def test_failed_settings_sync_keeps_previous_values_and_pending_edits(self):
        dialog = self.blocked_dialog()
        dialog.screen_scale.setValue(170)
        dialog.edit_rate.click()
        dialog.vat_rate.setValue(13)
        with (
            patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ),
            patch.object(QMessageBox, "warning") as warn,
        ):
            dialog.accept()
        warn.assert_called_once()
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.screen_scale.value(), 170)
        self.assertEqual(dialog.vat_rate.value(), 13)
        self.assertEqual(dialog.preferences.screen_scale, DEFAULT_SCALE)
        self.assertEqual(dialog.preferences.vat_rate, DEFAULT_VAT_RATE)
