"""The radar and the sound finder, published as cameras (D-064).

    ros2 run arm_station object_radar

Draws radar/draw.py's two pictures from what the sound node hears
(/station/sound/heard) and publishes each on the camera contract
(station-contracts.md section 5), as arm_lidar's slice_view does: the
cameras window needs nothing new, only their entries in cameras.yaml,
`source: render`. Each is there twice, so it sits beside the views being
flown: `radar` and `sound_finder` among the CAMERAS, `sim_radar` and
`sim_sound_finder` among the SIMULATION views, the same picture in both.

**LIVE ONLY WHILE SOMETHING SAYS WHERE THINGS ARE.** camera_info, which
liveness is judged from, goes out only while /objects is arriving: the
twin's sim_objects on the screen arm, arm_vision's tag_objects on the real
arm. With neither, the tiles read STANDBY like an unplugged camera, and a
SIMULATION side with no twin still says it is starting the simulation.

**DRAWN ONLY WHILE WATCHED**: a picture is made only while some tile
subscribes to it, and once for both of its ids.

Names: a scanned object's from the teachers' objects (read only, file by
file, never through the store), else arm_vision's tags.yaml, else "Tag N".
The walls, and so how far the radar reaches: arm_description's
enclosure.yaml, read once at start.
"""

import json
from pathlib import Path
import signal
import sys
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import QoSProfile
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import CameraInfo, Image

from arm_interfaces.msg import HeardObjects, SceneObjects
from arm_station.missions.store import data_root
from arm_station.radar import draw
from arm_station.sound.node import HEARD_TOPIC, NO_CARD, OBJECTS_TOPIC

RADAR, FINDER = 'radar', 'finder'
# Camera id -> which picture. The ids are cameras.yaml's (test_radar.py).
VIEWS = {'radar': RADAR, 'sim_radar': RADAR,
         'sound_finder': FINDER, 'sim_sound_finder': FINDER}
RATE_HZ = 10.0
# /objects quiet this long: nothing says where things are, STANDBY.
OBJECTS_STALE_S = 2.0
NAMES_REREAD_S = 5.0


def read_names(root, base=None) -> dict:
    """Tag -> name: tags.yaml's (`base`), then the teachers' objects over them."""
    from arm_station.objects import model
    from arm_station.objects.store import OBJECT_FILE, OBJECTS_DIR
    names = dict(base or {})
    try:
        entries = sorted((Path(root) / OBJECTS_DIR).iterdir())
    except OSError:
        return names
    for entry in entries:
        if not entry.is_dir() or not entry.name.startswith('tag_'):
            continue
        try:
            obj = model.from_dict(json.loads((entry / OBJECT_FILE).read_text(encoding='utf-8')))
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        names[obj.tag] = obj.name
    return names


def enclosure_walls(path=None):
    """enclosure.yaml's walls as draw.radar takes them; draw.WALLS if it cannot be read."""
    from arm_station.blocks import picture
    if path is None:
        try:
            from ament_index_python.packages import get_package_share_directory
            path = get_package_share_directory('arm_description') + '/config/enclosure.yaml'
        except (ImportError, LookupError):   # no ament, or PackageNotFoundError
            return draw.WALLS
    box = picture.read_enclosure(path)
    if box is None:
        return draw.WALLS
    lo, hi = box
    return (lo[0], lo[1]), (hi[0], hi[1])


def name_of(tag, names) -> str:
    name = names.get(tag)
    return name.strip() if name and name.strip() else f'Tag {tag}'


def seen_from(msg, names) -> list:
    """draw.Seen for every object in an arm_interfaces/HeardObjects."""
    return [draw.Seen(tag=int(o.tag), name=name_of(int(o.tag), names),
                      position=(o.position.x, o.position.y, o.position.z) if o.placed else None,
                      scanned=bool(o.scanned), has_sound=bool(o.has_sound),
                      volume=float(o.volume), clarity=float(o.clarity),
                      in_view=bool(o.in_view))
            for o in msg.objects]


def image_msg(img, header) -> Image:
    out = Image()
    out.header = header
    out.height, out.width = int(img.shape[0]), int(img.shape[1])
    out.encoding = 'rgb8'
    out.step = out.width * 3
    out.data = img.tobytes()
    return out


class ObjectRadar(Node):

    def __init__(self, root=None, base_names=None, clock=time.monotonic, enclosure_file=None):
        """`root` is the data folder; `base_names` tags.yaml's (loaded when None)."""
        super().__init__('object_radar')
        self._root = root or data_root()
        self._walls = enclosure_walls(enclosure_file)
        if base_names is None:
            from arm_station.cameras import tags as tag_views
            base_names = tag_views.load_names()
        self._base_names = dict(base_names)
        self._names, self._names_read = {}, None
        self._now = clock
        self._heard = None
        self._objects_at = None
        self._images, self._infos = {}, {}
        for camera_id in VIEWS:
            base = f'/cameras/{camera_id}/'
            self._images[camera_id] = self.create_publisher(Image, base + 'image_raw', 5)
            self._infos[camera_id] = self.create_publisher(CameraInfo, base + 'camera_info', 5)
        self.create_subscription(HeardObjects, HEARD_TOPIC, self._on_heard, QoSProfile(depth=1))
        self.create_subscription(SceneObjects, OBJECTS_TOPIC, self._on_objects,
                                 QoSProfile(depth=1))
        self.create_timer(1.0 / RATE_HZ, self.tick)
        self.get_logger().info(f'object radar: {", ".join(VIEWS)}')

    def _on_heard(self, msg) -> None:
        self._heard = msg

    def _on_objects(self, _msg) -> None:
        self._objects_at = self._now()

    @property
    def live(self) -> bool:
        return (self._heard is not None and self._objects_at is not None
                and self._now() - self._objects_at < OBJECTS_STALE_S)

    def pictures(self, now=None) -> dict:
        """The radar and the finder as they stand: {RADAR: img, FINDER: img}."""
        now = self._now() if now is None else now
        if self._names_read is None or now - self._names_read > NAMES_REREAD_S:
            self._names = read_names(self._root, self._base_names)
            self._names_read = now
        msg = self._heard
        things = seen_from(msg, self._names)
        facing = float(msg.facing) if msg.facing_known else None
        tool = (msg.tool.x, msg.tool.y, msg.tool.z) if msg.tool_known else None
        card = int(msg.card) if msg.card != NO_CARD else None
        return {RADAR: lambda: draw.radar(things, facing, tool, now, card, msg.muted,
                                          walls=self._walls),
                FINDER: lambda: draw.finder(things, facing, msg.static_volume, now, card,
                                            msg.muted)}

    def tick(self) -> None:
        if not self.live:
            return
        stamp = self.get_clock().now().to_msg()
        makers = self.pictures()
        drawn = {}
        for camera_id, kind in VIEWS.items():
            info = CameraInfo()
            info.header.stamp = stamp
            info.header.frame_id = f'{camera_id}_optical_frame'
            info.width, info.height = draw.WIDTH, draw.HEIGHT
            self._infos[camera_id].publish(info)
            if self._images[camera_id].get_subscription_count() == 0:
                continue
            if kind not in drawn:
                drawn[kind] = makers[kind]()
            self._images[camera_id].publish(image_msg(drawn[kind], info.header))


def main(args=None):
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)
    stopping = []
    signal.signal(signal.SIGINT, lambda *_: stopping.append(1))
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    node = ObjectRadar()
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
