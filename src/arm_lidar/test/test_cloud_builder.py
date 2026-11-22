"""
Hold up the point cloud: where a return lands, and which scans are kept.

Two rules carry the whole design (cloud_builder's docstring): a scan is kept
only once the arm has held still, and it is placed with the arm's latest
pose, never with the Pi's timestamp. The node runs here with stand-in TF,
publishers and clock, so nothing joins a ROS graph.
"""
import importlib
import math
import pathlib
import sys
import types

import numpy as np
import pytest

PKG = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def cb():
    """Import the module under test."""
    sys.path.insert(0, str(PKG))
    return importlib.reload(importlib.import_module('arm_lidar.cloud_builder'))


def scan(*returns, count=360, range_min=0.05, range_max=12.0):
    """
    Return a LaserScan, inf everywhere but `returns`.

    `returns` are (degrees counter-clockwise from forward, metres).
    """
    from sensor_msgs.msg import LaserScan
    inc = 2 * math.pi / count
    ranges = [math.inf] * count
    for deg, r in returns:
        ranges[round((math.radians(deg) + math.pi) / inc) % count] = r
    msg = LaserScan()
    msg.angle_min, msg.angle_increment = -math.pi, inc
    msg.range_min, msg.range_max = range_min, range_max
    msg.ranges = ranges
    return msg


def quat_about(axis, deg):
    """Return the (x, y, z, w) quaternion turning `deg` about a unit axis."""
    h = math.radians(deg) / 2
    return tuple(a * math.sin(h) for a in axis) + (math.cos(h),)


# --- a scan in the lidar's frame -------------------------------------------

def test_forward_is_x_left_is_y_and_the_plane_is_z_zero(cb):
    m = scan((0, 1.0), (90, 0.5))
    pts = cb.scan_to_points(m.ranges, m.angle_min, m.angle_increment,
                            m.range_min, m.range_max)
    got = sorted(map(tuple, np.round(pts, 6)))
    assert got == [(0.0, 0.5, 0.0), (1.0, 0.0, 0.0)]


def test_returns_outside_the_lidars_range_are_dropped(cb):
    m = scan((0, 0.02), (10, 1.0), (20, 20.0))
    m.ranges[5] = math.nan
    pts = cb.scan_to_points(m.ranges, m.angle_min, m.angle_increment,
                            m.range_min, m.range_max)
    assert len(pts) == 1


# --- the beams, for students to see ------------------------------------------

def beams(cb, m, ray_every=1, fan_every=1):
    """Return beam_geometry's (rays, fan) for a LaserScan."""
    return cb.beam_geometry(m.ranges, m.angle_min, m.angle_increment,
                            m.range_min, m.range_max, ray_every, fan_every)


def every_beam(r=1.0, count=360):
    """Return a scan where every beam came back at `r`."""
    return scan(*[(i * 360 / count - 180, r) for i in range(count)],
                count=count)


def test_each_ray_runs_from_the_lidar_to_its_return(cb):
    rays, _ = beams(cb, scan((0, 1.0), (90, 0.5)))
    got = sorted(tuple(map(tuple, np.round(rays[i:i + 2], 6)))
                 for i in range(0, len(rays), 2))
    assert got == [((0, 0, 0), (0.0, 0.5, 0.0)), ((0, 0, 0), (1.0, 0.0, 0.0))]


def test_rays_are_counted_from_straight_ahead(cb):
    rays, _ = beams(cb, every_beam(), ray_every=10)
    ends = rays[1::2]
    assert len(ends) == 36
    assert any(np.allclose(e, (1.0, 0.0, 0.0)) for e in ends)


def test_ray_every_zero_draws_no_rays_but_keeps_the_fan(cb):
    rays, fan = beams(cb, every_beam(), ray_every=0)
    assert len(rays) == 0 and len(fan) == 3 * 360


def test_the_fan_wraps_round_a_whole_circle(cb):
    _, fan = beams(cb, every_beam())
    assert len(fan) == 3 * 360
    # The last beam (179 deg) and the first (-180) make the triangle behind.
    last = (math.cos(math.radians(179)), math.sin(math.radians(179)), 0)
    assert any(np.allclose(fan[i + 1], last) and np.allclose(fan[i + 2], (-1, 0, 0))
               for i in range(0, len(fan), 3))


def test_a_part_circle_does_not_wrap(cb):
    m = every_beam()
    m.ranges = m.ranges[:180]
    _, fan = beams(cb, m)
    assert len(fan) == 3 * 179


def test_a_beam_with_nothing_back_leaves_a_gap(cb):
    m = every_beam()
    m.ranges[180] = math.inf       # straight ahead
    rays, fan = beams(cb, m)
    assert len(fan) == 3 * 358 and len(rays) == 2 * 359
    assert not any(np.allclose(e, (1.0, 0.0, 0.0)) for e in rays[1::2])


def test_a_coarser_fan_joins_every_other_beam_from_straight_ahead(cb):
    _, fan = beams(cb, every_beam(), fan_every=2)
    assert len(fan) == 3 * 180
    assert any(np.allclose(e, (1.0, 0.0, 0.0)) for e in fan[1::3])
    m = every_beam()
    m.ranges[181] = math.inf       # a beam the fan skips: no gap
    assert len(beams(cb, m, fan_every=2)[1]) == 3 * 180
    m.ranges[180] = math.inf       # one it joins: the two either side go
    assert len(beams(cb, m, fan_every=2)[1]) == 3 * 178


def test_a_coarser_fan_that_cannot_meet_itself_does_not_wrap(cb):
    _, fan = beams(cb, every_beam(), fan_every=7)   # 360 is not 7s
    assert len(fan) == 3 * (len(range(180 % 7, 360, 7)) - 1)


def test_the_fan_lies_in_the_scan_plane_out_to_the_returns(cb):
    m = scan((0, 1.0), (1, 0.5), (2, 0.8), (40, 2.0))
    rays, fan = beams(cb, m)
    assert len(fan) == 3 * 2                   # 0-1 and 1-2; 40 stands alone
    assert np.allclose(fan[0::3], 0) and np.allclose(fan[:, 2], 0)
    assert np.isclose(np.linalg.norm(fan, axis=1).max(), 1.0)
    assert np.isclose(np.linalg.norm(rays, axis=1).max(), 2.0)


def test_the_beam_markers_follow_the_lidar_and_fade_when_scans_stop(cb):
    rays, fan = beams(cb, scan((0, 1.0), (1, 1.0)))
    sent = cb.beam_markers(rays, fan, 'lidar_link', 0.5)
    by_ns = {m.ns: m for m in sent.markers}
    assert set(by_ns) == {'lidar_fan', 'lidar_rays'}
    for m in sent.markers:
        assert m.header.frame_id == 'lidar_link'
        assert m.header.stamp.sec == 0 and m.header.stamp.nanosec == 0
        assert m.frame_locked
        assert (m.lifetime.sec, m.lifetime.nanosec) == (0, 500000000)
    assert 0 < by_ns['lidar_fan'].color.a < 1  # see-through


def test_the_fan_shows_from_either_side(cb):
    # RViz draws a triangle from one side only; the fan goes out both ways.
    _, fan = beams(cb, scan((0, 1.0), (1, 1.0)))
    (sent,) = [m for m in cb.beam_markers(np.zeros((0, 3)), fan,
                                          'lidar_link', 0.5).markers
               if m.ns == 'lidar_fan']
    pts = [(p.x, p.y, p.z) for p in sent.points]
    assert len(pts) == 6
    assert np.allclose(pts[3:], pts[2::-1])


def test_nothing_back_deletes_the_markers_rather_than_send_them_empty(cb):
    from visualization_msgs.msg import Marker
    rays, fan = beams(cb, scan())
    sent = cb.beam_markers(rays, fan, 'lidar_link', 0.5)
    assert [m.action for m in sent.markers] == [Marker.DELETE] * 2


# --- placing it ---------------------------------------------------------------

def test_no_rotation_is_the_identity(cb):
    assert np.allclose(cb.quaternion_matrix(0, 0, 0, 1), np.eye(3))


@pytest.mark.parametrize('axis, deg, before, after', [
    ((0, 0, 1), 90, (1, 0, 0), (0, 1, 0)),     # yaw: forward turns left
    ((1, 0, 0), 90, (0, 1, 0), (0, 0, 1)),     # roll: left turns up
    ((0, 1, 0), 90, (0, 0, 1), (1, 0, 0)),     # pitch: up turns forward
])
def test_rotations_turn_the_right_way(cb, axis, deg, before, after):
    r = cb.quaternion_matrix(*quat_about(axis, deg))
    assert np.allclose(r @ np.array(before, float), after)


def test_a_quarter_turn_places_forward_on_the_left(cb):
    # A half turn is its own transpose and an identity is too, so neither can
    # catch the matrix applied the wrong way round. A quarter turn can.
    pts = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    out = cb.transform_points(pts, (0.5, 0.0, 0.0), quat_about((0, 0, 1), 90))
    assert np.allclose(out, [[0.5, 1.0, 0.0], [-0.5, 0.0, 0.0]])


def test_a_lidar_facing_the_table_puts_its_slice_flat_below_it(cb):
    # Upside down (lid toward the table) 0.3 m up: its plane is horizontal at
    # z 0.3, and what it calls left is the world's right.
    pts = np.array([[0.1, 0.0, 0.0], [0.0, 0.1, 0.0]])
    out = cb.transform_points(pts, (0.2, 0.0, 0.3), quat_about((1, 0, 0), 180))
    assert np.allclose(out, [[0.3, 0.0, 0.3], [0.2, -0.1, 0.3]])


# --- holding still --------------------------------------------------------------

def test_with_no_arm_on_the_graph_every_scan_counts(cb):
    assert cb.Stillness(0.002, 0.5).is_still(now=100.0)


def test_the_first_joint_state_starts_the_wait(cb):
    s = cb.Stillness(0.002, 0.5)
    s.joints(['joint1'], [0.0], now=10.0)
    assert not s.is_still(10.4)
    assert s.is_still(10.5)


def test_jitter_below_eps_does_not_restart_the_wait(cb):
    s = cb.Stillness(0.002, 0.5)
    s.joints(['joint1'], [0.0], now=10.0)
    for k, p in enumerate([0.001, -0.001, 0.0015, 0.0005]):
        s.joints(['joint1'], [p], now=10.1 + 0.1 * k)
    assert s.is_still(10.6)


def test_a_creep_too_slow_to_see_between_messages_still_counts(cb):
    s = cb.Stillness(0.002, 0.5)
    s.joints(['joint1'], [0.0], now=10.0)
    for k in range(1, 6):                      # 1 mrad a message, 5 in all
        s.joints(['joint1'], [0.001 * k], now=10.0 + 0.1 * k)
    assert not s.is_still(10.6)


def test_a_move_restarts_the_wait(cb):
    s = cb.Stillness(0.002, 0.5)
    s.joints(['joint1', 'joint6'], [0.0, 0.0], now=10.0)
    s.joints(['joint1', 'joint6'], [0.0, 0.3], now=11.0)
    assert not s.is_still(11.3)
    assert s.is_still(11.5)


def test_the_gripper_moving_does_not_move_the_lidar(cb):
    s = cb.Stillness(0.002, 0.5)
    s.joints(['joint1', 'gripper_joint'], [0.0, 0.0], now=10.0)
    s.joints(['joint1', 'gripper_joint'], [0.0, 0.7], now=10.4)
    assert s.is_still(10.5)


def test_when_joint_states_stop_the_pose_is_stale_and_nothing_counts(cb):
    # The bug this pins: with the station closed, TF still held the last
    # pose, and scans kept landing at it for minutes (2026-10-12).
    s = cb.Stillness(0.002, 0.5, fresh_s=1.0)
    s.joints(['joint1'], [0.0], now=10.0)
    assert s.is_fresh(10.9) and s.is_still(10.9)
    assert not s.is_fresh(11.1)
    assert not s.is_still(11.1)


def test_with_no_arm_ever_seen_nothing_can_go_stale(cb):
    assert cb.Stillness(0.002, 0.5).is_fresh(now=1e6)


# --- keeping points ---------------------------------------------------------------

def test_one_point_per_voxel(cb):
    v = cb.VoxelCloud(0.01, 1000)
    assert v.add(np.array([[0.001, 0.001, 0.0], [0.002, 0.003, 0.004],
                           [0.015, 0.0, 0.0]])) == 2
    assert v.add(np.array([[0.0011, 0.0011, 0.0]])) == 0
    assert v.array().shape == (2, 3) and v.array().dtype == np.float32


def test_the_cloud_stops_at_its_limit(cb):
    v = cb.VoxelCloud(0.01, 3)
    pts = np.array([[0.05 * k, 0.0, 0.0] for k in range(10)])
    assert v.add(pts) == 3
    assert v.full
    assert v.add(np.array([[9.0, 9.0, 9.0]])) == 0


def test_clear_starts_over(cb):
    v = cb.VoxelCloud(0.01, 3)
    v.add(np.array([[0.0, 0.0, 0.0]]))
    v.clear()
    assert len(v.array()) == 0 and not v.full


# --- remembering only the last sweeps (D-078) --------------------------------------

def at(*xs):
    """Return one point per x, each in its own voxel, on the x axis."""
    return np.array([[x, 0.0, 0.0] for x in xs])


def held(v):
    """Return the x of every point held, sorted."""
    return sorted(round(float(x), 3) for x in v.array()[:, 0])


def test_every_sweep_is_kept_unless_told(cb):
    v = cb.VoxelCloud(0.01, 1000)
    for k in range(300):
        v.add(at(0.05 * k))
    assert v.keep_sweeps == 0 and len(v.array()) == 300


def test_only_what_the_last_sweeps_saw_is_kept(cb):
    v = cb.VoxelCloud(0.01, 1000, keep_sweeps=3)
    for k in range(5):
        v.add(at(0.1 * k))
    assert held(v) == [0.2, 0.3, 0.4]


def test_a_voxel_seen_again_stays_and_one_not_seen_goes(cb):
    """Holding still keeps a wall; the place left behind goes."""
    v = cb.VoxelCloud(0.01, 1000, keep_sweeps=2)
    v.add(at(0.1, 0.5))
    v.add(at(0.1))
    assert held(v) == [0.1, 0.5]
    v.add(at(0.1))
    assert held(v) == [0.1]
    # Its first point is the one kept, as without forgetting.
    v.add(at(0.104))
    assert held(v) == [0.1]


def test_a_sweep_that_saw_nothing_still_counts(cb):
    v = cb.VoxelCloud(0.01, 1000, keep_sweeps=1)
    v.add(at(0.1))
    v.add(np.zeros((0, 3)))
    assert len(v.array()) == 0


def test_turning_it_on_forgets_at_once_and_says_how_much(cb):
    v = cb.VoxelCloud(0.01, 1000)
    for k in range(10):
        v.add(at(0.1 * k))
    v.array()
    assert not v.dirty
    assert v.set_keep_sweeps(3) == 7
    assert v.dirty and held(v) == [0.7, 0.8, 0.9]
    # ...and goes on forgetting from there.
    v.add(at(2.0))
    assert held(v) == [0.8, 0.9, 2.0]


def test_turning_it_off_keeps_what_is_there_and_forgets_no_more(cb):
    v = cb.VoxelCloud(0.01, 1000, keep_sweeps=2)
    for k in range(4):
        v.add(at(0.1 * k))
    assert v.set_keep_sweeps(0) == 0
    for k in range(4, 8):
        v.add(at(0.1 * k))
    assert held(v) == [0.2, 0.3, 0.4, 0.5, 0.6, 0.7]


def test_forgetting_makes_room_under_the_limit(cb):
    v = cb.VoxelCloud(0.01, 2, keep_sweeps=2)
    for k in range(6):
        v.add(at(0.1 * k))
    assert held(v) == [0.4, 0.5]


def test_clear_starts_the_sweeps_over_and_keeps_the_choice(cb):
    v = cb.VoxelCloud(0.01, 1000, keep_sweeps=2)
    for k in range(5):
        v.add(at(0.1 * k))
    v.clear()
    assert v.sweeps == 0 and len(v.array()) == 0 and v.keep_sweeps == 2
    v.add(at(1.0))
    v.add(at(1.1))
    assert held(v) == [1.0, 1.1]


def test_the_bookkeeping_follows_the_points(cb):
    """Every voxel is noted under the one sweep that last saw it."""
    v = cb.VoxelCloud(0.01, 1000, keep_sweeps=4)
    rng = np.random.default_rng(78)
    for _ in range(40):
        v.add(rng.uniform(0.0, 0.08, (30, 3)))
        noted = [k for keys in v.by_sweep.values() for k in keys]
        assert sorted(noted) == sorted(v.voxels) == sorted(v.seen)
        assert all(v.seen[k] == s for s, keys in v.by_sweep.items() for k in keys)
        assert all(v.sweeps - 4 < s <= v.sweeps for s in v.by_sweep)


def test_negative_coordinates_get_their_own_voxels(cb):
    # floor, not truncation: -0.004 and +0.004 are different centimetres.
    v = cb.VoxelCloud(0.01, 10)
    assert v.add(np.array([[-0.004, 0.0, 0.0], [0.004, 0.0, 0.0]])) == 2


def test_a_cloud_message_round_trips(cb):
    from sensor_msgs_py import point_cloud2
    pts = np.array([[1.0, 2.0, 3.0], [-0.5, 0.25, 0.0]], np.float32)
    msg = cb.xyz_cloud(pts, 'base_link', _stamp())
    assert (msg.width, msg.point_step, msg.row_step) == (2, 12, 24)
    back = np.array([list(p) for p in point_cloud2.read_points(
        msg, field_names=('x', 'y', 'z'))], np.float32)
    assert np.allclose(back, pts)


def test_an_empty_cloud_is_a_valid_message(cb):
    msg = cb.xyz_cloud(np.zeros((0, 3)), 'base_link', _stamp())
    assert msg.width == 0 and len(msg.data) == 0


# --- the node, with stand-ins ---------------------------------------------

class FakePub:
    """Records what is published."""

    def __init__(self):
        """Start empty."""
        self.sent = []

    def publish(self, msg):
        """Record the message."""
        self.sent.append(msg)

    def wait_for_all_acked(self, timeout):
        """Say every subscriber has it, and note how long it was given."""
        self.waited = timeout.nanoseconds / 1e9
        return True


class FakeBuffer:
    """A TF buffer holding one transform, or none."""

    def __init__(self, translation=None, rotation=(0.0, 0.0, 0.0, 1.0)):
        """Hold `translation`/`rotation`, or nothing if translation is None."""
        self.translation, self.rotation = translation, rotation
        self.asked_for = []

    def lookup_transform(self, target, source, when, timeout=None):
        """Return the held transform, as tf2 would."""
        from geometry_msgs.msg import TransformStamped
        self.asked_for.append(when)
        if self.translation is None:
            raise LookupError('no transform')
        t = TransformStamped()
        (t.transform.translation.x, t.transform.translation.y,
         t.transform.translation.z) = self.translation
        (t.transform.rotation.x, t.transform.rotation.y,
         t.transform.rotation.z, t.transform.rotation.w) = self.rotation
        return t


class FakeLogger:
    """Collects warnings."""

    def __init__(self):
        """Start empty."""
        self.warnings = []

    def warning(self, text, **_):
        """Record a warning."""
        self.warnings.append(text)

    def info(self, text, **_):
        """Ignore info."""


def bare_node(cb, buffer, still=True, fresh=True):
    """Return a CloudBuilder with stand-ins and no ROS underneath."""
    node = cb.CloudBuilder.__new__(cb.CloudBuilder)
    node.fixed_frame, node.lidar_frame = 'base_link', 'lidar_link'
    node.cloud = cb.VoxelCloud(0.01, 1000)
    node.still = types.SimpleNamespace(is_still=lambda now: still,
                                       is_fresh=lambda now: fresh,
                                       fresh_s=1.0)
    node.tf_buffer = buffer
    node.cloud_pub, node.live_pub = FakePub(), FakePub()
    node.beams_pub = FakePub()
    node.ray_every, node.fan_every, node.beam_lifetime_s = 10, 2, 0.6
    node.beam_period_s, node.beams_sent_at = 0.2, None
    node.said_full = False
    node.still_only = True
    node.recording, node.recording_pub = True, FakePub()
    logger = FakeLogger()
    node.get_logger = lambda: logger
    node.get_clock = lambda: types.SimpleNamespace(
        now=lambda: types.SimpleNamespace(to_msg=_stamp))
    return node


def test_a_still_scan_is_kept_where_the_lidar_is(cb):
    node = bare_node(cb, FakeBuffer((0.2, 0.0, 0.3)))
    node.on_scan(scan((0, 1.0)))
    assert np.allclose(node.cloud.array(), [[1.2, 0.0, 0.3]])


def test_paused_nothing_is_added_and_what_is_there_is_kept(cb):
    """D-059: OPEN with the lidar fitted pauses; the slice still shows."""
    from std_msgs.msg import Bool
    node = bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)))
    node.on_scan(scan((0, 1.0)))
    node.on_record(Bool(data=False))
    node.on_scan(scan((90, 1.0)))
    assert np.allclose(node.cloud.array(), [[1.0, 0.0, 0.0]])
    assert len(node.live_pub.sent) == 2 and len(node.beams_pub.sent) >= 1
    node.on_record(Bool(data=True))
    node.on_scan(scan((90, 1.0)))
    assert len(node.cloud.array()) == 2


def test_record_and_pause_are_said_on_the_latched_topic(cb):
    from std_msgs.msg import Bool
    node = bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)))
    node.on_record(Bool(data=False))
    node.on_record(Bool(data=False))
    node.on_record(Bool(data=True))
    assert [m.data for m in node.recording_pub.sent] == [False, False, True]
    assert node.recording is True


def test_it_starts_paused_and_says_so(cb, monkeypatch):
    """
    Nothing is kept until Record scan asks (2026-11-05, docs/lidar.md s12).

    The twin's arm appears straight up and swings to the screen arm's pose
    while the screen arm sits still, so a cloud that started recording
    would keep that swing (worked out, not measured). The node's own
    __init__, with rclpy's Node stubbed out, so nothing joins a ROS graph.
    """
    import tf2_ros.transform_listener
    pubs = {}

    def create_publisher(self, kind, topic, qos):
        pubs[topic] = FakePub()
        return pubs[topic]

    monkeypatch.setattr(cb.Node, '__init__', lambda self, name: None)
    for name, fn in (
            ('declare_parameter',
             lambda self, name, value: types.SimpleNamespace(value=value)),
            ('create_publisher', create_publisher),
            ('create_subscription', lambda self, *a, **k: None),
            ('create_service', lambda self, *a, **k: None),
            ('create_timer', lambda self, *a, **k: None),
            ('get_clock', lambda self: types.SimpleNamespace(
                now=lambda: types.SimpleNamespace(to_msg=_stamp)))):
        monkeypatch.setattr(cb.CloudBuilder, name, fn)
    monkeypatch.setattr(tf2_ros.transform_listener, 'TransformListener',
                        lambda buffer, node: None)
    node = cb.CloudBuilder()
    assert node.recording is False
    assert [m.data for m in pubs[cb.RECORDING_TOPIC].sent] == [False]

    from std_msgs.msg import Bool
    node.tf_buffer = FakeBuffer((0.0, 0.0, 0.0))
    logger = FakeLogger()
    node.get_logger = lambda: logger
    node.on_scan(scan((0, 1.0)))
    assert len(node.cloud.array()) == 0
    assert len(pubs['/lidar/live'].sent) == 1
    node.on_record(Bool(data=True))
    node.on_scan(scan((0, 1.0)))
    assert np.allclose(node.cloud.array(), [[1.0, 0.0, 0.0]])


def test_a_scan_while_moving_is_shown_live_but_not_kept(cb):
    node = bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)), still=False)
    node.on_scan(scan((0, 1.0)))
    assert len(node.live_pub.sent) == 1
    assert len(node.cloud.array()) == 0


def test_the_pose_used_is_the_latest_never_the_scans_stamp(cb):
    # The Pi's clock and the station's are not known to agree.
    buffer = FakeBuffer((0.0, 0.0, 0.0))
    node = bare_node(cb, buffer)
    msg = scan((0, 1.0))
    msg.header.stamp.sec = 123456
    node.on_scan(msg)
    (when,) = buffer.asked_for
    assert when.nanoseconds == 0      # rclpy Time(): "the latest you have"


def test_no_mount_on_tf_means_a_warning_and_nothing_published(cb):
    node = bare_node(cb, FakeBuffer(None))
    node.on_scan(scan((0, 1.0)))
    assert node.live_pub.sent == [] and len(node.cloud.array()) == 0
    assert 'lidar_link' in node.get_logger().warnings[0]


def test_a_stale_pose_places_nothing_not_even_live(cb):
    node = bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)), fresh=False)
    node.on_scan(scan((0, 1.0)))
    assert node.live_pub.sent == [] and len(node.cloud.array()) == 0
    assert '/joint_states' in node.get_logger().warnings[0]


def test_a_scan_draws_its_beams_in_the_lidars_frame(cb):
    node = bare_node(cb, FakeBuffer((0.2, 0.0, 0.3)), still=False)
    node.on_scan(scan((0, 1.0)))
    (sent,) = node.beams_pub.sent
    assert {m.header.frame_id for m in sent.markers} == {'lidar_link'}
    (rays,) = [m for m in sent.markers if m.ns == 'lidar_rays']
    assert np.allclose([(p.x, p.y, p.z) for p in rays.points],
                       [(0, 0, 0), (1.0, 0, 0)])


def test_beams_go_out_at_most_once_a_beam_period(cb):
    node = bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)))
    for now in (10.0, 10.1, 10.19, 10.21, 10.3, 10.45):
        node.send_beams(scan((0, 1.0)), now)
    assert len(node.beams_pub.sent) == 3      # 10.0, 10.21 and 10.45


def test_no_mount_or_a_stale_pose_draws_no_beams(cb):
    # The cloud's rules, so beams never point from a lidar nobody can place.
    for node in (bare_node(cb, FakeBuffer(None)),
                 bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)), fresh=False)):
        node.on_scan(scan((0, 1.0)))
        assert node.beams_pub.sent == []


def test_with_still_only_off_a_scan_while_moving_is_kept(cb):
    # still_only false, for a script (D-054): every scan with a fresh pose.
    node = bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)), still=False)
    node.still_only = False
    node.on_scan(scan((0, 1.0)))
    assert len(node.cloud.array()) == 1


def test_with_still_only_off_a_stale_pose_is_still_refused(cb):
    node = bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)), still=False, fresh=False)
    node.still_only = False
    node.on_scan(scan((0, 1.0)))
    assert len(node.cloud.array()) == 0 and node.live_pub.sent == []


def test_the_station_has_no_say_in_what_is_kept(cb):
    """
    Keep still scans whatever the station says (D-054).

    Every scanning mode keeps still scans only, so nothing the station sends
    can turn the rule off: D-031's topic for it is gone. D-078's
    keep_sweeps says how long kept scans stay, never which are kept.
    """
    import inspect
    source = inspect.getsource(cb.CloudBuilder)
    assert '/station/lidar/step_mode' not in source
    assert not hasattr(cb.CloudBuilder, 'on_step_mode')


def test_the_stations_choice_counts_only_the_sweeps_kept(cb):
    """D-078: a paused scan or one taken moving forgets nothing."""
    from std_msgs.msg import Bool, Int32
    node = bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)))
    node.on_keep_sweeps(Int32(data=2))
    node.on_scan(scan((0, 1.0)))
    node.on_record(Bool(data=False))
    node.on_scan(scan((90, 1.0)))
    node.on_record(Bool(data=True))
    node.still = types.SimpleNamespace(is_still=lambda now: False,
                                       is_fresh=lambda now: True, fresh_s=1.0)
    node.on_scan(scan((90, 1.0)))
    node.still.is_still = lambda now: True
    node.on_scan(scan((180, 1.0)))
    assert len(node.cloud.array()) == 2       # the first and this one
    node.on_scan(scan((270, 1.0)))
    assert np.allclose(sorted(map(tuple, node.cloud.array())),
                       [(-1.0, 0.0, 0.0), (0.0, -1.0, 0.0)], atol=1e-6)


def test_the_stations_choice_takes_hold_at_once_and_zero_keeps_all(cb):
    from std_msgs.msg import Int32
    node = bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)))
    for angle in (0, 90, 180):
        node.on_scan(scan((angle, 1.0)))
    node.on_keep_sweeps(Int32(data=1))
    assert node.cloud.keep_sweeps == 1 and len(node.cloud.array()) == 1
    node.on_keep_sweeps(Int32(data=-5))       # nonsense is every sweep
    assert node.cloud.keep_sweeps == 0
    node.on_scan(scan((0, 1.0)))
    assert len(node.cloud.array()) == 2


def test_it_hears_the_stations_choice_latched(cb, monkeypatch):
    """
    A builder started after the station still learns the choice (D-078).

    The station's SCAN OPTIONS choice is latched, and each TOOL change
    starts a new builder. The node's own __init__, rclpy's Node stubbed.
    """
    import tf2_ros.transform_listener
    from rclpy.qos import DurabilityPolicy
    subs = {}

    def create_subscription(self, kind, topic, callback, qos):
        subs[topic] = (kind, callback, qos)

    monkeypatch.setattr(cb.Node, '__init__', lambda self, name: None)
    for name, fn in (
            ('declare_parameter',
             lambda self, name, value: types.SimpleNamespace(value=value)),
            ('create_publisher', lambda self, *a, **k: FakePub()),
            ('create_subscription', create_subscription),
            ('create_service', lambda self, *a, **k: None),
            ('create_timer', lambda self, *a, **k: None),
            ('get_clock', lambda self: types.SimpleNamespace(
                now=lambda: types.SimpleNamespace(to_msg=_stamp)))):
        monkeypatch.setattr(cb.CloudBuilder, name, fn)
    monkeypatch.setattr(tf2_ros.transform_listener, 'TransformListener',
                        lambda buffer, node: None)
    node = cb.CloudBuilder()
    assert node.cloud.keep_sweeps == 0
    kind, callback, qos = subs[cb.KEEP_SWEEPS_TOPIC]
    assert cb.KEEP_SWEEPS_TOPIC == '/station/lidar/keep_sweeps'
    assert kind.__name__ == 'Int32' and callback == node.on_keep_sweeps
    assert qos.durability == DurabilityPolicy.TRANSIENT_LOCAL


def test_stopping_sends_the_arm_view_nothing_to_show(cb):
    """
    A TOOL change away from the lidar leaves no cloud in RViz (2026-11-21).

    What a new builder starts with: an empty cloud and slice, and the
    beams deleted, then a wait for RViz to have them, inside the 5 s the
    stack's stop gives. The signal path is test_cloud_builder_stop.py.
    """
    from visualization_msgs.msg import Marker
    node = bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)))
    node.on_scan(scan((0, 1.0)))
    node.publish_cloud()
    assert node.cloud_pub.sent[-1].width == 1
    assert node.leave_nothing_behind() is True
    assert node.cloud_pub.sent[-1].width == 0
    assert node.live_pub.sent[-1].width == 0
    assert {m.action for m in node.beams_pub.sent[-1].markers} == {Marker.DELETE}
    waited = [pub.waited for pub in (node.cloud_pub, node.live_pub, node.beams_pub)]
    assert 0.0 < max(waited) <= cb.LEAVE_WAIT_S < 5.0


def test_the_cloud_is_republished_only_when_it_changed(cb):
    node = bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)))
    node.publish_cloud()                       # dirty from clear(): sent
    node.publish_cloud()                       # unchanged: not sent
    node.on_scan(scan((0, 1.0)))
    node.publish_cloud()
    assert [m.width for m in node.cloud_pub.sent] == [0, 1]


def test_the_stations_clear_scan_clears_through_the_same_path(cb):
    # The topic callback calls on_clear with no request and a real Response.
    from std_srvs.srv import Trigger
    node = bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)))
    node.on_scan(scan((0, 1.0)))
    response = node.on_clear(None, Trigger.Response())
    assert response.success and len(node.cloud.array()) == 0


def test_clear_empties_and_says_how_much(cb):
    node = bare_node(cb, FakeBuffer((0.0, 0.0, 0.0)))
    node.on_scan(scan((0, 1.0), (90, 1.0)))
    response = node.on_clear(None, types.SimpleNamespace())
    assert response.success and response.message == 'cleared 2 points'
    assert node.cloud_pub.sent[-1].width == 0


def _stamp():
    """Return a zero builtin_interfaces Time."""
    from builtin_interfaces.msg import Time
    return Time()
