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

- **Switch 2 turned on, or found on when this starts** (the computer has
  just booted): the screens on, then the station, unless it is running,
  with its loading screen up at once (`station_command`).
- **Switch 2 turned off**: the GUI runs SHUT DOWN itself (it reads the
  same switch); once the station has closed, the screens off.
- **Switch 1 turned off**: the GUI runs SHUT DOWN; once the station has
  closed, this computer powers off. Turned on again first, and nothing
  powers off. A station that never closes (SHUT DOWN failed, and its page
  waits for a grown-up) is never powered off under.

**It never starts the station again by itself**: closed by SHUT DOWN on
the screen with switch 2 still on, it stays closed until the switch is
turned off and on, or the icon is clicked.
"""

MONITORS_ON = 'monitors_on'
MONITORS_OFF = 'monitors_off'
START_STATION = 'start_station'
POWER_OFF = 'power_off'

# run_station.sh's flag for the loading screen at once, before the
# stack it starts first (ui/early_splash.py): the user, 2026-12-01, for
# some sign that switch 2 had done anything.
SPLASH_FLAG = '--splash'


def station_command(station_script: str):
    """What switch 2 runs to start the station, or None with no script."""
    return [station_script, SPLASH_FLAG] if station_script else None


class Keeper:
    """Switches 1 and 2 in, what this computer should do out."""

    def __init__(self):
        self._screens = None          # switch 2 as last seen; None not yet
        self._power_was_on = False
        self.powering_off = False
        self._screens_off_due = False
        self._powered_off = False

    def step(self, switches: dict, station_running: bool) -> list:
        """One panel line's switches (number -> on), and whether the station
        runs: the actions due now, in order."""
        out = []
        power, screens = switches.get(1), switches.get(2)

        if screens and self._screens is not True and power is not False:
            out.append(MONITORS_ON)
            if not station_running:
                out.append(START_STATION)
            self._screens_off_due = False
        elif screens is False and self._screens is True:
            self._screens_off_due = True
        if screens is not None:
            self._screens = bool(screens)

        if power:
            self._power_was_on = True
            self.powering_off = False
        elif power is False and self._power_was_on:
            self._power_was_on = False
            self.powering_off = True

        if not station_running:
            if self._screens_off_due:
                self._screens_off_due = False
                out.append(MONITORS_OFF)
            if self.powering_off and not self._powered_off:
                self._powered_off = True
                out.append(POWER_OFF)
        return out
