#!/usr/bin/env python3
"""Where each thing of the scene is in each of the twin's views (D-053, stage 3).

So a child can right-click a block in a SIMULATION tile and make it a
waypoint, the station has to know which part of each picture is which
thing. The twin knows exactly: every thing's box (twin_scene's SceneState),
every view's camera (its <id>_optical_frame in the twin's description, and
its lens: horizontal_fov, width, height, as Gazebo renders it), and where
the arm is (/joint_states; sim_wrist rides on it). This works it out and
publishes, per view, `arm_interfaces/ObjectsInView` on /cameras/<id>/objects,
beside the view's own topics: each thing's outline in the picture.

The same shape a real camera's printed tags will give the tiles, so the
station draws and hit-tests both alike.

**A thing that carries a tag (D-062) is also a tag the view sees**, on
/cameras/<id>/tags as `arm_interfaces/TagDetections`, the topic
tag_detector fills for a real camera: so the tile outlines it yellow, then
green, a tap opens its object's card, and the sound node hears it. Its
corners are the box round its outline in the picture, its pose its centre
in the view's optical frame. Seen only whole and at least
`MIN_TAG_SHARE` of the picture's width across: the real detector's
smallest readable tag, 40 px in a 1600 px picture (docs/fiducial-tags.md
s4), taken as a share. A tag is read from any side, through anything in
front of it, as the outlines are; a printed one would have to face the
lens. One message per view every tick, empty with no tag in view, as the
detector's.

**Nothing is hidden behind anything**: an outline is drawn whether or not the
arm, or another thing, is in front of it. A thing wholly behind a camera is
left out; one partly behind is outlined by the corners in front.

**The lens is the description's**, not camera_info: subscribing to a view's
camera_info would make Gazebo render that view for nobody (the sensors are
always_on 0 behind a lazy bridge, twin.launch.xml). fx = width / (2 tan
(hfov / 2)), square pixels, the centre in the middle: Gazebo's own pinhole.

Started with every twin (twin.launch.xml). 10 Hz, only while there is a
scene; an empty ObjectsInView once when it goes.
"""

import math
import signal
import sys
import xml.etree.ElementTree as ET

import numpy as np
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rclpy.signals import SignalHandlerOptions
import sim_scenes

STATE_TOPIC = '/station/sim_scene/state'
RATE_HZ = 10.0
# The smallest a tagged thing may be in a picture and be read (docstring).
MIN_TAG_SHARE = 40.0 / 1600.0
NO_TAG = -1
VIEW_PREFIX = 'sim_'
CYLINDER_SIDES = 12


class SimCamera:
    """One of the twin's views: its id, its optical frame and its pinhole."""

    def __init__(self, camera_id, frame, width, height, hfov, near):
        self.id = camera_id
        self.frame = frame
        self.width = int(width)
        self.height = int(height)
        self.fx = self.width / (2.0 * math.tan(hfov / 2.0))
        self.fy = self.fx
        self.cx = self.width / 2.0
        self.cy = self.height / 2.0
        self.near = near


def cameras_from_urdf(urdf, prefix=VIEW_PREFIX):
    """The views the description's Gazebo camera sensors make, by id."""
    root = ET.fromstring(urdf)
    out = []
    for sensor in root.iter('sensor'):
        if sensor.get('type') != 'camera':
            continue
        topic = (sensor.findtext('topic') or '').strip()
        parts = topic.split('/')
        if len(parts) < 2 or parts[0] != 'cameras' or not parts[1].startswith(prefix):
            continue
        cam = sensor.find('camera')
        if cam is None:
            continue
        frame = (cam.findtext('optical_frame_id') or '').strip()
        try:
            hfov = float(cam.findtext('horizontal_fov'))
            width = float(cam.findtext('image/width'))
            height = float(cam.findtext('image/height'))
        except (TypeError, ValueError):
            continue
        near = float(cam.findtext('clip/near') or 0.02)
        out.append(SimCamera(parts[1], frame, width, height, hfov, near))
    return out


def box_points(centre, size, yaw, shape):
    """The corners of a thing's box (a cylinder: its rims), in base_link."""
    cx, cy, cz = centre
    sx, sy, sz = size
    c, s = math.cos(yaw), math.sin(yaw)
    pts = []
    if shape == 'cylinder':
        r = sx / 2.0
        flat = [(r * math.cos(a), r * math.sin(a))
                for a in np.linspace(0.0, 2.0 * math.pi, CYLINDER_SIDES, endpoint=False)]
    else:
        flat = [(dx * sx / 2.0, dy * sy / 2.0) for dx in (-1, 1) for dy in (-1, 1)]
    for dz in (-sz / 2.0, sz / 2.0):
        for x, y in flat:
            pts.append((cx + c * x - s * y, cy + s * x + c * y, cz + dz))
    return np.array(pts)


def hull(points):
    """The convex hull of 2D points, counter-clockwise (Andrew's monotone chain)."""
    pts = sorted(set(map(tuple, points)))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def project(camera, pose, points):
    """Pixels of `points` (base_link) the camera has in front of it; and its distance to their centre."""
    inv = np.linalg.inv(pose)
    local = (inv[:3, :3] @ points.T).T + inv[:3, 3]
    front = local[local[:, 2] > camera.near]
    if not len(front):
        return [], None
    u = camera.fx * front[:, 0] / front[:, 2] + camera.cx
    v = camera.fy * front[:, 1] / front[:, 2] + camera.cy
    centre = local.mean(axis=0)
    return list(zip(u.tolist(), v.tolist())), float(np.linalg.norm(centre))


def in_picture(camera, outline):
    if not outline:
        return False
    us, vs = zip(*outline)
    return max(us) >= 0 and min(us) <= camera.width and max(vs) >= 0 and min(vs) <= camera.height


def things_in_view(camera, pose, state):
    """(name, kind, outline, distance) for each thing of a SceneState the camera shows."""
    out = []
    for i, name in enumerate(state.names):
        if i < len(state.visible) and not state.visible[i]:
            continue
        c, sz = state.centres[i], state.sizes[i]
        pts = box_points((c.x, c.y, c.z), (sz.x, sz.y, sz.z),
                         state.yaws[i] if i < len(state.yaws) else 0.0,
                         state.shapes[i] if i < len(state.shapes) else 'box')
        pixels, distance = project(camera, pose, pts)
        outline = hull(pixels)
        if in_picture(camera, outline):
            kind = 'object' if state.kinds[i] == 'block' else 'place'
            out.append((name, kind, outline, distance))
    return out


def tags_in_view(camera, pose, state):
    """(tag, corners, side_px, centre) for each tagged thing the camera reads.

    `corners` are the box round its outline, top-left, top-right,
    bottom-right, bottom-left, as a printed tag's are; `centre` is the
    thing's centre in the camera's optical frame, metres.
    """
    out = []
    tags = getattr(state, 'tags', ())
    inv = np.linalg.inv(pose)
    for i, name in enumerate(state.names):
        tag = int(tags[i]) if i < len(tags) else NO_TAG
        if tag == NO_TAG:
            continue
        c, sz = state.centres[i], state.sizes[i]
        pts = box_points((c.x, c.y, c.z), (sz.x, sz.y, sz.z),
                         state.yaws[i] if i < len(state.yaws) else 0.0,
                         state.shapes[i] if i < len(state.shapes) else 'box')
        local = (inv[:3, :3] @ pts.T).T + inv[:3, 3]
        if (local[:, 2] <= camera.near).any():
            continue
        pixels, _ = project(camera, pose, pts)
        us, vs = zip(*pixels)
        left, right, top, bottom = min(us), max(us), min(vs), max(vs)
        if left < 0 or top < 0 or right > camera.width or bottom > camera.height:
            continue
        if min(right - left, bottom - top) < MIN_TAG_SHARE * camera.width:
            continue
        corners = ((left, top), (right, top), (right, bottom), (left, bottom))
        side = ((right - left) + (bottom - top)) / 2.0
        centre = inv[:3, :3] @ np.array([c.x, c.y, c.z]) + inv[:3, 3]
        out.append((tag, corners, side, tuple(float(v) for v in centre)))
    return sorted(out, key=lambda found: found[0])


class SimViewObjects(Node):

    def __init__(self):
        super().__init__('sim_view_objects')
        from arm_interfaces.msg import (ObjectInView, ObjectsInView, SceneState,
                                        TagDetection, TagDetections)
        from sensor_msgs.msg import JointState
        self._view_msg, self._item_msg = ObjectsInView, ObjectInView
        self._tags_msg, self._tag_msg = TagDetections, TagDetection
        urdf = self.declare_parameter('robot_description', '').value
        self._kinematics = sim_scenes.Kinematics(urdf)
        self._cameras = [c for c in cameras_from_urdf(urdf)
                         if self._kinematics.has_link(c.frame)]
        self._pubs = {c.id: self.create_publisher(ObjectsInView, f'/cameras/{c.id}/objects', 1)
                      for c in self._cameras}
        # Depth 1 and reliable, as tag_detector's own (arm_vision).
        self._tag_pubs = {c.id: self.create_publisher(TagDetections, f'/cameras/{c.id}/tags', 1)
                          for c in self._cameras}
        self._positions = {}
        self._state = None
        self._showing = False
        self.create_subscription(JointState, '/joint_states',
                                 lambda m: self._positions.update(zip(m.name, m.position)),
                                 qos_profile_sensor_data)
        self.create_subscription(SceneState, STATE_TOPIC, self._on_state, 10)
        self.create_timer(1.0 / RATE_HZ, self._tick)
        self.get_logger().info(
            f'{len(self._cameras)} views: {", ".join(c.id for c in self._cameras)}')

    def _on_state(self, msg):
        self._state = msg if msg.names else None

    def _tick(self):
        if self._state is None:
            if self._showing:
                for c in self._cameras:
                    self._pubs[c.id].publish(self._view(c, []))
                    self._tag_pubs[c.id].publish(self._tags(c, []))
                self._showing = False
            return
        self._showing = True
        for c in self._cameras:
            pose = self._kinematics.link_pose(c.frame, self._positions)
            self._pubs[c.id].publish(self._view(c, things_in_view(c, pose, self._state)))
            self._tag_pubs[c.id].publish(self._tags(c, tags_in_view(c, pose, self._state)))

    def _view(self, camera, things):
        msg = self._view_msg()
        msg.header.frame_id = camera.frame
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.width, msg.height = camera.width, camera.height
        for name, kind, outline, distance in things:
            item = self._item_msg(name=name, kind=kind, distance=float(distance or 0.0))
            item.xs = [float(u) for u, _ in outline]
            item.ys = [float(v) for _, v in outline]
            msg.objects.append(item)
        return msg

    def _tags(self, camera, found):
        msg = self._tags_msg()
        msg.header.frame_id = camera.frame
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.width, msg.height = camera.width, camera.height
        for tag, corners, side, centre in found:
            item = self._tag_msg(id=int(tag), side_px=float(side), has_pose=True)
            item.corners_x = [float(u) for u, _ in corners]
            item.corners_y = [float(v) for _, v in corners]
            item.pose.position.x, item.pose.position.y, item.pose.position.z = centre
            item.pose.orientation.w = 1.0
            msg.tags.append(item)
        return msg


def main(args=None):
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)
    stopping = []
    signal.signal(signal.SIGINT, lambda *_: stopping.append(1))
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    node = SimViewObjects()
    try:
        while not stopping and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.1)
    except ExternalShutdownException:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    sys.exit(main())
