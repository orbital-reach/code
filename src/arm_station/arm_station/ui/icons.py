"""Small icons drawn in code: no image files, and no font that may lack them.

An emoji speaker would depend on the machine's emoji font and on whether Qt 5
draws colour glyphs on that platform, offscreen included; a painted one
looks the same everywhere, and its colour comes from the palette like the
rest of the station's.
"""

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import QProxyStyle, QStyle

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


# The Options menu's two kinds of line, as two different SHAPES in two
# colours. They were a tick box and a small window (2026-11-11), both
# outlined squares at 16 px, and the operator: "the buttons in the options
# menu with checkboxes next to them look very similar to the options that
# open new windows". Now a sliding switch, grey with its knob left while
# off and green with it right while on, and a blue window with an arrow
# coming out of it. Drawn on a 24 px grid, the size MenuIconStyle has the
# menu draw them at: a stylesheet's icon-size does not reach a QMenu
# (measured offscreen: 16 px with it, 24 through the style). The larger
# sizes are for a screen that scales.
MENU_ICON_SIZE = 24
MENU_ICON_SIZES = (24, 32, 48)


class MenuIconStyle(QProxyStyle):
    """The desktop's style, with a menu's icons MENU_ICON_SIZE across.

    Made with no base style, so it owns nothing of the application's. Set
    it on a menu and keep it alive: setStyle does not take it.
    """

    def pixelMetric(self, metric, option=None, widget=None):
        if metric == QStyle.PM_SmallIconSize:
            return MENU_ICON_SIZE
        return super().pixelMetric(metric, option, widget)


def _menu_icon(draw, states=((QIcon.Off, False),)) -> QIcon:
    icon = QIcon()
    for size in MENU_ICON_SIZES:
        for state, on in states:
            pixmap, painter = _canvas(size)
            painter.scale(size / 24.0, size / 24.0)
            draw(painter, on)
            painter.end()
            for mode in (QIcon.Normal, QIcon.Active, QIcon.Selected):
                icon.addPixmap(pixmap, mode, state)
    return icon


def switch_icon(off: str = PALETTE['muted'], on: str = PALETTE['ok'],
                knob: str = PALETTE['text']) -> QIcon:
    """A sliding switch: grey, knob left, while off; green, knob right, while on.

    Both states are in the one icon (QIcon.Off and QIcon.On), and a menu
    draws the one its checkable action is in.
    """
    def draw(painter, is_on):
        track = QRectF(1, 6, 22, 12)
        if is_on:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(on))
            painter.drawRoundedRect(track, 6, 6)
            painter.setBrush(QColor(knob))
            painter.drawEllipse(QPointF(17, 12), 4.2, 4.2)
        else:
            painter.setPen(QPen(QColor(off), 1.6))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(track.adjusted(0.8, 0.8, -0.8, -0.8), 5.2, 5.2)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(off))
            painter.drawEllipse(QPointF(7, 12), 3.6, 3.6)
    return _menu_icon(draw, ((QIcon.Off, False), (QIcon.On, True)))


def opens_window_icon(color: str = PALETTE['accent']) -> QIcon:
    """A window with an arrow coming out of it: "this opens a screen of its own"."""
    def draw(painter, _on):
        c = QColor(color)
        painter.setPen(QPen(c, 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(2, 6, 15, 14), 2, 2)
        painter.setPen(Qt.NoPen)
        painter.setBrush(c)
        painter.drawRect(QRectF(1, 5, 17, 4.5))
        pen = QPen(c, 2.2)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawLine(QPointF(12, 14), QPointF(21.5, 4.5))
        head = QPainterPath()
        head.moveTo(15, 3.5)
        head.lineTo(22.5, 3.5)
        head.lineTo(22.5, 11)
        painter.drawPath(head)
    return _menu_icon(draw)
