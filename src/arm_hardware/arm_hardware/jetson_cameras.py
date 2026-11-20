"""
The cameras on the arm's Jetson, published as the station's own (D-071).

WHY THEY ARE THERE: the camera Pi has one USB 2.0 connection, and each mode
of each camera reserves a fixed share of it whatever it sends. The four
corner cameras at 1024x576 fill the Pi's; the overhead camera reserves the
most in every mode it has, so it and the wrist camera are plugged into the
hub on the arm's Jetson, which has a USB 2.0 connection of its own
(docs/camera-pipeline.md s7, "What fits").

WHY THIS RUNS ON THE STATION HOST: no ROS runs on the Jetson, which is the
arm's appliance computer with nothing of ours installed on it. This node
reaches it over ssh, as flashlight_driver and lidar_remote do, and runs one
gst-launch-1.0 per camera there. That opens the camera by its port path,
asks it for MJPEG at the camera's own size, and writes the frames to ssh's
stdout. It writes no file: GST_REGISTRY_UPDATE=no keeps GStreamer from
rescanning its plugins into the registry it finds (that file's date did not
change through the trial, 2026-11-16). Nothing is decoded there or here.

WHAT IS PUBLISHED: each camera's contract topics (docs/station-contracts.md
s5), /cameras/<id>/image_raw/compressed and /cameras/<id>/camera_info,
frame <id>_optical_frame, stamped with this machine's clock as each frame
arrives. camera_info carries the camera's calibration when
config/cameras/calibration has one at its size, as cameras.launch.py gives
gscam on the Pi; otherwise K is zeros. Downstream cannot tell these cameras
from the Pi's.

At most max_publish_hz frames of each camera a second are published (15.0;
0 publishes every frame). The gst caps still ask the camera for its full
rate - which modes offer less was not checked - and the frames over the cap
are dropped here, before DDS: the station draws at most 15 a second of one
camera (arm_station's ros/bridge.py, CAMERA_DRAW_HZ, with the 2026-11-16
measurement of what decoding every frame cost it) and its tag detectors
look at 4 (run_station.sh), so the frames over the cap would cross DDS only
to be dropped there.

WHICH CAMERAS: every cameras.yaml entry with `source: usb` and `host:
jetson`. Each gives its Jetson port path and its own size, which the
registry insists on.

WHILE THE ARM IS OFF the Jetson does not answer. Each camera retries on its
own, waiting longer each time up to retry_max_s, and logs a failure once,
not on every try. A stream that stops sending frames for stall_s is ended
and started again.
"""

import array
import collections
import os
import shlex
import signal
import subprocess
import threading
import time

from ament_index_python.packages import get_package_share_directory
import rclpy
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import CameraInfo, CompressedImage
import yaml

REGISTRY_PACKAGE = 'arm_description'
REGISTRY_RELATIVE = os.path.join('config', 'cameras', 'cameras.yaml')
CALIBRATION_RELATIVE = os.path.join('config', 'cameras', 'calibration')
PORT_PATH_PREFIX = '/dev/v4l/by-path/'
SOURCE_USB = 'usb'
HOST_JETSON = 'jetson'

SOI = b'\xff\xd8\xff'
EOI = b'\xff\xd9'
# jpeg_end's answers besides an index.
INCOMPLETE = -1
CORRUPT = -2
# A frame that has not ended by this size never will: the largest seen,
# the overhead's 1920x1080, is about 210 KB (2026-11-16).
MAX_FRAME_BYTES = 4 * 1024 * 1024


# --- splitting the byte stream into JPEGs ---------------------------------

def jpeg_end(buf, start):
    """
    Return the index just past the JPEG that starts at `start`.

    INCOMPLETE if it has not all arrived, CORRUPT if what follows the start
    is not a marker. Walks the marker segments up to the scan (SOS), so
    bytes inside an APP segment cannot be taken for the end; inside the
    scan, 0xFF is always followed by 0x00 or a restart marker, so the first
    FF D9 there is the end of the image.
    """
    i = start + 2
    n = len(buf)
    while True:
        if i + 2 > n:
            return INCOMPLETE
        if buf[i] != 0xFF:
            return CORRUPT
        marker = buf[i + 1]
        if marker == 0xFF:  # fill byte
            i += 1
            continue
        if marker == 0xD9:  # EOI with no scan
            return i + 2
        if marker == 0xD8 or (marker < 0xC0 and marker != 0x01):
            # A new image, or no marker at all (FF 00 is the scan's escape):
            # reading a length here could swallow the frames after it.
            return CORRUPT
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:  # no length follows
            i += 2
            continue
        if i + 4 > n:
            return INCOMPLETE
        length = (buf[i + 2] << 8) | buf[i + 3]
        if marker == 0xDA:  # SOS: the entropy-coded data follows its header
            scan = i + 2 + length
            end = buf.find(EOI, scan)
            # FF D8 cannot occur in a scan either: one there is the next
            # image, this one cut short, and taking the next one's end would
            # glue the two together.
            if buf.find(b'\xff\xd8', scan, end if end >= 0 else n) >= 0:
                return CORRUPT
            return INCOMPLETE if end < 0 else end + 2
        i += 2 + length


def take_frames(buf):
    """
    Remove every complete JPEG from the front of `buf`, in place.

    Returns (frames, dropped): the frames as bytes, oldest first, and how
    many corrupt or runaway starts were thrown away. Bytes before a frame's
    start are dropped; a frame still arriving stays in `buf`.
    """
    frames = []
    dropped = 0
    while True:
        start = buf.find(SOI)
        if start < 0:
            # Keep two bytes: the start of the next frame may be cut there.
            del buf[:max(0, len(buf) - 2)]
            return frames, dropped
        end = jpeg_end(buf, start)
        if end == INCOMPLETE:
            if len(buf) - start <= MAX_FRAME_BYTES:
                if start:
                    del buf[:start]
                return frames, dropped
            end = CORRUPT
        if end == CORRUPT:
            dropped += 1
            del buf[:start + 2]
            continue
        frames.append(bytes(buf[start:end]))
        del buf[:end]


# --- what to run, and on what ---------------------------------------------

def jetson_cameras(data):
    """
    Return the cameras.yaml entries on the Jetson, and why any was skipped.

    Returns (cameras, problems): cameras as dicts with id, port_path, width
    and height, in the file's order; problems as one line each for an entry
    on the Jetson that cannot be relayed. The registry refuses those
    outright, so reaching one here means the file was edited past it.
    """
    cameras, problems = [], []
    for entry in (data or {}).get('cameras') or ():
        entry = entry or {}
        if entry.get('source') != SOURCE_USB or entry.get('host') != HOST_JETSON:
            continue
        camera_id = str(entry.get('id', ''))
        port_path = str(entry.get('port_path') or '').strip()
        width, height = entry.get('image_width'), entry.get('image_height')
        if not camera_id or not port_path:
            problems.append(f'{camera_id or "<no id>"}: no port_path')
            continue
        if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0
                   for v in (width, height)):
            problems.append(f'{camera_id}: needs its own image_width and image_height')
            continue
        cameras.append({'id': camera_id, 'port_path': port_path,
                        'width': width, 'height': height})
    return cameras, problems


def device_path(port_path):
    """Return the by-path device on the Jetson, as cameras.launch.py makes one on the Pi."""
    return port_path if port_path.startswith('/') else PORT_PATH_PREFIX + port_path


def remote_command(port_path, width, height, framerate):
    """Return the command the Jetson runs for one camera; it writes no file."""
    caps = f'image/jpeg,width={int(width)},height={int(height)},framerate={int(framerate)}/1'
    return ('GST_REGISTRY_UPDATE=no exec gst-launch-1.0 -q '
            f'v4l2src device={shlex.quote(device_path(port_path))} ! {caps} ! fdsink fd=1')


def ssh_argv(user, host, remote, connect_timeout=5):
    """Return the ssh that runs one camera's command on the Jetson."""
    return ['ssh', '-o', 'BatchMode=yes',
            '-o', f'ConnectTimeout={int(connect_timeout)}',
            # A link that dies without closing (the arm's power cut) is
            # noticed in about 6 s rather than never, as flashlight_driver's.
            '-o', 'ServerAliveInterval=2', '-o', 'ServerAliveCountMax=3',
            f'{user}@{host}', remote]


def failure_reason(stderr_text, returncode):
    """Return a short reason a stream ended, from what ssh and GStreamer said."""
    text = stderr_text or ''
    lowered = text.lower()
    if any(s in lowered for s in ('no route to host', 'connection timed out',
                                  'connection refused', 'could not resolve',
                                  'network is unreachable', 'host is down')):
        return 'the Jetson does not answer (is the arm on?)'
    if 'permission denied' in lowered and 'publickey' in lowered:
        return 'the Jetson refused the ssh key'
    if 'cannot identify device' in lowered or 'no such file' in lowered:
        return 'no camera at that port on the Jetson (unplugged, or moved?)'
    if 'busy' in lowered:
        return 'the camera is in use by something else on the Jetson'
    if 'failed to allocate required memory' in lowered:
        return ('the Jetson has no USB bandwidth left for it '
                '(docs/camera-pipeline.md s7, "What fits")')
    if 'not-negotiated' in lowered:
        return 'the camera has no MJPEG mode at that size'
    last = text.strip().splitlines()[-1] if text.strip() else ''
    return f'ended (exit {returncode}){": " + last[:200] if last else ""}'


def camera_info_for(camera_id, width, height, calibration_dir):
    """
    Return the CameraInfo for one camera at its size.

    With its calibration from `<id>_<width>x<height>.yaml` when there is
    one, as cameras.launch.py picks for the Pi's cameras; a calibration
    holds only at the size it was made at, so another size gets none.
    Returns (info, note), the note saying which.
    """
    info = CameraInfo()
    info.width, info.height = int(width), int(height)
    info.header.frame_id = f'{camera_id}_optical_frame'
    name = f'{camera_id}_{width}x{height}.yaml'
    path = os.path.join(calibration_dir, name)
    if not os.path.isfile(path):
        return info, f'no calibration at {width}x{height} (K is zeros)'
    with open(path, encoding='utf-8') as handle:
        calib = yaml.safe_load(handle) or {}
    size = (calib.get('image_width'), calib.get('image_height'))
    if size != (width, height):
        return info, f'{name} says {size[0]}x{size[1]}, not used'
    info.k = [float(x) for x in calib['camera_matrix']['data']]
    info.d = [float(x) for x in calib['distortion_coefficients']['data']]
    info.r = [float(x) for x in calib['rectification_matrix']['data']]
    info.p = [float(x) for x in calib['projection_matrix']['data']]
    info.distortion_model = str(calib.get('distortion_model', 'plumb_bob'))
    return info, f'calibration {name}'


# --- one camera's stream --------------------------------------------------

class Stream:
    """
    One camera's command, run again whenever it ends, on its own thread.

    on_frame(jpeg_bytes) is called for each frame; say(text) for each change
    of what is happening, never twice in a row with the same text.
    """

    def __init__(self, camera_id, argv, on_frame, say, retry_s=5.0, retry_max_s=30.0):
        self.camera_id = camera_id
        self.argv = list(argv)
        self.on_frame = on_frame
        self.say = say
        self.retry_s = retry_s
        self.retry_max_s = retry_max_s
        self.frames = 0
        self.dropped = 0
        self.started_at = None
        self.last_frame_at = None
        self.proc = None
        self._last_said = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True,
                                       name=f'jetson_camera_{camera_id}')

    def start(self):
        self.thread.start()

    def _tell(self, text):
        if text != self._last_said:
            self._last_said = text
            self.say(text)

    def _run(self):
        wait = self.retry_s
        while not self._stop.is_set():
            got = self._once()
            if self._stop.is_set():
                break
            wait = self.retry_s if got else min(wait * 2, self.retry_max_s)
            self._stop.wait(wait)

    def _once(self):
        """Run the command until it ends; say whether any frame came."""
        try:
            proc = subprocess.Popen(self.argv, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e:
            self._tell(f'cannot start ssh: {e}')
            return False
        with self._lock:
            self.proc = proc
            self.started_at = time.monotonic()
            self.last_frame_at = None
        errors = collections.deque(maxlen=20)
        # Drained as it comes, so ssh never blocks on a full stderr pipe.
        drain = threading.Thread(target=lambda: errors.extend(
            line.decode('utf-8', 'replace') for line in proc.stderr), daemon=True)
        drain.start()
        buf = bytearray()
        got = False
        while not self._stop.is_set():
            chunk = proc.stdout.read1(1 << 16)
            if not chunk:
                break
            buf += chunk
            frames, dropped = take_frames(buf)
            self.dropped += dropped
            for frame in frames:
                if not got:
                    got = True
                    self._tell('streaming')
                self.last_frame_at = time.monotonic()
                self.frames += 1
                self.on_frame(frame)
        self.end_process()
        drain.join(timeout=2.0)
        if not self._stop.is_set():
            self._tell(failure_reason(''.join(errors), proc.returncode))
        return got

    def end_process(self):
        """End the running command, if any; the thread then starts it again."""
        with self._lock:
            proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    def stalled(self, now, stall_s):
        """Say whether a running command has gone stall_s without a frame."""
        with self._lock:
            proc, started = self.proc, self.started_at
        if proc is None or proc.poll() is not None or started is None:
            return False
        last = self.last_frame_at if self.last_frame_at is not None else started
        return now - last > stall_s

    def request_stop(self):
        """End the command and let the thread finish; join() waits for it."""
        self._stop.set()
        self.end_process()

    def join(self, timeout=10.0):
        self.thread.join(timeout=timeout)


# --- the node ---------------------------------------------------------------

class PublishGate:
    """
    Passes at most max_hz frames a second; 0 or less passes every frame.

    One gate per camera. Why: the module docstring, "At most
    max_publish_hz". `passed` counts the frames let through, for _report.
    """

    def __init__(self, max_hz, monotonic=time.monotonic):
        """Cap at max_hz a second, read on the `monotonic` clock."""
        self.min_period_s = 1.0 / max_hz if max_hz > 0 else 0.0
        self._monotonic = monotonic
        self._due = None
        self.passed = 0

    def allow(self):
        """
        Say whether this frame is published, and count it when it is.

        A schedule, not a gap since the last frame let through: measured
        2026-11-20, the gap rule published the wrist's 18.2 fps at 9.1 and
        the overhead's 29.8 at 11.4. On schedule, the next frame is due one
        period after this one was; a whole period behind, from now.
        """
        if self.min_period_s > 0.0:
            now = self._monotonic()
            due, period = self._due, self.min_period_s
            if due is not None and now < due:
                return False
            if due is None or now - due >= period:
                self._due = now + period
            else:
                self._due = due + period
        self.passed += 1
        return True


class JetsonCameras(Node):
    """Relays every camera cameras.yaml puts on the Jetson."""

    def __init__(self):
        super().__init__('jetson_cameras')
        share = get_package_share_directory(REGISTRY_PACKAGE)
        cameras_file = self.declare_parameter('cameras_file', '').value or \
            os.path.join(share, REGISTRY_RELATIVE)
        calibration_dir = self.declare_parameter('calibration_dir', '').value or \
            os.path.join(share, CALIBRATION_RELATIVE)
        self.host = self.declare_parameter('host', os.environ.get('MYCOBOT_HOST', '')).value
        self.user = self.declare_parameter('user', 'er').value
        framerate = int(self.declare_parameter('framerate', 30).value)
        self.max_publish_hz = float(
            self.declare_parameter('max_publish_hz', 15.0).value)
        connect_timeout = int(self.declare_parameter('connect_timeout_s', 5).value)
        retry_s = float(self.declare_parameter('retry_s', 5.0).value)
        retry_max_s = float(self.declare_parameter('retry_max_s', 30.0).value)
        self.stall_s = float(self.declare_parameter('stall_s', 10.0).value)
        self.report_period_s = float(self.declare_parameter('report_period_s', 30.0).value)

        with open(cameras_file, encoding='utf-8') as handle:
            cameras, problems = jetson_cameras(yaml.safe_load(handle))
        for problem in problems:
            self.get_logger().error(f'skipping {problem}')
        self.streams = []
        if not cameras:
            self.get_logger().info(f'no camera on the Jetson in {cameras_file}')
            return
        if not self.host:
            self.get_logger().error('no host: set MYCOBOT_HOST (ros.env) or the host parameter')
            return

        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                         history=HistoryPolicy.KEEP_LAST)
        self.counted = {}
        self.gates = {}
        self.published_counted = {}
        for camera in cameras:
            camera_id = camera['id']
            info, note = camera_info_for(camera_id, camera['width'], camera['height'],
                                         calibration_dir)
            image_pub = self.create_publisher(
                CompressedImage, f'/cameras/{camera_id}/image_raw/compressed', qos)
            info_pub = self.create_publisher(CameraInfo, f'/cameras/{camera_id}/camera_info', qos)
            remote = remote_command(camera['port_path'], camera['width'], camera['height'],
                                    framerate)
            stream = Stream(
                camera_id, ssh_argv(self.user, self.host, remote, connect_timeout),
                on_frame=self._publisher(camera_id, info, image_pub, info_pub),
                say=lambda text, cid=camera_id: self.get_logger().info(f'{cid}: {text}'),
                retry_s=retry_s, retry_max_s=retry_max_s)
            self.streams.append(stream)
            self.counted[camera_id] = 0
            self.get_logger().info(
                f'{camera_id}: {camera["width"]}x{camera["height"]} from '
                f'{self.user}@{self.host}:{device_path(camera["port_path"])}; {note}')
        for stream in self.streams:
            stream.start()
        self.create_timer(1.0, self._check_stalls)
        if self.report_period_s > 0:
            self.create_timer(self.report_period_s, self._report)

    def _publisher(self, camera_id, info, image_pub, info_pub):
        gate = PublishGate(self.max_publish_hz)
        self.gates[camera_id] = gate
        self.published_counted[camera_id] = 0

        def publish(jpeg):
            if not gate.allow():
                return
            stamp = self.get_clock().now().to_msg()
            msg = CompressedImage()
            msg.header.stamp = stamp
            msg.header.frame_id = info.header.frame_id
            msg.format = 'jpeg'
            # array('B') is the field's own type and is taken as it is; bytes
            # would be checked one value at a time, 200 KB a frame.
            msg.data = array.array('B', jpeg)
            image_pub.publish(msg)
            info.header.stamp = stamp
            info_pub.publish(info)
        return publish

    def _check_stalls(self):
        now = time.monotonic()
        for stream in self.streams:
            if stream.stalled(now, self.stall_s):
                self.get_logger().warning(
                    f'{stream.camera_id}: no frame for {self.stall_s:g} s; starting it again')
                stream.end_process()

    def _report(self):
        parts = []
        for stream in self.streams:
            fresh = stream.frames - self.counted[stream.camera_id]
            self.counted[stream.camera_id] = stream.frames
            gate = self.gates[stream.camera_id]
            sent = gate.passed - self.published_counted[stream.camera_id]
            self.published_counted[stream.camera_id] = gate.passed
            parts.append(
                f'{stream.camera_id} '
                f'{fresh / self.report_period_s:.1f} fps read, '
                f'{sent / self.report_period_s:.1f} published'
                + (f' ({stream.dropped} dropped)' if stream.dropped else ''))
        self.get_logger().info(', '.join(parts))

    def close(self):
        for stream in self.streams:
            stream.request_stop()
        for stream in self.streams:
            stream.join()


def main(args=None):
    # rclpy's own handlers would shut the context down under a publishing
    # thread (mycobot-teleop-investigation.md, c667965): stop on a flag.
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)
    stopping = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stopping.set())
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    node = JetsonCameras()
    try:
        while not stopping.is_set() and node.streams:
            rclpy.spin_once(node, timeout_sec=0.2)
    finally:
        node.close()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
