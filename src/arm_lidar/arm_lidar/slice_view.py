#!/usr/bin/env python3
"""
What the lidar sees right now, drawn from above and published as a camera.

THE LIDAR VIEW IS A CAMERA. The cameras window shows pictures, and a LaserScan
is not one, so this node draws every scan and publishes the drawing on the
camera contract (station-contracts.md section 5): /cameras/lidar/image_raw
and /cameras/lidar/camera_info. The station needs nothing new for it; the
`lidar` entry in cameras.yaml, `source: render`, is the whole integration.
An RViz inside a tile was rejected for the simulation views for the same
reason (D-019: tiles take frames, not windows), and keeping lidar points out
of the ARM VIEW was the user's ask (2026-10-12).

LIDAR OFF, TILE ON STANDBY. Nothing is published until a scan arrives, so
with the lidar off the tile reads STANDBY like an unplugged camera.
camera_info goes out with every scan, because liveness is judged from it.
The picture is drawn only while something subscribes to it, so an unwatched
view costs a few microseconds a scan.

FORWARD IS UP. The picture is in the lidar's own frame: the arrow on its lid
points up the screen and its left is the screen's left - both checked on the
C1, docs/lidar.md section 5. On the arm, that picture would turn as the
wrist turns; drawing it in the enclosure's frame needs the lidar in the URDF
first.
"""
import collections
import functools
import math
import sys

import cv2
import numpy as np
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image, LaserScan

WIDTH, HEIGHT = 640, 480
# Pixels kept clear between the outermost ring and the picture's edge.
MARGIN = 24

# RGB. A dark field so the points carry the picture, as on a radar. It is the
# station theme's bg_deep (#05070f, arm_station/ui/theme.py), the colour a
# camera tile letterboxes with, so the picture has no visible edge in a tile.
BACKGROUND = (5, 7, 15)
RING = (52, 68, 92)
RING_TEXT = (110, 128, 156)
POINT = (96, 240, 140)
LIDAR = (250, 200, 80)
FONT = cv2.FONT_HERSHEY_SIMPLEX

# Round numbers a ring may sit at, smallest first. The step chosen is the
# first that gives no more than MAX_RINGS rings inside the view.
RING_STEPS_M = (0.1, 0.25, 0.5, 1.0, 2.0, 5.0)
MAX_RINGS = 6


def ring_step(range_m):
    """Return the ring spacing in metres for a view `range_m` in radius."""
    for step in RING_STEPS_M:
        if range_m / step <= MAX_RINGS:
            return step
    return RING_STEPS_M[-1]


def scale_px_per_m(range_m, width=WIDTH, height=HEIGHT):
    """Return pixels per metre so `range_m` reaches the picture's margin."""
    return (min(width, height) / 2.0 - MARGIN) / range_m


def scan_points(ranges, angle_min, angle_increment, range_m):
    """
    Return (x, y) in metres of every return within `range_m`.

    The lidar's own frame: x forward, y left. inf, nan, zero and anything past
    the view are dropped.
    """
    r = np.asarray(ranges, dtype=float)
    a = angle_min + angle_increment * np.arange(len(r))
    with np.errstate(invalid='ignore'):
        keep = np.isfinite(r) & (r > 0.0) & (r <= range_m)
    return r[keep] * np.cos(a[keep]), r[keep] * np.sin(a[keep])


def to_pixels(x, y, range_m, width=WIDTH, height=HEIGHT):
    """Return pixel (u, v) arrays: forward is up the picture, left is left."""
    s = scale_px_per_m(range_m, width, height)
    return width / 2.0 - np.asarray(y) * s, height / 2.0 - np.asarray(x) * s


def fade(color, weight):
    """Return `color` blended toward the background by `weight` (1 = full)."""
    return tuple(int(b + (c - b) * weight) for c, b in zip(color, BACKGROUND))


@functools.lru_cache(maxsize=4)
def scenery(range_m, width=WIDTH, height=HEIGHT):
    """
    Return the parts of the picture that never change, drawn once.

    Rings, their labels, the forward line and the lidar itself. Cached because
    redrawing them every scan was most of what the first version spent; the
    caller copies it before drawing on it.
    """
    img = np.empty((height, width, 3), np.uint8)
    img[:] = BACKGROUND
    cx, cy = width // 2, height // 2
    s = scale_px_per_m(range_m, width, height)

    step = ring_step(range_m)
    k = 1
    outer = 0
    diagonal = math.sqrt(0.5)
    while k * step <= range_m + 1e-9:
        outer = int(round(k * step * s))
        cv2.circle(img, (cx, cy), outer, RING, 1, cv2.LINE_AA)
        # Down and right of each ring, where no other text is.
        cv2.putText(img, '%g m' % round(k * step, 2),
                    (cx + int(outer * diagonal) + 4,
                     cy + int(outer * diagonal) + 12),
                    FONT, 0.4, RING_TEXT, 1, cv2.LINE_AA)
        k += 1
    cv2.line(img, (cx, cy), (cx, cy - outer), RING, 1, cv2.LINE_AA)
    (tw, th), _ = cv2.getTextSize('front', FONT, 0.45, 1)
    cv2.putText(img, 'front', (cx - tw // 2, max(th + 2, cy - outer - 6)),
                FONT, 0.45, RING_TEXT, 1, cv2.LINE_AA)

    # The lidar itself, under the points so nothing close is hidden: a dot
    # with an arrow forward, like the one on its lid.
    cv2.circle(img, (cx, cy), 4, LIDAR, -1, cv2.LINE_AA)
    arrow = np.array([[cx, cy - 12], [cx - 4, cy - 6], [cx + 4, cy - 6]],
                     np.int32)
    cv2.fillPoly(img, [arrow], LIDAR, cv2.LINE_AA)
    img.setflags(write=False)
    return img


@functools.lru_cache(maxsize=4)
def disc(radius):
    """Return (dx, dy) pixel offsets filling a disc of `radius` pixels."""
    dy, dx = np.mgrid[-radius:radius + 1, -radius:radius + 1]
    inside = dx * dx + dy * dy <= radius * radius
    return dx[inside], dy[inside]


def stamp(img, us, vs, radius, color):
    """Paint a disc at every (u, v) at once, clipped to the picture."""
    dx, dy = disc(radius)
    u = (np.rint(us).astype(np.int64)[:, None] + dx).ravel()
    v = (np.rint(vs).astype(np.int64)[:, None] + dy).ravel()
    inside = (u >= 0) & (u < img.shape[1]) & (v >= 0) & (v < img.shape[0])
    img[v[inside], u[inside]] = color


def render_slice(scans, range_m, width=WIDTH, height=HEIGHT):
    """
    Draw scans from above; return an HxWx3 uint8 RGB array.

    `scans` is (ranges, angle_min, angle_increment) tuples, oldest first. The
    newest is drawn brightest and the older ones fade, so a moving object
    leaves a short trail rather than flickering.

    Dots are stamped all at once, not drawn one cv2.circle at a time: on
    2026-10-12 the per-dot loop (five scans, ~1000 dots) put this node at 24%
    of an OptiPlex core at 10 Hz.
    """
    img = scenery(range_m, width, height).copy()
    count = len(scans)
    for age, (ranges, angle_min, inc) in enumerate(scans):
        weight = (age + 1) / count
        color = fade(POINT, 0.25 + 0.75 * weight)
        radius = 3 if age == count - 1 else 2
        x, y = scan_points(ranges, angle_min, inc, range_m)
        us, vs = to_pixels(x, y, range_m, width, height)
        stamp(img, us, vs, radius, color)
    return img


class SliceView(Node):
    """Draws /lidar/scan into /cameras/<camera_id>/image_raw."""

    def __init__(self):
        """Read parameters and wire the topics."""
        super().__init__('lidar_slice_view')
        self.range_m = float(self.declare_parameter('range_m', 1.5).value)
        trail = int(self.declare_parameter('trail', 5).value)
        camera_id = self.declare_parameter('camera_id', 'lidar').value
        self.frame_id = '%s_optical_frame' % camera_id
        base = '/cameras/%s/' % camera_id
        self.image_pub = self.create_publisher(Image, base + 'image_raw', 5)
        self.info_pub = self.create_publisher(
            CameraInfo, base + 'camera_info', 5)
        self.scans = collections.deque(maxlen=max(1, trail))
        # Best effort: the scans cross the wire from the camera Pi, and a
        # late scan is worth less than the next one.
        self.create_subscription(LaserScan, '/lidar/scan', self.on_scan,
                                 qos_profile_sensor_data)

    def on_scan(self, msg):
        """Remember the scan; say the camera is alive; draw if watched."""
        if not math.isfinite(msg.angle_increment) or msg.angle_increment == 0:
            return
        self.scans.append((msg.ranges, msg.angle_min, msg.angle_increment))
        info = CameraInfo()
        info.header.stamp = msg.header.stamp
        info.header.frame_id = self.frame_id
        info.width, info.height = WIDTH, HEIGHT
        self.info_pub.publish(info)
        if self.image_pub.get_subscription_count() == 0:
            return
        img = render_slice(list(self.scans), self.range_m)
        out = Image()
        out.header = info.header
        out.height, out.width = img.shape[:2]
        out.encoding = 'rgb8'
        out.step = out.width * 3
        out.data = img.tobytes()
        self.image_pub.publish(out)


def main(args=None):
    """Spin until shut down."""
    rclpy.init(args=args if args is not None else sys.argv)
    node = SliceView()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
