from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLayout,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..models import (
    DATE_COLUMN_KEYS,
    DEFAULT_COLUMNS,
    Entry,
    parse_date,
    parse_price,
)
from .common import label
from .drafts import DraftDialog


def dialog_buttons(dialog: QDialog, confirm: str) -> QDialogButtonBox:
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    confirm_button = box.addButton(confirm, QDialogButtonBox.ButtonRole.AcceptRole)
    confirm_button.setObjectName("primary")
    confirm_button.setDefault(True)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


class DoctorDialog(QDialog):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle("New doctor")
        self.setMinimumWidth(420)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Doctor’s name")
        self.name.setMaxLength(120)
        self.error = label(name="error")
        self.error.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        layout.addWidget(label("New doctor", "dialogTitle"))
        name_label = label("Doctor’s name  /  שם הרופא", "fieldLabel")
        name_label.setBuddy(self.name)
        layout.addWidget(name_label)
        layout.addWidget(self.name)
        layout.addWidget(self.error)
        layout.addWidget(dialog_buttons(self, "Add doctor"))
        self.name.setFocus()

    def accept(self) -> None:
        if not self.name.text().strip():
            self.error.setText("Enter a doctor’s name.")
            self.error.show()
            self.name.setFocus()
            return
        super().accept()


class DoctorConfirmationDialog(QDialog):
    def __init__(
        self, parent: QWidget, doctor_name: str, action: str, title: str, warning: str
    ):
        super().__init__(parent)
        self.setWindowTitle(action)
        self.setMinimumWidth(500)
        self.doctor_name = doctor_name
        self.confirmation = QLineEdit()
        self.confirmation.setAccessibleName("Type the doctor’s exact name to confirm")
        self.confirmation.setPlaceholderText("Doctor’s name")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 26)
        layout.setSpacing(15)
        layout.addWidget(label(title, "dialogTitle"))
        name = label(doctor_name, "sectionTitle")
        name.setWordWrap(True)
        layout.addWidget(name)
        details = label(warning)
        details.setWordWrap(True)
        layout.addWidget(details)
        layout.addWidget(label("Type the doctor’s exact name to confirm", "fieldLabel"))
        layout.addWidget(self.confirmation)

        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.confirm_button = controls.addButton(
            action, QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.confirm_button.setObjectName("danger")
        self.confirm_button.setEnabled(False)
        controls.accepted.connect(self.accept)
        controls.rejected.connect(self.reject)
        self.confirmation.textChanged.connect(self._check_confirmation)
        layout.addWidget(controls)
        self.confirmation.setFocus()

    def _check_confirmation(self, text: str) -> None:
        self.confirm_button.setEnabled(text == self.doctor_name)

    def accept(self) -> None:
        if self.confirmation.text() == self.doctor_name:
            super().accept()


class ArchiveDoctorDialog(DoctorConfirmationDialog):
    def __init__(self, parent: QWidget, doctor_name: str, sheet_count: int):
        worksheets = "worksheet" if sheet_count == 1 else "worksheets"
        super().__init__(
            parent,
            doctor_name,
            "Archive doctor",
            "Archive this doctor?",
            f"The app will keep {sheet_count} {worksheets} and all saved history. "
            "You can restore this doctor from Archived doctors.",
        )


class DeleteDoctorDialog(DoctorConfirmationDialog):
    def __init__(self, parent: QWidget, doctor_name: str, sheet_count: int):
        worksheets = "worksheet" if sheet_count == 1 else "worksheets"
        super().__init__(
            parent,
            doctor_name,
            "Delete permanently",
            "Permanently delete this doctor?",
            f"This removes the doctor, {sheet_count} {worksheets}, all entries, notes, "
            "payments, history and pending drafts from this ledger. You can’t undo this. "
            "Existing backups and exported PDFs may still contain this data.",
        )


class WorkEditor(QPlainTextEdit):
    """Grow with wrapped lines, then scroll within the available dialog space."""

    def __init__(self, value: str):
        super().__init__()
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().documentLayout().documentSizeChanged.connect(
            self._fit_text, Qt.ConnectionType.QueuedConnection
        )
        self.setPlainText(value)
        self._fit_text()

    def _fit_text(self) -> None:
        lines = min(9, max(2, self.document().lineCount()))
        self.setFixedHeight(lines * self.fontMetrics().height() + 22)
        self.ensureCursorVisible()


class EntryDialog(DraftDialog):
    def __init__(self, parent: QWidget, entry: Entry | None = None):
        super().__init__(parent)
        self.setObjectName("entryDialog")
        title = "Edit entry" if entry else "Add entry"
        self.setWindowTitle(title)
        self.entry: Entry | None = None
        self.fields: dict[str, QLineEdit | WorkEditor] = {}
        self.previous_extra = dict(entry.extra) if entry else {}

        layout = QVBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)
        layout.addWidget(label(title, "dialogTitle"))

        values = entry.cells() if entry else ("",) * len(DEFAULT_COLUMNS)
        placeholders = {
            "teeth": "e.g. 2 or 1 + 1",
            "price": "0.00",
            "date": "DD/MM/YYYY",
            "exit_date": "DD/MM/YYYY",
        }
        form = QGridLayout()
        form.setSpacing(12)
        form.setColumnMinimumWidth(0, 224)
        form.setColumnMinimumWidth(1, 224)
        for index, (column, value) in enumerate(
            zip(DEFAULT_COLUMNS, values, strict=True)
        ):
            group = QVBoxLayout()
            group.setSpacing(5)
            field_label = label("  /  ".join(column.labels), "fieldLabel")
            if column.key == "work":
                field = WorkEditor(value)
            else:
                field = QLineEdit(value)
                field.setPlaceholderText(placeholders.get(column.key, ""))
                if column.key in ("patient", "teeth"):
                    field.setMaxLength(120 if column.key == "patient" else 40)
            field_label.setBuddy(field)
            group.addWidget(field_label)
            group.addWidget(field)
            if index < 2:
                form.addLayout(group, index, 0, 1, 2)
            else:
                form.addLayout(group, 1 + index // 2, index % 2)
            self.fields[column.key] = field
        layout.addLayout(form)

        self.error = label(name="error")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        layout.addWidget(dialog_buttons(self, "Save entry"))
        self.fields["patient"].setFocus()

    def accept(self) -> None:
        values = {
            key: (
                field.toPlainText() if isinstance(field, WorkEditor) else field.text()
            ).strip()
            for key, field in self.fields.items()
        }
        if not values["patient"]:
            self.show_error("Enter a patient name.", "patient")
            return
        try:
            cents = parse_price(values["price"])
        except ValueError as error:
            self.show_error(str(error), "price")
            return
        dates = {}
        for key in DATE_COLUMN_KEYS:
            try:
                dates[key] = parse_date(values[key])
            except ValueError as error:
                self.show_error(str(error), key)
                return
        if dates["date"] and dates["exit_date"] and dates["exit_date"] < dates["date"]:
            self.show_error("Exit date cannot be before entry date.", "exit_date")
            return
        self.entry = Entry(
            patient=values["patient"],
            work=values["work"],
            teeth=values["teeth"],
            price=cents,
            date=dates["date"],
            exit_date=dates["exit_date"],
            extra=self.previous_extra,
        )
        super().accept()

    def show_error(self, message: str, column: str) -> None:
        self.error.setText(message)
        self.error.show()
        self.fields[column].setFocus()
