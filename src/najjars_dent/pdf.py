from pathlib import Path

from PySide6.QtCore import (
    QFileDevice,
    QIODevice,
    QMarginsF,
    QPointF,
    QRectF,
    QSaveFile,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QPageSize,
    QPainter,
    QPdfWriter,
    QTextLayout,
    QTextOption,
)

from . import ASSETS
from .models import (
    DEFAULT_COLUMNS,
    MONTH_NAMES,
    Column,
    Revision,
    format_date,
    format_price,
    format_vat_rate,
)

PRINT_COLUMNS = tuple(reversed(DEFAULT_COLUMNS))


def export_pdf(
    path: Path,
    doctor: str,
    period: str,
    revision: Revision,
    *,
    scale: int = 100,
    language: str = "both",
    black_and_white: bool = False,
) -> None:
    if path.suffix.lower() != ".pdf" or path.is_symlink():
        raise OSError("Choose a regular file ending in .pdf.")
    output = QSaveFile(str(path))
    output.setDirectWriteFallback(False)
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(output.errorString())
    try:
        owner = QFileDevice.Permission.ReadOwner | QFileDevice.Permission.WriteOwner
        if not output.setPermissions(owner):
            raise OSError(output.errorString())
        writer = QPdfWriter(output)
        if black_and_white:
            writer.setColorModel(QPdfWriter.ColorModel.Grayscale)
        writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        writer.setPageMargins(QMarginsF())
        writer.setResolution(72)
        writer.setCreator("Najjar Dent")
        painter = QPainter()
        report = WorksheetPdf(
            writer, painter, doctor, period, revision, scale, language
        )
        if not painter.begin(writer):
            raise OSError("Couldn’t open the PDF for writing.")
        try:
            report.draw()
        finally:
            if not painter.end():
                raise OSError("Couldn’t finish writing the PDF.")
    except Exception:
        output.cancelWriting()
        raise
    if not output.commit():
        raise OSError(output.errorString())


class WorksheetPdf:
    def __init__(
        self,
        writer,
        painter,
        doctor: str,
        period: str,
        revision: Revision,
        scale: int,
        language: str,
    ):
        self.writer = writer
        self.painter = painter
        self.doctor = doctor
        self.revision = revision
        self.scale = scale / 100
        self.language = language
        # Keep fine rules visible on paper even when a printer drops faint fills.
        mono = writer.colorModel() == QPdfWriter.ColorModel.Grayscale
        self.ink = QColor("#000000" if mono else "#153346")
        self.muted = QColor("#252525" if mono else "#49677a")
        self.rule = QColor("#838383" if mono else "#d5e4ec")
        self.pale = QColor("#e6e6e6" if mono else "#eef6fa")
        self.stripe = None if mono else QColor("#f7fafc")
        self.margin = 36
        self.width = writer.width() - 2 * self.margin
        self.right = self.margin + self.width
        self.bottom = writer.height() - 63
        self.page = 0
        self.logo = QImage(str(ASSETS / "wordmark.png")).scaledToWidth(
            480, Qt.SmoothTransformation
        )
        year, month = period.split("-")
        english, hebrew = MONTH_NAMES[int(month) - 1]
        self.month = self._caption_text(
            f"{english} {int(year)}", f"{hebrew} {int(year)}"
        )
        writer.setTitle(f"{doctor} - {self.month}")

    def _caption_text(self, english: str, hebrew: str) -> str:
        if self.language == "english":
            return english
        if self.language == "hebrew":
            return hebrew
        return f"{english} / {hebrew}"

    def _font(self, points: float, bold=False) -> QFont:
        font = self.painter.font()
        font.setPointSizeF(points)
        font.setBold(bold)
        return font

    def _caption(
        self,
        text: str,
        bounds: QRectF,
        size: float,
        alignment=Qt.AlignLeft,
        bold=False,
        color=None,
    ) -> None:
        self.painter.setFont(self._font(size, bold))
        self.painter.setPen(color if color is not None else self.ink)
        self.painter.drawText(
            bounds, alignment | Qt.AlignVCenter | Qt.AlignAbsolute, text
        )

    def _layout(
        self, text: str, width: float, size: float, alignment, bold=False
    ) -> tuple[QTextLayout, float]:
        # QTextLayout uses Unicode line separators inside a single text block.
        text = text.replace("\n", "\u2028")
        layout = QTextLayout(text, self._font(size, bold), self.writer)
        option = QTextOption()
        option.setAlignment(alignment | Qt.AlignAbsolute)
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        height = 0.0
        while (line := layout.createLine()).isValid():
            line.setLineWidth(width)
            line.setPosition(QPointF(0, height))
            height += line.height()
        layout.endLayout()
        return layout, height

    def _column_widths(self) -> tuple[float, ...]:
        """Reserve enough room to keep dates and typical prices on one line."""
        metrics = QFontMetricsF(self._font(9 * self.scale), self.writer)
        date = max(72, metrics.horizontalAdvance("31/12/2026") + 8)
        largest_price = max(
            (entry.price or 0 for entry in self.revision.entries), default=0
        )
        price = min(
            96, max(76, metrics.horizontalAdvance(format_price(largest_price)) + 10)
        )
        teeth = 68
        remaining = self.width - (2 * date + price + teeth)
        return date, date, price, teeth, remaining * 0.51, remaining * 0.49

    def _column_headings(self, column: Column, width: float):
        headings = []
        if self.language != "english":
            headings.append(
                (
                    *self._layout(
                        column.hebrew, width - 8, 10 * self.scale, Qt.AlignCenter, True
                    ),
                    self.ink,
                )
            )
        if self.language != "hebrew":
            headings.append(
                (
                    *self._layout(
                        column.english, width - 8, 8 * self.scale, Qt.AlignCenter
                    ),
                    self.muted,
                )
            )
        return headings

    def _start_page(self, *, table: bool = True) -> None:
        if self.page and not self.writer.newPage():
            raise OSError("Couldn’t add a page to the PDF.")
        self.page += 1
        p = self.painter
        if not self.logo.isNull():
            p.drawImage(
                QRectF(
                    self.margin, 28, 114, 114 * self.logo.height() / self.logo.width()
                ),
                self.logo,
            )
        p.setPen(self.rule)
        p.drawLine(QPointF(self.margin, 77), QPointF(self.right, 77))

        months = self.month.split(" / ")
        self._caption(months[0], QRectF(self.margin, 88, 225, 32), 23, bold=True)
        if len(months) == 2:
            self._caption(
                months[1], QRectF(self.margin, 121, 225, 16), 10, color=self.muted
            )
        self._caption(
            self._caption_text("Doctor", "שם הרופא"),
            QRectF(self.right - 290, 85, 290, 15),
            9,
            Qt.AlignRight,
            color=self.muted,
        )
        doctor, doctor_height = self._layout(
            self.doctor, 285, 9 * self.scale, Qt.AlignRight
        )
        p.setPen(self.ink)
        doctor.draw(p, QPointF(self.right - 285, 103))

        p.setPen(self.rule)
        p.drawLine(
            QPointF(self.margin, self.bottom + 21),
            QPointF(self.right, self.bottom + 21),
        )
        self._caption(
            self._caption_text(
                f"Version {self.revision.number}", f"גרסה {self.revision.number}"
            ),
            QRectF(self.margin, self.bottom + 26, 220, 15),
            8,
            color=self.muted,
        )
        self._caption(
            self._caption_text(f"Page {self.page}", f"עמוד {self.page}"),
            QRectF(self.right - 160, self.bottom + 26, 160, 15),
            8,
            Qt.AlignRight,
            color=self.muted,
        )
        self.y = self.page_top = max(
            148 if len(months) == 2 else 138, 115 + doctor_height
        )
        if table:
            self._table_header()

    def _table_header(self) -> None:
        p = self.painter
        top = self.y
        height = max(
            34 * self.scale,
            8
            + max(
                sum(line_height for _, line_height, _ in cell) for cell in self.headings
            ),
        )
        p.fillRect(QRectF(self.margin, top, self.width, height), self.pale)
        x = self.margin
        for column_width, titles in zip(self.widths, self.headings, strict=True):
            y = top + (height - sum(line_height for _, line_height, _ in titles)) / 2
            for text, line_height, color in titles:
                p.setPen(color)
                text.draw(p, QPointF(x + 4, y))
                y += line_height
            x += column_width
        self._column_dividers(top, height)
        self.y = self.table_top = top + height
        p.drawLine(QPointF(self.margin, self.y), QPointF(self.right, self.y))

    def _column_dividers(self, top: float, height: float) -> None:
        self.painter.setPen(self.rule)
        x = self.margin
        for width in self.widths[:-1]:
            x += width
            self.painter.drawLine(QPointF(x, top), QPointF(x, top + height))

    def _paint_row(self, height: float, shaded: bool, draw_cell) -> None:
        if shaded and self.stripe is not None:
            self.painter.fillRect(
                QRectF(self.margin, self.y + 0.5, self.width, height - 1), self.stripe
            )
        self.painter.setPen(self.ink)
        x = self.margin
        for index, width in enumerate(self.widths):
            draw_cell(index, x + 4)
            x += width
        self._column_dividers(self.y, height)
        self.y += height
        self.painter.drawLine(QPointF(self.margin, self.y), QPointF(self.right, self.y))

    def _draw_row(self, cells, shaded: bool, reserve: float) -> None:
        height = max(24 * self.scale, max(text_height for _, text_height in cells) + 10)
        capacity = self.bottom - self.table_top
        needed = height + reserve if height + reserve <= capacity else height
        if self.y + needed > self.bottom and self.y > self.table_top:
            self._start_page()
        if self.y + height <= self.bottom:

            def draw_cell(index: int, x: float) -> None:
                text, text_height = cells[index]
                text.draw(self.painter, QPointF(x, self.y + (height - text_height) / 2))

            self._paint_row(height, shaded, draw_cell)
        else:
            self._draw_tall_row(cells, shaded)

    def _draw_tall_row(self, cells, shaded: bool) -> None:
        """Split a row that exceeds a whole page at complete text lines."""
        positions = [0] * len(cells)
        while any(positions[i] < text.lineCount() for i, (text, _) in enumerate(cells)):
            parts = []
            for i, (text, _) in enumerate(cells):
                height = 0.0
                lines = []
                while positions[i] < text.lineCount():
                    line = text.lineAt(positions[i])
                    if height + line.height() > self.bottom - self.y - 10:
                        break
                    height += line.height()
                    lines.append(line)
                    positions[i] += 1
                parts.append((lines, height))
            row_height = max(height for _, height in parts) + 10
            if row_height <= 10:
                raise OSError(
                    "The worksheet text won’t fit on the PDF page at this scale."
                )

            def draw_cell(index: int, x: float) -> None:
                lines, _ = parts[index]
                if lines:
                    origin = QPointF(x, self.y + 5 - lines[0].y())
                    for line in lines:
                        line.draw(self.painter, origin)

            self._paint_row(row_height, shaded, draw_cell)
            if any(
                positions[i] < text.lineCount() for i, (text, _) in enumerate(cells)
            ):
                self._start_page()

    def _amounts(self):
        revision = self.revision
        rate = format_vat_rate(revision.vat_rate)
        hebrew_vat = f"מע״מ ({rate})" if self.language == "hebrew" else "מע״מ"
        yield self._caption_text("NET TOTAL", "סה״כ לפני מע״מ"), revision.total
        yield self._caption_text(f"VAT ({rate})", hebrew_vat), revision.vat_amount
        yield (
            self._caption_text("TOTAL WITH VAT", "סה״כ כולל מע״מ"),
            revision.total_with_vat,
        )
        paid = self._caption_text("Paid", "שולם")
        if self.language == "both":
            # Keep the date after the bilingual label, even for Hebrew methods.
            paid += "\u200e"
        for payment in revision.payments:
            yield (
                f"{paid}  ·  {format_date(payment.date)}  ·  {payment.method}",
                payment.amount,
            )
        if revision.balance < 0:
            yield self._caption_text("CREDIT", "יתרת זכות"), -revision.balance
        else:
            yield self._caption_text("BALANCE DUE", "יתרה לתשלום"), revision.balance

    def _totals(self):
        amounts = list(self._amounts())
        metrics = QFontMetricsF(self._font(11 * self.scale, True), self.writer)
        value_width = max(
            metrics.horizontalAdvance(format_price(amount)) + 4 for _, amount in amounts
        )
        title_width = self.width - value_width - 36
        rows = []
        for index, (caption, amount) in enumerate(amounts):
            last = index == len(amounts) - 1
            title, title_height = self._layout(
                caption, title_width, 10 * self.scale, Qt.AlignLeft, last
            )
            value, value_height = self._layout(
                format_price(amount), value_width, 11 * self.scale, Qt.AlignRight, last
            )
            height = max(26 * self.scale, max(title_height, value_height) + 8)
            rows.append((title, title_height, value, value_height, height))
        return rows, value_width

    def _note(self):
        if not self.revision.note:
            return []
        align = Qt.AlignRight if self.language == "hebrew" else Qt.AlignLeft
        title = self._caption_text("Note", "הערה")
        lines = [self._layout(title, self.width - 24, 10 * self.scale, align, True)]
        for paragraph in self.revision.note.split("\n"):
            lines.append(
                self._layout(paragraph, self.width - 24, 10 * self.scale, align)
            )
        return lines

    def _keep_together(self, height: float) -> None:
        if self.y + height > self.bottom and height <= self.bottom - self.page_top:
            self._start_page(table=False)

    def _draw_summary(self, note, totals, value_width: float, reserve: float) -> None:
        self._keep_together(reserve)
        self.y += 6
        if note:
            self._keep_together(note[0][1] + note[1][0].lineAt(0).height())
            for text, _ in note:
                for index in range(text.lineCount()):
                    line = text.lineAt(index)
                    self._keep_together(line.height())
                    self.painter.setPen(self.ink)
                    line.draw(
                        self.painter, QPointF(self.margin + 12, self.y - line.y())
                    )
                    self.y += line.height()
            self.y += 6

        self._keep_together(sum(row[-1] for row in totals))
        for index, (title, title_height, value, value_height, height) in enumerate(
            totals
        ):
            # Keep tax calculations together, and the final payment with the balance.
            if index == 0:
                self._keep_together(sum(row[-1] for row in totals[:3]))
            if index == len(totals) - 2:
                self._keep_together(height + totals[-1][-1])
            self._keep_together(height)
            if index == len(totals) - 1:
                self.painter.fillRect(
                    QRectF(self.margin, self.y, self.width, height), self.pale
                )
            self.painter.setPen(self.ink)
            title.draw(
                self.painter,
                QPointF(self.margin + 12, self.y + (height - title_height) / 2),
            )
            value.draw(
                self.painter,
                QPointF(
                    self.right - 12 - value_width,
                    self.y + (height - value_height) / 2,
                ),
            )
            self.y += height

    def draw(self) -> None:
        self.widths = self._column_widths()
        self.headings = [
            self._column_headings(column, width)
            for column, width in zip(PRINT_COLUMNS, self.widths, strict=True)
        ]
        note = self._note()
        totals, value_width = self._totals()
        reserve = 6 + sum(row[-1] for row in totals)
        if note:
            reserve += 6 + sum(height for _, height in note)
        self._start_page()
        for row, entry in enumerate(self.revision.entries):
            cells = []
            for column, width, value in zip(
                PRINT_COLUMNS, self.widths, reversed(entry.cells()), strict=True
            ):
                alignment = (
                    Qt.AlignRight
                    if column.key in ("work", "patient")
                    else Qt.AlignCenter
                )
                size = 9 * self.scale
                cell = self._layout(value, width - 8, size, alignment)
                # Keep the decimal part with the amount at high print scales.
                while column.key == "price" and cell[0].lineCount() > 1 and size > 5:
                    size -= 1
                    cell = self._layout(value, width - 8, size, alignment)
                cells.append(cell)
            last = row == len(self.revision.entries) - 1
            self._draw_row(cells, row % 2 == 1, reserve if last else 0)
        if not self.revision.entries:
            self._caption(
                self._caption_text("No entries", "אין רשומות"),
                QRectF(self.margin, self.y, self.width, 30 * self.scale),
                10 * self.scale,
                Qt.AlignCenter,
                color=self.muted,
            )
            self.y += 30 * self.scale
        self._draw_summary(note, totals, value_width, reserve)
