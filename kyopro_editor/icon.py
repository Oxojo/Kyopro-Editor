"""Programmatically drawn application icon.

Keeping the icon in code means the app has no external asset dependency and
works identically from source and from a PyInstaller one-file build.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)


def render_icon_pixmap(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    inset = size * 0.03
    body = QRectF(inset, inset, size - inset * 2, size - inset * 2)
    gradient = QLinearGradient(body.topLeft(), body.bottomRight())
    gradient.setColorAt(0.0, QColor("#20314e"))
    gradient.setColorAt(1.0, QColor("#0b1320"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(body, size * 0.23, size * 0.23)

    stroke = max(1.4, size * 0.085)
    pen = QPen(QColor("#f4f7fb"))
    pen.setWidthF(stroke)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    def chevron(left: bool) -> None:
        if left:
            points = [
                QPointF(size * 0.40, size * 0.285),
                QPointF(size * 0.26, size * 0.5),
                QPointF(size * 0.40, size * 0.715),
            ]
        else:
            points = [
                QPointF(size * 0.60, size * 0.285),
                QPointF(size * 0.74, size * 0.5),
                QPointF(size * 0.60, size * 0.715),
            ]
        painter.drawPolyline(QPolygonF(points))

    chevron(True)
    chevron(False)

    pen.setColor(QColor("#3ecf7a"))
    painter.setPen(pen)
    painter.drawLine(
        QPointF(size * 0.575, size * 0.285), QPointF(size * 0.425, size * 0.715)
    )
    painter.end()
    return pixmap


def build_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256):
        icon.addPixmap(render_icon_pixmap(size))
    return icon
