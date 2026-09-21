"""The on-screen controls: sticks, sliders, buttons and lit switches.

Every widget here has a **programmatic API that the mouse handlers also call**
- `set_value`, `release`, `press`. That is not test scaffolding bolted on
afterwards; it is the same rule `MissionPanel.next_step` follows, for the same
reason. The panel must be drivable without a mouse, because nearly everything
about this station has to be provable with no display, and because these
controls will eventually be driven by a real joystick as well as by fingers.

Two properties matter more than how any of it looks.

**Sticks and sliders self-centre.** Letting go stops the arm. A control that
held its last value would leave a child's hand off the screen and the arm
still moving, which is the single worst thing this panel could do. `release()`
is what every mouse-up, focus-out and hide calls.

**A switch is lit by the arm, not by the click.** Pressing STOP sends an edge
on `/joy` and nothing else; the button lights when `/arm_teleop/halted` comes
back saying so. Contracts section 4 is explicit that the latched state topics
are the confirmation channel and the GUI never assumes a set took effect. A
switch that lit itself optimistically would show "walls on" over an arm whose
guard was off - a lie about a safety feature, which is worse than no light.
"""

from PyQt5.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QPainter, QPen
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget

# Below this, a stick reads as centred. Fingers and trackpads are noisy, and
# cartesian_teleop's own deadzone is separate - this one only stops the panel
# sending a stream of 0.001s that look like input.
DEADZONE = 0.06

JOYSTICK_SIZE = 130
SLIDER_LENGTH = 150
SLIDER_THICKNESS = 42


def _clamp(value: float) -> float:
    return max(-1.0, min(1.0, float(value)))


def _deadzoned(value: float) -> float:
    return 0.0 if abs(value) < DEADZONE else value


class ControlMixin:
    """What every control has: the semantics it drives, and a label."""

    def __init__(self, control, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.control = control

    @property
    def semantics(self) -> tuple:
        return self.control.semantics


class VirtualJoystick(ControlMixin, QWidget):
    """A two-axis pad. Emits `moved(x, y)` in -1..1, and self-centres."""

    moved = pyqtSignal(float, float)

    def __init__(self, control, parent=None):
        super().__init__(control, parent)
        self.setObjectName('virtualJoystick')
        self.setFixedSize(JOYSTICK_SIZE, JOYSTICK_SIZE)
        self._x = 0.0
        self._y = 0.0

    @property
    def value(self) -> tuple:
        return (self._x, self._y)

    def set_value(self, x: float, y: float) -> None:
        """Move the stick. The mouse handlers below call exactly this."""
        x, y = _deadzoned(_clamp(x)), _deadzoned(_clamp(y))
        if (x, y) == (self._x, self._y):
            return
        self._x, self._y = x, y
        self.update()
        self.moved.emit(x, y)

    def release(self) -> None:
        self.set_value(0.0, 0.0)

    # -- mouse, which is one caller of set_value --------------------------

    def _from_point(self, point) -> tuple:
        half = self.width() / 2.0
        # Screen y grows downward; up on the pad must be positive.
        return ((point.x() - half) / half, -(point.y() - half) / half)

    def mousePressEvent(self, event):                            # noqa: N802
        self.set_value(*self._from_point(event.pos()))

    def mouseMoveEvent(self, event):                             # noqa: N802
        self.set_value(*self._from_point(event.pos()))

    def mouseReleaseEvent(self, event):                          # noqa: N802
        self.release()

    def leaveEvent(self, event):                                 # noqa: N802
        """A finger dragged off the pad is a release, not a held edge."""
        self.release()

    def hideEvent(self, event):                                  # noqa: N802
        """Switching mode mid-push must not leave the axis held."""
        self.release()

    def paintEvent(self, event):                                 # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height())
        face = QRectF(0, 0, side - 2, side - 2).translated(1, 1)

        painter.setPen(QPen(QColor('#1e2d45'), 2))
        painter.setBrush(QBrush(QColor('#05070f')))
        painter.drawEllipse(face)

        half = side / 2.0
        knob = QPointF(half + self._x * (half - 22), half - self._y * (half - 22))
        painter.setPen(QPen(QColor('#38bdf8'), 2))
        painter.setBrush(QBrush(QColor('#0e7490')))
        painter.drawEllipse(knob, 18, 18)


class VirtualSlider(ControlMixin, QWidget):
    """A one-axis slider. Emits `moved(value)` in -1..1, and self-centres."""

    moved = pyqtSignal(float)

    def __init__(self, control, vertical: bool = True, parent=None):
        super().__init__(control, parent)
        self.setObjectName('virtualSlider')
        self.vertical = vertical
        if vertical:
            self.setFixedSize(SLIDER_THICKNESS, SLIDER_LENGTH)
        else:
            self.setFixedSize(SLIDER_LENGTH, SLIDER_THICKNESS)
        self._value = 0.0

    @property
    def value(self) -> float:
        return self._value

    def set_value(self, value: float) -> None:
        value = _deadzoned(_clamp(value))
        if value == self._value:
            return
        self._value = value
        self.update()
        self.moved.emit(value)

    def release(self) -> None:
        self.set_value(0.0)

    def _from_point(self, point) -> float:
        if self.vertical:
            half = self.height() / 2.0
            return -(point.y() - half) / half
        half = self.width() / 2.0
        return (point.x() - half) / half

    def mousePressEvent(self, event):                            # noqa: N802
        self.set_value(self._from_point(event.pos()))

    def mouseMoveEvent(self, event):                             # noqa: N802
        self.set_value(self._from_point(event.pos()))

    def mouseReleaseEvent(self, event):                          # noqa: N802
        self.release()

    def leaveEvent(self, event):                                 # noqa: N802
        self.release()

    def hideEvent(self, event):                                  # noqa: N802
        self.release()

    def paintEvent(self, event):                                 # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor('#1e2d45'), 2))
        painter.setBrush(QBrush(QColor('#05070f')))
        painter.drawRoundedRect(QRectF(1, 1, self.width() - 2,
                                       self.height() - 2), 6, 6)

        painter.setPen(QPen(QColor('#38bdf8'), 2))
        painter.setBrush(QBrush(QColor('#0e7490')))
        if self.vertical:
            half = self.height() / 2.0
            centre = half - self._value * (half - 16)
            painter.drawRoundedRect(
                QRectF(4, centre - 12, self.width() - 8, 24), 4, 4)
        else:
            half = self.width() / 2.0
            centre = half + self._value * (half - 16)
            painter.drawRoundedRect(
                QRectF(centre - 12, 4, 24, self.height() - 8), 4, 4)


class VirtualButton(ControlMixin, QPushButton):
    """A momentary button. Emits `fired(semantic)` once per click."""

    fired = pyqtSignal(str)

    def __init__(self, control, parent=None):
        super().__init__(control, control.label, parent)
        self.setObjectName('virtualButton')
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(46)
        self.clicked.connect(lambda: self.fired.emit(self.control.semantic))

    def press(self) -> None:
        """Fire without a mouse. What a real joystick button will call."""
        self.fired.emit(self.control.semantic)


class VirtualSwitch(ControlMixin, QPushButton):
    """A button that is lit by the arm's latched state, never by its own click.

    `set_lit` is driven from `/arm_teleop/halted`, `/arm_teleop/enclosure` and
    friends. Clicking only sends an edge. If the arm never confirms, the
    switch stays dark - which is the honest answer, and the one a child can
    act on.
    """

    fired = pyqtSignal(str)

    def __init__(self, control, parent=None):
        super().__init__(control, control.label, parent)
        self.setObjectName('virtualSwitch')
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(46)
        self._lit = False
        self.setProperty('danger', bool(control.danger))
        self.setProperty('lit', False)
        self.clicked.connect(lambda: self.fired.emit(self.control.semantic))

    @property
    def lit(self) -> bool:
        return self._lit

    def set_lit(self, lit: bool) -> None:
        lit = bool(lit)
        if lit == self._lit:
            return
        self._lit = lit
        self.setProperty('lit', lit)
        # Qt does not restyle on a property change by itself - the same trap
        # test_theme.py exists to catch for the log strip's level colours.
        self.style().unpolish(self)
        self.style().polish(self)

    def press(self) -> None:
        self.fired.emit(self.control.semantic)


class ChoiceRow(ControlMixin, QWidget):
    """Several buttons, one lit at a time. The heading-lock trio.

    Like a switch, the lit one is whatever the arm last reported, not whatever
    was last clicked.
    """

    fired = pyqtSignal(str)

    def __init__(self, control, contract=None, parent=None):
        super().__init__(control, parent)
        self.setObjectName('choiceRow')
        self._chosen = None
        self.buttons = {}

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        if control.label:
            caption = QLabel(control.label)
            caption.setObjectName('choiceCaption')
            layout.addWidget(caption)

        for semantic in control.semantics:
            text = contract.label(semantic) if contract else semantic
            button = QPushButton(text or semantic)
            button.setObjectName('virtualSwitch')
            button.setProperty('lit', False)
            button.setMinimumHeight(40)
            button.clicked.connect(
                lambda _=False, s=semantic: self.fired.emit(s))
            layout.addWidget(button, 1)
            self.buttons[semantic] = button

    @property
    def chosen(self):
        return self._chosen

    def set_chosen(self, semantic) -> None:
        """Light one of them, or none if `semantic` is not one of ours."""
        if semantic == self._chosen:
            return
        self._chosen = semantic if semantic in self.buttons else None
        for name, button in self.buttons.items():
            button.setProperty('lit', name == self._chosen)
            button.style().unpolish(button)
            button.style().polish(button)

    def press(self, semantic: str) -> None:
        if semantic in self.buttons:
            self.fired.emit(semantic)


def build(control, contract=None, parent=None):
    """The widget for one scheme control. Unknown kinds return None."""
    from arm_station.control import scheme as sch

    if control.kind == sch.KIND_JOYSTICK:
        return VirtualJoystick(control, parent)
    if control.kind == sch.KIND_SLIDER:
        return VirtualSlider(control, parent=parent)
    if control.kind == sch.KIND_BUTTON:
        return VirtualButton(control, parent)
    if control.kind == sch.KIND_SWITCH:
        return VirtualSwitch(control, parent)
    if control.kind == sch.KIND_CHOICE:
        return ChoiceRow(control, contract, parent)
    return None
