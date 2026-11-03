#!/usr/bin/env python3
"""
Say where the lidar is on the arm: the TF <parent> -> lidar_link, and its body.

A STOPGAP FOR A TAPED-ON LIDAR. The numbers are config/mounts.yaml's, and a
mount that stays belongs in the URDF instead, where MoveIt and PARK's
clearance can see it. Nothing that plans or clamps the arm knows about a
lidar that only this node describes.

THE BODY is drawn as a MarkerArray on /lidar/markers, latched, so the ARM
VIEW shows a box where the lidar is and an arrow where its arrow points. If
the box sits somewhere the real lidar does not, the mount numbers are wrong,
and so is every point the cloud builder places.
"""
import math
import os
import sys

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
import yaml

LIDAR_FRAME = 'lidar_link'
REQUIRED = ('parent', 'flange_offset', 'scan_height', 'x', 'y', 'yaw', 'body')


class MountError(ValueError):
    """A mount name or entry that cannot be used."""


def load_mount(path, name):
    """Return the named mount's entry from mounts.yaml, checked."""
    with open(path, encoding='utf-8') as handle:
        mounts = (yaml.safe_load(handle) or {}).get('mounts') or {}
    if name not in mounts:
        raise MountError('no mount %r in %s; there are: %s'
                         % (name, path, ', '.join(sorted(mounts)) or 'none'))
    entry = mounts[name]
    missing = [k for k in REQUIRED if k not in entry]
    if missing:
        raise MountError('mount %r is missing %s' % (name, ', '.join(missing)))
    if len(entry['body']) != 3:
        raise MountError('mount %r: body must be [x, y, z] metres' % name)
    return entry


def mount_pose(entry):
    """
    Return ((x, y, z), (qx, qy, qz, qw)) of lidar_link in the parent.

    Turned by yaw about the flange axis, then pitched about the lidar's own
    y and rolled about its own x (Z-Y-X, as URDF rpy). roll and pitch are
    optional and 0 by default: a lidar sitting flat on the flange. So is
    standoff, the gap from the flange face to the lidar's bottom: 0 is a
    lidar on the face.
    """
    z = (float(entry['flange_offset']) + float(entry.get('standoff', 0.0))
         + float(entry['scan_height']))
    roll = float(entry.get('roll', 0.0)) / 2
    pitch = float(entry.get('pitch', 0.0)) / 2
    yaw = float(entry['yaw']) / 2
    cr, sr = math.cos(roll), math.sin(roll)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cy, sy = math.cos(yaw), math.sin(yaw)
    quat = (sr * cp * cy - cr * sp * sy,
            cr * sp * cy + sr * cp * sy,
            cr * cp * sy - sr * sp * cy,
            cr * cp * cy + sr * sp * sy)
    return (float(entry['x']), float(entry['y']), z), quat


def body_centre_z(entry):
    """Return the body box's centre height in lidar_link: scan_height under it is the bottom."""
    return float(entry['body'][2]) / 2.0 - float(entry['scan_height'])


def make_transform(entry, stamp):
    """Return the TransformStamped for <parent> -> lidar_link."""
    from geometry_msgs.msg import TransformStamped
    (x, y, z), (qx, qy, qz, qw) = mount_pose(entry)
    t = TransformStamped()
    t.header.stamp = stamp
    t.header.frame_id = entry['parent']
    t.child_frame_id = LIDAR_FRAME
    t.transform.translation.x, t.transform.translation.y = x, y
    t.transform.translation.z = z
    t.transform.rotation.x, t.transform.rotation.y = qx, qy
    t.transform.rotation.z, t.transform.rotation.w = qz, qw
    return t


def make_markers(entry, stamp):
    """Return the MarkerArray: the body as a box and the arrow on its lid."""
    from visualization_msgs.msg import Marker, MarkerArray
    bx, by, bz = (float(v) for v in entry['body'])
    box = Marker()
    box.header.frame_id = LIDAR_FRAME
    box.header.stamp = stamp
    box.ns, box.id, box.type, box.action = 'lidar', 0, Marker.CUBE, Marker.ADD
    box.pose.position.z = body_centre_z(entry)
    box.pose.orientation.w = 1.0
    box.scale.x, box.scale.y, box.scale.z = bx, by, bz
    box.color.r, box.color.g, box.color.b, box.color.a = 0.15, 0.15, 0.17, 0.9
    arrow = Marker()
    arrow.header = box.header
    arrow.ns, arrow.id = 'lidar', 1
    arrow.type, arrow.action = Marker.ARROW, Marker.ADD
    # Along +x, just above the lid, from the axis to the box's edge and out.
    arrow.pose.position.z = bz - float(entry['scan_height']) + 0.002
    arrow.pose.orientation.w = 1.0
    arrow.scale.x, arrow.scale.y, arrow.scale.z = bx * 0.9, 0.008, 0.008
    arrow.color.r, arrow.color.g, arrow.color.b, arrow.color.a = (
        0.98, 0.78, 0.31, 1.0)
    out = MarkerArray()
    out.markers = [box, arrow]
    return out


def default_config():
    """Return mounts.yaml from this package's share directory."""
    from ament_index_python.packages import get_package_share_directory
    return os.path.join(get_package_share_directory('arm_lidar'),
                        'config', 'mounts.yaml')


class LidarMount(Node):
    """Publishes the mount's static TF and its latched body markers."""

    def __init__(self):
        """Load the mount named by `mount`, then publish both once."""
        super().__init__('lidar_mount')
        from tf2_ros.static_transform_broadcaster import (
            StaticTransformBroadcaster)
        from visualization_msgs.msg import MarkerArray
        name = self.declare_parameter('mount', 'c1_flange_temp').value
        path = self.declare_parameter('config', '').value or default_config()
        entry = load_mount(path, name)
        stamp = self.get_clock().now().to_msg()
        self.tf = StaticTransformBroadcaster(self)
        self.tf.sendTransform(make_transform(entry, stamp))
        latched = QoSProfile(depth=1,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.markers = self.create_publisher(MarkerArray, '/lidar/markers',
                                             latched)
        self.markers.publish(make_markers(entry, stamp))
        (x, y, z), _ = mount_pose(entry)
        self.get_logger().info(
            'lidar mount %r: %s -> %s at (%.4f, %.4f, %.4f) m, yaw %.1f deg,'
            ' pitch %.2f deg, roll %.2f deg'
            % (name, entry['parent'], LIDAR_FRAME, x, y, z,
               math.degrees(float(entry['yaw'])),
               math.degrees(float(entry.get('pitch', 0.0))),
               math.degrees(float(entry.get('roll', 0.0)))))


def main(args=None):
    """Publish, then stay up so the static TF and markers stay latched."""
    rclpy.init(args=args if args is not None else sys.argv)
    node = LidarMount()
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
