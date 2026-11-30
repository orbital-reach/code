"""
The arm flown from the keyboard, in Station Lite. D-069.

The user, 2026-11-22: "controls for lite should be keyboard based, not
mouse/gui, so it shouldnt take up room on the view". So Lite hides the
station's CONTROLS panel (laptop.py) and drives it from the keys instead,
through the panel's own public calls, as the station's gamepad does
(arm_station's ui/gamepad_input.py): `drive_axes` for a held key,
`press` for a button. The panel goes on assembling and sending the one
/joy frame, so there is still one sender and teleop cannot tell.

**Superseded 2026-11-28: the panel is shown again**, open, each control
wearing its keys (key_caps.py; the user: "a control layout similar to
manual mode in normal gui but labeled with keyboard buttons so we know
what does what"). The keys still drive it here, and its sticks move as
they do.

**The keys are the station's**: arm_teleop's keyboard_teleop.py, whose key
chars map to the /joy contract's axes and buttons (KEY_AXES, KEY_BUTTONS
here, held equal to its tables by lite/tests/test_keyboard.py). The mission
texts already name them ("Lower the arm (E)"). An axis key means what that
axis means in the arm's mode, from the contract: W is forward in Head mode
and along the path in Assisted mode. Two keys are Lite's own, for the
contract's buttons keyboard_teleop has none for: Z and X, the previous and
next waypoint in Assisted mode. F1 shows every key over the window and
hides it again; nothing else takes room.

**Only the station's window, and never typing.** A key is taken as it
reaches the window (its QWindow, once per key), and only while no text box
has the focus and no dialog is up: a child typing a mission's name or a
teacher the PIN must not move the arm. Taken keys do not reach the window's
widgets, so SPACE (stop) never also clicks a focused button. When the
window loses the focus every held key is let go, as the panel does.
"""

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QObject, Qt, QTimer
from PyQt5.QtGui import QWindow
from PyQt5.QtWidgets import (QAbstractSpinBox, QApplication, QComboBox, QLabel, QLineEdit,
                             QPlainTextEdit, QTextEdit)

# arm_teleop's keyboard_teleop.py, AXIS_KEYS and BUTTON_KEYS: key char ->
# (contract axis, direction) and key char -> contract button.
KEY_AXES = {
    'w': (0, 1.0), 's': (0, -1.0), 'a': (1, 1.0), 'd': (1, -1.0),
    'q': (2, 1.0), 'e': (2, -1.0), 'u': (3, 1.0), 'o': (3, -1.0),
    'i': (4, 1.0), 'k': (4, -1.0), 'j': (5, 1.0), 'l': (5, -1.0),
    'left': (6, 1.0), 'right': (6, -1.0), 'up': (7, 1.0), 'down': (7, -1.0),
    ',': (8, 1.0), '.': (8, -1.0), 'r': (9, 1.0), 'v': (9, -1.0),
}
KEY_BUTTONS = {
    '1': 0, '2': 1, '0': 2, '3': 3, '4': 4, '5': 5, ' ': 6, 'tab': 7, '[': 8, ']': 9,
    'h': 10, 'm': 11, 'g': 12, 'b': 13, 'f': 14, '7': 15, '8': 16, '9': 17, 'p': 18,
    '-': 19,
}
# Lite's own: the contract's assist_prev and assist_next (20, 21).
LITE_BUTTONS = {'z': 20, 'x': 21}
HELP_KEY = Qt.Key_F1

QT_KEYS = {getattr(Qt, f'Key_{c.upper()}'): c for c in 'wsadqeuoikjlrvfhmgbpzx'}
QT_KEYS.update({getattr(Qt, f'Key_{d}'): d for d in '0123457895'})
QT_KEYS.update({Qt.Key_Left: 'left', Qt.Key_Right: 'right', Qt.Key_Up: 'up',
                Qt.Key_Down: 'down', Qt.Key_Comma: ',', Qt.Key_Period: '.',
                Qt.Key_Space: ' ', Qt.Key_Tab: 'tab', Qt.Key_BracketLeft: '[',
                Qt.Key_BracketRight: ']', Qt.Key_Minus: '-'})
TEXT_INPUTS = (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)
RATE_HZ = 20                     # the panel's own send rate (station_app JOY_RATE_HZ)

# The help, key by key, worded for a child.
HELP = [
    ('W S', 'forward, back (in Assisted mode: along the path)'),
    ('A D', 'left, right'),
    ('Q E', 'up, down'),
    ('LEFT RIGHT  UP DOWN  , .', 'turn, nod and swing the head (Head mode)'),
    ('U O  I K  J L', 'spin, tilt and turn the gripper'),
    ('F', 'gripper open or shut'),
    ('R V', 'gripper open, close slowly'),
    ('SPACE', 'STOP, and go again'),
    ('H', 'go home'),
    ('M', 'Head mode on or off'),
    ('3', 'Assisted mode: follow the path, or fly by hand'),
    ('Z X', 'previous, next waypoint (Assisted mode)'),
    ('4', 'this waypoint is reached (Assisted mode)'),
    ('P', 'the rest pose'),
    ('TAB', 'move one joint;  [ ]  the joint before, after'),
    ('1 2 0', 'stay upright, point down, aim freely'),
    ('G', 'keep moves level'),
    ('7 8 9 -', 'slow, normal, fast, fastest'),
    ('B', 'stop at the floor, on or off'),
    ('F1', 'show or hide these keys'),
]


def help_text() -> str:
    width = max(len(k) for k, _ in HELP)
    return '\n'.join(f'{k.ljust(width)}   {what}' for k, what in HELP)


class KeyboardInput(QObject):
    """Holds the keys down, as the panel's controls, while the station's window has them."""

    def __init__(self, panel, contract, window, parent=None):
        super().__init__(parent)
        self.panel, self.contract, self.window = panel, contract, window
        self.held = set()
        self._applied = {}            # semantic -> the level last driven
        self._mode = None
        self.help = QLabel(help_text(), window)
        self.help.setObjectName('liteKeyHelp')
        self.help.setStyleSheet('QLabel#liteKeyHelp { background: rgba(8, 14, 28, 235); '
                                'color: #e8eef8; padding: 18px; border: 1px solid #3fa9f5; '
                                'font-family: monospace; font-size: 15px; }')
        self.help.hide()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)
        self._timer.start(int(1000 / RATE_HZ))
        app = QApplication.instance()
        app.installEventFilter(self)
        # Off before Qt tears the window down: a deactivate on the way out
        # once reached a panel already gone (a segfault at exit, 2026-11-22).
        app.aboutToQuit.connect(self.close)

    def close(self):
        QApplication.instance().removeEventFilter(self)
        self._timer.stop()

    # --- which keys are the arm's ----------------------------------------------

    def _ours(self) -> bool:
        if not self.window.isActiveWindow() or QApplication.activeModalWidget() is not None:
            return False
        focus = QApplication.focusWidget()
        if isinstance(focus, TEXT_INPUTS):
            return False
        return not (isinstance(focus, QComboBox) and focus.isEditable())

    def eventFilter(self, watched, event):  # noqa: N802 - Qt's name
        if any(isinstance(o, sip.simplewrapper) and sip.isdeleted(o)
               for o in (self.panel, self.window)):
            return False
        kind = event.type()
        if kind == QEvent.ApplicationDeactivate or (
                kind == QEvent.WindowDeactivate and watched is self.window):
            self.let_go()
            return False
        if kind not in (QEvent.KeyPress, QEvent.KeyRelease) or not isinstance(watched, QWindow):
            return False
        if watched is not self.window.windowHandle() or not self._ours():
            return False
        if event.key() == HELP_KEY:
            if kind == QEvent.KeyPress and not event.isAutoRepeat():
                self.toggle_help()
            return True
        char = QT_KEYS.get(event.key())
        if char is None:
            return False
        if event.isAutoRepeat():
            return True
        if kind == QEvent.KeyPress:
            self.key_down(char)
        else:
            self.key_up(char)
        return True

    # --- what the keys do ----------------------------------------------------

    def key_down(self, char):
        if char in KEY_AXES:
            self.held.add(char)
            self.tick()
            return
        index = KEY_BUTTONS.get(char, LITE_BUTTONS.get(char))
        semantic = self._button(index)
        if semantic is not None:
            self.panel.press(semantic)

    def key_up(self, char):
        self.held.discard(char)
        self.tick()

    def let_go(self):
        self.held.clear()
        self.tick()

    def _button(self, index):
        if index is None:
            return None
        return next((s for s in self.contract.button_semantics()
                     if self.contract.button_index(s) == index), None)

    def _axis(self, index, mode):
        return next((s for s in self.contract.axis_semantics(mode)
                     if self.contract.axis_index(s, mode) == index), None)

    def levels(self, mode) -> dict:
        """{semantic: level} the held keys ask for in `mode`, every keyed axis there."""
        out = {}
        for char, (index, direction) in KEY_AXES.items():
            semantic = self._axis(index, mode)
            if semantic is None:
                continue
            out.setdefault(semantic, 0.0)
            if char in self.held:
                out[semantic] = max(-1.0, min(1.0, out[semantic] + direction))
        return out

    def tick(self):
        """Drive the panel: a held level every tick, a let-go level once."""
        mode = self.panel.mode
        if mode is None:
            return
        if mode != self._mode:
            # The panel lets every control go on a new mode.
            self._mode, self._applied = mode, {}
        wanted = self.levels(mode)
        changed = {s: v for s, v in wanted.items() if v != 0.0 or self._applied.get(s, 0.0) != v}
        if changed:
            self.panel.drive_axes(changed)
            self._applied.update(changed)

    def toggle_help(self):
        if self.help.isVisible():
            self.help.hide()
            return
        self.help.adjustSize()
        x = max(0, (self.window.width() - self.help.width()) // 2)
        y = max(0, (self.window.height() - self.help.height()) // 2)
        self.help.move(x, y)
        self.help.raise_()
        self.help.show()
