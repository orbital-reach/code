"""BLOCK CODE: the GUI's switch for Scratch programs (D-050).

The one way a program gets in: block_bridge lets a program drive only while
this is on (/station/code/enabled, latched), and the GUI also ignores the
program's feed while it is off.

**The screen arm only, for now** (the user, 2026-10-28; docs/block-coding.md
s8). On a station that can have the real arm (run_station.sh's
ARM_STATION_REAL_ARM; assumed where nothing says), it switches on only
while arm_power reports ON_SCREEN, and switches itself off
the moment the station leaves the screen.

**Pressed with the real arm connected, it switches to the simulation
first** (the operator, 2026-10-29: "clicking block code should
automatically switch to sim view as necessary - even if it requires a
passcode"). It asks exactly as SWITCH TO SIMULATION does, its PIN and its
warning (D-045), and once arm_power reports ON_SCREEN it comes on by
itself. Refused, nothing changes. **Coming on, it turns the cameras window
to SIMULATION**: the program's scene, the grid and the things are in the
twin, which runs only while those views show.

Switching it on also starts TurboWarp, where it is installed and not
already open, on the starter project with the arm's blocks in it
(blocks/starter.py). Switching it off leaves TurboWarp open, so nothing a
student made is lost; the bridge simply stops listening to it.
"""

from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtWidgets import QPushButton

from arm_station.power import arm_sequence

ON_TEXT = 'BLOCK CODE'
OFF_TEXT = 'STOP BLOCK CODE'
TOOLTIP_ON = ('Let a program made of blocks in TurboWarp control the arm on the '
              'screen')
TOOLTIP_OFF = 'Stop block programs moving the arm'
TITLE = 'Block code'
SAID_SCREEN_ONLY = ('Block code controls the arm on the screen only.\n\n'
                    'Press SWITCH TO SIMULATION first, then BLOCK CODE.')
# While SWITCH TO SIMULATION, asked for by this button, is under way.
WAITING_TEXT = 'STARTING BLOCK CODE'
SAID_NO_TURBOWARP = ('Block code is on, but TurboWarp is not installed on '
                     'this computer, so there is nothing to make programs in.'
                     '\n\ndocs/block-coding.md says how to install it.')


class BlockCode(QObject):
    """The switch, drawn on its button, and the rule that keeps it on the screen."""

    # True when switched on, False when off - for the bridge's latched topic
    # and the MISSION LOG.
    enabled_changed = pyqtSignal(bool)

    def __init__(self, real_arm_possible: bool, launcher=None, parent=None):
        super().__init__(parent)
        self.real_arm_possible = bool(real_arm_possible)
        self.launcher = launcher
        self.on = False
        self.arm_power = None
        # Seams, set by station_app: SWITCH TO SIMULATION's own ask (PIN,
        # warning; True if it went ahead), and the cameras window turned to
        # SIMULATION. None: neither is done.
        self.ask_screen = None
        self.show_simulation = None
        self.waiting = False        # for the screen arm this button asked for
        # A tool change begun on the screen arm (D-057), which ends there:
        # block code stays on through it, though nothing drives meanwhile.
        self.changing_on_screen = False
        self.button = QPushButton(ON_TEXT)
        self.button.setObjectName('blockCode')
        self.button.clicked.connect(self.toggle)
        # The message boxes, a seam: tests answer them without a dialog.
        self.tell = lambda text: None
        self._draw()

    def on_screen(self) -> bool:
        """Whether the controls fly the arm on the screen right now."""
        if not self.real_arm_possible:
            return True
        return self.arm_power == arm_sequence.ON_SCREEN

    def set_arm_power(self, state) -> None:
        """arm_power reported. Leaving the screen switches block code off;
        changing the screen arm's tool does not (D-057): arm_power's
        change_tool ends ON_SCREEN where it began there."""
        before = self.arm_power
        self.arm_power = state
        self.changing_on_screen = state == arm_sequence.CHANGING_TOOL and (
            before == arm_sequence.ON_SCREEN or self.changing_on_screen)
        if self.on and not self.on_screen() and not self.changing_on_screen:
            self._set(False)
        if self.waiting:
            if self.on_screen():
                self.waiting = False
                self._start()
            elif state != arm_sequence.TO_SCREEN:
                # The switch did not happen (it failed, or another button
                # took the arm elsewhere): stop waiting for it.
                self.waiting = False
        self._draw()

    def toggle(self) -> None:
        if self.on:
            self._set(False)
            return
        if self.waiting:
            return
        if not self.on_screen():
            if self.ask_screen is not None and self.arm_power in arm_sequence.POWERED:
                if self.ask_screen():
                    self.waiting = True
                    self._draw()
                return
            self.tell(SAID_SCREEN_ONLY)
            return
        self._start()

    def _start(self) -> None:
        if self.show_simulation is not None:
            self.show_simulation()
        self._set(True)
        if self.launcher is None or not self.launcher.start():
            self.tell(SAID_NO_TURBOWARP)

    def accepts(self) -> bool:
        """Whether the program's feed should reach the controls at all."""
        return self.on and self.on_screen()

    def _set(self, on: bool) -> None:
        if on == self.on:
            return
        self.on = on
        self._draw()
        self.enabled_changed.emit(on)

    def _draw(self) -> None:
        self.button.setText(OFF_TEXT if self.on else WAITING_TEXT if self.waiting
                            else ON_TEXT)
        # Filled while on (space.qss, QPushButton#blockCode[running]); a
        # property the stylesheet reads only once it is polished again.
        if self.button.property('running') != self.on:
            self.button.setProperty('running', self.on)
            self.button.style().unpolish(self.button)
            self.button.style().polish(self.button)
        self.button.setToolTip(TOOLTIP_OFF if self.on else TOOLTIP_ON)
