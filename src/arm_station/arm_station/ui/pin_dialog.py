"""Asking for the station's PIN before a grown-up's action (D-032).

    require(parent, what)   ask for the PIN before `what`; True to go ahead
    change(parent)          change the PIN, after the current one

What asks, today: TURN ARM OFF and a new mode in the CONTROLS list
(control_panel; the user, 2026-11-24), SHUT DOWN (shell), the TOOL
dropdown, SWITCH TO SIMULATION (D-045), SET HOME and SET REST POSE (views),
and the mission Options menu's New, Edit and Delete and its music and Lunar
Lander items (mission_view), which also carries Change PIN. A new protected action is one
`if not pin_dialog.require(self, 'what it does'): return` at its start.

A DIALOG, ON PURPOSE. The station otherwise avoids modal boxes in front of a
child (mission_view.py says why). These come up only for grown-ups' actions,
like the confirmations TURN ARM OFF already shows, and a test never sees one:
conftest.py answers `require` for the whole suite, and test_pin.py drives the
dialog's own submit() with no window shown.

With no PIN set yet, `require` asks for one to be chosen instead: whoever is
setting the station up is the grown-up it is for.
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit,
                             QPushButton, QVBoxLayout)

from arm_station import pin as pins

ENTER, SET, CHANGE = 'enter', 'set', 'change'

TITLES = {ENTER: 'PIN NEEDED', SET: 'CHOOSE A STATION PIN', CHANGE: 'CHANGE THE PIN'}
ENTER_PROMPT = 'Enter the station PIN to {what}.'
SET_PROMPT = ('No station PIN is set yet. Choose one to {what}: '
              '4 letters or numbers. Grown-ups will need it to change the '
              "arm's mode, turn the arm off, switch to the simulation, shut "
              'the station down, change the tool and edit missions.')
CHANGE_PROMPT = 'Enter the current PIN, then the new one twice.'
WRONG = 'That is not the PIN. Try again.'
INVALID = 'A PIN is 4 letters or numbers.'
AGAIN = 'Now type the new PIN again, in the box below it.'
MISMATCH = ('The two new PINs are different. Type the new PIN in both '
            'boxes again.')


class PinDialog(QDialog):
    """
    Enter, choose or change the PIN. submit() does the checking.

    Enter moves the cursor to the next empty box, and submits once every box
    is filled. It used to submit from any box, and twice at that (the box's
    returnPressed and then the dialog's default button), so typing a new PIN
    and pressing Enter never reached the second box (2026-11-09).
    """

    def __init__(self, mode, what='', parent=None, config_home=None):
        """Build the fields `mode` needs; show nothing yet."""
        super().__init__(parent)
        self.setObjectName('pinDialog')
        self.setWindowTitle(TITLES[mode])
        self.mode = mode
        self.config_home = config_home

        layout = QVBoxLayout(self)
        title = QLabel(TITLES[mode])
        title.setObjectName('panelTitle')
        prompt = {ENTER: ENTER_PROMPT, SET: SET_PROMPT,
                  CHANGE: CHANGE_PROMPT}[mode].format(what=what or 'go on')
        self.prompt = QLabel(prompt)
        self.prompt.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(self.prompt)

        def field(placeholder):
            box = QLineEdit()
            box.setObjectName('pinField')
            box.setEchoMode(QLineEdit.Password)
            box.setMaxLength(pins.PIN_LENGTH)
            box.setPlaceholderText(placeholder)
            layout.addWidget(box)
            return box

        self.current = field('PIN') if mode in (ENTER, CHANGE) else None
        self.new = field('New PIN') if mode in (SET, CHANGE) else None
        self.again = field('New PIN again') if mode in (SET, CHANGE) else None

        self.message = QLabel('')
        self.message.setObjectName('pinMessage')
        layout.addWidget(self.message)

        buttons = QHBoxLayout()
        self.cancel_button = QPushButton('CANCEL')
        self.cancel_button.clicked.connect(self.reject)
        self.ok_button = QPushButton('OK')
        self.ok_button.setDefault(True)
        self.ok_button.clicked.connect(self.submit)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.ok_button)
        layout.addLayout(buttons)

    def _refuse(self, text, box):
        self.message.setText(text)
        box.clear()
        box.setFocus()

    def boxes(self) -> list:
        """Return the PIN boxes this dialog shows, top to bottom."""
        return [b for b in (self.current, self.new, self.again) if b is not None]

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Enter: on to the next empty box, or submit when none is left."""
        if event.key() not in (Qt.Key_Return, Qt.Key_Enter):
            super().keyPressEvent(event)
            return
        empty = [b for b in self.boxes() if not b.text()]
        if empty and self.focusWidget() not in empty:
            empty[0].setFocus()
        else:
            self.submit()

    def submit(self) -> None:
        """Check what was typed; accept, or say what is wrong and stay."""
        if self.current is not None and not pins.check_pin(
                self.current.text(), self.config_home):
            self._refuse(WRONG, self.current)
            return
        if self.new is not None:
            if pins.normalise(self.new.text()) is None:
                self._refuse(INVALID, self.new)
                return
            if not self.again.text():
                # Not a mismatch: the second box has not been reached yet.
                self.message.setText(AGAIN)
                self.again.setFocus()
                return
            if pins.normalise(self.new.text()) != pins.normalise(self.again.text()):
                self.again.clear()
                self._refuse(MISMATCH, self.new)
                return
            pins.set_pin(self.new.text(), self.config_home)
        self.accept()


def require_mode() -> str:
    """Return what `require` asks: the PIN, or to choose one if none is set."""
    return ENTER if pins.has_pin() else SET


def require(parent, what) -> bool:
    """Ask for the PIN before `what` (a verb phrase). True to go ahead."""
    return PinDialog(require_mode(), what, parent).exec_() == QDialog.Accepted


def change(parent) -> bool:
    """Change the PIN after the current one; or choose the first. True if done."""
    mode = CHANGE if pins.has_pin() else SET
    return PinDialog(mode, 'protect the station', parent).exec_() == QDialog.Accepted
