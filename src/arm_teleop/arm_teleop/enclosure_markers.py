#!/usr/bin/env python3
"""
Publish the enclosure as RViz markers.

RViz is the viewport for the enclosure on both target hosts, and for different
reasons on each. On the WSL2 dev box the Gazebo GUI does not render usefully
(GL resolves to llvmpipe and Ogre2 on llvmpipe is the documented failure path -
see docs/gazebo-physics.md section 5). On the Raspberry Pi there is no Gazebo
at all, so there is no other thing that could draw the walls. Either way this
node is what makes them visible, and RViz handles the translucency fine via
Ogre 1.x.

Nothing here is Gazebo-specific - it is rclpy, a Bool subscription and a
MarkerArray - which is why it lives in arm_teleop rather than arm_gazebo: the
real arm wants its walls drawn just as much as the simulated one does.

Geometry comes from the same enclosure.yaml that generates the Gazebo walls, so
what you see here is what the arm will actually hit. wall_boxes() below mirrors
the `wall` macro in arm_gazebo/worlds/arm_world.sdf.xacro;
arm_gazebo/test/test_enclosure_consistency parses the generated SDF and asserts
the two agree.
"""
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import Bool
from visualization_msgs.msg import Marker, MarkerArray

# The floor drawn while the walls are off: its marker id, clear of the walls'
# 0-4, its thickness, and how far its top face sits below the interior floor
# - enough that it never shares a plane with base_link's bottom face.
FLOOR_ID = 100
FLOOR_DEPTH = 0.004              # m
FLOOR_GAP = 0.001                # m


def wall_boxes(interior_min, interior_max, thickness, include_ceiling):
    """
    Wall slabs as (name, size_xyz, center_xyz).

    Each slab sits OUTSIDE the interior box, so the interior face lands exactly
    on the interior bound: a wall of thickness t centred at hi + t/2 has its
    inner face at hi. The side walls are widened by 2t on their spanning axes
    so the corners close rather than leaving gaps.

    Mirrors the `wall` macro in worlds/arm_world.sdf.xacro. No floor: the
    world's ground_plane serves, and a floor slab would sit exactly where
    base_link's cylinder is.
    """
    lo, hi, t = interior_min, interior_max, thickness
    w, d, h = hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]
    cx, cy, cz = ((lo[0] + hi[0]) / 2.0,
                  (lo[1] + hi[1]) / 2.0,
                  (lo[2] + hi[2]) / 2.0)

    boxes = [
        ('wall_xp', (t, d + 2 * t, h), (hi[0] + t / 2, cy, cz)),
        ('wall_xn', (t, d + 2 * t, h), (lo[0] - t / 2, cy, cz)),
        ('wall_yp', (w + 2 * t, t, h), (cx, hi[1] + t / 2, cz)),
        ('wall_yn', (w + 2 * t, t, h), (cx, lo[1] - t / 2, cz)),
    ]
    if include_ceiling:
        boxes.append(
            ('wall_zp', (w + 2 * t, d + 2 * t, t), (cx, cy, hi[2] + t / 2)))
    return boxes


def floor_box(interior_min, interior_max, thickness):
    """
    Place the floor drawn while the walls are off: (size_xyz, center_xyz).

    Only a picture: nothing collides with it, and wall_boxes leaves it out on
    purpose (under Gazebo the world's ground plane is the floor). It is there
    so that, once the walls ghost out, the arm does not look as if it floats
    - the station's arm view has no grid, only stars (user request,
    2026-10-13). It covers the walls' outer footprint.
    """
    lo, hi, t = interior_min, interior_max, thickness
    w, d = hi[0] - lo[0], hi[1] - lo[1]
    top = lo[2] - FLOOR_GAP
    return ((w + 2 * t, d + 2 * t, FLOOR_DEPTH),
            ((lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0,
             top - FLOOR_DEPTH / 2.0))


class EnclosureMarkers(Node):
    def __init__(self):
        super().__init__('enclosure')

        self.declare_parameter('frame', 'base_link')
        self.declare_parameter('interior_min', [-0.5, -0.5, 0.0])
        self.declare_parameter('interior_max', [0.5, 0.5, 0.75])
        self.declare_parameter('wall_thickness', 0.02)
        self.declare_parameter('include_ceiling', True)
        self.declare_parameter('visual_rgba', [0.3, 0.6, 0.9, 0.25])
        # The floor shown while the walls are off. See floor_box.
        self.declare_parameter('floor_rgba', [0.55, 0.60, 0.68, 0.35])

        p = self.get_parameter
        self.frame = p('frame').value
        rgba = p('visual_rgba').value
        boxes = wall_boxes(
            list(p('interior_min').value),
            list(p('interior_max').value),
            float(p('wall_thickness').value),
            bool(p('include_ceiling').value),
        )
        floor = floor_box(
            list(p('interior_min').value),
            list(p('interior_max').value),
            float(p('wall_thickness').value),
        )

        # Transient-local so RViz sees the markers whenever it connects, not
        # only if it happened to be listening at startup. Under Gazebo the
        # startup order is much less predictable than it is against mock.
        qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.pub = self.create_publisher(MarkerArray, '/enclosure_markers', qos)

        self.msg = self._build(boxes, rgba)
        self.msg.markers.append(self._floor(floor, None))
        # The same walls, greyed out and barely there, for when the teleop
        # guard is switched off. Drawing nothing at all was the other
        # option and is worse: the operator then cannot tell "bounds off"
        # from "the marker node died". A floor comes with them, so the arm
        # still stands on something; with the walls on, they are enough.
        faded = list(rgba[:3]) + [min(rgba[3], 1.0) * 0.15]
        self.msg_off = self._build(boxes, faded)
        self.msg_off.markers.append(
            self._floor(floor, p('floor_rgba').value))

        self.enforced = True
        self.pub.publish(self.msg)

        # cartesian_teleop owns whether the bounds are enforced; this node
        # only draws what it is told, the same way joint_edit_markers reads
        # the live mode rather than tracking it. Latched, so the current
        # state arrives even if that node started first.
        self.create_subscription(
            Bool, '/arm_teleop/enclosure', self._on_enclosure,
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.get_logger().info(
            f'published {len(self.msg.markers)} enclosure markers in '
            f"'{self.frame}' on /enclosure_markers. Interior "
            f'{p("interior_min").value} to {p("interior_max").value}.')

    def _on_enclosure(self, msg):
        """Draw the walls solid when they are enforced, ghosted when not."""
        if msg.data == self.enforced:
            return
        self.enforced = msg.data
        self.pub.publish(self.msg if self.enforced else self.msg_off)
        self.get_logger().info(
            'enclosure bounds are enforced - walls drawn solid'
            if self.enforced else
            'enclosure bounds are OFF - walls ghosted. Under Gazebo they are '
            'still solid and the arm cannot pass them; on hardware nothing '
            'stops it now but you.')

    def _floor(self, floor, rgba):
        """Build the floor marker, or with no colour, the request to remove it."""
        m = Marker()
        m.header.frame_id = self.frame
        m.ns = 'enclosure'
        m.id = FLOOR_ID
        if rgba is None:
            m.action = Marker.DELETE
            return m
        (size, center) = floor
        m.type = Marker.CUBE
        m.action = Marker.ADD
        m.pose.position.x, m.pose.position.y, m.pose.position.z = center
        m.pose.orientation.w = 1.0
        m.scale.x, m.scale.y, m.scale.z = size
        m.color.r, m.color.g, m.color.b, m.color.a = [float(v) for v in rgba]
        m.frame_locked = True
        m.text = 'floor'
        return m

    def _build(self, boxes, rgba):
        arr = MarkerArray()
        for i, (name, size, center) in enumerate(boxes):
            m = Marker()
            m.header.frame_id = self.frame
            m.ns = 'enclosure'
            m.id = i
            m.type = Marker.CUBE
            m.action = Marker.ADD
            m.pose.position.x, m.pose.position.y, m.pose.position.z = center
            m.pose.orientation.w = 1.0
            m.scale.x, m.scale.y, m.scale.z = size
            m.color.r, m.color.g, m.color.b, m.color.a = [float(v) for v in rgba]
            m.frame_locked = True
            m.text = name
            arr.markers.append(m)
        return arr


def main():
    rclpy.init()
    node = EnclosureMarkers()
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
