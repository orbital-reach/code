#!/usr/bin/env python3
"""
The lidar's point cloud, seen from where the simulation views look (D-054).

OFF SINCE D-078 (2026-11-21), KEPT FOR LATER. The user had these tiles
taken off the cameras window ("but keep in code in case we want to read
later"): lidar_views.launch.xml starts this node only with cloud_views:=true,
and cameras.yaml keeps the five entries commented out. Both go back
together, or the tiles read STANDBY (docs/lidar.md s20). What follows is
how it works when it runs.

Dark until scans fill it. The cameras window's LIDAR side has one tile per view here, each the same
place and the same lens as a SIMULATION view (the four top corners and the
top-down), but showing nothing but what the lidar has measured: the built
cloud, coloured by height, the slice it sees right now in green, and a
yellow dot where the lidar is. Side by side with SIMULATION, a student sees
the scene and what the scan made of it, from the same spot.

A PICTURE, NOT A WINDOW. Each view is published on the camera contract
(station-contracts.md section 5), /cameras/lidar_<view>/image_raw and
camera_info, so the station shows it as it shows any camera: `source: render`
in cameras.yaml, as for slice_view (D-029, and D-019's reason: tiles take
frames, not windows).

THE VIEWS COME FROM THE DESCRIPTION, never from a copy of their numbers:
each one's <sim id>_optical_frame and lens (horizontal_fov, and the picture's
shape) are read from the same Gazebo description the twin renders, built
here with xacro, so the LIDAR tile and its SIMULATION twin cannot drift
apart. The pictures are drawn larger than Gazebo's (`width`), with the same
field of view.

WHEN IT DRAWS. camera_info goes out twice a second for every view while the
cloud builder runs (it is what says a tile is live), and nothing at all
while it does not, so the tiles read STANDBY with no lidar. A picture is
drawn only for a view somebody subscribes to, when the cloud or the live
slice has changed, at most `rate_hz`.

DEPTH IS HONOURED. A near point hides a far one behind it: each point is a
dot whose size follows its distance (a voxel's apparent size, within 1-4
px), and every pixel keeps its nearest dot. Done with a min-filter over one
packed depth-and-index image per dot size, not a loop over points: the cloud
can hold 200,000.
"""
import math
import signal
import sys
import xml.etree.ElementTree as ET

import cv2
import numpy as np
import rclpy
from rclpy.duration import Duration
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.signals import SignalHandlerOptions
from rclpy.time import Time
from sensor_msgs.msg import CameraInfo, Image, PointCloud2

# The simulation views mirrored, by the part of their id after `sim_`. Not
# sim_wrist: it rides on the arm, and a view of the cloud from the lidar's
# own arm says less than the slice view already does.
VIEWS = ('front_left', 'front_right', 'back_left', 'back_right', 'overhead')
SOURCE_PREFIX = 'sim_'
VIEW_PREFIX = 'lidar_'

# RGB. The station theme's bg_deep, as slice_view uses: the colour a tile
# letterboxes with, so the picture has no visible edge.
BACKGROUND = (5, 7, 15)
HINT = (110, 128, 156)
LIVE = (96, 240, 140)
LIDAR = (250, 200, 80)
FONT = cv2.FONT_HERSHEY_SIMPLEX
EMPTY_TEXT = 'Nothing scanned yet'

# Heights the colours run over, in base_link: the table to the enclosure's
# ceiling as it was (enclosure.yaml, interior z 0 to 0.45; 0.787 since
# 2026-11-18, left here, near the top of the arm's reach). Below is the
# first colour, above the last.
COLOUR_LOW_M = 0.0
COLOUR_HIGH_M = 0.45
# Farther points are drawn dimmer, so depth reads at a glance: full
# brightness to NEAR_M, down to FAR_SHADE at FAR_M and beyond.
NEAR_M = 0.15
FAR_M = 0.9
FAR_SHADE = 0.45

# A dot is about DOT_SHARE of a voxel's apparent size, so the voxels stay
# visible as dots, within these radii in pixels.
DOT_SHARE = 0.7
MIN_RADIUS_PX = 1
MAX_RADIUS_PX = 4
LIVE_RADIUS_PX = 2

# Packing depth and point index into one float64 for the min-filter: depth
# to 0.1 mm in the high bits, index in the low INDEX_BITS. Exact up to 2^53,
# so depths to 400 m and indices to 2^21 (the cloud's 200,000 and the live
# slice besides).
DEPTH_STEP_M = 1e-4
INDEX_BITS = 21


def rpy_matrix(roll, pitch, yaw):
    """Return the rotation of a URDF origin's rpy: yaw, then pitch, then roll."""
    cr, sr = math.cos(roll), math.sin(roll)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cy, sy = math.cos(yaw), math.sin(yaw)
    return np.array([
        [cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
        [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
        [-sp, cp * sr, cp * cr],
    ])


def fixed_pose(root, base, frame):
    """
    Return (R, t): `frame` in `base`, through fixed joints only.

    R's columns are frame's axes in base, t its origin. Raises ValueError if
    the way from frame up to base crosses a joint that moves, or never
    reaches base.
    """
    parent_joint = {j.find('child').get('link'): j for j in root.findall('joint')}
    R, t = np.eye(3), np.zeros(3)
    link = frame
    while link != base:
        joint = parent_joint.get(link)
        if joint is None:
            raise ValueError('%s is not below %s' % (frame, base))
        if joint.get('type') != 'fixed':
            raise ValueError('%s moves: %s is not fixed' % (frame, joint.get('name')))
        origin = joint.find('origin')
        xyz = [float(v) for v in (origin.get('xyz') if origin is not None else '0 0 0').split()]
        rpy = [float(v) for v in (origin.get('rpy') if origin is not None else '0 0 0').split()]
        Rj = rpy_matrix(*rpy)
        R, t = Rj @ R, Rj @ t + np.array(xyz)
        link = joint.find('parent').get('link')
    return R, t


class View:
    """One LIDAR view: where it looks from, and its pinhole."""

    def __init__(self, view_id, frame, R, t, width, height, hfov, near):
        """Scale the pinhole to `width`, keeping the field of view."""
        self.id = view_id
        self.frame = frame
        self.R = np.asarray(R, float)
        self.t = np.asarray(t, float)
        self.width = int(width)
        self.height = int(height)
        self.fx = self.width / (2.0 * math.tan(hfov / 2.0))
        self.fy = self.fx
        self.cx = self.width / 2.0
        self.cy = self.height / 2.0
        self.near = float(near)

    def project(self, points):
        """Return (u, v, depth) for `points` (Nx3, base_link); NaN behind."""
        pc = (np.asarray(points, float).reshape(-1, 3) - self.t) @ self.R
        z = pc[:, 2]
        with np.errstate(divide='ignore', invalid='ignore'):
            front = z > self.near
            u = np.where(front, self.fx * pc[:, 0] / z + self.cx, np.nan)
            v = np.where(front, self.fy * pc[:, 1] / z + self.cy, np.nan)
        return u, v, np.where(front, z, np.nan)


def views_from_urdf(urdf, names=VIEWS, width=640, base='base_link'):
    """
    Return a View per name, from the description's Gazebo camera sensors.

    Each sensor is found by its topic (cameras/sim_<name>/image_raw), its
    frame by <optical_frame_id>, its lens by horizontal_fov and image size.
    A name the description has no sensor for raises ValueError: a LIDAR tile
    with no view behind it would never light up, and nothing would say why.
    """
    root = ET.fromstring(urdf)
    sensors = {}
    for sensor in root.iter('sensor'):
        if sensor.get('type') != 'camera':
            continue
        parts = (sensor.findtext('topic') or '').strip().split('/')
        if len(parts) >= 2 and parts[0] == 'cameras':
            sensors[parts[1]] = sensor
    out = []
    for name in names:
        sensor = sensors.get(SOURCE_PREFIX + name)
        if sensor is None:
            raise ValueError('the description has no %s%s camera to mirror'
                             % (SOURCE_PREFIX, name))
        cam = sensor.find('camera')
        frame = cam.findtext('optical_frame_id').strip()
        src_w = float(cam.findtext('image/width'))
        src_h = float(cam.findtext('image/height'))
        R, t = fixed_pose(root, base, frame)
        out.append(View(VIEW_PREFIX + name, frame, R, t, width,
                        round(width * src_h / src_w),
                        float(cam.findtext('horizontal_fov')),
                        float(cam.findtext('clip/near') or 0.02)))
    return out


def default_views_urdf():
    """Return the Gazebo description the twin's views are placed in."""
    import os

    import xacro
    from ament_index_python.packages import get_package_share_directory
    path = os.path.join(get_package_share_directory('arm_description'),
                        'urdf', 'arm.urdf.xacro')
    return xacro.process_file(path, mappings={
        'hardware_plugin': 'gz_ros2_control/GazeboSimSystem',
        'end_effector': 'none', 'camera_mount': 'none',
        'sim_cameras': 'enclosure'}).toxml()


def _palette():
    """
    Return 256 RGB colours, low to high: OpenCV's turbo, less its darkest.

    Turbo starts near black, and the table, the lowest thing there is, came
    out almost the colour of the background (2026-10-31, first render); from
    PALETTE_START it starts at a blue.
    """
    ramp = np.linspace(PALETTE_START, 255, 256).astype(np.uint8).reshape(-1, 1)
    return cv2.applyColorMap(ramp, cv2.COLORMAP_TURBO).reshape(256, 3)[:, ::-1]


PALETTE_START = 40
PALETTE = _palette()


def height_colours(z):
    """Return an Nx3 uint8 RGB colour for each height (m, base_link)."""
    share = (np.asarray(z, float) - COLOUR_LOW_M) / (COLOUR_HIGH_M - COLOUR_LOW_M)
    index = np.clip(np.nan_to_num(share) * 255.0, 0, 255).astype(np.int64)
    return PALETTE[index]


def shade(colours, depth):
    """Return `colours` dimmed with distance (see NEAR_M, FAR_M)."""
    share = np.clip((np.asarray(depth, float) - NEAR_M) / (FAR_M - NEAR_M), 0.0, 1.0)
    factor = 1.0 - (1.0 - FAR_SHADE) * share
    return (colours * factor[:, None]).astype(np.uint8)


def dot_radii(view, depth, voxel_m):
    """Return each point's dot radius in pixels: DOT_SHARE of a voxel."""
    with np.errstate(divide='ignore', invalid='ignore'):
        r = np.rint(0.5 * DOT_SHARE * view.fx * voxel_m / depth)
    return np.clip(np.nan_to_num(r, nan=MIN_RADIUS_PX), MIN_RADIUS_PX,
                   MAX_RADIUS_PX).astype(np.int64)


def _kernel(radius):
    # Square: a voxel is a cube, and a square min-filter is separable in
    # OpenCV, 0.5-1.2 ms against an ellipse's 0.7-5.8 at radius 1-4 on this
    # canvas (measured on the OptiPlex, 2026-10-31).
    size = 2 * radius + 1
    return cv2.getStructuringElement(cv2.MORPH_RECT, (size, size))


def nearest_keys(view, u, v, depth, radii, index):
    """
    Return an HxW float64 image: each pixel's nearest dot, packed.

    The low INDEX_BITS of a finite pixel are the dot's `index`, the rest its
    depth; inf where no dot reaches. One z-buffer per dot size, each spread
    by a min-filter of that size, then the nearest of them.
    """
    # Drawn on a canvas MAX_RADIUS_PX larger all round, then cropped: a dot
    # whose centre is just outside the picture still reaches in, as far as
    # it should.
    pad = MAX_RADIUS_PX
    h, w = view.height + 2 * pad, view.width + 2 * pad
    out = np.full((h, w), np.inf)
    ok = np.isfinite(u) & np.isfinite(v)
    ui = np.rint(u[ok]).astype(np.int64) + pad
    vi = np.rint(v[ok]).astype(np.int64) + pad
    inside = (ui >= 0) & (ui < w) & (vi >= 0) & (vi < h)
    if inside.any():
        ui, vi = ui[inside], vi[inside]
        d, r, idx = depth[ok][inside], radii[ok][inside], index[ok][inside]
        packed = np.rint(d / DEPTH_STEP_M) * float(1 << INDEX_BITS) + idx
        layer = np.empty(h * w)
        for radius in np.unique(r):
            sel = r == radius
            layer.fill(np.inf)
            np.minimum.at(layer, vi[sel] * w + ui[sel], packed[sel])
            spread = cv2.erode(layer.reshape(h, w), _kernel(int(radius)),
                               borderType=cv2.BORDER_CONSTANT,
                               borderValue=np.inf)
            np.minimum(out, spread, out=out)
    return out[pad:pad + view.height, pad:pad + view.width]


class Layer:
    """
    A view's cloud, drawn: its nearest-dot image and its picture.

    Kept between pictures, so a new live slice (ten a second) costs a copy
    and the slice's few hundred dots; the cloud is redrawn only when it
    changes (twice a second at most, cloud_builder's publish_period).
    """

    def __init__(self, view, cloud, voxel_m=0.01):
        """Draw `cloud` (Nx3, base_link) as `view` sees it."""
        cloud = np.asarray(cloud, float).reshape(-1, 3)
        self.count = len(cloud)
        if self.count:
            u, v, depth = view.project(cloud)
            self.keys = nearest_keys(view, u, v, depth,
                                     dot_radii(view, depth, voxel_m),
                                     np.arange(self.count, dtype=np.int64))
            colours = shade(height_colours(cloud[:, 2]),
                            np.nan_to_num(depth, nan=FAR_M))
        else:
            self.keys = np.full((view.height, view.width), np.inf)
            colours = np.zeros((0, 3), np.uint8)
        # One lookup for the whole picture: a pixel no dot reaches points at
        # the background, one row past the dots. A masked assignment of only
        # the lit pixels cost 11 ms of a 17 ms picture (profiled 2026-10-31).
        table = np.vstack([colours, np.uint8(BACKGROUND).reshape(1, 3)])
        flat = np.where(np.isfinite(self.keys), self.keys, float(len(colours))).ravel()
        idx = flat.astype(np.int64) & ((1 << INDEX_BITS) - 1)
        self.picture = table[idx].reshape(view.height, view.width, 3)
        # Each pixel's nearest dot's depth, in DEPTH_STEP_M, for the live
        # slice to be tested against: inf where no dot reaches.
        self.depth_steps = np.floor(self.keys / float(1 << INDEX_BITS))


def _square(radius):
    span = np.arange(-radius, radius + 1)
    dx, dy = np.meshgrid(span, span)
    return dx.ravel(), dy.ravel()


def compose(view, layer, live=None, lidar=None):
    """
    Return the picture: `layer`'s cloud, the live slice, the lidar's dot.

    The live slice (Nx3, base_link) is green, squares of LIVE_RADIUS_PX,
    painted wherever it is nearer than the cloud, and winning a tie, 1 cm's
    worth: it is where the lidar is looking now. `lidar` is the lidar's
    position, or None. The cloud's picture is the layer's, copied, not drawn
    again: composing it afresh cost 9.4 ms a picture at 32,000 points, for
    five views five times a second (measured 2026-10-31).
    """
    img = layer.picture.copy()
    live = (np.zeros((0, 3)) if live is None
            else np.asarray(live, float).reshape(-1, 3))
    if len(live):
        u, v, depth = view.project(live)
        ok = np.isfinite(u) & np.isfinite(v)
        steps = np.rint((depth[ok] - 0.01) / DEPTH_STEP_M)
        dx, dy = _square(LIVE_RADIUS_PX)
        us = (np.rint(u[ok]).astype(np.int64)[:, None] + dx).ravel()
        vs = (np.rint(v[ok]).astype(np.int64)[:, None] + dy).ravel()
        steps = np.repeat(steps, len(dx))
        inside = (us >= 0) & (us < view.width) & (vs >= 0) & (vs < view.height)
        us, vs, steps = us[inside], vs[inside], steps[inside]
        nearer = steps < layer.depth_steps[vs, us]
        img[vs[nearer], us[nearer]] = LIVE

    if lidar is not None:
        u, v, _ = view.project(np.asarray(lidar, float).reshape(1, 3))
        if np.isfinite(u[0]) and np.isfinite(v[0]):
            centre = (int(round(u[0])), int(round(v[0])))
            cv2.circle(img, centre, 6, LIDAR, 1, cv2.LINE_AA)
            cv2.circle(img, centre, 3, LIDAR, -1, cv2.LINE_AA)

    if layer.count == 0:
        scale = view.width / 640.0
        (tw, _), _ = cv2.getTextSize(EMPTY_TEXT, FONT, 0.7 * scale, 1)
        cv2.putText(img, EMPTY_TEXT,
                    ((view.width - tw) // 2, view.height - int(28 * scale)),
                    FONT, 0.7 * scale, HINT, 1, cv2.LINE_AA)
    return img


def render_view(view, cloud, live=None, lidar=None, voxel_m=0.01):
    """Draw one LIDAR view from scratch; return an HxWx3 uint8 RGB array."""
    return compose(view, Layer(view, cloud, voxel_m), live, lidar)


def cloud_points(msg):
    """Return a PointCloud2's x, y, z as an Nx3 float array."""
    if msg.width * msg.height == 0:
        return np.zeros((0, 3))
    names = [f.name for f in msg.fields]
    offsets = {f.name: f.offset for f in msg.fields}
    if names[:3] != ['x', 'y', 'z'] or offsets['x'] != 0:
        raise ValueError('expected x, y, z float32 first, got %s' % names)
    raw = np.frombuffer(bytes(msg.data), np.uint8).reshape(-1, msg.point_step)
    xyz = raw[:, :12].copy().view(np.float32).reshape(-1, 3)
    return xyz.astype(float)


class CloudViews(Node):
    """Draws /lidar/cloud and /lidar/live into one camera per view."""

    def __init__(self):
        """Read parameters, find the views, and wire the topics."""
        super().__init__('lidar_cloud_views')
        from tf2_ros.buffer import Buffer
        from tf2_ros.transform_listener import TransformListener
        p = self.declare_parameter
        self.fixed_frame = p('fixed_frame', 'base_link').value
        self.lidar_frame = p('lidar_frame', 'lidar_link').value
        self.voxel_m = float(p('voxel_m', 0.01).value)
        names = list(p('views', list(VIEWS)).value)
        width = int(p('width', 640).value)
        urdf = p('views_urdf', '').value or default_views_urdf()
        self.views = views_from_urdf(urdf, names, width, self.fixed_frame)
        rate_hz = float(p('rate_hz', 5.0).value)
        info_hz = float(p('info_hz', 2.0).value)

        self.cloud = np.zeros((0, 3))
        self.live = np.zeros((0, 3))
        self.changed = {v.id: True for v in self.views}
        # Each view's drawn cloud, None once the cloud has changed under it.
        self.layers = {v.id: None for v in self.views}
        self.image_pubs, self.info_pubs = {}, {}
        for view in self.views:
            base = '/cameras/%s/' % view.id
            self.image_pubs[view.id] = self.create_publisher(Image, base + 'image_raw', 2)
            self.info_pubs[view.id] = self.create_publisher(CameraInfo, base + 'camera_info', 5)

        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(PointCloud2, '/lidar/cloud', self.on_cloud, latched)
        self.create_subscription(PointCloud2, '/lidar/live', self.on_live, 1)
        self.create_timer(1.0 / rate_hz, self.draw)
        self.create_timer(1.0 / info_hz, self.say_alive)
        self.get_logger().info('drawing %d lidar views: %s' % (
            len(self.views), ', '.join(v.id for v in self.views)))

    def _mark_changed(self):
        for key in self.changed:
            self.changed[key] = True

    def on_cloud(self, msg):
        """Keep the newest built cloud."""
        self.cloud = cloud_points(msg)
        self.layers = {key: None for key in self.layers}
        self._mark_changed()

    def on_live(self, msg):
        """Keep the newest live slice."""
        self.live = cloud_points(msg)
        self._mark_changed()

    def _lidar_position(self):
        try:
            tf = self.tf_buffer.lookup_transform(
                self.fixed_frame, self.lidar_frame, Time(),
                timeout=Duration(seconds=0.0))
        except Exception:  # tf2 raises several unrelated types
            return None
        t = tf.transform.translation
        return (t.x, t.y, t.z)

    def _info(self, view, stamp):
        info = CameraInfo()
        info.header.stamp = stamp
        info.header.frame_id = view.frame
        info.width, info.height = view.width, view.height
        info.distortion_model = 'plumb_bob'
        info.d = [0.0] * 5
        info.k = [view.fx, 0.0, view.cx, 0.0, view.fy, view.cy, 0.0, 0.0, 1.0]
        info.p = [view.fx, 0.0, view.cx, 0.0, 0.0, view.fy, view.cy, 0.0,
                  0.0, 0.0, 1.0, 0.0]
        return info

    def say_alive(self):
        """camera_info for every view, while the cloud builder runs."""
        if self.count_publishers('/lidar/cloud') == 0:
            return
        stamp = self.get_clock().now().to_msg()
        for view in self.views:
            self.info_pubs[view.id].publish(self._info(view, stamp))

    def draw(self):
        """Draw each watched view that has changed."""
        watched = [v for v in self.views
                   if self.changed[v.id]
                   and self.image_pubs[v.id].get_subscription_count() > 0]
        if not watched:
            return
        lidar = self._lidar_position()
        stamp = self.get_clock().now().to_msg()
        for view in watched:
            if self.layers[view.id] is None:
                self.layers[view.id] = Layer(view, self.cloud, self.voxel_m)
            img = compose(view, self.layers[view.id], self.live, lidar)
            self.changed[view.id] = False
            out = Image()
            out.header.stamp = stamp
            out.header.frame_id = view.frame
            out.height, out.width = img.shape[:2]
            out.encoding = 'rgb8'
            out.step = out.width * 3
            out.data = img.tobytes()
            self.image_pubs[view.id].publish(out)
            self.info_pubs[view.id].publish(self._info(view, stamp))


def main(args=None):
    """
    Spin until SIGINT or SIGTERM, then stop between callbacks.

    rclpy's own handlers shut the context down under a callback that is
    mid-publish, and the publish then raises (CLAUDE.md's traps table:
    panel_driver, tag_detector). Here a signal only sets a flag.
    """
    rclpy.init(args=args if args is not None else sys.argv,
               signal_handler_options=SignalHandlerOptions.NO)
    stopping = []
    signal.signal(signal.SIGINT, lambda *_: stopping.append(1))
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    node = CloudViews()
    try:
        while not stopping and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.1)
    except ExternalShutdownException:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
