"""Turning the myCobot on and off: the order of events, and what never happens.

The sequences run against a fake arm with a stepped clock, so none of these
sleep, ping, SSH, swap a stack or switch a plug. Every OFF checks what must
never happen whatever the path: power cut while the arm's computer answers,
power cut while the real stack still commands the arm, and OFF parking the
arm - it switches the arm off where it is (D-043).
"""

import math
import os

import pytest
from rclpy.qos import DurabilityPolicy

from arm_station.power import arm_sequence as seq
from arm_station.power import sequence
from arm_station.power.arm_power import (ArmLink, MAGNET_OFF_WAIT_S,
                                         monitored_state, PORT_CHECK,
                                         read_park_pose, REQUEST,
                                         SHUTDOWN_COMMAND, within)


class FakeArm:
    """A myCobot on a plug, its computer, and the station's arm stack.

    Times are seconds of the fake clock. `boots_after` is from plug on to
    ping, `port_after` from ping to a usable port, `ready_after` from the
    real stack's start to active controllers. Nothing here moves the arm,
    as nothing in the sequences does (D-043, D-045): it is parked or not,
    as it started or as it came up.
    """

    # ArmLink's: block code's tool for the screen arm (D-057), none here.
    screen_tool = None

    def __init__(self, plug_on=True, plug_reads=True, up=True, stack='real',
                 parked_at_start=False, refuses=False,
                 halts_after=12.0, comes_back_after=None, boots_after=45.0,
                 port_after=40.0, swap_codes=None, ready_after=15.0,
                 failing_switches=0, at_park_when_on=True, network_after=0.0,
                 stale_off=False, plug_up=None, computer_up=None):
        # As FakePi's (test_camera_pi_power): the plug says OFF with its
        # power on until next switched; the uptimes at the start, None unread.
        self.stale_off = stale_off
        self.plug_up = plug_up
        self.computer_up = computer_up
        self.uptime_reads = []
        self.t = 0.0
        # When the station's own address is back (back_on, D-080), and the
        # calls made before back_on first found it so.
        self.network_after = network_after
        self.network_seen_after = None
        self.plug_on = plug_on
        self.plug_reads = plug_reads
        self.up = up
        self.stack = stack
        self.parked = parked_at_start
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
        self.cut_with_real_stack = False
        self._down_at = None
        self._up_at = None
        self._port_at = None
        self._ready_at = None
        # release_tool(): the calls made before it, and whether the arm was
        # parked then. Kept apart from `calls`, whose exact lists the older
        # tests hold.
        self.released_after = None
        self.parked_when_released = None

    # -- the report --------------------------------------------------------

    def report(self, state):
        self.states.append(state)

    # -- time ----------------------------------------------------------------

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds

    # -- the plug --------------------------------------------------------------

    def plug_is_on(self):
        self.calls.append('read')
        if not self.plug_reads:
            return None
        return False if self.stale_off else self.plug_on

    def plug_up_s(self):
        self.uptime_reads.append('plug')
        return None if self.plug_up is None else self.plug_up + self.t

    def computer_up_s(self):
        self.uptime_reads.append('computer')
        if self.computer_up is None or not self.answers():
            return None
        return self.computer_up + self.t

    def set_plug(self, on):
        self.calls.append('on' if on else 'off')
        if self.failing_switches:
            self.failing_switches -= 1
            return False
        self.stale_off = False
        if not on:
            if self.answers():
                self.cut_while_up = True
            if self.stack == 'real':
                self.cut_with_real_stack = True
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

    def network_ready(self):
        ready = self.t >= self.network_after
        if ready and self.network_seen_after is None:
            self.network_seen_after = list(self.calls)
        return ready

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
        return self.parked


def off(arm):
    last = seq.turn_off(arm, arm.report)
    assert not arm.cut_while_up, 'power was cut while the arm computer answered'
    assert not arm.cut_with_real_stack, \
        'power was cut with the real stack still commanding the arm'
    return last


def on(arm):
    last = seq.turn_on(arm, arm.report)
    assert 'off' not in arm.calls, 'turning ON cut the power'
    return last


# --- OFF ----------------------------------------------------------------------

def test_off_stops_the_stack_then_shuts_down_then_cuts_where_the_arm_is():
    """Nothing parks it first (D-043): the operator chose, 2026-10-20, to be
    able to switch off an arm standing upright, and to be warned that it may
    fall, over OFF moving it to its resting pose by itself."""
    arm = FakeArm()                          # not at the park pose
    assert off(arm) == seq.OFF
    assert arm.states == [seq.CHECKING, seq.STOPPING, seq.OFF]
    assert arm.calls == ['read', 'swap:mock', 'shutdown', 'off']


def test_off_lets_go_of_the_tool_before_the_stack_stops():
    """The magnet's OFF needs magnet_driver, which the stack swap ends (D-037)."""
    arm = FakeArm()
    off(arm)
    assert arm.released_after == ['read']        # no swap, no shutdown yet


def test_the_cut_waits_for_the_halt_to_settle():
    arm = FakeArm(halts_after=12.0)
    shutdown_at, cut_at = [], []
    halt, switch = arm.shutdown, arm.set_plug

    def shutdown():
        shutdown_at.append(arm.t)
        return halt()

    def set_plug(on):
        if not on:
            cut_at.append(arm.t)
        return switch(on)
    arm.shutdown, arm.set_plug = shutdown, set_plug
    off(arm)
    assert cut_at[0] >= shutdown_at[0] + 12.0 + seq.HALT_SETTLE_S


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
    """Halted, hung or booting, and which cannot be told from here."""
    arm = FakeArm(up=False)
    assert off(arm) == seq.FAILED_SILENT
    assert arm.calls == ['read']


def test_with_the_screen_stack_up_nothing_is_swapped_or_let_go():
    """The mock stack is already what the GUI needs, and no real stack is
    there to own the tool: the power cut lets go of it."""
    arm = FakeArm(stack='mock')
    assert off(arm) == seq.OFF
    assert arm.calls == ['read', 'shutdown', 'off']
    assert arm.released_after is None


def test_with_no_stack_at_all_the_screen_stack_comes_up_first():
    arm = FakeArm(stack='none')
    assert off(arm) == seq.OFF
    assert arm.calls == ['read', 'swap:mock', 'shutdown', 'off']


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


# --- an arm that answers after the opening (came_up, 2026-10-31) ---------------------------

def came_up(arm, puts_plug_right=False):
    """came_up, and that it switched nothing: but for read_plug's one ON to a
    plug that said OFF under the arm it powers, when `puts_plug_right`."""
    last = seq.came_up(arm, arm.report)
    assert 'off' not in arm.calls, 'came_up cut the plug'
    assert arm.calls.count('on') == int(puts_plug_right), 'came_up switched the plug on'
    assert not [c for c in arm.calls if c.startswith('swap:')], 'came_up swapped the stack'
    return last


def test_an_arm_plugged_in_after_the_opening_is_put_on_the_screen():
    """2026-10-31: unplugged as the station opened, plugged in once it was."""
    arm = FakeArm(plug_on=True, up=False, stack='mock')
    assert wake(arm) is None
    arm._up_at = arm.t + 75.0                # plugged in; it boots
    arm.sleep(80.0)
    assert arm.answers()
    port_at = arm._port_at
    assert came_up(arm) == seq.ON_SCREEN
    assert arm.states == [seq.STARTING, seq.ON_SCREEN]
    assert arm.t >= port_at + seq.PORT_SETTLE_S, 'SWITCH TO REAL ARM before the port'
    # And SHUT DOWN's off now has an arm to switch off, and cuts its plug.
    arm.calls.clear()
    assert off(arm) == seq.OFF
    assert arm.calls == ['read', 'shutdown', 'off']


def test_came_up_of_an_arm_with_its_port_ready_says_on_screen_at_once():
    arm = FakeArm(stack='mock')
    assert came_up(arm) == seq.ON_SCREEN
    assert arm.states == [seq.ON_SCREEN]
    assert arm.calls == ['read']


@pytest.mark.parametrize('plug_on, plug_reads', [(False, True), (True, False)])
def test_came_up_claims_no_arm_its_plug_cannot_cut(plug_on, plug_reads):
    """A plug that reads OFF while the arm answers is not the arm's; one that
    cannot be read cannot be cut. The monitor's OFF stands."""
    arm = FakeArm(plug_on=plug_on, plug_reads=plug_reads, stack='mock')
    assert came_up(arm) is None
    assert arm.states == [] and arm.calls == ['read']


def test_came_up_says_so_when_the_port_never_opens():
    arm = FakeArm(stack='mock')
    arm._port_at = 10 * seq.PORT_TIMEOUT_S
    assert came_up(arm) == seq.FAILED_BOOT
    assert arm.states == [seq.STARTING, seq.FAILED_BOOT]


def monitored_node(monkeypatch, arm):
    """The node's own idle check over a fake arm, called by hand."""
    node = bare_node(monkeypatch, power_on_start=False)
    node._link = arm
    return node


def test_the_idle_check_notices_an_arm_that_comes_up(monkeypatch):
    arm = FakeArm(plug_on=True, up=False, stack='mock')
    node = monitored_node(monkeypatch, arm)
    assert node._monitor() is True
    assert node.states == [seq.OFF]
    arm._up_at = arm.t                       # plugged in, and booted
    assert node._monitor() is True
    assert node.states == [seq.OFF, seq.STARTING, seq.ON_SCREEN]
    assert node._screen, 'the next check would say OFF again'
    assert node._monitor() is True
    assert node.states[-1] == seq.ON_SCREEN and len(node.states) == 3
    assert 'on' not in arm.calls and 'off' not in arm.calls


def test_the_idle_check_puts_back_a_screen_arm_after_a_missed_ping(monkeypatch):
    arm = FakeArm(stack='mock')
    node = monitored_node(monkeypatch, arm)
    node._screen = True
    node._monitor()
    arm.up = False                           # one ping unanswered
    node._monitor()
    arm.up = True
    node._monitor()
    assert node.states == [seq.ON_SCREEN, seq.OFF, seq.ON_SCREEN]


def test_the_idle_check_tries_once_each_time_the_arm_comes_up(monkeypatch):
    """A port that never opens holds the node busy for PORT_TIMEOUT_S, when
    TURN ARM OFF is not taken: not again until the arm has gone and come back."""
    arm = FakeArm(stack='mock')
    arm._port_at = 10 * seq.PORT_TIMEOUT_S
    node = monitored_node(monkeypatch, arm)
    node._monitor()
    assert node.states == [seq.STARTING, seq.FAILED_BOOT]
    node._failed_at = None                   # FAILURE_HOLD_S has passed
    node._monitor()
    node._monitor()
    assert node.states == [seq.STARTING, seq.FAILED_BOOT, seq.OFF]
    assert arm.calls.count('read') == 1
    arm.up = False
    node._monitor()
    arm.up = True
    node._monitor()
    assert arm.calls.count('read') == 2, 'the arm came back: tried again'


def test_the_idle_check_leaves_a_real_stack_and_no_stack_to_the_table(monkeypatch):
    for stack, expected in (('real', seq.ON), ('none', seq.OFF)):
        arm = FakeArm(stack=stack)
        node = monitored_node(monkeypatch, arm)
        node._monitor()
        assert node.states == [expected] and arm.calls == [], stack


def test_every_reported_state_has_a_code():
    for arm, run in ((FakeArm(), off), (FakeArm(parked_at_start=True), off),
                     (FakeArm(), screen), (FakeArm(parked_at_start=True), screen),
                     (FakeArm(stack='mock'), real),
                     (FakeArm(refuses=True), off), (FakeArm(plug_reads=False), off),
                     (FakeArm(up=False), off),
                     (FakeArm(plug_on=False, up=False, stack='mock'), on),
                     (FakeArm(plug_on=False, up=False, stack='mock',
                              swap_codes={'real': 3}), on)):
        run(arm)
        assert set(arm.states) <= seq.STATES


# --- back_on: RESTART EVERYTHING after a power cut (D-080) ---------------------------

def back_on(arm):
    last = seq.back_on(arm, arm.report)
    assert 'off' not in arm.calls, 'RESTART EVERYTHING cut the power'
    assert 'swap:real' not in arm.calls, \
        'RESTART EVERYTHING connected the real arm; only SWITCH TO REAL ARM may'
    return last


def test_back_on_swaps_to_the_screen_arm_before_the_plug_goes_on():
    """The real stack's bridge lost its arm: nothing may command the arm as
    it boots, so the screen arm's stack comes up first."""
    arm = FakeArm(plug_on=False, up=False, stack='real')
    assert back_on(arm) == seq.ON_SCREEN
    assert arm.calls == ['read', 'swap:mock', 'on']
    assert arm.states == [seq.CHECKING, seq.TO_SCREEN, seq.STARTING, seq.ON_SCREEN]


def test_back_on_waits_for_the_boot_and_the_port():
    arm = FakeArm(plug_on=False, up=False, stack='real', boots_after=45.0,
                  port_after=40.0)
    said_at = {}
    report = arm.report

    def timed(state):
        said_at[state] = arm.t
        report(state)
    arm.report = timed
    assert seq.back_on(arm, arm.report) == seq.ON_SCREEN
    assert said_at[seq.ON_SCREEN] >= 45.0 + 40.0 + seq.PORT_SETTLE_S


def test_back_on_with_the_screen_arm_already_up_swaps_nothing():
    arm = FakeArm(plug_on=False, up=False, stack='mock')
    assert back_on(arm) == seq.ON_SCREEN
    assert arm.calls == ['read', 'on']
    assert seq.TO_SCREEN not in arm.states


def test_back_on_with_no_stack_at_all_brings_the_screen_arm_up():
    arm = FakeArm(plug_on=False, up=False, stack='none')
    assert back_on(arm) == seq.ON_SCREEN
    assert arm.calls == ['read', 'swap:mock', 'on']


def test_back_on_with_the_plug_unreadable_changes_nothing():
    """The stop still pressed in, or the router not back: no plug answers."""
    arm = FakeArm(plug_reads=False, up=False, stack='real')
    assert back_on(arm) == seq.FAILED_NO_PLUG
    assert arm.calls == ['read'] and arm.stack == 'real'


def test_back_on_starts_no_stack_until_the_stations_address_is_back():
    """A node started without its Fast DDS profile's address hears nothing
    for as long as it runs (camera-pipeline.md s9, 2026-11-24)."""
    arm = FakeArm(plug_on=False, up=False, stack='real', network_after=60.0)
    assert back_on(arm) == seq.ON_SCREEN
    assert arm.network_seen_after == ['read'], 'the stack swapped before the address'
    assert arm.calls.index('swap:mock') == 1
    assert arm.t >= 60.0


def test_back_on_gives_up_on_an_address_that_never_comes():
    arm = FakeArm(plug_on=False, up=False, stack='real',
                  network_after=10 * seq.NETWORK_TIMEOUT_S)
    assert back_on(arm) == seq.FAILED_SCREEN
    assert arm.calls == ['read'] and arm.stack == 'real'
    assert 'on' not in arm.calls, 'the plug went on with no stack to fly it'


def test_back_on_a_failed_swap_switches_nothing_on():
    arm = FakeArm(plug_on=False, up=False, stack='real', swap_codes={'mock': 1})
    assert back_on(arm) == seq.FAILED_SCREEN
    assert 'on' not in arm.calls


def test_back_on_a_plug_that_will_not_switch_on_says_so():
    arm = FakeArm(plug_on=False, up=False, stack='mock',
                  failing_switches=seq.PLUG_TRIES)
    assert back_on(arm) == seq.FAILED_NO_PLUG


def test_back_on_an_arm_that_never_boots_says_so():
    arm = FakeArm(plug_on=False, up=False, stack='mock',
                  boots_after=10 * seq.BOOT_TIMEOUT_S)
    assert back_on(arm) == seq.FAILED_BOOT


def test_back_on_leaves_an_arm_flown_for_real_alone():
    """The cut did not take it: its plug is on, it answers, its stack is up."""
    arm = FakeArm(stack='real')
    arm._ready_at = 0.0
    assert back_on(arm) == seq.ON, 'not resting: ON, as turn_on would say'
    assert arm.calls == ['read']


def test_back_on_puts_an_answering_arm_on_a_live_plug_on_the_screen():
    arm = FakeArm(plug_on=True, up=True, stack='real')
    assert back_on(arm) == seq.ON_SCREEN
    assert arm.calls == ['read', 'swap:mock']
    assert seq.STARTING not in arm.states, 'its port was usable: nothing to wait for'


def test_back_on_never_says_connecting():
    """The GUI presses HOME when CONNECTING becomes ON_PARKED (D-026)."""
    for arm in (FakeArm(plug_on=False, up=False, stack='real'),
                FakeArm(plug_on=True, up=True, stack='real'),
                FakeArm(plug_on=False, up=False, stack='mock')):
        back_on(arm)
        assert seq.CONNECTING not in arm.states
        assert set(arm.states) <= seq.STATES


def test_the_node_serves_restart_with_back_on(tmp_path, monkeypatch):
    node, _ = _bare_power(tmp_path, monkeypatch)
    ran = []
    node._sequence = lambda run, what: ran.append(run) or True
    assert node._serve(('restart', True))
    assert ran == [seq.back_on]


def test_the_stations_address_is_read_as_station_env_reads_it(tmp_path):
    from arm_station.power.arm_power import network_ready, profile_addresses
    profile = tmp_path / 'fastdds.xml'
    profile.write_text('<interfaceWhiteList><address>192.168.0.220</address>'
                       '</interfaceWhiteList>\n', encoding='utf-8')
    assert profile_addresses(profile) == ['192.168.0.220']
    assert network_ready(str(profile), have=lambda: {'10.0.0.5', '192.168.0.220'})
    assert not network_ready(str(profile), have=lambda: {'10.0.0.5'})
    assert network_ready('', have=lambda: set()), 'no profile: every interface'
    empty = tmp_path / 'none.xml'
    empty.write_text('<profiles/>', encoding='utf-8')
    assert network_ready(str(empty), have=lambda: set()), 'no address named'
    assert network_ready(str(tmp_path / 'gone.xml'), have=lambda: set())


def test_the_restart_request_topic_is_never_latched():
    """A replay would switch the arm on whenever arm_power restarted."""
    import re
    from pathlib import Path
    from arm_station.power import arm_power as node_module
    source = Path(node_module.__file__).read_text(encoding='utf-8')
    found = re.findall(r"create_subscription\(Empty, '/station/arm/restart_request',"
                       r"\s*self\._on_restart, (\w+)\)", source)
    assert found == ['REQUEST'], found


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


# --- the arm on the screen while the real one is on (D-028) -----------------------

def screen(arm):
    last = seq.to_screen(arm, arm.report)
    assert 'off' not in arm.calls and 'on' not in arm.calls, 'the screen arm touched the plug'
    assert 'shutdown' not in arm.calls, 'the screen arm shut the arm down'
    return last


def real(arm):
    last = seq.to_real(arm, arm.report)
    assert 'off' not in arm.calls and 'shutdown' not in arm.calls
    return last


@pytest.mark.parametrize('parked', [False, True])
def test_to_the_screen_swaps_to_mock_wherever_the_arm_is(parked):
    """No PARKING, parked or not (D-045): the GUI would press PARK on it."""
    arm = FakeArm(parked_at_start=parked)
    assert screen(arm) == seq.ON_SCREEN
    assert arm.states == [seq.CHECKING, seq.TO_SCREEN, seq.ON_SCREEN]
    assert arm.calls == ['swap:mock'] and arm.stack == 'mock'
    assert arm.up and arm.plug_on


def test_no_state_says_the_arm_is_parking():
    """Nothing parks the arm by itself any more: OFF since D-043, the screen
    arm since D-045. A PARKING state would have the GUI press PARK."""
    assert 'PARKING' not in seq.STATES
    assert not hasattr(seq, 'PARKING')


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


def test_back_to_an_arm_left_standing_is_plain_on():
    """Left where it was (D-045), it comes back ON, not ON_PARKED."""
    arm = FakeArm(parked_at_start=False)
    screen(arm)
    arm.states.clear()
    assert real(arm) == seq.ON
    assert arm.states == [seq.CONNECTING, seq.ON]


def test_back_to_a_silent_arm_starts_nothing():
    arm = FakeArm(stack='mock', up=False)
    assert real(arm) == seq.FAILED_CONNECT
    assert arm.calls == []


def test_back_to_the_real_arm_can_fail_to_connect():
    arm = FakeArm(stack='mock', swap_codes={'real': seq.FELL_BACK_TO_MOCK})
    assert real(arm) == seq.FAILED_CONNECT


def test_off_from_the_screen_connects_nothing():
    """No real stack is running, so there is nothing to connect and nothing
    to stop: the arm shuts down where it is."""
    arm = FakeArm()
    screen(arm)
    arm.states.clear()
    arm.calls.clear()
    assert off(arm) == seq.OFF
    assert arm.states == [seq.CHECKING, seq.STOPPING, seq.OFF]
    assert arm.calls == ['read', 'shutdown', 'off']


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
    node._code_on = screen
    node._link = types.SimpleNamespace(park=None, screen_tool=None)
    node._state = None
    _lane_attributes(node)
    node.published, node.ran, node.fitted = [], [], []
    node._tool_pub = types.SimpleNamespace(publish=lambda m: node.published.append(m.data))
    node._fitted_pub = types.SimpleNamespace(publish=lambda m: node.fitted.append(m.data))
    log = _Log()
    node.get_logger = lambda: log
    node._sequence = lambda run, what: node.ran.append(what) or True
    return node, log


TELEOP_YAML = (__import__('pathlib').Path(__file__).resolve().parents[2]
               / 'arm_hardware' / 'config' / 'mycobot_teleop.yaml')


def _lane_attributes(node):
    """What __init__ sets for a tool taken beside the start-up check."""
    import threading
    node._waking = False
    node._lane_busy = False
    node._lane_guard = threading.Lock()
    node._swap_lock = threading.Lock()
    node._tool_open = None
    node._open_lock = threading.Lock()
    node.tool_open = []
    node._tool_open_pub = type(
        'Pub', (), {'publish': lambda _, msg: node.tool_open.append(msg.data)})()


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


# --- block code's tool for the arm on the screen (D-057) ---------------------

def test_block_codes_tool_restarts_the_screen_arm_and_saves_nothing(tmp_path, monkeypatch):
    from arm_station.power import tool as tools
    node, _ = _bare_power(tmp_path, monkeypatch, screen=True)
    assert node._change_screen_tool('magnet')
    assert node._link.screen_tool == 'magnet'
    # The tool flown is the magnet; the one fitted is still the gripper.
    assert node.published[-1] == 'magnet' and node.fitted[-1] == 'flexible_gripper'
    assert len(node.ran) == 1 and tools.read_tool() is None
    assert node._tool == 'flexible_gripper' and node._link.park is None


def test_the_fitted_tool_back_restarts_the_screen_arm_with_it(tmp_path, monkeypatch):
    node, _ = _bare_power(tmp_path, monkeypatch, screen=True)
    node._change_screen_tool('magnet')
    assert node._change_screen_tool('')
    assert node._link.screen_tool is None and node.published[-1] == 'flexible_gripper'
    assert len(node.ran) == 2
    # Asking for the fitted tool by name is the same as ''.
    node._change_screen_tool('none')
    assert node._change_screen_tool('flexible_gripper')
    assert node._link.screen_tool is None and len(node.ran) == 4


def test_the_same_screen_tool_again_restarts_nothing(tmp_path, monkeypatch):
    node, _ = _bare_power(tmp_path, monkeypatch, screen=True)
    node._change_screen_tool('magnet')
    assert node._change_screen_tool('magnet')
    assert len(node.ran) == 1


@pytest.mark.parametrize('screen, code_on', [(False, True), (True, False), (False, False)])
def test_block_codes_tool_is_refused_off_the_screen_arm_or_without_block_code(
        tmp_path, monkeypatch, screen, code_on):
    node, log = _bare_power(tmp_path, monkeypatch, screen=screen)
    node._code_on = code_on
    assert node._change_screen_tool('magnet')
    assert node._link.screen_tool is None and node.ran == []
    assert node.published[-1] == 'flexible_gripper'
    assert log.lines[-1][0] == 'warning'


def test_an_unknown_screen_tool_changes_nothing(tmp_path, monkeypatch):
    node, log = _bare_power(tmp_path, monkeypatch, screen=True)
    assert node._change_screen_tool('chainsaw')
    assert node._link.screen_tool is None and node.ran == []
    assert log.lines[-1][0] == 'error'


@pytest.mark.parametrize('wanted', [('power', True), ('power', False), ('screen', True),
                                    ('screen', False), ('tool', 'lidar')])
def test_any_other_request_drops_the_screen_tool_first(tmp_path, monkeypatch, wanted):
    node, _ = _bare_power(tmp_path, monkeypatch, screen=True)
    node._change_screen_tool('magnet')
    node._screen = wanted != ('screen', True)
    node._serve(wanted)
    assert node._link.screen_tool is None
    assert node.published[-1] == ('lidar' if wanted[0] == 'tool' else 'flexible_gripper')


def test_block_code_off_asks_for_the_fitted_tool_back(tmp_path, monkeypatch):
    from std_msgs.msg import Bool
    node, _ = _bare_power(tmp_path, monkeypatch, screen=True)
    node._change_screen_tool('magnet')
    asked = []
    node._ask = asked.append
    node._on_code(Bool(data=True))
    assert asked == []
    node._on_code(Bool(data=False))
    assert asked == [('screen_tool', '')]


def test_the_mock_stack_alone_is_started_with_the_screen_tool(monkeypatch):
    import subprocess
    import threading
    import types
    from arm_station.power import arm_power as ap
    link = ap.ArmLink.__new__(ap.ArmLink)
    link._log = _Log()
    link._lock = threading.Lock()
    link.stack_script = '/no/arm_stack.sh'
    link.screen_tool = 'magnet'
    seen = []
    monkeypatch.setenv('ARM_END_EFFECTOR', 'flexible_gripper')
    monkeypatch.setattr(subprocess, 'run', lambda cmd, **kw: seen.append(
        (cmd[-1], (kw['env'] or __import__('os').environ)['ARM_END_EFFECTOR']))
        or types.SimpleNamespace(returncode=0, stderr=''))
    link.swap_stack('mock')
    link.swap_stack('real')
    link.screen_tool = None
    link.swap_stack('mock')
    assert seen == [('mock', 'magnet'), ('real', 'flexible_gripper'),
                    ('mock', 'flexible_gripper')]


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


# --- SHUT DOWN's forced off (D-051) ------------------------------------------

def forced(arm):
    last = seq.force_off(arm, arm.report)
    assert set(arm.states) <= seq.STATES
    return last


def test_force_halts_a_computer_that_answers_then_cuts():
    arm = FakeArm()
    assert forced(arm) == seq.OFF
    assert arm.calls == ['read', 'shutdown', 'off']
    assert not arm.cut_while_up, 'cut before the halt it asked for settled'
    assert arm.released_after == ['read'], 'the tool did not let go first'


def test_force_cuts_a_computer_that_will_not_halt():
    arm = FakeArm(refuses=True)
    assert forced(arm) == seq.OFF
    assert arm.calls[-1] == 'off'


def test_force_cuts_one_that_never_goes_quiet_after_its_wait():
    arm = FakeArm(halts_after=1e9)
    assert forced(arm) == seq.OFF
    assert arm.t >= seq.FORCE_STOP_TIMEOUT_S
    assert arm.t < seq.STOP_TIMEOUT_S + seq.HALT_SETTLE_S


def test_force_cuts_a_silent_computer_on_a_live_plug_at_once():
    """What turn_off refuses as FAILED_SILENT: booting or hung."""
    arm = FakeArm(up=False)
    assert forced(arm) == seq.OFF
    assert arm.calls == ['read', 'off']


def test_force_never_cuts_a_plug_it_cannot_read_or_one_powering_nothing():
    arm = FakeArm(plug_reads=False)
    assert forced(arm) == seq.FAILED_NO_PLUG and 'off' not in arm.calls
    arm = FakeArm(plug_on=False)
    assert forced(arm) == seq.FAILED_NO_PLUG and 'off' not in arm.calls
    arm = FakeArm(plug_on=False, up=False)
    assert forced(arm) == seq.OFF and 'off' not in arm.calls


def test_force_reports_a_plug_that_will_not_switch():
    arm = FakeArm(up=False, failing_switches=seq.PLUG_TRIES)
    assert forced(arm) == seq.FAILED_NO_PLUG


def test_force_leaves_the_stack_alone():
    """The station closes after a SHUT DOWN; that stops it."""
    arm = FakeArm()
    forced(arm)
    assert not [c for c in arm.calls if c.startswith('swap:')]


class InterruptibleLink:
    """Just enough of ArmLink for the node's loop: a sleep that honours the
    interrupt, as ArmLink.sleep does, and an idle arm for the monitor."""

    screen_tool = None

    def __init__(self, interrupt):
        self._interrupt = interrupt

    def sleep(self, seconds):
        if self._interrupt.wait(seconds):
            raise seq.Stopped()

    def stack_mode(self):
        return 'mock'

    def answers(self):
        return False


class QuietLog:
    def info(self, *_):
        pass

    warning = warn = error = info


def bare_node(monkeypatch, power_on_start):
    """An ArmPower with its real loop and request handling, and no ROS: built
    without Node.__init__, so nothing is published or pinged."""
    import threading
    from arm_station.power import arm_power as node_module
    node = object.__new__(node_module.ArmPower)
    node.get_logger = lambda: QuietLog()
    node._power_on_start = power_on_start
    node._stop = threading.Event()
    node._interrupt = threading.Event()
    node._requested = threading.Event()
    node._wanted = None
    node._force_wanted = False
    node._forcing = False
    node._screen = False
    node._code_on = False
    node._came_up_tried = False
    node._state = None
    node._failed_at = None
    node._lock = threading.Lock()
    node.states = []
    node._pub = type('Pub', (), {'publish': lambda _, msg: node.states.append(msg.data)})()
    node._link = InterruptibleLink(node._interrupt)
    _lane_attributes(node)
    return node


def wait_until(condition, timeout=5.0):
    import time
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_a_forced_off_interrupts_the_power_on_and_cuts(monkeypatch):
    import threading

    def slow_wake(io, report):
        report(seq.STARTING)
        io.sleep(1000)
        report(seq.ON_SCREEN)

    forced = []

    def force_off(io, report):
        forced.append(True)
        io.sleep(0.01)          # its own waits work: the interrupt was cleared
        report(seq.STOPPING)
        return report(seq.OFF)

    monkeypatch.setattr(seq, 'wake', slow_wake)
    monkeypatch.setattr(seq, 'force_off', force_off)
    node = bare_node(monkeypatch, power_on_start=True)
    worker = threading.Thread(target=node._run, daemon=True)
    node._worker = worker
    worker.start()
    try:
        assert wait_until(lambda: node._state == seq.STARTING)
        node._on_request(type('Msg', (), {'data': False})())
        assert node._wanted is None, 'a plain request was taken while busy'
        node._on_force_off(None)
        assert wait_until(lambda: node._state == seq.OFF), node.states
        assert forced == [True]
        assert seq.ON_SCREEN not in node.states, 'the power-on carried on'
    finally:
        node.stop()
    assert not worker.is_alive()


def test_stopping_the_node_is_not_taken_for_a_forced_off(monkeypatch):
    import threading

    def slow_wake(io, report):
        report(seq.STARTING)
        io.sleep(1000)

    forced = []
    monkeypatch.setattr(seq, 'wake', slow_wake)
    monkeypatch.setattr(seq, 'force_off', lambda io, report: forced.append(True))
    node = bare_node(monkeypatch, power_on_start=True)
    worker = threading.Thread(target=node._run, daemon=True)
    node._worker = worker
    worker.start()
    assert wait_until(lambda: node._state == seq.STARTING)
    node.stop()
    assert not worker.is_alive() and forced == []


# --- a tool picked during the start-up check (2026-12-02) -------------------
# The user: "it wont swtich end effectors for the stim arm while it is
# checkng that the real arm is on". On 2026-12-02 the check read a plug that
# never answered for 8 minutes, and two TOOL picks sat queued until it ended.


class SwappingLink(InterruptibleLink):
    """The loop's link, with a stack swap that waits to be let go."""

    def __init__(self, interrupt):
        import threading
        super().__init__(interrupt)
        self.park = None
        self.tool = None
        self.swaps = []
        self.release = threading.Event()
        self.events = []

    def swap_stack(self, mode):
        self.swaps.append((mode, os.environ.get('ARM_END_EFFECTOR')))
        self.events.append('swap')
        self.release.wait(5)
        self.events.append('swapped')
        return 0


def tool_node(monkeypatch, tmp_path, slow_wake):
    """A node in its start-up check, with a tool to change from."""
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    monkeypatch.setenv('ARM_END_EFFECTOR', 'flexible_gripper')
    monkeypatch.setattr(seq, 'wake', slow_wake)
    node = bare_node(monkeypatch, power_on_start=True)
    node._link = SwappingLink(node._interrupt)
    node._teleop_config = str(TELEOP_YAML)
    node._rest_store = str(tmp_path / 'arm_station' / 'rest_poses.yaml')
    node._tool = 'flexible_gripper'
    node.published, node.fitted = [], []
    node._tool_pub = type('Pub', (), {'publish': lambda _, m: node.published.append(m.data)})()
    node._fitted_pub = type('Pub', (), {'publish': lambda _, m: node.fitted.append(m.data)})()
    return node


def start(node):
    import threading
    node._worker = threading.Thread(target=node._run, daemon=True)
    node._worker.start()
    return node._worker


def tool_msg(tool):
    return type('Msg', (), {'data': tool})()


def reading_the_plug(io, report):
    """wake while it reads a plug that does not answer: it says nothing."""
    io.sleep(1000)


def test_a_tool_picked_while_the_plug_is_read_is_taken_at_once(monkeypatch, tmp_path):
    from arm_station.power import tool as tools
    node = tool_node(monkeypatch, tmp_path, reading_the_plug)
    node._link.release.set()
    worker = start(node)
    try:
        assert wait_until(lambda: node._waking)
        node._on_tool_request(tool_msg('lidar'))
        assert wait_until(lambda: node._link.swaps), 'the pick waited for the check'
        assert node._link.swaps == [('mock', 'lidar')]
        assert wait_until(lambda: not node._lane_busy)
        assert tools.read_tool() == 'lidar' and node.published[-1] == 'lidar'
        assert node._waking, 'the check ended'
        # The power state is the check's: the change says nothing there.
        assert node.states == []
        assert node._wanted is None
    finally:
        node.stop()
    assert not worker.is_alive()


def test_the_dropdown_is_open_through_the_check_and_shut_while_it_swaps(
        monkeypatch, tmp_path):
    def booting(io, report):
        report(seq.STARTING)            # the plug was off: the arm boots
        io.sleep(1000)

    node = tool_node(monkeypatch, tmp_path, booting)
    worker = start(node)
    try:
        assert wait_until(lambda: node._state == seq.STARTING)
        assert node.tool_open == [True], 'STARTING shut the dropdown'
        node._on_tool_request(tool_msg('lidar'))
        assert wait_until(lambda: node._link.swaps)
        assert node.tool_open == [True, False]
        node._link.release.set()
        assert wait_until(lambda: node.tool_open == [True, False, True])
    finally:
        node.stop()
    assert not worker.is_alive()


def test_a_second_pick_while_the_first_swaps_is_ignored(monkeypatch, tmp_path):
    node = tool_node(monkeypatch, tmp_path, reading_the_plug)
    worker = start(node)
    try:
        assert wait_until(lambda: node._waking)
        node._on_tool_request(tool_msg('lidar'))
        assert wait_until(lambda: node._link.swaps)
        node._on_tool_request(tool_msg('none'))
        node._link.release.set()
        assert wait_until(lambda: not node._lane_busy)
        assert node._link.swaps == [('mock', 'lidar')]
        assert node._tool == 'lidar'
    finally:
        node.stop()
    assert not worker.is_alive()


def test_after_the_check_a_busy_state_shuts_the_dropdown_again(monkeypatch, tmp_path):
    node = tool_node(monkeypatch, tmp_path, lambda io, report: report(seq.ON_SCREEN))
    node._report(seq.CHANGING_TOOL)
    assert node.tool_open == [False]
    node._report(seq.ON_SCREEN)
    assert node.tool_open == [False, True]
    node._waking = True
    node._report(seq.STARTING)
    assert node.tool_open == [False, True]
    node._waking = False
    node._report(seq.CHECKING)
    assert node.tool_open == [False, True, False]


def test_other_requests_during_the_check_wait_as_before(monkeypatch, tmp_path):
    node = tool_node(monkeypatch, tmp_path, reading_the_plug)
    worker = start(node)
    try:
        assert wait_until(lambda: node._waking)
        node._on_request(tool_msg(True))
        assert node._wanted == ('power', True)
        assert node._link.swaps == []
    finally:
        node.stop()
    assert not worker.is_alive()


def test_the_loop_waits_for_a_swap_begun_beside_the_check(monkeypatch, tmp_path):
    import threading
    done_waking = threading.Event()

    def short_check(io, report):
        done_waking.wait(5)
        return report(seq.ON_SCREEN)

    node = tool_node(monkeypatch, tmp_path, short_check)

    def turn_on(io, report):
        node._link.events.append('turn_on')
        return report(seq.ON)

    monkeypatch.setattr(seq, 'turn_on', turn_on)
    worker = start(node)
    try:
        assert wait_until(lambda: node._waking)
        node._on_tool_request(tool_msg('lidar'))
        assert wait_until(lambda: node._link.swaps)
        done_waking.set()                   # the check ends mid-swap
        assert wait_until(lambda: not node._waking)
        node._on_request(tool_msg(True))    # TURN ARM ON, right after
        assert not wait_until(lambda: 'turn_on' in node._link.events, timeout=0.5)
        node._link.release.set()
        assert wait_until(lambda: 'turn_on' in node._link.events)
        assert node._link.events == ['swap', 'swapped', 'turn_on']
    finally:
        node.stop()
    assert not worker.is_alive()


# --- a plug that says OFF with its power on (sequence.read_plug, D-082) ---
# Seen on the camera Pi's plug after a power cut. The arm's plug is the same
# model and firmware (Leedarson "Smart Plug" 1.00.00, read 2026-11-30), so its
# OFF, forced off and late answer put it right the same way.

PLUG_UP, ARM_UP = 5000.0, 4990.0


def stale_arm(**kw):
    return FakeArm(plug_on=True, stale_off=True, plug_up=PLUG_UP,
                   computer_up=ARM_UP, **kw)


def test_off_puts_a_stale_plug_right_then_switches_the_arm_off():
    arm = stale_arm()
    assert off(arm) == seq.OFF
    assert arm.states == [seq.CHECKING, seq.STOPPING, seq.OFF]
    assert arm.calls == ['read', 'on', 'read', 'swap:mock', 'shutdown', 'off']
    assert arm.uptime_reads == ['plug', 'computer']


def test_the_forced_off_and_a_late_answer_put_it_right_too():
    arm = stale_arm()
    assert forced(arm) == seq.OFF
    assert arm.calls == ['read', 'on', 'read', 'shutdown', 'off']
    arm = stale_arm(stack='mock')
    assert came_up(arm, puts_plug_right=True) == seq.ON_SCREEN
    assert arm.calls == ['read', 'on', 'read']


@pytest.mark.parametrize('plug_up, arm_up', [
    (None, ARM_UP),
    (PLUG_UP, None),
    (100.0, 100.0 + sequence.UPTIME_SKEW_S + 1.0),
    (PLUG_UP, PLUG_UP - sequence.CAME_UP_WITHIN_S - 1.0),
], ids=['plug uptime unread', 'arm uptime unread', 'arm older than its plug',
        'arm started long after its plug'])
def test_an_off_plug_under_an_arm_that_did_not_come_up_on_it_is_left(plug_up, arm_up):
    """Plugged in somewhere else, as far as anything here can tell."""
    for run_it, refused in ((off, seq.FAILED_NO_PLUG), (forced, seq.FAILED_NO_PLUG),
                            (came_up, None)):
        arm = FakeArm(plug_on=False, plug_up=plug_up, computer_up=arm_up, stack='mock')
        assert run_it(arm) == refused, run_it.__name__
        assert arm.calls == ['read'], run_it.__name__
        assert arm.uptime_reads == ['plug', 'computer']
        assert arm.answers()


def test_the_arms_uptimes_are_read_only_for_an_off_plug_under_an_arm_that_answers():
    for run_it in (off, forced, came_up):
        for kw in ({}, {'up': False}, {'up': False, 'plug_on': False},
                   {'plug_reads': False}):
            arm = FakeArm(plug_up=PLUG_UP, computer_up=ARM_UP, stack='mock', **kw)
            run_it(arm)
            assert arm.uptime_reads == [], (run_it.__name__, kw)
