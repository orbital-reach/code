#!/usr/bin/env python3
"""
Build the lidar's point cloud: every scan taken while the arm held still.

The lidar measures one flat slice. Riding on the arm, each slice is taken
from wherever the arm has put it, and placing every slice in base_link builds
up a 3D picture of the enclosure. /lidar/cloud carries what has been built,
/lidar/live the slice it sees right now, and /lidar/cloud/clear starts over.
The ARM VIEW shows both (station_arm.rviz); the user chose that over a
separate camera tile for now (2026-10-12, D-029).

ONLY WHILE THE ARM HOLDS STILL. A scan is placed with the arm's pose, from
TF, and the two must agree. The lidar stamps its scans with the camera Pi's
clock and TF runs on the station's, and nobody has measured how far apart
those are. So this never reads the scan's stamp at all: a scan counts only if
the arm has not moved for still_s before it ARRIVED, and it is placed with the
LATEST pose. A revolution takes 0.1 s and the trip from the Pi is short, so
0.5 s covers both. Moving the arm, then pausing, is how the cloud grows.

ONE POINT PER VOXEL (voxel_m, 1 cm). Holding still re-measures the same
surfaces ten times a second, and keeping every return would grow the cloud
without adding to the picture. The C1's listed accuracy is +-30 mm, so 1 cm
loses nothing that could be seen. At max_points it stops growing and says so.

ONLY WITH A FRESH POSE. TF keeps the last pose it heard for as long as nothing
replaces it, so with the arm stack stopped the latest pose is a stale one,
and on 2026-10-12 scans kept landing at it for minutes after the station
closed. Once /joint_states has been seen, a scan is used only while the
newest is under fresh_s old; otherwise it is neither kept nor shown.

STILL SCANS ONLY, WHATEVER THE SCANNING MODE (D-054). The station's three
ways of scanning (Manual, Semi-auto, Automatic) differ in who stops the arm,
never in what is kept: the operator saw that the lidar reads well only
stopped ("you need to move slightly, and then stop"). So the station no
longer says anything here; D-031's Step & scan box, which turned this rule
off when it was unticked, is gone. `still_only` false keeps every scan with
a fresh pose, moving or not, for a script that knows better; the fresh-pose
rule holds either way.

RECORDING OR PAUSED (D-059). /lidar/cloud/record (Bool, from lidar_teleop:
the station's CLOSE and OPEN with the lidar fitted) records or pauses, and
/lidar/cloud/recording (latched) says which. Paused, nothing is added and
the cloud is kept; the live slice and the beams go on. It STARTS PAUSED
(`recording` false), on the screen arm and the real arm alike, so nothing
is kept until Record scan, or SCAN THE ROOM, asks. It started recording
until 2026-11-05, when the user saw "a wierd point cloud" on first fitting
the lidar. The likely cause, worked out from the code and the start-up's
logs and not measured: the twin's arm appears straight up and swings to
the screen arm's pose while the screen arm sits still, and every scan of
the swing was kept at the screen arm's pose (docs/lidar.md s12).

ONLY THE LAST SWEEPS, IF ASKED (D-078). The user: "an option that when on
causes the lidar to "forget" scans as it records them, so you only see the
most recent X sweeps". /station/lidar/keep_sweeps (Int32, latched, from the
station's SCAN OPTIONS) says how many: 0 keeps everything, as before, and
n keeps only what the last n sweeps kept saw. A sweep is one scan, one turn
of the lidar, counted only when it is kept (recording, still, a fresh pose),
so a pause or a move forgets nothing. A point stays while any of the last n
sweeps sees its voxel again: holding still keeps a wall, and moving on lets
the old place go n sweeps later.

NOTHING LEFT BEHIND (2026-11-21). RViz shows the last cloud and live slice
it was sent for as long as it runs, and nothing but this node sends them.
The user: "when switching to another end effector after using the lidar,
the most recent lidar scan stays on the 3d sim view and cant be cleared".
So on SIGINT or SIGTERM (the stack's stop, run_robot.sh) this sends an
empty cloud, an empty live slice and the beams' delete, and waits up to
LEAVE_WAIT_S for its subscribers to have them before it goes. A builder
that is SIGKILLed, or dies, still leaves its last ones.

/lidar/live is placed with the latest pose even while the arm moves, so it
lags a fast move. It is for seeing where the lidar is looking, not for
keeping.

/lidar/beams DRAWS THE BEAMS THEMSELVES, for students to see what the lidar
does (user request, 2026-11-02): a see-through fan from the lidar out to
the returns of every fan_every-th beam, and a thin line along every
ray_every-th beam. Each stops where its beam came back, and a beam that came
back with nothing leaves a gap. They are in lidar_link, locked to it, so
RViz carries them wherever the lidar is mounted, on the screen arm or the
real one, and they follow the arm between sends. A scan the cloud would
refuse, for a stale pose or no mount, draws none, and they vanish
beam_lifetime_s after the last send, so a lidar that stops leaves nothing
behind.
"""
from collections import OrderedDict
import signal
import sys
import time

import numpy as np
import rclpy
from rclpy.duration import Duration
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, qos_profile_sensor_data, QoSProfile
from rclpy.signals import SignalHandlerOptions
from rclpy.time import Time
from sensor_msgs.msg import JointState, LaserScan, PointCloud2, PointField
from std_msgs.msg import Bool, Int32

# Record or pause (D-059): lidar_teleop's, which test_lidar_teleop.py holds
# to these.
RECORD_TOPIC = '/lidar/cloud/record'
RECORDING_TOPIC = '/lidar/cloud/recording'
# How many sweeps the cloud remembers, 0 for all (D-078): the station's,
# latched, so a builder started after the station still hears it. Its
# bridge has the same string (arm_station's test_lidar_keep.py).
KEEP_SWEEPS_TOPIC = '/station/lidar/keep_sweeps'

# How long a stopping builder waits for its subscribers to have the empty
# cloud. run_robot.sh gives the stack about 5 s from SIGTERM to SIGKILL.
LEAVE_WAIT_S = 1.5

# The beams' look. Red, the colour everyone draws a laser, though the C1's
# own is infrared and invisible. The fan is faint so the cloud and the arm
# show through it.
FAN_RGBA = (1.0, 0.25, 0.2, 0.18)
RAY_RGBA = (1.0, 0.35, 0.3, 0.8)
RAY_WIDTH_M = 0.002


def scan_to_points(ranges, angle_min, angle_increment, range_min, range_max):
    """
    Return an Nx3 array of the scan's returns in the lidar's own frame.

    x forward (the arrow), y left, z 0: the scan plane. Returns outside
    [range_min, range_max], inf and nan are dropped.
    """
    r = np.asarray(ranges, dtype=float)
    a = angle_min + angle_increment * np.arange(len(r))
    with np.errstate(invalid='ignore'):
        keep = np.isfinite(r) & (r >= range_min) & (r <= range_max)
    r, a = r[keep], a[keep]
    return np.column_stack([r * np.cos(a), r * np.sin(a), np.zeros(len(r))])


def beam_geometry(ranges, angle_min, angle_increment, range_min, range_max,
                  ray_every, fan_every=1):
    """
    Return the beams that came back as (rays, fan), in the lidar's own frame.

    Both count beams from the one straight ahead, so the arrow always has
    one. rays: 2Mx3, a (lidar, return) pair for every ray_every-th beam; 0
    draws none. fan: 3Kx3, a (lidar, return, next return) triangle between
    each two fan_every-th beams that both came back, so a beam that came
    back with nothing leaves a gap. They wrap round when the scan is a whole
    circle, as the C1's and the simulated one's are. Returns are kept as
    scan_to_points keeps them.
    """
    r = np.asarray(ranges, dtype=float)
    n = len(r)
    if n == 0:
        return np.zeros((0, 3)), np.zeros((0, 3))
    with np.errstate(invalid='ignore'):
        ok = np.isfinite(r) & (r >= range_min) & (r <= range_max)
    a = angle_min + angle_increment * np.arange(n)
    r = np.where(ok, r, 0.0)
    ends = np.column_stack([r * np.cos(a), r * np.sin(a), np.zeros(n)])
    ahead = int(round(-angle_min / angle_increment))

    picked = np.zeros(0, dtype=int)
    if ray_every > 0:
        picked = np.flatnonzero(ok & ((np.arange(n) - ahead) % ray_every == 0))
    rays = np.zeros((2 * len(picked), 3))
    rays[1::2] = ends[picked]

    first = np.arange(ahead % fan_every, n, fan_every)
    second = np.roll(first, -1)
    whole = abs(n * angle_increment - 2 * np.pi) < angle_increment / 2
    if not (whole and n % fan_every == 0):
        first, second = first[:-1], second[:-1]
    keep = ok[first] & ok[second]
    fan = np.zeros((3 * int(keep.sum()), 3))
    fan[1::3] = ends[first[keep]]
    fan[2::3] = ends[second[keep]]
    return rays, fan


def beam_markers(rays, fan, frame_id, lifetime_s):
    """
    Return the MarkerArray drawing rays and fan in `frame_id`.

    Stamped zero, so RViz places them with the latest pose it has, and
    frame-locked, so it keeps moving them with the frame until the next
    scan. A part with nothing in it is deleted rather than sent empty, which
    RViz would call an error.

    The fan goes out with every triangle twice, once each way round. RViz
    draws a triangle from one side only, and the lidar is seen from both:
    at the station's HOME it faces down, and the first preview, looking
    down on it, showed the rays and no fan at all (2026-11-02).
    """
    from builtin_interfaces.msg import Duration as DurationMsg
    from geometry_msgs.msg import Point
    from visualization_msgs.msg import Marker, MarkerArray
    life = DurationMsg(sec=int(lifetime_s),
                       nanosec=int(round((lifetime_s % 1) * 1e9)))
    out = MarkerArray()
    both_faces = np.concatenate(
        [fan, fan.reshape(-1, 3, 3)[:, ::-1].reshape(-1, 3)])
    for ns, kind, points, rgba in (
            ('lidar_fan', Marker.TRIANGLE_LIST, both_faces, FAN_RGBA),
            ('lidar_rays', Marker.LINE_LIST, rays, RAY_RGBA)):
        m = Marker()
        m.header.frame_id = frame_id
        m.ns, m.id, m.type = ns, 0, kind
        if len(points) == 0:
            m.action = Marker.DELETE
            out.markers.append(m)
            continue
        m.action = Marker.ADD
        m.pose.orientation.w = 1.0
        m.scale.x = RAY_WIDTH_M if kind == Marker.LINE_LIST else 1.0
        m.scale.y = m.scale.z = 1.0
        m.color.r, m.color.g, m.color.b, m.color.a = rgba
        m.lifetime = life
        m.frame_locked = True
        m.points = [Point(x=x, y=y, z=z) for x, y, z in points.tolist()]
        out.markers.append(m)
    return out


def quaternion_matrix(x, y, z, w):
    """Return the 3x3 rotation matrix of a unit quaternion."""
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def transform_points(points, translation, rotation):
    """Return `points` moved by a TF transform: rotation (x, y, z, w) then translation."""
    return points @ quaternion_matrix(*rotation).T + np.asarray(translation)


class Stillness:
    """Whether the arm has held still long enough for a scan to count."""

    def __init__(self, joint_eps, still_s, fresh_s=1.0):
        """No joint data yet; nothing known to be moving."""
        self.joint_eps = joint_eps
        self.still_s = still_s
        self.fresh_s = fresh_s
        self.anchor = None
        self.moved_at = None
        self.seen_at = None

    def joints(self, names, positions, now):
        """
        Note a joint state arriving at `now` (seconds, any steady clock).

        Compared with where the arm last settled, not with the previous
        message, so a creep too slow to show between two messages still
        counts once it adds up. The gripper is ignored: it does not move the
        lidar.
        """
        self.seen_at = now
        current = {n: float(p) for n, p in zip(names, positions)
                   if 'gripper' not in n}
        if self.anchor is None:
            self.anchor, self.moved_at = current, now
            return
        for name, p in current.items():
            if name not in self.anchor or abs(p - self.anchor[name]) > self.joint_eps:
                self.anchor, self.moved_at = current, now
                return

    def is_fresh(self, now):
        """Return False once joint states have been seen and then stopped."""
        if self.seen_at is None:
            return True     # no arm on the graph: nothing to go stale
        return now - self.seen_at <= self.fresh_s

    def is_still(self, now):
        """Return True if the pose is fresh and has not moved for still_s."""
        if self.moved_at is None:
            return True     # no arm on the graph: nothing to wait for
        return self.is_fresh(now) and now - self.moved_at >= self.still_s


class VoxelCloud:
    """
    Points kept one per voxel, up to a limit; all of them, or the last sweeps'.

    Each add() is one sweep. Every voxel notes the last sweep that saw it,
    and `by_sweep` holds the voxels each sweep was the last to see, oldest
    first, so forgetting a sweep is dropping its entry, never a search of
    the whole cloud (which can hold 200,000).
    """

    def __init__(self, voxel_m, max_points, keep_sweeps=0):
        """Start empty, keeping every sweep unless told."""
        self.voxel_m = voxel_m
        self.max_points = max_points
        self.keep_sweeps = 0
        self.clear()
        self.set_keep_sweeps(keep_sweeps)

    def clear(self):
        """Forget every point, and start counting sweeps again."""
        self.voxels = {}
        self.seen = {}
        self.by_sweep = OrderedDict()
        self.sweeps = 0
        self._array = np.zeros((0, 3), np.float32)
        self.dirty = True

    @property
    def full(self):
        """Return True once max_points voxels are held."""
        return len(self.voxels) >= self.max_points

    def add(self, points):
        """
        Add one sweep: keep each point whose voxel is empty.

        In this order: a voxel already held keeps its point and is noted as
        seen by this sweep; then, if only the last keep_sweeps are kept,
        whatever none of them saw is forgotten; then the new voxels go in,
        so a full cloud has the room forgetting made. Return how many
        points were new.
        """
        self.sweeps += 1
        sweep = self.sweeps
        latest = self.by_sweep.setdefault(sweep, set())
        new = []
        if len(points):
            keys = np.floor(np.asarray(points) / self.voxel_m).astype(np.int64)
            for key, point in zip(map(tuple, keys), points):
                last = self.seen.get(key)
                if last is None:
                    new.append((key, point))
                elif last != sweep:
                    older = self.by_sweep[last]
                    older.discard(key)
                    if not older:
                        del self.by_sweep[last]
                    self.seen[key] = sweep
                    latest.add(key)
        if self.keep_sweeps:
            self._forget_up_to(sweep - self.keep_sweeps)
        kept = 0
        for key, point in new:
            if key in self.voxels:      # two of this sweep's points in one
                continue
            if self.full:
                break
            self.voxels[key] = point
            self.seen[key] = sweep
            latest.add(key)
            kept += 1
        if not latest:
            del self.by_sweep[sweep]
        if kept:
            self.dirty = True
        return kept

    def set_keep_sweeps(self, sweeps):
        """
        Keep only what the last `sweeps` saw, or everything for 0.

        Takes effect at once: what no recent sweep saw goes now. Return how
        many points were forgotten.
        """
        self.keep_sweeps = max(0, int(sweeps))
        if not self.keep_sweeps:
            return 0
        return self._forget_up_to(self.sweeps - self.keep_sweeps)

    def _forget_up_to(self, sweep):
        """Drop every voxel last seen by `sweep` or earlier; return how many."""
        gone = 0
        while self.by_sweep:
            oldest = next(iter(self.by_sweep))
            if oldest > sweep:
                break
            for key in self.by_sweep.pop(oldest):
                del self.voxels[key]
                del self.seen[key]
                gone += 1
        if gone:
            self.dirty = True
        return gone

    def array(self):
        """Return every kept point as an Nx3 float32 array."""
        if self.dirty:
            self._array = (np.array(list(self.voxels.values()), np.float32)
                           .reshape(-1, 3))
            self.dirty = False
        return self._array


def xyz_cloud(points, frame_id, stamp):
    """Return a PointCloud2 of an Nx3 array: x, y, z as float32."""
    pts = np.ascontiguousarray(points, dtype=np.float32).reshape(-1, 3)
    msg = PointCloud2()
    msg.header.frame_id = frame_id
    msg.header.stamp = stamp
    msg.height, msg.width = 1, len(pts)
    msg.fields = [PointField(name=n, offset=4 * i, datatype=PointField.FLOAT32,
                             count=1) for i, n in enumerate('xyz')]
    msg.is_bigendian = False
    msg.point_step = 12
    msg.row_step = 12 * len(pts)
    msg.is_dense = True
    msg.data = pts.tobytes()
    return msg


class CloudBuilder(Node):
    """Turns /lidar/scan and TF into /lidar/cloud, /lidar/live and /lidar/beams."""

    def __init__(self):
        """Read parameters and wire everything."""
        super().__init__('lidar_cloud_builder')
        from std_srvs.srv import Trigger
        from tf2_ros.buffer import Buffer
        from tf2_ros.transform_listener import TransformListener
        p = self.declare_parameter
        self.fixed_frame = p('fixed_frame', 'base_link').value
        self.lidar_frame = p('lidar_frame', 'lidar_link').value
        self.cloud = VoxelCloud(float(p('voxel_m', 0.01).value),
                                int(p('max_points', 200000).value))
        self.still = Stillness(float(p('joint_eps', 0.002).value),
                               float(p('still_s', 0.5).value),
                               float(p('fresh_s', 1.0).value))
        period = float(p('publish_period', 0.5).value)
        self.ray_every = int(p('ray_every', 10).value)
        self.fan_every = int(p('fan_every', 2).value)
        self.beam_period_s = float(p('beam_period_s', 0.2).value)
        self.beam_lifetime_s = float(p('beam_lifetime_s', 0.6).value)
        self.beams_sent_at = None

        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)
        latched = QoSProfile(depth=1,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.cloud_pub = self.create_publisher(PointCloud2, '/lidar/cloud',
                                               latched)
        self.live_pub = self.create_publisher(PointCloud2, '/lidar/live', 1)
        from visualization_msgs.msg import MarkerArray
        self.beams_pub = self.create_publisher(MarkerArray, '/lidar/beams', 1)
        self.create_subscription(LaserScan, '/lidar/scan', self.on_scan,
                                 qos_profile_sensor_data)
        self.create_subscription(JointState, '/joint_states', self.on_joints,
                                 10)
        self.create_service(Trigger, '/lidar/cloud/clear', self.on_clear)
        self.still_only = bool(p('still_only', True).value)
        self.recording = bool(p('recording', False).value)
        self.recording_pub = self.create_publisher(Bool, RECORDING_TOPIC,
                                                   latched)
        self.create_subscription(Bool, RECORD_TOPIC, self.on_record, 10)
        self.recording_pub.publish(Bool(data=self.recording))
        # How many sweeps to keep (D-078): `keep_sweeps` until the station
        # says, and the station's latched choice from then on.
        self.cloud.set_keep_sweeps(int(p('keep_sweeps', 0).value))
        self.create_subscription(Int32, KEEP_SWEEPS_TOPIC,
                                 self.on_keep_sweeps, latched)
        # The station's CLEAR SCAN: a request on a topic, as every station
        # button asks (station-contracts.md section 3), never latched.
        from std_msgs.msg import Empty
        self.create_subscription(
            Empty, '/station/lidar/clear',
            lambda _msg: self.on_clear(None, Trigger.Response()), 1)
        self.create_timer(period, self.publish_cloud)
        self.said_full = False
        self.publish_cloud(force=True)

    def on_joints(self, msg):
        """Track whether the arm is holding still."""
        self.still.joints(msg.name, msg.position, time.monotonic())

    def on_scan(self, msg):
        """Place the scan with the arm's latest pose; keep it if still."""
        arrived = time.monotonic()
        if not self.still.is_fresh(arrived):
            self.get_logger().warning(
                'no /joint_states for over %.1f s: not placing scans '
                '(is the arm stack up?)' % self.still.fresh_s,
                throttle_duration_sec=10.0)
            return
        try:
            tf = self.tf_buffer.lookup_transform(
                self.fixed_frame, self.lidar_frame, Time(),
                timeout=Duration(seconds=0.0))
        except Exception as e:  # tf2 raises several unrelated types
            self.get_logger().warning(
                'no %s -> %s yet (%s): is the arm up and the lidar mounted?'
                % (self.fixed_frame, self.lidar_frame, type(e).__name__),
                throttle_duration_sec=10.0)
            return
        t, q = tf.transform.translation, tf.transform.rotation
        points = transform_points(
            scan_to_points(msg.ranges, msg.angle_min, msg.angle_increment,
                           msg.range_min, msg.range_max),
            (t.x, t.y, t.z), (q.x, q.y, q.z, q.w))
        stamp = self.get_clock().now().to_msg()
        self.live_pub.publish(xyz_cloud(points, self.fixed_frame, stamp))
        self.send_beams(msg, arrived)
        if not self.recording:
            return
        if self.still_only and not self.still.is_still(arrived):
            return
        self.cloud.add(points)
        if self.cloud.full and not self.said_full:
            self.said_full = True
            self.get_logger().warning(
                'cloud is full at %d points; clear it to keep scanning'
                % self.cloud.max_points)

    def send_beams(self, msg, now):
        """
        Draw the scan's beams, at most once a beam_period_s.

        Not every scan: the markers are thousands of points, and sending all
        ten a second took the node from 3.4% of a core to about 15%
        (measured 2026-11-02, docs/lidar.md s13). Locked to the lidar, they
        follow the arm between sends.
        """
        if (self.beams_sent_at is not None
                and now - self.beams_sent_at < self.beam_period_s):
            return
        self.beams_sent_at = now
        self.beams_pub.publish(beam_markers(
            *beam_geometry(msg.ranges, msg.angle_min, msg.angle_increment,
                           msg.range_min, msg.range_max, self.ray_every,
                           self.fan_every),
            self.lidar_frame, self.beam_lifetime_s))

    def publish_cloud(self, force=False):
        """Publish the cloud if it changed since last time."""
        if not (force or self.cloud.dirty):
            return
        self.cloud_pub.publish(xyz_cloud(
            self.cloud.array(), self.fixed_frame,
            self.get_clock().now().to_msg()))

    def on_record(self, msg):
        """Record or pause the cloud (D-059), and say which."""
        recording = bool(msg.data)
        if recording != self.recording:
            self.recording = recording
            self.get_logger().info('cloud: %s' % (
                'recording' if recording else 'paused: nothing is added'))
        self.recording_pub.publish(Bool(data=self.recording))

    def leave_nothing_behind(self, wait_s=LEAVE_WAIT_S):
        """
        Empty what the ARM VIEW shows of this node, as it stops.

        An empty cloud and live slice, and the beams deleted: what a new
        builder starts with, so a TOOL change away from the lidar leaves
        the view as a new start would. Then wait up to `wait_s` in all for
        every reliable subscriber (RViz's three are) to have them. Return
        True if they did.
        """
        stamp = self.get_clock().now().to_msg()
        nothing = np.zeros((0, 3))
        self.cloud_pub.publish(xyz_cloud(nothing, self.fixed_frame, stamp))
        self.live_pub.publish(xyz_cloud(nothing, self.fixed_frame, stamp))
        self.beams_pub.publish(beam_markers(nothing, nothing, self.lidar_frame,
                                            self.beam_lifetime_s))
        deadline = time.monotonic() + wait_s
        acked = True
        for pub in (self.cloud_pub, self.live_pub, self.beams_pub):
            left = max(0.0, deadline - time.monotonic())
            acked = pub.wait_for_all_acked(Duration(seconds=left)) and acked
        return acked

    def on_keep_sweeps(self, msg):
        """Keep only the last msg.data sweeps, or every one for 0 (D-078)."""
        sweeps = max(0, int(msg.data))
        if sweeps == self.cloud.keep_sweeps:
            return
        gone = self.cloud.set_keep_sweeps(sweeps)
        self.get_logger().info(
            'cloud: keeping the last %d sweeps (%d points forgotten)'
            % (sweeps, gone) if sweeps else 'cloud: keeping every sweep')

    def on_clear(self, request, response):
        """Start the cloud over."""
        held = len(self.cloud.voxels)
        self.cloud.clear()
        self.said_full = False
        self.publish_cloud(force=True)
        response.success = True
        response.message = 'cleared %d points' % held
        self.get_logger().info(response.message)
        return response


def main(args=None):
    """
    Spin until SIGINT or SIGTERM, then empty the ARM VIEW and stop.

    A signal only sets a flag: rclpy's own handlers shut the context down
    before anything could be sent (CLAUDE.md's traps table: panel_driver,
    tag_detector), and the empty cloud is the point of stopping cleanly.
    """
    rclpy.init(args=args if args is not None else sys.argv,
               signal_handler_options=SignalHandlerOptions.NO)
    stopping = []
    signal.signal(signal.SIGINT, lambda *_: stopping.append(1))
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    node = CloudBuilder()
    try:
        while not stopping and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.1)
        if rclpy.ok():
            acked = node.leave_nothing_behind()
            node.get_logger().info(
                'stopping: sent the ARM VIEW an empty cloud%s'
                % ('' if acked else ', not acknowledged in %.1f s' % LEAVE_WAIT_S))
    except ExternalShutdownException:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
