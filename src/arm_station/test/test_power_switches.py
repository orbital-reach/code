"""POWER SWITCHES (D-055): the plugs switched without the station, under SHUT DOWN's rules.

Its whole reason is the case where nobody else is left to keep those rules:
the station force-quit, its power nodes gone with it. So most of this file
is the rules, against a fake plug and a fake computer on a fake clock: never
cut a computer that answers, nor one that refused to shut down; never switch
a plug that cannot be read; the arm's silent computer is left, the camera
Pi's is cut. Then the window, with fake plugs and a runner that runs each job
at once, and the icon's launcher, run with an icon's bare environment.
Nothing here reaches a real plug, computer or display.
"""

from pathlib import Path
import re
import shutil
import subprocess
import threading

import pytest

from arm_station.lights.settings import LightSettings
from arm_station.power import plug
from arm_station.power import switches as sw
from arm_station.power import switches_app as app
from arm_station.power.sequence import ShutdownRefused

PACKAGE = Path(__file__).resolve().parents[1]
WS = PACKAGE.parents[1]
SCRIPTS = WS / 'scripts'
LAUNCHER = SCRIPTS / 'run_power_switches.sh'
TEMPLATE = SCRIPTS / 'power-switches.desktop.in'
ICON = SCRIPTS / 'power-switches.svg'
BARE_ENV = {'HOME': '/nonexistent', 'PATH': '/usr/bin:/bin'}

ENV = {'ARM_PLUG_NODE': '2', 'MYCOBOT_HOST': '192.168.50.2'}
LIGHTS = LightSettings(host='192.168.0.180', secrets=Path('/dev/null'), strips=(),
                       plug_node=3)


def all_devices():
    return {d.key: d for d in sw.devices(ENV, LIGHTS)}


# --- a fake plug and computer ------------------------------------------------------

class Io:
    """A plug and the computer on it, on a clock that moves only when slept.

    `up`: the computer answers ping before anything is done. After a
    shutdown it goes quiet `quiet_after` s later (None: never), and with
    `back_after` it answers again that long after the shutdown. A refused
    shutdown raises ShutdownRefused. `plug` is True, False or None
    (unreadable); `switch_ok` False makes every switch go unconfirmed.
    `stale_off`: the plug reads OFF with its power on until next switched
    (2026-11-30); give it `plug=True`. `plug_up`, `computer_up`: what the
    uptime reads give at the start, None unread.
    """

    def __init__(self, plug=True, up=True, quiet_after=8.0, back_after=None,
                 refuse=False, switch_ok=True, stale_off=False, plug_up=None,
                 computer_up=None):
        self.stale_off = stale_off
        self.plug_up = plug_up
        self.computer_up = computer_up
        self.uptime_reads = []
        self.plug = plug
        self.up = up
        self.quiet_after = quiet_after
        self.back_after = back_after
        self.refuse = refuse
        self.switch_ok = switch_ok
        self.t = 0.0
        self.halted_at = None
        self.calls = []

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds

    def plug_is_on(self):
        self.calls.append('read')
        return False if self.stale_off and self.plug is not None else self.plug

    read_once = plug_is_on

    def plug_up_s(self):
        self.uptime_reads.append('plug')
        return None if self.plug_up is None else self.plug_up + self.t

    def computer_up_s(self):
        self.uptime_reads.append('computer')
        if self.computer_up is None or not self.answers_now():
            return None
        return self.computer_up + self.t

    def set_plug(self, on):
        self.calls.append(('switch', on, self.answers_now()))
        if self.switch_ok:
            self.plug = on
            self.stale_off = False
        return self.switch_ok

    def answers_now(self):
        if not self.up:
            return False
        if self.halted_at is None:
            return True
        since = self.t - self.halted_at
        if self.back_after is not None and since >= self.back_after:
            return True
        return self.quiet_after is None or since < self.quiet_after

    def answers(self):
        self.calls.append('ping')
        return self.answers_now()

    def shutdown(self):
        self.calls.append('shutdown')
        if self.refuse:
            raise ShutdownRefused('Permission denied (publickey)')
        self.halted_at = self.t

    def switches(self):
        return [call for call in self.calls if isinstance(call, tuple)]


def run(job, device, io):
    states = []
    last = job(device, io, states.append)
    assert states[-1] == last
    return states


# --- which plugs this machine has ---------------------------------------------------

def test_the_plugs_come_in_shut_downs_order():
    assert [d.key for d in sw.devices(ENV, LIGHTS)] == [sw.ARM, sw.CAMERAS, sw.LIGHTS]
    assert sw.ORDER == (sw.ARM, sw.CAMERAS, sw.LIGHTS)


def test_the_arm_is_there_only_with_its_plug_in_ros_env():
    """As run_station.sh starts arm_power only with ARM_PLUG_NODE."""
    assert [d.key for d in sw.devices({}, None)] == [sw.CAMERAS]
    for bad in ('', 'two', '0', '-1'):
        assert sw.ARM not in [d.key for d in sw.devices({'ARM_PLUG_NODE': bad}, None)]


def test_the_lights_are_there_only_with_a_plug_in_lights_toml():
    no_plug = LightSettings(host='h', secrets=Path('/dev/null'), strips=())
    assert sw.LIGHTS not in [d.key for d in sw.devices(ENV, no_plug)]
    assert all_devices()[sw.LIGHTS].plug_node == 3
    assert not all_devices()[sw.LIGHTS].has_computer


def test_each_device_is_reached_where_its_node_reaches_it():
    arm, cameras = all_devices()[sw.ARM], all_devices()[sw.CAMERAS]
    assert (arm.plug_node, arm.host, arm.ssh_target) == (2, '192.168.50.2', 'er@192.168.50.2')
    assert (cameras.plug_node, cameras.host) == (1, '192.168.0.246')
    assert cameras.ssh_target == 'orbitalreach@192.168.0.246'
    moved = sw.devices({'ARM_PLUG_NODE': '5', 'MYCOBOT_HOST': '10.0.0.9',
                        'CAMERA_PI_HOST': '10.0.0.8'}, None)
    assert [(d.plug_node, d.host) for d in moved] == [(5, '10.0.0.9'), (1, '10.0.0.8')]


def _source(name):
    return (PACKAGE / 'arm_station' / 'power' / name).read_text(encoding='utf-8')


def _default(source, parameter):
    found = re.findall(rf"declare_parameter\(\s*'{parameter}',\s*([^)]+?)\)", source)
    assert len(found) == 1, (parameter, found)
    return found[0].strip().strip("'")


def test_the_same_computers_plugs_and_commands_as_the_power_nodes():
    """Drift between this and the nodes would switch the wrong plug, or
    send a shutdown the computer's sudoers refuses."""
    camera = _source('camera_pi_power.py')
    assert _default(camera, 'pi_host') == sw.CAMERA_PI_HOST
    assert _default(camera, 'pi_user') == sw.CAMERA_PI_USER
    assert int(_default(camera, 'plug_node')) == sw.CAMERA_PI_PLUG_NODE
    assert f"SHUTDOWN_COMMAND = '{sw.CAMERA_PI_SHUTDOWN}'" in camera
    arm = _source('arm_power.py')
    assert _default(arm, 'arm_user') == sw.ARM_USER
    assert _default(arm, 'arm_host') == sw.ARM_HOST
    assert f"SHUTDOWN_COMMAND = '{sw.ARM_SHUTDOWN}'" in arm
    # ...and the arm's plug and address from the variables the station uses.
    station = (SCRIPTS / 'run_station.sh').read_text(encoding='utf-8')
    assert '-p plug_node:="$ARM_PLUG_NODE" -p arm_host:="$MYCOBOT_HOST"' in station


# --- TURN OFF -------------------------------------------------------------------------

def test_a_computer_that_answers_is_shut_down_before_its_plug_is_cut():
    for key in (sw.ARM, sw.CAMERAS):
        device, io = all_devices()[key], Io()
        assert run(sw.turn_off, device, io) == [sw.READING, sw.HALTING, sw.CUTTING, sw.OFF]
        assert io.calls.index('shutdown') < io.calls.index(('switch', False, False))
        assert io.switches() == [('switch', False, False)]
        assert io.plug is False


def test_the_cut_waits_out_the_settle_after_the_computer_goes_quiet():
    device, io = all_devices()[sw.ARM], Io(quiet_after=12.0)
    run(sw.turn_off, device, io)
    assert io.t >= 12.0 + device.settle_s
    assert device.settle_s == 30.0


def test_a_refused_shutdown_cuts_nothing():
    device, io = all_devices()[sw.CAMERAS], Io(refuse=True)
    assert run(sw.turn_off, device, io)[-1] == sw.FAILED_SHUTDOWN
    assert io.switches() == []


def test_a_computer_that_never_goes_quiet_is_not_cut():
    device, io = all_devices()[sw.ARM], Io(quiet_after=None)
    assert run(sw.turn_off, device, io)[-1] == sw.FAILED_SHUTDOWN
    assert io.switches() == []
    assert io.t >= device.stop_timeout_s


def test_a_computer_that_comes_back_in_the_settle_is_not_cut():
    device, io = all_devices()[sw.CAMERAS], Io(quiet_after=8.0, back_after=20.0)
    assert run(sw.turn_off, device, io)[-1] == sw.FAILED_SHUTDOWN
    assert io.switches() == []


def test_an_unreadable_plug_switches_nothing():
    for key in (sw.ARM, sw.CAMERAS, sw.LIGHTS):
        io = Io(plug=None)
        assert run(sw.turn_off, all_devices()[key], io) == [sw.READING, sw.FAILED_READ]
        assert 'shutdown' not in io.calls and io.switches() == []


def test_a_plug_that_reads_off_while_its_computer_answers_is_not_its_plug():
    io = Io(plug=False)
    assert run(sw.turn_off, all_devices()[sw.ARM], io)[-1] == sw.FAILED_ELSEWHERE
    assert 'shutdown' not in io.calls and io.switches() == []


def test_the_arms_silent_computer_on_a_live_plug_is_left_alone():
    """arm_sequence's FAILED_SILENT: halted, hung or booting, nobody can tell."""
    io = Io(up=False)
    assert run(sw.turn_off, all_devices()[sw.ARM], io)[-1] == sw.FAILED_SILENT
    assert io.switches() == []


def test_the_camera_pis_silent_computer_is_cut_as_shut_down_cuts_it():
    io = Io(up=False)
    assert run(sw.turn_off, all_devices()[sw.CAMERAS], io)[-1] == sw.OFF
    assert 'shutdown' not in io.calls
    assert io.switches() == [('switch', False, False)]


def test_a_plug_already_off_is_left_off():
    for key in (sw.ARM, sw.CAMERAS, sw.LIGHTS):
        io = Io(plug=False, up=False)
        assert run(sw.turn_off, all_devices()[key], io) == [sw.READING, sw.OFF]
        assert io.switches() == []


def test_the_lights_have_no_computer_to_shut_down():
    io = Io()
    assert run(sw.turn_off, all_devices()[sw.LIGHTS], io) == [sw.READING, sw.CUTTING, sw.OFF]
    assert 'shutdown' not in io.calls and 'ping' not in io.calls


def test_an_unconfirmed_switch_is_tried_again_then_said():
    io = Io(switch_ok=False)
    assert run(sw.turn_off, all_devices()[sw.LIGHTS], io)[-1] == sw.FAILED_SWITCH
    assert len(io.switches()) == sw.PLUG_TRIES == 3


# --- CUT POWER NOW ----------------------------------------------------------------

def test_cut_power_now_asks_once_more_then_cuts_whatever_the_computer_did():
    for kwargs in ({'quiet_after': None}, {'refuse': True}):
        io = Io(**kwargs)
        assert run(sw.force_off, all_devices()[sw.ARM], io)[-1] == sw.OFF
        assert io.calls.count('shutdown') == 1
        assert io.switches()[-1][:2] == ('switch', False)


def test_cut_power_now_cuts_the_arms_silent_computer_at_once():
    io = Io(up=False)
    assert run(sw.force_off, all_devices()[sw.ARM], io) == [sw.READING, sw.CUTTING, sw.OFF]
    assert 'shutdown' not in io.calls and io.t == 0.0


def test_cut_power_now_still_never_switches_an_unreadable_or_other_plug():
    io = Io(plug=None)
    assert run(sw.force_off, all_devices()[sw.ARM], io)[-1] == sw.FAILED_READ
    io2 = Io(plug=False)
    assert run(sw.force_off, all_devices()[sw.CAMERAS], io2)[-1] == sw.FAILED_ELSEWHERE
    assert io.switches() == io2.switches() == []


def test_only_a_refusal_offers_cut_power_now():
    assert sw.FORCEABLE == {sw.FAILED_SHUTDOWN, sw.FAILED_SILENT}


# --- a plug that says OFF with its power on (sequence.read_plug, D-082) ----
# The night it was found, this window said FAILED_ELSEWHERE to TURN OFF of
# the camera Pi, whose plug was visibly on.

PLUG_UP, COMPUTER_UP = 26981.0, 26968.0


@pytest.mark.parametrize('key', [sw.ARM, sw.CAMERAS])
def test_turn_off_puts_a_stale_plug_right_then_halts_and_cuts(key):
    io = Io(plug=True, stale_off=True, plug_up=PLUG_UP, computer_up=COMPUTER_UP)
    assert run(sw.turn_off, all_devices()[key], io) == [
        sw.READING, sw.HALTING, sw.CUTTING, sw.OFF]
    # The ON while the computer answers, before anything else; the cut after
    # it has gone quiet.
    assert io.switches() == [('switch', True, True), ('switch', False, False)]
    assert io.calls.index(('switch', True, True)) < io.calls.index('shutdown')
    assert io.uptime_reads == ['plug', 'computer']


def test_cut_power_now_puts_it_right_too():
    io = Io(plug=True, stale_off=True, plug_up=PLUG_UP, computer_up=COMPUTER_UP)
    assert run(sw.force_off, all_devices()[sw.CAMERAS], io) == [
        sw.READING, sw.HALTING, sw.CUTTING, sw.OFF]
    assert io.switches() == [('switch', True, True), ('switch', False, False)]


@pytest.mark.parametrize('plug_up, computer_up', [
    (None, COMPUTER_UP),
    (PLUG_UP, None),
    (PLUG_UP, PLUG_UP + 3600.0),
    (PLUG_UP, 60.0),
], ids=['plug uptime unread', 'computer uptime unread', 'older than its plug',
        'started long after its plug'])
def test_an_off_plug_whose_computer_did_not_come_up_on_it_is_still_elsewhere(
        plug_up, computer_up):
    for job in (sw.turn_off, sw.force_off):
        io = Io(plug=False, plug_up=plug_up, computer_up=computer_up)
        assert run(job, all_devices()[sw.CAMERAS], io)[-1] == sw.FAILED_ELSEWHERE
        assert io.switches() == [] and 'shutdown' not in io.calls


def test_the_lights_plug_is_read_plainly():
    """No computer to disprove an OFF, so nothing to put right."""
    io = Io(plug=False, plug_up=PLUG_UP, computer_up=COMPUTER_UP)
    assert run(sw.turn_off, all_devices()[sw.LIGHTS], io) == [sw.READING, sw.OFF]
    assert io.switches() == [] and io.uptime_reads == []


# --- TURN ON and TURN EVERYTHING OFF ----------------------------------------------

def test_turn_on_switches_the_plug_on():
    io = Io(plug=False, up=False)
    assert run(sw.turn_on, all_devices()[sw.CAMERAS], io) == [sw.SWITCHING_ON, sw.ON]
    assert io.plug is True
    bad = Io(plug=False, switch_ok=False)
    assert run(sw.turn_on, all_devices()[sw.LIGHTS], bad)[-1] == sw.FAILED_SWITCH
    assert len(bad.switches()) == sw.PLUG_TRIES


def test_everything_off_goes_arm_cameras_lights():
    devices, ios, order = all_devices(), {k: Io() for k in sw.ORDER}, []

    def off(device):
        order.append(device.key)
        return sw.turn_off(device, ios[device.key], lambda state: None)

    done = sw.turn_all_off(list(devices.values())[::-1], off)
    assert order == [sw.ARM, sw.CAMERAS, sw.LIGHTS]
    assert done == [(k, sw.OFF) for k in sw.ORDER]


def test_everything_off_stops_at_the_first_failure_and_the_lights_stay_on():
    devices = all_devices()
    ios = {sw.ARM: Io(), sw.CAMERAS: Io(refuse=True), sw.LIGHTS: Io()}
    done = sw.turn_all_off(list(devices.values()),
                           lambda d: sw.turn_off(d, ios[d.key], lambda state: None))
    assert done == [(sw.ARM, sw.OFF), (sw.CAMERAS, sw.FAILED_SHUTDOWN)]
    assert ios[sw.LIGHTS].calls == []


# --- the real calls, with fakes under them --------------------------------------------

class Ran:
    def __init__(self, returncode=0, stdout='', stderr=''):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


class Lines:
    def __init__(self):
        self.lines = []

    def info(self, text):
        self.lines.append(('info', text))

    def warn(self, text):
        self.lines.append(('warn', text))

    def error(self, text):
        self.lines.append(('error', text))


def test_only_a_definite_no_counts_as_a_refused_shutdown(monkeypatch):
    answers = iter([Ran(255, stderr='Connection to host closed by remote host.'),
                    Ran(0),
                    Ran(1, stderr='sudo: a password is required'),
                    Ran(255, stderr='er@192.168.50.2: Permission denied (publickey).')])
    seen = []
    monkeypatch.setattr(sw.subprocess, 'run', lambda args, **kw: seen.append(args) or next(answers))
    sw.ssh_shutdown('er@h', sw.ARM_SHUTDOWN, Lines())
    sw.ssh_shutdown('er@h', sw.ARM_SHUTDOWN, Lines())
    for _ in range(2):
        with pytest.raises(ShutdownRefused):
            sw.ssh_shutdown('er@h', sw.ARM_SHUTDOWN, Lines())
    assert seen[0] == ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
                       'er@h', 'sudo -n shutdown -h now']


def test_a_shutdown_that_times_out_is_left_to_ping(monkeypatch):
    def hang(args, **kw):
        raise subprocess.TimeoutExpired(args, 30)
    monkeypatch.setattr(sw.subprocess, 'run', hang)
    sw.ssh_shutdown('er@h', sw.ARM_SHUTDOWN, Lines())


def test_the_station_is_found_by_process_name(monkeypatch):
    seen = []
    monkeypatch.setattr(sw.subprocess, 'run', lambda args, **kw: seen.append(args) or Ran(
        0, stdout='lights\narm_power\narm_power\nsomething_else\n'))
    assert sw.station_processes() == ['arm_power', 'lights']
    assert seen[0][:2] == ['ps', '-C'] and '-f' not in seen[0]
    assert set(seen[0][2].split(',')) == set(sw.STATION_PROCESSES)
    assert all(len(name) <= 15 for name in sw.STATION_PROCESSES)


def test_the_display_reads_each_plug_once(tmp_path, monkeypatch):
    """A busy plug costs the window one chip-tool run, not the sequences' minute."""
    count = tmp_path / 'count'
    count.write_text('0')
    fake = tmp_path / 'chip-tool'
    fake.write_text(f'#!/bin/bash\necho $(( $(cat {count}) + 1 )) > {count}\n'
                    'echo "CHIP Error 0x000000DB: The Resource is busy"\nexit 1\n')
    fake.chmod(0o755)
    monkeypatch.setattr(plug, 'CHIP_TOOL', str(fake))
    monkeypatch.setattr(plug, 'CHIP_TOOL_LOCK', tmp_path / 'chip-tool.lock')
    waits = []
    monkeypatch.setattr(plug, '_wait', waits.append)
    link = sw.Link(all_devices()[sw.LIGHTS], Lines(), threading.Event())
    assert link.read_once() is None
    assert count.read_text().strip() == '1' and waits == []
    assert link.plug_is_on() is None
    assert count.read_text().strip() == str(1 + plug.READ_TRIES)


def test_a_link_stops_at_its_next_wait():
    stop = threading.Event()
    link = sw.Link(all_devices()[sw.ARM], Lines(), stop)
    stop.set()
    with pytest.raises(sw.Stopped):
        link.sleep(30)
    assert sw.Link(all_devices()[sw.LIGHTS], Lines(), stop).answers() is False


# --- the window ------------------------------------------------------------------------

class HeldRunner:
    """Holds every job until run_next(): a job that is still running."""

    def __init__(self, bridge):
        self.bridge = bridge
        self.jobs = []
        self.stop_event = threading.Event()

    def submit(self, job):
        self.jobs.append(job)

    def run_next(self):
        app.run_job(self.jobs.pop(0), self.bridge)

    def stop(self):
        self.stop_event.set()


@pytest.fixture
def window(qapp, monkeypatch):
    """The window over all three plugs, every computer up, each plug ON.
    Returns (window, ios, asked); `asked` collects each confirmation, and
    `answer[0]` is what the next ones say."""
    # The lights have no computer: theirs never answers.
    ios = {sw.ARM: Io(), sw.CAMERAS: Io(), sw.LIGHTS: Io(up=False)}
    made = []

    def make(runner=app.SyncRunner, chip_tool=True, devices=None, answer=(True,)):
        found = list(all_devices().values()) if devices is None else devices
        w = app.SwitchesWindow(found, links=ios, runner=runner, chip_tool=chip_tool)
        asked = []
        w.confirm = lambda title, text: asked.append((title, text)) or answer[0]
        made.append(w)
        return w, asked

    yield make, ios
    for w in made:
        w._ticker.stop()
        w.deleteLater()


def test_one_row_per_plug_and_none_for_the_arm_without_its_plug(window):
    make, _ = window
    w, _ = make()
    assert list(w.rows) == [sw.ARM, sw.CAMERAS, sw.LIGHTS]
    w2, _ = make(devices=sw.devices({}, None))
    assert list(w2.rows) == [sw.CAMERAS]
    assert not w2.rows[sw.CAMERAS].computer.isHidden()
    assert w.rows[sw.LIGHTS].computer.isHidden()


def test_opening_reads_every_plug_once(window):
    make, ios = window
    ios[sw.CAMERAS].plug = False
    ios[sw.LIGHTS].plug = None
    w, _ = make()
    w.start(watch=False)
    assert [ios[k].calls for k in sw.ORDER] == [['read']] * 3
    assert [w.rows[k].plug.text() for k in sw.ORDER] == [
        app.PLUG_WORDS['on'], app.PLUG_WORDS['off'], app.PLUG_WORDS['none']]


def test_turning_the_arm_off_asks_first_and_warns_it_may_fall(window):
    make, ios = window
    w, asked = make(answer=(False,))
    w.request_off(sw.ARM)
    assert len(asked) == 1 and 'may fall' in asked[0][1]
    assert ios[sw.ARM].calls == []
    w2, asked2 = make()
    w2.request_off(sw.ARM)
    assert ios[sw.ARM].plug is False and 'shutdown' in ios[sw.ARM].calls
    assert w2.rows[sw.ARM].plug.text() == app.PLUG_WORDS['off']
    assert w2.rows[sw.ARM].line.text() == 'Off.'


def test_the_lights_and_every_on_go_without_asking(window):
    make, ios = window
    w, asked = make()
    w.request_off(sw.LIGHTS)
    w.request_on(sw.LIGHTS)
    w.request_on(sw.ARM)
    assert asked == []
    assert ios[sw.LIGHTS].switches() == [('switch', False, False), ('switch', True, False)]
    assert w.rows[sw.ARM].line.text() == sw.ON_WITH_COMPUTER


def test_a_refused_shutdown_offers_cut_power_now_and_it_cuts(window):
    make, ios = window
    ios[sw.CAMERAS].refuse = True
    w, asked = make()
    w.request_off(sw.CAMERAS)
    row = w.rows[sw.CAMERAS]
    assert not row.force_button.isHidden()
    assert ios[sw.CAMERAS].switches() == []
    w.request_force(sw.CAMERAS)
    assert 'memory card' in asked[-1][1]
    assert ios[sw.CAMERAS].plug is False
    assert row.force_button.isHidden()
    assert w.rows[sw.ARM].force_button.isHidden()


def test_everything_off_asks_once_and_stops_at_a_failure(window):
    make, ios = window
    ios[sw.CAMERAS].refuse = True
    w, asked = make()
    w.request_all_off()
    assert len(asked) == 1 and 'may fall' in asked[0][1]
    assert ios[sw.ARM].plug is False
    assert ios[sw.CAMERAS].plug is True and ios[sw.LIGHTS].calls == []
    assert w.rows[sw.CAMERAS].state == sw.FAILED_SHUTDOWN


def test_an_open_station_is_said_and_asked_about(window):
    make, _ = window
    w, asked = make()
    w._on_station(['arm_power', 'station'])
    assert w.station_notice.text() == app.STATION_OPEN
    w.request_off(sw.CAMERAS)
    assert app.STATION_OPEN_ASK in asked[-1][1]
    w._on_station(['lights'])
    assert 'lights' in w.station_notice.text() and 'kill_sim' in w.station_notice.text()
    w._on_station([])
    assert w.station_notice.isHidden()


def test_without_chip_tool_nothing_is_read_or_pressable(window):
    make, ios = window
    w, _ = make(chip_tool=False)
    w.start(watch=False)
    assert all(io.calls == [] for io in ios.values())
    assert w.notice.text() == app.NO_CHIP_TOOL
    buttons = [w.all_off_button, w.refresh_button]
    for row in w.rows.values():
        buttons += [row.on_button, row.off_button]
    assert not any(b.isEnabled() for b in buttons)


def test_a_device_being_switched_cannot_be_pressed_again(window):
    make, ios = window
    w, _ = make(runner=HeldRunner)
    w.request_off(sw.LIGHTS)
    row = w.rows[sw.LIGHTS]
    assert not row.off_button.isEnabled() and not w.all_off_button.isEnabled()
    assert w.rows[sw.ARM].off_button.isEnabled()
    w.request_off(sw.LIGHTS)
    assert len(w._runner.jobs) == 1
    w._runner.run_next()
    assert row.off_button.isEnabled() and w.all_off_button.isEnabled()


def test_a_device_that_turns_busy_while_the_box_is_up_is_not_asked_twice(window):
    """The box runs the event loop (station-gui-testing.md s4)."""
    make, _ = window
    w, _ = make(runner=HeldRunner)

    def busy_meanwhile(title, text):
        w._busy[sw.ARM] += 1
        return True
    w.confirm = busy_meanwhile
    w.request_off(sw.ARM)
    assert w._runner.jobs == []


def test_closing_mid_switch_asks_and_stops_the_job(window, qapp):
    make, _ = window
    w, asked = make(runner=HeldRunner, answer=(False,))
    w.show()
    w.request_on(sw.ARM)
    assert not w.close() and w.isVisible()
    assert 'Real arm' in asked[-1][1]
    w.confirm = lambda title, text: True
    assert w.close()
    assert w._runner.stop_event.is_set()


def test_closing_while_idle_does_not_ask(window):
    make, _ = window
    w, asked = make()
    w.show()
    assert w.close() and asked == []


def test_a_job_that_breaks_says_so_and_frees_its_buttons(window):
    make, ios = window
    w, _ = make()

    def broken():
        raise RuntimeError('chip-tool vanished')
    ios[sw.LIGHTS].set_plug = lambda on: broken()
    w.request_off(sw.LIGHTS)
    assert 'chip-tool vanished' in w.rows[sw.LIGHTS].line.text()
    assert w.rows[sw.LIGHTS].off_button.isEnabled()


def test_the_runner_runs_in_order_and_drops_reads_an_action_makes_needless():
    class Bridge:
        def __init__(self):
            self.done = []
            self.finished = self

        def emit(self, kind, keys, error):
            self.done.append((kind, keys, error))

    bridge, ran, gate = Bridge(), [], threading.Event()
    runner = app.Runner(bridge)
    try:
        runner.submit(app.Job(app.ACTION, ('x',), lambda: gate.wait(5)))
        runner.submit(app.Job(app.READ, (sw.ARM,), lambda: ran.append('read arm')))
        runner.submit(app.Job(app.READ, (sw.LIGHTS,), lambda: ran.append('read lights')))
        runner.submit(app.Job(app.ACTION, (sw.ARM,), lambda: ran.append('arm off')))
        assert bridge.done[0] == (app.READ, (sw.ARM,), '')
        gate.set()
        for _ in range(100):
            if len(bridge.done) == 4:
                break
            threading.Event().wait(0.05)
        assert ran == ['read lights', 'arm off']
    finally:
        runner.stop()


def test_one_window_at_a_time(tmp_path):
    first = app.instance_lock(tmp_path / 'lock')
    assert first is not None
    assert app.instance_lock(tmp_path / 'lock') is None
    first.close()
    again = app.instance_lock(tmp_path / 'lock')
    assert again is not None
    again.close()


def test_a_plug_on_is_drawn_green_and_one_that_did_not_answer_amber(window, qapp):
    """The colour shown, not the property meant to cause it: a stylesheet
    reads a property only once the widget is polished again (station-gui-
    testing.md s4, BLOCK CODE's colour)."""
    from PyQt5.QtGui import QPalette
    from arm_station.ui.theme import PALETTE, load_stylesheet
    make, ios = window
    ios[sw.LIGHTS].plug = None
    w, _ = make()
    w.setStyleSheet(load_stylesheet())
    w.start(watch=False)
    qapp.processEvents()

    def shown(key):
        return w.rows[key].plug.palette().color(QPalette.WindowText).name()
    assert shown(sw.ARM) == PALETTE['ok']
    assert shown(sw.LIGHTS) == PALETTE['warn']
    w.request_off(sw.ARM)
    qapp.processEvents()
    assert shown(sw.ARM) == PALETTE['muted']


def test_it_draws_headless(window, tmp_path):
    make, _ = window
    w, _ = make()
    w.start(watch=False)
    w._on_state(sw.CAMERAS, sw.FAILED_SILENT)
    picture = tmp_path / 'switches.png'
    assert w.grab().save(str(picture)) and picture.stat().st_size > 0


# --- the icon -----------------------------------------------------------------------------

def test_the_stations_teardown_leaves_the_window_open():
    """kill_sim.sh, which run_station.sh's cleanup runs, finds the station by
    this pattern: it takes the power nodes, and must not take this window,
    which is for exactly the moment the station is being torn down."""
    procs = (SCRIPTS / 'lib_sim_procs.sh').read_text(encoding='utf-8')
    found = re.findall(r"^SIM_ALL_PY='([^']+)'", procs, flags=re.M)
    assert len(found) == 1, found
    lib = '/usr/bin/python3 /home/x/arm_ws/install/arm_station/lib/arm_station/'
    assert re.search(found[0], lib + 'arm_power --ros-args -p plug_node:=2')
    assert re.search(found[0], lib + 'camera_pi_power --ros-args')
    assert not re.search(found[0], lib + 'power_switches')


def test_the_entry_point_is_declared():
    setup = (PACKAGE / 'setup.py').read_text(encoding='utf-8')
    assert "'power_switches = arm_station.power.switches_app:main'" in setup
    assert "ros2 run arm_station power_switches" in LAUNCHER.read_text(encoding='utf-8')


def test_the_launcher_is_valid_shell():
    assert subprocess.run(['bash', '-n', str(LAUNCHER)]).returncode == 0
    assert LAUNCHER.stat().st_mode & 0o111


def test_the_template_runs_the_launcher_without_a_terminal():
    text = TEMPLATE.read_text(encoding='utf-8')
    assert 'Exec=@WS_ROOT@/scripts/run_power_switches.sh' in text
    assert 'Icon=@WS_ROOT@/scripts/power-switches.svg' in text
    assert 'Terminal=false' in text


def test_installing_writes_a_menu_entry_and_a_trusted_desktop_icon(tmp_path):
    home = tmp_path / 'home'
    (home / 'Desktop').mkdir(parents=True)
    env = dict(BARE_ENV, HOME=str(home))
    done = subprocess.run(['bash', str(LAUNCHER), '--install-launcher'], env=env,
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    menu = home / '.local' / 'share' / 'applications' / 'power-switches.desktop'
    icon = home / 'Desktop' / 'power-switches.desktop'
    assert menu.read_text() == icon.read_text()
    assert f'Exec={WS}/scripts/run_power_switches.sh' in menu.read_text()
    assert '@WS_ROOT@' not in menu.read_text()
    if shutil.which('desktop-file-validate'):
        valid = subprocess.run(['desktop-file-validate', str(menu)],
                               capture_output=True, text=True)
        assert valid.returncode == 0, valid.stdout + valid.stderr


def test_the_check_needs_nothing_from_the_shell(tmp_path):
    """The icon's environment: no ROS, no workspace, no ros.env but this one.

    It runs the INSTALLED arm_station, as the icon does, so it can only pass
    once `colcon build --packages-select arm_station` has installed this.
    """
    installed = WS / 'install' / 'arm_station' / 'lib' / 'python3.12' / 'site-packages'
    if not (installed / 'arm_station' / 'power' / 'switches.py').is_file():
        pytest.skip('install/ predates POWER SWITCHES: colcon build --packages-select arm_station')
    home = tmp_path / 'home'
    (home / '.config' / 'arm_station').mkdir(parents=True)
    (home / '.config' / 'arm_station' / 'ros.env').write_text(
        'ARM_PLUG_NODE=2\nMYCOBOT_HOST=192.168.50.2\n')
    done = subprocess.run(['bash', str(LAUNCHER), '--check'],
                          env=dict(BARE_ENV, HOME=str(home)),
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"{'real arm':<16}: Matter plug node 2, computer 192.168.50.2" in done.stdout
    assert f"{'cameras':<16}: Matter plug node 1, computer 192.168.0.246" in done.stdout
    assert 'room lights' not in done.stdout


def test_gdk_pixbuf_can_draw_the_icon():
    """GNOME draws icons with gdk-pixbuf, not Qt (test_station_launcher.py)."""
    assert '<svg' in ''.join(ICON.read_text().splitlines()[:3])
    gi = pytest.importorskip('gi')
    gi.require_version('GdkPixbuf', '2.0')
    from gi.repository import GdkPixbuf
    for size in (256, 48, 24):
        assert GdkPixbuf.Pixbuf.new_from_file_at_size(str(ICON), size, size).get_width() == size
