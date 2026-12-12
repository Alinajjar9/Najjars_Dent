"""Automatic copies and explicit backup and recovery controls."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt, QThread, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLayout,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..backups import (
    DAILY_LIMIT,
    automatic_backup,
    backup_folder,
    create_backup,
    dated_path,
    restore_backup,
)
from ..ledger import Ledger
from ..preferences import Preferences
from .common import button, label

BACKUP_ERRORS = (OSError, sqlite3.Error, ValueError)


class AutomaticBackups(QThread):
    """The worker reads through its own connection, never through the UI's."""

    def __init__(self, ledger: Ledger, parent: QWidget):
        super().__init__(parent)
        self.ledger = ledger
        self.path = ledger.path
        self.last_change = -1
        self.verified: set[bytes] = set()
        self.error = ""
        self.warned = ""
        self.secondary = None
        self.retry_ticks = 0
        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.check)
        self.finished.connect(self._report_error)

    def start_monitoring(self, secondary: Path | None = None) -> None:
        if self.secondary != secondary:
            self.secondary = secondary
            self.last_change = -1
        self.timer.start()
        self.check()

    def check(self) -> None:
        if self.isRunning():
            return
        changes = self.ledger.connection.total_changes
        if changes == self.last_change:
            if not self.error:
                return
            self.retry_ticks += 1
            if self.retry_ticks < 12:
                return
        self.last_change = changes
        self.retry_ticks = 0
        self.start()

    def run(self) -> None:
        try:
            automatic_backup(self.path, self.verified, self.secondary)
            self.error = ""
        except BACKUP_ERRORS as error:
            self.error = str(error)

    def _report_error(self) -> None:
        if self.warned == self.error:
            return
        self.warned = self.error
        if self.error:
            QMessageBox.warning(
                self.parent(),
                "Automatic backup failed",
                f"Check disk space and your backup drive. The app will retry. You can also save a separate copy in Settings → Backups.\n\n{self.error}",
            )

    def finish(self) -> None:
        if self.timer.isActive():
            self.timer.stop()
            self.wait()
            self.check()  # Include any edits since the previous timer tick.
            self.wait()
            self._report_error()


@contextmanager
def busy_cursor():
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        yield
    finally:
        QApplication.restoreOverrideCursor()


def choose_restore(parent: QWidget | None, path: Path) -> Path | None:
    folder = backup_folder(path)
    name, _ = QFileDialog.getOpenFileName(
        parent,
        "Choose a Najjar Dent backup",
        str(folder if folder.is_dir() else path.parent),
        "SQLite backup (*.sqlite3 *.db);;All files (*)",
    )
    if not name:
        return None
    source = Path(name)
    answer, ok = QInputDialog.getText(
        parent,
        "Restore the entire ledger?",
        f"Restore all doctors and worksheets from {source.name}?\n"
        "The current ledger will be kept as a separate copy.\n"
        "This replaces all records in the app. Type RESTORE to continue.",
    )
    if ok and answer == "RESTORE":
        return source
    return None


def _last_backup(folder: Path) -> str | None:
    try:
        when = datetime.fromtimestamp((folder / "latest.sqlite3").stat().st_mtime)
    except FileNotFoundError:
        return None
    except OSError, OverflowError, ValueError:
        return "Couldn’t read the latest backup."
    day = (
        "today"
        if when.date() == datetime.now().date()
        else when.strftime("on %d %b %Y")
    )
    return f"Last backup {day} at {when:%H:%M}"


class BackupDialog(QDialog):
    def __init__(self, parent: QWidget, ledger: Ledger, preferences: Preferences):
        super().__init__(parent)
        self.ledger = ledger
        self.preferences = preferences
        self.local_folder = backup_folder(ledger.path)
        self.setWindowTitle("Backups")
        layout = QVBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)
        layout.addWidget(label("Backups", "dialogTitle"))
        layout.addWidget(
            label(
                "Backups include all doctors, worksheets and history.\n"
                "Drafts and settings stay separate.",
                "muted",
            )
        )

        automatic = self._section(
            layout,
            "Automatic backups",
            f"Latest copy and up to {DAILY_LIMIT} daily backups",
        )
        self.local_status = label(
            _last_backup(self.local_folder) or "No automatic backup yet.", "muted"
        )
        self.open_folder = button("Open folder")
        self.open_folder.setEnabled(self.local_folder.is_dir())
        self.open_folder.setToolTip(str(self.local_folder))
        self.open_folder.clicked.connect(self._open_folder)
        self._row(automatic, "This computer", self.local_status, self.open_folder)
        self._divider(automatic)
        self.location = label(name="muted")
        self.choose = button("Choose folder…")
        self.choose.clicked.connect(self._choose_secondary)
        self.stop_copy = button("Turn off")
        self.stop_copy.setToolTip("Stop automatic copies here and keep existing files")
        self.stop_copy.clicked.connect(self._stop_secondary)
        self._row(automatic, "Second drive", self.location, self.choose, self.stop_copy)
        self._show_secondary()

        manual = self._section(layout, "Manual backup and recovery")
        save = button("Save a copy…", "primary")
        save.clicked.connect(self._save_copy)
        self._row(
            manual,
            "One-time backup",
            label("Save a dated file in a folder you choose.", "muted"),
            save,
        )
        self._divider(manual)
        restore = button("Restore from file…", "quietDanger")
        restore.clicked.connect(self._restore)
        self._row(
            manual,
            "Replace the entire ledger",
            label("Your current ledger is backed up first.", "muted"),
            restore,
        )

        footer = QHBoxLayout()
        footer.setSpacing(18)
        footer.addWidget(
            label(
                "Backups contain unencrypted patient data.\nUse a private, encrypted drive.",
                "muted",
            ),
            1,
        )
        close = button("Close")
        close.setDefault(True)
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        layout.addLayout(footer)

    @staticmethod
    def _section(layout: QVBoxLayout, title: str, hint: str = "") -> QVBoxLayout:
        card = QFrame()
        card.setObjectName("card")
        card.setMinimumWidth(490)
        rows = QVBoxLayout(card)
        rows.setContentsMargins(16, 14, 16, 14)
        rows.setSpacing(12)
        header = QHBoxLayout()
        header.addWidget(label(title, "sectionTitle"), 1)
        if hint:
            header.addWidget(label(hint, "muted"))
        rows.addLayout(header)
        layout.addWidget(card)
        return rows

    @staticmethod
    def _divider(layout: QVBoxLayout) -> None:
        divider = QFrame()
        divider.setObjectName("sectionRule")
        divider.setFixedHeight(1)
        layout.addWidget(divider)

    @staticmethod
    def _row(
        layout: QVBoxLayout, title: str, detail: QLabel, *buttons: QPushButton
    ) -> None:
        row = QHBoxLayout()
        row.setSpacing(10)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(label(title, "fieldLabel"))
        text.addWidget(detail)
        row.addLayout(text, 1)
        for action in buttons:
            action.setAutoDefault(False)
            row.addWidget(action)
        layout.addLayout(row)

    def _open_folder(self) -> None:
        if not self.local_folder.is_dir() or not QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.local_folder))
        ):
            QMessageBox.warning(
                self, "Couldn’t open the backup folder", str(self.local_folder)
            )

    def _show_secondary(self) -> None:
        folder = self.preferences.secondary_backup
        self.stop_copy.setVisible(folder is not None)
        self.choose.setText("Change…" if folder else "Choose folder…")
        self.location.setToolTip(str(folder) if folder else "")
        if not folder:
            self.location.setText("Off · Save automatic copies on another drive.")
            return
        path = self.location.fontMetrics().elidedText(
            str(folder.parent), Qt.ElideMiddle, 240
        )
        if folder.is_symlink() or not folder.is_dir():
            status = "Unavailable · Reconnect the drive."
        else:
            status = _last_backup(folder) or "Copies start when you close Backups."
        self.location.setText(f"{path}\n{status}")

    def _choose_secondary(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, "Choose a private folder on a second drive"
        )
        if not selected:
            return
        folder = Path(selected) / f"Najjar Dent backups-{uuid4().hex[:12]}"
        try:
            # Always own a new directory. Never rotate files already in a chosen folder.
            folder.mkdir(mode=0o700)
            self.preferences.set_secondary_backup(folder)
        except OSError as error:
            QMessageBox.warning(
                self, "Couldn’t set the second backup folder", str(error)
            )
            return
        self._show_secondary()

    def _stop_secondary(self) -> None:
        try:
            self.preferences.set_secondary_backup(None)
        except OSError as error:
            QMessageBox.warning(self, "Couldn’t stop the second backup", str(error))
            return
        self._show_secondary()

    def _save_copy(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Choose a private backup folder"
        )
        if not folder:
            return
        destination = dated_path(Path(folder), "najjar-dent")
        try:
            with busy_cursor():
                create_backup(self.ledger.path, destination)
        except BACKUP_ERRORS as error:
            QMessageBox.warning(self, "Couldn’t save a verified backup", str(error))
            return
        QMessageBox.information(
            self, "Backup verified", f"Saved and checked the backup at\n{destination}"
        )

    def _restore(self) -> None:
        source = choose_restore(self, self.ledger.path)
        if source is None:
            return
        try:
            with busy_cursor():
                previous = restore_backup(
                    self.ledger.path, self.ledger.connection, source
                )
        except BACKUP_ERRORS as error:
            QMessageBox.warning(self, "Couldn’t restore the ledger", str(error))
            return
        message = "Backup restored."
        if previous:
            message += f" Your previous ledger is available at\n{previous}"
        QMessageBox.information(self, "Restore complete", message)
        self.accept()
