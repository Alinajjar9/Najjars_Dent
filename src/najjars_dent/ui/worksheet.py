from PySide6.QtCore import QItemSelectionModel, QPointF, Qt
from PySide6.QtGui import QFont, QFontMetrics, QTextLayout, QTextOption
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..models import DEFAULT_COLUMNS, Entry, Revision, format_price, month_label
from .common import button, label, revision_summary
from .monthly import MonthlyDetails

NUMERIC_WIDTHS = {"teeth": 114, "price": 104, "date": 112, "exit_date": 112}


class WorksheetCells(QStyledItemDelegate):
    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        if DEFAULT_COLUMNS[index.column()].key in NUMERIC_WIDTHS:
            option.direction = Qt.LeftToRight

    def _layout(self, index, width: int):
        text = index.data().replace("\n", "\u2028")
        layout = QTextLayout(text, self.parent().font())
        wrap = QTextOption()
        wrap.setAlignment(
            Qt.AlignCenter
            if DEFAULT_COLUMNS[index.column()].key in NUMERIC_WIDTHS
            else Qt.AlignRight | Qt.AlignAbsolute
        )
        wrap.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(wrap)
        layout.beginLayout()
        height = 0
        while (line := layout.createLine()).isValid():
            line.setLineWidth(max(1, width - 28))
            line.setPosition(QPointF(0, height))
            height += line.height()
        layout.endLayout()
        return layout, height

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        if index.data():
            _, height = self._layout(index, self.parent().columnWidth(index.column()))
            size.setHeight(max(size.height(), round(height) + 16))
        return size

    def paint(self, painter, option, index) -> None:
        # Qt's standard cell renderer clips long words, even with word wrap on.
        text = index.data()
        if not text or (
            "\n" not in text
            and option.fontMetrics.horizontalAdvance(text) <= option.rect.width() - 28
        ):
            super().paint(painter, option, index)
            return
        background = QStyleOptionViewItem(option)
        self.initStyleOption(background, index)
        background.text = ""
        table = self.parent()
        table.style().drawControl(
            QStyle.ControlElement.CE_ItemViewItem, background, painter, table
        )
        layout, height = self._layout(index, option.rect.width())
        painter.save()
        painter.setClipRect(option.rect)
        selected = option.state & QStyle.StateFlag.State_Selected
        painter.setPen(
            option.palette.highlightedText().color()
            if selected
            else option.palette.text().color()
        )
        layout.draw(
            painter,
            QPointF(
                option.rect.x() + 14,
                option.rect.y() + (option.rect.height() - height) / 2,
            ),
        )
        painter.restore()


class EntriesTable(QTableWidget):
    def __init__(self, scale: int = 100):
        super().__init__(0, len(DEFAULT_COLUMNS))
        self.entries: tuple[Entry, ...] = ()
        self.largest_price = 0
        self.scale = 0
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.verticalHeader().hide()
        self.setAccessibleName("Worksheet entries")
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.setShowGrid(True)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setItemDelegate(WorksheetCells(self))

        header = self.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setMinimumSectionSize(0)
        self.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.setHorizontalHeaderLabels(
            [f"{column.hebrew}\n{column.english}" for column in DEFAULT_COLUMNS]
        )
        self.set_scale(scale)

    def set_scale(self, scale: int) -> None:
        if self.scale == scale:
            return
        self.scale = scale
        pixels = round(12 * scale / 100)
        self.setStyleSheet(f"QTableWidget {{ font-size: {pixels}px; }}")
        header = self.horizontalHeader()
        header.setStyleSheet(f"QHeaderView::section {{ font-size: {pixels}px; }}")
        header.setFixedHeight(round(24 + 34 * scale / 100))
        self.verticalHeader().setMinimumSectionSize(round(18 + 24 * scale / 100))
        self._size_columns()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._size_columns()

    def _size_columns(self) -> None:
        font = QFont(self.font())
        font.setPixelSize(round(12 * self.scale / 100))
        amount_width = (
            QFontMetrics(font).horizontalAdvance(format_price(self.largest_price)) + 30
        )
        font.setBold(True)
        metrics = QFontMetrics(font)
        widths = []
        flexible = []
        width_scale = (self.scale / 100) ** 0.5
        for index, column in enumerate(DEFAULT_COLUMNS):
            base = NUMERIC_WIDTHS.get(column.key, 150)
            caption_width = (
                max(map(metrics.horizontalAdvance, column.labels), default=0) + 20
            )
            widths.append(max(round(base * width_scale), caption_width))
            if column.key == "price":
                widths[index] = max(widths[index], amount_width)
            if column.key not in NUMERIC_WIDTHS:
                flexible.append(index)
        if flexible:
            extra, remainder = divmod(
                max(0, self.viewport().width() - sum(widths)), len(flexible)
            )
            for position, index in enumerate(flexible):
                widths[index] += extra + (position < remainder)
        for index, width in enumerate(widths):
            self.setColumnWidth(index, width)

    def show_entries(self, entries: tuple[Entry, ...]) -> None:
        if self.entries == entries:
            return
        largest_price = max((entry.price or 0 for entry in entries), default=0)
        if self.largest_price != largest_price:
            self.largest_price = largest_price
            self._size_columns()
        self.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            if row < len(self.entries) and self.entries[row] == entry:
                continue
            for column, value in enumerate(entry.cells()):
                cell = QTableWidgetItem(value)
                alignment = (
                    Qt.AlignCenter
                    if DEFAULT_COLUMNS[column].key in NUMERIC_WIDTHS
                    else Qt.AlignRight | Qt.AlignAbsolute
                )
                cell.setTextAlignment(alignment | Qt.AlignVCenter)
                self.setItem(row, column, cell)
        self.entries = entries


class WorksheetView(QWidget):
    def __init__(self, scale: int):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 18, 26, 24)
        layout.setSpacing(14)
        layout.addLayout(self._heading())
        layout.addWidget(self._entry_card(scale), 1)

    def _heading(self) -> QHBoxLayout:
        heading = QHBoxLayout()
        heading.setSpacing(12)
        self.back_button = button("← Months", "worksheetAction")
        self.back_button.setToolTip("Back to year and month")
        heading.addWidget(self.back_button, alignment=Qt.AlignVCenter)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.title = label(name="worksheetTitle")
        self.title.setWordWrap(True)
        self.doctor = label(name="worksheetDoctor")
        self.doctor.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        self.doctor.setWordWrap(True)
        titles.addWidget(self.title)
        titles.addWidget(self.doctor)
        heading.addLayout(titles, 1)

        self.note_button = button("Add note", "worksheetAction")
        self.payment_button = button("Add payment", "worksheetAction")
        heading.addWidget(self.note_button, alignment=Qt.AlignVCenter)
        heading.addWidget(self.payment_button, alignment=Qt.AlignVCenter)
        self.history_button = button("History", "worksheetAction")
        self.export_button = button("Save PDF", "worksheetAction")
        heading.addWidget(self.history_button, alignment=Qt.AlignVCenter)
        heading.addWidget(self.export_button, alignment=Qt.AlignVCenter)
        return heading

    def _entry_card(self, scale: int) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(1, 1, 1, 1)
        card_layout.setSpacing(0)

        toolbar = QFrame()
        toolbar.setObjectName("sheetTools")
        tools = QHBoxLayout(toolbar)
        tools.setContentsMargins(14, 10, 12, 10)
        tools.setSpacing(8)
        self.edit_button = button("Edit")
        self.remove_button = button("Remove", "quietDanger")
        self.add_entry_button = button("+ Add entry", "primary")
        tools.addWidget(label("Worksheet", "sectionTitle"), 1)
        tools.addWidget(self.edit_button)
        tools.addWidget(self.remove_button)
        tools.addWidget(self.add_entry_button)
        card_layout.addWidget(toolbar)

        self.table = EntriesTable(scale)
        self.table.itemSelectionChanged.connect(self._update_entry_actions)
        card_layout.addWidget(self.table, 1)
        self.details = MonthlyDetails(editable=True)
        card_layout.addWidget(self.details)
        card_layout.addWidget(self._footer())
        self._update_entry_actions()
        return card

    def _footer(self) -> QFrame:
        footer = QFrame()
        footer.setObjectName("worksheetFooter")
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(14, 9, 14, 9)
        layout.setSpacing(12)

        self.saved_status = label(name="savedStatus")
        self.saved_status.setWordWrap(True)
        divider = QFrame()
        divider.setObjectName("footerRule")
        divider.setFixedSize(1, 14)
        self.summary = label(name="worksheetSummary")
        self.summary.setWordWrap(True)
        layout.addWidget(self.saved_status, 1)
        layout.addWidget(divider, alignment=Qt.AlignVCenter)
        layout.addWidget(self.summary, 3)
        return footer

    def show_sheet(self, doctor_name: str, period: str) -> None:
        self.table.clearSelection()
        self.table.scrollToTop()
        self.title.setText(month_label(period))
        self.doctor.setText(doctor_name)

    def show_revision(
        self, revision: Revision, selected_row: int | None = None
    ) -> None:
        self.table.show_entries(revision.entries)
        self.note_button.setText("Edit note" if revision.note else "Add note")
        self.details.show_revision(revision)
        self.summary.setText(revision_summary(revision))
        saved = revision.local_time().strftime("%d %b %Y, %H:%M")
        self.saved_status.setText(f"Saved locally  ·  {saved}")
        if selected_row is not None and 0 <= selected_row < len(revision.entries):
            flags = QItemSelectionModel.SelectionFlag
            self.table.setCurrentCell(
                selected_row, 0, flags.ClearAndSelect | flags.Rows
            )
            self.table.scrollToItem(self.table.item(selected_row, 0))
        self._update_entry_actions()

    def selected_row(self) -> int | None:
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def _update_entry_actions(self) -> None:
        selected = self.selected_row() is not None
        self.edit_button.setEnabled(selected)
        self.remove_button.setEnabled(selected)
