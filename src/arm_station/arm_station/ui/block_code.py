"""BLOCK CODE: the GUI's switch for Scratch programs (D-050).

The one way a program gets in: block_bridge lets a program drive only while
this is on (/station/code/enabled, latched), and the GUI also ignores the
program's feed while it is off.

**The screen arm only, for now** (the user, 2026-10-28; docs/block-coding.md
s8). On a station that can have the real arm (run_station.sh's
ARM_STATION_REAL_ARM; assumed where nothing says), it switches on only
while arm_power reports ON_SCREEN, and switches itself off
the moment the station leaves the screen. It never switches the station to
the simulation itself: that is SWITCH TO SIMULATION, behind its PIN and
warning (D-045).

Switching it on also starts TurboWarp, where it is installed and not
already open. Switching it off leaves TurboWarp open, so nothing a student
made is lost; the bridge simply stops listening to it.
"""

from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtWidgets import QPushButton

from arm_station.power import arm_sequence

ON_TEXT = 'BLOCK CODE'
OFF_TEXT = 'STOP BLOCK CODE'
TOOLTIP_ON = ('Let a program made of blocks in TurboWarp fly the arm on the '
              'screen')
TOOLTIP_OFF = 'Stop block programs moving the arm'
TITLE = 'Block code'
SAID_SCREEN_ONLY = ('Block code flies the arm on the screen only.\n\n'
                    'Press SWITCH TO SIMULATION first, then BLOCK CODE.')
SAID_NO_TURBOWARP = ('Block code is on, but TurboWarp is not installed on '
                     'this computer, so there is nothing to make programs in.'
                     '\n\ndocs/block-coding.md says how to install it.')
SAID_HOW = ('Block code is on.\n\n'
            'In TurboWarp: Extensions (bottom left), Custom Extension, Files, '
            'and pick arm_blocks.js. Tick "Run without sandbox", then Load. '
            'The Robot arm blocks appear in the list.\n\n'
            'The file is: {path}')


class BlockCode(QObject):
    """The switch, drawn on its button, and the rule that keeps it on the screen."""

    # True when switched on, False when off - for the bridge's latched topic
    # and the MISSION LOG.
    enabled_changed = pyqtSignal(bool)

    def __init__(self, real_arm_possible: bool, launcher=None,
                 place_extension=None, parent=None):
        super().__init__(parent)
        self.real_arm_possible = bool(real_arm_possible)
        self.launcher = launcher
        # Copies the blocks somewhere findable and returns where (a seam:
        # tests pass their own, which writes nothing).
        self.place_extension = place_extension
        self.on = False
        self.arm_power = None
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
        """arm_power reported. Leaving the screen switches block code off."""
        self.arm_power = state
        if self.on and not self.on_screen():
            self._set(False)
        self._draw()

    def toggle(self) -> None:
        if self.on:
            self._set(False)
            return
        if not self.on_screen():
            self.tell(SAID_SCREEN_ONLY)
            return
        self._set(True)
        # How to load the blocks, only when TurboWarp has just been opened:
        # an open one has them loaded already, or is being used.
        was_open = self.launcher is not None and self.launcher.running()
        if self.launcher is None or not self.launcher.start():
            self.tell(SAID_NO_TURBOWARP)
        elif not was_open:
            self.tell(SAID_HOW.format(path=self._extension_path()))

    def _extension_path(self):
        from arm_station.blocks import launcher
        if self.place_extension is None:
            return launcher.EXTENSION
        try:
            return self.place_extension()
        except OSError:
            return launcher.EXTENSION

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
        self.button.setText(OFF_TEXT if self.on else ON_TEXT)
        self.button.setToolTip(TOOLTIP_OFF if self.on else TOOLTIP_ON)
