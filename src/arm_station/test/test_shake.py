"""
The arm's shake (D-065): shake/draw.py's picture and shake_view's camera.

The sensor's windows are made up here; docs/flashlight.md s11 has the real
ones from the bench. The node is on its own domain, so nothing published
here reaches a live station.
"""
from pathlib import Path

import numpy as np
import pytest
import rclpy
import yaml

import arm_station
from arm_station.radar.draw import SCANNED
from arm_station.shake import draw

REPO = Path(arm_station.__file__).resolve().parents[3]
TEST_DOMAIN = 202
REST = 1590.0


def still(seconds, spread=70.0, rest=REST):
    """Windows of a sensor left alone: (low, high, mean), oldest first."""
    n = int(round(seconds / draw.WINDOW_S))
    return ([rest - spread / 2] * n, [rest + spread / 2] * n, [rest] * n)


def joined(*parts):
    return tuple(sum((list(p[i]) for p in parts), []) for i in range(3))


def has(img, colour, region=None):
    area = img if region is None else img[region]
    return bool(np.all(area == np.array(colour, np.uint8), axis=2).any())


def trace_area(width=draw.WIDTH, height=draw.HEIGHT):
    x1 = width - draw.MARGIN - draw.METER_W - draw.METER_GAP
    return (slice(draw.TOP, height - draw.BOTTOM_GAP), slice(draw.MARGIN, x1))


def test_the_words_change_at_their_spreads():
    assert draw.words(0.0)[0] == draw.STEADY_TEXT
    assert draw.words(draw.STEADY_MV - 1)[0] == draw.STEADY_TEXT
    assert draw.words(draw.STEADY_MV)[0] == draw.SHAKING_TEXT
    assert draw.words(draw.BIG_MV)[0] == draw.BIG_TEXT


def test_steady_is_above_the_bench_sensor_left_alone():
    """Its swing was at most 130 mV in the bench's 63 s left alone (flashlight.md s11)."""
    assert draw.STEADY_MV > 130


def test_now_is_the_swing_over_the_last_moment_only():
    low, high, mean = joined(still(2.0), still(0.1, spread=800.0), still(1.0))
    assert draw.shake_now(low, high) == pytest.approx(70.0)       # the burst is 1 s back
    low, high, mean = joined(still(2.0), still(0.1, spread=800.0), still(0.1))
    assert draw.shake_now(low, high) == pytest.approx(800.0)
    assert draw.shake_now([], []) == 0.0


def test_a_wobble_slower_than_a_window_still_shakes():
    """
    A 25 Hz wobble, the arm's command rate, with no spread in any window.

    Each window's own spread would call it steady; the swing does not.
    """
    t = np.arange(100) * draw.WINDOW_S
    level = REST + 200.0 * np.sin(2 * np.pi * 25.0 * t)
    low, high = list(level), list(level)
    assert max(h - lo for h, lo in zip(high, low)) == 0.0
    assert draw.words(draw.shake_now(low, high))[0] == draw.SHAKING_TEXT
    assert draw.swings(low, high)[-1] == pytest.approx(draw.shake_now(low, high))


def test_the_swing_at_each_window_looks_back_only():
    low, high, _ = joined(still(1.0), ([REST - 300.0], [REST + 300.0], [REST]), still(1.0))
    swing = draw.swings(low, high)
    burst = 100
    assert swing[burst - 1] == pytest.approx(70.0)
    assert swing[burst] == pytest.approx(600.0)
    span = int(round(draw.NOW_S / draw.WINDOW_S))
    assert swing[burst + span - 1] == pytest.approx(600.0)
    assert swing[burst + span] == pytest.approx(70.0)
    assert len(draw.swings([], [])) == 0


def test_the_middle_is_the_resting_level_whatever_it_is():
    assert draw.centre(still(3.0, rest=1234.0)[2]) == pytest.approx(1234.0)
    # A burst does not move it: the median of the means.
    _, _, mean = joined(still(1.8), (([0.0] * 20), ([0.0] * 20), ([3000.0] * 20)))
    assert draw.centre(mean) == pytest.approx(REST)


def test_a_sensor_reading_near_ground_is_missing():
    assert draw.sensor_missing(still(1.0, spread=5.0, rest=142.0)[2])
    assert not draw.sensor_missing(still(1.0)[2])
    assert not draw.sensor_missing([])


def test_columns_put_the_newest_at_the_right_and_keep_each_columns_extremes():
    low, high, _ = joined(still(5.0), ([REST - 400.0], [REST + 400.0], [REST]))
    lo, hi, swing = draw.columns(low, high, 100)
    assert hi[-1] == REST + 400.0 and lo[-1] == REST - 400.0
    assert swing[-1] == pytest.approx(800.0)
    assert np.isnan(lo[0]), 'only 5 s of a 10 s trace: the left half is empty'
    assert not np.isnan(lo[60]) and swing[60] == pytest.approx(70.0)
    lo, hi, swing = draw.columns([], [], 10)
    assert np.isnan(lo).all() and np.isnan(hi).all() and np.isnan(swing).all()


def test_a_still_sensor_is_a_thin_green_line_and_says_steady(monkeypatch):
    said = []
    real = draw._text
    monkeypatch.setattr(draw, '_text', lambda img, text, *a, **k: said.append(text)
                        or real(img, text, *a, **k))
    img = draw.picture(*still(10.0))
    assert img.shape == (draw.HEIGHT, draw.WIDTH, 3) and img.dtype == np.uint8
    assert has(img, SCANNED, trace_area())
    assert not has(img, draw.BIG, trace_area())
    assert draw.STEADY_TEXT in said


def test_a_big_shake_now_is_red_at_the_right_and_says_so(monkeypatch):
    said = []
    real = draw._text
    monkeypatch.setattr(draw, '_text', lambda img, text, *a, **k: said.append(text)
                        or real(img, text, *a, **k))
    img = draw.picture(*joined(still(9.9), still(0.1, spread=1500.0)))
    rows, cols = trace_area()
    right = (rows, slice(cols.stop - 5, cols.stop))
    left = (rows, slice(cols.start, cols.start + 300))
    assert has(img, draw.BIG, right)
    assert not has(img, draw.BIG, left)
    assert draw.BIG_TEXT in said


def test_no_sensor_says_so_and_draws_no_trace(monkeypatch):
    said = []
    real = draw._text
    monkeypatch.setattr(draw, '_text', lambda img, text, *a, **k: said.append(text)
                        or real(img, text, *a, **k))
    img = draw.picture(*still(5.0, spread=5.0, rest=142.0))
    assert draw.NO_SENSOR_TEXT in said
    assert not any(w in said for w in (draw.STEADY_TEXT, draw.SHAKING_TEXT, draw.BIG_TEXT))
    assert not has(img, SCANNED, trace_area())


def test_nothing_yet_says_it_is_waiting(monkeypatch):
    said = []
    real = draw._text
    monkeypatch.setattr(draw, '_text', lambda img, text, *a, **k: said.append(text)
                        or real(img, text, *a, **k))
    draw.picture([], [], [])
    assert draw.WAITING_TEXT in said


@pytest.fixture
def ros():
    rclpy.init(domain_id=TEST_DOMAIN)
    yield
    if rclpy.ok():
        rclpy.shutdown()


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture
def view(ros):
    from arm_station.shake.node import ShakeView
    clock = Clock()
    node = ShakeView(clock=clock)
    node.test_clock = clock
    yield node
    node.destroy_node()


def vibration(seconds=0.05, spread=70.0):
    from arm_interfaces.msg import Vibration
    low, high, mean = still(seconds, spread)
    return Vibration(window_s=draw.WINDOW_S, low_mv=low, high_mv=high, mean_mv=mean)


def test_it_is_live_only_while_the_sensors_windows_arrive(view, monkeypatch):
    infos = []
    monkeypatch.setattr(view._info, 'publish', lambda m: infos.append(m))
    view.tick()
    assert infos == []                                   # nothing heard: STANDBY
    view._on_vibration(vibration())
    view.tick()
    assert len(infos) == 1
    assert infos[0].header.frame_id == 'shake_optical_frame'
    view.test_clock.t += 1.5                             # the board gone quiet
    view.tick()
    assert len(infos) == 1


def test_a_picture_is_drawn_only_for_who_watches(view, monkeypatch):
    sent, calls = [], []
    monkeypatch.setattr(view._image, 'publish', lambda m: sent.append(m))
    watchers = [0]
    monkeypatch.setattr(view._image, 'get_subscription_count', lambda: watchers[0])
    real = draw.picture
    monkeypatch.setattr(draw, 'picture', lambda *a, **k: calls.append(1) or real(*a, **k))
    view._on_vibration(vibration())
    view.tick()
    assert sent == [] and calls == []
    watchers[0] = 1
    view.tick()
    assert calls == [1] and len(sent) == 1
    image = sent[0]
    assert (image.encoding, image.width, image.height) == ('rgb8', draw.WIDTH, draw.HEIGHT)
    assert len(image.data) == draw.WIDTH * draw.HEIGHT * 3


def test_it_keeps_the_trace_and_no_more(view):
    for _ in range(300):                                 # 15 s of 50 ms messages
        view._on_vibration(vibration(0.05))
    assert len(view._low) == int(round(draw.TRACE_S / draw.WINDOW_S))


def test_a_new_window_length_starts_the_trace_again(view):
    from arm_interfaces.msg import Vibration
    view._on_vibration(vibration(1.0))
    view._on_vibration(Vibration(window_s=0.02, low_mv=[1.0], high_mv=[2.0], mean_mv=[1.5]))
    assert list(view._low) == [1.0] and view._window_s == pytest.approx(0.02)
    assert view._low.maxlen == int(round(draw.TRACE_S / 0.02))


def test_its_topic_is_the_flashlight_drivers():
    from arm_station.shake.node import VIBRATION_TOPIC
    driver = (REPO / 'src' / 'arm_hardware' / 'arm_hardware' / 'flashlight_driver.py').read_text()
    assert f"VIBRATION_TOPIC = '{VIBRATION_TOPIC}'" in driver


def shipped_cameras():
    data = yaml.safe_load((REPO / 'src' / 'arm_description' / 'config' / 'cameras' /
                           'cameras.yaml').read_text())
    return {c['id']: c for c in data['cameras']}


def test_the_cameras_side_has_the_shake_as_a_drawing_and_the_simulation_side_not():
    """The sensor is on the real arm; the twin has none."""
    from arm_station.shake.node import CAMERA_ID
    cams = shipped_cameras()
    assert cams[CAMERA_ID]['source'] == 'render'
    assert cams[CAMERA_ID].get('group', 'cameras') == 'cameras'
    assert 'sim_' + CAMERA_ID not in cams


def test_the_station_starts_it_where_installed_and_its_teardown_takes_it():
    run = (REPO / 'scripts' / 'run_station.sh').read_text()
    assert '/lib/arm_station/shake_view" ]; then' in run
    assert 'ros2 run arm_station shake_view' in run
    procs = (REPO / 'scripts' / 'lib_sim_procs.sh').read_text()
    assert '|object_radar|shake_view|' in procs
    setup = (REPO / 'src' / 'arm_station' / 'setup.py').read_text()
    assert "'shake_view = arm_station.shake.node:main'," in setup


# ---- The motion sensor (D-067) ----------------------------------------------

def moving(seconds, strength=0.05):
    """Motion-sensor samples of one strength, along x: (ax, ay, az), oldest first."""
    n = int(round(seconds / draw.IMU_SAMPLE_S))
    return ([strength] * n, [0.0] * n, [0.0] * n)


def said_by(monkeypatch):
    """Return the list every drawn text goes into."""
    said = []
    real = draw._text
    monkeypatch.setattr(draw, '_text', lambda img, text, *a, **k: said.append(text)
                        or real(img, text, *a, **k))
    return said


def test_the_motion_sensors_words_change_at_their_strengths():
    assert draw.imu_words(0.0)[0] == draw.STEADY_TEXT
    assert draw.imu_words(draw.IMU_STEADY - 0.01)[0] == draw.STEADY_TEXT
    assert draw.imu_words(draw.IMU_STEADY)[0] == draw.SHAKING_TEXT
    assert draw.imu_words(draw.IMU_BIG)[0] == draw.BIG_TEXT


def test_steady_is_above_the_chip_at_rest():
    """Its 0.3 s peak at rest on the bench was at most 0.62 m/s^2 in 10 s (flashlight.md s12)."""
    assert draw.IMU_STEADY > 0.62


def test_a_samples_strength_is_its_length_whichever_way_it_points():
    assert list(draw.strengths([3.0, 0.0, -1.0], [4.0, 0.0, 0.0], [0.0, -2.0, 0.0])) \
        == pytest.approx([5.0, 2.0, 1.0])


def test_the_motion_sensors_now_is_the_strongest_over_the_last_moment_only():
    ax, ay, az = joined(moving(2.0), moving(0.1, 4.0), moving(1.0))
    assert draw.imu_now(draw.strengths(ax, ay, az)) == pytest.approx(0.05)  # 1 s back
    ax, ay, az = joined(moving(2.0), moving(0.1, 4.0), moving(0.1))
    assert draw.imu_now(draw.strengths(ax, ay, az)) == pytest.approx(4.0)
    assert draw.imu_now([]) == 0.0


def test_the_peak_at_each_sample_looks_back_only():
    peak = draw.peaks([0.1] * 100 + [2.0] + [0.1] * 100)
    span = int(round(draw.NOW_S / draw.IMU_SAMPLE_S))
    assert peak[99] == pytest.approx(0.1)
    assert peak[100] == pytest.approx(2.0)
    assert peak[100 + span - 1] == pytest.approx(2.0)
    assert peak[100 + span] == pytest.approx(0.1)
    assert len(draw.peaks([])) == 0


def test_motion_columns_put_the_newest_at_the_right():
    top, peak = draw.imu_columns([0.1] * 500 + [2.5], 100)
    assert top[-1] == pytest.approx(2.5) and peak[-1] == pytest.approx(2.5)
    assert np.isnan(top[0]), 'only 5 s of a 10 s trace: the left half is empty'
    assert top[60] == pytest.approx(0.1)
    top, peak = draw.imu_columns([], 10)
    assert np.isnan(top).all() and np.isnan(peak).all()


def test_a_still_motion_sensor_is_a_thin_green_line_and_says_steady(monkeypatch):
    said = said_by(monkeypatch)
    img = draw.imu_picture(*moving(10.0))
    assert img.shape == (draw.HEIGHT, draw.WIDTH, 3) and img.dtype == np.uint8
    assert has(img, SCANNED, trace_area())
    assert not has(img, draw.BIG, trace_area())
    assert draw.STEADY_TEXT in said and draw.IMU_CAPTION in said


def test_a_big_shake_of_the_motion_sensor_is_red_at_the_right_and_says_so(monkeypatch):
    said = said_by(monkeypatch)
    img = draw.imu_picture(*joined(moving(9.9), moving(0.1, 5.0)))
    rows, cols = trace_area()
    assert has(img, draw.BIG, (rows, slice(cols.stop - 5, cols.stop)))
    assert not has(img, draw.BIG, (rows, slice(cols.start, cols.start + 300)))
    assert draw.BIG_TEXT in said


def test_a_motion_picture_with_nothing_yet_says_it_is_waiting(monkeypatch):
    said = said_by(monkeypatch)
    draw.imu_picture([], [], [])
    assert draw.WAITING_TEXT in said
    assert not any(w in said for w in (draw.STEADY_TEXT, draw.SHAKING_TEXT, draw.BIG_TEXT))


def imu_samples(seconds=0.05, strength=0.05, sample_s=draw.IMU_SAMPLE_S):
    from arm_interfaces.msg import ImuSamples
    ax, ay, az = moving(seconds, strength)
    return ImuSamples(sample_s=sample_s, accel_x=ax, accel_y=ay, accel_z=az)


def test_the_motion_sensor_alone_keeps_it_live(view, monkeypatch):
    infos = []
    monkeypatch.setattr(view._info, 'publish', lambda m: infos.append(m))
    view.tick()
    assert infos == []
    view._on_imu(imu_samples())
    view.tick()
    assert len(infos) == 1
    view.test_clock.t += 1.5                             # the chip gone quiet
    view.tick()
    assert len(infos) == 1


def test_the_motion_sensors_picture_wins_while_its_samples_arrive(view, monkeypatch):
    drawn = []
    monkeypatch.setattr(draw, 'picture', lambda *a, **k: drawn.append('piezo'))
    monkeypatch.setattr(draw, 'imu_picture', lambda *a, **k: drawn.append('imu'))
    view._on_vibration(vibration())
    view.picture()
    view._on_imu(imu_samples())
    view.picture()
    view.test_clock.t += 1.5                             # the chip gone quiet,
    view._on_vibration(vibration())                      # the piezo not
    view.picture()
    assert drawn == ['piezo', 'imu', 'piezo']


def test_it_keeps_the_motion_trace_and_no_more(view):
    for _ in range(300):                                 # 15 s of 50 ms messages
        view._on_imu(imu_samples(0.05))
    assert len(view._ax) == int(round(draw.TRACE_S / draw.IMU_SAMPLE_S))


def test_a_new_sample_step_starts_the_motion_trace_again(view):
    view._on_imu(imu_samples(1.0))
    view._on_imu(imu_samples(0.04, strength=7.0, sample_s=0.02))    # 4 samples
    assert list(view._ax) == [7.0] * 4 and view._sample_s == pytest.approx(0.02)
    assert view._ax.maxlen == int(round(draw.TRACE_S / 0.02))


def test_its_motion_topic_is_the_flashlight_drivers():
    from arm_station.shake.node import IMU_TOPIC
    driver = (REPO / 'src' / 'arm_hardware' / 'arm_hardware' / 'flashlight_driver.py').read_text()
    assert f"IMU_TOPIC = '{IMU_TOPIC}'" in driver


def test_with_no_imu_message_it_is_the_piezo_alone(ros, monkeypatch):
    """An arm_interfaces built before D-067: no motion subscription, the piezo as ever."""
    import arm_interfaces.msg
    from arm_station.shake.node import IMU_TOPIC, ShakeView, VIBRATION_TOPIC
    monkeypatch.delattr(arm_interfaces.msg, 'ImuSamples')
    node = ShakeView(clock=Clock())
    try:
        topics = [s.topic_name for s in node.subscriptions]
        assert VIBRATION_TOPIC in topics and IMU_TOPIC not in topics, topics
    finally:
        node.destroy_node()
