from PySide6.QtCore import (
    QEasingCurve,
    QPersistentModelIndex,
    QPointF,
    QRectF,
    Qt,
    QVariantAnimation,
)
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPalette, QPen
from PySide6.QtWidgets import QListWidget, QStyle, QStyledItemDelegate


class DoctorList(QListWidget):
    ROW_HEIGHT = 54

    def __init__(self):
        super().__init__()
        self.setObjectName("doctors")
        self.setAccessibleName("Doctors")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setItemDelegate(DoctorRow(self))

        self.selected = QPersistentModelIndex()
        self.previous = QPersistentModelIndex()
        self.selected_start = 1.0
        self.previous_start = 0.0
        self.progress = 1.0
        self.transition = QVariantAnimation(self)
        self.transition.setStartValue(0.0)
        self.transition.setEndValue(1.0)
        self.transition.setDuration(150)
        self.transition.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.transition.valueChanged.connect(self._advance)
        self.selectionModel().currentChanged.connect(self._change_selection)

    def _change_selection(self, current, previous) -> None:
        self.selected_start = self.highlight(current)
        self.previous_start = self.highlight(previous)
        self.selected = QPersistentModelIndex(current)
        self.previous = QPersistentModelIndex(previous)
        self.transition.stop()
        if current.isValid() and previous.isValid():
            self._advance(0.0)
            self.transition.start()
        else:
            self._advance(1.0)

    def _advance(self, progress: float) -> None:
        self.progress = progress
        self.viewport().update()

    def highlight(self, index) -> float:
        if index.isValid():
            if self.selected == index:
                return self.selected_start + (1 - self.selected_start) * self.progress
            if self.previous == index:
                return self.previous_start * (1 - self.progress)
        return 0.0


class DoctorRow(QStyledItemDelegate):
    def paint(self, painter, option, index) -> None:
        view = self.parent()
        palette = option.palette
        role = QPalette.ColorRole
        row = QRectF(option.rect).adjusted(2, 3, -2, -3)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        strength = view.highlight(index)

        painter.save()
        painter.setClipRect(option.rect)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(
            palette.color(role.AlternateBase) if hovered else palette.color(role.Base)
        )
        painter.setPen(QPen(palette.color(role.Mid), 1))
        painter.drawRoundedRect(row, 9, 9)
        if strength:
            painter.setOpacity(strength)
            painter.setBrush(palette.color(role.Highlight))
            painter.setPen(QPen(palette.color(role.Accent), 1))
            painter.drawRoundedRect(row, 9, 9)
            painter.setOpacity(1)

        avatar = QRectF(row.left() + 10, row.center().y() - 15, 30, 30)
        painter.setPen(Qt.NoPen)
        painter.setBrush(
            palette.color(role.Highlight) if not selected else palette.color(role.Base)
        )
        painter.drawEllipse(avatar)
        font = QFont(option.font)
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(palette.color(role.HighlightedText))
        name = index.data(Qt.DisplayRole) or ""
        painter.drawText(avatar, Qt.AlignCenter, self._initials(name))

        font = QFont(option.font)
        font.setBold(selected)
        painter.setFont(font)
        painter.setPen(palette.color(role.HighlightedText if selected else role.Text))
        name_area = row.adjusted(50, 0, -38, 0)
        text = QFontMetrics(font).elidedText(
            name, Qt.ElideRight, max(0, int(name_area.width()))
        )
        painter.drawText(
            name_area, Qt.AlignLeft | Qt.AlignVCenter | Qt.AlignAbsolute, text
        )

        marker = QPointF(row.right() - 18, row.center().y())
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(palette.color(role.Accent if selected else role.Mid), 1.3))
        painter.drawEllipse(marker, 6, 6)
        if strength:
            painter.setOpacity(strength)
            painter.setBrush(palette.color(role.Accent))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(marker, 3, 3)
        painter.restore()

    @staticmethod
    def _initials(name: str) -> str:
        words = name.split()
        if len(words) > 1 and words[0].casefold() in {"dr", "dr.", "ד״ר", 'ד"ר'}:
            words = words[1:]
        return "".join(word[0].upper() for word in words[:2])
