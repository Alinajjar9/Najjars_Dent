import sqlite3

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ..ledger import Ledger
from ..models import DEFAULT_VAT_RATE, Revision, Sheet, month_label
from .common import USER_ROLE, button, label, revision_summary
from .monthly import MonthlyDetails
from .worksheet import EntriesTable


class HistoryDialog(QDialog):
    def __init__(
        self,
        parent: QWidget,
        ledger: Ledger,
        sheet: Sheet,
        doctor: str,
        scale: int = 100,
        *,
        vat_rate: int = DEFAULT_VAT_RATE,
    ):
        super().__init__(parent)
        self.ledger = ledger
        self.sheet = sheet
        self.vat_rate = vat_rate
        self.restore_revision: Revision | None = None
        self._latest: Revision | None = None
        self._preview: Revision | None = None
        self.setWindowTitle("Sheet history")
        self.setMinimumSize(820, 500)
        self.resize(1060, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        layout.addWidget(label("Sheet history", "dialogTitle"))
        heading = label(
            f"{month_label(sheet.period)}  ·  \u2068{doctor}\u2069", "muted"
        )
        heading.setWordWrap(True)
        layout.addWidget(heading)

        content = QHBoxLayout()
        content.setSpacing(12)
        version_card = QFrame()
        version_card.setObjectName("card")
        version_card.setFixedWidth(220)
        versions_layout = QVBoxLayout(version_card)
        versions_layout.setContentsMargins(6, 6, 6, 6)
        self.versions = QListWidget()
        self.versions.setObjectName("versions")
        self.versions.setAccessibleName("Saved versions")
        versions_layout.addWidget(self.versions)
        content.addWidget(version_card)
        card = QFrame()
        card.setObjectName("card")
        preview = QVBoxLayout(card)
        preview.setContentsMargins(1, 1, 1, 1)
        preview.setSpacing(0)
        title_bar = QFrame()
        title_bar.setObjectName("sheetTools")
        title_layout = QHBoxLayout(title_bar)
        title_layout.setContentsMargins(14, 10, 14, 10)
        self.version_label = label(name="sectionTitle")
        self.version_label.setWordWrap(True)
        title_layout.addWidget(self.version_label)
        preview.addWidget(title_bar)
        self.table = EntriesTable(scale)
        preview.addWidget(self.table, 1)
        self.details = MonthlyDetails()
        preview.addWidget(self.details)
        footer = QFrame()
        footer.setObjectName("worksheetFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(14, 9, 14, 9)
        self.summary = label(name="worksheetSummary")
        self.summary.setWordWrap(True)
        footer_layout.addWidget(self.summary)
        preview.addWidget(footer)
        content.addWidget(card, 1)
        layout.addLayout(content, 1)

        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.restore_button = button("Restore version")
        self.restore_button.setAutoDefault(False)
        self.restore_button.setEnabled(False)
        self.restore_button.clicked.connect(self._restore)
        controls.addButton(self.restore_button, QDialogButtonBox.ButtonRole.ActionRole)
        controls.rejected.connect(self.reject)
        layout.addWidget(controls)

        try:
            versions = ledger.history(sheet)
        except (sqlite3.Error, LookupError) as error:
            self._clear_preview(f"Couldn’t load history. {error}")
            return
        if not versions:
            self._clear_preview("No saved versions are available.")
            return
        for version in versions:
            try:
                timestamp = version.local_time().strftime("%d %b %Y, %H:%M:%S")
            except OSError, OverflowError, TypeError, ValueError:
                timestamp = "Date unavailable"
            item = QListWidgetItem(
                f"Version {version.number}  ·  {version.action}\n{timestamp}"
            )
            item.setData(USER_ROLE, version.number)
            item.setToolTip(f"Version {version.number}\n{version.action}\n{timestamp}")
            self.versions.addItem(item)
        self.versions.currentItemChanged.connect(self.show_version)
        self.versions.setCurrentRow(0)

    def _clear_preview(self, message: str) -> None:
        self._preview = None
        self.restore_button.setEnabled(False)
        self.version_label.setText(message)
        self.table.show_entries(())
        self.details.hide()
        self.summary.clear()

    def show_version(self, item: QListWidgetItem | None) -> None:
        if item is None:
            self._clear_preview("Select a saved version.")
            return
        try:
            revision = self.ledger.revision(self.sheet, item.data(USER_ROLE))
        except (sqlite3.Error, LookupError) as error:
            self._clear_preview(f"Couldn’t open version. {error}")
            return
        if self.versions.row(item) == 0:
            self._latest = revision
        self._preview = revision
        latest = self._latest
        self.restore_button.setEnabled(
            latest is not None
            and revision.number < latest.number
            and (
                revision.entries != latest.entries
                or revision.note != latest.note
                or revision.payments != latest.payments
            )
        )
        self.version_label.setText(f"Version {revision.number}  ·  {revision.action}")
        self.table.show_entries(revision.entries)
        self.details.show_revision(revision)
        self.details.setVisible(bool(revision.note or revision.payments))
        self.summary.setText(revision_summary(revision.with_vat(self.vat_rate)))

    def _restore(self) -> None:
        target = self._preview
        if target is None or not self.restore_button.isEnabled():
            return
        answer = QMessageBox.question(
            self,
            "Restore worksheet version?",
            f"Restore the entries, note and payments from version {target.number} "
            "as a new version? All saved versions will remain in History.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            latest = self.ledger.revision(self.sheet)
            source = self.ledger.revision(self.sheet, target.number)
        except (sqlite3.Error, LookupError) as error:
            self._clear_preview(f"Couldn’t verify the selected version. {error}")
            return
        if latest != self._latest or source != target:
            self._latest = None
            self._clear_preview("This worksheet changed. Reopen History to review it.")
            return
        self.restore_revision = target
        self.accept()
