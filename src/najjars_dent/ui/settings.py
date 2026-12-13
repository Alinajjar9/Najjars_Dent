from pathlib import Path

from PySide6.QtCore import QEvent, QLocale, QPointF, QRectF, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QMessageBox,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .. import APP_VERSION
from ..models import format_vat_rate
from ..preferences import MAX_SCALE, MIN_SCALE, Preferences
from .common import button, label
from .dialogs import dialog_buttons
from .theme import apply_theme


class Switch(QCheckBox):
    """Use a regular check box for keyboard navigation and accessibility."""

    def __init__(self, name: str, checked: bool):
        super().__init__()
        self.setAccessibleName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(52, 32)
        self.setChecked(checked)

    def hitButton(self, position) -> bool:
        return self.rect().contains(position)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        role = QPalette.ColorRole
        accent = self.palette().color(role.Accent)
        # Leave room for a full focus ring, including on fractional display scales.
        track = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        radius = track.height() / 2
        if self.hasFocus() and self.window().testAttribute(Qt.WA_KeyboardFocusChange):
            painter.setPen(QPen(accent, 1.5))
            painter.drawRoundedRect(
                track.adjusted(-3, -3, 3, 3), radius + 3, radius + 3
            )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent if self.isChecked() else self.palette().color(role.Mid))
        painter.drawRoundedRect(track, radius, radius)
        painter.setBrush(self.palette().color(role.Base))
        x = track.right() - radius if self.isChecked() else track.left() + radius
        painter.drawEllipse(QPointF(x, track.center().y()), radius - 3, radius - 3)


class SettingsDialog(QDialog):
    def __init__(self, parent: QWidget, preferences: Preferences, database_path: Path):
        super().__init__(parent)
        self.preferences = preferences
        self.database_path = database_path
        self.setWindowTitle("Settings")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(16)
        layout.addWidget(label("Settings", "dialogTitle"))
        card = QFrame()
        card.setObjectName("card")
        layout.addWidget(card)
        grid = QGridLayout(card)
        grid.setContentsMargins(18, 14, 18, 14)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(1, 1)

        self.theme = Switch("Dark mode", preferences.theme == "dark")
        self.theme.toggled.connect(self._switch_theme)
        grid.addWidget(label("Dark mode", "fieldLabel"), 0, 0, 1, 2, Qt.AlignVCenter)
        grid.addWidget(self.theme, 0, 2, Qt.AlignRight | Qt.AlignVCenter)

        self.print_language = QComboBox()
        self.print_language.setAccessibleName("PDF language")
        self.print_language.addItem("English and Hebrew", "both")
        self.print_language.addItem("English", "english")
        self.print_language.addItem("Hebrew", "hebrew")
        self.print_language.setCurrentIndex(
            self.print_language.findData(preferences.print_language)
        )
        grid.addWidget(label("PDF language", "fieldLabel"), 2, 0)
        grid.addWidget(self.print_language, 2, 1, 1, 2)

        self.black_and_white = Switch(
            "Black-and-white PDFs", preferences.black_and_white
        )
        grid.addWidget(
            label("Black-and-white PDFs", "fieldLabel"), 3, 0, 1, 2, Qt.AlignVCenter
        )
        grid.addWidget(self.black_and_white, 3, 2, Qt.AlignRight | Qt.AlignVCenter)

        grid.addWidget(label("Worksheet text size", "sectionTitle"), 4, 0, 1, 2)
        grid.addWidget(label("0.5× to 2×", "muted"), 4, 2, Qt.AlignRight)
        screen = ScaleControl(preferences.screen_scale, "On-screen text size")
        printed = ScaleControl(preferences.print_scale, "PDF text size")
        self.screen_scale = screen.slider
        self.print_scale = printed.slider
        grid.addWidget(label("On screen", "fieldLabel"), 5, 0)
        grid.addWidget(screen, 5, 1, 1, 2)
        grid.addWidget(label("In PDFs", "fieldLabel"), 6, 0)
        grid.addWidget(printed, 6, 1, 1, 2)

        self.vat_rate = QDoubleSpinBox()
        self.vat_rate.setRange(0.01, 100)
        self.vat_rate.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.vat_rate.setSuffix("%")
        self.vat_rate.setValue(preferences.vat_rate / 100)
        self.vat_rate.setAccessibleName("VAT rate for all worksheets")
        self.vat_rate.setEnabled(False)
        self.edit_rate = button("Edit rate")
        self.edit_rate.setAutoDefault(False)
        self.edit_rate.clicked.connect(self._toggle_rate_edit)
        grid.addWidget(label("VAT for all sheets", "fieldLabel"), 8, 0)
        grid.addWidget(self.vat_rate, 8, 1)
        grid.addWidget(self.edit_rate, 8, 2)

        grid.addLayout(self._database_controls(), 10, 0, 1, 3)
        for row in (1, 7, 9):
            divider = QFrame()
            divider.setObjectName("sectionRule")
            divider.setFixedHeight(1)
            grid.addWidget(divider, row, 0, 1, 3)
        footer = QHBoxLayout()
        self.version_label = label(f"Najjar Dent v{APP_VERSION}", "muted")
        self.version_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        footer.addWidget(self.version_label, 1)
        footer.addWidget(dialog_buttons(self, "Save settings"))
        layout.addLayout(footer)

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        # Fractional Wayland scaling can leave a one-pixel gap between the
        # backing store and the frame. Repaint once Qt has applied the change.
        if (
            event.type()
            in (
                QEvent.Type.WindowActivate,
                QEvent.Type.Resize,
                QEvent.Type.StyleChange,
                QEvent.Type.DevicePixelRatioChange,
            )
            and self.isVisible()
            and QApplication.platformName() == "wayland"
            and not self.devicePixelRatioF().is_integer()
        ):
            QTimer.singleShot(0, self, self.repaint)
        return handled

    def _database_controls(self) -> QHBoxLayout:
        controls = QHBoxLayout()
        controls.setSpacing(10)
        controls.addWidget(label("Database size", "fieldLabel"))
        self.database_size = label(name="muted")
        controls.addWidget(self.database_size, 1)
        self.check_size = button("Check size")
        self.check_size.setToolTip("Measure the database, including worksheet history")
        self.check_size.clicked.connect(self._check_size)
        self.backups_button = button("Backups…")
        for action in (self.check_size, self.backups_button):
            action.setAutoDefault(False)
            controls.addWidget(action)
        return controls

    def _switch_theme(self, dark: bool) -> None:
        theme = "dark" if dark else "light"
        try:
            self.preferences.set_theme(theme)
        except OSError as error:
            with QSignalBlocker(self.theme):
                self.theme.setChecked(not dark)
            QMessageBox.warning(self, "Couldn’t save theme", str(error))
            return
        apply_theme(theme)

    def _toggle_rate_edit(self) -> None:
        editing = not self.vat_rate.isEnabled()
        self.vat_rate.setEnabled(editing)
        self.edit_rate.setText("Reset" if editing else "Edit rate")
        if editing:
            self.vat_rate.setFocus()
            self.vat_rate.selectAll()
        else:
            self.vat_rate.setValue(self.preferences.vat_rate / 100)

    def _check_size(self) -> None:
        try:
            size = self.database_path.stat().st_size
        except OSError as error:
            QMessageBox.warning(self, "Couldn’t read database size", str(error))
            return
        self.database_size.setText(
            QLocale().formattedDataSize(
                size, 1, QLocale.DataSizeFormat.DataSizeSIFormat
            )
        )
        self.database_size.setToolTip(f"{size:,} bytes including history")

    def accept(self) -> None:
        rate = round(self.vat_rate.value() * 100)
        current = self.preferences.vat_rate
        change_rate = self.vat_rate.isEnabled() and rate != current
        if change_rate:
            answer = QMessageBox.question(
                self,
                "Change VAT rate?",
                f"Change VAT from {format_vat_rate(current)} to {format_vat_rate(rate)} "
                "for all worksheets, including previous months and future PDF exports?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            self.preferences.set_worksheet(
                self.screen_scale.value(),
                self.print_scale.value(),
                self.print_language.currentData(),
                self.black_and_white.isChecked(),
                vat_rate=rate if change_rate else None,
            )
        except OSError as error:
            QMessageBox.warning(self, "Couldn’t save settings", str(error))
            return
        super().accept()


class ScaleControl(QWidget):
    def __init__(self, value: int, name: str):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(MIN_SCALE, MAX_SCALE)
        self.slider.setSingleStep(5)
        self.slider.setPageStep(25)
        self.slider.setValue(value)
        self.slider.setAccessibleName(name)
        self.value_label = label()
        self.value_label.setFixedWidth(44)
        self.value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.slider.valueChanged.connect(self._show_value)
        self._show_value(value)
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.value_label)

    def _show_value(self, value: int) -> None:
        self.value_label.setText(f"{value / 100:g}×")
