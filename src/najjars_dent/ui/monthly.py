"""Monthly worksheet notes and advance payments."""

from datetime import date

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..models import (
    Payment,
    Revision,
    format_date,
    format_price,
    parse_date,
    parse_price,
)
from .common import button, label
from .dialogs import dialog_buttons
from .drafts import DraftDialog


class NoteDialog(DraftDialog):
    def __init__(self, parent: QWidget, note: str):
        super().__init__(parent)
        self.setWindowTitle("Worksheet note")
        self.resize(490, 300)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        layout.addWidget(label("Worksheet note  /  הערה", "dialogTitle"))
        layout.addWidget(
            label(
                "Shown above the totals in the PDF. Clear the text to remove it.",
                "muted",
            )
        )
        self.text = QPlainTextEdit()
        self.text.setPlainText(note)
        self.text.setAccessibleName("Worksheet note")
        self.text.setTabChangesFocus(True)
        layout.addWidget(self.text, 1)
        layout.addWidget(dialog_buttons(self, "Save note"))
        self.text.setFocus()


class PaymentDialog(DraftDialog):
    def __init__(self, parent: QWidget, payment: Payment | None = None):
        super().__init__(parent)
        title = "Edit payment" if payment else "Add payment"
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        self.payment = payment
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(10)
        layout.addWidget(label(title, "dialogTitle"))
        self.amount = QLineEdit(format_price(payment.amount) if payment else "")
        self.amount.setPlaceholderText("0.00")
        self.method = QLineEdit(payment.method if payment else "")
        self.method.setPlaceholderText("e.g. Card or bank transfer")
        self.method.setMaxLength(120)
        self.date = QLineEdit(format_date(payment.date) if payment else "")
        self.date.setPlaceholderText("DD/MM/YYYY")
        for caption, field in (
            ("Amount  /  סכום", self.amount),
            ("Payment type  /  אמצעי תשלום", self.method),
            ("Payment date  /  תאריך תשלום", self.date),
        ):
            name = label(caption, "fieldLabel")
            name.setBuddy(field)
            layout.addWidget(name)
            if field is self.date:
                row = QHBoxLayout()
                row.addWidget(field)
                today = button("Today")
                today.setAutoDefault(False)
                today.clicked.connect(
                    lambda: self.date.setText(format_date(date.today().isoformat()))
                )
                row.addWidget(today)
                layout.addLayout(row)
            else:
                layout.addWidget(field)

        self.error = label(name="error")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        controls = dialog_buttons(self, "Save payment")
        if payment:
            remove = button("Remove", "quietDanger")
            remove.setAutoDefault(False)
            remove.clicked.connect(self._remove)
            controls.addButton(remove, QDialogButtonBox.ButtonRole.DestructiveRole)
        layout.addWidget(controls)
        self.amount.setFocus()
        self.amount.selectAll()

    def _remove(self) -> None:
        answer = QMessageBox.question(
            self,
            "Remove payment",
            "Remove this payment from the worksheet?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.payment = None
            super().accept()

    def accept(self) -> None:
        try:
            self.payment = Payment(
                parse_price(self.amount.text()) or 0,
                self.method.text().strip(),
                parse_date(self.date.text()),
            )
        except ValueError as error:
            self.error.setText(str(error))
            self.error.show()
            return
        super().accept()


class MonthlyDetails(QScrollArea):
    """Show the note and individual payments while leaving room for the rows."""

    edit_payment = Signal(int)

    def __init__(self, editable: bool = False):
        super().__init__()
        self.editable = editable
        self.details = None
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.hide()

    def show_revision(self, revision: Revision) -> None:
        details = revision.note, revision.payments
        if self.details == details:
            return
        self.details = details
        if not revision.note and not revision.payments:
            self.hide()
            return
        content = QFrame()
        content.setObjectName("monthlyDetails")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(4)
        if revision.note:
            note = label(revision.note)
            note.setWordWrap(True)
            note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            line = QHBoxLayout()
            line.setSpacing(12)
            line.addWidget(label("Note", "fieldLabel"), alignment=Qt.AlignTop)
            line.addWidget(note, 1)
            layout.addLayout(line)
        for index, payment in enumerate(revision.payments):
            line = QHBoxLayout()
            line.setSpacing(12)
            line.addWidget(label("Paid", "fieldLabel"))
            line.addWidget(label(format_date(payment.date), "muted"))
            method = label(payment.method)
            method.setWordWrap(True)
            method.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
            line.addWidget(method, 1)
            line.addWidget(label(format_price(payment.amount), "fieldLabel"))
            if self.editable:
                edit = button("Edit", "worksheetAction")
                edit.setAccessibleName(f"Edit payment {index + 1}")
                edit.clicked.connect(
                    lambda checked=False, i=index: self.edit_payment.emit(i)
                )
                line.addWidget(edit)
            layout.addLayout(line)
        self.setWidget(content)
        self._fit_content()
        self.show()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_content()

    def _fit_content(self) -> None:
        if self.widget():
            height = self.widget().layout().totalHeightForWidth(self.width() - 12)
            self.setFixedHeight(min(136, max(36, height + 1)))
