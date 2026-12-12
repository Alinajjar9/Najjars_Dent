"""Keep a private, recoverable copy of the active worksheet editor."""

import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QFileDevice, QIODevice, QSaveFile, QTimer
from PySide6.QtWidgets import QDialog, QMessageBox, QPlainTextEdit

from ..models import DEFAULT_COLUMNS, Revision, Sheet

FIELDS = {
    "entry": {column.key: column.english for column in DEFAULT_COLUMNS},
    "payment": {"amount": "Amount", "method": "Payment type", "date": "Payment date"},
    "note": {"note": "Note"},
}


def _values(fields) -> dict[str, str]:
    return {
        key: field.toPlainText() if isinstance(field, QPlainTextEdit) else field.text()
        for key, field in fields.items()
    }


@dataclass(frozen=True)
class Draft:
    version: int
    kind: str
    index: int | None
    values: dict[str, str]
    saved_at: str = ""

    def __post_init__(self) -> None:
        if type(self.version) is not int or self.version < 1:
            raise ValueError("Invalid version")
        if self.index is not None and (
            self.kind == "note" or type(self.index) is not int or self.index < 0
        ):
            raise ValueError("Invalid row")
        if (
            not isinstance(self.values, dict)
            or self.values.keys() != FIELDS[self.kind].keys()
            or not all(isinstance(value, str) for value in self.values.values())
        ):
            raise ValueError("Invalid fields")

    def matches(self, revision: Revision) -> bool:
        if self.version != revision.number or self.saved_at != revision.saved_at:
            return False
        rows = revision.entries if self.kind == "entry" else revision.payments
        return self.index is None or self.index < len(rows)

    def as_text(self) -> str:
        row = f" {self.index + 1}" if self.index is not None else ""
        lines = [f"{self.kind.title()}{row}  ·  Worksheet version {self.version}"]
        for key, name in FIELDS[self.kind].items():
            lines.append(f"{name}  ·  {self.values[key]}")
        return "\n".join(lines)


class DraftStore:
    def __init__(self, database_path: Path):
        self.folder = database_path.parent / "drafts"

    def _path(self, sheet: Sheet) -> Path:
        path = self.folder / f"{sheet.id}.json"
        if self.folder.is_symlink() or path.is_symlink():
            raise OSError("The draft location is a symbolic link.")
        return path

    def read(self, sheet: Sheet) -> Draft | None:
        path = self._path(sheet)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.pop("sheet") != asdict(sheet):
                raise ValueError("Wrong worksheet")
            return Draft(**data)
        except FileNotFoundError:
            return None
        except (ValueError, KeyError, TypeError, RecursionError) as error:
            raise OSError(
                f"Couldn’t read this draft. The file is still at {path}."
            ) from error

    def keep_copy(self, sheet: Sheet) -> Path:
        path = self._path(sheet)
        return path.rename(self.folder / f"retained-{uuid4().hex}.json")

    def discard(self, sheet: Sheet) -> None:
        self._path(sheet).unlink(missing_ok=True)

    def _write(self, sheet: Sheet, draft: Draft) -> None:
        path = self._path(sheet)
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.folder.chmod(0o700)
        payload = json.dumps(
            {"sheet": asdict(sheet), **asdict(draft)}, ensure_ascii=False
        ).encode()
        file = QSaveFile(str(path))
        if not file.open(QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(file.errorString())
        owner = QFileDevice.Permission.ReadOwner | QFileDevice.Permission.WriteOwner
        if not file.setPermissions(owner) or file.write(payload) != len(payload):
            message = file.errorString()
            file.cancelWriting()
            raise OSError(message)
        if not file.commit():
            raise OSError(file.errorString())

    def watch(
        self,
        dialog,
        sheet: Sheet,
        version: int,
        kind: str,
        index: int | None,
        draft: Draft | None = None,
        *,
        saved_at: str = "",
    ) -> None:
        if draft and (draft.version, draft.kind, draft.index) != (version, kind, index):
            raise ValueError("This draft belongs to a different edit.")
        if kind == "entry":
            fields = dialog.fields
        elif kind == "note":
            fields = {"note": dialog.text}
        else:
            fields = {
                "amount": dialog.amount,
                "method": dialog.method,
                "date": dialog.date,
            }
        original = Draft(version, kind, index, _values(fields), saved_at)
        dialog.draft_guard = _DraftGuard(self, dialog, sheet, fields, original, draft)


class DraftDialog(QDialog):
    """Keep the editor and draft intact until the caller commits the database edit."""

    draft_guard = None

    def accept(self) -> None:
        if self.draft_guard:
            self.draft_guard.flush()
        super().accept()

    def reject(self) -> None:
        if not self.draft_guard or self.draft_guard.confirm_discard():
            super().reject()


class _DraftGuard:
    def __init__(
        self, store, dialog, sheet, fields, original: Draft, draft: Draft | None
    ):
        self.store = store
        self.dialog = dialog
        self.sheet = sheet
        self.fields = fields
        self.original = original
        self.saved = draft
        self.warned = False
        self.timer = QTimer(dialog)
        self.timer.setSingleShot(True)
        self.timer.setInterval(400)
        self.timer.timeout.connect(self.flush)
        for key, field in fields.items():
            if draft:
                if isinstance(field, QPlainTextEdit):
                    field.setPlainText(draft.values[key])
                else:
                    field.setText(draft.values[key])
            field.textChanged.connect(self._edited)

    def _edited(self) -> None:
        # Keep saving during continuous typing as well as short edits.
        if not self.timer.isActive():
            self.timer.start()

    def flush(self) -> None:
        self.timer.stop()
        values = _values(self.fields)
        if values == (self.saved or self.original).values:
            self.warned = False
            return
        draft = replace(self.original, values=values)
        try:
            self.store._write(self.sheet, draft)
        except OSError as error:
            if not self.warned:
                self.warned = True
                QMessageBox.warning(
                    self.dialog,
                    "Couldn’t save draft",
                    f"Your latest typing may not survive a crash. Save your changes before leaving.\n\n{error}",
                )
            return
        self.saved = draft
        self.warned = False

    def preserve_on_conflict(self) -> None:
        """Do not close over text that failed both the draft and worksheet save."""
        while self.warned:
            warning = QMessageBox(self.dialog)
            warning.setWindowTitle("Unsaved edit")
            warning.setText("The worksheet changed and the draft could not be saved.")
            warning.setInformativeText(
                "Use Show Details to copy your text. Free up disk space and retry, "
                "or discard the unsaved changes."
            )
            draft = replace(self.original, values=_values(self.fields))
            warning.setDetailedText(draft.as_text())
            warning.setStandardButtons(
                QMessageBox.StandardButton.Retry | QMessageBox.StandardButton.Discard
            )
            warning.setDefaultButton(QMessageBox.StandardButton.Retry)
            if warning.exec() == QMessageBox.StandardButton.Discard:
                return
            self.flush()

    def confirm_discard(self) -> bool:
        self.flush()
        if self.saved is None and _values(self.fields) == self.original.values:
            return True
        answer = QMessageBox.question(
            self.dialog,
            "Discard unsaved changes?",
            "Discard this draft? Choose Cancel to keep editing.",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Discard:
            return False
        try:
            self.store.discard(self.sheet)
        except OSError as error:
            QMessageBox.warning(self.dialog, "Couldn’t remove draft", str(error))
        return True
