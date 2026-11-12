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


# The Options menu's two kinds of line (2026-11-11, the operator: "some
# options are just check boxes and some take you to a new screen, but they
# all just look like words until you click"). Drawn on a 16 px grid, the
# size a menu draws its icons at, with 2 px lines on whole pixels: painted
# at 20 px and scaled down to 16, the box's lines came out half-grey
# (#8b94a3 for #e2e8f0, measured offscreen). The larger sizes are for a
# screen that scales.
MENU_ICON_SIZES = (16, 20, 24, 32)


def _menu_icon(draw, states=((QIcon.Off, False),)) -> QIcon:
    icon = QIcon()
    for size in MENU_ICON_SIZES:
        for state, on in states:
            pixmap, painter = _canvas(size)
            painter.scale(size / 16.0, size / 16.0)
            draw(painter, on)
            painter.end()
            for mode in (QIcon.Normal, QIcon.Active, QIcon.Selected):
                icon.addPixmap(pixmap, mode, state)
    return icon


def checkbox_icon(color: str = PALETTE['text'], tick: str = PALETTE['ok']) -> QIcon:
    """A box, empty while off and ticked while on: "a switch you tick".

    Both states are in the one icon (QIcon.Off and QIcon.On), and a menu
    draws the one its checkable action is in.
    """
    def draw(painter, ticked):
        painter.setPen(QPen(QColor(color), 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(2, 2, 12, 12), 2, 2)
        if ticked:
            pen = QPen(QColor(tick), 2.2)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            mark = QPainterPath()
            mark.moveTo(4.5, 8)
            mark.lineTo(7, 10.5)
            mark.lineTo(11.5, 5.5)
            painter.drawPath(mark)
    return _menu_icon(draw, ((QIcon.Off, False), (QIcon.On, True)))


def window_icon(color: str = PALETTE['text']) -> QIcon:
    """A small window with its title bar: "this opens a screen of its own"."""
    def draw(painter, _on):
        painter.setPen(QPen(QColor(color), 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(2, 3, 12, 11), 1.5, 1.5)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(color))
        painter.drawRect(QRectF(1, 2, 14, 4))
    return _menu_icon(draw)
