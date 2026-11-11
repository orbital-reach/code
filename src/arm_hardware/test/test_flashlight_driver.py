"""
flashlight_driver, with the relay running for real against a fake ESP32.

As test_magnet_driver.py does: the local backend runs the same relay the
Jetson would, so everything but ssh is exercised here, and the jetson
backend is only ever BUILT, its address 192.0.2.1 (RFC 5737, unroutable).
The nodes are on domain 97, localhost only, so a level published here never
reaches a live station.
"""
import base64
import math
import time

from arm_hardware import flashlight_driver, flashlight_relay
from arm_hardware.flashlight_driver import (DOOR_ASK_S, DOOR_CLOSED,
                                            DOOR_OPEN, DOOR_STALE_S,
                                            DOOR_UNKNOWN, duty_for,
                                            FlashlightDriver, IMU_ASK_MS,
                                            IMU_SAMPLE_S, OFFLINE, ONLINE,
                                            parse_door, parse_imu,
                                            parse_imuq, parse_light,
                                            parse_vib, read_config,
                                            VIB_ASK_MS, VIB_WINDOW_S)
from arm_hardware.magnet_driver import jetson_argv, MagnetDriver, relay_source
from fake_flashlight import FakeFlashlight
import pytest
import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.parameter import Parameter
from rclpy.qos import DurabilityPolicy, QoSProfile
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
    """A live FlashlightDriver whose published states are kept in a list."""

    def __init__(self, **params):
        overrides = [Parameter(k, value=v) for k, v in params.items()]
        self.node = FlashlightDriver(parameter_overrides=overrides)
        self.states = []
        self.node.state_pub.publish = lambda msg: self.states.append(msg.data)
        self.magnets = []
        self.node.magnet_pub.publish = \
            lambda msg: self.magnets.append(msg.data)
        self.doors = []
        self.node.door_pub.publish = lambda msg: self.doors.append(msg.data)
        self.vibrations = []
        if self.node.vib_pub is not None:
            self.node.vib_pub.publish = \
                lambda msg: self.vibrations.append(msg)
        self.imus = []
        if self.node.imu_pub is not None:
            self.node.imu_pub.publish = lambda msg: self.imus.append(msg)

    def windows(self):
        """Every (low, high, mean) published, in order."""
        return [w for msg in self.vibrations
                for w in zip(msg.low_mv, msg.high_mv, msg.mean_mv)]

    def run_until(self, condition, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.node.tick()
            if condition():
                return
            time.sleep(0.02)
        raise AssertionError(f'not true within {timeout} s')

    def level(self, value):
        self.node.on_level(Float32(data=value))

    def magnet(self, on):
        self.node.on_magnet_command(Bool(data=on))

    def close(self):
        self.node.destroy_node()


@pytest.fixture
def board():
    fake = FakeFlashlight()
    yield fake
    fake.close()


@pytest.fixture
def driver(ros, board):
    live = Driver(backend='local', device=board.device)
    live.run_until(lambda: live.node.ready and live.node.sent is not None)
    yield live
    live.close()


def test_the_level_is_a_duty_that_looks_even():
    assert duty_for(0.0) == 0
    assert duty_for(1.0) == 255
    # Any level above dark glows, however low.
    assert duty_for(0.01) == 1
    duties = [duty_for(i / 20) for i in range(21)]
    assert duties == sorted(duties)
    # Half way on the slider is well under half the duty: gamma, not linear.
    assert duty_for(0.5) < 128 / 2


def test_a_level_out_of_range_is_held_to_it():
    assert duty_for(-0.5) == 0
    assert duty_for(7.0) == 255


def test_the_duty_is_read_from_the_esp32s_words():
    assert parse_light('LIGHT 200 1234') == 200
    assert parse_light('LIGHT 0 5') == 0
    assert parse_light('FLASHLIGHT BOOT') is None
    assert parse_light('RELAY READY /dev/ttyUSB0') is None


def test_the_jetson_command_carries_the_flashlights_relay_intact():
    argv = jetson_argv('er', '192.0.2.1', 'auto', relay=flashlight_relay)
    assert argv[0] == 'ssh' and 'er@192.0.2.1' in argv
    code = argv[-1].split("' ", 1)[1].split(' ', 1)[0]
    assert base64.b64decode(code) == relay_source(flashlight_relay)
    assert base64.b64decode(code) != relay_source()


def test_the_config_file_names_the_board(tmp_path):
    path = tmp_path / 'flashlight.toml'
    path.write_text('board = "jetson"\n')
    assert read_config(path) == {'backend': 'jetson', 'device': 'auto'}
    path.write_text('board = "local"\ndevice = "/dev/ttyUSB3"\n')
    assert read_config(path) == {'backend': 'local', 'device': '/dev/ttyUSB3'}
    path.write_text('board = "usb"\n')
    with pytest.raises(RuntimeError, match='board'):
        read_config(path)


def test_the_config_file_wins_over_the_parameters(ros, tmp_path):
    path = tmp_path / 'flashlight.toml'
    path.write_text('board = "jetson"\n')
    with pytest.raises(RuntimeError, match='host'):
        FlashlightDriver(parameter_overrides=[
            Parameter('backend', value='local'),
            Parameter('config', value=str(path))])


def test_jetson_without_an_address_is_refused(ros):
    with pytest.raises(RuntimeError, match='host'):
        FlashlightDriver(parameter_overrides=[Parameter('backend',
                                                        value='jetson')])


def test_an_unknown_backend_is_refused(ros):
    with pytest.raises(RuntimeError, match='backend'):
        FlashlightDriver(parameter_overrides=[Parameter('backend',
                                                        value='fake')])


def test_online_is_said_once_the_board_answers(driver):
    assert driver.states == [ONLINE]


def test_a_level_reaches_the_board(driver, board):
    driver.level(1.0)
    driver.run_until(lambda: board.level == 255)
    driver.level(0.0)
    driver.run_until(lambda: board.level == 0)


def test_only_the_latest_level_goes(driver, board):
    """A dragged slider sends many; the board is sent where it stopped."""
    for value in (0.2, 0.4, 0.6, 0.8):
        driver.level(value)
    driver.run_until(lambda: board.level == duty_for(0.8))
    lights = [line for line in board.received if line.startswith('LIGHT')]
    assert lights == [f'LIGHT {duty_for(0.8)}'], lights


def test_a_level_asked_for_before_the_board_answered_is_sent_when_it_does(ros,
                                                                          board):
    live = Driver(backend='local', device=board.device)
    try:
        live.level(1.0)
        live.run_until(lambda: board.level == 255)
        assert live.states == [ONLINE]
    finally:
        live.close()


def test_a_board_that_restarts_gets_its_level_back(driver, board):
    driver.level(1.0)
    driver.run_until(lambda: board.level == 255)
    board.reboot()
    assert board.level == 0
    driver.run_until(lambda: board.level == 255)


def test_a_lost_link_is_offline_and_the_level_comes_back_with_it(driver,
                                                                 board):
    """
    The relay ending is what a dropped ssh, or an unplugged board, looks like.

    Closing the fake's pty does not do it: its reader thread, blocked on the
    fd, keeps the file open.
    """
    driver.node.set_parameters([Parameter('retry_period', value=0.2)])
    driver.level(1.0)
    driver.run_until(lambda: board.level == 255)
    driver.node.link.proc.kill()
    driver.run_until(lambda: driver.states[-1] == OFFLINE)
    # It lost its power while the link was down, so it came back dark.
    board.level = 0
    driver.run_until(lambda: board.level == 255, timeout=10.0)
    assert driver.states == [ONLINE, OFFLINE, ONLINE]


def test_no_board_is_offline_said_once(ros):
    live = Driver(backend='local', device='/dev/no-such-flashlight',
                  retry_period=0.2)
    starts = []
    real_start = live.node.start_link

    def counting_start():
        starts.append(time.monotonic())
        real_start()

    live.node.start_link = counting_start
    try:
        live.run_until(lambda: len(starts) >= 3, timeout=10.0)
        assert live.states == [OFFLINE]
        assert live.doors == [DOOR_UNKNOWN]
        assert 'cannot open' in live.node.last_error
    finally:
        live.close()


def test_nothing_is_said_before_the_first_try_ends(ros):
    fake = FakeFlashlight(silent=True)
    live = Driver(backend='local', device=fake.device)
    try:
        live.node.tick()
        assert live.states == []
        assert live.doors == []
    finally:
        live.close()
        fake.close()


def test_the_light_goes_out_when_the_driver_stops(ros, board):
    live = Driver(backend='local', device=board.device)
    live.level(1.0)
    live.run_until(lambda: board.level == 255)
    live.close()
    end = time.monotonic() + 5.0
    while board.level != 0 and time.monotonic() < end:
        time.sleep(0.02)
    assert board.level == 0


# -- the magnet on the same board (D-058) -----------------------------------


def test_the_boards_magnet_answer_is_published(driver, board):
    # The first answer's, then the answer to the start's OFF.
    driver.run_until(lambda: driver.magnets == [False, False])
    driver.magnet(True)
    driver.run_until(lambda: board.magnet and driver.magnets[-1] is True)
    driver.magnet(False)
    driver.run_until(lambda: not board.magnet and driver.magnets[-1] is False)
    assert driver.magnets == [False, False, True, False]


def test_the_station_starts_with_the_magnet_off(ros, board):
    """The user, 2026-11-05: "magnet should always start in off state"."""
    board.magnet = True             # left on by the last station
    live = Driver(backend='local', device=board.device)
    try:
        live.run_until(lambda: not board.magnet)
        assert board.received.count('MAGNET OFF') == 1
    finally:
        live.close()


def test_a_link_found_again_leaves_the_magnet_as_it_is(driver, board):
    """Only the station's start switches it off: a blip must not drop a part."""
    driver.node.set_parameters([Parameter('retry_period', value=0.2)])
    driver.magnet(True)
    driver.run_until(lambda: board.magnet)
    driver.node.link.proc.kill()
    driver.run_until(lambda: driver.states[-1] == OFFLINE)
    driver.run_until(lambda: driver.states[-1] == ONLINE, timeout=10.0)
    assert board.magnet is True
    assert board.received.count('MAGNET OFF') == 1, board.received


def test_a_reverse_goes_to_the_board_and_is_capped_at_its_five_seconds(driver,
                                                                       board):
    driver.node.on_magnet_reverse(Float32(data=0.2))
    driver.run_until(lambda: board.reversals == [200] and not board.magnet
                     and driver.magnets[-1] is False)
    assert True in driver.magnets[2:]       # REVERSE, said as on
    driver.node.on_magnet_reverse(Float32(data=9.0))
    driver.run_until(lambda: board.reversals == [200, 5000])


def test_a_magnet_command_before_the_link_is_up_is_dropped_not_kept(ros,
                                                                    board):
    """The light's level is kept for the board; the magnet's command is not."""
    live = Driver(backend='local', device=board.device)
    try:
        assert not live.node.ready
        live.magnet(True)
        live.level(1.0)
        live.run_until(lambda: board.level == 255)
        assert board.magnet is False
        assert 'MAGNET ON' not in board.received, board.received
    finally:
        live.close()


def test_a_board_that_restarts_is_not_sent_the_magnet_again(driver, board):
    driver.magnet(True)
    driver.run_until(lambda: board.magnet)
    driver.level(1.0)
    board.reboot()
    # The light comes back, as above; the magnet stays off, and says so -
    # its line can arrive just after the light's level has gone back.
    driver.run_until(lambda: board.level == 255
                     and driver.magnets[-1] is False)
    assert board.magnet is False
    assert board.received.count('MAGNET ON') == 1, board.received


def test_the_magnet_is_left_as_it_is_when_the_driver_stops(ros, board):
    """The light goes out; only SHUT DOWN and TURN ARM OFF switch it off."""
    live = Driver(backend='local', device=board.device)
    live.run_until(lambda: live.node.ready)
    live.level(1.0)
    live.magnet(True)
    live.run_until(lambda: board.level == 255 and board.magnet)
    live.close()
    end = time.monotonic() + 5.0
    while board.level != 0 and time.monotonic() < end:
        time.sleep(0.02)
    assert board.level == 0
    assert board.magnet is True


def test_the_real_arms_magnet_driver_reaches_the_board_end_to_end(ros, board):
    """
    magnet_driver on its board backend, as the real arm's stack runs it.

    Real topics, both nodes in one executor: /magnet/command in, the fake
    board's magnet on, and /magnet/state from what the board answered.
    """
    owner = FlashlightDriver(parameter_overrides=[
        Parameter('backend', value='local'),
        Parameter('device', value=board.device)])
    forwarder = MagnetDriver(parameter_overrides=[
        Parameter('backend', value='board')])
    probe = rclpy.create_node('magnet_probe')
    heard = []
    probe.create_subscription(
        Bool, '/magnet/state', lambda msg: heard.append(msg.data),
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    command = probe.create_publisher(Bool, '/magnet/command', 10)
    executor = SingleThreadedExecutor()
    for node in (owner, forwarder, probe):
        executor.add_node(node)

    def spin_until(condition, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            executor.spin_once(timeout_sec=0.05)
            if condition():
                return
        raise AssertionError(f'not true within {timeout} s')

    try:
        spin_until(lambda: owner.ready and heard and heard[-1] is False
                   and 'MAGNET OFF' in board.received)
        # Until discovery matches the two, magnet_driver drops and says so.
        spin_until(lambda: forwarder.board_pub.get_subscription_count() > 0)
        command.publish(Bool(data=True))
        spin_until(lambda: board.magnet and heard[-1] is True)
        command.publish(Bool(data=False))
        spin_until(lambda: not board.magnet and heard[-1] is False)
    finally:
        for node in (probe, forwarder, owner):
            executor.remove_node(node)
            node.destroy_node()


# -- the enclosure door on the same board (D-061) ----------------------------


def test_the_door_is_read_from_the_esp32s_words():
    assert parse_door('DOOR OPEN 1234') == DOOR_OPEN
    assert parse_door('DOOR CLOSED 5') == DOOR_CLOSED
    assert parse_door('DOOR AJAR 5') is None
    assert parse_door('DOOR OPEN') is None
    assert parse_door('LIGHT 0 5') is None


def test_the_door_comes_with_the_boards_first_answer(driver):
    driver.run_until(lambda: driver.doors == [DOOR_CLOSED])


def test_a_door_that_moves_is_published_each_time(driver, board):
    driver.run_until(lambda: driver.doors == [DOOR_CLOSED])
    board.set_door(True)
    driver.run_until(lambda: driver.doors[-1] == DOOR_OPEN)
    board.set_door(False)
    driver.run_until(lambda: driver.doors[-1] == DOOR_CLOSED)
    assert driver.doors == [DOOR_CLOSED, DOOR_OPEN, DOOR_CLOSED]


def test_a_change_the_board_never_said_is_found_by_asking(driver, board):
    """
    Find a change the board never said by asking for the door.

    2026-11-06: a shut door's own line never reached the reader; the
    board's next STATE said CLOSED. So the driver asks as well.
    """
    driver.run_until(lambda: driver.doors == [DOOR_CLOSED])
    board.set_door(True, say=False)
    driver.run_until(lambda: driver.doors[-1] == DOOR_OPEN,
                     timeout=DOOR_ASK_S * 3)
    assert 'DOOR' in board.received


def test_firmware_with_no_door_is_unknown(ros):
    fake = FakeFlashlight(door=None)
    live = Driver(backend='local', device=fake.device)
    try:
        live.run_until(lambda: live.node.ready)
        live.run_until(lambda: live.doors == [DOOR_UNKNOWN],
                       timeout=DOOR_STALE_S + 3)
        assert live.states == [ONLINE]
    finally:
        live.close()
        fake.close()


def test_a_lost_link_makes_the_door_unknown(driver, board):
    driver.run_until(lambda: driver.doors == [DOOR_CLOSED])
    driver.node.link.proc.kill()
    driver.run_until(lambda: driver.doors[-1] == DOOR_UNKNOWN)
    assert driver.states[-1] == OFFLINE


def test_the_sensors_window_is_read_from_the_esp32s_words():
    assert parse_vib('VIB 1549 1642 1586 20 7401') == (1549.0, 1642.0, 1586.0)
    assert parse_vib('VIB END 7401') is None
    assert parse_vib('VIB 1549 1642 1586 20') is None
    assert parse_vib('VIB 1549 1642 -1 20 7401') is None
    assert parse_vib('LIGHT 0 5') is None


VIB_ASK = f'VIB {VIB_ASK_MS}'


def test_the_sensor_is_asked_for_and_its_windows_published(driver, board):
    """D-065: a VIB on the new link, and the board's windows on the topic."""
    board.vibration = (100, 900, 500)
    driver.run_until(lambda: (100.0, 900.0, 500.0) in driver.windows())
    assert board.received.count(VIB_ASK) == 1
    for msg in driver.vibrations:
        assert msg.window_s == pytest.approx(VIB_WINDOW_S)
        assert len(msg.low_mv) == len(msg.high_mv) == len(msg.mean_mv) > 0


def test_the_sensor_is_asked_again_before_its_vib_ends(driver, board,
                                                       monkeypatch):
    monkeypatch.setattr(flashlight_driver, 'VIB_ASK_S', 0.3)
    driver.run_until(lambda: board.received.count(VIB_ASK) >= 3)


def test_a_board_that_restarts_is_asked_for_the_sensor_again(driver, board):
    driver.run_until(lambda: board.streaming)
    board.reboot()
    assert not board.streaming
    driver.run_until(lambda: board.received.count(VIB_ASK) == 2)
    driver.run_until(lambda: board.streaming)


def test_a_lost_link_asks_for_the_sensor_again_with_the_new_one(driver, board):
    driver.run_until(lambda: board.received.count(VIB_ASK) == 1)
    driver.node.link.proc.kill()
    driver.run_until(lambda: board.received.count(VIB_ASK) == 2, timeout=10)


def test_with_no_vibration_message_the_rest_still_works(ros, board,
                                                        monkeypatch):
    """An arm_interfaces built before D-065: no VIB, the light as ever."""
    monkeypatch.setattr(flashlight_driver, 'Vibration', None)
    live = Driver(backend='local', device=board.device)
    try:
        live.run_until(lambda: live.node.ready and live.node.sent is not None)
        live.level(1.0)
        live.run_until(lambda: board.level == 255)
        assert live.node.vib_pub is None
        assert not any(line.startswith('VIB') for line in board.received), \
            board.received
    finally:
        live.close()


def test_a_motion_sample_is_read_from_the_esp32s_words_in_si_units():
    """D-067: 100 counts to the m/s^2 and 16 to the deg/s, as Adafruit's library has it."""
    accel, turn, ms = parse_imu('IMU -981 5 100 16 -32 0 7401')
    assert accel == pytest.approx((-9.81, 0.05, 1.0))
    assert turn == pytest.approx((math.radians(1.0), math.radians(-2.0), 0.0))
    assert ms == 7401
    for bad in ['IMU END 7401', 'IMU NONE 7401', 'IMU 1 2 3 4 5 6',
                'IMU 1 2 3 4 5 6 -7', 'IMU 1 2 x 4 5 6 7', 'VIB 1 2 3 4 5']:
        assert parse_imu(bad) is None, bad


def test_the_chips_orientation_and_calibration_are_read_from_its_words():
    slow = parse_imuq('IMUQ 16384 0 -8192 0 1 3 2 4 2650 7410')
    assert slow['orientation'] == pytest.approx((1.0, 0.0, -0.5, 0.0))
    assert slow['calibration'] == (1, 3, 2)
    assert (slow['late'], slow['read_us'], slow['ms']) == (4, 2650, 7410)
    for bad in ['IMUQ 16384 0 0 0 1 3 2 4 2650', 'IMUQ 1 0 0 0 -1 3 2 4 5 6',
                'IMU -981 5 100 16 -32 0 7401']:
        assert parse_imuq(bad) is None, bad


IMU_ASK = f'IMU {IMU_ASK_MS}'


def samples(driver):
    """Every (accel, turn) published, in order."""
    return [((msg.accel_x[i], msg.accel_y[i], msg.accel_z[i]),
             (msg.turn_x[i], msg.turn_y[i], msg.turn_z[i]))
            for msg in driver.imus for i in range(len(msg.accel_x))]


def test_the_motion_sensor_is_asked_for_and_its_samples_published(driver,
                                                                  board):
    """D-067: an IMU on the new link, and the board's samples on the topic, in SI units."""
    board.imu = (-981, 5, 100, 16, -32, 0)
    board.imu_quaternion = (0, 16384, 0, 0)
    board.imu_calibration = (1, 3, 2)
    driver.run_until(lambda: any(m.has_orientation for m in driver.imus))
    assert board.received.count(IMU_ASK) == 1
    accel, turn = samples(driver)[-1]
    assert accel == pytest.approx((-9.81, 0.05, 1.0), abs=1e-5)
    assert turn == pytest.approx((math.radians(1.0), math.radians(-2.0), 0.0),
                                 abs=1e-6)
    last = [m for m in driver.imus if m.has_orientation][-1]
    assert (last.orientation.w, last.orientation.x) == (0.0, 1.0)
    assert (last.calibration_system, last.calibration_gyro,
            last.calibration_accel) == (1, 3, 2)
    for msg in driver.imus:
        assert msg.sample_s == pytest.approx(IMU_SAMPLE_S)
        assert (len(msg.accel_x) == len(msg.accel_y) == len(msg.accel_z)
                == len(msg.turn_x) == len(msg.turn_y) == len(msg.turn_z) > 0)
    assert not driver.imus[0].has_orientation, \
        'no orientation is said before the chip gave one'


def test_the_motion_sensor_is_asked_again_before_its_imu_ends(driver, board,
                                                              monkeypatch):
    monkeypatch.setattr(flashlight_driver, 'IMU_ASK_S', 0.3)
    driver.run_until(lambda: board.received.count(IMU_ASK) >= 3)


def test_a_board_that_restarts_is_asked_for_the_motion_sensor_again(driver,
                                                                    board):
    driver.run_until(lambda: board.imu_streaming)
    board.reboot()
    assert not board.imu_streaming
    driver.run_until(lambda: board.received.count(IMU_ASK) == 2)
    driver.run_until(lambda: board.imu_streaming)


def test_after_a_restart_no_orientation_is_said_until_the_chip_gives_one(
        driver, board):
    """The orientation before a restart is not the chip's now."""
    driver.run_until(lambda: any(m.has_orientation for m in driver.imus))
    board.reboot()
    driver.run_until(lambda: board.received.count(IMU_ASK) == 2)
    first = len(driver.imus)
    driver.run_until(lambda: len(driver.imus) > first)
    assert not driver.imus[first].has_orientation
    driver.run_until(lambda: driver.imus[-1].has_orientation)


def test_a_board_with_no_motion_sensor_publishes_none_and_is_asked_again(
        ros, monkeypatch):
    """IMU NONE: nothing on the topic, one warning, the rest as ever, and asked again."""
    monkeypatch.setattr(flashlight_driver, 'IMU_ASK_S', 0.3)
    fake = FakeFlashlight(imu=None)
    live = Driver(backend='local', device=fake.device)
    warned = []
    real = live.node.get_logger

    class Logger:
        def __getattr__(self, name):
            return getattr(real(), name)

        def warning(self, text):
            warned.append(text)

    live.node.get_logger = Logger
    try:
        live.run_until(lambda: fake.received.count(IMU_ASK) >= 3)
        live.level(1.0)
        live.run_until(lambda: fake.level == 255)
        live.run_until(lambda: live.node.imu_found is False)
        assert live.imus == []
        assert len([w for w in warned if 'no BNO055' in w]) == 1, warned
    finally:
        live.close()
        fake.close()


def test_with_no_imu_message_the_rest_still_works(ros, board, monkeypatch):
    """An arm_interfaces built before D-067: no IMU asked for, the light as ever."""
    monkeypatch.setattr(flashlight_driver, 'ImuSamples', None)
    live = Driver(backend='local', device=board.device)
    try:
        live.run_until(lambda: live.node.ready and live.node.sent is not None)
        live.level(1.0)
        live.run_until(lambda: board.level == 255)
        live.run_until(lambda: board.streaming)
        assert live.node.imu_pub is None
        assert not any(line.startswith('IMU') for line in board.received), \
            board.received
    finally:
        live.close()


class Said:
    """Every info and warning a node logs, kept, the rest passed on."""

    def __init__(self, node):
        self.lines = []
        self.real = node.get_logger
        node.get_logger = lambda: self

    def __getattr__(self, name):
        return getattr(self.real(), name)

    def info(self, text):
        self.lines.append(text)

    def warning(self, text):
        self.lines.append(text)


def test_the_boards_calibration_at_set_up_is_logged(ros, board):
    """D-067: EMPTY says how to make one; LOADED says it went into the chip."""
    live = Driver(backend='local', device=board.device)
    said = Said(live.node)
    try:
        live.run_until(lambda: any('keeps no calibration' in s for s in said.lines))
        assert any('imu_calibrate.py' in s for s in said.lines), said.lines
    finally:
        live.close()
    board.stored_profile = bytes(22)
    board.reboot()
    live = Driver(backend='local', device=board.device)
    said = Said(live.node)
    try:
        live.run_until(lambda: any('saved calibration into the chip' in s
                                   for s in said.lines))
    finally:
        live.close()


def test_the_driver_never_saves_or_clears_a_calibration(driver, board):
    """Only scripts/imu_calibrate.py does, with the station closed."""
    driver.run_until(lambda: any(m.has_orientation for m in driver.imus))
    assert not any(line.startswith('IMUCAL') for line in board.received), \
        board.received
