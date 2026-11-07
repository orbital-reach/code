#!/usr/bin/env python3
"""
Drive a Slamtec RPLIDAR C1 and publish what it sees as sensor_msgs/LaserScan.

WHY OUR OWN DRIVER. The apt one, ros-jazzy-rplidar-ros 2.1.0, is built on
Slamtec's SDK 1.12.0, which predates the C1. Against this C1 on 2026-10-12 it
read the serial number and health, then could not start a scan in either mode
it tried (docs/lidar.md has the errors). The C1 does answer the plain legacy
SCAN request, so that is all this asks of it. The user's call, 2026-10-12:
Python first, and Slamtec's C++ sllidar_ros2 only if this proves too slow.

SELF-CONTAINED ON PURPOSE: stdlib, rclpy and sensor_msgs, nothing from the rest
of arm_hardware. So it can be piped to the camera Pi over SSH before a change
is pushed, the way scripts/jetson_relay.py reaches the arm, writing no file:

    ssh pi 'source /opt/ros/jazzy/setup.bash; python3 - --ros-args -r __ns:=/lidar' < rplidar_c1.py

THE PROTOCOL, as much of it as is used. A request is 0xA5 and a command byte.
A reply starts with a 7-byte descriptor: A5 5A, a 30-bit length with a 2-bit
mode on top, then a type byte. SCAN's reply never ends - 5-byte samples until
STOP:

    byte 0    bit 0 S (first sample of a revolution), bit 1 not-S,
              bits 2-7 quality
    byte 1    bit 0 always 1 (the check bit), bits 1-7 angle_q6 bits 0-6
    byte 2    angle_q6 bits 7-14           angle in degrees = angle_q6 / 64
    byte 3-4  distance_q2, little-endian   distance in mm   = distance_q2 / 4

S equal to not-S, or a clear check bit, means the stream is out of step, and
the parser slides one byte at a time until it is back. It needed to 0 times in
4620 samples on 2026-10-12.

ANGLES. Slamtec measures clockwise seen from above; ROS (REP 103) measures
counter-clockwise. A sample at lidar angle a is published at -a. Checked on
this C1, 2026-10-12: an object in front of the arrow on its lid (the side away
from the cord) reads at 0, and one moved to its left reads at +90. So the
arrow is +x and left is +y, as REP 103 wants (docs/lidar.md section 5).

ONE BEAM PER DEGREE. LaserScan needs evenly spaced beams and the lidar's
samples are not (about 444 a revolution on 2026-10-12, not evenly spread).
Each sample goes to the nearest of bins_per_rev bins, and a bin keeps the
sample nearest its centre. At 360 a bin is 17 mm wide at 1 m, inside the
C1's listed +-30 mm accuracy, so the binning costs nothing that could be seen.
An empty bin is inf, which is LaserScan's "no return".

THE STAMP is when the revolution's first sample was READ, not when it was
measured, and the serial and USB delay between the two is not measured. Beams
carry no time of their own (time_increment is 0): the lidar turns clockwise
while the beams are stored counter-clockwise, and a guessed per-beam time is
worse than none. Neither matters to a lidar that holds still while it scans,
which is the plan for the arm-mounted one. Scanning while moving would need
both.
"""
import collections
import math
import os
import select
import sys
import termios
import threading
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from sensor_msgs.msg import LaserScan

SYNC = 0xA5
CMD_STOP = 0x25
CMD_RESET = 0x40
CMD_SCAN = 0x20
CMD_GET_INFO = 0x50
CMD_GET_HEALTH = 0x52

DESCRIPTOR_LEN = 7
SAMPLE_LEN = 5
SCAN_REPLY_TYPE = 0x81
INFO_LEN = 20
HEALTH_LEN = 3

HEALTH_NAMES = {0: 'GOOD', 1: 'WARNING', 2: 'ERROR'}
HEALTH_ERROR = 2

# As listed by every retailer selling the C1; Slamtec's own sheet was not
# found. Range is 0.05-12 m on a white target, 0.05-6 m on black.
BAUD = 460800
RANGE_MIN_M = 0.05
RANGE_MAX_M = 12.0

# No finished revolution for this long and the session is restarted. A
# revolution took 0.1004 s (median) on 2026-10-12, so this is ~20 missed.
STALL_S = 2.0
# The first revolution gets longer, because SCAN starts the motor from rest.
# Measured 2026-10-12, three starts: the first sample came 2.04-2.17 s after
# SCAN and the first revolution finished ~0.1 s after that. Counting
# STALL_S from SCAN instead gave up at 2.0 s every time, and the STOP on
# the way out spun the motor down, so it never got a scan at all.
SPINUP_S = 5.0
# Between sessions, and after a RESET. ESTIMATED, not measured: long enough
# for a USB re-plug to settle, short enough that nobody waits on it.
RETRY_S = 1.0

Revolution = collections.namedtuple('Revolution', 'stamp samples')


class LidarError(OSError):
    """The lidar answered wrongly, or not at all. The session is retried."""


def decode_sample(b):
    """Return (start, quality, angle_deg, distance_mm), or None if out of step."""
    b0, b1 = b[0], b[1]
    start = b0 & 1
    if start == (b0 >> 1) & 1 or not b1 & 1:
        return None
    angle_deg = ((b1 >> 1) | (b[2] << 7)) / 64.0
    distance_mm = (b[3] | (b[4] << 8)) / 4.0
    return bool(start), b0 >> 2, angle_deg, distance_mm


def parse_descriptor(d):
    """Return (length, mode, type) from a 7-byte reply descriptor."""
    if len(d) < DESCRIPTOR_LEN or d[0] != SYNC or d[1] != 0x5A:
        raise LidarError('not a reply descriptor: %s' % bytes(d[:7]).hex(' '))
    word = int.from_bytes(d[2:6], 'little')
    return word & 0x3FFFFFFF, word >> 30, d[6]


class ScanParser:
    """Cut SCAN's endless reply into revolutions."""

    def __init__(self):
        """Start out of any revolution, with nothing buffered."""
        self.buf = bytearray()
        self.samples = []
        self.stamp = None
        self.resync_bytes = 0

    def feed(self, data, now):
        """
        Add bytes read at `now`; return every revolution they finished.

        Samples before the first start flag belong to a revolution that was
        already under way when we began listening, so they are dropped.
        """
        self.buf += data
        done = []
        i = 0
        end = len(self.buf) - SAMPLE_LEN
        while i <= end:
            sample = decode_sample(self.buf[i:i + SAMPLE_LEN])
            if sample is None:
                self.resync_bytes += 1
                i += 1
                continue
            start, quality, angle_deg, distance_mm = sample
            if start:
                if self.samples:
                    done.append(Revolution(self.stamp, self.samples))
                self.samples = []
                self.stamp = now
            if self.stamp is not None:
                self.samples.append((angle_deg, distance_mm, quality))
            i += SAMPLE_LEN
        del self.buf[:i]
        return done


def bin_revolution(samples, bins):
    """
    Return ROS-ordered (ranges_m, intensities), beam i at -pi + i*2pi/bins.

    A sample with no return (distance 0) never takes a bin, so it cannot hide a
    real return beside it; a bin nothing landed in stays inf.
    """
    step = 2.0 * math.pi / bins
    ranges = [math.inf] * bins
    intensities = [0.0] * bins
    off_centre = [math.inf] * bins
    for angle_deg, distance_mm, quality in samples:
        if distance_mm <= 0.0:
            continue
        ros_angle = -math.radians(angle_deg)
        x = (ros_angle + math.pi) / step
        nearest = round(x)
        i = nearest % bins
        miss = abs(x - nearest)
        if miss < off_centre[i]:
            off_centre[i] = miss
            ranges[i] = distance_mm / 1000.0
            intensities[i] = float(quality)
    return ranges, intensities


class Lidar:
    """The serial port, and the request/reply half of the protocol."""

    def __init__(self, path, baud=BAUD):
        """Open `path` raw at `baud`. Raises OSError if it is not there."""
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            speed = getattr(termios, 'B%d' % baud)
            attrs = termios.tcgetattr(self.fd)
            attrs[0] = attrs[1] = attrs[3] = 0
            attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
            attrs[4] = attrs[5] = speed
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        except Exception:
            os.close(self.fd)
            raise

    def close(self):
        """Close the port. Safe to call twice."""
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def send(self, cmd):
        """Send one request."""
        os.write(self.fd, bytes([SYNC, cmd]))

    def read(self, timeout):
        """Return what arrives within `timeout` s; b'' if nothing did."""
        ready, _, _ = select.select([self.fd], [], [], timeout)
        if not ready:
            return b''
        try:
            data = os.read(self.fd, 4096)
        except BlockingIOError:
            return b''
        if not data:
            # Readable but empty is a hangup: the device went away.
            raise LidarError('serial port hung up')
        return data

    def stop(self):
        """
        Stop any scan, and throw away whatever it had already sent.

        The protocol asks for at least 1 ms after STOP before the next
        request; the drain gives it 50.
        """
        self.send(CMD_STOP)
        end = time.monotonic() + 0.05
        while time.monotonic() < end:
            self.read(max(0.0, end - time.monotonic()))
        termios.tcflush(self.fd, termios.TCIFLUSH)

    def _reply(self, timeout):
        """Read up to a descriptor; return (descriptor, bytes after it)."""
        got = bytearray()
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            got += self.read(max(0.0, end - time.monotonic()))
            at = got.find(b'\xa5\x5a')
            if at >= 0 and len(got) >= at + DESCRIPTOR_LEN:
                return (got[at:at + DESCRIPTOR_LEN],
                        got[at + DESCRIPTOR_LEN:])
        raise LidarError('no reply within %.1f s' % timeout)

    def request(self, cmd, timeout=1.0):
        """Send a single-reply request; return its payload."""
        termios.tcflush(self.fd, termios.TCIFLUSH)
        self.send(cmd)
        descriptor, rest = self._reply(timeout)
        length, _, _ = parse_descriptor(descriptor)
        end = time.monotonic() + timeout
        while len(rest) < length and time.monotonic() < end:
            rest += self.read(max(0.0, end - time.monotonic()))
        if len(rest) < length:
            raise LidarError('reply to 0x%02x cut short: %d of %d bytes'
                             % (cmd, len(rest), length))
        return bytes(rest[:length])

    def start_scan(self, timeout=2.0):
        """Send SCAN; return the sample bytes that came in with its reply."""
        termios.tcflush(self.fd, termios.TCIFLUSH)
        self.send(CMD_SCAN)
        descriptor, rest = self._reply(timeout)
        length, _, kind = parse_descriptor(descriptor)
        if kind != SCAN_REPLY_TYPE or length != SAMPLE_LEN:
            raise LidarError('SCAN answered with type 0x%02x, length %d'
                             % (kind, length))
        return bytes(rest)


def describe_info(info):
    """GET_INFO's payload as one line for the log."""
    return ('model 0x%02x, firmware %d.%02d, hardware %d, serial %s'
            % (info[0], info[2], info[1], info[3], info[4:20].hex().upper()))


def run_session(path, stopping, publish, log, now, stall_s=STALL_S,
                spinup_s=SPINUP_S):
    """
    One connection: check the lidar, scan, and stream until told to stop.

    Returns when `stopping` is set. Raises LidarError (an OSError, as are a
    missing or unplugged port) when anything goes wrong, so the caller retries
    with a fresh port. Whatever happens, a lidar that was opened is sent STOP
    on the way out, so it is never left spinning by a dead session.
    """
    lidar = Lidar(path)
    try:
        lidar.stop()
        health = lidar.request(CMD_GET_HEALTH)
        status, code = health[0], int.from_bytes(health[1:3], 'little')
        if status == HEALTH_ERROR:
            lidar.send(CMD_RESET)
            raise LidarError('lidar health ERROR (code %d): sent RESET' % code)
        info = lidar.request(CMD_GET_INFO)
        log('info', 'lidar on %s: %s, health %s'
            % (path, describe_info(info), HEALTH_NAMES.get(status, status)))
        parser = ScanParser()
        first = lidar.start_scan()
        revolutions = parser.feed(first, now())
        last_good = time.monotonic()
        limit, waiting_for = spinup_s, 'first revolution'
        resyncs_logged = 0
        while not stopping.is_set():
            for rev in revolutions:
                publish(rev)
                last_good = time.monotonic()
                limit, waiting_for = stall_s, 'revolution'
            if time.monotonic() - last_good > limit:
                raise LidarError('no %s within %.1f s'
                                 % (waiting_for, limit))
            if parser.resync_bytes > resyncs_logged:
                log('warn', 'stream out of step: %d bytes skipped so far'
                    % parser.resync_bytes)
                resyncs_logged = parser.resync_bytes
            revolutions = parser.feed(lidar.read(0.2), now())
    finally:
        try:
            lidar.stop()
        except OSError:
            pass
        lidar.close()


class RplidarC1(Node):
    """Publishes `scan` from one C1 until shut down."""

    def __init__(self, **kwargs):
        """
        Read parameters, then start the serial thread.

        `kwargs` go to Node: with the lidar on the arm's Jetson, lidar_remote
        runs this in its own process, with the namespace and serial_port
        given there (docs/lidar.md s18).
        """
        super().__init__('rplidar_c1', **kwargs)
        self.port = self.declare_parameter(
            'serial_port', '/dev/ttyUSB0').value
        self.frame_id = self.declare_parameter(
            'frame_id', 'lidar_link').value
        self.bins = int(self.declare_parameter('bins_per_rev', 360).value)
        # RELIABLE, depth 5 (rclpy's default for an int depth), not the
        # sensor-data profile: a reliable publisher matches best-effort and
        # reliable subscribers alike, and RViz's LaserScan display asks for
        # reliable. A ~3 KB message ten times a second costs nothing.
        self.pub = self.create_publisher(LaserScan, 'scan', 5)
        self.stopping = threading.Event()
        self.last_stamp = None
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def log(self, level, text):
        """Route run_session's log lines to the node's logger."""
        logger = self.get_logger()
        if level == 'info':
            logger.info(text)
        else:
            logger.warning(text, throttle_duration_sec=10.0)

    def publish(self, rev):
        """Publish one revolution as a LaserScan."""
        ranges, intensities = bin_revolution(rev.samples, self.bins)
        msg = LaserScan()
        msg.header.stamp = rev.stamp.to_msg()
        msg.header.frame_id = self.frame_id
        msg.angle_increment = 2.0 * math.pi / self.bins
        msg.angle_min = -math.pi
        msg.angle_max = -math.pi + (self.bins - 1) * msg.angle_increment
        msg.time_increment = 0.0
        if self.last_stamp is not None:
            msg.scan_time = (rev.stamp - self.last_stamp).nanoseconds * 1e-9
        self.last_stamp = rev.stamp
        msg.range_min = RANGE_MIN_M
        msg.range_max = RANGE_MAX_M
        msg.ranges = ranges
        msg.intensities = intensities
        if self.stopping.is_set():
            return
        try:
            self.pub.publish(msg)
        except Exception:
            # Shutdown can invalidate the context between the check above
            # and the publish. Anything else is a real fault.
            if rclpy.ok():
                raise

    def serve(self):
        """Run sessions until shut down, retrying after every failure."""
        while not self.stopping.is_set():
            try:
                run_session(self.port, self.stopping, self.publish, self.log,
                            self.get_clock().now)
            except OSError as e:
                self.get_logger().error(
                    'lidar on %s: %s; retrying in %.0f s'
                    % (self.port, e, RETRY_S), throttle_duration_sec=30.0)
                self.last_stamp = None
                self.stopping.wait(RETRY_S)

    def shut(self):
        """Stop the serial thread, which sends the lidar STOP on its way out."""
        self.stopping.set()
        self.thread.join(timeout=2.0)


def main(args=None):
    """Spin until Ctrl-C or SIGTERM, then stop the lidar before exiting."""
    rclpy.init(args=args if args is not None else sys.argv)
    node = RplidarC1()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.shut()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
