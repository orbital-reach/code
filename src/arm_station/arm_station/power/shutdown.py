"""SHUT DOWN: the real arm off, then the cameras, then the lights, then it closes.

No Qt and no ROS: the order, and what counts as done, with the requests and
the clock handed in. `ui/shutdown_page.py` draws it; the shell feeds it the two
power nodes' reports and closes the station when it is done. D-025.

**Nothing here switches anything.** It asks arm_power and camera_pi_power,
exactly as TURN ARM OFF does, and judges only by their reports. Every rule
those nodes keep - never cut a computer that answers, nor one that is silent
on a live plug - holds unchanged, because they are the ones keeping it. The
arm is switched off where it is, as TURN ARM OFF does: nothing parks it
first (D-043), so the confirmation warns that it may fall.

**One device at a time, the arm first.** Both plugs go through the same
chip-tool and its state files, and whether two chip-tool runs at once can
share them has not been tried. The arm goes first because it is the one a
person has to watch: it goes limp where it stands.

**A run is judged by the node's own run, not by its monitor.** A device
counts as off only after it reported working on the request and then OFF; a
camera Pi that merely stopped answering ping is not a shut-down one.

**A failure stops the run where it stands.** The station stays open and says
what failed; the operator can go back to it, or close it anyway. Going on to
the cameras after the arm failed would leave someone sorting the arm out with
the cameras dark.

**A busy node is waited for, or forced (D-051).** SHUT DOWN is never
greyed out. A node part way through something else would ignore a plain
request, so a plain run holds that device until its node finishes, then
asks. A forced run asks each node for its forced off instead, which
interrupts what it is doing and cuts the plug even where a plain off would
refuse to (the node's force_off says what it still tries first), and goes on
past a failure to the next device.

**The room's lights go last** (D-030), so the room stays lit while the arm
switches off. They are in the run only where lights.toml names their plug: the
shell feeds their reports only then, and no report means not on this machine.

**A device already off, or not on this machine, is skipped.** With neither,
SHUT DOWN just closes the station: on the simulator, and with `--no-ros`.
"""

import time

from arm_station.lights import plan as lights
from arm_station.power import arm_sequence as arm
from arm_station.power import sequence as camera

ARM = 'arm'
CAMERAS = 'cameras'
LIGHTS = 'lights'
ORDER = (ARM, CAMERAS, LIGHTS)

# Where each device stands in a run, for the page to draw.
WAITING = 'WAITING'      # its turn has not come
HOLDING = 'HOLDING'      # its turn came while its node was busy: asked once it finishes (D-051)
SWITCHING = 'SWITCHING'  # asked; its node's state says how far it has got
OFF = 'OFF'              # its node ran the request and reported OFF
SKIPPED = 'SKIPPED'      # already off when its turn came
FAILED = 'FAILED'        # its node reported a failure, or stopped answering

# The failure recorded when a node never took up the request, or stopped
# reporting part way. The rest are the nodes' own FAILED_* codes.
NO_ANSWER = 'NO_ANSWER'

# Each node's words for off, for working on something, and for failing.
_OFF = {ARM: arm.OFF, CAMERAS: camera.OFF, LIGHTS: lights.OFF}
_WORKING = {ARM: arm.BUSY, CAMERAS: camera.BUSY, LIGHTS: lights.BUSY}
_FAILED = {ARM: arm.FAILED, CAMERAS: camera.FAILED, LIGHTS: lights.FAILED}
_UNKNOWN = {ARM: arm.UNKNOWN, CAMERAS: camera.UNKNOWN, LIGHTS: lights.UNKNOWN}

# How long a node has to take the request up. Both report a working state
# the moment they start (arm_power CHECKING, camera_pi_power STOPPING), so
# this only covers the request and the report crossing the graph.
ANSWER_S = 15.0

# Longer than each node's own worst case - every ping, ssh, chip-tool call
# and stack swap running to its timeout - so that this fires only for a node
# that stopped reporting part way. test_station_shutdown.py holds both above
# that worst case. A normal run takes far less: the arm's OFF took 66 s on
# 2026-10-12 (D-024). A device HOLDING waits as long, for the node's own run
# to end: that run has the same worst case.
LIMIT_S = {ARM: 900.0, CAMERAS: 420.0, LIGHTS: 300.0}

# A forced device's limit (D-051): longer than its node's force_off worst
# case, including the one blocking call it may have to finish first.
# test_station_shutdown.py holds them above it. After it the run goes on
# to the next device: a force never stops at one.
FORCE_LIMIT_S = {ARM: 600.0, CAMERAS: 480.0, LIGHTS: 360.0}


class StationShutdown:
    """One SHUT DOWN at a time. Call `reported` with every report from either
    node, and `check` about once a second while `running`.

    Two kinds of run (D-051). A plain one asks each device as its node
    allows: a node busy with something else when its turn comes is HOLDING,
    asked the moment it finishes, and the first failure stops the run. A
    forced one asks each node to force its device off, busy or not, and
    goes on past a failure, so as much as can be is off.
    """

    def __init__(self, ask, now=time.monotonic, force=None):
        """`ask` maps ARM, CAMERAS and LIGHTS to a callable that asks for it
        off; `force` the same for a forced off. A device with no forced
        request of its own is asked the plain way."""
        self._ask = dict(ask)
        self._force = dict(force or {})
        self._now = now
        self._reports = dict.fromkeys(ORDER)
        self._phases = {}
        self._failures = {}
        self._step = None
        self._asked_at = None
        self._answered = False
        self.forced = False
        self.finished = False

    # --- what the nodes say ---------------------------------------------------

    def reported(self, device, state) -> None:
        self._reports[device] = state
        if device != self._step:
            return
        if self._phases.get(device) == HOLDING:
            if state == _OFF[device]:
                self._phases[device] = SKIPPED
                self._next()
            elif not self._busy(device):
                self._ask_now(device)
            return
        if self.forced:
            # A forced run takes OFF however it got there, and a failure
            # only for the device: its own run may have been busy and said
            # nothing new when the force took over.
            if state == _OFF[device]:
                self._phases[device] = OFF
                self._next()
            elif state in _FAILED[device]:
                self._fail(state)
            return
        if state in _WORKING[device]:
            self._answered = True
        elif self._answered and state == _OFF[device]:
            self._phases[device] = OFF
            self._next()
        elif self._answered and state in _FAILED[device]:
            self._fail(state)

    def report(self, device):
        """The node's last report, or None: no such node on this machine."""
        return self._reports[device]

    def blockers(self) -> tuple:
        """The devices whose node is busy, or has not looked yet: a plain
        run would have to wait for them. In ORDER."""
        return tuple(d for d in ORDER if self._busy(d))

    def _busy(self, device) -> bool:
        state = self._reports[device]
        return state in _WORKING[device] or state == _UNKNOWN[device]

    # --- the run --------------------------------------------------------------

    @property
    def failure(self):
        """(device, state) of the first failure, or None."""
        for device in ORDER:
            if device in self._failures:
                return device, self._failures[device]
        return None

    def failed_state(self, device):
        """What `device` failed with, or None."""
        return self._failures.get(device)

    @property
    def running(self) -> bool:
        if not self._phases or self.finished:
            return False
        return self.forced or not self._failures

    def can_start(self) -> bool:
        """Whenever no run is under way: one that has to wait says so."""
        return not self._phases

    def plan(self) -> tuple:
        """The devices a SHUT DOWN now would switch off, in order."""
        return tuple(d for d in ORDER
                     if self._reports[d] is not None
                     and self._reports[d] != _OFF[d])

    def plan_left(self) -> tuple:
        """The devices of the run under way not yet off, in order."""
        return tuple(d for d in ORDER
                     if self._phases.get(d) not in (None, OFF, SKIPPED))

    def phase(self, device):
        """Where `device` stands in the run, or None if it is not in it."""
        return self._phases.get(device)

    def phase_any(self) -> bool:
        """Whether a run is under way, or stopped at a failure."""
        return bool(self._phases)

    def start(self, force=False) -> bool:
        if not self.can_start():
            return False
        self._failures = {}
        self.finished = False
        self.forced = bool(force)
        self._phases = {d: WAITING for d in ORDER
                        if self._reports[d] is not None}
        self._next()
        return True

    def force(self) -> bool:
        """Turn the run under way, or the one that failed, into a forced one:
        what is not yet off is asked again, forcefully, from the first.
        False with no run to force."""
        if not self._phases or self.finished or self.forced:
            return False
        self.forced = True
        self._failures = {}
        for device, phase in self._phases.items():
            if phase not in (OFF, SKIPPED):
                self._phases[device] = WAITING
        self._step = None
        self._next()
        return True

    def check(self) -> None:
        """Give up on a node that never took the request up, or went quiet."""
        if not self.running or self._step is None:
            return
        waited = self._now() - self._asked_at
        if self.forced:
            late = waited > FORCE_LIMIT_S[self._step]
        else:
            late = ((self._phases[self._step] == SWITCHING
                     and not self._answered and waited > ANSWER_S)
                    or waited > LIMIT_S[self._step])
        if late:
            self._fail(NO_ANSWER)

    def reset(self) -> None:
        """Back to the station after a failure. Nothing is asked of anyone."""
        self._phases = {}
        self._failures = {}
        self._step = None
        self.forced = False
        self.finished = False

    def _next(self) -> None:
        for device in ORDER:
            if self._phases.get(device) != WAITING:
                continue
            if self._reports[device] == _OFF[device]:
                self._phases[device] = SKIPPED
                continue
            self._step = device
            self._asked_at = self._now()
            if not self.forced and self._busy(device):
                self._phases[device] = HOLDING
                return
            self._ask_now(device)
            return
        self._step = None
        self.finished = True

    def _ask_now(self, device) -> None:
        self._phases[device] = SWITCHING
        self._asked_at = self._now()
        self._answered = False
        ask = self._force.get(device) if self.forced else None
        (ask or self._ask[device])()

    def _fail(self, state) -> None:
        device = self._step
        self._phases[device] = FAILED
        self._failures[device] = state
        self._step = None
        if self.forced:
            self._next()
