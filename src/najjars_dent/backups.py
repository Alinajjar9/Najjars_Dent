"""Consistent snapshots and explicit, transactional recovery of saved records."""

import os
import re
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path

from .storage import validate_database

DAILY_LIMIT = 7
DAILY_NAME = re.compile(r"daily-\d{4}-\d{2}-\d{2}\.sqlite3")


def backup_folder(database: Path) -> Path:
    return database.parent / "backups"


def dated_path(folder: Path, prefix: str) -> Path:
    return folder / f"{prefix}-{datetime.now():%Y-%m-%d-%H%M%S-%f}.sqlite3"


def sync_folder(folder: Path) -> None:
    if os.name == "posix":
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


@contextmanager
def _reader(path: Path):
    # mode=ro prevents an absent or mistyped path from creating a blank ledger.
    uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("BEGIN")
        yield db


def _check_progress(status: int, remaining: int, total: int) -> None:
    # sqlite3.backup otherwise retries indefinitely when the source stays locked.
    if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        raise sqlite3.OperationalError("The ledger is busy. Please retry the backup.")


def create_backup(
    database: Path,
    destination: Path,
    *,
    full: bool = True,
    verified: set[bytes] | None = None,
    rotate_latest: bool = False,
) -> Path:
    """Publish a checked snapshot atomically. Only the automatic latest copy rotates."""
    rotating = rotate_latest and destination.name == "latest.sqlite3"
    if destination.is_symlink() or (destination.exists() and not rotating):
        raise FileExistsError("Choose a new backup file.")
    if destination.resolve() == database.resolve():
        raise ValueError("The backup must be separate from the ledger.")
    if destination.parent.is_symlink():
        raise OSError("Choose a backup directory that is not a symbolic link.")
    # Only create our local folder. A missing external folder may be an
    # unplugged drive, including between the latest and daily copies.
    if destination.parent == backup_folder(database):
        destination.parent.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        staging = Path(temp) / "backup.sqlite3"
        staging.touch(mode=0o600)
        with _reader(database) as source, closing(sqlite3.connect(staging)) as target:
            target.execute("PRAGMA synchronous = EXTRA")
            source.backup(target, pages=512, progress=_check_progress)
            target.execute("PRAGMA journal_mode = DELETE")
        with _reader(staging) as copy:
            validate_database(copy, full=full, verified=verified)
        with staging.open("rb+") as file:
            os.fsync(file.fileno())
        os.replace(staging, destination)
        sync_folder(destination.parent)
    return destination


def automatic_backup(
    database: Path,
    verified: set[bytes] | None = None,
    secondary: Path | None = None,
) -> None:
    """Keep the latest save and a separately verified snapshot for seven workdays."""
    folder = backup_folder(database)
    if folder.is_symlink():
        raise OSError("Backup folder must not be a symbolic link.")
    with _reader(database) as db:
        if not db.execute("SELECT 1 FROM doctors LIMIT 1").fetchone():
            return
    folder.mkdir(mode=0o700, exist_ok=True)
    latest = _rotate(database, folder, verified)
    if secondary is not None:
        if not secondary.is_dir() or secondary.is_symlink():
            raise OSError("Local backup saved. Reconnect your second backup drive.")
        _rotate(latest, secondary, verified)


def _rotate(database: Path, folder: Path, verified: set[bytes] | None) -> Path:
    latest = create_backup(
        database, folder / "latest.sqlite3", verified=verified, rotate_latest=True
    )
    daily = folder / f"daily-{date.today().isoformat()}.sqlite3"
    if not daily.exists():
        create_backup(latest, daily, verified=verified)
        old = sorted(p for p in folder.iterdir() if DAILY_NAME.fullmatch(p.name))
        for path in old[:-DAILY_LIMIT]:
            path.unlink()
    return latest


def _copy_records(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    """Import data into our schema. Never install code or triggers from a backup."""
    tables = {
        "doctors": ["id", "name", "name_key", "archived"],
        "month_statuses": ["doctor_id", "period", "status"],
        "sheets": ["id", "doctor_id", "period", "column_layout"],
        "revisions": [
            "sheet_id",
            "number",
            "saved_at",
            "action",
            "entries",
            "vat_rate",
        ],
    }
    for table in reversed(tables):
        target.execute(f"DELETE FROM {table}")
    for table, supported in tables.items():
        available = {r[1] for r in source.execute(f"PRAGMA table_info({table})")}
        if table == "month_statuses" and not available:
            continue  # Backups made before manual month colors have no marks.
        if available.difference(supported):
            raise sqlite3.DataError("This backup uses an unsupported ledger format.")
        columns = [field for field in supported if field in available]
        # Preserve unused layout and tax metadata from older releases as well.
        existing = {r[1] for r in target.execute(f"PRAGMA table_info({table})")}
        for field in columns:
            if field not in existing:
                datatype = {"column_layout": "TEXT", "vat_rate": "INTEGER"}[field]
                target.execute(f"ALTER TABLE {table} ADD COLUMN {field} {datatype}")
        fields = ", ".join(columns)
        values = ", ".join("?" for _ in columns)
        target.executemany(
            f"INSERT INTO {table} ({fields}) VALUES ({values})",
            source.execute(f"SELECT {fields} FROM {table}"),
        )


def restore_backup(
    database: Path, connection: sqlite3.Connection, source: Path
) -> Path | None:
    """Validate first, preserve the current ledger and restore in one transaction."""
    if source.samefile(database):
        raise ValueError("Choose a backup, not the current ledger.")
    with _reader(source) as copy:
        validate_database(copy)
        if not copy.execute("SELECT 1 FROM doctors LIMIT 1").fetchone():
            raise sqlite3.DataError("This backup contains no doctors.")
        previous = None
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT 1 FROM doctors LIMIT 1").fetchone():
                previous = dated_path(backup_folder(database), "before-restore")
                # A second reader sees the last commit while the write lock is held.
                create_backup(database, previous, full=False)
            _copy_records(copy, connection)
            validate_database(connection, full=False)
        return previous
