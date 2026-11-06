"""
magnet_driver, with the relay running for real against a fake ESP32.

The local backend runs the same relay the Jetson runs, so everything but ssh
is exercised here. The jetson backend is only ever BUILT in these tests,
never started: its command line is checked to carry the relay intact, and
the address in it is 192.0.2.1, RFC 5737's unroutable block.

This package has no conftest isolating ROS the way arm_teleop's does, so
the fixture puts these nodes on domain 97, localhost only, before rclpy
starts: a /magnet/command published here must never reach a live station.
"""
import base64
import time

from arm_hardware.magnet_driver import (jetson_argv, MagnetDriver,
                                        parse_state, relay_source)
from fake_esp32 import FakeEsp32
import pytest
import rclpy
from rclpy.parameter import Parameter
from std_msgs.msg import Bool, Float32


@pytest.fixture
def ros(monkeypatch):
    monkeypatch.setenv('ROS_DOMAIN_ID', '97')
    monkeypatch.setenv('ROS_AUTOMATIC_DISCOVERY_RANGE', 'LOCALHOST')
    monkeypatch.delenv('MYCOBOT_HOST', raising=False)
    rclpy.init()
    yield
    rclpy.shutdown()


class Driver:
    """A live MagnetDriver whose published states are kept in a list."""

    def __init__(self, **params):
        overrides = [Parameter(k, value=v) for k, v in params.items()]
        self.node = MagnetDriver(parameter_overrides=overrides)
        self.states = []
        self.node.state_pub.publish = lambda msg: self.states.append(msg.data)

    def run_until(self, condition, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.node.tick()
            if condition():
                return
            time.sleep(0.02)
        raise AssertionError(f'not true within {timeout} s')

    def close(self):
        self.node.destroy_node()


@pytest.fixture
def board():
    fake = FakeEsp32()
    yield fake
    fake.close()


@pytest.fixture
def driver(ros, board):
    live = Driver(backend='local', device=board.device)
    live.run_until(lambda: live.node.ready)
    yield live
    live.close()


def test_states_are_read_from_the_esp32s_words():
    assert parse_state('MAGNET ON 1234') is True
    assert parse_state('MAGNET OFF 0') is False
    assert parse_state('MAGNET BOOT') is None
    # Reversed is powered: it holds plain steel as on does (D-059).
    assert parse_state('MAGNET REVERSE 77') is True
    assert parse_state('RELAY READY /dev/ttyUSB0') is None


def test_the_jetson_command_carries_the_relay_intact():
    argv = jetson_argv('er', '192.0.2.1', 'auto')
    assert argv[0] == 'ssh' and 'BatchMode=yes' in argv
    assert 'er@192.0.2.1' in argv
    remote = argv[-1]
    code = remote.split("' ", 1)[1].split(' ', 1)[0]
    assert base64.b64decode(code) == relay_source()
    assert remote.endswith('--device auto')


def test_fake_backend_reports_whatever_it_is_told(ros):
    live = Driver(backend='fake')
    try:
        live.node.on_command(Bool(data=True))
        live.node.on_command(Bool(data=False))
        assert live.states == [True, False]
    finally:
        live.close()


def test_board_backend_says_what_the_board_said_not_what_was_asked(ros):
    """The real arm's backend since D-058: flashlight_driver owns the board."""
    live = Driver(backend='board')
    sent = []
    live.node.board_pub.get_subscription_count = lambda: 1
    live.node.board_pub.publish = lambda msg: sent.append(msg.data)
    try:
        live.node.on_command(Bool(data=True))
        assert sent == [True]
        assert live.states == []
        live.node.on_board_state(Bool(data=True))
        assert live.states == [True]
        live.node.on_command(Bool(data=False))
        live.node.on_board_state(Bool(data=False))
        assert sent == [True, False] and live.states == [True, False]
    finally:
        live.close()


def test_board_backend_with_no_owner_drops_the_command(ros):
    """With no flashlight_driver (no flashlight.toml), nothing is kept."""
    live = Driver(backend='board')
    sent = []
    live.node.board_pub.get_subscription_count = lambda: 0
    live.node.board_pub.publish = lambda msg: sent.append(msg.data)
    try:
        live.node.on_command(Bool(data=True))
        assert sent == [] and live.states == []
    finally:
        live.close()


def spin_for(node, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.02)


def test_fake_backend_shows_a_reverse_as_on_then_off(ros):
    """What a reversed magnet does to plain steel: holds it, then lets go."""
    live = Driver(backend='fake')
    try:
        live.node.on_reverse(Float32(data=0.2))
        assert live.states == [True]
        spin_for(live.node, 0.6)
        assert live.states == [True, False]
    finally:
        live.close()


def test_fake_backend_command_during_a_reverse_ends_it(ros):
    live = Driver(backend='fake')
    try:
        live.node.on_reverse(Float32(data=0.3))
        live.node.on_command(Bool(data=True))
        spin_for(live.node, 0.6)
        assert live.states == [True, True]
    finally:
        live.close()


def test_board_backend_passes_a_reverse_on(ros):
    live = Driver(backend='board')
    sent = []
    live.node.board_reverse_pub.get_subscription_count = lambda: 1
    live.node.board_reverse_pub.publish = lambda msg: sent.append(msg.data)
    try:
        live.node.on_reverse(Float32(data=2.0))
        assert sent == [2.0] and live.states == []
        live.node.board_reverse_pub.get_subscription_count = lambda: 0
        live.node.on_reverse(Float32(data=2.0))
        assert sent == [2.0]
    finally:
        live.close()


def test_the_magnets_own_board_cannot_reverse_so_it_is_dropped(ros):
    live = Driver(backend='local', device='/dev/no-such-magnet',
                  retry_period=60.0)
    try:
        live.node.on_reverse(Float32(data=2.0))
        assert live.states == []
    finally:
        live.close()


def test_jetson_without_an_address_is_refused(ros):
    with pytest.raises(RuntimeError, match='host'):
        MagnetDriver(parameter_overrides=[Parameter('backend',
                                                    value='jetson')])


def test_an_unknown_backend_is_refused(ros):
    with pytest.raises(RuntimeError, match='backend'):
        MagnetDriver(parameter_overrides=[Parameter('backend',
                                                    value='usb')])


def test_the_state_comes_from_the_board_not_from_the_command(driver, board):
    driver.run_until(lambda: driver.states)     # the first STATE answer
    assert driver.states == [False]
    driver.node.on_command(Bool(data=True))
    driver.run_until(lambda: driver.states[-1] is True)
    assert board.on


def test_a_board_reboot_publishes_off(driver, board):
    driver.node.on_command(Bool(data=True))
    driver.run_until(lambda: driver.states and driver.states[-1] is True)
    board.reboot()
    driver.run_until(lambda: driver.states[-1] is False)
    assert 'restarted' in driver.node.last_error


def test_a_command_with_no_link_is_dropped_not_kept(ros):
    live = Driver(backend='local', device='/dev/no-such-magnet',
                  retry_period=60.0)
    try:
        live.run_until(lambda: live.node.last_error is not None)
        assert 'cannot open' in live.node.last_error
        live.node.on_command(Bool(data=True))
        assert live.states == []
    finally:
        live.close()


def test_a_failed_link_is_retried_and_reported_once(ros):
    live = Driver(backend='local', device='/dev/no-such-magnet',
                  retry_period=0.2)
    starts = []
    real_start = live.node.start_link

    def counting_start():
        starts.append(time.monotonic())
        real_start()

    live.node.start_link = counting_start
    warnings = []
    live.node.report_error = _wrap(live.node.report_error, warnings)
    try:
        live.run_until(lambda: len(starts) >= 2 and warnings, timeout=10.0)
        assert len(warnings) == 1, warnings
        assert 'cannot open' in warnings[0]
    finally:
        live.close()


def _wrap(report, seen):
    def wrapped(text):
        if text != report.__self__.last_error:
            seen.append(text)
        report(text)
    return wrapped
