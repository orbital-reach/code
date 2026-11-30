"""
The station's CONTROLS panel with its keys on it, for Station Lite. D-069.

The user, 2026-11-28: "for the control panel, could we have a control
layout similar to manual mode in normal gui but labeled with keyboard
buttons so we know what does what? not a fan of current layout because it
requires a lot of reading". So Lite shows the station's own CONTROLS panel
(hidden from 2026-11-22 to 2026-11-28, laptop.py), and each control wears
its keys, as small caps on it:

    a stick      a key at each edge it pushes towards
    a slider     its keys at its two ends
    a button     its key in its top right corner, clear of its centred words;
                 in a row of choices, each its own
    a hold       (the gripper's OPEN and CLOSE) the key that holds it, the same
    the joints   [ and ], the one before and after

The keys drive this very panel (keyboard.py, through its public calls), so
a held key's stick moves on the screen under its cap. Which key goes where
is worked out, not written per mode: from the keys (keyboard.KEY_AXES,
KEY_BUTTONS, LITE_BUTTONS), the /joy contract's numbering in the panel's
mode, and each control's semantics. So every mode's layout is dressed,
and a control no key drives wears no cap. The caps let the mouse through.
"""

from PyQt5.QtCore import QEvent, QObject, Qt
from PyQt5.QtWidgets import QAbstractButton, QLabel

from arm_station.control import scheme as sch
from arm_station.ui.theme import PALETTE
from station_lite.keyboard import KEY_AXES, KEY_BUTTONS, LITE_BUTTONS

NAMES = {' ': 'SPACE', 'tab': 'TAB', 'left': '←', 'right': '→',
         'up': '↑', 'down': '↓'}
STYLE = (f'QLabel#liteKeyCap {{ color: {PALETTE["bg_deep"]}; '
         f'background-color: {PALETTE["warn"]}; border-radius: 4px; padding: 0px 4px; '
         'font-family: monospace; font-size: 12px; font-weight: bold; }')
INSET = 2           # px between a cap and the edge it stands for
BUTTON_INSET = 4    # and inside a button's right end, clear of its rounded corner


def key_name(char: str) -> str:
    return NAMES.get(char, char.upper())


def keys_for(contract, mode) -> tuple:
    """({(axis semantic, +1 or -1): [key]}, {button semantic: [key]}) in `mode`."""
    axes, buttons = {}, {}
    for char, (index, direction) in KEY_AXES.items():
        semantic = next((s for s in contract.axis_semantics(mode)
                         if contract.axis_index(s, mode) == index), None)
        if semantic is not None:
            axes.setdefault((semantic, direction), []).append(key_name(char))
    for char, index in {**KEY_BUTTONS, **LITE_BUTTONS}.items():
        semantic = next((s for s in contract.button_semantics()
                         if contract.button_index(s) == index), None)
        if semantic is not None:
            buttons.setdefault(semantic, []).append(key_name(char))
    return axes, buttons


def caps_for(widget, axes, buttons) -> list:
    """[(where, text)] for one control: where is an edge ('top', 'left', ...) or 'right'."""
    kind = widget.control.kind
    out = []

    def say(where, keys):
        if keys:
            out.append((where, ' '.join(keys)))
    if kind == sch.KIND_JOYSTICK:
        across, up = widget.semantics          # /joy's first axis is positive to the left
        say('left', axes.get((across, 1.0)))
        say('right', axes.get((across, -1.0)))
        say('top', axes.get((up, 1.0)))
        say('bottom', axes.get((up, -1.0)))
    elif kind == sch.KIND_SLIDER:
        vertical = getattr(widget, 'vertical', True)
        say('top' if vertical else 'right', axes.get((widget.control.semantic, 1.0)))
        say('bottom' if vertical else 'left', axes.get((widget.control.semantic, -1.0)))
    elif kind == sch.KIND_HOLD:
        direction = 1.0 if widget.control.value > 0 else -1.0
        say('top_right', axes.get((widget.control.semantic, direction)))
    elif kind != sch.KIND_CHOICE:
        say('top_right', [k for s in widget.semantics for k in buttons.get(s, ())])
    return out


class _Caps(QObject):
    """One control's caps, put back at its edges whenever it is resized or shown."""

    def __init__(self, widget, caps):
        super().__init__(widget)
        self.widget = widget
        self.labels = []
        for where, text in caps:
            label = QLabel(text, widget)
            label.setObjectName('liteKeyCap')
            label.setStyleSheet(STYLE)
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
            label.adjustSize()
            label.show()
            self.labels.append((where, label))
        widget.installEventFilter(self)
        self.place()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt's name
        if event.type() in (QEvent.Resize, QEvent.Show):
            self.place()
        return False

    def place(self):
        w, h = self.widget.width(), self.widget.height()
        side = BUTTON_INSET if isinstance(self.widget, QAbstractButton) else INSET
        for where, label in self.labels:
            lw, lh = label.width(), label.height()
            x, y = {'top': ((w - lw) // 2, INSET),
                    'bottom': ((w - lw) // 2, h - lh - INSET),
                    'left': (INSET, (h - lh) // 2),
                    'right': (w - lw - side, (h - lh) // 2),
                    'top_right': (w - lw - side, INSET)}[where]
            label.move(x, y)
            label.raise_()


def dress(panel, contract) -> list:
    """Put each key on the control it drives, in the panel's mode; the caps made."""
    if not panel.mode:
        return []
    axes, buttons = keys_for(contract, panel.mode)
    made = []
    for widget in panel.widgets:
        caps = caps_for(widget, axes, buttons)
        if caps:
            made.append(_Caps(widget, caps))
        if widget.control.kind == sch.KIND_CHOICE:
            for semantic, button in widget.buttons.items():
                keys = buttons.get(semantic)
                if keys:
                    made.append(_Caps(button, [('top_right', ' '.join(keys))]))
        elif widget.control.kind == sch.KIND_JOINT_PICKER:
            keys = [k for s in ('joint_prev', 'joint_next') for k in buttons.get(s, ())]
            if keys:
                made.append(_Caps(widget, [('top_right', ' '.join(keys))]))
    return made


def keep_dressed(panel, contract) -> None:
    """Dress the panel now and each time it lays out a mode's controls again."""
    render = panel._render

    def render_dressed():
        render()
        panel.lite_caps = dress(panel, contract)
    panel._render = render_dressed
    panel.lite_caps = dress(panel, contract)
