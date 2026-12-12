"""One retry and draft-recovery path for all worksheet forms."""

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QDialog, QMessageBox, QWidget

from ..models import Revision, Sheet
from .dialogs import EntryDialog
from .drafts import Draft, DraftStore
from .monthly import NoteDialog, PaymentDialog

if TYPE_CHECKING:
    from .main_window import MainWindow


def pending_draft(
    parent: QWidget, store: DraftStore, sheet: Sheet, revision: Revision
) -> tuple[bool, Draft | None]:
    """Never silently apply an old row index to a newer worksheet."""
    try:
        draft = store.read(sheet)
        if draft is None or draft.matches(revision):
            return True, draft
        message = "The worksheet changed. Copy the draft details before continuing."
        details = draft.as_text()
    except OSError as error:
        message = "This draft could not be opened."
        details = str(error)

    warning = QMessageBox(parent)
    warning.setWindowTitle("Unfinished edit")
    warning.setText(message)
    warning.setDetailedText(details)
    warning.setInformativeText(
        "Keep a separate copy of the draft and continue editing?"
    )
    warning.setStandardButtons(
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel
    )
    warning.setDefaultButton(QMessageBox.StandardButton.Cancel)
    if warning.exec() != QMessageBox.StandardButton.Yes:
        return False, None
    try:
        copy = store.keep_copy(sheet)
    except OSError as error:
        QMessageBox.warning(parent, "Couldn’t keep draft", str(error))
        return False, None
    QMessageBox.information(
        parent, "Draft retained", f"The original draft is at\n{copy}"
    )
    return True, None


def open_editor(
    window: MainWindow, kind: str | None = None, index: int | None = None
) -> None:
    """Opening a month with no requested form only offers a recovered draft."""
    sheet = window.sheet
    version = window.revision
    if sheet is None or version is None:
        return
    ready, draft = pending_draft(window, window.drafts, sheet, version)
    if not ready:
        return
    if draft:
        answer = QMessageBox.question(
            window,
            "Unfinished edit",
            f"Resume the unsaved {draft.kind} for this worksheet?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        kind, index = draft.kind, draft.index
    if kind is None:
        return

    if kind == "note":
        dialog = NoteDialog(window, version.note)
    elif kind == "payment":
        payment = version.payments[index] if index is not None else None
        dialog = PaymentDialog(window, payment)
    else:
        entry = version.entries[index] if index is not None else None
        dialog = EntryDialog(window, entry)
    window.drafts.watch(
        dialog, sheet, version.number, kind, index, draft, saved_at=version.saved_at
    )

    try:
        while dialog.exec() == QDialog.DialogCode.Accepted:
            if isinstance(dialog, NoteDialog):
                note = dialog.text.toPlainText().strip()
                action = "Note edited" if version.note else "Note added"
                saved = window.save_revision(
                    action if note else "Note removed", note=note
                )
            elif isinstance(dialog, PaymentDialog):
                payments = list(version.payments)
                if index is None:
                    payments.append(dialog.payment)
                    action = "Payment added"
                elif dialog.payment is None:
                    del payments[index]
                    action = "Payment removed"
                else:
                    payments[index] = dialog.payment
                    action = "Payment edited"
                saved = window.save_revision(action, payments=tuple(payments))
            else:
                entries = list(version.entries)
                if index is None:
                    entries.append(dialog.entry)
                    action = "Entry added"
                    selected = len(entries) - 1
                else:
                    entries[index] = dialog.entry
                    action = "Entry edited"
                    selected = index
                saved = window.save_revision(
                    action, entries=tuple(entries), selected_row=selected
                )
            if saved:
                try:
                    window.drafts.discard(sheet)
                except OSError as error:
                    QMessageBox.warning(
                        window, "Saved, but couldn’t remove the old draft", str(error)
                    )
                break
            if window.revision is not version:
                # The saved worksheet changed underneath us. Keep the draft for review.
                dialog.draft_guard.preserve_on_conflict()
                break
    finally:
        dialog.deleteLater()
