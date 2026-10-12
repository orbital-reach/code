"""
Hold up the lidar's slice view: where a return lands on the picture, and when.

The direction is the one that matters. docs/lidar.md section 5 checked on the
C1 that a thing in front of the arrow reads at 0 and a thing on its left at
+90; these tests hold the picture to "front is up, left is left" from there.

The node's publish logic runs with stand-in publishers, so nothing here joins
a ROS graph.
"""
import importlib
import math
import pathlib
import sys

import numpy as np
import pytest

PKG = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def sv():
    """Import the module under test."""
    sys.path.insert(0, str(PKG))
    return importlib.reload(importlib.import_module('arm_lidar.slice_view'))


def beams(*returns, count=360):
    """
    Return (ranges, angle_min, inc): inf everywhere but `returns`.

    `returns` are (degrees counter-clockwise from forward, metres).
    """
    inc = 2 * math.pi / count
    ranges = [math.inf] * count
    for deg, r in returns:
        ranges[round((math.radians(deg) + math.pi) / inc) % count] = r
    return ranges, -math.pi, inc


def where(sv, x, y, range_m=1.5):
    """
    Return the pixel a point at (x forward, y left) should land on.

    Worked out here, not by the module's to_pixels, so a picture test cannot
    pass by sharing the module's mistake: front is up, left is left.
    """
    s = sv.scale_px_per_m(range_m)
    return sv.WIDTH / 2 - y * s, sv.HEIGHT / 2 - x * s


def lit(img, u, v, sv):
    """Say whether the pixel at (u, v) is a point's colour, not scenery."""
    px = tuple(int(c) for c in img[int(round(v)), int(round(u))])
    return px != sv.BACKGROUND and px[1] > 150 and px[1] > px[0]


# --- geometry ---------------------------------------------------------------

@pytest.mark.parametrize('range_m, step', [
    (0.5, 0.1), (1.5, 0.25), (3.0, 0.5), (6.0, 1.0), (10.0, 2.0), (40.0, 5.0)])
def test_rings_are_round_numbers_and_never_too_many(sv, range_m, step):
    assert sv.ring_step(range_m) == step


def test_a_return_ahead_is_plus_x_and_one_to_the_left_is_plus_y(sv):
    x, y = sv.scan_points(*beams((0, 1.0), (90, 0.5)), range_m=1.5)
    got = sorted(zip(np.round(x, 6), np.round(y, 6)))
    assert got == [(0.0, 0.5), (1.0, 0.0)]


def test_no_return_and_out_of_view_returns_are_dropped(sv):
    ranges, a0, inc = beams((0, 1.0), (45, 2.0), (90, 0.0))
    ranges[10] = math.nan
    x, _ = sv.scan_points(ranges, a0, inc, range_m=1.5)
    assert len(x) == 1


def test_front_is_up_the_picture_and_left_is_left(sv):
    s = sv.scale_px_per_m(1.5)
    cx, cy = sv.WIDTH / 2, sv.HEIGHT / 2
    u, v = sv.to_pixels([1.0], [0.0], 1.5)
    assert (u[0], v[0]) == (cx, cy - s)
    u, v = sv.to_pixels([0.0], [1.0], 1.5)
    assert (u[0], v[0]) == (cx - s, cy)


def test_the_whole_view_fits_inside_the_margin(sv):
    s = sv.scale_px_per_m(1.5)
    assert sv.HEIGHT / 2 - 1.5 * s == sv.MARGIN


# --- the picture --------------------------------------------------------------

def test_the_picture_is_rgb_at_the_contract_size(sv):
    img = sv.render_slice([beams((0, 1.0))], 1.5)
    assert img.shape == (sv.HEIGHT, sv.WIDTH, 3)
    assert img.dtype == np.uint8


def test_a_thing_in_front_is_drawn_above_the_lidar(sv):
    img = sv.render_slice([beams((0, 1.0))], 1.5)
    assert lit(img, *where(sv, 1.0, 0.0), sv)
    # And not mirrored behind it.
    assert not lit(img, *where(sv, -1.0, 0.0), sv)


def test_a_thing_on_the_left_is_drawn_on_the_left(sv):
    img = sv.render_slice([beams((90, 1.0))], 1.5)
    assert lit(img, *where(sv, 0.0, 1.0), sv)
    assert not lit(img, *where(sv, 0.0, -1.0), sv)


def test_something_close_is_drawn_over_the_lidar_not_under_it(sv):
    # The direction check's stick sat 6.7 cm in front of the arrow.
    img = sv.render_slice([beams((0, 0.067))], 1.5)
    assert lit(img, *where(sv, 0.067, 0.0), sv)


def test_the_newest_scan_is_brighter_than_its_trail(sv):
    old, new = beams((0, 1.0)), beams((90, 1.0))
    img = sv.render_slice([old, new], 1.5)
    uo, vo = where(sv, 1.0, 0.0)
    un, vn = where(sv, 0.0, 1.0)
    old_px = img[int(vo), int(uo)].astype(int).sum()
    new_px = img[int(vn), int(un)].astype(int).sum()
    assert new_px > old_px > sum(sv.BACKGROUND)


def test_a_scan_does_not_stay_in_the_next_picture(sv):
    # The scenery is drawn once and cached; drawing on the cache itself
    # would pile every scan ever seen into every later picture.
    sv.render_slice([beams((0, 1.0))], 1.5)
    img = sv.render_slice([beams((90, 1.0))], 1.5)
    assert not lit(img, *where(sv, 1.0, 0.0), sv)
    assert lit(img, *where(sv, 0.0, 1.0), sv)


def test_dots_at_the_edge_are_clipped_not_wrapped(sv):
    # A dot half off the picture must not reappear on the far side.
    img = sv.render_slice([beams((0, 1.5))], 1.5, width=640, height=480)
    assert lit(img, *where(sv, 1.5, 0.0), sv)
    assert not lit(img, sv.WIDTH / 2, sv.HEIGHT - 2, sv)


def test_no_scans_still_draws_the_rings(sv):
    img = sv.render_slice([], 1.5)
    assert (img != np.array(sv.BACKGROUND, np.uint8)).any()


# --- when the node publishes ------------------------------------------------

class FakePub:
    """Records what is published; reports a fixed subscriber count."""

    def __init__(self, subscribers=0):
        """Start empty."""
        self.sent = []
        self.subscribers = subscribers

    def publish(self, msg):
        """Record the message."""
        self.sent.append(msg)

    def get_subscription_count(self):
        """Report the fixed count."""
        return self.subscribers


def bare_node(sv, watchers):
    """Return a SliceView with stand-in publishers and no ROS underneath."""
    import collections
    node = sv.SliceView.__new__(sv.SliceView)
    node.range_m = 1.5
    node.frame_id = 'lidar_optical_frame'
    node.scans = collections.deque(maxlen=5)
    node.image_pub = FakePub(watchers)
    node.info_pub = FakePub()
    return node


def scan_msg(sv, *returns):
    """Return a LaserScan carrying `returns`."""
    from sensor_msgs.msg import LaserScan
    ranges, a0, inc = beams(*returns)
    msg = LaserScan()
    msg.ranges, msg.angle_min, msg.angle_increment = ranges, a0, inc
    msg.header.stamp.sec = 42
    return msg


def test_camera_info_goes_out_with_every_scan_even_unwatched(sv):
    node = bare_node(sv, watchers=0)
    node.on_scan(scan_msg(sv, (0, 1.0)))
    node.on_scan(scan_msg(sv, (0, 1.0)))
    assert len(node.info_pub.sent) == 2
    info = node.info_pub.sent[0]
    assert info.header.frame_id == 'lidar_optical_frame'
    assert (info.width, info.height) == (sv.WIDTH, sv.HEIGHT)
    assert info.header.stamp.sec == 42


def test_no_picture_is_drawn_while_nobody_watches(sv):
    node = bare_node(sv, watchers=0)
    node.on_scan(scan_msg(sv, (0, 1.0)))
    assert node.image_pub.sent == []


def test_a_watched_view_gets_an_rgb8_picture_per_scan(sv):
    node = bare_node(sv, watchers=1)
    node.on_scan(scan_msg(sv, (0, 1.0)))
    (img,) = node.image_pub.sent
    assert img.encoding == 'rgb8'
    assert (img.width, img.height, img.step) == (sv.WIDTH, sv.HEIGHT,
                                                 sv.WIDTH * 3)
    assert len(img.data) == sv.WIDTH * sv.HEIGHT * 3
    assert img.header.frame_id == 'lidar_optical_frame'


def test_a_scan_with_no_angle_step_is_ignored_not_drawn(sv):
    node = bare_node(sv, watchers=1)
    msg = scan_msg(sv, (0, 1.0))
    msg.angle_increment = 0.0
    node.on_scan(msg)
    assert node.info_pub.sent == [] and node.image_pub.sent == []
