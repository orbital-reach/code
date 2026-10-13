"""Step & scan: the arm moves in short steps and holds still between them (D-031).

With the lidar on the flange, the cloud builder keeps only scans taken while
the arm holds still (arm_lidar/cloud_builder.py), and the arm's motion is not
smooth enough yet to trust scans taken on the move (the operator,
2026-10-12). So in step mode a held direction is let through for STEP_MOVE_S,
then held back for STEP_PAUSE_S, and again, for as long as it is held:
move, stop, scan, move. Let go and the cycle starts over, so the next push
moves at once.

The gate works on the /joy frame the panel sends, axes only: buttons (PARK,
Go home, a mode change) always pass. It is the station's own input, not a
second publisher: invariant 4 holds, /joy has one writer.

The checkbox's choice is one word in ~/.config/arm_station/lidar_step_mode,
on or off, remembered between restarts. With the box off, the cloud builder
keeps every scan with a fresh pose instead, and the panel drives normally;
/station/lidar/step_mode tells it which.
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


def step_mode_file(config_home=None) -> Path:
    """Return where the checkbox's choice is kept."""
    base = config_home or os.environ.get('XDG_CONFIG_HOME') \
        or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / 'lidar_step_mode'


def read_step_mode(config_home=None) -> bool:
    """Return the saved choice; step mode ON unless it says off."""
    try:
        word = step_mode_file(config_home).read_text(encoding='utf-8').strip()
    except OSError:
        return True
    return word != 'off'


def save_step_mode(on, config_home=None) -> None:
    """Save the choice, all at once."""
    path = step_mode_file(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(('on' if on else 'off') + '\n', encoding='utf-8')
    os.replace(tmp, path)
