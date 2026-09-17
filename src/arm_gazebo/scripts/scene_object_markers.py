#!/usr/bin/env python3
"""
Draw the scene objects in RViz, wherever Gazebo says they are right now.

Shapes and colours come from config/scene_objects.yaml, the same file the
Gazebo models are generated from. Poses come from Gazebo, live: the objects
are dynamic, and a marker left at the YAML's start position would show a block
standing up that the arm knocked over a minute ago.

The pose source is a PosePublisher on the scene_objects model, bridged to
/scene_objects/poses as a TFMessage. What arrives needs composing, not reading:
see world_poses().
"""
import rclpy
from rclpy.node import Node
from tf2_msgs.msg import TFMessage
from visualization_msgs.msg import Marker, MarkerArray
import yaml

ROOT = 'scene_objects'


def quat_multiply(a, b):
    """Hamilton product of two (x, y, z, w) quaternions."""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def quat_rotate(q, v):
    """Rotate vector v by unit quaternion q."""
    x, y, z = quat_multiply(quat_multiply(q, (v[0], v[1], v[2], 0.0)),
                            (-q[0], -q[1], -q[2], q[3]))[:3]
    return (x, y, z)


def compose(parent, child):
    """Compose parent * child, each a ((x, y, z), (qx, qy, qz, qw)) pose."""
    (pp, pq), (cp, cq) = parent, child
    r = quat_rotate(pq, cp)
    return ((pp[0] + r[0], pp[1] + r[1], pp[2] + r[2]), quat_multiply(pq, cq))


def world_poses(transforms):
    """
    Resolve every frame in a TFMessage-like list to a pose in the world.

    `transforms` is a list of (parent_frame, child_frame, pose). A frame whose
    parent is not itself in the list is taken as the world.

    The composing is the point. The root model, scene_objects, has no link of
    its own, so Gazebo takes its FIRST nested model's link as the root's
    canonical link and moves the root with it. MEASURED 2026-09-16: a ball
    knocked red_block 115 mm along -y, and what the pose publisher reported was
    red_block's relative pose UNCHANGED, the root moved -115 mm, and the other
    two objects' relative poses jumping +115 mm while they had not moved at
    all. Read as world poses, those numbers draw the wrong block moving. So
    every pose is walked up to the world here, rotation included - if the
    first object tips over, the root rotates with it.
    """
    local = {child: (parent, pose) for parent, child, pose in transforms}
    resolved = {}

    def resolve(frame, depth=0):
        if frame in resolved:
            return resolved[frame]
        if frame not in local or depth > len(local):
            return None
        parent, pose = local[frame]
        if parent in local:
            above = resolve(parent, depth + 1)
            if above is None:
                return None
            pose = compose(above, pose)
        resolved[frame] = pose
        return pose

    for frame in local:
        resolve(frame)
    return resolved


def object_frame(name):
    """Return the frame one object arrives under, after the bridge's :: -> /."""
    return '%s/%s' % (ROOT, name)


def marker_shape(obj):
    """(Marker type, (sx, sy, sz)) for one scene_objects.yaml entry."""
    if obj['shape'] == 'box':
        return Marker.CUBE, tuple(float(v) for v in obj['size'])
    if obj['shape'] == 'cylinder':
        d = 2.0 * float(obj['radius'])
        return Marker.CYLINDER, (d, d, float(obj['length']))
    raise ValueError('%s: shape must be box or cylinder, not %r'
                     % (obj['name'], obj['shape']))


class SceneObjectMarkers(Node):
    def __init__(self):
        super().__init__('scene_object_markers')
        self.declare_parameter('scene_config', '')
        self.declare_parameter('frame', 'base_link')
        self.declare_parameter('poses_topic', '/scene_objects/poses')

        path = self.get_parameter('scene_config').value
        with open(path) as f:
            self.objects = yaml.safe_load(f)['scene_objects']['objects']
        for obj in self.objects:
            marker_shape(obj)
        self.frame = self.get_parameter('frame').value

        self.pub = self.create_publisher(
            MarkerArray, '/scene_objects/markers', 1)
        self.create_subscription(
            TFMessage, self.get_parameter('poses_topic').value,
            self._on_poses, 1)

        self.seen = False
        self.missing_warned = set()
        # Wall time, deliberately: this node runs without use_sim_time (see
        # sim.launch.xml), and the question is "has anything arrived since I
        # started", which is not a simulated-time question.
        self.watchdog = self.create_timer(10.0, self._no_poses_yet)
        self.get_logger().info(
            'drawing %d scene objects in %r from %s'
            % (len(self.objects), self.frame, path))

    def _no_poses_yet(self):
        self.watchdog.cancel()
        if not self.seen:
            self.get_logger().warn(
                'no object poses after 10 s on %s, so nothing is drawn. Is '
                'the pose bridge running, and were the objects spawned?'
                % self.get_parameter('poses_topic').value)

    def _on_poses(self, msg):
        transforms = []
        for t in msg.transforms:
            p, q = t.transform.translation, t.transform.rotation
            transforms.append((t.header.frame_id, t.child_frame_id,
                               ((p.x, p.y, p.z), (q.x, q.y, q.z, q.w))))
        world = world_poses(transforms)

        out = MarkerArray()
        for i, obj in enumerate(self.objects):
            pose = world.get(object_frame(obj['name']))
            if pose is None:
                if obj['name'] not in self.missing_warned:
                    self.missing_warned.add(obj['name'])
                    self.get_logger().warn(
                        '%s is in the YAML but Gazebo reports no pose for it;'
                        ' rebuild arm_gazebo if the YAML changed' % obj['name'])
                continue
            out.markers.append(self._marker(i, obj, pose))

        if out.markers and not self.seen:
            self.seen = True
            self.get_logger().info('object poses arriving; markers live')
        self.pub.publish(out)

    def _marker(self, i, obj, pose):
        m = Marker()
        m.header.frame_id = self.frame
        m.ns = ROOT
        m.id = i
        m.type, (m.scale.x, m.scale.y, m.scale.z) = marker_shape(obj)
        m.action = Marker.ADD
        (m.pose.position.x, m.pose.position.y, m.pose.position.z) = pose[0]
        (m.pose.orientation.x, m.pose.orientation.y,
         m.pose.orientation.z, m.pose.orientation.w) = pose[1]
        m.color.r, m.color.g, m.color.b, m.color.a = (
            float(v) for v in obj['rgba'])
        m.text = obj['name']
        return m


def main():
    rclpy.init()
    node = SceneObjectMarkers()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
