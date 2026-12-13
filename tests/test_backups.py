import sqlite3
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from najjars_dent.backups import (
    DAILY_LIMIT,
    automatic_backup,
    backup_folder,
    create_backup,
    restore_backup,
)
from najjars_dent.ledger import Ledger
from najjars_dent.models import Entry, Payment


class BackupTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.path = root / "ledger.sqlite3"
        self.folder = backup_folder(self.path)
        self.manual = self.folder / "keep.sqlite3"
        self.ledger = Ledger(self.path)
        self.addCleanup(self.ledger.close)
        self.db = self.ledger.connection
        self.sheet = self.ledger.open_sheet(
            self.ledger.open_doctor("Demo").id, "2027-01"
        )
        self.saved = self.ledger.save(
            self.sheet,
            self.ledger.revision(self.sheet),
            "Work recorded",
            entries=(Entry("Demo", "כתר", price=10000),),
            note="תודה",
            payments=(Payment(2500, "Card", "2027-01-03"),),
        )

    def restore(self, source):
        return restore_backup(self.path, self.db, source)

    def test_restore_saves_the_current_ledger_and_can_be_undone(self):
        self.ledger.set_month_status(self.sheet.doctor_id, "2027-02", "paid")
        create_backup(self.path, self.manual)
        original = self.manual.read_bytes()
        self.ledger.set_month_status(self.sheet.doctor_id, "2027-02", None)
        newer = self.ledger.save(self.sheet, self.saved, "Edited", note="Newer")
        other = self.ledger.open_doctor("Other")
        self.ledger.archive_doctor(other)

        recovery = self.restore(self.manual)
        self.assertEqual(
            self.ledger.month_statuses(self.sheet.doctor_id), {"2027-02": "paid"}
        )
        self.assertEqual(self.ledger.revision(self.sheet), self.saved)
        self.assertEqual(self.ledger.doctors(archived=True), [])
        self.assertEqual(self.manual.read_bytes(), original)
        self.restore(recovery)
        self.assertEqual(self.ledger.month_statuses(self.sheet.doctor_id), {})
        self.assertEqual(self.ledger.revision(self.sheet), newer)
        self.assertEqual(self.ledger.doctors(archived=True), [other])
        self.assertEqual(len(self.ledger.history(self.sheet)), 3)

    def test_legacy_metadata_restored_without_importing_triggers(self):
        create_backup(self.path, self.manual)
        self.ledger.set_month_status(self.sheet.doctor_id, self.sheet.period, "paid")
        with closing(sqlite3.connect(self.manual)) as old:
            old.executescript("""
                DROP TABLE month_statuses;
                ALTER TABLE doctors DROP COLUMN archived;
                ALTER TABLE sheets ADD COLUMN column_layout TEXT;
                ALTER TABLE revisions ADD COLUMN vat_rate INTEGER;
                UPDATE sheets SET column_layout = '[]';
                UPDATE revisions SET entries = '[]', vat_rate = 1800 WHERE number = 1;
                CREATE TRIGGER example BEFORE INSERT ON revisions
                BEGIN SELECT RAISE(ABORT, 'unexpected trigger'); END;
            """)
        self.restore(self.manual)
        self.assertEqual(self.ledger.month_statuses(self.sheet.doctor_id), {})
        self.assertEqual(self.ledger.revision(self.sheet, 1).entries, ())
        row = self.db.execute(
            "SELECT vat_rate FROM revisions WHERE number=1"
        ).fetchone()
        self.assertEqual(row, (1800,))
        self.assertEqual(
            self.db.execute("SELECT column_layout FROM sheets").fetchone(), ("[]",)
        )
        self.ledger.save(self.sheet, self.saved, "Edited", note="Still writable")

    def test_invalid_month_status_does_not_replace_ledger(self):
        create_backup(self.path, self.manual)
        with closing(sqlite3.connect(self.manual)) as db, db:
            db.execute(
                "INSERT INTO month_statuses VALUES (?, '2027-13', 'paid')",
                (self.sheet.doctor_id,),
            )
        with self.assertRaises(sqlite3.DataError):
            self.restore(self.manual)
        self.assertEqual(self.ledger.revision(self.sheet), self.saved)

    def test_bad_or_missing_source_does_not_change_live_records(self):
        broken = self.path.with_name("broken.sqlite3")
        broken.write_bytes(b"damaged")
        wrong = self.path.with_name("wrong.sqlite3")
        with closing(sqlite3.connect(wrong)) as db:
            db.execute("CREATE TABLE unrelated (id INTEGER)")
        create_backup(self.path, self.manual)
        with closing(sqlite3.connect(self.manual)) as db, db:
            db.execute("UPDATE revisions SET entries = x'00' WHERE number = 1")
        missing = self.path.with_name("missing.sqlite3")
        for source in (broken, wrong, missing, self.manual, self.path):
            with self.subTest(source=source):
                with self.assertRaises((sqlite3.Error, OSError, ValueError)):
                    self.restore(source)
                self.assertEqual(self.ledger.revision(self.sheet), self.saved)
        self.assertFalse(missing.exists())

    def test_restore_failure_after_deletes_rolls_back_every_record(self):
        create_backup(self.path, self.manual)
        newer = self.ledger.save(self.sheet, self.saved, "Changed", payments=())
        self.db.execute("""
            CREATE TEMP TRIGGER stop_restore BEFORE INSERT ON revisions
            BEGIN SELECT RAISE(ABORT, 'interrupted'); END
        """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "interrupted"):
            self.restore(self.manual)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.ledger.revision(self.sheet), newer)
        self.assertEqual(self.ledger.revision(self.sheet, 2), self.saved)

    def test_backup_cannot_replace_live_database_or_previous_manual_copy(self):
        create_backup(self.path, self.manual)
        original = self.manual.read_bytes()
        newer = self.ledger.save(self.sheet, self.saved, "Edited", note="Newer")
        for destination in (self.path, self.manual):
            with self.assertRaises((FileExistsError, ValueError)):
                create_backup(self.path, destination)
        self.assertEqual(self.manual.read_bytes(), original)
        self.assertEqual(self.ledger.revision(self.sheet), newer)

    def test_failed_publish_preserves_previous_latest(self):
        automatic_backup(self.path)
        latest = self.folder / "latest.sqlite3"
        original = latest.read_bytes()
        newer = self.ledger.save(self.sheet, self.saved, "Edited", note="Newer")
        with patch("najjars_dent.backups.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                automatic_backup(self.path)
        self.assertEqual(latest.read_bytes(), original)
        self.assertEqual(self.ledger.revision(self.sheet), newer)
        automatic_backup(self.path)
        with closing(Ledger(latest)) as copy:
            self.assertEqual(copy.revision(self.sheet), newer)
        with closing(Ledger(next(self.folder.glob("daily-*.sqlite3")))) as daily:
            self.assertEqual(daily.revision(self.sheet), self.saved)

    def test_daily_rotation_only_after_success_and_only_daily_files(self):
        create_backup(self.path, self.manual)
        days = [date(2027, 1, 1) + timedelta(days=i) for i in range(DAILY_LIMIT + 1)]
        with patch("najjars_dent.backups.date") as calendar:
            for day in days[:-1]:
                calendar.today.return_value = day
                automatic_backup(self.path)
            calendar.today.return_value = days[-1]
            oldest = self.folder / f"daily-{days[0]}.sqlite3"
            # A damaged JSON payload still passes SQLite's physical integrity check.
            with self.db:
                self.db.execute("UPDATE revisions SET entries='bad' WHERE number=1")
            with self.assertRaises(sqlite3.DataError):
                automatic_backup(self.path)
            self.assertTrue(oldest.exists())
            with self.db:
                self.db.execute("UPDATE revisions SET entries='[]' WHERE number=1")
            automatic_backup(self.path)
        self.assertFalse(oldest.exists())
        self.assertEqual(len(list(self.folder.glob("daily-*.sqlite3"))), DAILY_LIMIT)
        self.assertTrue(self.manual.is_file())

    def test_second_drive_unplugged_does_not_block_local_backup(self):
        second = self.path.parent / "Najjar Dent backups-test"
        second.mkdir()
        verified = set()
        automatic_backup(self.path, verified, second)
        self.assertTrue((second / "latest.sqlite3").is_file())
        old = second.rename(second.with_name("disconnected"))
        updated = self.ledger.save(self.sheet, self.saved, "Edited", note="Keep this")
        with self.assertRaises(OSError):
            automatic_backup(self.path, verified, second)
        self.assertFalse(second.exists())
        with closing(Ledger(self.folder / "latest.sqlite3")) as local:
            self.assertEqual(local.revision(self.sheet), updated)
        old.rename(second)
        automatic_backup(self.path, verified, second)
        with closing(Ledger(second / "latest.sqlite3")) as extra:
            self.assertEqual(extra.revision(self.sheet), updated)
        with closing(Ledger(next(second.glob("daily-*.sqlite3")))) as daily:
            self.assertEqual(daily.revision(self.sheet), self.saved)

    def test_pre_restore_backup_failure_cancels_the_restore(self):
        create_backup(self.path, self.manual)
        new = self.ledger.save(self.sheet, self.saved, "Edited", note="Keep this")
        with patch(
            "najjars_dent.backups.create_backup", side_effect=OSError("Disk full")
        ):
            with self.assertRaises(OSError):
                self.restore(self.manual)
        self.assertEqual(self.ledger.revision(self.sheet), new)
