"""The control panel's three 7-segment displays (control-panel.md s24).

What each shows is the user's choice of 2026-10-15 (s3); which chip drives
which was found by scripts/panel_display_check.sh on 2026-12-04. Tested
here: that the station draws them, that the Pi's sender and the check
script put the same segments on the same chip (against a model of three
chained MAX7219s, as the datasheet has them), and a real panel_driver
against a fake panel. Nothing here reaches a panel.
"""

import importlib.util
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time
import types

import pytest
import yaml

from arm_station.panel import displays as pd
from arm_station.panel import wiring as pw

WS = Path(__file__).resolve().parents[3]
SENDER = WS / 'scripts' / 'panel_sender.py'
CHECKER = WS / 'scripts' / 'panel_display_check.py'
APP = Path(__file__).resolve().parents[1] / 'arm_station' / 'station_app.py'
PANEL_YAML = Path(pw.__file__).resolve().parents[1] / 'resources' / 'gamepads' / 'panel.yaml'

# control-panel.md s24, 2026-12-04: each chip's number shown alone, and the
# user naming the display it lit by the panel's own label. Written out
# here, not read from panel.yaml, so a wrong map there is caught.
MEASURED_DISPLAYS = {'speed': 0, 'mission': 1, 'time': 2}    # MAX1, MAX2, MAX3

# 17:31, for every test that does not care what time it is.
AT_17_31 = time.struct_time((2026, 12, 4, 17, 31, 0, 4, 338, 0))


class Chain:
    """Three MAX7219s, DOUT to DIN, as the datasheet has them: each rising
    CLK edge shifts DIN into the first chip's 16 bits, whose top bit goes on
    into the next chip's; LOAD's rising edge latches each chip's 16 bits
    into the register their top byte names."""

    def __init__(self, chips=3, din=10, clk=11, load=8):
        self.pins = (din, clk, load)
        self.levels = {load: 1}
        self.words = [0] * chips
        self.registers = [{} for _ in range(chips)]
        self.writes = 0

    def output(self, pin, value):
        din, clk, load = self.pins
        old = self.levels.get(pin, 0)
        value = 1 if value else 0
        self.levels[pin] = value
        if pin == clk and value and not old:
            carry = self.levels.get(din, 0)
            for k, word in enumerate(self.words):
                self.words[k] = ((word << 1) & 0xFFFF) | carry
                carry = word >> 15
        elif pin == load and value and not old:
            self.writes += 1
            for k, word in enumerate(self.words):
                self.registers[k][(word >> 8) & 0x0F] = word & 0xFF

    def text(self, chip):
        """What the chip's four digits show, as text like ' 5.12'."""
        reverse = {code: ch for ch, code in pd.FONT.items()}
        out = ''
        for digit in range(pd.DIGITS):
            code = self.registers[chip].get(1 + digit, 0)
            out += reverse[code & 0x7F] + ('.' if code & pd.DP else '')
        return out


@pytest.fixture
def sender(monkeypatch):
    """scripts/panel_sender.py, imported with its hardware stubbed out, as
    test_panel.py does."""
    rpi = types.ModuleType('RPi')
    rpi.GPIO = types.ModuleType('RPi.GPIO')
    monkeypatch.setitem(sys.modules, 'RPi', rpi)
    monkeypatch.setitem(sys.modules, 'RPi.GPIO', rpi.GPIO)
    monkeypatch.setitem(sys.modules, 'smbus', types.ModuleType('smbus'))
    spec = importlib.util.spec_from_file_location('panel_sender_displays', SENDER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def checker(sender):
    """scripts/panel_display_check.py, on the sender's stub RPi.GPIO."""
    spec = importlib.util.spec_from_file_location('panel_display_check', CHECKER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.GPIO is sender.GPIO
    return module


@pytest.fixture
def chain(sender):
    model = Chain(din=sender.DISP_DATA, clk=sender.DISP_CLOCK, load=sender.DISP_LOAD)
    sender.GPIO.output = model.output
    return model


def segments(*texts):
    return [pd.encode(t) for t in texts]


# --- the digits ------------------------------------------------------------------

def test_the_font_is_the_max7219s_own_segment_order():
    """No-decode mode, DP A B C D E F G from the top bit (datasheet, Table
    6): the codes every MAX7219 table gives."""
    assert [pd.FONT[c] for c in '0123456789-'] == [
        0x7E, 0x30, 0x6D, 0x79, 0x33, 0x5B, 0x5F, 0x70, 0x7F, 0x7B, 0x01]
    assert pd.encode('1.2.3.4.') == [0xB0, 0xED, 0xF9, 0xB3]
    assert pd.encode(pd.BLANK) == [0] * 4


@pytest.mark.parametrize('text', ['123', '12345', '1.2.3', '.123', 'ab12'])
def test_a_text_that_is_not_four_digits_is_refused(text):
    with pytest.raises(ValueError):
        pd.encode(text)


@pytest.mark.parametrize('hour, minute, text', [
    (0, 5, '12.05'), (9, 30, ' 9.30'), (12, 0, '12.00'), (13, 7, ' 1.07'),
    (23, 59, '11.59')])
def test_the_time_is_twelve_hour_with_a_dot_for_the_colon(hour, minute, text):
    when = time.struct_time((2026, 12, 4, hour, minute, 0, 4, 338, 0))
    assert pd.clock_text(when) == text
    pd.encode(text)


@pytest.mark.parametrize('seconds, text', [
    (None, '    '), (0, ' 0.00'), (59.9, ' 0.59'), (312, ' 5.12'), (600, '10.00'),
    (5999, '99.59'), (6000, '99.59'), (90000, '99.59'), (-3, ' 0.00')])
def test_the_mission_time_is_minutes_and_seconds(seconds, text):
    assert pd.mission_text(seconds) == text
    pd.encode(text)


@pytest.mark.parametrize('mm_per_s, text', [
    (None, '    '), (0.4, '   0'), (37.4, '  37'), (37.6, '  38'), (12345, '9999')])
def test_the_speed_is_whole_mm_per_s(mm_per_s, text):
    assert pd.speed_text(mm_per_s) == text
    pd.encode(text)


# --- which chip is which ---------------------------------------------------------

def test_the_displays_are_on_the_chips_measured():
    wiring = pw.load()[0]
    assert wiring.display_chips == 3
    assert wiring.displays == MEASURED_DISPLAYS
    assert set(wiring.displays) == set(pd.NAMES)


def layout_with(**outputs):
    data = yaml.safe_load(PANEL_YAML.read_text(encoding='utf-8'))
    data['wiring']['outputs'].update(outputs)
    return data


@pytest.mark.parametrize('change, said', [
    ({'displays': {'clock': 'MAX1'}}, 'not a display'),
    ({'displays': {'time': 'MAX4'}}, 'not a chip in display_chain'),
    ({'displays': {'time': 'MAX1', 'speed': 'MAX1'}}, "MAX1 is also time's"),
    ({'display_chain': []}, 'list the MAX7219s'),
    ({'display_chain': ['MAX1', 'MAX1', 'MAX3']}, 'listed twice'),
    ({'displays': ['time']}, 'each display by name'),
])
def test_a_wrong_displays_map_says_what_is_wrong(change, said):
    with pytest.raises(pw.WiringError, match=re.escape(said)):
        pw.from_dict(layout_with(**change))


def test_a_panel_with_no_displays_has_none():
    data = layout_with()
    del data['wiring']['outputs']['displays'], data['wiring']['outputs']['display_chain']
    wiring = pw.from_dict(data)[0]
    assert (wiring.display_chips, wiring.displays) == (0, {})


def test_the_line_puts_each_display_on_its_chip_and_blanks_the_rest():
    wiring = pw.load()[0]
    line = pd.displays_line(wiring, {'time': '12.34', 'speed': '  37', 'nonsense': '8888'})
    #                          MAX1 '  37'  MAX2 blank    MAX3 '12.34'
    assert line == 'DISPLAYS seg=' + '00007970' + '00000000' + '30ed7933' + '\n'


# --- the Pi's end -----------------------------------------------------------------

def test_the_pi_reads_exactly_the_line_the_station_writes(sender):
    wiring = pw.load()[0]
    texts = {'time': '12.34', 'mission': ' 5.12', 'speed': '  37'}
    drawn = sender.displays_from(pd.displays_line(wiring, texts), wiring.display_chips)
    assert drawn == [pd.encode(texts[name]) for name in sorted(
        wiring.displays, key=wiring.displays.get)]
    line = pd.displays_line(wiring, texts)
    assert sender.displays_from(line, wiring.display_chips + 1) is None
    assert sender.displays_from('LIGHTS out=1', wiring.display_chips) is None
    assert sender.DISP_DIGITS == pd.DIGITS


def test_each_chip_shows_its_own_digits_and_every_setting(sender, chain):
    sender.write_displays(segments('  37', ' 5.12', '12.34'), 15)
    assert [chain.text(k) for k in range(3)] == ['  37', ' 5.12', '12.34']
    for registers in chain.registers:
        # Not in display test, no decoding, four digits scanned, full
        # brightness, awake (datasheet, Table 2).
        assert {r: registers[r] for r in (0x0F, 0x09, 0x0B, 0x0A, 0x0C)} == {
            0x0F: 0, 0x09: 0, 0x0B: 3, 0x0A: 15, 0x0C: 1}


def test_only_the_digit_rows_that_change_are_sent(sender, chain):
    before = segments('  37', ' 5.12', '12.34')
    sender.write_displays(before, 15)
    writes = chain.writes
    sender.write_changed_digits(segments('  37', ' 5.13', '12.34'), before)
    assert chain.writes - writes == 1
    assert [chain.text(k) for k in range(3)] == ['  37', ' 5.13', '12.34']


def test_with_no_station_the_pi_shows_dashes_and_the_stations_once_heard(sender, chain):
    shown = sender.Displays(3, 15)
    assert shown.step(0.0)
    assert [chain.text(k) for k in range(3)] == ['----'] * 3
    shown.heard(segments('  37', ' 5.12', '12.34'), 0.1)
    assert shown.step(0.1)
    assert [chain.text(k) for k in range(3)] == ['  37', ' 5.12', '12.34']
    shown.step(0.1 + sender.STATION_QUIET_S + 0.01)
    assert [chain.text(k) for k in range(3)] == ['----'] * 3


def test_an_upset_chip_comes_right_within_a_second(sender, chain):
    """A spike can flip a MAX7219's registers. One register is sent again
    every DISP_REFRESH_STEP_S, in turn, so every one within nine steps."""
    shown = sender.Displays(3, 15)
    shown.heard(segments('  37', ' 5.12', '12.34'), 0.0)
    shown.step(0.0)
    chain.registers[1].update({0x0C: 0, 0x0F: 1, 0x0B: 0, 0x02: 0x7F})
    now, writes = 0.0, chain.writes
    while now < 1.0:
        shown.heard(shown.station, now)
        shown.step(now)
        now += 0.002                  # the sender's loop, roughly: 1 ms sleeps
    assert chain.writes - writes <= 1.0 / sender.DISP_REFRESH_STEP_S + 1
    assert len(sender.display_rows(shown.station, 15)) * sender.DISP_REFRESH_STEP_S <= 1.0
    assert chain.text(1) == ' 5.12'
    assert {r: chain.registers[1][r] for r in (0x0C, 0x0F, 0x0B)} == {0x0C: 1, 0x0F: 0, 0x0B: 3}


def test_the_pi_goes_dark_on_the_way_out(sender, chain):
    sender.write_displays(segments('  37', ' 5.12', '12.34'), 15)
    sender.displays_dark(3)
    assert [chain.text(k) for k in range(3)] == [pd.BLANK] * 3
    assert all(r[0x0C] == 0 and r[0x0F] == 0 for r in chain.registers)


def test_the_check_writes_each_pattern_as_the_sender_does(sender, checker):
    """panel_display_check.py says a digit that lit in it lights for the
    station too: the same pins, and the same edges in the same order."""
    calls = []
    sender.GPIO.output = lambda pin, value: calls.append((pin, value))
    texts = ['  37', ' 5.12', '12.34']
    checker.show(texts, 15, 0.0)
    checked = calls[:]
    del calls[:]
    sender.write_displays(segments(*texts), 15)
    assert checked == calls and len(calls) == 9 * (3 * 16 * 3 + 2)
    del calls[:]
    checker.dark(0.0)
    checked = calls[:]
    del calls[:]
    sender.displays_dark(3)
    assert checked == calls
    assert (checker.DIN, checker.CLK, checker.LOAD) == (
        sender.DISP_DATA, sender.DISP_CLOCK, sender.DISP_LOAD)
    assert checker.FONT == pd.FONT and checker.CHIPS == pw.load()[0].display_chips


# --- the speed -------------------------------------------------------------------

def moving(meter, start, seconds, speed_m_s, x0=0.2, hz=100):
    """Feed `meter` TF at `hz` for `seconds`, the tip moving along x."""
    for i in range(int(seconds * hz) + 1):
        t = start + i / hz
        meter.add(t, 1000.0 + t, (x0 + speed_m_s * (t - start), 0.0, 0.1))
    return start + seconds


def test_the_speed_is_how_far_the_tip_went_over_the_window():
    meter = pd.SpeedMeter()
    end = moving(meter, 0.0, 1.0, 0.037)
    assert meter.mm_per_s(end) == pytest.approx(37.0)


def test_a_still_arm_reads_0_and_a_gone_one_nothing():
    meter = pd.SpeedMeter()
    end = moving(meter, 0.0, 0.3, 0.0)
    assert meter.mm_per_s(end) == 0.0
    assert meter.mm_per_s(end + pd.SPEED_STALE_S + 0.01) is None


def test_the_speed_forgets_what_is_older_than_its_window():
    meter = pd.SpeedMeter()
    end = moving(meter, 0.0, 1.0, 0.05)
    end = moving(meter, end + 0.01, pd.SPEED_WINDOW_S + 0.05, 0.0, x0=0.25)
    assert meter.mm_per_s(end) == 0.0


def test_the_same_transform_read_again_is_not_a_new_one():
    meter = pd.SpeedMeter()
    meter.add(0.0, 5.0, (0.2, 0.0, 0.1))
    meter.add(0.5, 5.0, (0.2, 0.0, 0.1))         # TF has not moved on
    assert meter.mm_per_s(0.5) is None
    assert meter.mm_per_s(0.0 + pd.SPEED_STALE_S + 0.01) is None


def test_a_stamp_that_goes_back_starts_the_speed_over():
    """Another arm's clock (the twin's simulated time, the real arm's wall
    time) is not a jump of a metre."""
    meter = pd.SpeedMeter()
    meter.add(0.0, 100.0, (0.0, 0.0, 0.0))
    meter.add(0.1, 100.1, (0.0037, 0.0, 0.0))
    assert meter.mm_per_s(0.1) == pytest.approx(37.0)
    meter.add(0.2, 3.0, (1.0, 0.0, 0.0))
    assert meter.mm_per_s(0.2) is None
    meter.add(0.3, 3.1, (1.0, 0.0, 0.0))
    assert meter.mm_per_s(0.3) == 0.0


# --- what panel_driver sends --------------------------------------------------------

def out_with(tool=None, wall=None):
    clock = wall if wall is not None else {'t': 1000.0}
    return pd.DisplaysOut(pw.load()[0], tool=tool, wall=lambda: clock['t'],
                          local=lambda _t: AT_17_31)


def test_with_no_gui_and_no_arm_only_the_time_shows():
    assert out_with().texts(0.0) == {'time': ' 5.31', 'mission': '    ', 'speed': '    '}


def test_a_running_mission_counts_on_from_the_guis_stamp():
    clock = {'t': 1000.0}
    out = out_with(wall=clock)
    out.mission_clock((True, 0.0, 1000.0 - 312.4))
    assert out.texts(0.0)['mission'] == ' 5.12'
    clock['t'] += 60
    assert out.texts(0.0)['mission'] == ' 6.12'
    out.mission_clock((False, 75.0, 900.0))       # stopped: its time, however late
    assert out.texts(0.0)['mission'] == ' 1.15'
    out.mission_clock(None)                        # the GUI has gone
    assert out.texts(0.0)['mission'] == pd.BLANK


def test_the_speed_display_reads_tf_through_its_tool():
    moved = {'t': 0.0}
    out = out_with(tool=lambda: (100.0 + moved['t'], (0.2 + 0.037 * moved['t'], 0.0, 0.1)))
    now = 0.0
    while now < 1.0:
        moved['t'] = now
        text = out.texts(now)['speed']
        now += 0.02
    assert text == '  37'
    assert out_with(tool=lambda: None).texts(0.0)['speed'] == pd.BLANK


def test_a_line_goes_on_every_change_and_twice_a_second_whatever():
    out = out_with()
    first = out.take(0.0)
    assert re.fullmatch(rb'DISPLAYS seg=[0-9a-f]{24}\n', first)
    assert out.take(0.1) == b''
    assert out.take(pd.RESEND_S) == first
    out.mission_clock((False, 5.0, 0.0))
    assert out.take(pd.RESEND_S + 0.01) not in (b'', first)
    assert out.take(pd.RESEND_S + 0.02) == b''
    out.restart()
    assert out.take(pd.RESEND_S + 0.03) != b''


# --- the GUI's mission clock -------------------------------------------------------

def timer_at(start=1000.0):
    clock = {'t': start}
    sent = []
    timer = pd.MissionTimer(lambda running, seconds, stamp: sent.append(
        (running, seconds, stamp)), wall=lambda: clock['t'])
    return timer, sent, clock


def test_the_mission_clock_starts_stopped_at_0():
    _timer, sent, _clock = timer_at()
    assert sent == [(False, 0.0, 1000.0)]


def test_start_mission_starts_it_and_mission_accomplished_stops_it():
    timer, sent, clock = timer_at()
    timer.mission_opened(object())
    clock['t'] += 30                       # reading the briefing
    assert len(sent) == 1
    timer.step_changed(0)                  # START MISSION
    assert sent[-1] == (True, 0.0, 1030.0)
    clock['t'] += 100
    timer.step_changed(1)
    timer.step_changed(2)
    clock['t'] += 212
    timer.mission_completed(object())
    assert sent[-1] == (False, 312.0, 1342.0) and len(sent) == 3


def test_back_to_the_briefing_and_start_again_does_not_start_it_over():
    timer, sent, clock = timer_at()
    timer.mission_opened(object())
    timer.step_changed(0)
    clock['t'] += 50
    timer.step_changed(1)
    timer.step_changed(0)                  # back to step 1
    timer.step_changed(0)                  # back to the briefing, and START again
    assert len(sent) == 2 and timer.running


def test_the_list_stops_it_and_its_time_stays_until_the_next_start():
    timer, sent, clock = timer_at()
    timer.mission_opened(object())
    timer.step_changed(0)
    clock['t'] += 40
    timer.mission_closed()
    assert sent[-1] == (False, 40.0, 1040.0)
    timer.mission_opened(object())         # the next mission's briefing
    clock['t'] += 20
    assert len(sent) == 3                  # still showing 0.40
    timer.step_changed(0)
    assert sent[-1] == (True, 0.0, 1060.0)


def test_a_step_with_no_mission_opened_starts_nothing():
    timer, sent, _clock = timer_at()
    timer.step_changed(0)
    timer.mission_opened(object())
    timer.step_changed(0)
    timer.mission_completed(object())
    timer.step_changed(0)                  # after MISSION ACCOMPLISHED
    assert [s[0] for s in sent] == [False, True, False]


def test_the_gui_starts_its_mission_clock_after_the_bridge():
    """Made after bridge.start(), so its first time goes out; and fed by all
    four of the mission panel's signals."""
    source = APP.read_text(encoding='utf-8')
    started = [m.start() for m in re.finditer(r'^\s*bridge\.start\(\)$', source, re.M)]
    made = [m.start() for m in re.finditer(
        r'^\s*mission_timer = MissionTimer\(bridge\.publish_mission_clock\)$', source, re.M)]
    assert len(started) == 1 and len(made) == 1 and made[0] > started[0]
    for signal, slot in (('mission_started', 'mission_opened'),
                         ('step_changed', 'step_changed'),
                         ('mission_completed', 'mission_completed'),
                         ('mission_closed', 'mission_closed')):
        assert f'missions.{signal}.connect(mission_timer.{slot})' in source, signal


def test_the_bridge_sends_the_clock_with_its_stamp_by_the_wall():
    from arm_station.ros import bridge as br
    if br.MissionClock is None:
        pytest.skip('arm_interfaces has no MissionClock: colcon build it')
    bridge = br.StationBridge.__new__(br.StationBridge)
    sent = []
    bridge._node = object()
    bridge._mission_clock_pub = types.SimpleNamespace(publish=sent.append)
    bridge.publish_mission_clock(True, 0.0, 1764870000.25)
    msg = sent[0]
    assert (msg.stamp.sec, msg.stamp.nanosec, msg.running, msg.seconds) == (
        1764870000, 250_000_000, True, 0.0)


# --- a real panel_driver ------------------------------------------------------------

def decode(line):
    """{chip: text} from a DISPLAYS line, by Chain's reading of the font."""
    raw = bytes.fromhex(line.split('=', 1)[1])
    reverse = {code: ch for ch, code in pd.FONT.items()}
    texts = {}
    for chip in range(len(raw) // pd.DIGITS):
        text = ''
        for code in raw[chip * pd.DIGITS:(chip + 1) * pd.DIGITS]:
            text += reverse[code & 0x7F] + ('.' if code & pd.DP else '')
        texts[chip] = text
    return texts


def test_the_driver_sends_the_time_the_mission_and_the_speed(tmp_path, monkeypatch):
    """A real panel_driver, fed lines by a local fake panel, on a private
    domain, while this test publishes a stopped mission clock at 5:12 and a
    gripper moving at 37 mm/s. Nothing but this test is on that domain."""
    msgs = pytest.importorskip('arm_interfaces.msg')
    if not hasattr(msgs, 'MissionClock'):
        pytest.skip('arm_interfaces has no MissionClock: colcon build it')
    import rclpy
    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
    from geometry_msgs.msg import TransformStamped
    from tf2_ros import TransformBroadcaster

    domain = 88
    monkeypatch.setenv('ROS_AUTOMATIC_DISCOVERY_RANGE', 'LOCALHOST')
    monkeypatch.delenv('FASTRTPS_DEFAULT_PROFILES_FILE', raising=False)

    server = socket.socket()
    server.bind(('127.0.0.1', 0))
    server.listen(1)
    heard, done = [], threading.Event()

    def serve():
        conn, _ = server.accept()
        with conn:
            conn.settimeout(0.02)
            pending = b''
            while not done.is_set():
                try:
                    conn.sendall(b'RAW seq=0 bits=' + b'1' * 40 + b' adc=-,-,-\n')
                except OSError:
                    return
                try:
                    pending += conn.recv(4096)
                except socket.timeout:
                    pass
                except OSError:
                    return
                *lines, pending = pending.split(b'\n')
                heard.extend(x.decode('ascii') for x in lines if x.startswith(b'DISPLAYS'))
    threading.Thread(target=serve, daemon=True).start()

    context = rclpy.Context()
    rclpy.init(context=context, domain_id=domain)
    node = rclpy.create_node('display_test', context=context)
    latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                         reliability=ReliabilityPolicy.RELIABLE)
    clock_pub = node.create_publisher(msgs.MissionClock, pd.MISSION_CLOCK_TOPIC, latched)
    stamp = time.time()
    msg = msgs.MissionClock(running=False, seconds=312.0)
    msg.stamp.sec, msg.stamp.nanosec = int(stamp), int((stamp % 1) * 1e9)
    clock_pub.publish(msg)
    tf = TransformBroadcaster(node)
    start = time.time()

    def move():
        while not done.is_set():
            now = time.time()
            t = TransformStamped()
            t.header.stamp.sec, t.header.stamp.nanosec = int(now), int((now % 1) * 1e9)
            t.header.frame_id, t.child_frame_id = pd.ARM_FRAME, pd.TOOL_FRAME
            t.transform.translation.x = 0.2 + 0.037 * (now - start)
            t.transform.rotation.w = 1.0
            tf.sendTransform(t)
            time.sleep(0.01)
    mover = threading.Thread(target=move, daemon=True)
    mover.start()

    (tmp_path / 'arm_station').mkdir()
    (tmp_path / 'arm_station' / 'panel.toml').write_text(
        f'host = "127.0.0.1"\nport = {server.getsockname()[1]}\n', encoding='utf-8')
    env = dict(os.environ, XDG_CONFIG_HOME=str(tmp_path), ROS_DOMAIN_ID=str(domain),
               ROS_AUTOMATIC_DISCOVERY_RANGE='LOCALHOST')
    env.pop('FASTRTPS_DEFAULT_PROFILES_FILE', None)
    import arm_station
    proc = subprocess.Popen(
        [sys.executable, '-c', 'import sys; from arm_station.panel import node; sys.exit(node.main())'],
        cwd=Path(arm_station.__file__).resolve().parents[1], env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    want = {MEASURED_DISPLAYS['mission']: ' 5.12', MEASURED_DISPLAYS['speed']: '  37'}
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if heard and all(decode(heard[-1])[k] == v for k, v in want.items()):
                break
            time.sleep(0.1)
        last = heard[-1] if heard else None
        clocks = {pd.clock_text(time.localtime(time.time() - back)) for back in (0, 60)}
    finally:
        done.set()
        proc.send_signal(2)
        try:
            _, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            _, err = proc.communicate()
        mover.join(1.0)
        server.close()
        node.destroy_node()
        rclpy.shutdown(context=context)
    assert last is not None, err
    texts = decode(last)
    assert {k: texts[k] for k in want} == want, (heard[-5:], err[-2000:])
    assert texts[MEASURED_DISPLAYS['time']] in clocks, texts
