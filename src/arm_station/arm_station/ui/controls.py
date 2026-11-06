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
from PyQt5.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                             QVBoxLayout, QWidget)

from arm_station.control.joints import color_for

# Below this, a stick reads as centred. Fingers and trackpads are noisy, and
# cartesian_teleop's own deadzone is separate - this one only stops the panel
# sending a stream of 0.001s that look like input.
DEADZONE = 0.06

JOYSTICK_SIZE = 130
SLIDER_LENGTH = 150
SLIDER_THICKNESS = 42

BUTTON_HEIGHT = 46
CHOICE_HEIGHT = 40
# A readout's words wrap in this width, beside the sliders.
READOUT_WIDTH = 170
# Near square in the control panel's joint box: a big colored target.
JOINT_BUTTON_HEIGHT = 52
# STOP, and any other danger switch: bigger than its neighbours, so it is
# the one a hand finds first.
DANGER_HEIGHT = 58


def _captioned_row(widget, label):
    """A caption over a row of buttons, which `widget` lays out in the row.

    Returns the row. The caption goes ABOVE rather than beside it, so every
    row of a column starts at the same edge whatever its caption says - side
    by side, "Keep the head" and "Speed" pushed their buttons to two
    different places.
    """
    outer = QVBoxLayout(widget)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(4)
    if label:
        caption = QLabel(label)
        caption.setObjectName('choiceCaption')
        outer.addWidget(caption)
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    outer.addLayout(row)
    return row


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
        self.setMinimumHeight(BUTTON_HEIGHT)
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
        self.setMinimumHeight(DANGER_HEIGHT if control.danger else BUTTON_HEIGHT)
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


class HoldButton(ControlMixin, QPushButton):
    """A button that holds its axis at the control's value while pressed.

    The gripper's OPEN and CLOSE (D-059): held, the jaws move; the magnet's
    and the lidar's nodes read the axis as one push (arm_teleop's
    axis_push.py), so for them a press is a click. `held(True)` on press,
    `held(False)` on release, and on `release()`, which the panel calls
    whenever it lets go of everything, so a relayout, a fold or a hidden
    panel never leaves the axis held. Lit like a switch, from the latched
    state the fitted tool names, never from the click.
    """

    held = pyqtSignal(bool)

    def __init__(self, control, parent=None):
        super().__init__(control, control.label, parent)
        self.setObjectName('virtualHold')
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(BUTTON_HEIGHT)
        self._held = False
        self._lit = False
        self.setProperty('lit', False)
        self.pressed.connect(lambda: self._set_held(True))
        self.released.connect(lambda: self._set_held(False))

    @property
    def is_held(self) -> bool:
        return self._held

    def _set_held(self, held: bool) -> None:
        if held == self._held:
            return
        self._held = held
        self.held.emit(held)

    def release(self) -> None:
        """Let go, as a release of the mouse would."""
        if self.isDown():
            self.setDown(False)
        self._set_held(False)

    def hideEvent(self, event):                                  # noqa: N802
        self.release()
        super().hideEvent(event)

    @property
    def lit(self) -> bool:
        return self._lit

    def set_lit(self, lit: bool) -> None:
        lit = bool(lit)
        if lit == self._lit:
            return
        self._lit = lit
        self.setProperty('lit', lit)
        self.style().unpolish(self)
        self.style().polish(self)


class ChoiceRow(ControlMixin, QWidget):
    """Several buttons, one lit at a time. The heading lock, and the speed.

    Like a switch, the lit one is whatever the arm last reported, not whatever
    was last clicked.
    """

    fired = pyqtSignal(str)

    def __init__(self, control, contract=None, parent=None):
        super().__init__(control, parent)
        self.setObjectName('choiceRow')
        self._chosen = None
        self.buttons = {}

        layout = _captioned_row(self, control.label)
        for semantic in control.semantics:
            text = contract.label(semantic) if contract else semantic
            button = QPushButton(text or semantic)
            button.setObjectName('virtualSwitch')
            button.setProperty('lit', False)
            # Narrower padding (space.qss), so the lit one's bold words still
            # fit an equal share of the row and it does not grow past the
            # others.
            button.setProperty('choice', True)
            button.setMinimumHeight(CHOICE_HEIGHT)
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


# Text on a filled joint button. Every palette color is light enough that
# near-black reads better on it than white does.
JOINT_TEXT_ON_COLOR = '#05070f'
JOINT_WAITING_TEXT = 'Waiting for the arm...'


def _mix(color: str, other: str, amount: float) -> str:
    """`color` pulled `amount` of the way toward `other`, as '#rrggbb'."""
    a, b = QColor(color), QColor(other)
    return QColor(round(a.red() + (b.red() - a.red()) * amount),
                  round(a.green() + (b.green() - a.green()) * amount),
                  round(a.blue() + (b.blue() - a.blue()) * amount)).name()


class JointPicker(ControlMixin, QWidget):
    """One button per joint of the arm, lit by the arm's own selection.

    Emits `picked(joint_name)`. Like a switch, pressing only ASKS: the button
    lights when `/arm_teleop/selected_joint` comes back naming that joint,
    so the one lit here is always the one the slider will actually move -
    whether it was chosen here, with the keyboard's [ and ], or in RViz.

    With a palette each button is filled with its joint's color, the same
    color `joint_highlight` tints that joint's links in the ARM VIEW. The
    selected one is full color with a white rim; the rest are darkened,
    which is also how the arm draws them. Without a palette the buttons fall
    back to the theme's plain switch look - still usable, just not matched.

    Joints come from the arm, not from the scheme, so until the description
    arrives there is nothing to press and the row says so.
    """

    picked = pyqtSignal(str)

    def __init__(self, control, parent=None):
        super().__init__(control, parent)
        self.setObjectName('jointPicker')
        self._names = []
        self._palette = None
        self._selected = None
        self.buttons = {}

        layout = _captioned_row(self, control.label)
        self.waiting_label = QLabel(JOINT_WAITING_TEXT)
        self.waiting_label.setObjectName('choiceCaption')
        layout.addWidget(self.waiting_label, 1)
        self._row = layout

    @property
    def joints(self) -> list:
        return list(self._names)

    @property
    def selected(self):
        return self._selected

    def set_joints(self, names, palette=None) -> None:
        """Rebuild the buttons for `names`, base joint first."""
        names, palette = list(names), (list(palette) if palette else None)
        if names == self._names and palette == self._palette:
            return
        for button in self.buttons.values():
            self._row.removeWidget(button)
            button.setParent(None)
            button.deleteLater()
        self.buttons = {}
        self._names, self._palette = names, palette

        self.waiting_label.setVisible(not names)
        for index, name in enumerate(names):
            # A number, not the URDF name: "joint3" means nothing to a child,
            # and the color is what they will match. The name is still one
            # hover away for a grown-up.
            button = QPushButton(str(index + 1))
            button.setObjectName('virtualSwitch')
            button.setToolTip(name)
            button.setMinimumHeight(JOINT_BUTTON_HEIGHT)
            button.clicked.connect(lambda _=False, n=name: self.picked.emit(n))
            self._row.addWidget(button, 1)
            self.buttons[name] = button
        self._restyle()

    def set_selected(self, name) -> None:
        """Light the joint the arm says is selected, or none."""
        self._selected = name
        self._restyle()

    def color_of(self, name):
        """The color a joint's button is filled with, or None."""
        if not self._palette or name not in self._names:
            return None
        return color_for(self._names.index(name), self._palette)

    def press(self, name: str) -> None:
        """Pick a joint without a mouse. Only one this row actually shows."""
        if name in self.buttons:
            self.picked.emit(name)

    def _restyle(self) -> None:
        for name, button in self.buttons.items():
            lit = name == self._selected
            button.setProperty('lit', lit)
            color = self.color_of(name)
            if color is None:
                button.setStyleSheet('')
            elif lit:
                button.setStyleSheet(
                    f'background-color: {color}; color: {JOINT_TEXT_ON_COLOR};'
                    ' border: 3px solid #ffffff; font-weight: bold;'
                    ' font-size: 16px;')
            else:
                button.setStyleSheet(
                    f'background-color: {_mix(color, "#05070f", 0.55)};'
                    f' color: {color}; border: 2px solid {color};'
                    ' font-size: 16px;')
            button.style().unpolish(button)
            button.style().polish(button)


class Readout(ControlMixin, QLabel):
    """Words the station fills in (set_text), beside the sticks; it sends nothing."""

    def __init__(self, control, parent=None):
        super().__init__(control, '', parent)
        self.setObjectName('controlReadout')
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignCenter)
        self.setFixedWidth(READOUT_WIDTH)


def build(control, contract=None, parent=None):
    """The widget for one scheme control. Unknown kinds return None."""
    from arm_station.control import scheme as sch

    if control.kind == sch.KIND_JOYSTICK:
        return VirtualJoystick(control, parent)
    if control.kind == sch.KIND_SLIDER:
        return VirtualSlider(control, parent=parent)
    if control.kind == sch.KIND_BUTTON:
        return VirtualButton(control, parent)
    if control.kind == sch.KIND_HOLD:
        return HoldButton(control, parent)
    if control.kind == sch.KIND_SWITCH:
        return VirtualSwitch(control, parent)
    if control.kind == sch.KIND_CHOICE:
        return ChoiceRow(control, contract, parent)
    if control.kind == sch.KIND_JOINT_PICKER:
        return JointPicker(control, parent)
    if control.kind == sch.KIND_READOUT:
        return Readout(control, parent)
    return None
