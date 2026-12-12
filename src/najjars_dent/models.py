"""Worksheet records and shared date and price rules."""

import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime

DEFAULT_VAT_RATE = 1800  # Hundredths of a percent.

MONTH_NAMES = (
    ("January", "ינואר"),
    ("February", "פברואר"),
    ("March", "מרץ"),
    ("April", "אפריל"),
    ("May", "מאי"),
    ("June", "יוני"),
    ("July", "יולי"),
    ("August", "אוגוסט"),
    ("September", "ספטמבר"),
    ("October", "אוקטובר"),
    ("November", "נובמבר"),
    ("December", "דצמבר"),
)


@dataclass(frozen=True)
class Column:
    key: str
    english: str
    hebrew: str

    @property
    def labels(self) -> tuple[str, ...]:
        return tuple(text for text in (self.english, self.hebrew) if text)


DEFAULT_COLUMNS = (
    Column("patient", "Patient name", "שם המטופל"),
    Column("work", "Work type", "סוג עבודה"),
    Column("teeth", "No. of teeth", "מס׳ שיניים"),
    Column("price", "Price", "מחיר"),
    Column("date", "Entry date", "תאריך כניסה"),
    Column("exit_date", "Exit date", "תאריך יציאה"),
)
DATE_COLUMN_KEYS = ("date", "exit_date")


def month_label(period: str) -> str:
    month = date.fromisoformat(f"{period}-01")
    english, hebrew = MONTH_NAMES[month.month - 1]
    return f"{english} {month.year} / {hebrew}"


def format_price(cents: int) -> str:
    if cents < 0:
        return "-" + format_price(-cents)
    whole, fraction = divmod(cents, 100)
    return f"{whole:,}.{fraction:02d}"


def format_vat_rate(rate: int) -> str:
    whole, fraction = divmod(rate, 100)
    percentage = f"{whole}.{fraction:02d}".rstrip("0").rstrip(".")
    return f"{percentage}%"


def parse_price(text: str) -> int | None:
    """Use whole cents so prices can be added exactly."""
    text = text.strip()
    if not text:
        return None
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?", text):
        raise ValueError("Enter a price with up to two decimal places, such as 250.50.")
    whole, _, fraction = text.replace(",", "").partition(".")
    if len(whole) > 12:
        raise ValueError("Enter a price with up to 12 digits before the decimal point.")
    return 100 * int(whole) + int(fraction.ljust(2, "0"))


def parse_date(text: str) -> str:
    text = text.strip()
    if not text:
        return ""
    for pattern in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            continue
    raise ValueError("Enter a valid date in DD/MM/YYYY format.")


def format_date(value: str) -> str:
    if not value:
        return ""
    year, month, day = value.split("-")
    return f"{day}/{month}/{year}"


@dataclass(frozen=True)
class Entry:
    patient: str
    work: str
    teeth: str = ""
    price: int | None = None
    date: str = ""  # Stored as "date" in existing entries.
    extra: dict[str, str] = field(default_factory=dict)
    exit_date: str = ""

    def cells(self) -> tuple[str, ...]:
        return (
            self.patient,
            self.work,
            self.teeth,
            "" if self.price is None else format_price(self.price),
            format_date(self.date),
            format_date(self.exit_date),
        )


@dataclass(frozen=True)
class Payment:
    amount: int
    method: str
    date: str

    def __post_init__(self) -> None:
        if self.amount <= 0:
            raise ValueError("Enter a payment greater than zero.")
        if not self.method.strip():
            raise ValueError("Enter a payment type.")
        if not self.date or parse_date(self.date) != self.date:
            raise ValueError("Enter a payment date.")


@dataclass(frozen=True)
class Doctor:
    id: int
    name: str


@dataclass(frozen=True)
class Sheet:
    id: int
    doctor_id: int
    period: str


@dataclass(frozen=True)
class RevisionInfo:
    number: int
    saved_at: str
    action: str

    def local_time(self) -> datetime:
        return datetime.fromisoformat(self.saved_at).astimezone()


@dataclass(frozen=True)
class Revision(RevisionInfo):
    entries: tuple[Entry, ...]
    note: str = ""
    payments: tuple[Payment, ...] = ()
    # The rate is a global display and export preference, not part of an edit.
    vat_rate: int = field(default=DEFAULT_VAT_RATE, compare=False)

    def with_vat(self, rate: int) -> "Revision":
        return replace(self, vat_rate=rate)

    @property
    def total(self) -> int:
        return sum(entry.price or 0 for entry in self.entries)

    @property
    def vat_amount(self) -> int:
        # Round the VAT on the whole sheet to the nearest cent.
        return (self.total * self.vat_rate + 5_000) // 10_000

    @property
    def total_with_vat(self) -> int:
        return self.total + self.vat_amount

    @property
    def paid(self) -> int:
        return sum(payment.amount for payment in self.payments)

    @property
    def balance(self) -> int:
        return self.total_with_vat - self.paid
