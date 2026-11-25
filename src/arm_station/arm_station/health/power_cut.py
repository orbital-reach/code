"""Telling the emergency stop's cut from a device switched off (D-080).

The trailer's emergency stop cuts the power to everything but the station
host and the control panel (the user, 2026-11-24): the arm, the camera Pi,
the lights' plug with the LED controller on it, and the router they all
talk through. Each device then stops answering the supervisor's pings
(D-046, reachability.py). When the stop is released only the camera Pi's
plug comes back on by itself; the arm's and the lights' stay off
(remote-power.md s15). Until D-080 each silence was a WARN line of its own,
and nothing said that the power had gone or how to bring it back.

**A cut is two or more devices going silent together.** Each was answering
when the watch last looked, has been silent for CONFIRM_S since, and went
silent within WINDOW_S of the others. Two and not all: a device that is not
on the stop's side would never join, and a cut is still a cut without it.

**A device the station is switching off is never part of one.** Its power
node says so before the device goes quiet: the arm's CHECKING then STOPPING
(TURN ARM OFF, SHUT DOWN), the camera Pi's CHECKING, STOPPING, WAKING and
BOOTING (SHUT DOWN, RESTART CAMERAS), the lights' POWERING_OFF and OFF
(SHUT DOWN). A silence that begins while its node says one of those is not
counted, so SHUT DOWN, which switches all three off one after another, is
never a cut.

**A cut lasts until every device in it answers again.** Then the watch says
the power is back, until the next cut. RESTART EVERYTHING (power/restart.py)
switches back on what the cut left off.

**A device never seen answering is never part of one.** A station opened
with the stop pressed in says nothing here; its opening switches each
device on as ever (D-026), and fails where a plug cannot be read.

No ROS, no Qt, no I/O: the supervisor feeds it what it pings and what the
power nodes report, and the clock.
"""

from dataclasses import dataclass
import time

from arm_station.lights import plan as lights_plan
from arm_station.power import arm_sequence
from arm_station.power import sequence as camera_sequence

# The devices the supervisor pings, by its names (assessment.DEVICE_LINES),
# in the order a cut lists them.
DEVICES = ('arm', 'camera_pi', 'lights')

# How close together the devices must go silent. A cut lands between two of
# a device's pings, and Reachability pings the devices one after another,
# then waits PING_PERIOD_S (5 s): each silent one adds up to PING_TIMEOUT_S
# (1 s) to the round. So devices cut at one instant are first seen silent up
# to about 8 s apart with three of them. ESTIMATED from the code; not
# measured on a real cut.
WINDOW_S = 15.0

# How long each must have stayed silent: at least two of its pings
# unanswered, by the same arithmetic (pings at most about 8 s apart), so one
# missed ping on two devices at once is not a cut. ESTIMATED from the code,
# as WINDOW_S is.
CONFIRM_S = 10.0

# What each device's power node reports while the station is switching that
# device off or restarting it.
ON_PURPOSE = {
    'arm': frozenset({arm_sequence.CHECKING, arm_sequence.STOPPING}),
    'camera_pi': frozenset({camera_sequence.CHECKING, camera_sequence.STOPPING,
                            camera_sequence.WAKING, camera_sequence.BOOTING}),
    'lights': frozenset({lights_plan.POWERING_OFF, lights_plan.OFF,
                         lights_plan.FAILED_OFF}),
}


def on_purpose(states: dict) -> frozenset:
    """The devices whose power node says the station is switching them off.

    `states` is device name -> the node's last report, or None if none yet.
    """
    return frozenset(name for name, state in states.items()
                     if state in ON_PURPOSE.get(name, ()))


@dataclass(frozen=True)
class PowerCut:
    devices: tuple
    """The devices that went silent together, in DEVICES order."""
    off: tuple
    """Of those, the ones not answering yet."""
    at: float
    """When it was seen, by the wall clock. It names the cut: the GUI's NOT
    NOW lasts for this cut and not the next."""


class PowerCutWatch:

    def __init__(self, window_s=WINDOW_S, confirm_s=CONFIRM_S, wall=time.time):
        self._window_s = window_s
        self._confirm_s = confirm_s
        self._wall = wall
        self._up = {}          # name -> its answer when last looked at
        self._fell = {}        # name -> when it went silent, not on purpose
        self._cut = None       # names in the cut, while one lasts
        self._cut_from = None  # the earliest of their silences
        self._cut_at = None
        self.back = False
        """A cut has been seen, and every device in it answers again."""

    def update(self, now: float, answers: dict, purposeful=frozenset()):
        """Fold in one look. Returns the cut while one lasts, else None.

        `now` is a monotonic clock in seconds; `answers` is device name ->
        whether its last ping was answered, for each device pinged so far;
        `purposeful` is on_purpose() of the power nodes' reports.
        """
        for name, up in answers.items():
            if up:
                self._fell.pop(name, None)
            elif self._up.get(name) is True and name not in purposeful:
                self._fell[name] = now
            self._up[name] = bool(up)

        if self._cut is None:
            together = self._together(now)
            if len(together) >= 2:
                self._cut = set(together)
                self._cut_from = min(together.values())
                self._cut_at = self._wall()
                self.back = False
        else:
            # One whose silence is confirmed later, from the same few
            # seconds, joins it. One silent since long before does not.
            for name, fell in self._fell.items():
                if (abs(fell - self._cut_from) <= self._window_s
                        and now - fell >= self._confirm_s):
                    self._cut.add(name)

        if self._cut is None:
            return None
        devices = self._ordered(self._cut)
        off = tuple(name for name in devices if not self._up.get(name))
        if not off:
            self._cut = self._cut_from = self._cut_at = None
            self.back = True
            return None
        return PowerCut(devices=devices, off=off, at=self._cut_at)

    def _together(self, now) -> dict:
        """The largest set of confirmed silences within WINDOW_S of each other."""
        confirmed = {name: fell for name, fell in self._fell.items()
                     if now - fell >= self._confirm_s}
        best = {}
        for start in sorted(confirmed.values()):
            group = {name: fell for name, fell in confirmed.items()
                     if start <= fell <= start + self._window_s}
            if len(group) > len(best):
                best = group
        return best

    @staticmethod
    def _ordered(names) -> tuple:
        known = [name for name in DEVICES if name in names]
        return tuple(known + sorted(name for name in names if name not in DEVICES))
