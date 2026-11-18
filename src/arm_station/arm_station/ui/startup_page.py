"""STARTUP SWITCHES: the control panel's startup switches and lights, on screen (D-071).

Picked from the CONTROLS panel's mode list, under a line, as a mode is,
though it is not one: the arm is not asked anything, and the sticks keep
whatever the panel or the gamepad does with them. The user asked for it
on 2026-11-18, to try the switches before the panel has them.

**Drawn from what the station reports, never from the click**, as every
switch in CONTROLS is (controls.py). A click asks (`switch_flipped`,
`screen_first_requested`); the page changes when `show()` says it did.
`panel/startup.py` decides; this only draws it.

- **Switches 3, 4 and 5** are the screen's own. While the control panel is
  in charge they show its positions and cannot be moved.
- **Switches 1, 2 and 6** are the panel's alone: shown, never moved here.
  With no panel connected they say so.
- **The lights blink here as on the panel**, from one clock, at the rates
  in `startup.BLINK_PERIOD_S`. The panel's Pi blinks its own; these are
  drawn by this page's timer, only while it is shown.
"""

import time

from PyQt5.QtCore import QRectF, QTimer, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QPainter, QPen
from PyQt5.QtWidgets import (QCheckBox, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QPushButton, QSizePolicy, QVBoxLayout,
                             QWidget)

from arm_station.panel import startup as su
from arm_station.ui.theme import PALETTE

PAGE_TITLE = 'Startup switches'

ON_TEXT = 'ON'
OFF_TEXT = 'OFF'
UNKNOWN_TEXT = '-'

# Under a switch the screen cannot move.
PANEL_ONLY_TEXT = 'On the control panel only.'
SET_BY_PANEL_TEXT = 'Set by the control panel.'
# Switch 5 while arm_power is busy or not yet heard: the screen's own SWITCH
# and TURN ARM ON wait then too.
ARM_BUSY_TEXT = 'Wait for the arm to finish...'

SCREEN_FIRST_TEXT = 'THE SCREEN IS IN CHARGE OF SWITCHES 3-5'
SCREEN_FIRST_TIP = ('Checked, the screen\'s switches count and the control '
                    'panel\'s are ignored. Its controls still fly the arm, '
                    'and its freeze button still freezes it.')

# Who is in charge, in one line under the switches.
NO_PANEL_TEXT = ('No control panel is connected, so these switches are the '
                 'screen\'s.')
PANEL_OFF_TEXT = ('The control panel\'s switch 6 is off, so these switches '
                  'are the screen\'s.')
PANEL_IN_CHARGE_TEXT = 'The control panel is in charge of switches 3-5.'
SCREEN_IN_CHARGE_TEXT = ('The screen is in charge: the control panel\'s '
                         'switches 3-5 are ignored.')

# How often the lights are redrawn while the page shows. Fast enough for the
# fast blink's 0.125 s halves.
REDRAW_MS = 60

LIGHT_SIZE = 20
SWITCH_WIDTH = 74
SWITCH_HEIGHT = 40

LIGHT_ON = QColor(PALETTE['ok'])
LIGHT_RIM = QColor(PALETTE['border'])
LIGHT_DARK = QColor(PALETTE['bg_deep'])


class StatusLight(QWidget):
    """One light, drawn: lit, dark, or blinking at its pattern's rate."""

    def __init__(self, name, parent=None, clock=time.monotonic):
        super().__init__(parent)
        self.setObjectName('startupLight')
        self.name = name
        self._clock = clock
        self._pattern = su.OFF
        self.setFixedSize(LIGHT_SIZE, LIGHT_SIZE)
        self.setToolTip(f'Light {name}')

    @property
    def pattern(self) -> str:
        return self._pattern

    def set_pattern(self, pattern) -> None:
        if pattern != self._pattern:
            self._pattern = pattern
            self.update()

    @property
    def lit(self) -> bool:
        """Whether it is drawn lit right now."""
        return su.lit(self._pattern, self._clock())

    def paintEvent(self, event):                                 # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(LIGHT_RIM, 2))
        painter.setBrush(QBrush(LIGHT_ON if self.lit else LIGHT_DARK))
        painter.drawEllipse(QRectF(2, 2, LIGHT_SIZE - 4, LIGHT_SIZE - 4))


class StartupPage(QWidget):
    """The six startup switches, the status lights, and who is in charge."""

    # (switch number, the position asked for): a screen switch was clicked.
    switch_flipped = pyqtSignal(int, bool)
    # The box was clicked: the screen asked to be in charge (True) or to
    # hand back. The box moves only when show() says it did.
    screen_first_requested = pyqtSignal(bool)

    def __init__(self, parent=None, clock=time.monotonic):
        super().__init__(parent)
        self.setObjectName('controlBody')
        self._clock = clock
        self._positions = {}
        self._screen_first = False
        self.lights = {}
        self.switch_buttons = {}
        self.notes = {}

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(18)
        for name in su.STATUS_LIGHTS:
            light = StatusLight(name, clock=clock)
            self.lights[name] = light
            cell = QHBoxLayout()
            cell.setSpacing(6)
            cell.addWidget(light)
            caption = QLabel(f'{name}  {su.LIGHT_LABELS[name]}')
            caption.setObjectName('controlCaption')
            cell.addWidget(caption)
            top.addLayout(cell)
        top.addStretch(1)
        lights_box = QFrame()
        lights_box.setObjectName('controlCluster')
        lights_layout = QVBoxLayout(lights_box)
        lights_layout.setContentsMargins(10, 8, 10, 8)
        lights_layout.addLayout(top)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        half = (len(su.SWITCHES) + 1) // 2
        for i, switch in enumerate(su.SWITCHES):
            row, column = i % half, (i // half) * 5
            number = QLabel(f'{switch.number}  {switch.label}')
            number.setObjectName('choiceCaption')
            button = QPushButton(UNKNOWN_TEXT)
            button.setObjectName('startupSwitch')
            button.setFixedSize(SWITCH_WIDTH, SWITCH_HEIGHT)
            button.setProperty('on', False)
            button.clicked.connect(lambda _=False, n=switch.number: self._flip(n))
            self.switch_buttons[switch.number] = button
            note = QLabel('')
            note.setObjectName('controlCaption')
            note.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            self.notes[switch.number] = note
            grid.addWidget(number, row, column)
            grid.addWidget(button, row, column + 1)
            if switch.light is not None:
                light = StatusLight(switch.light, clock=clock)
                light.setToolTip(f'Light {switch.light}, beside switch {switch.number}')
                self.lights[switch.light] = light
                grid.addWidget(light, row, column + 2)
            grid.addWidget(note, row, column + 3)
        grid.setColumnStretch(3, 1)
        grid.setColumnStretch(8, 1)
        switches_box = QFrame()
        switches_box.setObjectName('controlCluster')
        switches_layout = QVBoxLayout(switches_box)
        switches_layout.setContentsMargins(10, 10, 10, 10)
        switches_layout.addLayout(grid)

        self.screen_first_box = QCheckBox(SCREEN_FIRST_TEXT)
        self.screen_first_box.setObjectName('startupScreenFirst')
        self.screen_first_box.setToolTip(SCREEN_FIRST_TIP)
        self.screen_first_box.clicked.connect(self._on_screen_first_clicked)
        self.charge_label = QLabel(NO_PANEL_TEXT)
        self.charge_label.setObjectName('missionStatus')
        self.charge_label.setWordWrap(True)
        switches_layout.addWidget(self.screen_first_box)
        switches_layout.addWidget(self.charge_label)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(8)
        layout.addWidget(lights_box)
        layout.addWidget(switches_box)
        layout.addStretch(1)

        self._redraw = QTimer(self)
        self._redraw.setInterval(REDRAW_MS)
        self._redraw.timeout.connect(self._blink)

    # --- what the station says ------------------------------------------------

    def show_state(self, effective, panel_live, panel_in_charge, screen_first,
                   lights, arm_busy=False) -> None:
        """Draw it all: each switch as it counts, who is in charge, the lights."""
        self._positions = dict(effective)
        self._screen_first = bool(screen_first)
        for switch in su.SWITCHES:
            on = effective.get(switch.number)
            button = self.switch_buttons[switch.number]
            button.setText(UNKNOWN_TEXT if on is None else ON_TEXT if on else OFF_TEXT)
            if button.property('on') != bool(on):
                button.setProperty('on', bool(on))
                button.style().unpolish(button)
                button.style().polish(button)
            if not switch.on_screen:
                movable, note = False, PANEL_ONLY_TEXT
            elif panel_in_charge:
                movable, note = False, SET_BY_PANEL_TEXT
            elif switch.number == su.REAL_ARM and arm_busy:
                movable, note = False, ARM_BUSY_TEXT
            else:
                movable, note = True, ''
            button.setEnabled(movable)
            self.notes[switch.number].setText(note)
        for name, light in self.lights.items():
            light.set_pattern(lights.get(name, su.OFF))
        self.screen_first_box.setChecked(self._screen_first)
        if self._screen_first:
            text = SCREEN_IN_CHARGE_TEXT
        elif panel_in_charge:
            text = PANEL_IN_CHARGE_TEXT
        elif panel_live:
            text = PANEL_OFF_TEXT
        else:
            text = NO_PANEL_TEXT
        self.charge_label.setText(text)

    def position(self, number):
        """What switch `number` shows: True, False, or None for not known."""
        return self._positions.get(number)

    # --- the operator -------------------------------------------------------------

    def flip(self, number) -> None:
        """Click a switch without a mouse."""
        self.switch_buttons[number].click()

    def _flip(self, number) -> None:
        self.switch_flipped.emit(number, not bool(self._positions.get(number)))

    def _on_screen_first_clicked(self, checked) -> None:
        # Back where the station has it until it says otherwise.
        self.screen_first_box.setChecked(self._screen_first)
        self.screen_first_requested.emit(bool(checked))

    # --- blinking -------------------------------------------------------------------

    def showEvent(self, event):                                  # noqa: N802
        self._redraw.start()
        super().showEvent(event)

    def hideEvent(self, event):                                  # noqa: N802
        self._redraw.stop()
        super().hideEvent(event)

    def _blink(self) -> None:
        for light in self.lights.values():
            if light.pattern not in (su.ON, su.OFF):
                light.update()
