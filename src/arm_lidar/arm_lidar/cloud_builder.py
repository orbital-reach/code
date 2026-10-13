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

STEP & SCAN, OR NOT (D-031). The station says which on
/station/lidar/step_mode, latched: on (the default, and what this did
before), a scan counts only once the arm has held still; off, every scan
with a fresh pose counts, moving or not, for when the arm's motion is
smooth enough to trust. The fresh-pose rule holds either way.

/lidar/live is placed with the latest pose even while the arm moves, so it
lags a fast move. It is for seeing where the lidar is looking, not for
keeping.
"""
import sys
import time

import numpy as np
import rclpy
from rclpy.duration import Duration
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, qos_profile_sensor_data, QoSProfile
from rclpy.time import Time
from sensor_msgs.msg import JointState, LaserScan, PointCloud2, PointField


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
    """Points kept one per voxel, up to a limit."""

    def __init__(self, voxel_m, max_points):
        """Start empty."""
        self.voxel_m = voxel_m
        self.max_points = max_points
        self.clear()

    def clear(self):
        """Forget every point."""
        self.voxels = {}
        self._array = np.zeros((0, 3), np.float32)
        self.dirty = True

    @property
    def full(self):
        """Return True once max_points voxels are held."""
        return len(self.voxels) >= self.max_points

    def add(self, points):
        """Keep each point whose voxel is empty; return how many were kept."""
        if len(points) == 0:
            return 0
        keys = np.floor(np.asarray(points) / self.voxel_m).astype(np.int64)
        kept = 0
        for key, point in zip(map(tuple, keys), points):
            if self.full:
                break
            if key not in self.voxels:
                self.voxels[key] = point
                kept += 1
        if kept:
            self.dirty = True
        return kept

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
    """Turns /lidar/scan and TF into /lidar/cloud and /lidar/live."""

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

        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)
        latched = QoSProfile(depth=1,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.cloud_pub = self.create_publisher(PointCloud2, '/lidar/cloud',
                                               latched)
        self.live_pub = self.create_publisher(PointCloud2, '/lidar/live', 1)
        self.create_subscription(LaserScan, '/lidar/scan', self.on_scan,
                                 qos_profile_sensor_data)
        self.create_subscription(JointState, '/joint_states', self.on_joints,
                                 10)
        self.create_service(Trigger, '/lidar/cloud/clear', self.on_clear)
        self.step_mode = True
        from std_msgs.msg import Bool
        self.create_subscription(Bool, '/station/lidar/step_mode',
                                 self.on_step_mode, latched)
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
        if self.step_mode and not self.still.is_still(arrived):
            return
        self.cloud.add(points)
        if self.cloud.full and not self.said_full:
            self.said_full = True
            self.get_logger().warning(
                'cloud is full at %d points; clear it to keep scanning'
                % self.cloud.max_points)

    def on_step_mode(self, msg):
        """Follow the station's Step & scan box: only still scans count while on."""
        self.step_mode = bool(msg.data)
        self.get_logger().info('step & scan %s: %s' % (
            'on' if self.step_mode else 'off',
            'still scans only' if self.step_mode else 'every fresh scan'))

    def publish_cloud(self, force=False):
        """Publish the cloud if it changed since last time."""
        if not (force or self.cloud.dirty):
            return
        self.cloud_pub.publish(xyz_cloud(
            self.cloud.array(), self.fixed_frame,
            self.get_clock().now().to_msg()))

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
    """Spin until shut down."""
    rclpy.init(args=args if args is not None else sys.argv)
    node = CloudBuilder()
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
