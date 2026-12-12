from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel, QPushButton

from .. import ASSETS
from ..models import Revision, format_price, format_vat_rate

USER_ROLE = Qt.ItemDataRole.UserRole


def label(text: str = "", name: str = "") -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(name)
    return widget


def brand_image(filename: str, width: int, height: int) -> QLabel:
    widget = QLabel()
    image = QPixmap(str(ASSETS / filename))
    widget.setPixmap(
        image.scaled(width, height, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    )
    widget.setAccessibleName("Najjar Dent")
    return widget


def button(text: str, name: str = "") -> QPushButton:
    widget = QPushButton(text)
    widget.setObjectName(name)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


def revision_summary(revision: Revision) -> str:
    count = len(revision.entries)
    entries = f"{count} {'entry' if count == 1 else 'entries'}"
    rate = format_vat_rate(revision.vat_rate)
    summary = [
        entries,
        f"Net {format_price(revision.total)}",
        f"VAT ({rate}) {format_price(revision.vat_amount)}",
        f"Total incl. VAT {format_price(revision.total_with_vat)}",
    ]
    if revision.payments:
        summary.append(f"Paid {format_price(revision.paid)}")
        balance = "Credit" if revision.balance < 0 else "Balance due"
        summary.append(f"{balance} {format_price(abs(revision.balance))}")
    return "  ·  ".join(summary)
