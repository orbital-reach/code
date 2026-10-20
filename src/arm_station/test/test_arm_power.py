"""Turning the myCobot on and off: the order of events, and what never happens.

The sequences run against a fake arm with a stepped clock, so none of these
sleep, ping, SSH, swap a stack or switch a plug. Every run checks the two
things that must never happen whatever the path: power cut while the arm's
computer answers, and power cut without the arm having been seen parked.
"""

import math

import pytest
from rclpy.qos import DurabilityPolicy

from arm_station.power import arm_sequence as seq
from arm_station.power.arm_power import (ArmLink, MAGNET_OFF_WAIT_S,
                                         monitored_state, PORT_CHECK,
                                         read_park_pose, REQUEST,
                                         SHUTDOWN_COMMAND, within)


class FakeArm:
    """A myCobot on a plug, its computer, and the station's arm stack.

    Times are seconds of the fake clock. `park_after` is how long after
    PARKING is reported the arm arrives (None: never); `boots_after` is from
    plug on to ping, `port_after` from ping to a usable port, `ready_after`
    from the real stack's start to active controllers.
    """

    def __init__(self, plug_on=True, plug_reads=True, up=True, stack='real',
                 parked_at_start=False, park_after=20.0, refuses=False,
                 halts_after=12.0, comes_back_after=None, boots_after=45.0,
                 port_after=40.0, swap_codes=None, ready_after=15.0,
                 failing_switches=0, at_park_when_on=True):
        self.t = 0.0
        self.plug_on = plug_on
        self.plug_reads = plug_reads
        self.up = up
        self.stack = stack
        self.parked = parked_at_start
        self.park_after = park_after
        self.refuses = refuses
        self.halts_after = halts_after
        self.comes_back_after = comes_back_after
        self.boots_after = boots_after
        self.port_after = port_after
        self.swap_codes = dict(swap_codes or {})
        self.ready_after = ready_after
        self.failing_switches = failing_switches
        self.at_park_when_on = at_park_when_on
        self.calls = []
        self.states = []
        self.cut_while_up = False
        self.cut_unparked = False
        self.seen_parked = False
        # PARKING said to an arm already at the park pose: the station
        # presses PARK, which goes HOME first, so the arm LEAVES the pose.
        self.parking_said_while_parked = False
        self._parking_from = None
        self._down_at = None
        self._up_at = None
        self._port_at = None
        self._ready_at = None
        # release_tool(): the calls made before it, and whether the arm was
        # parked then. Kept apart from `calls`, whose exact lists the older
        # tests hold.
        self.released_after = None
        self.parked_when_released = None

    # -- the report, which also starts the parking clock ------------------

    def report(self, state):
        self.states.append(state)
        if state == seq.PARKING:
            self._parking_from = self.t
            if self.parked:
                self.parking_said_while_parked = True

    # -- time ----------------------------------------------------------------

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds

    # -- the plug --------------------------------------------------------------

    def plug_is_on(self):
        self.calls.append('read')
        return self.plug_on if self.plug_reads else None

    def set_plug(self, on):
        self.calls.append('on' if on else 'off')
        if self.failing_switches:
            self.failing_switches -= 1
            return False
        if not on:
            if self.answers():
                self.cut_while_up = True
            if not self.seen_parked:
                self.cut_unparked = True
            self.up, self._up_at, self._port_at = False, None, None
        elif not self.plug_on:
            self._up_at = self.t + self.boots_after
            self.parked = self.at_park_when_on
        self.plug_on = on
        return True

    # -- the computer ------------------------------------------------------------

    def answers(self):
        if self._down_at is not None and self.t >= self._down_at:
            self.up, self._down_at = False, None
            if self.comes_back_after is not None:
                self._up_at = self.t + self.comes_back_after
        if self._up_at is not None and self.t >= self._up_at:
            self.up, self._up_at = True, None
            self._port_at = self.t + self.port_after
        return self.up

    def shutdown(self):
        self.calls.append('shutdown')
        if self.refuses:
            raise seq.ShutdownRefused('sudo: a password is required')
        self._down_at = self.t + self.halts_after

    def release_tool(self):
        self.released_after = list(self.calls)
        self.parked_when_released = self.parked

    def port_ready(self):
        if not self.answers():
            return False
        if self._port_at is None:
            return True                      # booted long ago
        return self.t >= self._port_at

    # -- the stack -----------------------------------------------------------------

    def stack_mode(self):
        return self.stack

    def swap_stack(self, mode):
        self.calls.append(f'swap:{mode}')
        code = self.swap_codes.get(mode, 0)
        if code == seq.FELL_BACK_TO_MOCK:
            self.stack = 'mock'
        elif code == 0:
            self.stack = mode
            if mode == 'real':
                self._ready_at = self.t + self.ready_after
        return code

    def arm_ready(self):
        return (self.stack == 'real' and self._ready_at is not None
                and self.t >= self._ready_at)

    def at_park(self):
        if self.stack != 'real' or not self.answers():
            return None
        if (self._parking_from is not None and self.park_after is not None
                and self.t >= self._parking_from + self.park_after):
            self.parked = True
        if self.parked:
            self.seen_parked = True
        return self.parked


def off(arm, from_screen=False):
    last = seq.turn_off(arm, arm.report, from_screen=from_screen)
    assert not arm.cut_while_up, 'power was cut while the arm computer answered'
    assert not arm.cut_unparked, 'power was cut without the arm seen parked'
    assert not arm.parking_said_while_parked, \
        'PARKING was said to a parked arm: the PARK press would lift it'
    return last


def on(arm):
    last = seq.turn_on(arm, arm.report)
    assert 'off' not in arm.calls, 'turning ON cut the power'
    return last


# --- OFF ----------------------------------------------------------------------

def test_off_parks_then_stops_the_stack_then_shuts_down_then_cuts():
    arm = FakeArm()
    assert off(arm) == seq.OFF
    assert arm.states == [seq.CHECKING, seq.PARKING, seq.STOPPING, seq.OFF]
    assert arm.calls == ['read', 'swap:mock', 'shutdown', 'off']


def test_off_lets_go_of_the_tool_once_parked_and_before_the_stack_stops():
    """The magnet's OFF needs magnet_driver, which the stack swap ends (D-037)."""
    arm = FakeArm()
    off(arm)
    assert arm.parked_when_released is True
    assert arm.released_after == ['read']        # no swap, no shutdown yet


def test_off_never_lets_go_of_the_tool_when_the_arm_never_parked():
    arm = FakeArm(park_after=None)
    assert off(arm) == seq.FAILED_NOT_PARKED
    assert arm.released_after is None


def test_the_cut_waits_for_the_halt_to_settle():
    arm = FakeArm(halts_after=12.0)
    cut_at = []
    switch = arm.set_plug

    def set_plug(on):
        if not on:
            cut_at.append(arm.t)
        return switch(on)
    arm.set_plug = set_plug
    off(arm)
    shutdown_at = 20.0                     # park_after, from PARKING at t=0
    assert cut_at[0] >= shutdown_at + 12.0 + seq.HALT_SETTLE_S


def test_an_arm_never_seen_parked_is_never_stopped():
    arm = FakeArm(park_after=None)
    assert off(arm) == seq.FAILED_NOT_PARKED
    assert arm.calls == ['read']


def test_a_computer_that_answers_again_is_never_cut():
    arm = FakeArm(comes_back_after=seq.HALT_SETTLE_S / 2)
    assert off(arm) == seq.FAILED_SHUTDOWN
    assert 'off' not in arm.calls


def test_a_computer_that_never_goes_quiet_is_never_cut():
    arm = FakeArm(halts_after=seq.STOP_TIMEOUT_S * 10)
    assert off(arm) == seq.FAILED_SHUTDOWN
    assert 'off' not in arm.calls


def test_a_refused_shutdown_cuts_nothing():
    arm = FakeArm(refuses=True)
    assert off(arm) == seq.FAILED_SHUTDOWN
    assert 'off' not in arm.calls


def test_a_stack_that_will_not_swap_stops_before_the_shutdown():
    arm = FakeArm(swap_codes={'mock': 1})
    assert off(arm) == seq.FAILED_SHUTDOWN
    assert 'shutdown' not in arm.calls and 'off' not in arm.calls


def test_an_unreadable_plug_stops_everything():
    arm = FakeArm(plug_reads=False)
    assert off(arm) == seq.FAILED_NO_PLUG
    assert arm.calls == ['read']


def test_a_plug_that_is_not_the_arms_stops_everything():
    """The computer answers with this plug OFF: it is powered from elsewhere."""
    arm = FakeArm(plug_on=False)
    assert off(arm) == seq.FAILED_NO_PLUG
    assert arm.calls == ['read']


def test_a_silent_computer_on_a_live_plug_is_never_cut():
    """Halted, hung or booting: nobody knows where the arm is."""
    arm = FakeArm(up=False)
    assert off(arm) == seq.FAILED_NOT_PARKED
    assert arm.calls == ['read']


def test_without_the_real_stack_the_arm_cannot_be_parked():
    arm = FakeArm(stack='mock')
    assert off(arm) == seq.FAILED_NOT_PARKED
    assert arm.calls == ['read']


def test_an_arm_already_off_only_makes_sure_the_station_is_on_mock():
    arm = FakeArm(plug_on=False, up=False, stack='real')
    assert off(arm) == seq.OFF
    assert arm.calls == ['read', 'swap:mock']


def test_a_plug_that_will_not_switch_off_is_tried_then_reported():
    arm = FakeArm(failing_switches=seq.PLUG_TRIES)
    assert off(arm) == seq.FAILED_NO_PLUG
    assert arm.calls.count('off') == seq.PLUG_TRIES


# --- ON ---------------------------------------------------------------------------

def test_on_powers_then_waits_for_the_port_then_starts_the_real_stack():
    arm = FakeArm(plug_on=False, up=False, stack='mock')
    assert on(arm) == seq.ON_PARKED
    assert arm.states == [seq.CHECKING, seq.STARTING, seq.CONNECTING, seq.ON_PARKED]
    assert arm.calls == ['read', 'on', 'swap:real']


def test_the_stack_starts_only_once_the_port_is_usable_and_settled():
    arm = FakeArm(plug_on=False, up=False, stack='mock', boots_after=45.0,
                  port_after=40.0)
    swap_at = []
    swap = arm.swap_stack

    def swap_stack(mode):
        swap_at.append(arm.t)
        return swap(mode)
    arm.swap_stack = swap_stack
    on(arm)
    assert swap_at[0] >= 45.0 + 40.0 + seq.PORT_SETTLE_S


def test_an_arm_not_found_parked_comes_up_as_plain_on():
    """Then the station does NOT move it home by itself."""
    arm = FakeArm(plug_on=False, up=False, stack='mock', at_park_when_on=False)
    assert on(arm) == seq.ON


def test_an_arm_already_on_and_connected_is_left_alone():
    arm = FakeArm(stack='real', parked_at_start=True)
    arm._ready_at = 0.0
    assert on(arm) == seq.ON_PARKED
    assert arm.calls == ['read']


def test_a_silent_computer_on_a_live_plug_is_waited_for_never_cut():
    arm = FakeArm(plug_on=True, up=False, stack='mock')
    arm._up_at = None                        # halted: it will never answer
    assert on(arm) == seq.FAILED_BOOT
    assert 'on' not in arm.calls


def test_a_port_that_never_opens_starts_no_stack():
    arm = FakeArm(plug_on=False, up=False, stack='mock',
                  port_after=seq.PORT_TIMEOUT_S * 10)
    assert on(arm) == seq.FAILED_BOOT
    assert not any(c.startswith('swap') for c in arm.calls)


def test_a_fallback_to_mock_is_a_failed_connection():
    arm = FakeArm(plug_on=False, up=False, stack='mock',
                  swap_codes={'real': seq.FELL_BACK_TO_MOCK})
    assert on(arm) == seq.FAILED_CONNECT


def test_controllers_that_never_come_up_are_a_failed_connection():
    arm = FakeArm(plug_on=False, up=False, stack='mock',
                  ready_after=seq.CONNECT_TIMEOUT_S * 10)
    assert on(arm) == seq.FAILED_CONNECT


def test_on_with_an_unreadable_plug_does_nothing():
    arm = FakeArm(plug_reads=False)
    assert on(arm) == seq.FAILED_NO_PLUG
    assert arm.calls == ['read']


def test_a_plug_that_will_not_switch_on_is_tried_then_reported():
    arm = FakeArm(plug_on=False, up=False, stack='mock',
                  failing_switches=seq.PLUG_TRIES)
    assert on(arm) == seq.FAILED_NO_PLUG
    assert arm.calls.count('on') == seq.PLUG_TRIES


# --- wake: the icon switches the arm on, and flies it on the screen (D-026, D-039) ---

def wake(arm):
    last = seq.wake(arm, arm.report)
    assert 'off' not in arm.calls, 'opening the station cut the power'
    assert 'swap:real' not in arm.calls, \
        'opening the station connected the real arm; only SWITCH TO REAL ARM may'
    return last


def test_wake_powers_an_arm_whose_plug_is_off_and_stays_on_the_screen():
    arm = FakeArm(plug_on=False, up=False, stack='mock')
    assert wake(arm) == seq.ON_SCREEN
    # No CHECKING: one plug read, then TURN ARM ON's power-up, short of the
    # real-arm stack.
    assert arm.states == [seq.STARTING, seq.ON_SCREEN]
    assert arm.calls == ['read', 'on']


def test_wake_waits_for_the_port_before_offering_the_real_arm():
    """SWITCH TO REAL ARM shows at ON_SCREEN: a relay started on a port still
    held by nvgetty dies (D-024's cycle-1 bug)."""
    arm = FakeArm(plug_on=False, up=False, stack='mock', boots_after=45.0,
                  port_after=40.0)
    said_at = {}
    report = arm.report

    def timed(state):
        said_at[state] = arm.t
        report(state)
    arm.report = timed
    assert seq.wake(arm, arm.report) == seq.ON_SCREEN
    assert said_at[seq.ON_SCREEN] >= 45.0 + 40.0 + seq.PORT_SETTLE_S


def test_wake_puts_an_arm_already_on_on_the_screen():
    """An arm that answers is not connected either: it rests, unflown."""
    arm = FakeArm(stack='mock')
    assert wake(arm) == seq.ON_SCREEN
    assert arm.states == [seq.ON_SCREEN]
    assert arm.calls == ['read']


def test_wake_waits_for_the_port_of_an_arm_still_starting():
    arm = FakeArm(stack='mock')
    arm._port_at = 30.0
    assert wake(arm) == seq.ON_SCREEN
    assert arm.states == [seq.STARTING, seq.ON_SCREEN]
    assert arm.t >= 30.0 + seq.PORT_SETTLE_S
    assert 'on' not in arm.calls, 'a live plug was switched'


def test_wake_leaves_a_silent_computer_on_a_live_plug_alone():
    """It may be booting, and is TURN ARM ON's, with a person watching."""
    arm = FakeArm(plug_on=True, up=False, stack='mock')
    assert wake(arm) is None
    assert arm.calls == ['read']
    assert arm.states == []


def test_wake_waits_for_the_launchers_screen_stack():
    """arm_power starts before the launcher's stack; ON_SCREEN with no
    stack yet would be relabelled OFF by the next idle check."""
    arm = FakeArm(stack='none')
    stack_mode = arm.stack_mode

    def later():
        if arm.t >= 6.0:
            arm.stack = 'mock'
        return stack_mode()
    arm.stack_mode = later
    assert wake(arm) == seq.ON_SCREEN
    assert arm.t >= 6.0


def test_wake_with_no_screen_stack_leaves_it_to_the_monitor():
    arm = FakeArm(stack='none')
    assert wake(arm) is None
    assert seq.ON_SCREEN not in arm.states
    assert arm.t >= seq.SCREEN_STACK_TIMEOUT_S


def test_wake_says_so_when_the_plug_cannot_be_read():
    arm = FakeArm(plug_reads=False, up=False, stack='mock')
    assert wake(arm) == seq.FAILED_NO_PLUG
    assert arm.calls == ['read']


def test_wake_reports_a_plug_that_will_not_switch_on():
    arm = FakeArm(plug_on=False, up=False, stack='mock',
                  failing_switches=seq.PLUG_TRIES)
    assert wake(arm) == seq.FAILED_NO_PLUG
    assert arm.calls.count('on') == seq.PLUG_TRIES
    assert 'swap:real' not in arm.calls


def test_every_reported_state_has_a_code():
    for arm, run in ((FakeArm(), off), (FakeArm(park_after=None), off),
                     (FakeArm(), screen), (FakeArm(park_after=None), screen),
                     (FakeArm(stack='mock'), real),
                     (FakeArm(refuses=True), off), (FakeArm(plug_reads=False), off),
                     (FakeArm(plug_on=False, up=False, stack='mock'), on),
                     (FakeArm(plug_on=False, up=False, stack='mock',
                              swap_codes={'real': 3}), on)):
        run(arm)
        assert set(arm.states) <= seq.STATES


# --- the node's fixed parts ---------------------------------------------------------

def test_the_request_topic_is_never_latched():
    """A latched request would switch the arm every time the node restarted."""
    assert REQUEST.durability != DurabilityPolicy.TRANSIENT_LOCAL


def test_the_park_pose_is_the_one_teleop_parks_at(tmp_path):
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / 'arm_hardware' / 'config'
           / 'mycobot_teleop.yaml')
    park = read_park_pose(src)
    assert park is not None and len(park) == 6
    degrees = [round(math.degrees(v), 2) for v in park]
    assert degrees == [-2.81, -79.89, -73.47, -21.26, 94.92, 0.43]
    assert read_park_pose(tmp_path / 'missing.yaml') is None
    (tmp_path / 'short.yaml').write_text(
        'cartesian_teleop:\n  ros__parameters:\n    park_positions: [0.0]\n')
    assert read_park_pose(tmp_path / 'short.yaml') is None


def test_with_a_gripper_the_park_pose_is_the_grippers_own(tmp_path):
    """arm_power judges 'parked' by the pose teleop parks a gripper at."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / 'arm_hardware' / 'config'
           / 'mycobot_teleop.yaml')
    park = read_park_pose(src, 'flexible_gripper')
    # joint6 was 155 until 2026-10-20: the gripper is fitted half a turn
    # from how it was drawn, and -25 rests it where 155 rested the drawing.
    assert [round(math.degrees(v), 2) for v in park] == \
        [-2.81, -79.89, -73.47, 10.0, 150.0, -25.0]
    assert read_park_pose(src, 'none') == read_park_pose(src)
    # Fitted, with no pose of its own: None, never the bare pose.
    (tmp_path / 'bare_only.yaml').write_text(
        'cartesian_teleop:\n  ros__parameters:\n'
        '    park_positions: [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]\n')
    assert read_park_pose(tmp_path / 'bare_only.yaml', 'flexible_gripper') is None


def test_within_is_every_joint():
    assert within([0.0, 0.01], [0.0, 0.0], 0.02)
    assert not within([0.0, 0.03], [0.0, 0.0], 0.02)


def test_the_commands_sent_to_the_arm_are_the_measured_ones():
    """The shutdown needs no change on the Jetson; the port check is per-user."""
    assert SHUTDOWN_COMMAND == 'sudo -n shutdown -h now'
    assert 'test -r /dev/ttyTHS1' in PORT_CHECK and 'test -w /dev/ttyTHS1' in PORT_CHECK
    # A port opened while nvgetty's getty is still on it dies when the getty
    # exits and hangs the terminal up (2026-10-12): ready means it is gone.
    assert '! systemctl is-active --quiet nvgetty' in PORT_CHECK


@pytest.mark.parametrize('state', sorted(seq.FAILED))
def test_a_failure_is_never_busy(state):
    assert state not in seq.BUSY


# --- an arm already parked (found reading the code, 2026-10-12) -----------------

def test_off_from_an_arm_already_parked_says_no_parking():
    """PARKING makes the station press PARK, and PARK goes HOME first even
    from the park pose - so it would lift the arm while this, seeing it
    parked, stopped the stack and cut the power part way up. After the icon
    wakes the arm it rests parked (D-026), so this is the usual case."""
    arm = FakeArm(parked_at_start=True)
    assert off(arm) == seq.OFF
    assert arm.states == [seq.CHECKING, seq.STOPPING, seq.OFF]
    assert arm.calls == ['read', 'swap:mock', 'shutdown', 'off']


# --- the arm on the screen while the real one is on (D-028) -----------------------

def screen(arm):
    last = seq.to_screen(arm, arm.report)
    assert 'off' not in arm.calls and 'on' not in arm.calls, 'the screen arm touched the plug'
    assert 'shutdown' not in arm.calls, 'the screen arm shut the arm down'
    assert not arm.parking_said_while_parked
    return last


def real(arm):
    last = seq.to_real(arm, arm.report)
    assert 'off' not in arm.calls and 'shutdown' not in arm.calls
    return last


def test_to_the_screen_parks_then_swaps_to_mock():
    arm = FakeArm()
    assert screen(arm) == seq.ON_SCREEN
    assert arm.states == [seq.CHECKING, seq.PARKING, seq.TO_SCREEN, seq.ON_SCREEN]
    assert arm.calls == ['swap:mock'] and arm.stack == 'mock'
    assert arm.seen_parked and arm.up


def test_to_the_screen_from_an_arm_already_parked_presses_nothing():
    arm = FakeArm(parked_at_start=True)
    assert screen(arm) == seq.ON_SCREEN
    assert arm.states == [seq.CHECKING, seq.TO_SCREEN, seq.ON_SCREEN]


def test_an_arm_never_parked_stays_the_real_one():
    arm = FakeArm(park_after=None)
    assert screen(arm) == seq.FAILED_SCREEN
    assert arm.calls == [] and arm.stack == 'real'


@pytest.mark.parametrize('kwargs', [dict(stack='mock'), dict(up=False),
                                    dict(stack='none')])
def test_no_screen_arm_without_the_real_one_connected(kwargs):
    arm = FakeArm(**kwargs)
    assert screen(arm) == seq.FAILED_SCREEN
    assert arm.calls == []


def test_a_swap_that_fails_is_a_failed_screen():
    arm = FakeArm(parked_at_start=True, swap_codes={'mock': 1})
    assert screen(arm) == seq.FAILED_SCREEN


def test_back_to_the_real_arm_is_a_fresh_stack_from_where_it_rests():
    arm = FakeArm(parked_at_start=True)
    screen(arm)
    arm.states.clear()
    assert real(arm) == seq.ON_PARKED
    assert arm.states == [seq.CONNECTING, seq.ON_PARKED]
    assert arm.calls == ['swap:mock', 'swap:real']


def test_back_to_a_silent_arm_starts_nothing():
    arm = FakeArm(stack='mock', up=False)
    assert real(arm) == seq.FAILED_CONNECT
    assert arm.calls == []


def test_back_to_the_real_arm_can_fail_to_connect():
    arm = FakeArm(stack='mock', swap_codes={'real': seq.FELL_BACK_TO_MOCK})
    assert real(arm) == seq.FAILED_CONNECT


def test_off_from_the_screen_connects_first_and_parks_nothing():
    """The arm was parked on the way to the screen, so the real stack finds
    it there, and nothing is pressed."""
    arm = FakeArm()
    screen(arm)
    arm.states.clear()
    assert off(arm, from_screen=True) == seq.OFF
    assert arm.states == [seq.CHECKING, seq.CONNECTING, seq.ON_PARKED,
                          seq.STOPPING, seq.OFF]
    assert arm.calls[-4:] == ['swap:real', 'swap:mock', 'shutdown', 'off']


def test_off_from_the_screen_that_cannot_connect_cuts_nothing():
    arm = FakeArm(parked_at_start=True, swap_codes={'real': seq.FELL_BACK_TO_MOCK})
    screen(arm)
    assert off(arm, from_screen=True) == seq.FAILED_CONNECT
    assert 'shutdown' not in arm.calls and 'off' not in arm.calls


def test_off_not_from_the_screen_still_refuses_without_the_real_stack():
    arm = FakeArm(stack='mock')
    assert off(arm) == seq.FAILED_NOT_PARKED
    assert 'swap:real' not in arm.calls


@pytest.mark.parametrize('screen_flag, stack, answers, expected', [
    (False, 'real', True, seq.ON),
    (True, 'real', True, seq.ON),
    (True, 'mock', True, seq.ON_SCREEN),
    (False, 'mock', True, seq.OFF),       # e.g. a failed connect: not the screen
    (True, 'mock', False, seq.OFF),       # the arm went away
    (True, 'none', True, seq.OFF),
    (False, 'real', False, seq.OFF),
])
def test_what_an_idle_node_reports(screen_flag, stack, answers, expected):
    """Without remembering the screen, a mock stack beside a live arm reads
    as OFF within one check, and the station offers to turn on an arm that
    is on."""
    assert monitored_state(screen_flag, stack, answers) == expected


def test_the_screen_arm_counts_as_powered_but_not_connected():
    assert seq.ON_SCREEN in seq.POWERED and seq.ON_SCREEN not in seq.CONNECTED
    assert seq.TO_SCREEN in seq.BUSY and seq.FAILED_SCREEN in seq.FAILED


# --- changing the tool on the flange (D-031) ---------------------------------

def tool_change(arm, screen=False):
    return seq.change_tool(arm, arm.report, screen=screen)


def test_a_tool_change_on_the_real_arm_restarts_the_real_stack():
    arm = FakeArm(stack='real', parked_at_start=True)
    assert tool_change(arm) == seq.ON_PARKED
    assert arm.calls == ['swap:real']
    assert arm.states == [seq.CHANGING_TOOL, seq.ON_PARKED]


def test_a_tool_change_never_says_connecting():
    """The GUI would press HOME on CONNECTING -> ON_PARKED; nothing may move."""
    arm = FakeArm(stack='real', parked_at_start=False)
    assert tool_change(arm) == seq.ON
    assert seq.CONNECTING not in arm.states
    assert seq.PARKING not in arm.states


def test_a_tool_change_on_the_screen_swaps_the_screen_arm():
    arm = FakeArm(stack='mock')
    assert tool_change(arm, screen=True) == seq.ON_SCREEN
    assert arm.calls == ['swap:mock']


def test_a_tool_change_with_the_arm_off_swaps_the_screen_arm():
    arm = FakeArm(plug_on=False, up=False, stack='mock')
    assert tool_change(arm) == seq.OFF
    assert arm.calls == ['swap:mock']


def test_a_real_stack_that_will_not_start_is_a_failed_tool():
    arm = FakeArm(stack='real', swap_codes={'real': 1})
    assert tool_change(arm) == seq.FAILED_TOOL


def test_a_real_stack_that_never_gets_ready_is_a_failed_tool():
    arm = FakeArm(stack='real', ready_after=1e9)
    assert tool_change(arm) == seq.FAILED_TOOL


def test_the_tool_states_are_busy_and_failed():
    assert seq.CHANGING_TOOL in seq.BUSY and seq.FAILED_TOOL in seq.FAILED
    assert {seq.CHANGING_TOOL, seq.FAILED_TOOL} <= seq.STATES


class _Log:
    def __init__(self):
        self.lines = []

    def info(self, text, **_):
        self.lines.append(('info', text))

    def error(self, text, **_):
        self.lines.append(('error', text))

    def warning(self, text, **_):
        self.lines.append(('warning', text))


def _bare_power(tmp_path, monkeypatch, tool='flexible_gripper', screen=False):
    """An ArmPower with no ROS, no plug and no stack under it."""
    import types
    from arm_station.power import arm_power as ap
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    monkeypatch.setenv('ARM_END_EFFECTOR', tool)
    node = ap.ArmPower.__new__(ap.ArmPower)
    node._teleop_config = str(TELEOP_YAML)
    node._rest_store = str(tmp_path / 'arm_station' / 'rest_poses.yaml')   # none saved
    node._tool = tool
    node._screen = screen
    node._link = types.SimpleNamespace(park=None)
    node.published, node.ran = [], []
    node._tool_pub = types.SimpleNamespace(publish=lambda m: node.published.append(m.data))
    log = _Log()
    node.get_logger = lambda: log
    node._sequence = lambda run, what: node.ran.append(what) or True
    return node, log


TELEOP_YAML = (__import__('pathlib').Path(__file__).resolve().parents[2]
               / 'arm_hardware' / 'config' / 'mycobot_teleop.yaml')


def test_changing_to_the_lidar_saves_it_takes_its_park_and_restarts(tmp_path, monkeypatch):
    import os
    from arm_station.power import arm_power as ap
    from arm_station.power import tool as tools
    node, _ = _bare_power(tmp_path, monkeypatch)
    assert node._change_tool('lidar')
    assert tools.read_tool() == 'lidar'
    assert os.environ['ARM_END_EFFECTOR'] == 'lidar'
    assert node._link.park == ap.read_park_pose(str(TELEOP_YAML), 'lidar')
    assert node.published == ['lidar'] and len(node.ran) == 1


def test_changing_tool_takes_a_rest_pose_saved_for_it(tmp_path, monkeypatch):
    """SET REST POSE's pose for the new tool wins over the shipped one (D-035)."""
    from pathlib import Path
    node, _ = _bare_power(tmp_path, monkeypatch)
    store = Path(node._rest_store)
    store.parent.mkdir(parents=True)
    store.write_text('cartesian_teleop:\n  ros__parameters:\n'
                     '    park_positions_lidar: [0.1, 0.2, 0.3, 0.4, 0.5, 0.6]\n')
    assert node._change_tool('lidar')
    assert node._link.park == [0.1, 0.2, 0.3, 0.4, 0.5, 0.6]


def test_the_same_tool_again_restarts_nothing(tmp_path, monkeypatch):
    node, _ = _bare_power(tmp_path, monkeypatch, tool='lidar')
    assert node._change_tool('lidar')
    assert node.ran == [] and node.published == ['lidar']


def test_an_unknown_tool_changes_nothing(tmp_path, monkeypatch):
    from arm_station.power import tool as tools
    node, log = _bare_power(tmp_path, monkeypatch)
    assert node._change_tool('chainsaw')
    assert node.ran == [] and tools.read_tool() is None
    assert log.lines[0][0] == 'error'


def test_a_tool_park_has_no_pose_for_is_refused_before_anything_changes(
        tmp_path, monkeypatch):
    import os
    from arm_station.power import tool as tools
    node, log = _bare_power(tmp_path, monkeypatch)
    node._teleop_config = str(tmp_path / 'no_such.yaml')
    assert node._change_tool('lidar')
    assert node.ran == [] and tools.read_tool() is None
    assert os.environ['ARM_END_EFFECTOR'] == 'flexible_gripper'
    assert 'park_positions_lidar' in log.lines[0][1]



# --- the magnet's OFF (D-037) ---------------------------------------------------

class _StubNode:
    """Just what ArmLink asks of a node, with publishes kept in a list."""

    def __init__(self):
        self.published = []
        self.subscriptions = {}

    def get_logger(self):
        return _Log()

    def create_client(self, *args, **kwargs):
        return None

    def create_subscription(self, msg_type, topic, callback, qos):
        self.subscriptions[topic] = callback

    def create_publisher(self, msg_type, topic, qos):
        node = self

        class Publisher:
            def publish(self, msg):
                node.published.append((topic, msg.data))
        return Publisher()


def _link(tool):
    import threading
    node = _StubNode()
    link = ArmLink(node, None, '192.0.2.1', 'er', '/nowhere', [0.0] * 6, 0.05,
                   threading.Event())
    link.tool = tool
    return node, link


def test_with_the_magnet_fitted_off_is_sent_and_its_answer_ends_the_wait():
    from std_msgs.msg import Bool
    node, link = _link('magnet')
    sent = []

    def answer(msg):
        sent.append(msg)
        node.subscriptions['/magnet/state'](Bool(data=False))
    link._magnet_pub.publish = answer
    start = link.now()
    link.release_tool()
    assert [m.data for m in sent] == [False]
    assert link.now() - start < MAGNET_OFF_WAIT_S


def test_a_magnet_that_never_answers_is_waited_on_and_then_left_to_the_cut():
    node, link = _link('magnet')
    start = link.now()
    link.release_tool()
    assert node.published == [('/magnet/command', False)]
    assert link.now() - start >= MAGNET_OFF_WAIT_S


@pytest.mark.parametrize('tool', ['flexible_gripper', 'lidar', 'none', None])
def test_any_other_tool_sends_nothing(tool):
    node, link = _link(tool)
    link.release_tool()
    assert node.published == []
