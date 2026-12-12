from math import cos, pi, sin

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QPushButton


class SettingsButton(QPushButton):
    def __init__(self):
        super().__init__()
        self.setObjectName("settingsButton")
        self.setFixedSize(38, 38)
        self.setAccessibleName("Settings")
        self.setToolTip("Settings")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        points = []
        for tooth in range(8):
            for offset, radius in (
                (-0.5, 6.0),
                (-0.28, 6.0),
                (-0.20, 8.0),
                (0.20, 8.0),
                (0.28, 6.0),
            ):
                angle = (tooth + offset) * pi / 4
                points.append(QPointF(radius * cos(angle), radius * sin(angle)))
        outline = QPainterPath(points[0])
        for point in points[1:]:
            outline.lineTo(point)
        outline.closeSubpath()
        self.outline = outline

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(QRectF(self.rect()).center())
        pen = QPen(self.palette().color(QPalette.ColorRole.ButtonText), 1.45)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(self.outline)
        painter.drawEllipse(QPointF(), 2.35, 2.35)
