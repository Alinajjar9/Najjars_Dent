import re
import sqlite3
from datetime import date
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_VERSION
from ..ledger import Ledger, SheetChanged
from ..models import Doctor, Entry, Payment, Revision, Sheet
from ..pdf import export_pdf
from ..preferences import Preferences
from .backups import AutomaticBackups, BackupDialog, busy_cursor
from .catalog import DoctorsPage, MonthsPage
from .common import brand_image, label
from .dialogs import ArchiveDoctorDialog, DeleteDoctorDialog, DoctorDialog
from .drafts import DraftStore
from .editors import open_editor
from .history import HistoryDialog
from .settings import SettingsDialog
from .settings_button import SettingsButton
from .theme import apply_theme
from .worksheet import WorksheetView


class MainWindow(QMainWindow):
    def __init__(self, ledger: Ledger, preferences: Preferences | None = None):
        super().__init__()
        self.ledger = ledger
        self.backups = AutomaticBackups(ledger, self)
        self.drafts = DraftStore(ledger.path)
        self.preferences = preferences if preferences is not None else Preferences()
        self.doctor: Doctor | None = None
        self.sheet: Sheet | None = None
        self.revision: Revision | None = None
        self.setWindowTitle(f"Najjar Dent v{APP_VERSION} | Dental Lab Ledger")
        self.setMinimumSize(820, 620)
        self.resize(1180, 760)

        self.doctors = DoctorsPage()
        self.months = MonthsPage()
        self.worksheet = WorksheetView(self.preferences.screen_scale)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.doctors)
        self.pages.addWidget(self.months)
        self.pages.addWidget(self.worksheet)

        root = QWidget()
        root.setObjectName("workspace")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._brand_bar())
        layout.addWidget(self.pages, 1)

        self.add_shortcut = QShortcut(QKeySequence.StandardKey.New, self)
        self._connect_actions()
        apply_theme(self.preferences.theme)
        self.show_doctors()

    def _brand_bar(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("brandBar")
        frame.setFixedHeight(58)
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(24, 0, 26, 0)
        layout.setSpacing(12)
        layout.addWidget(
            brand_image("wordmark.png", 124, 42), alignment=Qt.AlignVCenter
        )
        rule = QFrame()
        rule.setObjectName("brandRule")
        rule.setFixedSize(1, 22)
        layout.addWidget(rule)
        layout.addWidget(label("Dental lab ledger", "brandTitle"))
        layout.addStretch()
        self.settings_button = SettingsButton()
        layout.addWidget(self.settings_button, alignment=Qt.AlignVCenter)
        return frame

    def _connect_actions(self) -> None:
        self.settings_button.clicked.connect(self.open_settings)
        self.doctors.add_button.clicked.connect(self.add_doctor)
        self.doctors.archive_button.clicked.connect(self.archive_doctor)
        self.doctors.delete_button.clicked.connect(self.delete_archived_doctor)
        self.doctors.restore_button.clicked.connect(self.restore_doctor)
        self.doctors.toggle_archive_button.clicked.connect(
            lambda: self.show_doctors(archived=not self.doctors.archived)
        )
        self.doctors.open_button.clicked.connect(self.open_doctor)
        self.doctors.doctors.itemActivated.connect(self.open_doctor)
        self.months.back_button.clicked.connect(self.show_doctors)
        self.months.month_selected.connect(self.open_month)
        self.months.status_requested.connect(self.set_month_status)
        self.worksheet.back_button.clicked.connect(self.back_to_months)

        self.worksheet.note_button.clicked.connect(lambda: open_editor(self, "note"))
        self.worksheet.payment_button.clicked.connect(
            lambda: open_editor(self, "payment")
        )
        self.worksheet.details.edit_payment.connect(
            lambda index: open_editor(self, "payment", index)
        )
        self.worksheet.history_button.clicked.connect(self.open_history)
        self.worksheet.export_button.clicked.connect(self.save_pdf)
        self.worksheet.add_entry_button.clicked.connect(self.add_entry)
        self.worksheet.edit_button.clicked.connect(self.edit_entry)
        self.worksheet.remove_button.clicked.connect(self.remove_entry)
        self.worksheet.table.itemDoubleClicked.connect(self.edit_entry)
        self.add_shortcut.activated.connect(self.add_entry)

    def show_doctors(self, *, archived: bool = False) -> None:
        selected_id = self.doctor.id if self.doctor is not None else None
        self.doctor = None
        self.sheet = None
        self.revision = None
        self.add_shortcut.setEnabled(False)
        try:
            doctors = self.ledger.doctors(archived=archived)
        except sqlite3.Error as error:
            doctors = []
            QMessageBox.warning(self, "Couldn’t load doctors", str(error))
        self.doctors.show_doctors(doctors, selected_id, archived=archived)
        self.pages.setCurrentWidget(self.doctors)

    def open_doctor(self) -> None:
        doctor = self.doctors.selected_doctor
        if doctor is not None and not self.doctors.archived:
            self._show_months(doctor)

    def _show_months(self, doctor: Doctor, year: int | None = None) -> None:
        try:
            sheets = self.ledger.sheets(doctor.id)
            statuses = self.ledger.month_statuses(doctor.id)
        except (sqlite3.Error, LookupError) as error:
            QMessageBox.warning(self, "Couldn’t load worksheets", str(error))
            return
        if year is None:
            year = int(sheets[0].period[:4]) if sheets else date.today().year
        self.doctor = doctor
        self.sheet = None
        self.revision = None
        self.add_shortcut.setEnabled(False)
        self.months.show_doctor(doctor, sheets, year, statuses)
        self.pages.setCurrentWidget(self.months)

    def set_month_status(self, period: str, status: str | None) -> None:
        if self.doctor is None or self.pages.currentWidget() is not self.months:
            return
        try:
            self.ledger.set_month_status(self.doctor.id, period, status)
        except (sqlite3.Error, LookupError, ValueError) as error:
            QMessageBox.warning(self, "Couldn’t save month color", str(error))
            return
        self._show_months(self.doctor, self.months.year.value())

    def back_to_months(self) -> None:
        if self.doctor is not None and self.sheet is not None:
            self._show_months(self.doctor, int(self.sheet.period[:4]))

    def add_doctor(self) -> None:
        dialog = DoctorDialog(self)
        dialog.finished.connect(dialog.deleteLater)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            doctor = self.ledger.open_doctor(dialog.name.text())
            self._show_months(doctor)
        except (sqlite3.Error, ValueError) as error:
            QMessageBox.warning(self, "Couldn’t open doctor", str(error))

    def archive_doctor(self) -> None:
        doctor = self.doctors.selected_doctor
        if doctor is None:
            return
        try:
            sheet_count = len(self.ledger.sheets(doctor.id))
            dialog = ArchiveDoctorDialog(self, doctor.name, sheet_count)
            dialog.finished.connect(dialog.deleteLater)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            self.ledger.archive_doctor(doctor)
        except (sqlite3.Error, LookupError) as error:
            QMessageBox.warning(self, "Couldn’t archive doctor", str(error))
        self.show_doctors()

    def restore_doctor(self) -> None:
        doctor = self.doctors.selected_doctor
        if doctor is None or not self.doctors.archived:
            return
        try:
            self.ledger.restore_doctor(doctor)
        except (sqlite3.Error, LookupError) as error:
            QMessageBox.warning(self, "Couldn’t restore doctor", str(error))
            return
        self.doctor = doctor
        self.show_doctors()

    def delete_archived_doctor(self) -> None:
        doctor = self.doctors.selected_doctor
        if doctor is None or not self.doctors.archived:
            return
        try:
            count = self.ledger.archived_sheet_count(doctor)
            dialog = DeleteDoctorDialog(self, doctor.name, count)
            dialog.finished.connect(dialog.deleteLater)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            with busy_cursor():
                self.backups.wait()
                sheets = self.ledger.delete_archived_doctor(
                    doctor, dialog.confirmation.text()
                )
        except (sqlite3.Error, LookupError, ValueError) as error:
            QMessageBox.warning(self, "Couldn’t delete doctor", str(error))
            self.show_doctors(archived=True)
            return

        # These steps run only after the ledger transaction has committed.
        warnings = []
        with busy_cursor():
            try:
                self.ledger.compact()
            except sqlite3.Error as error:
                warnings.append(f"Couldn’t compact the database. {error}")
            draft_errors = 0
            for sheet in sheets:
                try:
                    if self.drafts.read(sheet) is not None:
                        self.drafts.discard(sheet)
                except OSError:
                    draft_errors += 1
            if draft_errors:
                warnings.append(f"Check remaining drafts in {self.drafts.folder}.")
        self.show_doctors(archived=True)
        if warnings:
            QMessageBox.warning(self, "Doctor deleted", "\n".join(warnings))

    def open_month(self, period: str) -> None:
        doctor = self.doctor
        if doctor is None:
            return
        try:
            sheet = self.ledger.open_sheet(doctor.id, period)
            revision = self.ledger.revision(sheet)
        except (sqlite3.Error, LookupError, ValueError) as error:
            QMessageBox.warning(self, "Couldn’t open sheet", str(error))
            return
        self.sheet = sheet
        self.revision = revision
        self.add_shortcut.setEnabled(True)
        self.worksheet.table.set_scale(self.preferences.screen_scale)
        self.worksheet.show_sheet(doctor.name, sheet.period)
        self._show_revision(revision)
        self.pages.setCurrentWidget(self.worksheet)
        open_editor(self)

    def open_settings(self) -> None:
        dialog = SettingsDialog(self, self.preferences, self.ledger.path)
        dialog.backups_button.clicked.connect(lambda: self.open_backups(dialog))
        if dialog.exec() == QDialog.DialogCode.Accepted and self.revision is not None:
            self.worksheet.table.set_scale(self.preferences.screen_scale)
            self._show_revision(self.revision)
        dialog.deleteLater()

    def open_backups(self, settings: SettingsDialog) -> None:
        monitoring = self.backups.timer.isActive()
        self.backups.finish()
        dialog = BackupDialog(settings, self.ledger, self.preferences)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.show_doctors()
        finally:
            dialog.deleteLater()
            if monitoring:
                self.backups.start_monitoring(self.preferences.secondary_backup)

    def add_entry(self) -> None:
        open_editor(self, "entry")

    def edit_entry(self) -> None:
        row = self.worksheet.selected_row()
        if row is not None:
            open_editor(self, "entry", row)

    def remove_entry(self) -> None:
        sheet = self.sheet
        revision = self.revision
        row = self.worksheet.selected_row()
        if sheet is None or revision is None or row is None:
            return
        answer = QMessageBox.question(
            self,
            "Remove entry",
            "Remove the selected entry from this sheet?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        entries = list(revision.entries)
        del entries[row]
        self.save_revision(
            "Entry removed",
            entries=tuple(entries),
            selected_row=min(row, len(entries) - 1),
        )

    def save_revision(
        self,
        action: str,
        *,
        entries: tuple[Entry, ...] | None = None,
        note: str | None = None,
        payments: tuple[Payment, ...] | None = None,
        selected_row: int | None = None,
    ) -> bool:
        """Only a confirmed SQLite commit may clear a pending draft."""
        if self.sheet is None or self.revision is None:
            return False
        try:
            self.revision = self.ledger.save(
                self.sheet,
                self.revision,
                action,
                entries=entries,
                note=note,
                payments=payments,
            )
        except SheetChanged, LookupError:
            self._reload_changed_sheet(self.sheet)
            return False
        except sqlite3.Error as error:
            QMessageBox.warning(self, "Couldn’t save worksheet", str(error))
            return False
        self._show_revision(self.revision, selected_row)
        return True

    def _show_revision(
        self, revision: Revision, selected_row: int | None = None
    ) -> None:
        self.worksheet.show_revision(
            revision.with_vat(self.preferences.vat_rate), selected_row
        )

    def _reload_changed_sheet(self, sheet: Sheet) -> None:
        try:
            self.revision = self.ledger.revision(sheet)
        except sqlite3.Error as error:
            QMessageBox.warning(self, "Couldn’t reload worksheet", str(error))
            return
        except LookupError:
            self.show_doctors()
            QMessageBox.warning(
                self,
                "Worksheet unavailable",
                "This doctor is archived or the worksheet is unavailable.",
            )
            return
        self._show_revision(self.revision)
        QMessageBox.warning(
            self,
            "Sheet updated",
            "The worksheet changed. Review the latest version before trying again.",
        )

    def open_history(self) -> None:
        if self.sheet is None or self.doctor is None:
            return
        try:
            dialog = HistoryDialog(
                self,
                self.ledger,
                self.sheet,
                self.doctor.name,
                self.preferences.screen_scale,
                vat_rate=self.preferences.vat_rate,
            )
        except sqlite3.Error as error:
            QMessageBox.warning(self, "Couldn’t open history", str(error))
            return
        if dialog.exec() == QDialog.DialogCode.Accepted:
            version = dialog.restore_revision
            if version is not None:
                self.save_revision(
                    f"Restored version {version.number}",
                    entries=version.entries,
                    note=version.note,
                    payments=version.payments,
                )
        dialog.deleteLater()

    def save_pdf(self) -> None:
        if self.sheet is None or self.revision is None or self.doctor is None:
            return
        doctor = self.doctor.name
        filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", doctor)
        destination = QFileDialog(self, "Save worksheet as PDF")
        destination.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        destination.setNameFilter("PDF files (*.pdf)")
        destination.setDefaultSuffix("pdf")
        documents = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        destination.setDirectory(documents)
        destination.selectFile(f"{filename} - {self.sheet.period}.pdf")
        destination.finished.connect(destination.deleteLater)
        if destination.exec() != QDialog.DialogCode.Accepted:
            return
        path = Path(destination.selectedFiles()[0])
        try:
            if self.ledger.revision(self.sheet) != self.revision:
                self._reload_changed_sheet(self.sheet)
                return
            export_pdf(
                path,
                doctor,
                self.sheet.period,
                self.revision.with_vat(self.preferences.vat_rate),
                scale=self.preferences.print_scale,
                language=self.preferences.print_language,
                black_and_white=self.preferences.black_and_white,
            )
        except LookupError:
            self._reload_changed_sheet(self.sheet)
            return
        except (sqlite3.Error, OSError) as error:
            QMessageBox.warning(self, "Couldn’t save PDF", str(error))
            return
        self.worksheet.saved_status.setText(f"PDF saved  ·  {path.name}")
