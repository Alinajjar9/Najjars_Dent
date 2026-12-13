import json
import sqlite3
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from najjars_dent.ledger import Ledger, SheetChanged
from najjars_dent.models import Entry, Payment


class LedgerTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.ledger = Ledger(Path(directory) / "ledger.sqlite3")
        self.addCleanup(self.ledger.close)
        self.doctor = self.ledger.open_doctor("Demo")
        self.sheet = self.ledger.open_sheet(self.doctor.id, "2027-01")
        self.first = self.ledger.revision(self.sheet)

    def test_old_json_survives_edit_and_compression(self):
        old_entry = {
            "patient": "נועה",
            "work": "Crown",
            "date": "2027-01-03",
            "extra": {"shade": "A2"},
        }
        with self.ledger.connection as db:
            db.execute(
                "UPDATE revisions SET entries = ? WHERE sheet_id = ? AND number = 1",
                (json.dumps([old_entry]), self.sheet.id),
            )
        old = self.ledger.revision(self.sheet)
        self.assertEqual(
            old.entries[0].cells(), ("נועה", "Crown", "", "", "03/01/2027", "")
        )
        edited = replace(old.entries[0], exit_date="2027-01-06")
        self.ledger.save(self.sheet, old, "Entry edited", entries=(edited,))

        self.assertEqual(self.ledger.revision(self.sheet, 1), old)
        saved = self.ledger.revision(self.sheet).entries[0]
        self.assertEqual(saved, edited)
        self.assertEqual(saved.extra, {"shade": "A2"})
        types = self.ledger.connection.execute(
            "SELECT typeof(entries) FROM revisions ORDER BY number"
        )
        self.assertEqual(types.fetchall(), [("text",), ("blob",)])

    def test_each_edit_preserves_other_fields_and_previous_versions(self):
        note = "מסירה ביום ראשון\nDelivery on Sunday"
        payments = (
            Payment(5000, "העברה בנקאית", "2027-01-05"),
            Payment(2000, "Card", "2027-01-07"),
        )
        entries = (Entry("Demo", "כתר", price=10000),)
        noted = self.ledger.save(self.sheet, self.first, "Note added", note=note)
        paid = self.ledger.save(self.sheet, noted, "Payments added", payments=payments)
        full = self.ledger.save(self.sheet, paid, "Entry added", entries=entries)

        february = self.ledger.open_sheet(self.doctor.id, "2027-02")
        blank = self.ledger.revision(february)
        self.assertEqual(blank.entries, ())
        self.assertEqual(blank.note, "")
        self.assertEqual(blank.payments, ())

        self.ledger.save(self.sheet, full, "Cleared", note="", payments=())

        self.assertEqual(self.ledger.revision(self.sheet, 2).payments, ())
        self.assertEqual(self.ledger.revision(self.sheet, 3).entries, ())
        previous = self.ledger.revision(self.sheet, 4)
        self.assertEqual(previous.note, note)
        self.assertEqual(previous.payments, payments)
        current = self.ledger.revision(self.sheet)
        self.assertEqual(current.entries, entries)
        self.assertEqual(current.note, "")
        self.assertEqual(current.payments, ())

    def test_unchanged_save_and_vat_preference_do_not_add_history(self):
        preview = self.first.with_vat(1750)
        saved = self.ledger.save(self.sheet, preview, "No changes", note="", entries=())
        self.assertEqual(saved, self.first)
        self.assertEqual(len(self.ledger.history(self.sheet)), 1)

    def test_vat_rounds_once_on_net_then_payments_reduce_balance(self):
        # 18% of 25 cents is 4.5 cents, rounded to 5 on the whole sheet.
        entries = (Entry("A", "Work", price=1), Entry("B", "Work", price=24))
        first = Payment(10, "Card", "2027-01-05")
        second = Payment(23, "Cash", "2027-01-07")
        sheet = replace(self.first, entries=entries, payments=(first,)).with_vat(1800)
        self.assertEqual(sheet.vat_amount, 5)
        self.assertEqual(sheet.total_with_vat, 30)
        self.assertEqual(sheet.balance, 20)
        overpaid = replace(sheet, payments=(first, second))
        self.assertEqual(overpaid.paid, 33)
        self.assertEqual(overpaid.balance, -3)
        self.assertEqual(overpaid.with_vat(1000).balance, -5)

    def test_stale_edit_cannot_overwrite_another_window(self):
        other = Ledger(self.ledger.path)
        self.addCleanup(other.close)
        latest = other.save(self.sheet, self.first, "Note added", note="Keep this")
        with self.assertRaises(SheetChanged):
            self.ledger.save(self.sheet, self.first, "Note edited", note="Stale edit")
        self.assertEqual(self.ledger.revision(self.sheet), latest)

    def test_manual_month_status_is_independent_of_worksheets_and_payments(self):
        doctor_id = self.doctor.id
        other = self.ledger.open_doctor("Other")
        self.ledger.set_month_status(doctor_id, "2027-01", "unpaid")
        self.ledger.set_month_status(doctor_id, "2027-01", "partial")
        self.ledger.set_month_status(doctor_id, "2028-01", "paid")
        self.assertEqual(self.ledger.sheets(doctor_id), [self.sheet])
        self.assertEqual(self.ledger.revision(self.sheet), self.first)
        self.assertEqual(self.ledger.month_statuses(other.id), {})
        self.ledger.save(
            self.sheet,
            self.first,
            "Payment added",
            payments=(Payment(100, "Cash", "2027-01-03"),),
        )
        reopened = Ledger(self.ledger.path)
        self.addCleanup(reopened.close)
        self.assertEqual(
            reopened.month_statuses(doctor_id),
            {"2027-01": "partial", "2028-01": "paid"},
        )
        reopened.set_month_status(doctor_id, "2027-01", None)
        self.assertEqual(reopened.month_statuses(doctor_id), {"2028-01": "paid"})
        self.assertEqual(reopened.revision(self.sheet).paid, 100)
        self.assertEqual(len(reopened.history(self.sheet)), 2)

    def test_month_status_validation_archive_and_deletion(self):
        doctor_id = self.doctor.id
        for period, status in (
            ("2027-1", "paid"),
            ("2027-13", None),
            ("2027-01", "other"),
        ):
            with (
                self.subTest(period=period, status=status),
                self.assertRaises(ValueError),
            ):
                self.ledger.set_month_status(doctor_id, period, status)
        self.ledger.set_month_status(doctor_id, "2027-01", "unpaid")
        self.ledger.archive_doctor(self.doctor)
        with self.assertRaises(LookupError):
            self.ledger.month_statuses(doctor_id)
        with self.assertRaises(LookupError):
            self.ledger.set_month_status(doctor_id, "2027-01", None)
        self.ledger.restore_doctor(self.doctor)
        self.assertEqual(self.ledger.month_statuses(doctor_id), {"2027-01": "unpaid"})
        self.ledger.archive_doctor(self.doctor)
        self.ledger.delete_archived_doctor(self.doctor, "Demo")
        self.assertIsNone(
            self.ledger.connection.execute("SELECT 1 FROM month_statuses").fetchone()
        )
        with self.assertRaises(LookupError):
            self.ledger.set_month_status(doctor_id, "2027-01", "paid")

    def test_archive_survives_restart_and_restore_preserves_all_versions(self):
        complete = self.ledger.save(
            self.sheet,
            self.first,
            "Work recorded",
            note="תודה",
            entries=(Entry("Demo", "כתר", price=10000),),
            payments=(Payment(5000, "Card", "2027-01-03"),),
        )
        february = self.ledger.open_sheet(self.doctor.id, "2027-02")
        self.ledger.archive_doctor(self.doctor)

        reopened = Ledger(self.ledger.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.doctors(), [])
        self.assertEqual(reopened.doctors(archived=True), [self.doctor])
        with self.assertRaisesRegex(ValueError, "Restore doctor"):
            reopened.open_doctor("  DEMO ")
        reopened.restore_doctor(self.doctor)

        self.assertEqual(reopened.doctors(), [self.doctor])
        self.assertEqual(reopened.doctors(archived=True), [])
        self.assertEqual(reopened.sheets(self.doctor.id), [february, self.sheet])
        self.assertEqual(reopened.revision(self.sheet), complete)
        self.assertEqual(reopened.revision(self.sheet, 1), self.first)
        self.assertEqual(len(reopened.history(self.sheet)), 2)

    def test_delete_removes_only_selected_doctor_and_all_their_history(self):
        self.ledger.save(self.sheet, self.first, "Note added", note="Remove this")
        february = self.ledger.open_sheet(self.doctor.id, "2027-02")
        other = self.ledger.open_doctor("Other")
        kept = self.ledger.open_sheet(other.id, self.sheet.period)
        original = self.ledger.revision(kept)
        self.ledger.archive_doctor(other)
        self.ledger.archive_doctor(self.doctor)

        deleted = self.ledger.delete_archived_doctor(self.doctor, "Demo")
        self.assertCountEqual(deleted, [self.sheet, february])
        self.ledger.compact()
        reopened = Ledger(self.ledger.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.doctors(archived=True), [other])
        rows = reopened.connection.execute("SELECT sheet_id FROM revisions")
        self.assertEqual(rows.fetchall(), [(kept.id,)])
        reopened.restore_doctor(other)
        self.assertEqual(reopened.revision(kept), original)

        fresh = reopened.open_doctor("Demo")
        self.assertNotEqual(fresh.id, self.doctor.id)
        self.assertEqual(reopened.sheets(fresh.id), [])
        reopened.archive_doctor(fresh)
        with self.assertRaises(LookupError):
            reopened.delete_archived_doctor(self.doctor, "Demo")
        self.assertEqual(reopened.doctors(archived=True), [fresh])

    def test_delete_requires_archived_identity_and_exact_confirmation(self):
        with self.assertRaises(LookupError):
            self.ledger.delete_archived_doctor(self.doctor, "Demo")
        self.ledger.archive_doctor(self.doctor)
        for text in ("", "demo", "Demo "):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.ledger.delete_archived_doctor(self.doctor, text)
        wrong = replace(self.doctor, name="Other")
        with self.assertRaises(LookupError):
            self.ledger.delete_archived_doctor(wrong, wrong.name)
        self.ledger.restore_doctor(self.doctor)
        self.assertEqual(self.ledger.revision(self.sheet), self.first)

    def test_failed_delete_rolls_back_worksheets_and_history(self):
        self.ledger.archive_doctor(self.doctor)
        self.ledger.connection.execute("""
            CREATE TEMP TRIGGER block_delete BEFORE DELETE ON doctors
            BEGIN SELECT RAISE(ABORT, 'blocked'); END
        """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "blocked"):
            self.ledger.delete_archived_doctor(self.doctor, "Demo")
        self.ledger.restore_doctor(self.doctor)
        self.assertEqual(self.ledger.sheets(self.doctor.id), [self.sheet])
        self.assertEqual(self.ledger.revision(self.sheet), self.first)

    def test_stale_window_cannot_read_or_change_archived_data(self):
        other = Ledger(self.ledger.path)
        self.addCleanup(other.close)
        other.archive_doctor(self.doctor)
        for operation, args in (
            (self.ledger.sheets, (self.doctor.id,)),
            (self.ledger.open_sheet, (self.doctor.id, "2027-02")),
            (self.ledger.history, (self.sheet,)),
            (self.ledger.revision, (self.sheet,)),
            (self.ledger.revision, (self.sheet, 1)),
            (self.ledger.archive_doctor, (self.doctor,)),
        ):
            with (
                self.subTest(operation=operation.__name__),
                self.assertRaises(LookupError),
            ):
                operation(*args)
        with self.assertRaises(LookupError):
            self.ledger.save(self.sheet, self.first, "Stale edit", note="Stale")
        other.restore_doctor(self.doctor)
        self.assertEqual(other.sheets(self.doctor.id), [self.sheet])
        self.assertEqual(other.revision(self.sheet), self.first)

    def test_upgrade_adds_month_statuses_to_existing_ledger(self):
        with self.ledger.connection as db:
            db.execute("DROP TABLE month_statuses")
        self.ledger.close()
        upgraded = Ledger(self.ledger.path)
        self.addCleanup(upgraded.close)
        self.assertEqual(upgraded.month_statuses(self.doctor.id), {})
        self.assertEqual(upgraded.revision(self.sheet), self.first)
        upgraded.set_month_status(self.doctor.id, "2027-01", "paid")
        self.assertEqual(upgraded.month_statuses(self.doctor.id), {"2027-01": "paid"})

    def test_legacy_doctors_start_active(self):
        # Reproduce the older schema on this test's disposable populated ledger.
        with self.ledger.connection as db:
            db.execute("ALTER TABLE doctors DROP COLUMN archived")
        self.ledger.close()
        upgraded = Ledger(self.ledger.path)
        self.addCleanup(upgraded.close)
        self.assertEqual(upgraded.doctors(), [self.doctor])
        self.assertEqual(upgraded.sheets(self.doctor.id), [self.sheet])
        self.assertEqual(upgraded.revision(self.sheet), self.first)
        upgraded.archive_doctor(self.doctor)
        self.assertEqual(upgraded.doctors(archived=True), [self.doctor])
