"""Read old and current worksheet snapshots and verify ledger files before use."""

import hashlib
import json
import sqlite3
import zlib
from datetime import date

from .models import Entry, Payment, Revision, RevisionInfo

REQUIRED_COLUMNS = {
    "doctors": {"id", "name", "name_key"},
    "sheets": {"id", "doctor_id", "period"},
    "revisions": {"sheet_id", "number", "saved_at", "action", "entries"},
}
MONTH_STATUSES = ("unpaid", "partial", "paid")
# Bound decompression of a single version from a damaged or imported file.
MAX_SNAPSHOT_BYTES = 64 * 1024 * 1024


def validate_period(period: str) -> None:
    if date.fromisoformat(f"{period}-01").isoformat()[:7] != period:
        raise ValueError("Choose a calendar month in YYYY-MM format.")


def _check_contents(revision: Revision) -> None:
    if not isinstance(revision.entries, tuple) or not isinstance(
        revision.payments, tuple
    ):
        raise ValueError
    if not isinstance(revision.note, str) or not isinstance(revision.action, str):
        raise ValueError
    for entry in revision.entries:
        if not all(
            isinstance(s, str) for s in (entry.patient, entry.work, entry.teeth)
        ):
            raise ValueError
        if not isinstance(entry.extra, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in entry.extra.items()
        ):
            raise ValueError
        if entry.price is not None and (
            type(entry.price) is not int or entry.price < 0
        ):
            raise ValueError
        for value in (entry.date, entry.exit_date):
            if value != "" and date.fromisoformat(value).isoformat() != value:
                raise ValueError
    for payment in revision.payments:
        # Payment already checks the date, method and positivity.
        if not isinstance(payment, Payment) or type(payment.amount) is not int:
            raise ValueError


def encode_snapshot(revision: Revision) -> bytes:
    snapshot = {
        "entries": revision.entries,
        "note": revision.note,
        "payments": revision.payments,
    }
    try:
        _check_contents(revision)
        raw = json.dumps(
            snapshot, default=vars, ensure_ascii=False, separators=(",", ":")
        ).encode()
    except AttributeError, ValueError, TypeError, RecursionError:
        raise sqlite3.DataError("Couldn’t save invalid worksheet data.") from None
    if len(raw) > MAX_SNAPSHOT_BYTES:
        raise sqlite3.DataError("This worksheet is too large to save safely.")
    return zlib.compress(raw)


def decode_revision_info(number: int, saved_at: str, action: str) -> RevisionInfo:
    if type(number) is not int or number < 1 or not isinstance(action, str):
        raise sqlite3.DataError("Invalid worksheet history record.")
    info = RevisionInfo(number, saved_at, action)
    try:
        info.local_time()
    except ValueError, TypeError, OSError, OverflowError:
        raise sqlite3.DataError(f"Invalid timestamp on version {number}.") from None
    return info


def decode_revision(
    number: int, saved_at: str, action: str, payload: str | bytes
) -> Revision:
    decode_revision_info(number, saved_at, action)
    try:
        if isinstance(payload, str):
            # Original ledgers stored just the list of entries as JSON text.
            data = {"entries": json.loads(payload)}
        else:
            stream = zlib.decompressobj()
            raw = stream.decompress(payload, MAX_SNAPSHOT_BYTES + 1)
            if len(raw) > MAX_SNAPSHOT_BYTES or not stream.eof or stream.unused_data:
                raise ValueError
            data = json.loads(raw)
        if not isinstance(data["entries"], list) or not isinstance(
            data.get("payments", []), list
        ):
            raise ValueError
        entries = tuple(Entry(**item) for item in data["entries"])
        payments = tuple(Payment(**item) for item in data.get("payments", []))
        revision = Revision(
            number, saved_at, action, entries, data.get("note", ""), payments
        )
        _check_contents(revision)
        return revision
    except AttributeError, ValueError, KeyError, TypeError, RecursionError, zlib.error:
        # A decoder exception may contain patient data. Keep it out of error dialogs.
        raise sqlite3.DataError(f"Couldn’t read worksheet version {number}.") from None


def validate_database(
    connection: sqlite3.Connection,
    *,
    full: bool = True,
    verified: set[bytes] | None = None,
) -> None:
    """Run read-only checks. Decode every saved version on a full check."""
    query = connection.execute
    check = "PRAGMA integrity_check(1)" if full else "PRAGMA quick_check(1)"
    if query(check).fetchone()[0] != "ok":
        raise sqlite3.DataError("The ledger failed SQLite’s integrity check.")

    tables = {
        row[0] for row in query("SELECT name FROM sqlite_schema WHERE type='table'")
    }
    required_columns = REQUIRED_COLUMNS.copy()
    if "month_statuses" in tables:
        required_columns["month_statuses"] = {"doctor_id", "period", "status"}
    for table, required in required_columns.items():
        columns = {row[1] for row in query(f"PRAGMA table_info({table})")}
        if table not in tables or not required <= columns:
            raise sqlite3.DataError(f"Missing or incomplete ledger table ({table}).")
    if query("PRAGMA foreign_key_check").fetchone():
        raise sqlite3.DataError("The ledger has missing linked records.")

    archived = (
        "archived"
        if any(row[1] == "archived" for row in query("PRAGMA table_info(doctors)"))
        else "0"
    )
    for name, key, flag in query(f"SELECT name, name_key, {archived} FROM doctors"):
        if (
            not isinstance(name, str)
            or not name.strip()
            or not isinstance(key, str)
            or not key
            or flag not in (0, 1)
        ):
            raise sqlite3.DataError("Invalid doctor record.")

    periods = "SELECT DISTINCT period FROM sheets"
    if "month_statuses" in tables:
        periods += " UNION SELECT period FROM month_statuses"
        for (status,) in query("SELECT DISTINCT status FROM month_statuses"):
            if status not in MONTH_STATUSES:
                raise sqlite3.DataError("Invalid monthly payment status.")
        if query(
            "SELECT doctor_id FROM month_statuses EXCEPT SELECT id FROM doctors"
        ).fetchone():
            raise sqlite3.DataError("A monthly payment status has no matching doctor.")
    for (period,) in query(periods):
        try:
            validate_period(period)
        except ValueError:
            raise sqlite3.DataError("Invalid worksheet month.") from None

    # Also check relationships in older files without declared foreign keys.
    if query("SELECT doctor_id FROM sheets EXCEPT SELECT id FROM doctors").fetchone():
        raise sqlite3.DataError("A worksheet has no matching doctor.")
    if query("SELECT sheet_id FROM revisions EXCEPT SELECT id FROM sheets").fetchone():
        raise sqlite3.DataError("A version has no matching worksheet.")
    if query("""
        SELECT s.id FROM sheets s LEFT JOIN revisions r ON r.sheet_id = s.id
        GROUP BY s.id HAVING COUNT(r.number) = 0 OR MIN(r.number) != 1
            OR MAX(r.number) != COUNT(r.number)
    """).fetchone():
        raise sqlite3.DataError("Worksheet history is incomplete.")

    if not full:
        return
    for row in query("SELECT number, saved_at, action, entries FROM revisions"):
        payload = row[3]
        if verified is not None and isinstance(payload, bytes):
            # Old versions are immutable. Recheck the bytes on every automatic
            # copy without decompressing years of identical history each time.
            digest = hashlib.sha256(payload).digest()
            if digest in verified:
                decode_revision_info(*row[:3])
                continue
            decode_revision(*row)
            verified.add(digest)
        else:
            decode_revision(*row)
