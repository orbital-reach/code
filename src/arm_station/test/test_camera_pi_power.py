"""Restarting the camera Pi: the order of events, and the button that asks for it.

The sequence runs against a fake Pi on a fake plug with a stepped clock, so
none of these sleep, ping, SSH or switch anything. What the real node does
against the real Pi is recorded in docs/remote-power.md sections 14 and 15.
"""

import threading

import pytest
from rclpy.qos import DurabilityPolicy

from arm_station.power import plug
from arm_station.power import sequence as power
from arm_station.power import uptime
from arm_station.power.camera_pi_power import (REQUEST, command_succeeded,
                                               read_on_off)
from arm_station.ui.camera_view import (BUSY_TEXT, RESTART_TEXT,
                                        TURN_ON_TEXT, CamerasPanel)


class FakePi:
    """A Pi on a plug. It halts `halts_after` seconds after shutdown, and
    boots `boots_after` seconds after the plug comes on.

    It also records what was asked of the plug, and whether power was ever
    cut while the Pi still answered - the one thing that must never happen.

    `stale_off`: the plug says OFF with its power on, until it is next
    switched (2026-11-30); give it `plug_on=True`. `plug_up` and
    `computer_up` are what the two uptime reads give at the start, in
    seconds, and None (the default) is unread, so read_plug sends nothing.
    """

    def __init__(self, up=True, plug_on=True, plug_reads=True, refuses=False,
                 halts_after=10.0, boots_after=60.0, failing_switches=0,
                 comes_back_after=None, stale_off=False, plug_up=None,
                 computer_up=None):
        self.stale_off = stale_off
        self.plug_up = plug_up
        self.computer_up = computer_up
        # The uptime reads, apart from `calls`, whose exact lists the older
        # tests hold.
        self.uptime_reads = []
        self.t = 0.0
        self.up = up
        self.plug_on = plug_on
        self.plug_reads = plug_reads
        self.refuses = refuses
        self.halts_after = halts_after
        self.boots_after = boots_after
        self.failing_switches = failing_switches
        self.comes_back_after = comes_back_after
        self.calls = []
        self.cut_while_up = False
        self._down_at = None
        self._up_at = None

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds

    def answers(self):
        if self._down_at is not None and self.t >= self._down_at:
            self.up, self._down_at = False, None
            if self.comes_back_after is not None:
                self._up_at = self.t + self.comes_back_after
        if self._up_at is not None and self.t >= self._up_at:
            self.up, self._up_at = True, None
        return self.up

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
        if not on and self.answers():
            self.cut_while_up = True
        if on and not self.plug_on:
            self._down_at = None
            self._up_at = self.t + self.boots_after
        if not on:
            self.up, self._up_at = False, None
        self.plug_on = on
        return True

    def shutdown(self):
        self.calls.append('shutdown')
        if self.refuses:
            raise power.ShutdownRefused('sudo: a password is required')
        self._down_at = self.t + self.halts_after


def run(pi):
    states = []
    last = power.restart(pi, states.append)
    assert not pi.cut_while_up, 'power was cut while the Pi still answered'
    return last, states


def test_a_running_pi_is_shut_down_then_power_cycled():
    pi = FakePi()
    last, states = run(pi)
    assert last == power.UP
    assert states == [power.CHECKING, power.STOPPING, power.WAKING,
                      power.BOOTING, power.UP]
    assert pi.calls == ['read', 'shutdown', 'off', 'on']


def test_power_is_cut_only_after_the_halt_settles():
    """Ping goes quiet before the Pi has halted; the SD card is still busy."""
    pi = FakePi(halts_after=10.0)
    cut_at = []
    switch = pi.set_plug

    def set_plug(on):
        if not on:
            cut_at.append(pi.t)
        return switch(on)
    pi.set_plug = set_plug
    run(pi)
    assert cut_at and cut_at[0] >= 10.0 + power.HALT_SETTLE_S


def test_the_plug_is_checked_before_anything_is_shut_down():
    """Otherwise an unreachable plug turns a restart into a Pi left off."""
    pi = FakePi(plug_reads=False)
    last, _ = run(pi)
    assert last == power.FAILED_NO_WAKER
    assert pi.calls == ['read']
    assert pi.up


def test_a_plug_that_is_not_powering_the_pi_stops_the_restart():
    """The Pi answers with its plug OFF: it is plugged in somewhere else, and
    nothing could turn it back on after a shutdown."""
    pi = FakePi(plug_on=False)
    last, _ = run(pi)
    assert last == power.FAILED_NO_WAKER
    assert pi.calls == ['read']
    assert pi.up


def test_a_pi_that_is_already_off_is_power_cycled_at_once():
    """Halted, hung or unpowered: a power cycle is the remedy for all three."""
    pi = FakePi(up=False)
    last, states = run(pi)
    assert last == power.UP
    assert power.STOPPING not in states
    assert pi.calls == ['read', 'off', 'on']


def test_a_plug_left_off_is_only_switched_on():
    pi = FakePi(up=False, plug_on=False)
    last, _ = run(pi)
    assert last == power.UP
    assert pi.calls == ['read', 'on']


def test_a_refused_shutdown_stops_at_once_and_cuts_nothing():
    pi = FakePi(refuses=True)
    last, _ = run(pi)
    assert last == power.FAILED_SHUTDOWN
    assert pi.calls == ['read', 'shutdown']


def test_a_pi_that_never_goes_quiet_is_not_cut():
    pi = FakePi(halts_after=power.STOP_TIMEOUT_S * 10)
    last, _ = run(pi)
    assert last == power.FAILED_SHUTDOWN
    assert 'off' not in pi.calls


def test_a_pi_that_answers_again_after_going_quiet_is_not_cut():
    """Rebooted rather than halted, say: it is running, so never cut it."""
    pi = FakePi(comes_back_after=power.HALT_SETTLE_S / 2)
    last, _ = run(pi)
    assert last == power.FAILED_SHUTDOWN
    assert 'off' not in pi.calls


def test_a_switch_that_fails_is_tried_again():
    pi = FakePi(failing_switches=power.PLUG_TRIES - 1)
    last, _ = run(pi)
    assert last == power.UP
    assert pi.calls.count('off') == power.PLUG_TRIES


def test_a_plug_that_will_not_switch_off_stops_the_sequence():
    pi = FakePi(failing_switches=power.PLUG_TRIES)
    last, _ = run(pi)
    assert last == power.FAILED_NO_WAKER
    assert 'on' not in pi.calls


def test_a_plug_that_will_not_switch_back_on_says_so():
    """The worst case: the Pi is left with no power. It must not read as UP."""
    pi = FakePi(up=False)
    switch = pi.set_plug

    def set_plug(on):
        if on:
            pi.calls.append('on')
            return False
        return switch(on)
    pi.set_plug = set_plug
    last, _ = run(pi)
    assert last == power.FAILED_NO_WAKER
    assert pi.calls.count('on') == power.PLUG_TRIES


def test_it_gives_up_when_the_pi_never_boots():
    """One power cycle only: a second would cut a Pi that may be mid-boot."""
    pi = FakePi(boots_after=power.BOOT_TIMEOUT_S * 10)
    last, _ = run(pi)
    assert last == power.FAILED_BOOT
    assert pi.calls.count('off') == 1


def test_every_reported_state_has_a_code():
    for pi in (FakePi(), FakePi(up=False), FakePi(plug_reads=False),
               FakePi(plug_on=False), FakePi(refuses=True),
               FakePi(failing_switches=power.PLUG_TRIES),
               FakePi(boots_after=power.BOOT_TIMEOUT_S * 10)):
        _, states = run(pi)
        assert set(states) <= power.STATES


def test_the_request_topic_is_never_latched():
    """A latched request would restart the Pi every time the node restarted."""
    assert REQUEST.durability != DurabilityPolicy.TRANSIENT_LOCAL


# --- SHUT DOWN and the station opening: shut_down and wake (D-025) ------------

def run_with(sequence, pi):
    states = []
    last = sequence(pi, states.append)
    assert not pi.cut_while_up, 'power was cut while the Pi still answered'
    return last, states


def test_shut_down_halts_the_pi_then_leaves_its_plug_off():
    pi = FakePi()
    last, states = run_with(power.shut_down, pi)
    assert last == power.OFF
    assert states == [power.STOPPING, power.OFF]
    assert pi.calls == ['read', 'shutdown', 'off']
    assert not pi.plug_on and not pi.answers()


def test_shut_down_cuts_only_after_the_halt_settles():
    pi = FakePi(halts_after=10.0)
    cut_at = []
    switch = pi.set_plug

    def set_plug(on):
        if not on:
            cut_at.append(pi.t)
        return switch(on)
    pi.set_plug = set_plug
    run_with(power.shut_down, pi)
    assert cut_at and cut_at[0] >= 10.0 + power.HALT_SETTLE_S


def test_shut_down_never_says_checking():
    """The station's log reads CHECKING as a restart."""
    for pi in (FakePi(), FakePi(up=False), FakePi(plug_reads=False)):
        _, states = run_with(power.shut_down, pi)
        assert power.CHECKING not in states


@pytest.mark.parametrize('pi, last', [
    (FakePi(plug_reads=False), power.FAILED_NO_WAKER),
    (FakePi(plug_on=False), power.FAILED_NO_WAKER),
], ids=['plug unreadable', 'plug not the Pi'])
def test_shut_down_needs_the_plug_that_can_turn_the_pi_back_on(pi, last):
    """Otherwise the station could never switch the Pi on again."""
    got, _ = run_with(power.shut_down, pi)
    assert got == last
    assert pi.calls == ['read']
    assert pi.up


@pytest.mark.parametrize('pi', [
    FakePi(refuses=True),
    FakePi(halts_after=power.STOP_TIMEOUT_S * 10),
    FakePi(comes_back_after=power.HALT_SETTLE_S / 2),
], ids=['refused', 'never quiet', 'answers again'])
def test_shut_down_never_cuts_a_pi_that_did_not_halt(pi):
    last, _ = run_with(power.shut_down, pi)
    assert last == power.FAILED_SHUTDOWN
    assert 'off' not in pi.calls


def test_shut_down_cuts_a_silent_pi_as_a_restart_would():
    """Halted, hung or unpowered (D-023); off leaves it for wake to bring back."""
    pi = FakePi(up=False)
    last, _ = run_with(power.shut_down, pi)
    assert last == power.OFF
    assert pi.calls == ['read', 'off']


def test_shut_down_of_a_pi_already_off_switches_nothing():
    pi = FakePi(up=False, plug_on=False)
    last, _ = run_with(power.shut_down, pi)
    assert last == power.OFF
    assert pi.calls == ['read']


def test_shut_down_says_so_when_the_plug_will_not_switch_off():
    """Halted with its plug on: wake would leave it off next time."""
    pi = FakePi(failing_switches=power.PLUG_TRIES)
    last, _ = run_with(power.shut_down, pi)
    assert last == power.FAILED_NO_WAKER
    assert pi.calls.count('off') == power.PLUG_TRIES


def test_shut_down_never_switches_the_plug_on():
    """Never a plug that is off. The one ON it may send is read_plug's, to a
    plug already powering a Pi that answers (the 2026-11-30 tests below)."""
    for pi in (FakePi(), FakePi(up=False), FakePi(up=False, plug_on=False),
               FakePi(failing_switches=power.PLUG_TRIES)):
        run_with(power.shut_down, pi)
        assert 'on' not in pi.calls


def test_wake_leaves_a_pi_that_answers_alone():
    """No chip-tool call at all: the usual morning, cameras already up."""
    pi = FakePi()
    last, states = run_with(power.wake, pi)
    assert last == power.UP
    assert states == [power.UP]
    assert pi.calls == []


def test_wake_switches_on_a_plug_left_off():
    pi = FakePi(up=False, plug_on=False)
    last, states = run_with(power.wake, pi)
    assert last == power.UP
    assert states == [power.WAKING, power.BOOTING, power.UP]
    assert pi.calls == ['read', 'on']


def test_wake_never_touches_a_live_plug():
    """Booting after an outage, or halted by hand: RESTART CAMERAS' to decide."""
    pi = FakePi(up=False, plug_on=True)
    last, _ = run_with(power.wake, pi)
    assert last == power.OFF
    assert pi.calls == ['read']


def test_wake_says_so_when_the_plug_cannot_be_read():
    pi = FakePi(up=False, plug_reads=False)
    last, _ = run_with(power.wake, pi)
    assert last == power.FAILED_NO_WAKER
    assert pi.calls == ['read']


def test_wake_gives_up_on_a_pi_that_never_boots_and_cuts_nothing():
    pi = FakePi(up=False, plug_on=False, boots_after=power.BOOT_TIMEOUT_S * 10)
    last, _ = run_with(power.wake, pi)
    assert last == power.FAILED_BOOT
    assert pi.calls == ['read', 'on']


def test_wake_says_so_when_the_plug_will_not_switch_on():
    pi = FakePi(up=False, plug_on=False, failing_switches=power.PLUG_TRIES)
    last, _ = run_with(power.wake, pi)
    assert last == power.FAILED_NO_WAKER
    assert pi.calls.count('on') == power.PLUG_TRIES


def test_wake_brings_back_what_shut_down_left():
    pi = FakePi()
    assert run_with(power.shut_down, pi)[0] == power.OFF
    assert run_with(power.wake, pi)[0] == power.UP
    assert pi.up and pi.plug_on


def test_every_state_shut_down_and_wake_report_has_a_code():
    for sequence in (power.shut_down, power.wake):
        for pi in (FakePi(), FakePi(up=False), FakePi(plug_reads=False),
                   FakePi(plug_on=False), FakePi(refuses=True),
                   FakePi(up=False, plug_on=False),
                   FakePi(failing_switches=power.PLUG_TRIES)):
            _, states = run_with(sequence, pi)
            assert set(states) <= power.STATES


# --- reading chip-tool ------------------------------------------------------
# Lines as chip-tool v1.5.1.0+snap printed them on 2026-10-11, colour codes and
# all: it colours its log even into a pipe.

READ_ON = (
    '\x1b[0;34m[1791773413.008] [11561:11602] [DMG] \t\t\t\t\tCluster = 0x6,\x1b[0m\n'
    '\x1b[0;34m[1791773413.009] [11561:11602] [DMG] \t\t\t\t\tAttribute = 0x0000_0000,\x1b[0m\n'
    '\x1b[0;34m[1791773413.009] [11561:11602] [DMG] \t\t\t\tData = true, \x1b[0m\n')
SWITCHED = (
    '\x1b[0;34m[1791770299.739] [7239:7275] [DMG] \t\t\t\t\tstatus = 0x00 (SUCCESS),\x1b[0m\n'
    '\x1b[0;32m[1791770299.739] [7239:7275] [DMG] Received Command Response Status for '
    'Endpoint=1 Cluster=0x0000_0006 Command=0x0000_0001 Status=0x0\x1b[0m\n')


def test_the_plug_state_is_read_from_chip_tools_log():
    assert read_on_off(READ_ON) is True
    assert read_on_off(READ_ON.replace('Data = true', 'Data = false')) is False


def test_no_reading_is_not_a_reading():
    """The snap prints NOTHING and exits 0 when its output is a file."""
    assert read_on_off('') is None
    assert read_on_off('Run command failure: CHIP Error 0x00000032: Timeout') is None
    # start-up-on-off reads as a number; it must not pass for the state.
    assert read_on_off('Data = 1 (unsigned), ') is None


def test_a_switch_counts_only_with_the_plugs_success():
    assert command_succeeded(SWITCHED)
    assert not command_succeeded('')
    assert not command_succeeded(SWITCHED.replace('0x00 (SUCCESS)', '0x01 (FAILURE)'))


class QuietLog:
    def info(self, *_):
        pass

    warn = warning = error = info


def test_one_chip_tool_at_a_time_and_it_never_holds_the_lock(tmp_path, monkeypatch):
    """The icon starts both power nodes in the same second (D-026). A fake
    chip-tool records when each run starts and ends, and what it holds open."""
    runs = tmp_path / 'runs'
    fake = tmp_path / 'chip-tool'
    fake.write_text(f"""#!/bin/bash
echo "start $(date +%s.%N)" >> {runs}
for fd in /proc/$$/fd/*; do readlink "$fd"; done >> {runs}.fds
sleep 0.3
echo "end $(date +%s.%N)" >> {runs}
echo "Data = true, "
""")
    fake.chmod(0o755)
    lock = tmp_path / 'cache' / 'chip-tool.lock'
    monkeypatch.setattr(plug, 'CHIP_TOOL', str(fake))
    monkeypatch.setattr(plug, 'CHIP_TOOL_LOCK', lock)

    answers = []
    plugs = [plug.MatterPlug(node, 1, QuietLog()) for node in (1, 2, 1)]
    threads = [threading.Thread(target=lambda p=p: answers.append(p.is_on()))
               for p in plugs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert answers == [True, True, True]
    times = [(word, float(at)) for word, at in
             (line.split() for line in runs.read_text().splitlines())]
    assert [word for word, _ in sorted(times, key=lambda x: x[1])] == \
        ['start', 'end'] * 3, 'two chip-tool runs overlapped'
    assert str(lock) not in (tmp_path / 'runs.fds').read_text(), \
        'chip-tool inherited the lock file; the snap is denied inherited files'


# --- the button -------------------------------------------------------------

@pytest.fixture
def panel(qapp):
    return CamerasPanel(())


def test_with_no_node_the_button_cannot_be_pressed(panel):
    assert panel.camera_pi_power is None
    assert not panel.restart_button.isEnabled()
    assert not panel.request_restart()


def test_an_up_pi_offers_a_restart(panel):
    asked = []
    panel.restart_requested.connect(lambda: asked.append(True))
    panel.set_camera_pi_power(power.UP)
    assert panel.restart_button.isEnabled()
    assert panel.restart_button.text() == RESTART_TEXT
    assert panel.request_restart()
    assert asked == [True]


def test_an_off_pi_offers_to_turn_on(panel):
    panel.set_camera_pi_power(power.OFF)
    assert panel.restart_button.text() == TURN_ON_TEXT
    assert panel.restart_button.isEnabled()


@pytest.mark.parametrize('state', sorted(power.BUSY))
def test_a_restart_under_way_cannot_be_asked_for_again(panel, state):
    panel.set_camera_pi_power(state)
    assert panel.restart_button.text() == BUSY_TEXT
    assert not panel.restart_button.isEnabled()
    assert not panel.request_restart()
    assert panel.power_label.text()


@pytest.mark.parametrize('state', sorted(power.FAILED))
def test_a_failure_says_so_and_can_be_retried(panel, state):
    panel.set_camera_pi_power(state)
    assert panel.power_label.text()
    assert panel.restart_button.isEnabled()


def test_the_click_asks_first(panel, monkeypatch):
    """A child tapping the button by accident must not blank every camera."""
    asked = []
    panel.restart_requested.connect(lambda: asked.append(True))
    panel.set_camera_pi_power(power.UP)
    monkeypatch.setattr(panel, '_confirm_restart', lambda: False)
    panel.restart_button.click()
    assert asked == []
    monkeypatch.setattr(panel, '_confirm_restart', lambda: True)
    panel.restart_button.click()
    assert asked == [True]


# --- SHUT DOWN's forced off (D-051) ------------------------------------------

def test_force_halts_a_pi_that_answers_then_cuts():
    pi = FakePi()
    last, states = run_with(power.force_off, pi)
    assert last == power.OFF and states[0] == power.STOPPING
    assert pi.calls == ['read', 'shutdown', 'off']


def test_force_cuts_a_pi_that_will_not_halt():
    for pi in (FakePi(refuses=True), FakePi(halts_after=1e9)):
        states = []
        assert power.force_off(pi, states.append) == power.OFF
        assert pi.calls[-1] == 'off'
        assert pi.t < power.STOP_TIMEOUT_S + power.HALT_SETTLE_S


def test_force_cuts_a_silent_pi_at_once():
    pi = FakePi(up=False)
    last, _ = run_with(power.force_off, pi)
    assert last == power.OFF and pi.calls == ['read', 'off']


def test_force_never_cuts_a_plug_it_cannot_read_or_one_powering_nothing():
    for pi, last in ((FakePi(plug_reads=False), power.FAILED_NO_WAKER),
                     (FakePi(plug_on=False), power.FAILED_NO_WAKER),
                     (FakePi(plug_on=False, up=False), power.OFF)):
        states = []
        assert power.force_off(pi, states.append) == last
        assert 'off' not in pi.calls
        assert set(states) <= power.STATES


def test_force_reports_a_plug_that_will_not_switch():
    pi = FakePi(up=False, failing_switches=power.PLUG_TRIES)
    assert power.force_off(pi, [].append) == power.FAILED_NO_WAKER


def test_a_forced_off_interrupts_the_boot_and_cuts(monkeypatch):
    """CameraPiPower's real loop, with no ROS: built without Node.__init__."""
    import time
    from arm_station.power import camera_pi_power as node_module

    class Link:
        def __init__(self, interrupt):
            self._interrupt = interrupt

        def sleep(self, seconds):
            if self._interrupt.wait(seconds):
                raise power.Stopped()

        def answers(self):
            return False

    def slow_wake(io, report):
        report(power.BOOTING)
        io.sleep(1000)
        report(power.UP)

    def force_off(io, report):
        io.sleep(0.01)
        report(power.STOPPING)
        return report(power.OFF)

    monkeypatch.setattr(power, 'wake', slow_wake)
    monkeypatch.setattr(power, 'force_off', force_off)
    node = object.__new__(node_module.CameraPiPower)
    node.get_logger = lambda: QuietLog()
    node._wake_on_start = True
    node._stop = threading.Event()
    node._interrupt = threading.Event()
    node._requested = threading.Event()
    node._wanted = power.restart
    node._force_wanted = False
    node._forcing = False
    node._state = None
    node._failed_at = None
    node._lock = threading.Lock()
    states = []
    node._pub = type('Pub', (), {'publish': lambda _, msg: states.append(msg.data)})()
    node._link = Link(node._interrupt)
    worker = threading.Thread(target=node._run, daemon=True)
    node._worker = worker
    worker.start()

    def wait_until(condition):
        end = time.monotonic() + 5.0
        while time.monotonic() < end and not condition():
            time.sleep(0.01)
        return condition()
    try:
        assert wait_until(lambda: node._state == power.BOOTING)
        node._on_force_off()
        assert wait_until(lambda: node._state == power.OFF), states
        assert power.UP not in states
    finally:
        node.stop()
    assert not worker.is_alive()


# --- a plug that says OFF with its power on (read_plug, D-082) --------------
# The camera Pi's plug after that day's power cut: back on by its start-up
# setting, and answering OFF all afternoon. The uptimes as read that night:
# the plug 26981 s, the Pi about 13 s less (ESTIMATED: read ~10 s apart,
# docs/remote-power.md s15).

PLUG_UP, PI_UP = 26981.0, 26968.0


def stale_pi(**kw):
    return FakePi(plug_on=True, stale_off=True, plug_up=PLUG_UP,
                  computer_up=PI_UP, **kw)


def test_that_nights_plug_is_put_right_and_the_pi_shut_down():
    pi = stale_pi()
    ons = []
    switch = pi.set_plug

    def set_plug(on):
        if on:
            ons.append((pi.answers(), list(pi.calls)))
        return switch(on)
    pi.set_plug = set_plug
    last, states = run_with(power.shut_down, pi)
    assert (last, states) == (power.OFF, [power.STOPPING, power.OFF])
    assert pi.calls == ['read', 'on', 'read', 'shutdown', 'off']
    assert ons == [(True, ['read'])], 'ON only to a plug under a Pi that answers, first'
    assert pi.uptime_reads == ['plug', 'computer']
    assert not pi.plug_on and not pi.answers()


def test_a_restart_and_the_forced_off_put_it_right_too():
    pi = stale_pi()
    last, states = run(pi)
    assert last == power.UP
    assert states == [power.CHECKING, power.STOPPING, power.WAKING,
                      power.BOOTING, power.UP]
    assert pi.calls == ['read', 'on', 'read', 'shutdown', 'off', 'on']
    pi = stale_pi()
    last, states = run_with(power.force_off, pi)
    assert (last, states) == (power.OFF, [power.STOPPING, power.OFF])
    assert pi.calls == ['read', 'on', 'read', 'shutdown', 'off']


@pytest.mark.parametrize('sequence', [power.restart, power.shut_down, power.force_off],
                         ids=['restart', 'shut_down', 'force_off'])
@pytest.mark.parametrize('plug_up, pi_up', [
    (None, PI_UP),
    (PLUG_UP, None),
    (100.0, 100.0 + power.UPTIME_SKEW_S + 1.0),
    (PLUG_UP, PLUG_UP - power.CAME_UP_WITHIN_S - 1.0),
], ids=['plug uptime unread', 'pi uptime unread', 'pi older than its plug',
        'pi started long after its plug'])
def test_an_off_plug_under_a_pi_that_did_not_come_up_on_it_is_left(
        sequence, plug_up, pi_up):
    """Plugged in somewhere else, as far as anything here can tell: nothing is
    switched, nothing shut down."""
    pi = FakePi(plug_on=False, plug_up=plug_up, computer_up=pi_up)
    last, _ = run_with(sequence, pi)
    assert last == power.FAILED_NO_WAKER
    assert pi.calls == ['read']
    assert pi.uptime_reads == ['plug', 'computer']
    assert pi.up


def test_came_up_on_plug_at_its_edges():
    f = power.came_up_on_plug
    assert f(PLUG_UP, PI_UP)
    assert f(1000.0, 1000.0 - power.CAME_UP_WITHIN_S)
    assert not f(1000.0, 1000.0 - power.CAME_UP_WITHIN_S - 0.5)
    assert f(1000.0, 1000.0 + power.UPTIME_SKEW_S)
    assert not f(1000.0, 1000.0 + power.UPTIME_SKEW_S + 0.5)
    assert not f(None, 10.0) and not f(10.0, None) and not f(None, None)


def test_an_on_the_plug_will_not_confirm_leaves_it_refused():
    pi = stale_pi(failing_switches=power.PLUG_TRIES)
    last, _ = run_with(power.shut_down, pi)
    assert last == power.FAILED_NO_WAKER
    assert pi.calls == ['read'] + ['on'] * power.PLUG_TRIES
    assert pi.up


def test_the_uptimes_are_read_only_for_an_off_plug_under_a_pi_that_answers():
    """The usual morning and the usual SHUT DOWN cost no more than before."""
    for sequence in (power.restart, power.shut_down, power.force_off, power.wake):
        for kw in ({}, {'up': False}, {'up': False, 'plug_on': False},
                   {'plug_reads': False}):
            pi = FakePi(plug_up=PLUG_UP, computer_up=PI_UP, **kw)
            run_with(sequence, pi)
            assert pi.uptime_reads == [], (sequence.__name__, kw)


# Lines as chip-tool printed them on 2026-11-30 (colour codes as in READ_ON).
UP_TIME = ('\x1b[0;34m[1796095103.076] [271141:271178] [DMG] '
           '\t\t\t\tData = 26981 (unsigned), \x1b[0m\n')


def test_the_plugs_uptime_and_the_pis_are_read_from_what_each_prints():
    assert plug.read_unsigned(UP_TIME) == 26981
    assert plug.read_unsigned(READ_ON) is None
    assert plug.read_unsigned('status = 0x86 (UNSUPPORTED_ATTRIBUTE)') is None
    assert plug.read_unsigned('') is None
    assert uptime.parse('26978.14 79875.90\n') == 26978.14
    assert uptime.parse('') is None and uptime.parse('up 7 hours') is None


def test_the_plugs_uptime_is_general_diagnostics_on_endpoint_0(monkeypatch):
    asked = []
    p = plug.MatterPlug(1, 1, QuietLog())
    monkeypatch.setattr(p, '_chip_tool', lambda *args: asked.append(args) or UP_TIME)
    assert p.up_s() == 26981
    assert asked == [('generaldiagnostics', 'read', 'up-time', '1', '0')]
    monkeypatch.setattr(p, '_chip_tool', lambda *args: '')
    assert p.up_s() is None


def test_a_computers_uptime_comes_over_ssh_and_a_failure_is_none(monkeypatch):
    runs = []

    def fake_run(args, **kw):
        runs.append(args)
        return Result
    Result = type('Result', (), {'returncode': 0, 'stdout': '26978.14 79875.90\n',
                                 'stderr': ''})
    monkeypatch.setattr(uptime.subprocess, 'run', fake_run)
    assert uptime.over_ssh('orbitalreach@pi', QuietLog()) == 26978.14
    assert runs[-1][-2:] == ['orbitalreach@pi', 'cat /proc/uptime']
    assert 'BatchMode=yes' in runs[-1]
    Result = type('Result', (), {'returncode': 255, 'stdout': '',
                                 'stderr': 'No route to host'})
    assert uptime.over_ssh('orbitalreach@pi', QuietLog()) is None
