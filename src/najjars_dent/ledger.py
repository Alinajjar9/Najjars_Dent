"""SQLite storage for doctors, monthly sheets, and saved versions."""

import os
import secrets
import sqlite3
import unicodedata
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from .backups import backup_folder, create_backup, dated_path
from .models import Doctor, Entry, Payment, Revision, RevisionInfo, Sheet
from .storage import (
    MONTH_STATUSES,
    decode_revision,
    decode_revision_info,
    encode_snapshot,
    validate_database,
    validate_period,
)

# A manual mark can exist before a worksheet is opened for that month.
_CREATE_MONTH_STATUSES = """
    CREATE TABLE month_statuses (
        doctor_id INTEGER NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
        period TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('unpaid', 'partial', 'paid')),
        PRIMARY KEY (doctor_id, period)
    )
"""

# Check visibility in the same query as the read, including for stale windows.
_ACTIVE_REVISIONS = """
    FROM revisions AS r
    JOIN sheets AS s ON s.id = r.sheet_id
    JOIN doctors AS d ON d.id = s.doctor_id
    WHERE r.sheet_id = ? AND s.doctor_id = ? AND s.period = ? AND d.archived = 0
"""


class SheetChanged(Exception):
    """The sheet was edited in another window after this version was opened."""


class Ledger:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.is_symlink():
            raise OSError("Choose a local database file, not a symbolic link.")
        existing = path.exists()
        if existing and path.stat().st_size == 0:
            raise sqlite3.DataError(
                "The existing database is empty. Choose a backup to recover it."
            )
        if not existing:
            path.touch(mode=0o600, exist_ok=False)
        elif os.name == "posix":
            path.chmod(0o600)
        self.connection = sqlite3.connect(path)
        try:
            self.connection.execute("PRAGMA foreign_keys = ON")
            self.connection.execute("PRAGMA trusted_schema = OFF")
            self.connection.execute("PRAGMA synchronous = EXTRA")
            if existing:
                validate_database(self.connection, full=False)
                self._upgrade_schema()
            else:
                self._create_schema()
        except sqlite3.Error, OSError, ValueError:
            self.close()
            raise

    def _upgrade_schema(self) -> None:
        columns = self.connection.execute("PRAGMA table_info(doctors)")
        has_archive = any(row[1] == "archived" for row in columns)
        has_statuses = self.connection.execute(
            "PRAGMA table_info(month_statuses)"
        ).fetchone()
        if has_archive and has_statuses:
            return
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            create_backup(
                self.path, dated_path(backup_folder(self.path), "before-upgrade")
            )
            if not has_archive:
                self.connection.execute(
                    "ALTER TABLE doctors ADD COLUMN archived INTEGER NOT NULL "
                    "DEFAULT 0 CHECK (archived IN (0, 1))"
                )
            if not has_statuses:
                self.connection.execute(_CREATE_MONTH_STATUSES)

    def _create_schema(self) -> None:
        with self.connection:
            self.connection.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE doctors (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    name_key TEXT NOT NULL UNIQUE,
                    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1))
                );
                CREATE TABLE sheets (
                    id INTEGER PRIMARY KEY,
                    doctor_id INTEGER NOT NULL REFERENCES doctors(id),
                    period TEXT NOT NULL,
                    UNIQUE (doctor_id, period)
                );
                CREATE TABLE revisions (
                    sheet_id INTEGER NOT NULL REFERENCES sheets(id),
                    number INTEGER NOT NULL,
                    saved_at TEXT NOT NULL,
                    action TEXT NOT NULL,
                    entries BLOB NOT NULL,
                    PRIMARY KEY (sheet_id, number)
                );
            """)
            self.connection.execute(_CREATE_MONTH_STATUSES)

    def close(self) -> None:
        self.connection.close()

    def doctors(self, archived: bool = False) -> list[Doctor]:
        rows = self.connection.execute(
            "SELECT id, name FROM doctors WHERE archived = ? ORDER BY name_key",
            (archived,),
        )
        return [Doctor(*row) for row in rows]

    def open_doctor(self, name: str) -> Doctor:
        name = unicodedata.normalize("NFC", name.strip())
        if not name:
            raise ValueError("Enter a doctor’s name.")
        key = name.casefold()
        with self.connection:
            self.connection.execute(
                "INSERT INTO doctors (id, name, name_key) VALUES (?, ?, ?) "
                "ON CONFLICT(name_key) DO NOTHING",
                (secrets.randbits(63), name, key),
            )
            doctor_id, name, archived = self.connection.execute(
                "SELECT id, name, archived FROM doctors WHERE name_key = ?", (key,)
            ).fetchone()
            if archived:
                raise ValueError(
                    "This doctor is archived. Open Archived doctors and select Restore doctor."
                )
        return Doctor(doctor_id, name)

    def archive_doctor(self, doctor: Doctor) -> None:
        self._set_archived(doctor, True)

    def restore_doctor(self, doctor: Doctor) -> None:
        self._set_archived(doctor, False)

    def _archived_sheets(self, doctor: Doctor) -> list[Sheet]:
        rows = self.connection.execute(
            "SELECT s.id, d.id, s.period FROM doctors AS d "
            "LEFT JOIN sheets AS s ON s.doctor_id = d.id "
            "WHERE d.id = ? AND d.name = ? AND d.archived = 1",
            (doctor.id, doctor.name),
        ).fetchall()
        if not rows:
            raise LookupError(
                "The archived doctor list has changed. Select a doctor again."
            )
        return [Sheet(*row) for row in rows if row[0] is not None]

    def archived_sheet_count(self, doctor: Doctor) -> int:
        return len(self._archived_sheets(doctor))

    def delete_archived_doctor(self, doctor: Doctor, confirmation: str) -> list[Sheet]:
        """Delete one archived record atomically and return its sheets for draft cleanup."""
        if confirmation != doctor.name:
            raise ValueError("Type the doctor’s exact name to confirm.")
        with self.connection as db:
            db.execute("BEGIN IMMEDIATE")
            # Recheck the selection under the write lock after the confirmation dialog.
            sheets = self._archived_sheets(doctor)
            db.execute(
                "DELETE FROM revisions WHERE sheet_id IN "
                "(SELECT id FROM sheets WHERE doctor_id = ?)",
                (doctor.id,),
            )
            db.execute("DELETE FROM sheets WHERE doctor_id = ?", (doctor.id,))
            result = db.execute(
                "DELETE FROM doctors WHERE id = ? AND name = ? AND archived = 1",
                (doctor.id, doctor.name),
            )
            if result.rowcount != 1:
                raise LookupError("The doctor could not be deleted.")
        return sheets

    def compact(self) -> None:
        """Release unused disk space after a committed deletion."""
        self.connection.execute("VACUUM")

    def _set_archived(self, doctor: Doctor, archived: bool) -> None:
        with self.connection:
            result = self.connection.execute(
                "UPDATE doctors SET archived = ? WHERE id = ? AND name = ? AND archived = ?",
                (archived, doctor.id, doctor.name, not archived),
            )
            if result.rowcount != 1:
                raise LookupError(
                    "The doctor list has changed. Please select a doctor again."
                )

    def sheets(self, doctor_id: int) -> list[Sheet]:
        # A doctor with no sheets yields one row with a NULL sheet id.
        rows = self.connection.execute(
            "SELECT s.id, d.id, s.period FROM doctors AS d "
            "LEFT JOIN sheets AS s ON s.doctor_id = d.id "
            "WHERE d.id = ? AND d.archived = 0 ORDER BY s.period DESC",
            (doctor_id,),
        ).fetchall()
        if not rows:
            raise LookupError("This doctor is unavailable or archived.")
        return [Sheet(*row) for row in rows if row[0] is not None]

    def month_statuses(self, doctor_id: int) -> dict[str, str]:
        rows = self.connection.execute(
            "SELECT m.period, m.status FROM doctors AS d "
            "LEFT JOIN month_statuses AS m ON m.doctor_id = d.id "
            "WHERE d.id = ? AND d.archived = 0",
            (doctor_id,),
        ).fetchall()
        if not rows:
            raise LookupError("This doctor is unavailable or archived.")
        return {period: status for period, status in rows if period is not None}

    def _begin_month_edit(self, doctor_id: int, period: str) -> None:
        validate_period(period)
        self.connection.execute("BEGIN IMMEDIATE")
        active = self.connection.execute(
            "SELECT 1 FROM doctors WHERE id = ? AND archived = 0", (doctor_id,)
        ).fetchone()
        if not active:
            raise LookupError("This doctor is unavailable or archived.")

    def set_month_status(self, doctor_id: int, period: str, status: str | None) -> None:
        if status is not None and status not in MONTH_STATUSES:
            raise ValueError("Choose a valid payment status.")
        with self.connection as db:
            self._begin_month_edit(doctor_id, period)
            if status is None:
                db.execute(
                    "DELETE FROM month_statuses WHERE doctor_id = ? AND period = ?",
                    (doctor_id, period),
                )
            else:
                db.execute(
                    "INSERT INTO month_statuses (doctor_id, period, status) VALUES (?, ?, ?) "
                    "ON CONFLICT(doctor_id, period) DO UPDATE SET status = excluded.status",
                    (doctor_id, period, status),
                )

    def open_sheet(self, doctor_id: int, period: str) -> Sheet:
        with self.connection:
            self._begin_month_edit(doctor_id, period)
            result = self.connection.execute(
                "INSERT INTO sheets (id, doctor_id, period) VALUES (?, ?, ?) "
                "ON CONFLICT(doctor_id, period) DO NOTHING",
                (secrets.randbits(63), doctor_id, period),
            )
            row = self.connection.execute(
                "SELECT id, doctor_id, period FROM sheets WHERE doctor_id = ? AND period = ?",
                (doctor_id, period),
            ).fetchone()
            sheet = Sheet(*row)
            if result.rowcount:
                self._insert_revision(sheet, Revision(1, "", "Sheet created", ()))
        return sheet

    def history(self, sheet: Sheet) -> list[RevisionInfo]:
        rows = self.connection.execute(
            "SELECT number, saved_at, action "
            + _ACTIVE_REVISIONS
            + " ORDER BY number DESC",
            (sheet.id, sheet.doctor_id, sheet.period),
        )
        versions = [decode_revision_info(*row) for row in rows]
        if not versions:
            raise LookupError("This worksheet is unavailable or archived.")
        return versions

    def revision(self, sheet: Sheet, number: int | None = None) -> Revision:
        query = "SELECT number, saved_at, action, entries " + _ACTIVE_REVISIONS
        params = (sheet.id, sheet.doctor_id, sheet.period)
        if number is not None:
            query += " AND number = ?"
            params += (number,)
        row = self.connection.execute(
            query + " ORDER BY number DESC LIMIT 1", params
        ).fetchone()
        if row is None:
            raise LookupError("This sheet version could not be found.")
        return decode_revision(*row)

    def save(
        self,
        sheet: Sheet,
        expected: Revision,
        action: str,
        *,
        entries: tuple[Entry, ...] | None = None,
        note: str | None = None,
        payments: tuple[Payment, ...] | None = None,
    ) -> Revision:
        """Save one complete version, preserving all fields not edited."""
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            current = self.revision(sheet)
            if current != expected:
                raise SheetChanged
            updated = replace(
                current,
                entries=current.entries if entries is None else entries,
                note=current.note if note is None else note,
                payments=current.payments if payments is None else payments,
            )
            if updated == current:
                return current
            return self._insert_revision(
                sheet, replace(updated, number=current.number + 1, action=action)
            )

    def _insert_revision(self, sheet: Sheet, revision: Revision) -> Revision:
        saved_at = datetime.now(UTC).isoformat()
        payload = encode_snapshot(revision)
        self.connection.execute(
            "INSERT INTO revisions (sheet_id, number, saved_at, action, entries) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                sheet.id,
                revision.number,
                saved_at,
                revision.action,
                payload,
            ),
        )
        return replace(revision, saved_at=saved_at)
