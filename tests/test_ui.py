"""Desktop tests using temporary files and an offscreen Qt window."""

import os
import shutil
import sqlite3
import subprocess
import tomllib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QMessageBox,
    QPushButton,
    QTabWidget,
)

from najjars_dent.ledger import Ledger
from najjars_dent.models import DEFAULT_VAT_RATE, MONTH_NAMES, Entry, Payment
from najjars_dent.pdf import export_pdf
from najjars_dent.preferences import Preferences
from najjars_dent.ui.dialogs import ArchiveDoctorDialog, DeleteDoctorDialog, EntryDialog
from najjars_dent.ui.drafts import Draft
from najjars_dent.ui.editors import open_editor
from najjars_dent.ui.history import HistoryDialog
from najjars_dent.ui.main_window import MainWindow
from najjars_dent.ui.monthly import NoteDialog, PaymentDialog
from najjars_dent.ui.settings import SettingsDialog


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.ledger = Ledger(self.root / "ledger.sqlite3")
        self.addCleanup(self.ledger.close)
        self.doctor = self.ledger.open_doctor("Demo")
        self.prefs = self.load_settings()
        self.window = MainWindow(self.ledger, self.prefs)
        self.addCleanup(self.window.close)
        self.window.show()
        self.window.open_doctor()
        self.window.open_month("2027-01")
        self.worksheet = self.window.worksheet

    def load_settings(self):
        return Preferences(
            QSettings(str(self.root / "settings.ini"), QSettings.Format.IniFormat)
        )

    def test_month_tiles_show_calendar_numbers_and_both_names(self):
        self.window.back_to_months()
        self.assertEqual(
            [tile.text() for tile in self.window.months.month_buttons],
            [
                f"{number}. {english} / {hebrew}"
                for number, (english, hebrew) in enumerate(MONTH_NAMES, 1)
            ],
        )

    def test_month_color_dropdown_is_manual_and_separate_from_opening_a_sheet(self):
        self.window.back_to_months()
        months = self.window.months
        january, february = months.month_buttons[:2]
        self.assertTrue(january.saved_mark.isVisible())
        self.assertFalse(february.saved_mark.isVisible())
        self.assertEqual(february.picker.text(), "")
        self.assertFalse(february.clear_color.isEnabled())
        for key, title in (
            ("unpaid", "Not paid yet"),
            ("partial", "Partially paid"),
            ("paid", "Fully paid"),
        ):
            february.choices[key].trigger()
            self.assertEqual(february.property("status"), key)
            self.assertEqual(february.picker.text(), title)
            self.assertEqual(
                self.ledger.month_statuses(self.doctor.id), {"2027-02": key}
            )
            self.assertIs(self.window.pages.currentWidget(), months)
            self.assertFalse(february.saved_mark.isVisible())
        months.next_year.click()
        self.assertEqual(february.picker.text(), "")
        months.previous_year.click()
        self.assertEqual(february.picker.text(), "Fully paid")
        february.click()
        self.assertEqual(self.window.sheet.period, "2027-02")
        self.window.save_revision(
            "Payment added", payments=(Payment(100, "Cash", "2027-02-01"),)
        )
        self.window.back_to_months()
        self.assertEqual(february.picker.text(), "Fully paid")
        self.assertTrue(february.saved_mark.isVisible())
        february.clear_color.trigger()
        self.assertEqual(february.picker.text(), "")
        self.assertTrue(february.saved_mark.isVisible())
        self.assertEqual(self.ledger.month_statuses(self.doctor.id), {})

    def test_failed_color_change_keeps_the_saved_mark(self):
        self.window.back_to_months()
        tile = self.window.months.month_buttons[0]
        tile.choices["unpaid"].trigger()
        with (
            patch.object(self.ledger, "set_month_status", side_effect=sqlite3.Error()),
            patch.object(QMessageBox, "warning") as warning,
        ):
            tile.choices["paid"].trigger()
        warning.assert_called_once()
        self.assertEqual(tile.picker.text(), "Not paid yet")
        self.assertEqual(
            self.ledger.month_statuses(self.doctor.id), {"2027-01": "unpaid"}
        )

    def test_archive_banner_is_only_visible_in_the_archive_even_when_empty(self):
        self.window.show_doctors()
        page = self.window.doctors
        self.assertFalse(page.archive_banner.isVisible())
        page.toggle_archive_button.click()
        self.assertTrue(page.archive_banner.isVisible())
        self.ledger.archive_doctor(self.doctor)
        self.window.show_doctors(archived=True)
        self.assertTrue(page.archive_banner.isVisible())
        page.toggle_archive_button.click()
        self.assertFalse(page.archive_banner.isVisible())

    def test_permanent_delete_requires_a_second_exact_name_and_cleans_up(self):
        sheet = self.window.sheet
        drafts = self.window.drafts
        drafts._write(sheet, Draft(1, "note", None, {"note": "Unfinished"}))
        page = self.window.doctors
        self.window.show_doctors()
        self.assertFalse(page.delete_button.isVisible())

        def confirm(dialog):
            dialog.confirmation.setText("Demo")
            dialog.confirm_button.click()
            return dialog.result()

        with patch.object(ArchiveDoctorDialog, "exec", new=confirm):
            page.archive_button.click()
        page.toggle_archive_button.click()
        self.assertTrue(page.delete_button.isVisible())
        self.assertTrue(page.delete_button.isEnabled())
        self.assertFalse(page.archive_button.isVisible())

        def cancel(dialog):
            self.assertEqual(dialog.confirmation.text(), "")
            for text in ("demo", "Demo "):
                dialog.confirmation.setText(text)
                self.assertFalse(dialog.confirm_button.isEnabled())
                dialog.accept()
                self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
            dialog.confirmation.setText("Demo")
            self.assertTrue(dialog.confirm_button.isEnabled())
            dialog.reject()
            return dialog.result()

        with patch.object(DeleteDoctorDialog, "exec", new=cancel):
            page.delete_button.click()
        self.assertEqual(self.ledger.doctors(archived=True), [self.doctor])
        self.assertIsNotNone(drafts.read(sheet))
        with (
            patch.object(DeleteDoctorDialog, "exec", new=confirm),
            patch.object(self.ledger, "compact", wraps=self.ledger.compact) as compact,
        ):
            page.delete_button.click()
        compact.assert_called_once()
        self.assertIsNone(drafts.read(sheet))
        self.assertEqual(self.ledger.doctors(archived=True), [])
        self.assertTrue(page.archived)
        self.assertTrue(page.empty_message.isVisible())
        self.assertFalse(page.delete_button.isEnabled())

    def test_title_and_settings_show_the_project_version(self):
        project = Path(__file__).resolve().parents[1] / "pyproject.toml"
        with project.open("rb") as file:
            version = tomllib.load(file)["project"]["version"]
        expected = f"Najjar Dent v{version}"
        self.assertIn(expected, self.window.windowTitle())
        dialog = SettingsDialog(self.window, self.prefs, self.ledger.path)
        self.assertEqual(dialog.version_label.text(), expected)

    def test_theme_immediate_and_pdf_preferences_saved_separately(self):
        dialog = SettingsDialog(self.window, self.prefs, self.ledger.path)
        self.assertIsNone(dialog.findChild(QTabWidget))
        dialog.check_size.click()
        self.assertIn(
            f"{self.ledger.path.stat().st_size:,} bytes", dialog.database_size.toolTip()
        )
        dialog.theme.click()
        self.assertEqual(self.load_settings().theme, "dark")
        dialog.black_and_white.click()
        dialog.reject()
        saved = self.load_settings()
        self.assertEqual(saved.theme, "dark")
        self.assertFalse(saved.black_and_white)

        dialog = SettingsDialog(self.window, saved, self.ledger.path)
        dialog.black_and_white.click()
        dialog.print_language.setCurrentIndex(dialog.print_language.findData("hebrew"))
        dialog.screen_scale.setValue(150)
        dialog.print_scale.setValue(75)
        dialog.accept()
        saved = self.load_settings()
        self.assertTrue(saved.black_and_white)
        self.assertEqual(saved.print_language, "hebrew")
        self.assertEqual((saved.screen_scale, saved.print_scale), (150, 75))
        self.assertEqual(saved.theme, "dark")

    def test_vat_cannot_be_disabled_or_changed_without_confirmation(self):
        self.prefs.settings.setValue("vat/enabled", False)
        self.prefs.settings.setValue("vat/rate", 0)
        dialog = SettingsDialog(self.window, self.prefs, self.ledger.path)
        self.assertFalse(dialog.vat_rate.isEnabled())
        self.assertEqual(self.prefs.vat_rate, DEFAULT_VAT_RATE)
        dialog.edit_rate.click()
        dialog.vat_rate.setValue(17.25)
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.No
        ):
            dialog.accept()
        self.assertEqual(self.prefs.vat_rate, DEFAULT_VAT_RATE)
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ):
            dialog.accept()
        self.assertEqual(self.load_settings().vat_rate, 1725)
        for period in ("2027-01", "2027-02"):
            self.window.open_month(period)
            self.assertIn("VAT (17.25%)", self.worksheet.summary.text())
            self.assertEqual(len(self.ledger.history(self.window.sheet)), 1)

    def test_work_field_expands_and_long_entry_survives_edit(self):
        dialog = EntryDialog(self.window, Entry("נועה", "Crown", date="2027-01-03"))
        dialog.show()
        QTest.qWait(20)
        work = dialog.fields["work"]
        initial = work.height()
        description = "כתר זמני\n" + " ".join(["Long work description."] * 60)
        work.setPlainText(description)
        work.moveCursor(work.textCursor().MoveOperation.End)
        QTest.qWait(30)
        self.assertGreater(work.height(), initial)
        self.assertLessEqual(work.cursorRect().bottom(), work.viewport().height())
        dialog.fields["exit_date"].setText("04/01/2027")
        dialog.accept()
        self.assertEqual(dialog.entry.work, description)
        self.assertEqual(dialog.entry.cells()[-2:], ("03/01/2027", "04/01/2027"))
        self.worksheet.table.show_entries((dialog.entry,))
        self.assertEqual(self.worksheet.table.columnCount(), 6)

    def test_validate_payments_and_view_monthly_history(self):
        dialog = PaymentDialog(self.window)
        dialog.method.setText("העברה בנקאית")
        for amount, day in (("0", "03/01/2027"), ("25", ""), ("25", "31/02/2027")):
            dialog.amount.setText(amount)
            dialog.date.setText(day)
            dialog.accept()
            self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        dialog.date.setText("03/01/2027")
        dialog.accept()
        self.assertEqual(dialog.payment, Payment(2500, "העברה בנקאית", "2027-01-03"))
        self.window.save_revision(
            "Entry added", entries=(Entry("Demo", "Work", price=10000),)
        )
        self.window.save_revision("Note added", note="Thank you")
        self.window.save_revision("Payment added", payments=(dialog.payment,))
        self.assertIn("Balance due 93.00", self.worksheet.summary.text())
        history = HistoryDialog(
            self.window, self.ledger, self.window.sheet, self.doctor.name
        )
        self.assertEqual(history.summary.text(), self.worksheet.summary.text())
        self.assertFalse(history.details.findChildren(QPushButton))
        history.versions.setCurrentRow(1)
        self.assertNotIn("Paid", history.summary.text())
        self.assertFalse(history.details.isHidden())
        history.versions.setCurrentRow(2)
        self.assertTrue(history.details.isHidden())

    @unittest.skipUnless(shutil.which("pdftoppm"), "Requires Poppler")
    def test_pdf_color_mode_includes_logo_and_leaves_top_right_blank(self):
        self.window.save_revision(
            "Entry added", entries=(Entry("Demo", "כתר", price=10000),)
        )
        self.window.save_revision("Note added", note="Thank you")
        self.window.save_revision(
            "Payment added", payments=(Payment(2500, "Card", "2027-01-03"),)
        )
        for language, mono in (
            ("both", True),
            ("hebrew", True),
            ("english", False),
            ("both", False),
        ):
            pdf = self.root / "report.pdf"
            export_pdf(
                pdf,
                self.doctor.name,
                "2027-01",
                self.window.revision,
                language=language,
                black_and_white=mono,
            )
            subprocess.run(
                [
                    "pdftoppm",
                    "-png",
                    "-singlefile",
                    "-r",
                    "72",
                    str(pdf),
                    str(self.root / "page"),
                ],
                check=True,
            )
            page = QImage(str(self.root / "page.png"))
            self.assertFalse(page.isNull())
            self.assertEqual(page.allGray(), mono)
            # At 72 dpi the space to the right of the logo should be clear.
            header = page.copy(300, 20, 270, 50)
            white = QImage(header.size(), header.format())
            white.fill(0xFFFFFFFF)
            self.assertEqual(header, white, language)

    def test_pdf_failure_keeps_previous_file(self):
        path = self.root / "report.pdf"
        path.write_bytes(b"previous")
        with (
            patch(
                "najjars_dent.pdf.WorksheetPdf.draw", side_effect=OSError("Disk full")
            ),
            self.assertRaises(OSError),
        ):
            export_pdf(path, self.doctor.name, "2027-01", self.window.revision)
        self.assertEqual(path.read_bytes(), b"previous")

    def test_editor_reload_after_failed_save_preserves_the_pending_draft(self):
        pending = "unsaved draft"
        attempts = 0

        def enter_note(dialog):
            nonlocal attempts
            attempts += 1
            if attempts > 1:
                # Simulate interruption while the editor is open for retry.
                return QDialog.DialogCode.Rejected
            dialog.text.setPlainText(pending)
            dialog.accept()
            return dialog.result()

        with (
            patch.object(NoteDialog, "exec", new=enter_note),
            patch.object(QMessageBox, "warning") as warn,
            patch.object(
                self.ledger, "save", side_effect=sqlite3.OperationalError("Disk full")
            ),
        ):
            open_editor(self.window, "note")
            warn.assert_called_once()

        self.assertEqual(self.ledger.revision(self.window.sheet).note, "")
        self.assertEqual(
            self.window.drafts.read(self.window.sheet).values["note"], pending
        )

        def resume(dialog):
            self.assertEqual(dialog.text.toPlainText(), pending)
            dialog.accept()
            return dialog.result()

        with (
            patch.object(NoteDialog, "exec", new=resume),
            patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ),
        ):
            self.window.open_month("2027-01")
        self.assertIsNone(self.window.drafts.read(self.window.sheet))
        self.assertEqual(self.ledger.revision(self.window.sheet).note, pending)
