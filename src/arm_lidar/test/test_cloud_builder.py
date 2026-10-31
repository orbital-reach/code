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
    node.said_full = False
    node.still_only = True
    logger = FakeLogger()
    node.get_logger = lambda: logger
    node.get_clock = lambda: types.SimpleNamespace(
        now=lambda: types.SimpleNamespace(to_msg=_stamp))
    return node


def test_a_still_scan_is_kept_where_the_lidar_is(cb):
    node = bare_node(cb, FakeBuffer((0.2, 0.0, 0.3)))
    node.on_scan(scan((0, 1.0)))
    assert np.allclose(node.cloud.array(), [[1.2, 0.0, 0.3]])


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
    can turn the rule off: D-031's topic for it is gone.
    """
    import inspect
    source = inspect.getsource(cb.CloudBuilder)
    assert '/station/lidar/step_mode' not in source
    assert not hasattr(cb.CloudBuilder, 'on_step_mode')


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
