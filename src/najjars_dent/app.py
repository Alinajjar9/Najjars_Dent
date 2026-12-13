"""Start one desktop instance per ledger and offer recovery if opening fails."""

import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from PySide6.QtCore import QLockFile, QStandardPaths
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_VERSION, ASSETS
from .backups import backup_folder, dated_path, restore_backup, sync_folder
from .ledger import Ledger
from .ui.backups import BACKUP_ERRORS, busy_cursor, choose_restore
from .ui.main_window import MainWindow


def create_application() -> QApplication:
    app = QApplication(sys.argv)
    app.setApplicationName("Najjar Dent")
    app.setApplicationVersion(APP_VERSION)
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(str(ASSETS / "tooth.png")))
    return app


def _has_journal(path: Path) -> bool:
    return any(
        Path(f"{path}{suffix}").exists() for suffix in ("-journal", "-wal", "-shm")
    )


def _identity(path: Path) -> tuple[int, int, int, int] | None:
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def recover_offline(path: Path, source: Path) -> Path | None:
    """Only for a closed, missing or damaged ledger under the application lock."""
    if path.is_symlink() or _has_journal(path):
        raise OSError(
            "Keep the ledger and its journal files together. Automatic replacement is unsafe."
        )
    existing = _identity(path)
    if existing and source.samefile(path):
        raise ValueError("Choose a separate backup file.")
    previous = None
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        staging = Path(temp) / "recovered.sqlite3"
        with closing(Ledger(staging)) as target:
            restore_backup(staging, target.connection, source)
        if existing:
            folder = backup_folder(path)
            if folder.is_symlink():
                raise OSError("Backup folder must not be a symbolic link.")
            folder.mkdir(mode=0o700, exist_ok=True)
            previous = dated_path(folder, "damaged").with_suffix(".original")
            with path.open("rb") as original, previous.open("xb") as preserved:
                if os.name == "posix":
                    os.fchmod(preserved.fileno(), 0o600)
                shutil.copyfileobj(original, preserved)
                preserved.flush()
                os.fsync(preserved.fileno())
            sync_folder(folder)
        if _has_journal(path) or existing != _identity(path):
            raise OSError(
                "The ledger changed during recovery. No replacement was made."
            )
        os.replace(staging, path)
        sync_folder(path.parent)
    return previous


def open_ledger(path: Path) -> Ledger | None:
    try:
        if path.is_symlink():
            raise OSError(
                "The ledger path points to a symbolic link. Check its location."
            )
        if not path.exists() and (
            backup_folder(path).exists()
            or (path.parent / "drafts").exists()
            or _has_journal(path)
        ):
            raise sqlite3.DataError("The ledger is missing, but local data was found.")
        return Ledger(path)
    except sqlite3.DatabaseError as error:
        # A busy disk or a permissions problem is not evidence of corruption.
        if not isinstance(error, sqlite3.DataError) and getattr(
            error, "sqlite_errorcode", None
        ) not in (
            sqlite3.SQLITE_CORRUPT,
            sqlite3.SQLITE_NOTADB,
        ):
            raise
        answer = QMessageBox.question(
            None,
            "Ledger recovery",
            f"{error}\n\nChoose a verified backup to recover the ledger? Cancel to leave the files untouched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return None
    source = choose_restore(None, path)
    if source is None:
        return None
    with busy_cursor():
        original = recover_offline(path, source)
    if original:
        QMessageBox.information(
            None, "Recovered ledger", f"Kept the original file at\n{original}"
        )
    return Ledger(path)


def run() -> int:
    app = create_application()
    data = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppLocalDataLocation
    )
    try:
        if not data:
            raise OSError("The local application data folder is unavailable.")
        folder = Path(data)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            folder.chmod(0o700)
        lock = QLockFile(str(folder / "ledger.lock"))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise OSError(
                "The ledger is already open or the folder is not writable. Check the other window."
            )
        ledger = open_ledger(folder / "ledger.sqlite3")
    except BACKUP_ERRORS as error:
        QMessageBox.critical(None, "Couldn’t open Najjar Dent", str(error))
        return 1
    if ledger is None:
        return 1
    with closing(ledger):
        window = MainWindow(ledger)
        window.show()
        window.backups.start_monitoring(window.preferences.secondary_backup)
        try:
            return app.exec()
        finally:
            window.backups.finish()
