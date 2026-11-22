"""
The SIMULATION views, drawn: the twin's cameras, for Station Lite. D-069.

On the station the cameras window's SIMULATION side shows the twin's Gazebo
cameras, bridged to `/cameras/sim_*/image_raw` and `camera_info`, rendered
only while something subscribes (arm_station's bridge, `watch_group`). Lite
draws the same views with view3d and publishes them on the same topics, so
the cameras window shows them as it would Gazebo's, unchanged.

Each camera is a sensor in the twin's description that publishes a
`cameras/sim_*` topic, as twin.launch.xml bridges them: its link is where
it looks from (Gazebo's camera frame, x forward), and its horizontal field
of view, size, rate and clipping are the sensor's own. What each sees is
the twin's arm at /joint_states, its jaws stopped on a held block, and the
twin's world and the open mission's scene (scene_view.py,
scene_player.py).

It draws only while `running` (Lite's twin, twin.py, started by the
station's SIMULATION switch) and only the cameras something subscribes to,
as Gazebo does. And, unlike Gazebo, it spares a laptop:

- **A view that would look the same is not drawn again.** What a picture
  shows is the twin's joints and the scene's blocks; while neither moves,
  each watched camera sends its last picture again, already made, every
  RESEND_S. Not less often: the station's tile says WAITING, "a rendering
  problem", once its pictures are STALE_AFTER_S (1.5 s) old while its
  `camera_info` still comes (arm_station's cameras/registry.py,
  `is_stalled`). Seen on 2026-11-22, when this first sent the info alone.
- **At most MAX_PER_TICK pictures a tick**, taken in turn among the cameras
  whose view changed. One picture costs about 10 ms here (docs/station-lite.md
  s6), so six cameras at 10 a second would hold most of a core; two a tick
  is a fifth of one, and each of six tiles then changes about three times a
  second while the arm moves.
"""

import math
import time

import numpy as np
from rclpy.node import Node
from sensor_msgs.msg import CameraInfo, Image
from PyQt5.QtGui import QImage, QPainter

from station_lite import robot_view, scene_view, view3d

PREFIX = 'cameras/sim_'
MAX_PER_TICK = 2
RESEND_S = 0.5
# How finely joints and blocks are compared to decide that a view changed.
SAME_RAD = 1e-4
SAME_M = 1e-4


def cameras_of(twin_urdf: str) -> dict:
    """{camera id: (link, hfov, width, height, rate, near, far, optical frame)}."""
    import xml.etree.ElementTree as ET
    sensors = robot_view.hfov_of(twin_urdf)
    out = {}
    for gazebo in ET.fromstring(twin_urdf).findall('gazebo'):
        for sensor in gazebo.findall('sensor'):
            topic = sensor.findtext('topic', '')
            if sensor.get('type') == 'camera' and topic.startswith(PREFIX):
                camera_id = topic.split('/')[1]
                optical = sensor.findtext('camera/optical_frame_id', '')
                out[camera_id] = (gazebo.get('reference'),) + sensors[gazebo.get('reference')] \
                    + (optical,)
    return out


def info_msg(header, width, height, hfov) -> CameraInfo:
    focal = (width / 2.0) / math.tan(hfov / 2.0)
    out = CameraInfo()
    out.header = header
    out.width, out.height = width, height
    out.distortion_model = 'plumb_bob'
    out.d = [0.0] * 5
    out.k = [focal, 0.0, width / 2.0, 0.0, focal, height / 2.0, 0.0, 0.0, 1.0]
    out.r = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
    out.p = [focal, 0.0, width / 2.0, 0.0, 0.0, focal, height / 2.0, 0.0, 0.0, 0.0, 1.0, 0.0]
    return out


def image_msg(image: QImage, header) -> Image:
    out = Image()
    out.header = header
    out.width, out.height = image.width(), image.height()
    out.encoding = 'rgb8'
    out.step = image.bytesPerLine()
    out.data = image.constBits().asstring(image.sizeInBytes())
    return out


class SimCameras(Node):
    """Draws the twin's cameras while the SIMULATION views are watched."""

    def __init__(self, player, twin_urdf: str, enclosure_file, clock=time.perf_counter):
        super().__init__('twin_cameras')
        self.player = player
        self.model = robot_view.RobotModel(twin_urdf)
        self.cameras = cameras_of(twin_urdf)
        self.walls = scene_view.enclosure_items(enclosure_file)
        self.floor = scene_view.floor_items()
        self.running = False
        # Not `_clock`: rclpy's Node keeps its own clock under that name.
        self._timing = clock
        self.drawn = 0             # pictures published, for tests and the log
        self.draw_s = 0.0          # time spent drawing them
        self._shown = {}           # camera -> what its last picture showed
        self._last = {}            # camera -> (its last Image, when it was sent)
        self._turn = 0
        self._images, self._infos = {}, {}
        for camera_id in self.cameras:
            base = f'/cameras/{camera_id}/'
            self._images[camera_id] = self.create_publisher(Image, base + 'image_raw', 10)
            self._infos[camera_id] = self.create_publisher(CameraInfo, base + 'camera_info', 10)
        rate = max((c[4] for c in self.cameras.values()), default=10.0)
        self.create_timer(1.0 / rate, self.tick)
        self.get_logger().info(f'twin cameras: {", ".join(sorted(self.cameras))}, '
                               f'{rate:g} a second while watched')

    def watched(self) -> list:
        return [c for c in sorted(self.cameras)
                if self._images[c].get_subscription_count()
                or self._infos[c].get_subscription_count()]

    def scene_items(self):
        world, positions = self.player.snapshot()
        poses = self.model.link_poses(positions)
        items = (self.model.items(positions, poses) + self.floor
                 + scene_view.world_items(world, self.walls))
        return items, poses, scene_view.lights(world.scene if world is not None else None)

    def picture(self, camera_id, items=None, poses=None, lights=None) -> QImage:
        """One camera's view now, as an RGB888 QImage."""
        if items is None:
            items, poses, lights = self.scene_items()
        link, hfov, width, height, _rate, near, far, _optical = self.cameras[camera_id]
        image = QImage(width, height, QImage.Format_RGB888)
        painter = QPainter(image)
        view3d.draw(painter, items, view3d.Camera(poses[link], hfov=hfov, near=near, far=far),
                    width, height, background=scene_view.BACKGROUND, lights=lights,
                    ambient=scene_view.AMBIENT)
        painter.end()
        return image

    def showing(self):
        """What a picture would show now, compared coarsely: joints, blocks, the goal."""
        world, positions = self.player.snapshot()
        joints = tuple(sorted((k, round(v / SAME_RAD)) for k, v in positions.items()))
        if world is None:
            return joints, None
        blocks = tuple((name, tuple(np.round(b.pose[:3, :].ravel() / SAME_M).astype(int)))
                       for name, b in sorted(world.blocks.items()))
        return joints, (world.scene.name, blocks, world.goal_met)

    def tick(self):
        if not self.running:
            return
        wanted = self.watched()
        if not wanted:
            return
        now = self.showing()
        stale = [c for c in wanted if self._shown.get(c) != now]
        if stale:
            self._turn = (self._turn + 1) % len(stale)
            stale = (stale[self._turn:] + stale[:self._turn])[:MAX_PER_TICK]
        stamp = self.get_clock().now().to_msg()
        began = self._timing()
        items = None
        for camera_id in wanted:
            _link, hfov, width, height, _rate, _near, _far, optical = self.cameras[camera_id]
            header = Image().header
            header.stamp, header.frame_id = stamp, optical
            if camera_id in stale:
                if items is None:
                    items, poses, lights = self.scene_items()
                image = image_msg(self.picture(camera_id, items, poses, lights), header)
                self._images[camera_id].publish(image)
                self._last[camera_id] = (image, began)
                self._shown[camera_id] = now
                self.drawn += 1
            elif camera_id in self._last and began - self._last[camera_id][1] >= RESEND_S:
                image = self._last[camera_id][0]
                image.header = header
                self._images[camera_id].publish(image)
                self._last[camera_id] = (image, began)
            self._infos[camera_id].publish(info_msg(header, width, height, hfov))
        if items is not None:
            self.draw_s += self._timing() - began
