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
control-panel.md s8 question 6). The screens are switch 1's, and switch 2
is the GUI alone (the user, 2026-12-02: "switch 2 just 'turns on' the gui
... when switch 2 is turned off, it just goes back to loading screen and
switch 1 turns everything including monitors off"; control-panel.md s16):

- **Switch 1 turned on, or found on when this starts** (the computer has
  just booted): the screens on, and the loading screen on every monitor
  (`splash_command`), which stands as long as switch 1 is on and no
  station runs. It says STANDBY until a station starts (s20).
- **Switch 2 turned on with switch 1 on**: the station, unless it is
  running. It takes the loading screen over (`station_command`'s
  `splash_pid`) and ends it once its windows are up.
- **Switch 2 turned off**: the GUI runs SHUT DOWN itself (it reads the
  same switch); once the station has closed, the loading screen again.
- **Switch 1 turned off**: the GUI runs SHUT DOWN; once the station has
  closed (or at once, with none running), the loading screen goes, the
  screens off, and this computer powers off once their command has
  finished (`power_off_after`). Turned on again first, and nothing
  powers off. A station that never closes (SHUT DOWN failed, and its page
  waits for a grown-up) is never powered off under.
- **No switch 1 in the wiring at all** (`panel.yaml` names no
  `switch_1`): the screens are switch 2's, as they were before
  2026-12-02. A Pi that does not read its wake pin is not this: its
  lines read as switch 1 on (wiring.py).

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

**It stops when the desktop session that started it ends** (`ParentWatch`):
a logout leaves no keeper behind to take the panel's one connection from
the next login's (control-panel.md s18).
"""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

MONITORS_ON = 'monitors_on'
MONITORS_OFF = 'monitors_off'
SHOW_SPLASH = 'show_splash'
START_STATION = 'start_station'
END_SPLASH = 'end_splash'
POWER_OFF = 'power_off'

# The loading screen this asked for and did not get (no display yet, or it
# died) is asked for again this long after, not on every panel line.
# CHOSEN, not measured.
SPLASH_RETRY_S = 10.0

# How long the power-off waits for the screens' command (scripts/monitors.sh,
# ddcutil over every monitor, with retries) before it goes anyway: started
# beside it, the power-off would stop the session, and the command with it,
# before the monitors had heard. ESTIMATED, not measured on the OptiPlex.
SCREENS_OFF_WAIT_S = 20.0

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


class ParentWatch:
    """Whether the program that started this one has gone.

    panel_keeper's parent is the desktop session (gnome-session runs the
    autostart entry, and run_panel_keeper.sh execs the keeper). On
    2026-12-02 a keeper outlived the user's logout, its parent then the
    user's systemd, and it and the next login's keeper took the panel's
    one connection from each other every 2 s (control-panel.md s18). A
    keeper started by something that stays (`systemd-run --user`) never
    sees it go.
    """

    def __init__(self, getppid=os.getppid):
        self._getppid = getppid
        self.parent = getppid()

    def gone(self) -> bool:
        return self._getppid() != self.parent


# Whether a station runs on this computer, from /proc (moved here from
# panel/node.py on 2026-12-02, so ui/early_splash.py, which has no rclpy,
# can ask too: control-panel.md s20).
STATION_SCRIPT_NAME = 'run_station.sh'
# The station's GUI, by its entry point's name (`ps -C station`).
STATION_PROCESS = 'station'


def script_running(name=STATION_SCRIPT_NAME, proc=Path('/proc')) -> bool:
    """Whether a process of that name runs: by /proc/<pid>/comm, the
    process's own name, never a pattern over command lines (CLAUDE.md:
    a pattern matches its own shell).

    A zombie does not count. One that has exited keeps its comm until its
    parent waits on it: the station panel_keeper started, closed, kept
    the computer from ever powering off in the first end-to-end run
    (2026-11-18), until this looked at the state as well.
    """
    for comm in proc.glob('[0-9]*/comm'):
        try:
            if comm.read_text().strip() != name[:15]:
                continue
        except OSError:
            continue
        if _not_a_zombie(comm.parent):
            return True
    return False


def _not_a_zombie(pid_dir: Path) -> bool:
    try:
        stat = (pid_dir / 'stat').read_text()
    except OSError:
        return False
    # "pid (comm) state ...": the comm may hold spaces and brackets.
    return stat.rsplit(')', 1)[-1].split()[:1] != ['Z']


SHELLS = ('bash', 'sh', 'dash')


def launcher_running(script=STATION_SCRIPT_NAME, proc=Path('/proc')) -> bool:
    """Whether run_station.sh runs, by its arguments: `bash <path>/run_station.sh ...`.

    Its comm is `bash`, not its own name: its `#!/usr/bin/env bash` has
    env exec bash last, and a process is named after the last program it
    exec'd (ps on the OptiPlex, 2026-12-01). script_running never found
    it, and a keeper restarted under a running station, before the
    station's topics were discovered, started a second station beside
    it (control-panel.md s14). The script must be the shell's first
    argument exactly, never a pattern: a shell whose own command line
    only names the script (`bash -c '... run_station.sh'`) has `-c` there.
    """
    for cmdline in proc.glob('[0-9]*/cmdline'):
        try:
            args = cmdline.read_bytes().split(b'\0')
        except OSError:
            continue
        if (len(args) >= 2 and Path(os.fsdecode(args[0])).name in SHELLS
                and Path(os.fsdecode(args[1])).name == script
                and _not_a_zombie(cmdline.parent)):
            return True
    return False


def station_here(proc=Path('/proc')) -> bool:
    """Whether a station runs on this computer, whatever started it:
    its launcher, by its arguments or (a direct shebang) its name, or the
    GUI itself. From /proc, so it answers at once, where the station's
    topics take a moment to be discovered after this starts."""
    return (launcher_running(proc=proc) or script_running(proc=proc)
            or script_running(STATION_PROCESS, proc))


# run_station.sh's flag for the loading screen at once, before the
# stack it starts first (ui/early_splash.py): the user, 2026-12-01, for
# some sign that switch 2 had done anything.
SPLASH_FLAG = '--splash'


# The window switch 2's station starts in, as the desktop icon's
# Terminal=true gives it one (GNOME Terminal on the OptiPlex: the journal's
# app-org.gnome.Terminal slice; x-terminal-emulator there is Terminator).
# The user, 2026-12-01, wanted "the little startup terminal" back.
TERMINAL = 'gnome-terminal'


# The variable that names a loading screen already up, for run_station.sh
# to take over rather than start its own, and for the station to end:
# ui/early_splash.py's ENV_PID, kept here as a string, as that module
# imports Qt and this one must not.
SPLASH_PID_ENV = 'ARM_STATION_SPLASH_PID'
SPLASH_MODULE = 'arm_station.ui.early_splash'


def splash_command(keeper_pid: int, python=sys.executable):
    """The standing loading screen switch 1 puts up (control-panel.md s16).

    From this keeper's own install, as it runs. `--parent` is this keeper,
    so a keeper that stops takes its loading screen with it, and the next
    one puts up its own. `--standby`: it says STANDBY until a station
    starts, and Loading Program... from then (control-panel.md s20).
    """
    return [python, '-m', SPLASH_MODULE, '--parent', str(keeper_pid), '--standby']


def station_command(station_script: str, terminal=None, splash_pid=None):
    """What switch 2 runs to start the station, or None with no script.

    In `terminal`'s window when one is given, as the icon's: the start's
    lines to watch, Ctrl-C to close it, and a failed start's reason held
    until Enter (run_station.sh's hold_window, which holds only on a
    terminal). STARTED_ENV goes on the command line as well as in the
    environment node.py gives it: the window's program is started by the
    terminal's server, whose environment is not this one's. `splash_pid`,
    the loading screen up since switch 1, the same way: run_station.sh
    takes it over, and the station ends it once its windows are up.
    """
    if not station_script:
        return None
    command = ['env', f'{STARTED_ENV}=1']
    if splash_pid:
        command.append(f'{SPLASH_PID_ENV}={int(splash_pid)}')
    command += [station_script, SPLASH_FLAG]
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

    def __init__(self, command, terminal, launch, say):
        self._command = command               # (terminal or None, splash_pid) -> a command
        self._terminal = terminal             # None: no terminal here
        self._launch = launch                 # command -> a Popen, or None if it failed
        self._say = say
        self._client = None
        self._straight = None

    def start(self, splash_pid=None) -> None:
        """Start the station, handing it the loading screen `splash_pid`
        names, if one is up."""
        self._client = None
        self._straight = self._command(None, splash_pid)
        if self._terminal:
            self._client = self._launch(self._command(self._terminal, splash_pid))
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
        self._lit = None              # the screens as last counted: switch 1's, else switch 2's
        self._splash_at = None        # when the loading screen was last asked for, while wanted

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
             asked: bool = False, closed_by_switch: bool = False,
             splash_up: bool = False) -> list:
        """One panel line's switches (number -> on), whether the station
        runs, the time, the Pi's `asked`, whether the GUI left
        closed_by_switch_path(), and whether the loading screen this asked
        for is still up: the actions due now, in this order: MONITORS_ON,
        SHOW_SPLASH, START_STATION, END_SPLASH, MONITORS_OFF, POWER_OFF."""
        on_now, off_now = [], []
        first_power = 1 not in self._counted
        power = self._count(1, switches.get(1), now)
        screens = self._count(2, switches.get(2), now)
        # Turned on and off again while this computer could not see it,
        # the Pi says: a turn to off all the same.
        if first_power and power is False and asked:
            self._power_was_on = True

        # The screens are switch 1's (control-panel.md s16); switch 2's
        # only where the wiring has no switch 1.
        lit = power if power is not None else screens
        wanted = bool(screens) and power is not False
        start = wanted and self._wanted is not True
        # On with switch 1, and again at each start of the station: a
        # monitor the desktop blanked while the loading screen stood
        # wakes for it.
        if (lit and self._lit is not True) or start:
            on_now.append(MONITORS_ON)
        if lit:
            self._screens_off_due = False
        elif lit is False and self._lit is True:
            self._screens_off_due = True
        if lit is not None:
            self._lit = bool(lit)
        if start:
            if not station_running:
                on_now.append(START_STATION)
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
            if self.powering_off:
                if not self._powered_off:
                    self._powered_off = True
                    self._screens_off_due = False
                    off_now += [END_SPLASH, MONITORS_OFF, POWER_OFF]
            elif self._screens_off_due:
                self._screens_off_due = False
                off_now += [END_SPLASH, MONITORS_OFF]
            elif reopen and wanted:
                on_now.append(START_STATION)

        # The loading screen, whenever the screens are on and no station
        # runs: from switch 1 on until switch 2's station takes it over,
        # and again once that station has closed.
        splash_wanted = (bool(lit) and not station_running and not self.powering_off
                         and not self._screens_off_due and not off_now)
        if not splash_wanted:
            self._splash_at = None
        elif not splash_up and (self._splash_at is None
                                or now - self._splash_at >= SPLASH_RETRY_S):
            self._splash_at = now
            at = on_now.index(START_STATION) if START_STATION in on_now else len(on_now)
            on_now.insert(at, SHOW_SPLASH)
        return on_now + off_now


def power_off_after(screens_off, power_off, wait_s=SCREENS_OFF_WAIT_S, say=None):
    """Power off once the screens' command has finished, or `wait_s` has
    passed: the power-off stops this session, and the command with it.

    `screens_off` is that command's Popen (None if it could not start),
    `power_off` starts the power-off. node.py runs this on a thread of its
    own, so the panel's lines go on being read meanwhile.
    """
    if screens_off is not None:
        try:
            screens_off.wait(timeout=wait_s)
        except subprocess.TimeoutExpired:
            if say is not None:
                say(f'the screens did not answer within {wait_s:.0f} s: powering off anyway')
    power_off()
