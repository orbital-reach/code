#!/usr/bin/env python3
"""
Find the printed tags in one camera's pictures, and say where they are.

D-042, docs/fiducial-tags.md. Subscribes to one camera from cameras.yaml
(`camera`, e.g. overhead) and publishes, for every picture it looks at,
arm_interfaces/TagDetections on /cameras/<id>/tags: each tag's number and
corners, and, when the camera is calibrated, where the tag is in the
camera's optical frame. Nothing here knows what a tag is ON; that is for
whoever listens (scan-to-learn, assisted mode), from config/tags.yaml.

AN EMPTY MESSAGE FOR A PICTURE WITH NO TAGS, so silence on the topic means
the detector or the camera has stopped, never "nothing in view".

AT MOST max_rate_hz PICTURES A SECOND (10). The overhead camera sends about
17 a second at 1600x1200; looking at fewer costs a listener nothing it can
use and leaves the station host its cores. The subscription keeps one
picture and drops what it cannot get to, so it never falls behind.

THE CAMERA'S OWN TRANSPORT, from cameras.yaml, the way the station's
registry picks it: the Pi's cameras send only JPEG, Gazebo only raw. A
compressed picture is decoded straight to grey, which skips the colour.

A POSE ONLY FROM A CALIBRATION. Without one camera_info's K is zeros (or a
guess), and a pose from it is a number that means nothing. With zeros, tags
are numbered and outlined but not located, and the log says so once. The
real cameras have no calibration yet: cameras.launch.py passes an empty
camera_info_url (2026-10-20).

TEACHERS' OBJECTS TOO (D-052): the station's OBJECTS AND TAGS keeps one
folder per tagged object under `objects_dir`
(${ARM_STATION_DATA:-~/.local/share/arm_station}/objects by default), each
object.json with the tag's measured size. They are added to tags.yaml's
list, and looked at again each report period, so a teacher's new object is
located within seconds without restarting anything.

TO MEASURE WITH (report_period_s, 5 s): a log line per period with each
listed size-test tag, how often it was seen and how big, and, once the
camera is calibrated, how far from the lens it was (straight line, median),
so the size test and a tape-measure check of the calibration
(docs/fiducial-tags.md) need nothing but this node. /cameras/<id>/tags/image
shows the outlines, drawn only while something watches it.
"""
import os
import pathlib
import signal
import sys
import time

from ament_index_python.packages import get_package_share_directory
from arm_interfaces.msg import TagDetection, TagDetections
from arm_vision import tags
import cv2
import numpy as np
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import CameraInfo, CompressedImage, Image
import yaml

# The distortion models `locate` can use as they come; anything else (a
# fisheye, `equidistant`) needs its own undistortion first.
DISTORTION_MODELS = ('', 'plumb_bob', 'rational_polynomial')

TRANSPORTS = ('raw', 'compressed')


def camera_transport(cameras_file, camera_id):
    """Return the transport cameras.yaml declares for `camera_id`."""
    data = yaml.safe_load(pathlib.Path(cameras_file).read_text()) or {}
    for camera in data.get('cameras') or []:
        if isinstance(camera, dict) and camera.get('id') == camera_id:
            return camera.get('transport', 'raw')
    raise ValueError(f'{cameras_file} has no camera {camera_id!r}')


def image_to_gray(encoding, height, width, step, data):
    """Return a sensor_msgs/Image's pixels as one grey channel, uint8."""
    channels = {'mono8': 1, 'rgb8': 3, 'bgr8': 3, 'rgba8': 4, 'bgra8': 4}
    n = channels.get(encoding)
    if n is None:
        raise ValueError(f'cannot read {encoding!r} pictures')
    rows = np.frombuffer(bytes(data), np.uint8).reshape(height, step)
    pixels = rows[:, :width * n]
    if n == 1:
        return np.ascontiguousarray(pixels)
    pixels = pixels.reshape(height, width, n)
    code = {'rgb8': cv2.COLOR_RGB2GRAY, 'bgr8': cv2.COLOR_BGR2GRAY,
            'rgba8': cv2.COLOR_RGBA2GRAY, 'bgra8': cv2.COLOR_BGRA2GRAY}[encoding]
    return cv2.cvtColor(pixels, code)


def compressed_to_gray(data):
    """Return a JPEG or PNG's pixels as one grey channel, or None if unreadable."""
    return cv2.imdecode(np.frombuffer(bytes(data), np.uint8), cv2.IMREAD_GRAYSCALE)


class Tally:
    """What the detector saw over one report period, for its log line."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.pictures = 0
        self.ms = []
        self.sides = {}
        self.distances = {}

    def add(self, seen, ms, distances=None):
        """Count one picture; `distances` maps a placed tag's id to metres."""
        self.pictures += 1
        self.ms.append(ms)
        for s in seen:
            self.sides.setdefault(s.id, []).append(s.side_px)
        for tag_id, metres in (distances or {}).items():
            self.distances.setdefault(tag_id, []).append(metres)

    def line(self, catalog, size, period_s):
        """
        Return the report: every size-test tag, then anything else seen.

        A size-test tag is listed even when it was never seen, because "0%"
        is the answer the size test is asking for.
        """
        if not self.pictures:
            return 'no pictures'
        w, h = size
        out = [f'{w}x{h}, {self.pictures / period_s:.1f} pictures/s, '
               f'{np.median(self.ms):.0f} ms each.']
        listed = [t.id for t in catalog.with_role('test')]
        for tag_id in listed + sorted(set(self.sides) - set(listed)):
            tag = catalog.get(tag_id)
            label = f'#{tag_id} {tag.size_mm:g} mm' if tag else f'#{tag_id} (not in tags.yaml)'
            sides = self.sides.get(tag_id, [])
            share = 100.0 * len(sides) / self.pictures
            text = f'{label}: {share:.0f}%'
            if sides:
                text += f', {np.median(sides):.0f} px'
            if tag_id in self.distances:
                text += f', {1000 * np.median(self.distances[tag_id]):.0f} mm from the lens'
            out.append(text)
        return ' | '.join(out)


class TagDetector(Node):
    """Finds tags in one camera's pictures."""

    def __init__(self):
        super().__init__('tag_detector')
        camera = self.declare_parameter('camera', 'overhead').value
        transport = self.declare_parameter('transport', '').value
        catalog = self.declare_parameter('catalog', '').value or str(
            pathlib.Path(get_package_share_directory('arm_vision'))
            / 'config' / 'tags.yaml')
        cameras_file = self.declare_parameter('cameras_file', '').value or str(
            pathlib.Path(get_package_share_directory('arm_description'))
            / 'config' / 'cameras' / 'cameras.yaml')
        rate = float(self.declare_parameter('max_rate_hz', 10.0).value)
        self.report_period_s = float(
            self.declare_parameter('report_period_s', 5.0).value)

        objects = self.declare_parameter('objects_dir', '').value or default_objects_dir()
        self.base_catalog = tags.load_catalog(catalog)
        self.catalog = self.base_catalog
        self.objects_dir = pathlib.Path(objects).expanduser()
        self.objects_seen = None
        self.load_objects()
        self.finder = tags.Finder(self.catalog.dictionary)
        transport = transport or camera_transport(cameras_file, camera)
        if transport not in TRANSPORTS:
            raise ValueError(f'transport {transport!r} must be one of {TRANSPORTS}')
        self.min_period_s = 1.0 / rate if rate > 0 else 0.0
        self.last_look = None
        self.info = None
        self.said = set()
        self.tally = Tally()
        self.size = (0, 0)

        ns = f'/cameras/{camera}'
        # Best effort takes from a reliable publisher as well as a best-effort
        # one; depth 1 is what drops a picture rather than queueing it.
        latest = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
        if transport == 'compressed':
            self.create_subscription(CompressedImage, f'{ns}/image_raw/compressed',
                                     self.on_compressed, latest)
        else:
            self.create_subscription(Image, f'{ns}/image_raw', self.on_image, latest)
        self.create_subscription(CameraInfo, f'{ns}/camera_info', self.on_info, latest)
        self.pub = self.create_publisher(TagDetections, f'{ns}/tags', 10)
        self.image_pub = self.create_publisher(Image, f'{ns}/tags/image', 1)
        if self.report_period_s > 0:
            self.create_timer(self.report_period_s, self.report)
        self.get_logger().info(
            f'looking for {self.catalog.dictionary} tags on {ns} ({transport}), '
            f'at most {rate:g} pictures/s; {len(self.catalog.tags)} tags in {catalog}')

    # --- input ----------------------------------------------------------------

    def on_info(self, msg):
        first = self.info is None
        self.info = msg
        if first:
            if tags.calibrated(msg.k):
                self.get_logger().info(
                    f'camera_info is calibrated (fx {msg.k[0]:.0f}, {msg.width}x'
                    f'{msg.height}, {msg.distortion_model or "no distortion"}): '
                    'tags will be located')
            else:
                self.get_logger().info(
                    'camera_info has no calibration (K is zero): tags will be '
                    'numbered and outlined, not located')

    def due(self):
        """Say whether it is time to look at another picture, and note it."""
        now = time.monotonic()
        if self.last_look is not None and now - self.last_look < self.min_period_s:
            return False
        self.last_look = now
        return True

    def on_image(self, msg):
        if not self.due():
            return
        try:
            gray = image_to_gray(msg.encoding, msg.height, msg.width, msg.step, msg.data)
        except ValueError as e:
            self.once('encoding', str(e))
            return
        self.process(gray, msg.header)

    def on_compressed(self, msg):
        if not self.due():
            return
        gray = compressed_to_gray(msg.data)
        if gray is None:
            self.once('decode', f'cannot decode a {msg.format!r} picture')
            return
        self.process(gray, msg.header)

    # --- the work -------------------------------------------------------------

    def pose_inputs(self, gray):
        """Return (K, D) to locate tags with, or None, saying why once."""
        info = self.info
        if info is None or not tags.calibrated(info.k):
            return None
        h, w = gray.shape
        if (info.width, info.height) != (w, h):
            self.once('size', f'camera_info is for {info.width}x{info.height} but the '
                              f'pictures are {w}x{h}: tags will not be located')
            return None
        if info.distortion_model not in DISTORTION_MODELS:
            self.once('model', f'cannot use {info.distortion_model!r} distortion: '
                               'tags will not be located')
            return None
        return list(info.k), list(info.d)

    def process(self, gray, header):
        start = time.perf_counter()
        seen = self.finder.find(gray)
        calibration = self.pose_inputs(gray)
        out = TagDetections()
        out.header = header
        out.height, out.width = gray.shape
        distances = {}
        for s in seen:
            d = TagDetection()
            d.id = s.id
            d.corners_x = [float(v) for v in s.corners[:, 0]]
            d.corners_y = [float(v) for v in s.corners[:, 1]]
            d.side_px = s.side_px
            tag = self.catalog.get(s.id)
            d.size_m = tag.size_m if tag else 0.0
            if calibration and tag:
                placed = tags.locate(s.corners, tag.size_m, *calibration)
                if placed:
                    d.has_pose = True
                    p, q = placed.position, placed.orientation
                    d.pose.position.x, d.pose.position.y, d.pose.position.z = p
                    (d.pose.orientation.x, d.pose.orientation.y,
                     d.pose.orientation.z, d.pose.orientation.w) = q
                    d.reproj_px = placed.reproj_px
                    d.ambiguity = placed.ambiguity
                    distances[s.id] = float(np.linalg.norm(p))
            out.tags.append(d)
        ms = (time.perf_counter() - start) * 1000.0
        out.detect_ms = ms
        self.pub.publish(out)
        self.size = (out.width, out.height)
        self.tally.add(seen, ms, distances)
        if self.image_pub.get_subscription_count() > 0:
            self.image_pub.publish(self.drawn(gray, seen, header))

    def drawn(self, gray, seen, header):
        rgb = tags.annotate(gray, seen, self.catalog)
        img = Image()
        img.header = header
        img.height, img.width = rgb.shape[:2]
        img.encoding = 'rgb8'
        img.step = img.width * 3
        img.data = rgb.tobytes()
        return img

    def load_objects(self):
        """Add the teachers' objects to the catalog, if their files changed."""
        files = tags.object_files(self.objects_dir)
        try:
            stamp = tuple((str(f), f.stat().st_mtime_ns) for f in files)
        except OSError:
            stamp = None
        if stamp == self.objects_seen:
            return
        self.objects_seen = stamp
        self.catalog, problems = tags.with_objects(self.base_catalog, self.objects_dir)
        added = len(self.catalog.tags) - len(self.base_catalog.tags)
        self.get_logger().info(f"{added} teachers' objects from {self.objects_dir}")
        for problem in problems:
            self.get_logger().warning(problem)

    def report(self):
        """Log the period's tally; a stretch with no pictures, once."""
        self.load_objects()
        if self.tally.pictures:
            self.said.discard('no pictures')
            self.get_logger().info(
                self.tally.line(self.catalog, self.size, self.report_period_s))
        elif 'no pictures' not in self.said:
            self.said.add('no pictures')
            self.get_logger().info(
                f'no pictures for {self.report_period_s:g} s - is the camera publishing?')
        self.tally.reset()

    def once(self, key, text):
        if key not in self.said:
            self.said.add(key)
            self.get_logger().warning(text)


def default_objects_dir():
    """Where the station keeps teachers' objects (arm_station/objects/store.py)."""
    data = os.environ.get('ARM_STATION_DATA')
    root = pathlib.Path(data) if data else pathlib.Path.home() / '.local' / 'share' / 'arm_station'
    return str(root / 'objects')


def main(args=None):
    """Spin until SIGINT or SIGTERM."""
    # A signal only asks the loop to stop. Under rclpy's own handlers it shut
    # the context down while a picture was being processed, and that
    # picture's publish() raised "publisher's context is invalid": a
    # traceback and exit 1 at every stop, SIGINT included (2026-10-29), and
    # the station stops its detectors with SIGTERM at every close (D-052).
    # panel_driver's fix, 9115497, the same way.
    rclpy.init(args=args if args is not None else sys.argv,
               signal_handler_options=SignalHandlerOptions.NO)
    stopping = []
    signal.signal(signal.SIGINT, lambda signum, frame: stopping.append(signum))
    signal.signal(signal.SIGTERM, lambda signum, frame: stopping.append(signum))
    node = TagDetector()
    try:
        while not stopping and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.2)
    except ExternalShutdownException:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
