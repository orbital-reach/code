"""The flashlight's slider, in the CONTROLS panel (D-056).

Unlike every stick and slider in controls.py, this one **holds its value**.
Theirs centre themselves because a stick left pushed leaves the arm moving
(controls.py's docstring); a light left on moves nothing, and a slider that
sprang back would put the light out the moment a finger lifted. So it is
not built from the scheme and sends nothing on /joy: it asks for a level on
/station/flashlight/level, and flashlight_driver owns the light.

Like the other controls it has a programmatic API that the mouse also
calls, `set_level`. That is how the tests drive it, and how the physical
control panel's slider is meant to move it (docs/control-panel.md).
"""

from PyQt5.QtCore import QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QPainter, QPen
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QWidget

from arm_station import flashlight as fl

TITLE = 'Flashlight'
OFF_TEXT = 'OFF'
# Shown beside the slider while flashlight_driver says its ESP32 is not
# answering; the MISSION LOG says so too. Nothing while nobody has said.
NOT_CONNECTED_TEXT = 'not connected'
# Shown while the screen arm is flown, where there is a real flashlight: it
# follows the slider only while the real arm is flown (the user,
# 2026-11-02), and the screen arm's spotlight always does.
SCREEN_ONLY_TEXT = 'on the screen only'

TRACK_MIN_WIDTH = 160
TRACK_HEIGHT = 32
KNOB_HALF = 10


def level_text(level: float) -> str:
    """What the slider reads: OFF, or a percentage."""
    return OFF_TEXT if level <= 0.0 else f'{round(level * 100)}%'


# The lit part's colour: the light's own. The Volume slider (ui/volume.py)
# is the same bar in its own colour.
LIGHT_COLOUR = '#fde68a'


class LevelSlider(QWidget):
    """A bar from dark (left) to full (right). Emits `moved(level)` in 0..1.

    It has no release, leave or hide handler, on purpose: it stays where it
    was left (the module docstring).
    """

    moved = pyqtSignal(float)

    def __init__(self, parent=None, colour=LIGHT_COLOUR):
        super().__init__(parent)
        self._colour = colour
        self.setObjectName('levelSlider')
        self.setMinimumWidth(TRACK_MIN_WIDTH)
        self.setFixedHeight(TRACK_HEIGHT)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._level = 0.0

    @property
    def level(self) -> float:
        return self._level

    def set_level(self, level: float) -> None:
        """Move the slider. The mouse handlers below call exactly this."""
        level = max(0.0, min(1.0, float(level)))
        if level == self._level:
            return
        self._level = level
        self.update()
        self.moved.emit(level)

    def _from_x(self, x) -> float:
        travel = self.width() - 2 * KNOB_HALF
        return (x - KNOB_HALF) / travel if travel > 0 else 0.0

    def mousePressEvent(self, event):                            # noqa: N802
        self.set_level(self._from_x(event.pos().x()))

    def mouseMoveEvent(self, event):                             # noqa: N802
        self.set_level(self._from_x(event.pos().x()))

    def paintEvent(self, event):                                 # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor('#1e2d45'), 2))
        painter.setBrush(QBrush(QColor('#05070f')))
        painter.drawRoundedRect(QRectF(1, 1, self.width() - 2,
                                       self.height() - 2), 6, 6)

        x = KNOB_HALF + self._level * (self.width() - 2 * KNOB_HALF)
        if self._level > 0.0:
            # The lit part, in the light's own colour, brighter as it fills.
            glow = QColor(self._colour)
            glow.setAlphaF(0.35 + 0.65 * self._level)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(glow))
            painter.drawRoundedRect(QRectF(4, 4, x - 4, self.height() - 8), 4, 4)

        painter.setPen(QPen(QColor('#38bdf8'), 2))
        painter.setBrush(QBrush(QColor('#0e7490')))
        painter.drawRoundedRect(
            QRectF(x - KNOB_HALF, 3, 2 * KNOB_HALF, self.height() - 6), 4, 4)


class FlashlightControl(QFrame):
    """The slider in a box with its name, its level, and whether it answers."""

    # The operator moved it (or something did, through set_level).
    level_changed = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        # The stick groups' box, so it reads as one of the controls.
        self.setObjectName('controlCluster')
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

        self.title_label = QLabel(TITLE)
        self.title_label.setObjectName('controlCaption')
        self.slider = LevelSlider()
        self.value_label = QLabel(OFF_TEXT)
        self.value_label.setObjectName('controlCaption')
        self.value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        # Wide enough for "100%", so the slider does not shift as it reads.
        self.value_label.setMinimumWidth(
            self.value_label.fontMetrics().horizontalAdvance('100%') + 8)
        self.status_label = QLabel('')
        self.status_label.setObjectName('controlCaption')
        self.status_label.setVisible(False)

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(10)
        row.addWidget(self.title_label)
        row.addWidget(self.slider, 1)
        row.addWidget(self.value_label)
        row.addWidget(self.status_label)

        self._state = None
        self._real_arm = None
        self.slider.moved.connect(self._on_moved)

    @property
    def level(self) -> float:
        return self.slider.level

    def set_level(self, level: float) -> None:
        """Move the slider, as a finger on it does."""
        self.slider.set_level(level)

    @property
    def state(self):
        """What flashlight_driver last said, or None."""
        return self._state

    def set_state(self, state: str) -> None:
        """flashlight_driver's report: ONLINE, OFFLINE."""
        self._state = state
        self._draw_status()

    def set_real_arm(self, flown: bool) -> None:
        """The real arm is (True) or is not (False) the one being flown."""
        self._real_arm = bool(flown)
        self._draw_status()

    def _draw_status(self) -> None:
        # Nothing where no driver has spoken: no real flashlight here.
        if self._state is None:
            text = ''
        elif self._real_arm is False:
            text = SCREEN_ONLY_TEXT
        elif self._state == fl.OFFLINE:
            text = NOT_CONNECTED_TEXT
        else:
            text = ''
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def _on_moved(self, level: float) -> None:
        self.value_label.setText(level_text(level))
        self.level_changed.emit(level)
