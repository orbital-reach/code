"""
The ARM VIEW drawn, for Station Lite: what the station's RViz shows, with QPainter. D-069.

On the station the ARM VIEW is the real rviz2, adopted into the panel
(arm_station's ui/rviz_view.py, D-018), with arm_description's
`rviz/station_arm.rviz`. Lite reads that same file and draws what it says:

- **the view**: its Orbit camera (focal point, distance, yaw, pitch) and
  its background;
- **the RobotModel**: the description from `/robot_description`, each
  link where `/joint_states` puts it;
- **every enabled MarkerArray display**, on its topic with its own QoS:
  the enclosure's walls, teleop's control frame, the starfield, the
  objects tags stand for, and the rest, in each marker's frame, a link of
  the arm or a frame on `/tf` (teleop broadcasts its control frame there);
- **the open mission's scene**, which the station shows only in its
  cameras' SIMULATION views: Lite has no camera views (the user,
  2026-11-28: "the only view i want of the arm is the 3d view (this is
  also where all the mission objects should be seen too"), so the scene
  player's world is drawn here, as scene_view.py gives it to the twin's
  cameras: its sky and ground, scenery, platforms and blocks, and the
  goal's done light, but not its walls (the enclosure's markers are drawn
  already). A scene with a sky of its own (the Moon's black, Mars's
  dust, the launch pad's blue) takes the starfield's place (STARFIELD),
  as the user asked on 2026-11-28: "the moon base builder one does not
  generate moon scenery -- still shows in space". Where a scene is
  drawn, the bridge's plain box for each of its things (OBJECT_BODIES) is
  not: it would stand in the same place as the thing itself. Their names
  and PATH's discs are still drawn.

The drawing is view3d's. Marker types drawn: CUBE, SPHERE, CYLINDER, ARROW
(by points or by pose), POINTS, TEXT_VIEW_FACING, CUBE_LIST, SPHERE_LIST.
Not drawn, said once in the log: LINE_STRIP, LINE_LIST, TRIANGLE_LIST and
MESH_RESOURCE.

**It paces itself.** A scene's scenery can cost a picture several times
the arm's (2026-11-28, the dev laptop, 560 x 420: the arm alone 12 ms,
Moon Base Builder 38-42 ms in two runs, after its still parts were made
once and merged, scene_view.SceneItems, and triangles off the picture
left out, view3d; 97 ms before). At 0.4, about ten pictures a second
there while the arm moves. So after each picture the next
waits until drawing has taken at most BUSY_SHARE of the GUI thread's time,
and never comes sooner than REDRAW_HZ: a slow laptop gets fewer pictures,
and a window that still answers (docs/station-lite.md s1: Lite works out
for itself what a slow laptop needs).

Two halves, because ROS runs on Lite's robot-side thread and drawing on
the GUI's: `ViewSource`, a node that keeps what it last heard behind a
lock, and `DrawnArmView`, the widget, which redraws when that changed. A
left drag turns the view and the wheel brings it nearer, as RViz's Orbit.
"""

import math
import threading
import time

import numpy as np
from PyQt5.QtCore import pyqtSignal, QTimer
from PyQt5.QtGui import QPainter
from PyQt5.QtWidgets import QSizePolicy, QWidget
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from tf2_msgs.msg import TFMessage
from visualization_msgs.msg import Marker, MarkerArray
import yaml

from station_lite import robot_view, scene_view, view3d

CONFIG = ('rviz', 'station_arm.rviz')
FIXED_FRAME = 'base_link'
REDRAW_HZ = 30
BUSY_SHARE = 0.4           # the most of the GUI thread's time the view's drawing may take
VFOV = math.pi / 4.0             # RViz's camera: 45 degrees top to bottom
STAR_PIXELS = 2.0
MOST_IN_A_LIST = 400
# arm_station's ros/object_markers.py: the topic and namespace of each thing's own box.
OBJECT_BODIES = ('/station/objects/markers', 'objects')
# arm_station's ros/starfield.py: the ARM VIEW's own stars, behind a scene with no sky.
STARFIELD = '/station/starfield'


class ViewConfig:
    """What station_arm.rviz says: the Orbit view, the background, the marker topics."""

    def __init__(self, path):
        data = yaml.safe_load(open(path, encoding='utf-8'))['Visualization Manager']
        view = data['Views']['Current']
        focal = view.get('Focal Point', {})
        self.focal = (float(focal.get('X', 0)), float(focal.get('Y', 0)), float(focal.get('Z', 0)))
        self.distance = float(view.get('Distance', 1.0))
        self.yaw = float(view.get('Yaw', 0.785))
        self.pitch = float(view.get('Pitch', 0.785))
        colour = str(data['Global Options'].get('Background Color', '48; 48; 48'))
        self.background = tuple(float(v) / 255.0 for v in colour.split(';'))
        self.topics = []           # (topic, QoSProfile)
        for display in data['Displays']:
            if display.get('Class') == 'rviz_default_plugins/MarkerArray' \
                    and display.get('Enabled'):
                topic = display['Topic']
                self.topics.append((topic['Value'], _qos(topic)))


def _qos(topic):
    return QoSProfile(
        depth=int(topic.get('Depth', 5)),
        durability=(DurabilityPolicy.TRANSIENT_LOCAL
                    if topic.get('Durability Policy') == 'Transient Local'
                    else DurabilityPolicy.VOLATILE),
        reliability=(ReliabilityPolicy.BEST_EFFORT
                     if topic.get('Reliability Policy') == 'Best Effort'
                     else ReliabilityPolicy.RELIABLE))


LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)


class ViewSource(Node):
    """Hears what the ARM VIEW draws; `snapshot()` hands it to the GUI thread."""

    def __init__(self, config: ViewConfig):
        super().__init__('arm_view')
        self.config = config
        self._lock = threading.Lock()
        self.generation = 0
        self._description = None
        self._positions = {}
        self._tf = {}              # child -> (parent, 4 x 4)
        self._markers = {}         # (topic, ns, id) -> Marker
        self.create_subscription(String, '/robot_description', self._on_description,
                                 QoSProfile(depth=5, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.create_subscription(JointState, '/joint_states', self._on_states, 10)
        self.create_subscription(TFMessage, '/tf', self._on_tf, 100)
        self.create_subscription(TFMessage, '/tf_static', self._on_tf, LATCHED)
        for topic, qos in config.topics:
            self.create_subscription(MarkerArray, topic,
                                     lambda msg, t=topic: self._on_markers(t, msg), qos)

    def _changed(self):
        self.generation += 1

    def _on_description(self, msg):
        with self._lock:
            self._description = msg.data
            self._changed()

    def _on_states(self, msg):
        with self._lock:
            self._positions.update(zip(msg.name, msg.position))
            self._changed()

    def _on_tf(self, msg):
        with self._lock:
            for t in msg.transforms:
                self._tf[t.child_frame_id] = (t.header.frame_id, _transform(t.transform))
            self._changed()

    def _on_markers(self, topic, msg):
        with self._lock:
            for marker in msg.markers:
                if marker.action == Marker.DELETEALL:
                    for key in [k for k in self._markers if k[0] == topic]:
                        del self._markers[key]
                elif marker.action == Marker.DELETE:
                    self._markers.pop((topic, marker.ns, marker.id), None)
                else:
                    self._markers[(topic, marker.ns, marker.id)] = marker
            self._changed()

    def snapshot(self):
        """(description, joint positions, tf, [((topic, ns, id), marker)]): copies, any thread."""
        with self._lock:
            return (self._description, dict(self._positions), dict(self._tf),
                    list(self._markers.items()))


def _transform(t):
    q = (t.rotation.x, t.rotation.y, t.rotation.z, t.rotation.w)
    return _pose_matrix((t.translation.x, t.translation.y, t.translation.z), q)


def _pose_matrix(xyz, q):
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    out = np.eye(4)
    out[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                   [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                   [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    out[:3, 3] = xyz
    return out


def _marker_pose(marker):
    p, o = marker.pose.position, marker.pose.orientation
    if (o.x, o.y, o.z, o.w) == (0.0, 0.0, 0.0, 0.0):
        o_q = (0.0, 0.0, 0.0, 1.0)
    else:
        o_q = (o.x, o.y, o.z, o.w)
    return _pose_matrix((p.x, p.y, p.z), o_q)


class Frames:
    """Where a frame is in the fixed frame: the arm's links by FK, the rest by /tf."""

    def __init__(self, links: dict, tf: dict):
        self._links, self._tf, self._found = links, tf, {}

    def pose(self, frame):
        frame = frame.lstrip('/') or FIXED_FRAME
        if frame in self._links:
            return self._links[frame]
        if frame in self._found:
            return self._found[frame]
        pose, seen, here = np.eye(4), set(), frame
        while here not in self._links and here != FIXED_FRAME:
            if here in seen or here not in self._tf:
                self._found[frame] = None
                return None
            seen.add(here)
            parent, step = self._tf[here]
            pose = step @ pose
            here = parent.lstrip('/')
        pose = (self._links[here] if here in self._links else np.eye(4)) @ pose
        self._found[frame] = pose
        return pose


def _rgba(marker, index=None):
    if index is not None and len(marker.colors) > index:
        c = marker.colors[index]
    else:
        c = marker.color
    return (float(c.r), float(c.g), float(c.b), float(c.a))


def marker_drawing(marker, frames: Frames, unknown: set):
    """(items, points, texts) for one marker, in the fixed frame; () where it cannot be."""
    base = frames.pose(marker.header.frame_id)
    if base is None:
        return [], [], []
    pose = base @ _marker_pose(marker)
    s = marker.scale
    kind = marker.type
    if kind == Marker.CUBE:
        return [view3d.Item(view3d.box((s.x, s.y, s.z)), pose, _rgba(marker))], [], []
    if kind == Marker.SPHERE:
        mesh = view3d.sphere(0.5).scaled((s.x, s.y, s.z))
        return [view3d.Item(mesh, pose, _rgba(marker))], [], []
    if kind == Marker.CYLINDER:
        mesh = view3d.cylinder(0.5, 1.0).scaled((s.x, s.y, s.z))
        return [view3d.Item(mesh, pose, _rgba(marker))], [], []
    if kind == Marker.ARROW:
        if len(marker.points) >= 2:
            a = np.array([marker.points[0].x, marker.points[0].y, marker.points[0].z])
            b = np.array([marker.points[1].x, marker.points[1].y, marker.points[1].z])
            length = float(np.linalg.norm(b - a))
            if length < 1e-9:
                return [], [], []
            mesh = view3d.arrow(length, s.x, s.y, s.z or None)
            along = view3d.look_at(a, b)          # x along the arrow
            turn = np.eye(4)
            turn[:3, :3] = along[:3, :3] @ np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], float)
            turn[:3, 3] = a
            return [view3d.Item(mesh, base @ turn, _rgba(marker))], [], []
        mesh = view3d.arrow(s.x, s.y, s.z)        # along x: length, shaft, head, as RViz's
        turn = np.eye(4)
        turn[:3, :3] = [[0, 0, 1], [0, 1, 0], [-1, 0, 0]]
        return [view3d.Item(mesh, pose @ turn, _rgba(marker))], [], []
    if kind == Marker.POINTS:
        xyz = np.array([[p.x, p.y, p.z] for p in marker.points]).reshape(-1, 3)
        world = xyz @ pose[:3, :3].T + pose[:3, 3]
        return [], [(world, _rgba(marker, 0), STAR_PIXELS)], []
    if kind == Marker.TEXT_VIEW_FACING:
        return [], [], [(pose[:3, 3], marker.text, s.z, _rgba(marker))]
    if kind in (Marker.CUBE_LIST, Marker.SPHERE_LIST):
        shape = (view3d.box((s.x, s.y, s.z)) if kind == Marker.CUBE_LIST
                 else view3d.sphere(0.5, rows=4, cols=6).scaled((s.x, s.y, s.z)))
        out = []
        for i, p in enumerate(marker.points[:MOST_IN_A_LIST]):
            out.append(view3d.Item(shape, pose @ _pose_matrix((p.x, p.y, p.z), (0, 0, 0, 1)),
                                   _rgba(marker, i)))
        return out, [], []
    unknown.add(kind)
    return [], [], []


class DrawnArmView(QWidget):
    """The ARM VIEW's body in Lite: EmbeddedRvizView's place and calls, drawn by view3d."""

    state_changed = pyqtSignal(str)

    def __init__(self, source: ViewSource, scene=None, parent=None):
        super().__init__(parent)
        self.setObjectName('drawnArmView')
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(120, 90)
        self._source = source
        self._scene = scene        # scene_player.ScenePlayer, or None
        self._scene_made = scene_view.SceneItems()
        self._world = None
        self._scene_items = []
        config = source.config
        self.yaw, self.pitch, self.distance = config.yaw, config.pitch, config.distance
        self._model, self._model_for = None, None
        self._seen = -1
        self._unknown, self._said = set(), set()
        self._drag = None
        self.last_picture = None
        self.draw_s = 0.0          # the last picture's cost
        self._next_s = 0.0         # no picture sooner than this (paintEvent)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._maybe_redraw)
        self._timer.start(int(1000 / REDRAW_HZ))
        self.state = 'running'

    # EmbeddedRvizView's calls (station_app: start on the first ready, shutdown at the end).
    @property
    def running(self) -> bool:
        return self._timer.isActive()

    def start(self, sim_time: bool = False) -> None:
        if not self._timer.isActive():
            self._timer.start(int(1000 / REDRAW_HZ))
        self.state_changed.emit('running')

    def shutdown(self) -> None:
        self._timer.stop()

    def _maybe_redraw(self):
        if (self._source.generation != self._seen and self.isVisible()
                and time.monotonic() >= self._next_s):
            self.update()

    def camera(self):
        aspect = max(self.width(), 1) / max(self.height(), 1)
        hfov = 2.0 * math.atan(math.tan(VFOV / 2.0) * aspect)
        return view3d.Camera.orbit(self._source.config.focal, self.distance,
                                   self.yaw, self.pitch, hfov=hfov)

    def scene(self):
        """(items, points, texts) as the view stands now."""
        self._seen = self._source.generation
        description, positions, tf, markers = self._source.snapshot()
        items, points, texts = [], [], []
        links = {}
        if description:
            if description != self._model_for:
                self._model, self._model_for = robot_view.RobotModel(description), description
            links = self._model.link_poses(positions)
            items += self._model.items(positions, links)
        world = self._scene.snapshot()[0] if self._scene is not None else None
        self._world = world
        if world is not None:
            try:
                self._scene_items = self._scene_made.items(world)
            except RuntimeError:        # a scene going up on the robot side: the last one
                pass
            items += self._scene_items
        frames = Frames(links, tf)
        sky = scene_view.has_sky(world)
        for (topic, ns, _id), marker in markers:
            if world is not None and (topic, ns) == OBJECT_BODIES:
                continue
            if sky and topic == STARFIELD:
                continue
            i, p, t = marker_drawing(marker, frames, self._unknown)
            items += i
            points += p
            texts += t
        for kind in self._unknown - self._said:
            self._said.add(kind)
            self._source.get_logger().warning(f'ARM VIEW: marker type {kind} is not drawn in Lite')
        return items, points, texts

    def paintEvent(self, _event):
        began = time.monotonic()
        items, points, texts = self.scene()
        painter = QPainter(self)
        camera = self.camera()
        light = scene_view.arm_view_light(self._world)
        self.last_picture = view3d.draw(
            painter, items, camera, self.width(), self.height(),
            background=self._source.config.background, points=points, texts=texts,
            lights=None if light is None else [(camera.pose[:3, 0], light[0])],
            ambient=None if light is None else light[1])
        painter.end()
        self.draw_s = time.monotonic() - began
        self._next_s = began + max(1.0 / REDRAW_HZ, self.draw_s / BUSY_SHARE)

    def mousePressEvent(self, event):
        self._drag = (event.pos(), self.yaw, self.pitch)

    def mouseMoveEvent(self, event):
        if self._drag is None:
            return
        start, yaw, pitch = self._drag
        delta = event.pos() - start
        self.yaw = yaw - delta.x() * 0.01
        self.pitch = min(1.55, max(-1.55, pitch + delta.y() * 0.01))
        self.update()

    def mouseReleaseEvent(self, _event):
        self._drag = None

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120.0
        self.distance = min(5.0, max(0.15, self.distance * (0.9 ** steps)))
        self.update()
