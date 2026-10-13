"""Small icons drawn in code: no image files, and no font that may lack them.

An emoji speaker would depend on the machine's emoji font and on whether Qt 5
draws colour glyphs on that platform, offscreen included; a painted one
looks the same everywhere, and its colour comes from the palette like the
rest of the station's.
"""

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from arm_station.ui.theme import PALETTE

ICON_SIZE = 28


def _canvas(size):
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    return pixmap, painter


def speaker_icon(size: int = ICON_SIZE, color: str = PALETTE['text']) -> QIcon:
    """A loudspeaker with two sound waves: "listen"."""
    pixmap, painter = _canvas(size)
    s = size / 28.0
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    cone = QPainterPath()
    cone.moveTo(3 * s, 10 * s)
    cone.lineTo(8 * s, 10 * s)
    cone.lineTo(15 * s, 4 * s)
    cone.lineTo(15 * s, 24 * s)
    cone.lineTo(8 * s, 18 * s)
    cone.lineTo(3 * s, 18 * s)
    cone.closeSubpath()
    painter.drawPath(cone)
    pen = QPen(QColor(color), 2.2 * s)
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    centre = QPointF(15 * s, 14 * s)
    for radius in (5 * s, 9.5 * s):
        painter.drawArc(QRectF(centre.x() - radius, centre.y() - radius,
                               2 * radius, 2 * radius), -50 * 16, 100 * 16)
    painter.end()
    return QIcon(pixmap)


def stop_icon(size: int = ICON_SIZE, color: str = PALETTE['text']) -> QIcon:
    """A filled square: "stop"."""
    pixmap, painter = _canvas(size)
    s = size / 28.0
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(QRectF(7 * s, 7 * s, 14 * s, 14 * s), 2 * s, 2 * s)
    painter.end()
    return QIcon(pixmap)
