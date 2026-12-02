"""The station computer's half of startup switches 1 and 2 (D-072): panel_keeper.

    ros2 run arm_station panel_keeper      # scripts/run_panel_keeper.sh starts it

The user, 2026-11-18: switch 1 on wakes the panel's Pi, which wakes this
computer (Wake-on-LAN, scripts/panel_sender.py); switch 2 "turns monitors
on ... and once monitors are on launches the gui"; switch 1 off shuts
everything down, this computer last. Something has to be running here
before the GUI to do that, so this is panel_driver (panel/node.py) started
with the desktop session, with these duties added, under a name of its
own: the station's close sweeps `panel_driver` away by name
(scripts/lib_sim_procs.sh), and must not take this with it.

No rclpy here, like `wiring.py`: `Keeper.step` says what to do, and
panel/node.py does it.

**What it does, and only on a move** (as the GUI's switches,
control-panel.md s8 question 6):

- **Switches 1 and 2 come to both on, or are found so when this starts**
  (the computer has just booted): the screens on, then the station,
  unless it is running, with its loading screen up at once
  (`station_command`).
- **Switch 2 turned off**: the GUI runs SHUT DOWN itself (it reads the
  same switch); once the station has closed, the screens off.
- **Switch 1 turned off**: the GUI runs SHUT DOWN; once the station has
  closed, this computer powers off. Turned on again first, and nothing
  powers off. A station that never closes (SHUT DOWN failed, and its page
  waits for a grown-up) is never powered off under.

**It never starts the station again by itself**: closed by SHUT DOWN on
the screen with switch 2 still on, it stays closed until the switch is
turned off and on, or the icon is clicked.

**A switch flipped at any moment (control-panel.md s15, the user,
2026-12-01: "we cant assume the switch wont be flipped multiple times at
inopportune moments").** Where the switches end up decides, not how they
got there:

- **A turn to off counts once it has held OFF_HOLD_S.** A flick off and
  back is nothing, here and in the GUI, which holds the same time.
- **A station a switch closed opens again** if both switches are on by
  the time it has closed: SHUT DOWN cannot be called back once begun.
  The GUI leaves `closed_by_switch_path()` behind as it closes after a
  SHUT DOWN a switch asked for; a station closed on the screen leaves
  none, and stays closed, as above.
- **A turn to off this computer could not see counts**: switch 1 on and
  off again while it booted. The Pi says so (`asked=1` in its lines,
  panel_sender.py's `Asked`); one started by its own button with switch 1
  off all along is still left alone (the maintenance route).
- **A station this starts is told so** (STARTED_ENV), and counts a switch
  it first sees off as a turn to off: one turned off while it was still
  starting (`panel/startup.py`).
"""

import os
from pathlib import Path
import tempfile

MONITORS_ON = 'monitors_on'
MONITORS_OFF = 'monitors_off'
START_STATION = 'start_station'
POWER_OFF = 'power_off'

# A switch turned off counts once it has stayed off this long: a child's
# flick off and on again does nothing. The GUI holds the same
# (panel/startup.py), so the two never disagree about a turn.
OFF_HOLD_S = 2.0

# Set to 1 in the environment of a station this starts: the GUI then
# counts switch 1 or 2 first seen off as turned off (panel/startup.py).
STARTED_ENV = 'ARM_STATION_FROM_SWITCHES'

CLOSED_BY_SWITCH = 'arm_station_closed_by_switch'


def closed_by_switch_path(uid=None, run_base='/run/user') -> Path:
    """The file the GUI leaves as it closes after a SHUT DOWN a switch
    asked for. In the login's runtime folder, so a reboot clears it."""
    uid = os.getuid() if uid is None else uid
    base = Path(run_base) / str(uid)
    if base.is_dir():
        return base / CLOSED_BY_SWITCH
    return Path(tempfile.gettempdir()) / f'{CLOSED_BY_SWITCH}_{uid}'


# run_station.sh's flag for the loading screen at once, before the
# stack it starts first (ui/early_splash.py): the user, 2026-12-01, for
# some sign that switch 2 had done anything.
SPLASH_FLAG = '--splash'


# The window switch 2's station starts in, as the desktop icon's
# Terminal=true gives it one (GNOME Terminal on the OptiPlex: the journal's
# app-org.gnome.Terminal slice; x-terminal-emulator there is Terminator).
# The user, 2026-12-01, wanted "the little startup terminal" back.
TERMINAL = 'gnome-terminal'


def station_command(station_script: str, terminal=None):
    """What switch 2 runs to start the station, or None with no script.

    In `terminal`'s window when one is given, as the icon's: the start's
    lines to watch, Ctrl-C to close it, and a failed start's reason held
    until Enter (run_station.sh's hold_window, which holds only on a
    terminal). STARTED_ENV goes on the command line as well as in the
    environment node.py gives it: the window's program is started by the
    terminal's server, whose environment is not this one's.
    """
    if not station_script:
        return None
    command = ['env', f'{STARTED_ENV}=1', station_script, SPLASH_FLAG]
    if terminal:
        workspace = Path(station_script).resolve().parent.parent
        return [terminal, f'--working-directory={workspace}', '--', *command]
    return command


class StationStarts:
    """Switch 2's start: in a terminal window, and straight if none opens.

    The terminal's client exits once it has asked for its window, 0 if
    the window opened. Anything else, and the station is started without
    a window, as it was before 2026-12-01: a switch must never do nothing
    for want of a terminal.
    """

    def __init__(self, in_terminal, straight, launch, say):
        self._in_terminal = in_terminal       # a command, or None: no terminal here
        self._straight = straight
        self._launch = launch                 # command -> a Popen, or None if it failed
        self._say = say
        self._client = None

    def start(self) -> None:
        self._client = None
        if self._in_terminal:
            self._client = self._launch(self._in_terminal)
            if self._client is not None:
                return
            self._say('the terminal could not be started: starting the station without one')
        self._launch(self._straight)

    def check(self) -> None:
        """At each look at the station: a terminal that failed, and the
        station is started straight."""
        if self._client is None:
            return
        code = self._client.poll()
        if code is None:
            return
        self._client = None
        if code != 0:
            self._say(f'the terminal did not open (exit {code}): '
                      'starting the station without one')
            self._launch(self._straight)


class Keeper:
    """Switches 1 and 2 in, what this computer should do out."""

    def __init__(self, hold_s=OFF_HOLD_S):
        self._hold = hold_s
        self._counted = {}            # switch -> position as counted, after the hold
        self._off_since = {}          # switch -> when it went off, while held
        self._wanted = None           # both on: the station wanted
        self._screens = None          # switch 2 as last counted; None not yet
        self._power_was_on = False
        self.powering_off = False
        self._screens_off_due = False
        self._powered_off = False
        self._was_running = False

    def _count(self, number, raw, now):
        """Where switch `number` counts as being: on at once; off once it
        has stayed off OFF_HOLD_S, if it was on (a flick is not a turn)."""
        if raw is None:
            return None
        if raw or self._counted.get(number) is not True:
            self._off_since.pop(number, None)
            self._counted[number] = bool(raw)
            return bool(raw)
        since = self._off_since.setdefault(number, now)
        if now - since < self._hold:
            return True
        del self._off_since[number]
        self._counted[number] = False
        return False

    def step(self, switches: dict, station_running: bool, now: float = 0.0,
             asked: bool = False, closed_by_switch: bool = False) -> list:
        """One panel line's switches (number -> on), whether the station
        runs, the time, the Pi's `asked`, and whether the GUI left
        closed_by_switch_path(): the actions due now, in order."""
        out = []
        first_power = 1 not in self._counted
        power = self._count(1, switches.get(1), now)
        screens = self._count(2, switches.get(2), now)
        # Turned on and off again while this computer could not see it,
        # the Pi says: a turn to off all the same.
        if first_power and power is False and asked:
            self._power_was_on = True

        wanted = bool(screens) and power is not False
        if wanted and self._wanted is not True:
            out.append(MONITORS_ON)
            if not station_running:
                out.append(START_STATION)
            self._screens_off_due = False
        elif screens is False and self._screens is True:
            self._screens_off_due = True
        self._wanted = wanted
        if screens is not None:
            self._screens = bool(screens)

        if power:
            self._power_was_on = True
            self.powering_off = False
        elif power is False and self._power_was_on:
            self._power_was_on = False
            self.powering_off = True

        reopen = False
        if station_running:
            self._was_running = True
        elif self._was_running:
            self._was_running = False
            reopen = closed_by_switch

        if not station_running:
            if self._screens_off_due:
                self._screens_off_due = False
                out.append(MONITORS_OFF)
            if self.powering_off:
                if not self._powered_off:
                    self._powered_off = True
                    out.append(POWER_OFF)
            elif reopen and wanted:
                out.append(START_STATION)
        return out
