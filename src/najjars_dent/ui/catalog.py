from datetime import date

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..models import MONTH_NAMES, Doctor, Sheet
from .common import USER_ROLE, button, label
from .doctor_list import DoctorList

PAYMENT_MARKS = {
    "unpaid": ("Not paid yet", "#e34444"),
    "partial": ("Partially paid", "#eab308"),
    "paid": ("Fully paid", "#20a56a"),
}


def color_dot(color: str) -> QIcon:
    pixmap = QPixmap(32, 32)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(3, 3, 10, 10)
    return QIcon(pixmap)


def catalog_layout(page: QWidget, maximum_width: int) -> QVBoxLayout:
    outer = QHBoxLayout(page)
    outer.setContentsMargins(26, 28, 26, 24)
    panel = QWidget()
    panel.setMaximumWidth(maximum_width)
    outer.addStretch(1)
    outer.addWidget(panel, 50)
    outer.addStretch(1)
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(16)
    return layout


class DoctorsPage(QWidget):
    MAX_VISIBLE_ROWS = 6

    def __init__(self):
        super().__init__()
        layout = catalog_layout(self, 820)
        self.archived = False

        heading = QHBoxLayout()
        self.title = label("Doctors", "pageTitle")
        self.toggle_archive_button = button("Archived doctors")
        self.add_button = button("+ Add doctor", "primary")
        heading.addWidget(self.title, 1)
        heading.addWidget(self.toggle_archive_button, alignment=Qt.AlignVCenter)
        heading.addWidget(self.add_button, alignment=Qt.AlignVCenter)
        layout.addLayout(heading)

        card = QFrame()
        card.setObjectName("card")
        card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        content = QVBoxLayout(card)
        content.setContentsMargins(1, 1, 1, 1)
        content.setSpacing(0)
        self.archive_banner = label(
            "Restore a doctor to open their worksheets. Permanent deletion can’t be undone.",
            "archiveBanner",
        )
        self.archive_banner.setWordWrap(True)
        self.archive_banner.hide()
        content.addWidget(self.archive_banner)
        self.list_panel = QWidget()
        list_layout = QVBoxLayout(self.list_panel)
        list_layout.setContentsMargins(10, 7, 10, 7)
        self.doctors = DoctorList()
        self.doctors.currentItemChanged.connect(self._update_actions)
        list_layout.addWidget(self.doctors)
        content.addWidget(self.list_panel)
        self.empty_message = label(name="emptyMessage")
        self.empty_message.setWordWrap(True)
        content.addWidget(self.empty_message)

        self.actions = QFrame()
        self.actions.setObjectName("cardFooter")
        self.actions.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        actions = QHBoxLayout(self.actions)
        actions.setContentsMargins(12, 9, 12, 9)
        self.archive_button = button("Archive doctor", "quietDanger")
        self.delete_button = button("Delete permanently", "quietDanger")
        self.restore_button = button("Restore doctor", "primary")
        self.open_button = button("Open doctor →", "primary")
        actions.addWidget(self.archive_button)
        actions.addWidget(self.delete_button)
        actions.addStretch()
        actions.addWidget(self.open_button)
        actions.addWidget(self.restore_button)
        content.addWidget(self.actions)
        layout.addWidget(card)
        layout.addStretch(1)
        self._update_actions()

    @property
    def selected_doctor(self) -> Doctor | None:
        item = self.doctors.currentItem()
        return item.data(USER_ROLE) if item else None

    def show_doctors(
        self, doctors: list[Doctor], selected_id: int | None, archived: bool = False
    ) -> None:
        self.archived = archived
        self.title.setText("Archived doctors" if archived else "Doctors")
        self.doctors.setAccessibleName(self.title.text())
        self.archive_banner.setVisible(archived)
        self.toggle_archive_button.setText(
            "← Doctors" if archived else "Archived doctors"
        )
        self.add_button.setVisible(not archived)
        self.archive_button.setVisible(not archived)
        self.delete_button.setVisible(archived)
        self.open_button.setVisible(not archived)
        self.restore_button.setVisible(archived)
        self.empty_message.setText(
            "There are no archived doctors."
            if archived
            else "Add a doctor to start a worksheet."
        )
        self.doctors.clear()
        selected_row = 0
        for row, doctor in enumerate(doctors):
            item = QListWidgetItem(doctor.name)
            item.setData(USER_ROLE, doctor)
            item.setSizeHint(QSize(0, self.doctors.ROW_HEIGHT))
            item.setToolTip(doctor.name)
            self.doctors.addItem(item)
            if doctor.id == selected_id:
                selected_row = row
        self.doctors.setCurrentRow(selected_row if doctors else -1)
        self.doctors.setFixedHeight(
            min(len(doctors), self.MAX_VISIBLE_ROWS) * self.doctors.ROW_HEIGHT
        )
        self.list_panel.setVisible(bool(doctors))
        self.actions.setVisible(bool(doctors))
        self.empty_message.setVisible(not doctors)
        self._update_actions()

    def _update_actions(self) -> None:
        selected = self.selected_doctor is not None
        self.open_button.setEnabled(selected and not self.archived)
        self.archive_button.setEnabled(selected and not self.archived)
        self.delete_button.setEnabled(selected and self.archived)
        self.restore_button.setEnabled(selected and self.archived)


class MonthTile(QPushButton):
    """Keep opening a worksheet and choosing its color separate."""

    status_requested = Signal(object)

    def __init__(self, month: int):
        english, hebrew = MONTH_NAMES[month - 1]
        super().__init__(f"{month}. {english} / {hebrew}")
        self.setObjectName("monthTile")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        controls = QHBoxLayout(self)
        controls.setContentsMargins(7, 0, 11, 7)
        controls.setSpacing(3)

        self.picker = button("", "monthColor")
        self.picker.setToolTip("Choose or clear the payment color for this month")
        menu = QMenu(self.picker)
        self.choices = {}
        for key, (title, color) in PAYMENT_MARKS.items():
            action = menu.addAction(color_dot(color), title)
            action.setData(key)
            self.choices[key] = action
        menu.addSeparator()
        self.clear_color = menu.addAction("Clear color")
        menu.triggered.connect(lambda action: self.status_requested.emit(action.data()))
        self.picker.setMenu(menu)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda point: menu.popup(self.mapToGlobal(point))
        )
        controls.addWidget(self.picker, alignment=Qt.AlignBottom)
        controls.addStretch()
        self.saved_mark = label("✓", "savedMark")
        self.saved_mark.setToolTip("Saved worksheet")
        self.saved_mark.setAccessibleName("Saved worksheet")
        controls.addWidget(self.saved_mark, alignment=Qt.AlignBottom)

    def show_status(self, saved: bool, status: str) -> None:
        if self.property("saved") == saved and self.property("status") == status:
            return
        choice = self.choices.get(status)
        title = choice.text() if choice else ""
        self.picker.setText(title)
        self.picker.setProperty("unmarked", not status)
        self.picker.setIcon(choice.icon() if choice else QIcon())
        self.picker.setAccessibleName(
            f"{self.text()} payment color, {title or 'No color'}"
        )
        self.clear_color.setEnabled(bool(status))
        self.saved_mark.setVisible(saved)
        description = "Saved worksheet" if saved else "New worksheet"
        self.setAccessibleName(f"{self.text()}, {description}, {title or 'No color'}")
        self.setToolTip(description)
        self.setProperty("saved", saved)
        self.setProperty("status", status)
        for control in (self, self.picker):
            control.style().unpolish(control)
            control.style().polish(control)
            control.update()


class MonthsPage(QWidget):
    month_selected = Signal(str)
    status_requested = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.saved_periods: set[str] = set()
        self.statuses: dict[str, str] = {}
        layout = catalog_layout(self, 960)

        heading = QHBoxLayout()
        heading.setSpacing(12)
        self.back_button = button("← Doctors", "worksheetAction")
        heading.addWidget(self.back_button, alignment=Qt.AlignVCenter)
        self.title = label(name="pageTitle")
        self.title.setWordWrap(True)
        heading.addWidget(self.title, 1)
        layout.addLayout(heading)

        card = QFrame()
        card.setObjectName("card")
        card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        content = QVBoxLayout(card)
        content.setContentsMargins(20, 18, 20, 20)
        content.setSpacing(16)
        heading = QHBoxLayout()
        heading.addWidget(label("Monthly worksheets", "sectionTitle"))
        heading.addSpacing(10)
        heading.addWidget(label("✓  Saved worksheet", "muted"), 1)
        year_label = label("Year", "fieldLabel")
        self.previous_year = button("‹", "yearStep")
        self.previous_year.setAccessibleName("Previous year")
        self.previous_year.setToolTip("Previous year")
        self.next_year = button("›", "yearStep")
        self.next_year.setAccessibleName("Next year")
        self.next_year.setToolTip("Next year")
        self.year = QSpinBox()
        self.year.setRange(1, 9999)
        self.year.setValue(date.today().year)
        self.year.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.year.setFixedWidth(72)
        self.year.setAlignment(Qt.AlignCenter)
        year_label.setBuddy(self.year)
        heading.addWidget(year_label)
        heading.addWidget(self.previous_year)
        heading.addWidget(self.year)
        heading.addWidget(self.next_year)
        content.addLayout(heading)

        grid = QGridLayout()
        grid.setSpacing(10)
        self.month_buttons = []
        for month in range(1, 13):
            tile = MonthTile(month)
            tile.clicked.connect(
                lambda checked=False, month=month: self._select_month(month)
            )
            tile.status_requested.connect(
                lambda status, month=month: self.status_requested.emit(
                    self._period(month), status
                )
            )
            self.month_buttons.append(tile)
            row, column = divmod(month - 1, 4)
            grid.addWidget(tile, row, column)
        content.addLayout(grid)
        layout.addWidget(card)
        layout.addStretch(1)
        self.year.valueChanged.connect(self._show_year)
        self.previous_year.clicked.connect(lambda: self.year.stepDown())
        self.next_year.clicked.connect(lambda: self.year.stepUp())
        self._show_year()

    def show_doctor(
        self, doctor: Doctor, sheets: list[Sheet], year: int, statuses: dict[str, str]
    ) -> None:
        self.title.setText(doctor.name)
        self.saved_periods = {sheet.period for sheet in sheets}
        self.statuses = statuses
        self.year.setValue(year)
        self._show_year()

    def _show_year(self) -> None:
        self.previous_year.setEnabled(self.year.value() > self.year.minimum())
        self.next_year.setEnabled(self.year.value() < self.year.maximum())
        for month, tile in enumerate(self.month_buttons, 1):
            period = self._period(month)
            tile.show_status(
                period in self.saved_periods, self.statuses.get(period, "")
            )

    def _period(self, month: int) -> str:
        return f"{self.year.value():04d}-{month:02d}"

    def _select_month(self, month: int) -> None:
        self.month_selected.emit(self._period(month))
