#!/usr/bin/env python3
"""
Color the arm by joint in JOINT_EDIT, and mark the joint that is selected.

    /arm_teleop/mode           \
                                +--> this --> /arm_teleop/joint_highlight
    /arm_teleop/selected_joint /                (MarkerArray, latched)

This is a DISPLAY, not an input device. It publishes markers and nothing
else, which is what lets the operator station's RViz show it: that config
may carry nothing that can drive the arm (station-contracts.md invariant 4,
D-018), which is why joint_edit_markers' rings are left out of it and why
this is a separate node rather than more markers on that one.

WHAT IT DRAWS, ONLY IN JOINT_EDIT
---------------------------------
- Every link, tinted the color of the joint that moves it - the nearest
  chain joint above it in the tree. So link2 is joint2's color, and the
  whole gripper is joint6's, because turning joint6 turns all of it. Links
  above the first joint (the base) are left alone. The selected joint's
  links are drawn in full color and the rest dimmed, so the part that will
  move stands out from the parts that will not.
- A translucent sphere at the selected joint, in its color, and a ring
  around the joint's axis. The ring is not decoration: on the myCobot 280
  joint1 and joint2 share one origin exactly (see joint_edit_markers), so a
  sphere alone would look identical for both. The ring says which way the
  joint turns, and that differs.

Colors come from config/joint_colors.yaml, by position in the chain. The
station's "Pick a joint" buttons read the same file the same way, so the
orange button and the orange link cannot disagree.

WHY OVERLAID MESHES, AND WHY SLIGHTLY BIGGER
-------------------------------------------
RViz's RobotModel takes its colors from the URDF and cannot be recolored at
runtime. So each tinted link is a second copy of the link's own visual mesh,
drawn as a marker in the link's frame (frame_locked, so TF carries it) with
the mesh's embedded materials switched off and a flat color instead.

Two identical meshes in the same place z-fight - both are at exactly the same
depth and the GPU flickers between them. GROW scales the copy up a little so
it sits just outside the original and wins cleanly. It scales about the
visual's own origin, so a far corner of a 10 cm link moves out by ~1.5 mm:
invisible at the distances RViz is viewed from.

Outside JOINT_EDIT it publishes a DELETEALL and nothing else, so in the
other modes the arm looks exactly as it always has.
"""
import math
from pathlib import Path

from arm_teleop.cartesian_teleop import chain_joints, MODE_JOINT_EDIT
from geometry_msgs.msg import Point
import PyKDL as kdl
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String
from urdf_parser_py.urdf import URDF
from visualization_msgs.msg import Marker, MarkerArray
import yaml

# Same filter joint_edit_markers applies to the same walk, so the two agree
# about which joints exist and in what order.
MOVABLE = ('revolute', 'continuous')

GROW = 1.015              # overlay mesh scale, see the module docstring
# How far an unselected link is pulled toward GREY. 0.45 was tried first and,
# seen in RViz under its lighting, left green and cyan nearly as bright as a
# selected blue link - the part about to move did not stand out (2026-09-30).
DIM_MIX = 0.70
GREY = (0.30, 0.32, 0.36)
SPHERE_DIAMETER = 0.10    # m. Must clear the ~40-50 mm link housings
SPHERE_ALPHA = 0.35
RING_RADIUS = 0.065       # m. Outside the sphere, so it is not hidden in it
RING_WIDTH = 0.006
RING_POINTS = 48


def default_colors_file():
    """Locate this package's installed joint_colors.yaml."""
    from ament_index_python.packages import get_package_share_directory
    return (Path(get_package_share_directory('arm_teleop'))
            / 'config' / 'joint_colors.yaml')


def parse_hex(text):
    """'#RRGGBB' -> (r, g, b) floats in 0..1. Raises ValueError otherwise."""
    text = str(text).strip()
    if len(text) != 7 or not text.startswith('#'):
        raise ValueError(f'{text!r} is not a #RRGGBB color')
    return tuple(int(text[i:i + 2], 16) / 255.0 for i in (1, 3, 5))


def load_palette(path):
    """Read joint_colors.yaml into a list of (r, g, b). Never empty."""
    data = yaml.safe_load(Path(path).read_text(encoding='utf-8')) or {}
    colors = [parse_hex(c) for c in data.get('colors') or []]
    if not colors:
        raise ValueError(f'{path} names no colors')
    return colors


def color_for(index, palette):
    """Pick chain joint `index`'s color. Wraps, so any DOF has one."""
    return palette[index % len(palette)]


def dimmed(rgb):
    """Dim a color for an unselected joint: same hue, pulled toward grey."""
    return tuple(c * (1.0 - DIM_MIX) + g * DIM_MIX for c, g in zip(rgb, GREY))


def link_owners(robot, joint_names):
    """
    Map every link to the index of the chain joint that moves it, or None.

    A link's owner is the nearest joint in `joint_names` above it in the
    tree. Walking up through non-chain joints is deliberate: the gripper's
    fingers hang off their own gripper joints, but the chain joint that
    swings them around is joint6, and that is what a child selecting joint6
    will see move.
    """
    parent_joint = {j.child: j for j in robot.joints}
    index = {name: i for i, name in enumerate(joint_names)}
    owners = {}
    for link in robot.links:
        name, owner = link.name, None
        while name in parent_joint:
            joint = parent_joint[name]
            if joint.name in index:
                owner = index[joint.name]
                break
            name = joint.parent
        owners[link.name] = owner
    return owners


def _pose_from_origin(pose, origin):
    xyz = origin.xyz if origin is not None and origin.xyz else [0.0, 0.0, 0.0]
    rpy = origin.rpy if origin is not None and origin.rpy else [0.0, 0.0, 0.0]
    pose.position.x, pose.position.y, pose.position.z = (float(v) for v in xyz)
    (pose.orientation.x, pose.orientation.y,
     pose.orientation.z, pose.orientation.w) = kdl.Rotation.RPY(*rpy).GetQuaternion()


def _set_color(marker, rgb, alpha):
    marker.color.r, marker.color.g, marker.color.b = (float(c) for c in rgb)
    marker.color.a = float(alpha)


def visual_marker(frame, visual, rgb):
    """
    Build a flat-colored copy of one URDF <visual>, in its link's frame.

    Returns None for geometry it cannot draw, so one odd visual costs its
    own tint and not the whole highlight.
    """
    geometry = visual.geometry
    kind = type(geometry).__name__
    marker = Marker()
    marker.header.frame_id = frame
    # Stamp left at zero and frame_locked, so RViz uses the latest transform
    # every frame and the tint follows the arm - the same arrangement
    # joint_edit_markers uses for its rings.
    marker.frame_locked = True
    marker.action = Marker.ADD
    _pose_from_origin(marker.pose, visual.origin)
    _set_color(marker, rgb, 1.0)

    if kind == 'Mesh':
        marker.type = Marker.MESH_RESOURCE
        marker.mesh_resource = geometry.filename
        # Off, or the mesh's own textures win and the tint never shows.
        marker.mesh_use_embedded_materials = False
        scale = geometry.scale or [1.0, 1.0, 1.0]
        marker.scale.x, marker.scale.y, marker.scale.z = (
            float(s) * GROW for s in scale)
    elif kind == 'Box':
        marker.type = Marker.CUBE
        marker.scale.x, marker.scale.y, marker.scale.z = (
            float(s) * GROW for s in geometry.size)
    elif kind == 'Cylinder':
        # URDF and RViz both run a cylinder along its local z.
        marker.type = Marker.CYLINDER
        marker.scale.x = marker.scale.y = 2.0 * geometry.radius * GROW
        marker.scale.z = geometry.length * GROW
    elif kind == 'Sphere':
        marker.type = Marker.SPHERE
        marker.scale.x = marker.scale.y = marker.scale.z = (
            2.0 * geometry.radius * GROW)
    else:
        return None
    return marker


def ring_points(axis, radius=RING_RADIUS, count=RING_POINTS):
    """Trace a closed circle of `count` + 1 points about `axis`."""
    a = kdl.Vector(*axis)
    a.Normalize()
    seed = kdl.Vector(0, 0, 1) if abs(a[2]) < 0.9 else kdl.Vector(1, 0, 0)
    u = a * seed          # cross product: perpendicular to the axis
    u.Normalize()
    v = a * u
    points = []
    for k in range(count + 1):
        t = 2.0 * math.pi * k / count
        p = u * (radius * math.cos(t)) + v * (radius * math.sin(t))
        points.append(Point(x=p[0], y=p[1], z=p[2]))
    return points


def build_markers(robot, joints, palette, mode, selected):
    """
    Build the whole highlight as one MarkerArray. Pure: a test needs no node.

    `joints` are the chain's movable URDF joints in base -> tip order.
    Always starts with a DELETEALL, so each publish REPLACES the last one
    whole - a late-joining RViz gets exactly the current picture from the
    latched message, and nothing from an earlier selection lingers.
    """
    out = MarkerArray()
    clear = Marker()
    clear.action = Marker.DELETEALL
    out.markers.append(clear)
    if mode != MODE_JOINT_EDIT:
        return out

    names = [j.name for j in joints]
    selected_index = names.index(selected) if selected in names else None
    owners = link_owners(robot, names)

    next_id = 0
    for link in robot.links:
        owner = owners.get(link.name)
        if owner is None:
            continue
        rgb = color_for(owner, palette)
        if owner != selected_index:
            rgb = dimmed(rgb)
        for visual in link.visuals or ():
            marker = visual_marker(link.name, visual, rgb)
            if marker is None:
                continue
            marker.ns = 'links'
            marker.id = next_id
            next_id += 1
            out.markers.append(marker)

    if selected_index is not None:
        joint = joints[selected_index]
        rgb = color_for(selected_index, palette)
        axis = joint.axis if joint.axis else [0.0, 0.0, 1.0]
        for kind, ns in ((Marker.SPHERE, 'selected_sphere'),
                         (Marker.LINE_STRIP, 'selected_ring')):
            m = Marker()
            # At the joint's URDF origin in its PARENT link, so the marker
            # stays put while the joint turns under it. The axis in the URDF
            # is written in that same joint frame, so the ring's points need
            # no rotating.
            m.header.frame_id = joint.parent
            m.frame_locked = True
            m.ns = ns
            m.id = 0
            m.type = kind
            m.action = Marker.ADD
            _pose_from_origin(m.pose, joint.origin)
            if kind == Marker.SPHERE:
                m.scale.x = m.scale.y = m.scale.z = SPHERE_DIAMETER
                _set_color(m, rgb, SPHERE_ALPHA)
            else:
                m.scale.x = RING_WIDTH
                m.points = ring_points(axis)
                _set_color(m, rgb, 1.0)
            out.markers.append(m)
    return out


class JointHighlight(Node):
    def __init__(self):
        super().__init__('joint_highlight')

        self.declare_parameter('robot_description', '')
        self.declare_parameter('base_link', 'base_link')
        self.declare_parameter('tip_link', 'ee_mount')
        # Empty means this package's own config/joint_colors.yaml, which is
        # the file the station reads too. Override it and the two disagree.
        self.declare_parameter('colors_file', '')

        urdf_xml = self.get_parameter('robot_description').value
        if not urdf_xml:
            raise RuntimeError(
                "the 'robot_description' parameter is empty - launch this "
                'node with the URDF, as arm_bringup/launch/robot.launch.xml '
                'does')
        self.robot = URDF.from_xml_string(urdf_xml)
        base = self.get_parameter('base_link').value
        tip = self.get_parameter('tip_link').value
        self.joints = [j for j in chain_joints(self.robot, base, tip)
                       if j.type in MOVABLE]
        colors_file = (self.get_parameter('colors_file').value
                       or default_colors_file())
        self.palette = load_palette(colors_file)

        self.mode = None
        self.selected = None
        self.rendered = object()     # never equal to a real state

        latched = QoSProfile(depth=1,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        # Latched out as well as in: RViz is routinely started after this
        # node - the station starts its own on the first /station/ready.
        self.pub = self.create_publisher(
            MarkerArray, '/arm_teleop/joint_highlight', latched)
        self.create_subscription(String, '/arm_teleop/mode',
                                 self._on_mode, latched)
        self.create_subscription(String, '/arm_teleop/selected_joint',
                                 self._on_selected, latched)
        self._render()

        self.get_logger().info(
            f'joint_highlight: {len(self.joints)} joints '
            f'{[j.name for j in self.joints]}, colored from {colors_file}')

    def _on_mode(self, msg: String):
        self.mode = msg.data
        self._render()

    def _on_selected(self, msg: String):
        self.selected = msg.data
        self._render()

    def _render(self):
        # Only when the picture would change. /arm_teleop/mode is republished
        # on every selection, and re-sending a dozen mesh markers each time
        # would make RViz reload them for nothing.
        state = (self.mode, self.selected if self.mode == MODE_JOINT_EDIT
                 else None)
        if state == self.rendered:
            return
        self.rendered = state
        self.pub.publish(build_markers(self.robot, self.joints, self.palette,
                                       self.mode, self.selected))


def main():
    rclpy.init()
    node = JointHighlight()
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
