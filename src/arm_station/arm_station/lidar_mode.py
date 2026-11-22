"""How the lidar scans: Manual, Semi-auto or Automatic (D-054).

The lidar reads well only while the arm holds still (the operator: "it seems
that you need to move slightly, and then stop"), and the cloud builder keeps
only scans taken still (arm_lidar/cloud_builder.py), whichever mode. The
three modes differ only in who does the stopping:

- **Manual**: the operator. The panel drives normally; stop, and the scans
  that follow are kept.
- **Semi-auto**: the station. A held direction is let through for
  STEP_MOVE_S, then held back for STEP_PAUSE_S, and again, for as long as it
  is held: move, stop, scan, move (StepGate, D-031's Step & scan). Let go
  and the cycle starts over, so the next push moves at once.
- **Automatic**: the arm. SCAN THE ROOM presses /joy's lidar_scan, and
  cartesian_teleop's SCAN stands the arm up and turns its wrist in steps,
  holding still at each (arm_teleop, _tick_scan). The panel drives as in
  Manual otherwise.

The gate works on the /joy frame the panel sends, axes only: buttons (PARK,
Go home, a mode change) always pass. It is the station's own input, not a
second publisher: invariant 4 holds, /joy has one writer.

The choice is one word in ~/.config/arm_station/lidar_scan_mode, manual,
semi or auto, remembered between restarts. Before D-054 it was the Step &
scan box's on or off in lidar_step_mode; that file is still read when the
new one is missing, on as semi and off as manual, so nobody's setting is
lost.

**How many sweeps the cloud remembers** (D-078) is the same menu's second
choice: every sweep, as before, or only the last 10, 50 or 200, where a
sweep is one turn of the lidar that the cloud builder kept. It goes to the
builder latched, on /station/lidar/keep_sweeps, and is one number in
~/.config/arm_station/lidar_keep_sweeps, 0 for every sweep.
"""

import os
from pathlib import Path

# ESTIMATED, both. A step long enough to see the arm move at the panel's
# speeds; a pause covering cloud_builder's still_s (0.5 s), one revolution
# (0.1 s) and the arm settling after the command stops. Retune by watching.
STEP_MOVE_S = 0.4
STEP_PAUSE_S = 1.0
# An axis smaller than this is a stick at rest, not a push.
AXIS_DEADZONE = 0.05


class StepGate:
    """Cuts held motion into move-then-hold steps. No Qt, no ROS."""

    def __init__(self, move_s=STEP_MOVE_S, pause_s=STEP_PAUSE_S,
                 deadzone=AXIS_DEADZONE):
        """Start with nothing held."""
        self.move_s = move_s
        self.pause_s = pause_s
        self.deadzone = deadzone
        self.started = None

    def apply(self, axes, now):
        """Return the axes to send at `now` (seconds, any steady clock)."""
        axes = list(axes)
        if not any(abs(a) > self.deadzone for a in axes):
            self.started = None
            return axes
        if self.started is None:
            self.started = now
        phase = (now - self.started) % (self.move_s + self.pause_s)
        if phase < self.move_s:
            return axes
        return [0.0] * len(axes)

    def moving(self, now):
        """Return True while a held push is in its moving part."""
        if self.started is None:
            return False
        return (now - self.started) % (self.move_s + self.pause_s) < self.move_s


SCAN_MANUAL = 'manual'
SCAN_SEMI = 'semi'
SCAN_AUTO = 'auto'
SCAN_MODES = (SCAN_MANUAL, SCAN_SEMI, SCAN_AUTO)
# Step & scan was on by default (D-031), so the default is still the station
# stopping the arm for you.
DEFAULT_SCAN_MODE = SCAN_SEMI


def _config(config_home=None) -> Path:
    base = config_home or os.environ.get('XDG_CONFIG_HOME') \
        or str(Path.home() / '.config')
    return Path(base) / 'arm_station'


def scan_mode_file(config_home=None) -> Path:
    """Return where the choice is kept."""
    return _config(config_home) / 'lidar_scan_mode'


def old_step_mode_file(config_home=None) -> Path:
    """Return where D-031's Step & scan box kept its on or off."""
    return _config(config_home) / 'lidar_step_mode'


def read_scan_mode(config_home=None) -> str:
    """Return the saved mode: the new file, else the old box's, else semi."""
    try:
        word = scan_mode_file(config_home).read_text(encoding='utf-8').strip()
        if word in SCAN_MODES:
            return word
    except OSError:
        pass
    try:
        old = old_step_mode_file(config_home).read_text(encoding='utf-8').strip()
    except OSError:
        return DEFAULT_SCAN_MODE
    return SCAN_MANUAL if old == 'off' else SCAN_SEMI


def save_scan_mode(mode, config_home=None) -> None:
    """Save the choice, all at once. An unknown mode is refused."""
    if mode not in SCAN_MODES:
        raise ValueError(f'not a scan mode: {mode!r}')
    path = scan_mode_file(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(mode + '\n', encoding='utf-8')
    os.replace(tmp, path)


# How many sweeps the cloud remembers (D-078). A sweep is one scan, a turn
# of the lidar at 10 Hz, and only the ones the cloud builder keeps count:
# taken still, recording. The counts are ESTIMATED, chosen and not tuned,
# from the hold times: Semi-auto's 1.0 s pause less the builder's 0.5 s
# still_s keeps about 5 sweeps a stop (worked out, not measured), so 10 is
# the last stop or two, 50 the last ten or so, 200 most of a SCAN THE
# ROOM's 61 stops.
KEEP_EVERY_SWEEP = 0
KEEP_SWEEPS = (KEEP_EVERY_SWEEP, 10, 50, 200)
DEFAULT_KEEP_SWEEPS = KEEP_EVERY_SWEEP


def keep_sweeps_file(config_home=None) -> Path:
    """Return where the number of sweeps kept is kept."""
    return _config(config_home) / 'lidar_keep_sweeps'


def read_keep_sweeps(config_home=None) -> int:
    """Return the saved count, or every sweep for no file or a strange one."""
    try:
        word = keep_sweeps_file(config_home).read_text(encoding='utf-8').strip()
    except OSError:
        return DEFAULT_KEEP_SWEEPS
    try:
        sweeps = int(word)
    except ValueError:
        return DEFAULT_KEEP_SWEEPS
    return sweeps if sweeps in KEEP_SWEEPS else DEFAULT_KEEP_SWEEPS


def save_keep_sweeps(sweeps, config_home=None) -> None:
    """Save the count, all at once. One not offered is refused."""
    if sweeps not in KEEP_SWEEPS or isinstance(sweeps, bool):
        raise ValueError(f'not a sweep count offered: {sweeps!r}')
    path = keep_sweeps_file(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(f'{int(sweeps)}\n', encoding='utf-8')
    os.replace(tmp, path)
