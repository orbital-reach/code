"""The camera list, and how live each one is.

No Qt and no rclpy. Reads `arm_description/config/cameras/cameras.yaml` -
which is the single source of truth for what cameras exist - and turns it
into `Camera` records with the topic names contracts section 5 specifies.
Nothing here or in `ui/` ever spells a topic out by hand.

This is the fourth thing the station reads out of another package's share
directory, after the joy contract. Same rule applies, and it is why
`test_camera_registry.py` asserts on the file rather than trusting it:
a config left out of an install is simply absent, the source tree keeps
working, and only a real run on the Pi fails.

**Liveness comes from `camera_info`, not from images.** Same publisher, same
rate, ~200 bytes, and no JPEG decode cost on the Pi - which matters because
the station may be watching four of these at once on a board that is already
short of headroom. A camera whose images stall while its info keeps arriving
is a rendering problem, not a dead camera, and `Liveness` keeps those apart
so the window can say different things about them.
"""

from dataclasses import dataclass
from pathlib import Path

import yaml

REGISTRY_PACKAGE = 'arm_description'
REGISTRY_RELATIVE = Path('config') / 'cameras' / 'cameras.yaml'

SOURCE_SIM = 'sim'
SOURCE_USB = 'usb'
SOURCE_NET = 'net'
# Drawn by a node from other topics, not seen through a lens: the lidar's
# views (arm_lidar, docs/lidar.md). Nothing here treats it differently;
# it says where the picture comes from to whoever reads cameras.yaml.
SOURCE_RENDER = 'render'
SOURCES = (SOURCE_SIM, SOURCE_USB, SOURCE_NET, SOURCE_RENDER)

# Which topic actually carries this camera's pictures.
#
# PER CAMERA, AND ORTHOGONAL TO source, because a fleet is mixed in practice:
# the wrist camera is bridged out of Gazebo as a raw Image on the same day the
# enclosure cameras arrive from the capture Pi as JPEG, and those two have no
# reason to agree. It is also the field that lets the cameras themselves be
# swapped later without touching code - a module that only does MJPEG and one
# that only does YUYV can sit in the same registry.
#
# DECLARED, NOT SNIFFED. Subscribing to both and taking whichever arrives
# would double every subscription and, worse, make a black tile
# undiagnosable: "the registry says compressed and nothing publishes there"
# is an answer, "the station is quietly listening to both" is not.
#
# The same field picks the driver's capture mode in arm_bringup's
# cameras.launch.py, so producer and consumer cannot disagree about it.
TRANSPORT_RAW = 'raw'
TRANSPORT_COMPRESSED = 'compressed'
TRANSPORTS = (TRANSPORT_RAW, TRANSPORT_COMPRESSED)

# Which side of the cameras window's switch a camera is on.
#
# `cameras` is the exhibit's own cameras - real ones, and the sim stand-ins for
# real ones that are not mounted yet. `simulation` is views that only exist
# inside Gazebo: the enclosure's top corners, a camera straight above the
# arm, a second copy of the wrist camera. They are for looking at the
# simulated arm, not for standing in for hardware - real corner cameras
# (2026-11-05) are `cameras` with ids of their own.
#
# A SEPARATE ID PER VIEW, never a second source for an existing id. The sim
# runs on the OptiPlex, which shares its ROS domain with the camera Pi, so a
# sim view published as /cameras/overhead/* would interleave its frames with
# the real overhead camera's on the one topic.
#
# `lidar` is what the lidar has measured (D-054): the cloud, drawn from where
# the simulation views look, and the slice it sees now, all pictures a node
# draws (`source: render`). The same whether the scans come from the real
# lidar or the twin's simulated one.
GROUP_CAMERAS = 'cameras'
GROUP_SIMULATION = 'simulation'
GROUP_LIDAR = 'lidar'
GROUPS = (GROUP_CAMERAS, GROUP_SIMULATION, GROUP_LIDAR)

# Ids become topic names and frame ids, so they have to be plain.
ID_CHARS = set('abcdefghijklmnopqrstuvwxyz0123456789_')

# How long without a camera_info before a camera is called stale. Generous on
# purpose: the sim renders at 10 Hz, and a Pi under load misses frames without
# anything being wrong. STANDBY has to mean "this feed is gone", not "the Pi
# was busy" - a child cannot tell those apart, so the station must.
STALE_AFTER_S = 1.5

# Where USB cameras are bound from. Never /dev/videoN: the numbering is not
# stable across boots and Arducams share serial numbers.
PORT_PATH_PREFIX = '/dev/v4l/by-path/'

# Which machine a usb camera is plugged into (D-071). `pi` (the default) is
# the camera Pi, whose arm-cameras service starts it through arm_bringup's
# cameras.launch.py; `jetson` is the arm's Jetson, where no ROS runs, and
# arm_hardware's jetson_cameras relays it from the station host. `pi3` is
# the second camera Pi, `orbitalreach-pi3` (D-077; that board retired
# 2026-12-08 with no camera, and the host stays), run the same way as the
# first: each camera Pi's ros.env names its own host as ARM_CAMERA_HOST
# (`pi` when unset), and its service starts only the cameras with that
# host. A port_path is the by-path name on THAT machine. Where it is
# plugged in changes nothing downstream: the topics are the contract's
# either way.
HOST_PI = 'pi'
HOST_PI3 = 'pi3'
HOST_JETSON = 'jetson'
HOSTS = (HOST_PI, HOST_PI3, HOST_JETSON)


class RegistryError(RuntimeError):
    """cameras.yaml is missing, unreadable, or says something impossible."""


@dataclass(frozen=True)
class Camera:
    """One camera, and the topics it publishes on."""

    id: str
    label: str
    source: str = SOURCE_SIM
    port_path: str = ''
    transport: str = TRANSPORT_RAW
    description: str = ''
    group: str = GROUP_CAMERAS
    # A usb camera's own capture size, read by arm_bringup's cameras.launch.py
    # in place of the launch's one size. 0 means the launch's. The station
    # draws whatever size arrives; it checks these, it does not use them.
    image_width: int = 0
    image_height: int = 0
    # Which machine a usb camera is plugged into: HOST_PI, HOST_PI3 or
    # HOST_JETSON.
    host: str = HOST_PI

    @property
    def namespace(self) -> str:
        return f'/cameras/{self.id}'

    @property
    def image_topic(self) -> str:
        return f'{self.namespace}/image_raw'

    @property
    def compressed_topic(self) -> str:
        return f'{self.namespace}/image_raw/compressed'

    @property
    def info_topic(self) -> str:
        return f'{self.namespace}/camera_info'

    @property
    def subscribe_topic(self) -> str:
        """
        Return the topic the station actually takes pictures from.

        Contract section 5 names both image topics, but only one of them is
        guaranteed for any given camera: v4l2_camera publishes raw and no
        compressed at all, usb_cam in raw_mjpeg publishes compressed and no
        raw. Subscribing to the wrong one is silent - camera_info still
        arrives, so the tile reads WAITING forever rather than STANDBY, which
        says "coming back on its own" about a feed that never will.
        """
        if self.transport == TRANSPORT_COMPRESSED:
            return self.compressed_topic
        return self.image_topic

    @property
    def frame_id(self) -> str:
        return f'{self.id}_optical_frame'

    @property
    def device(self) -> str:
        """The full by-path device, or '' when this is not a USB camera."""
        if self.source != SOURCE_USB or not self.port_path:
            return ''
        if self.port_path.startswith('/'):
            return self.port_path
        return PORT_PATH_PREFIX + self.port_path


def registry_path(share_dir=None) -> Path:
    """Locate `cameras.yaml`, preferring an explicit share directory."""
    if share_dir is not None:
        return Path(share_dir) / REGISTRY_RELATIVE
    try:
        from ament_index_python.packages import get_package_share_directory
        share = get_package_share_directory(REGISTRY_PACKAGE)
    except Exception as error:                        # noqa: BLE001
        raise RegistryError(
            f'cannot find the {REGISTRY_PACKAGE} package: {error}') from error
    return Path(share) / REGISTRY_RELATIVE


def from_dict(data) -> tuple:
    """Parse the registry. Raises RegistryError listing every problem."""
    if not isinstance(data, dict):
        raise RegistryError('cameras.yaml is not a mapping')

    problems = []
    entries = data.get('cameras')
    if not isinstance(entries, list) or not entries:
        raise RegistryError('cameras.yaml lists no cameras')

    cameras, seen = [], set()
    for number, raw in enumerate(entries, start=1):
        where = f'camera {number}'
        if not isinstance(raw, dict):
            problems.append(f'{where}: not a mapping')
            continue

        camera_id = raw.get('id')
        if (not isinstance(camera_id, str) or not camera_id
                or set(camera_id) - ID_CHARS):
            problems.append(
                f'{where}: id {camera_id!r} must be lower_case_with_underscores')
            continue
        if camera_id in seen:
            problems.append(f'{where}: id {camera_id!r} is used twice')
            continue
        seen.add(camera_id)

        source = raw.get('source', SOURCE_SIM)
        if source not in SOURCES:
            problems.append(f'{camera_id}: unknown source {source!r}')

        transport = raw.get('transport', TRANSPORT_RAW)
        if transport not in TRANSPORTS:
            problems.append(
                f'{camera_id}: unknown transport {transport!r} - '
                f'one of {", ".join(TRANSPORTS)}')
        elif source == SOURCE_SIM and transport == TRANSPORT_COMPRESSED:
            # Gazebo's camera sensor emits gz.msgs.Image and the bridge turns
            # it into sensor_msgs/Image. There is no compressed Gazebo camera,
            # so this combination can never produce a picture. Failing at
            # parse beats failing at 3 a.m. in front of children.
            problems.append(
                f'{camera_id}: a sim camera cannot be {transport!r} - '
                'the Gazebo bridge only ever publishes raw images')

        group = raw.get('group', GROUP_CAMERAS)
        if group not in GROUPS:
            problems.append(
                f'{camera_id}: unknown group {group!r} - one of {", ".join(GROUPS)}')
        elif group == GROUP_SIMULATION and source not in (SOURCE_SIM, SOURCE_RENDER):
            # A simulation view is somewhere no camera is mounted. Pointing
            # one at hardware is a camera in the wrong group, and it would
            # vanish from the window whenever no simulator is running. A
            # drawing may stand there (D-064: the radar and the sound
            # finder beside the views being flown), so long as it, too, is
            # live only while the simulation is: theirs only while /objects
            # arrives, which on the screen arm only the twin sends.
            problems.append(
                f'{camera_id}: a {group!r} camera must be source sim or render, '
                f'not {source!r}')
        elif group == GROUP_LIDAR and source != SOURCE_RENDER:
            # The lidar's side is drawings of what it measured. A lens there
            # would be a camera in the wrong group.
            problems.append(
                f'{camera_id}: a {group!r} camera must be source render, not {source!r}')

        port_path = raw.get('port_path', '') or ''
        if source == SOURCE_USB and not port_path:
            problems.append(
                f'{camera_id}: a usb camera needs a port_path - bind by '
                f'{PORT_PATH_PREFIX}, never /dev/videoN')
        if port_path and '/dev/video' in port_path:
            problems.append(
                f'{camera_id}: port_path {port_path!r} is a device number, '
                f'which is not stable across boots')

        # A camera's own size, for a module the launch's one size does not
        # suit: the corner cameras have no 1600x1200, and their 4:3 modes are
        # crops (docs/camera-pipeline.md s7). Both or neither - half a size
        # is a typo - and only for usb, the one source a size here reaches.
        width, height = raw.get('image_width'), raw.get('image_height')
        size = (0, 0)
        if width is not None or height is not None:
            if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0
                       for v in (width, height)):
                problems.append(
                    f'{camera_id}: image_width and image_height must both be '
                    f'whole numbers above 0, not {width!r} and {height!r}')
            elif source != SOURCE_USB:
                problems.append(
                    f'{camera_id}: only a usb camera takes image_width and '
                    f'image_height, not a {source!r} one')
            else:
                size = (width, height)

        # Which machine it is plugged into (D-071). Only a usb camera is
        # plugged into anything, and one on the Jetson gives its own size:
        # its relay has no launch arguments or ros.env to take one from.
        host = raw.get('host', HOST_PI)
        if host not in HOSTS:
            problems.append(
                f'{camera_id}: unknown host {host!r} - one of {", ".join(HOSTS)}')
        elif host != HOST_PI and source != SOURCE_USB:
            problems.append(
                f'{camera_id}: only a usb camera takes a host, not a {source!r} one')
        elif host == HOST_JETSON and size == (0, 0):
            problems.append(
                f'{camera_id}: a camera on the Jetson needs its own image_width '
                'and image_height')

        cameras.append(Camera(
            id=camera_id,
            label=str(raw.get('label') or camera_id.replace('_', ' ').title()),
            source=source,
            port_path=str(port_path),
            transport=str(transport),
            description=str(raw.get('description', '')),
            group=str(group),
            image_width=size[0],
            image_height=size[1],
            host=str(host),
        ))

    if problems:
        raise RegistryError('; '.join(problems))
    return tuple(cameras)


def load(share_dir=None) -> tuple:
    """Every camera the robot declares, in the order the file lists them."""
    path = registry_path(share_dir)
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
    except FileNotFoundError as error:
        raise RegistryError(
            f'{path} is missing. arm_description must be built and '
            f'installed.') from error
    except (OSError, yaml.YAMLError) as error:
        raise RegistryError(f'{path} cannot be read: {error}') from error
    return from_dict(data)


class Liveness:
    """Which cameras are currently publishing, judged from `camera_info`.

    Deliberately clock-injected rather than reading the wall clock itself, so
    a test can step time instead of sleeping through `STALE_AFTER_S`.
    """

    def __init__(self, cameras, clock=None, stale_after=STALE_AFTER_S):
        import time
        self._clock = clock or time.monotonic
        self._stale_after = float(stale_after)
        self._last_info = {}
        self._last_image = {}
        self._ids = tuple(camera.id for camera in cameras)

    def saw_info(self, camera_id: str) -> None:
        self._last_info[camera_id] = self._clock()

    def saw_image(self, camera_id: str) -> None:
        self._last_image[camera_id] = self._clock()

    def age(self, camera_id: str):
        """Seconds since this camera's last `camera_info`, or None if never."""
        stamp = self._last_info.get(camera_id)
        return None if stamp is None else self._clock() - stamp

    def is_live(self, camera_id: str) -> bool:
        age = self.age(camera_id)
        return age is not None and age <= self._stale_after

    def is_stalled(self, camera_id: str) -> bool:
        """Info is arriving but pictures are not - a rendering problem.

        Worth keeping separate from dead: the feed is coming back on its own,
        and telling a child STANDBY for it would be wrong.
        """
        if not self.is_live(camera_id):
            return False
        stamp = self._last_image.get(camera_id)
        if stamp is None:
            return True
        return (self._clock() - stamp) > self._stale_after

    def live_ids(self) -> list:
        return [camera_id for camera_id in self._ids if self.is_live(camera_id)]
