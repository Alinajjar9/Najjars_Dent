import json
import sqlite3
import unittest
import zlib
from dataclasses import replace
from unittest.mock import patch

from najjars_dent.models import Entry, Payment, Revision
from najjars_dent.storage import decode_revision, encode_snapshot, validate_database

SAVED_AT = "2027-01-19T13:15:00+00:00"


class SnapshotTests(unittest.TestCase):
    def test_round_trip_includes_dates_note_and_payments(self):
        entry = Entry("Demo", "כתר", date="2027-01-03", exit_date="2027-01-05")
        payment = Payment(12500, "Card", "2027-01-10")
        version = Revision(3, SAVED_AT, "Saved", (entry,), "תודה", (payment,))
        self.assertEqual(
            decode_revision(3, SAVED_AT, "Saved", encode_snapshot(version)), version
        )
        with self.assertRaises(sqlite3.DataError):
            encode_snapshot(replace(version, entries=(replace(entry, price=True),)))

    def test_invalid_snapshots_fail_without_patient_details(self):
        patient = "Example patient"
        valid = zlib.compress(b'{"entries":[]}')
        invalid = [
            valid[:-1],
            valid + b"bad",
            "{}",
            json.dumps([{"patient": patient, "work": "Test", "date": "2027-02-29"}]),
            json.dumps([{"patient": patient, "work": 1}]),
            zlib.compress(b'{"entries":[],"note":null}'),
            zlib.compress(
                b'{"entries":[],"payments":[{"amount":1,"method":3,"date":"2027-01-02"}]}'
            ),
        ]
        for value in invalid:
            with (
                self.subTest(payload=value),
                self.assertRaises(sqlite3.DataError) as error,
            ):
                decode_revision(2, SAVED_AT, "Edited", value)
            self.assertNotIn(patient, str(error.exception))

    def test_oversized_snapshot_is_never_written_or_expanded(self):
        revision = Revision(1, SAVED_AT, "Saved", (), "x" * 1000)
        compressed = encode_snapshot(revision)
        with patch("najjars_dent.storage.MAX_SNAPSHOT_BYTES", 100):
            with self.assertRaises(sqlite3.DataError):
                decode_revision(1, SAVED_AT, "Saved", compressed)
            with self.assertRaises(sqlite3.DataError):
                encode_snapshot(revision)


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE doctors (id INTEGER PRIMARY KEY, name TEXT, name_key TEXT UNIQUE);
            CREATE TABLE sheets (id INTEGER PRIMARY KEY, doctor_id INTEGER, period TEXT,
                                 column_layout TEXT, UNIQUE (doctor_id, period));
            CREATE TABLE revisions (sheet_id INTEGER, number INTEGER, saved_at TEXT,
                                    action TEXT, entries TEXT, vat_rate INTEGER, PRIMARY KEY (sheet_id, number));
            INSERT INTO doctors VALUES (1, 'Demo', 'demo');
            INSERT INTO sheets VALUES (1, 1, '2027-01', NULL);
            INSERT INTO revisions VALUES (1, 1, '2027-01-01T10:00:00+00:00', 'Created', '[]', NULL);
            INSERT INTO revisions VALUES (1, 2, '2027-01-02T10:00:00+00:00', 'Edited',
                '[{"patient":"Demo","work":"כתר","extra":{"shade":"A2"}}]', 1800);
        """)

    def test_old_ledger_checks_are_read_only(self):
        self.db.execute("PRAGMA query_only=ON")
        validate_database(self.db, full=False)
        validate_database(self.db)

    def test_missing_tables_parents_or_versions_and_invalid_month(self):
        for statement in (
            "DROP TABLE sheets",
            "ALTER TABLE revisions DROP COLUMN entries",
            "DELETE FROM doctors",
            "DELETE FROM sheets",
            "DELETE FROM revisions",
            "UPDATE revisions SET number=3 WHERE number=2",
            "UPDATE sheets SET period='2027-13'",
        ):
            with self.subTest(statement=statement):
                self.db.execute("SAVEPOINT change")
                self.db.execute(statement)
                with self.assertRaises(sqlite3.DataError):
                    validate_database(self.db, full=False)
                self.db.execute("ROLLBACK TO change")
                self.db.execute("RELEASE change")

    def test_full_check_includes_earlier_versions(self):
        for column in ("saved_at", "entries"):
            with self.subTest(column=column):
                self.db.execute(
                    f"UPDATE revisions SET {column} = 'bad data' WHERE number=1"
                )
                with self.assertRaises(sqlite3.DataError):
                    validate_database(self.db)
                self.db.rollback()
