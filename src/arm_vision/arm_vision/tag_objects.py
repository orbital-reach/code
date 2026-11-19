#!/usr/bin/env python3
"""
Put the things whose printed tags the cameras see on /objects (D-053).

docs/assisted-mode.md s10. The assisted planner goes only to /objects
(arm_interfaces/SceneObjects, in base_link), and does not know who fills
it: the twin's truth on the screen arm (arm_gazebo's sim_objects.py), this
on the real arm. Each camera's tag_detector says where a tag is in that
camera's optical frame; TF says where the camera is; the tag's catalog entry
(config/tags.yaml, or a teacher's object.json) says what box it is on and
where on it (placement.py). Together, where the thing is.

**ONLY ON THE REAL ARM.** /station/arm/power (arm_power, latched) says
which arm the station flies: ON or ON_PARKED is the real one, and only
then does this publish; sim_objects publishes the rest of the time. Two
feeders at once would give the planner the twin's blocks and the real
ones by turns. `always: true` publishes regardless, for a rig with no
station.

**WHERE A CAMERA IS.** The arm camera is where TF says, since it follows
the joints (wrist_optical_frame, arm_description's camera mount). A fixed
camera, one that config/camera_places.yaml names, is not in the
description: its mount is loose and unmeasured (D-070, camera_place.py).
It has the place its name says, a ceiling corner or the middle of the
ceiling, with a wide error, and a thing it places is put inside the
enclosure's walls. Any other camera TF does not know is logged once and
its tags are not placed.

**A FIXED CAMERA LEARNS ITS PLACE** (D-074, camera_place.PlaceLearner):
while the real arm is flown, a tag a fixed camera sees that the arm camera
saw within PAIR_S, still, is a spot shared by the two, and each new spot
fits that camera's place again, finer the more spots and the wider apart.
Its things are still rough, and still only on /objects/vicinity, but less
rough. Nothing is written: each start learns afresh from the nominal place.

**THE BEST RECENT SIGHTING WINS, AND THE LAST ONE IS KEPT.** A new sighting
replaces the one held if it is as exact or more (`error_m`), or, from the
same camera, if the one held is older than fresh_s (0.5 s): close up, the
arm camera's estimate beats a distant one, which is the operator's "marker
position might become more accurate the closer the arm gets" (2026-10-29),
and teleop's legs follow a target that moves (ASSIST_REPLAN_SHIFT). A
rougher sighting from ANOTHER camera replaces an older, finer one only
when it says the thing has moved: it puts it further off than the two
errors together allow, or that camera has itself watched it move. A fixed
camera's place may be half a metre out, so it can seldom show the first;
but its own two sightings of a block are out by the same amount, and their
difference is good to the tag's own error. So a corner camera that still
sees a block where it was when the arm camera measured it leaves that
measurement alone, and one that sees it carried off takes over. A thing
out of sight keeps its last place for keep_s (300 s, ESTIMATED): the arm
hides it from the cameras as it reaches for it.

**A FIXED CAMERA'S THINGS STAY OFF /objects.** The planner takes a thing's
place as it comes, so /objects carries only what a camera TF knows has
placed (the arm camera), and those sightings alone decide what it says:
it is as it was before the fixed cameras had places. /objects/vicinity
carries every thing at its best-known place, however rough, in the same
message: a thing seen only by a fixed camera is there and not on
/objects, and one a fixed camera has watched carried off is at its new
rough place there while /objects still has its old exact one. The sound
node reads /objects/vicinity for what /objects has not placed, to pan its
sound (D-073), and assisted mode to look for such a thing with the arm
camera, never to go to it (D-075).

**WHAT A THING IS.** One with a box (tags.yaml's box_mm, or a teacher's 3D
model) is an `object`, which can be picked up, drawn as its model when it
has one. One without is a `place` the size of its printed tag with its
white margin, 2 mm high: the arm can go to it and put things on it, but
how tall it is nobody said, so it is never offered to be picked up.
"""
from dataclasses import dataclass
import math
import pathlib
import signal
import sys

from ament_index_python.packages import get_package_share_directory
from arm_interfaces.msg import SceneObject, SceneObjects, TagDetections
from arm_vision import camera_place as cp
from arm_vision import placement as place
from arm_vision import tags
from arm_vision.tag_detector import default_objects_dir
import numpy as np
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions
import rclpy.time
from std_msgs.msg import String
import yaml

OBJECTS_TOPIC = '/objects'
VICINITY_TOPIC = '/objects/vicinity'
POWER_TOPIC = '/station/arm/power'
# arm_station/power/arm_sequence.py's ON and ON_PARKED, which a test there
# holds these to: the states in which the station flies the real arm.
REAL_ARM_STATES = ('ON', 'ON_PARKED')
REAL_SOURCES = ('usb', 'net')
# A tag with no box is a flat place: its black square of 8 cells, and the
# two white cells round it that make_tag_sheet prints.
MARGIN_SHARE = 12.0 / 8.0
FLAT_M = 0.002
# A fixed camera learns from a tag the arm camera saw at most PAIR_S
# before, and only one that kept still across the arm camera's last two
# sightings of it, STILL_S apart at most: a thing carried, or a camera
# swung past it, would teach it a wrong place (D-074).
PAIR_S = 0.5
STILL_S = 1.0
STILL_M = 0.01
# How far off the arm camera's own place may be, its joints and TF: one
# standard deviation. ESTIMATED.
ARM_PLACE_SD_M = 0.005


@dataclass(frozen=True)
class Spec:
    """What a tag is on, as /objects will carry it."""

    tag_id: int
    name: str
    kind: str
    box_m: tuple
    placement: place.Placement
    shape: str = 'box'
    mesh: str = ''
    mesh_scale: float = 0.0
    mesh_centre: tuple = (0.0, 0.0, 0.0)


def thing_name(tag_id):
    """Return the /objects name of a tag's thing, as the station's tiles name it."""
    return f'tag_{tag_id}'


def spec_for(tag):
    """Return the Spec of a catalog Tag, or None for a tag on nothing (test, anchor)."""
    if tag.role not in ('object', 'place'):
        return None
    if tag.box_mm:
        box = tuple(v / 1000.0 for v in tag.box_mm)
        kind = tag.role
        placed = tag.placement
    else:
        side = tag.size_m * MARGIN_SHARE
        box, kind, placed = (side, side, FLAT_M), 'place', place.Placement()
    if tag.box_mm and tag.model_path and len(tag.model_centre_mm) == 3:
        mm = place.UNITS_MM[tag.model_units]
        return Spec(tag.id, thing_name(tag.id), kind, box, placed, shape='mesh',
                    mesh=pathlib.Path(tag.model_path).resolve().as_uri(),
                    mesh_scale=mm / 1000.0,
                    mesh_centre=tuple(v / mm for v in tag.model_centre_mm))
    return Spec(tag.id, thing_name(tag.id), kind, box, placed)


def specs_for(catalog):
    """Return tag number -> Spec, for every tag in `catalog` that is on something."""
    out = {}
    for tag in catalog.tags:
        spec = spec_for(tag)
        if spec is not None:
            out[tag.id] = spec
    return out


@dataclass(frozen=True)
class Sighting:
    """One placing of a thing: its box's pose in base_link, and when and how well."""

    tag_id: int
    source: str
    rotation: np.ndarray
    position: np.ndarray
    error_m: float
    at: float               # the node clock's seconds when it came
    stamp: object = None    # the picture's own stamp, for SceneObject.seen
    via: str = 'tf'         # how the camera's place was known: tf, or a
    #                         camera_place source (nominal)
    tag_error_m: float = -1.0   # the tag's own share of error_m, without the
    #                             camera's place; under 0: all of it

    @property
    def own_error_m(self) -> float:
        return self.tag_error_m if self.tag_error_m >= 0 else self.error_m


def sighting(spec, detection, camera, source, at, stamp=None, fixed=None, box=None):
    """
    Return the Sighting one TagDetection (with a pose) gives, through `camera`.

    `camera` is the camera's optical frame in base_link, (rotation,
    position). `fixed` is its camera_place.Place when it is a fixed camera:
    how far off that place may be is added to the tag's own error, and the
    thing is kept inside `box`, the enclosure, when that is given.
    """
    p = detection.pose.position
    q = detection.pose.orientation
    tag_pose = (place.rotation_from_quaternion(q.x, q.y, q.z, q.w),
                np.array([p.x, p.y, p.z]))
    rotation, position = place.thing_pose(camera, tag_pose, spec.placement, spec.box_m)
    distance = math.sqrt(p.x * p.x + p.y * p.y + p.z * p.z)
    own = place.error_share(detection.side_px) * distance
    error = own
    if fixed is not None:
        error += cp.place_error(fixed, (p.x, p.y, p.z))
        if box is not None:
            # Standing on the floor at the lowest: its centre half its height up.
            position = cp.inside(position, box, spec.box_m[2] / 2.0)
    return Sighting(spec.tag_id, source, rotation, position, error, at, stamp,
                    fixed.source if fixed is not None else 'tf', own)


def _apart(a, b):
    """Return how far apart two sightings put a thing, metres."""
    return float(np.linalg.norm(np.asarray(a.position) - np.asarray(b.position)))


class Tracker:
    """The best recent sighting of each thing, kept a while after it goes."""

    def __init__(self, fresh_s=0.5, keep_s=300.0):
        self.fresh_s = fresh_s
        self.keep_s = keep_s
        self.best = {}
        self.last_seen = {}
        # tag -> camera -> that camera's first sighting of the thing since
        # the one held was taken: where the thing looks to it, held there.
        self.views = {}

    def add(self, s) -> bool:
        """
        Take `s` if it is to replace the sighting held; True if taken.

        As exact or more: always. Rougher, and the one held stale: from the
        same camera, yes, as the camera or the thing may have moved; from
        another camera, only when it says the thing has moved. That is when
        it puts the thing further from the held place than both errors
        together, or further from where this camera first saw it since the
        held sighting than the two tags' own errors together (the camera's
        place is out by the same amount in both). Either way the thing was
        seen at s.at, which keeps it from being forgotten while any camera
        still sees it.
        """
        old = self.best.get(s.tag_id)
        self.last_seen[s.tag_id] = s.at
        views = self.views.setdefault(s.tag_id, {})
        take = old is None or s.error_m <= old.error_m
        if not take and s.at - old.at > self.fresh_s:
            was = views.get(s.source)
            take = (s.source == old.source
                    or _apart(s, old) > s.error_m + old.error_m
                    or (was is not None
                        and _apart(s, was) > s.own_error_m + was.own_error_m))
        if take:
            self.best[s.tag_id] = s
            self.views[s.tag_id] = {s.source: s}
        else:
            views.setdefault(s.source, s)
        return take

    def current(self, now):
        """Return the sightings still kept at `now`, by tag number."""
        self.best = {k: s for k, s in self.best.items()
                     if now - max(s.at, self.last_seen.get(k, s.at)) <= self.keep_s}
        self.last_seen = {k: v for k, v in self.last_seen.items() if k in self.best}
        self.views = {k: v for k, v in self.views.items() if k in self.best}
        return [self.best[k] for k in sorted(self.best)]


def objects_msg(sightings, specs, frame, stamp):
    """Return SceneObjects for `sightings` whose tag is still in `specs`."""
    out = SceneObjects()
    out.header.frame_id = frame
    out.header.stamp = stamp
    for s in sightings:
        spec = specs.get(s.tag_id)
        if spec is None:
            continue
        o = SceneObject(name=spec.name, tag_id=spec.tag_id, source=s.source, kind=spec.kind,
                        shape=spec.shape, mesh=spec.mesh, mesh_scale=spec.mesh_scale)
        o.pose.position.x, o.pose.position.y, o.pose.position.z = (float(v) for v in s.position)
        (o.pose.orientation.x, o.pose.orientation.y, o.pose.orientation.z,
         o.pose.orientation.w) = tags.quaternion(s.rotation)
        o.size.x, o.size.y, o.size.z = spec.box_m
        o.mesh_centre.x, o.mesh_centre.y, o.mesh_centre.z = spec.mesh_centre
        if s.stamp is not None:
            o.seen = s.stamp
        o.error_m = float(s.error_m)
        out.objects.append(o)
    out.objects.sort(key=lambda obj: obj.name)
    return out


def real_cameras(cameras_file):
    """Return the ids of cameras.yaml's real cameras (usb or net, not the simulation's)."""
    data = yaml.safe_load(pathlib.Path(cameras_file).read_text()) or {}
    return [c['id'] for c in data.get('cameras') or []
            if isinstance(c, dict) and c.get('source') in REAL_SOURCES
            and c.get('group', 'cameras') == 'cameras' and c.get('id')]


def fixed_places(places_file, enclosure_file):
    """
    Return (the enclosure's box, camera id -> its nominal Place, what went wrong).

    A slip in either file must not take the arm camera's things off /objects
    with it: the node then carries on with no fixed cameras, and says why.
    """
    try:
        return (cp.enclosure_box(enclosure_file),
                cp.load_places(places_file, enclosure_file), '')
    except cp.PlacesError as e:
        return None, {}, str(e)


def thing_line(s, now, acted):
    """Return the report's words for one sighting; `acted`: it is on /objects too."""
    via = '' if s.via == 'tf' else f' ({s.via} place)'
    rough = '' if acted else f', {VICINITY_TOPIC} only'
    return (f'{thing_name(s.tag_id)} from {s.source}{via} {now - s.at:.0f} s ago, '
            f'+/-{s.error_m * 1000:.0f} mm at ({s.position[0]:.3f}, {s.position[1]:.3f}, '
            f'{s.position[2]:.3f}){rough}')


def place_line(here, box):
    """Return the log's words for where a fixed camera is taken to be."""
    p = here.position
    return (f'a fixed camera, taken to be at {cp.corner_words(here, box)} '
            f'({p[0]:.2f}, {p[1]:.2f}, {p[2]:.2f}), within {here.error_m * 1000:.0f} mm '
            f'and {here.error_deg:g} deg: its things are placed roughly')


def learned_line(learner, box):
    """Return the log's words for a fixed camera's learned place."""
    here = learner.place
    n = len(learner.spots)
    words = (f'learned from {n} spot{"" if n == 1 else "s"} shared with the arm camera, '
             f'at ({here.position[0]:.3f}, {here.position[1]:.3f}, {here.position[2]:.3f})')
    if box is not None:
        middle = np.array([(box[0][0] + box[1][0]) / 2.0, (box[0][1] + box[1][1]) / 2.0,
                           box[0][2]])
        now = cp.place_error(here, here.rotation.T @ (middle - here.position))
        was = cp.place_error(learner.nominal,
                             learner.nominal.rotation.T @ (middle - learner.nominal.position))
        words += (f": a thing at the floor's middle within {now * 1000:.0f} mm by its place "
                  f'(nominal: {was * 1000:.0f} mm)')
    return words


def transform_parts(transform):
    """(rotation, position) of a geometry_msgs/Transform."""
    q, t = transform.rotation, transform.translation
    return (place.rotation_from_quaternion(q.x, q.y, q.z, q.w),
            np.array([t.x, t.y, t.z]))


class TagObjects(Node):

    def __init__(self):
        super().__init__('tag_objects')
        import tf2_ros
        catalog = self.declare_parameter('catalog', '').value or str(
            pathlib.Path(get_package_share_directory('arm_vision')) / 'config' / 'tags.yaml')
        cameras_file = self.declare_parameter('cameras_file', '').value or str(
            pathlib.Path(get_package_share_directory('arm_description'))
            / 'config' / 'cameras' / 'cameras.yaml')
        cameras = [c for c in self.declare_parameter('cameras', '').value.split() if c]
        self.frame = self.declare_parameter('frame', 'base_link').value
        rate = float(self.declare_parameter('rate_hz', 5.0).value)
        self.always = bool(self.declare_parameter('always', False).value)
        self.report_period_s = float(self.declare_parameter('report_period_s', 5.0).value)
        self.tracker = Tracker(float(self.declare_parameter('fresh_s', 0.5).value),
                               float(self.declare_parameter('keep_s', 300.0).value))
        objects = self.declare_parameter('objects_dir', '').value or default_objects_dir()
        places_file = self.declare_parameter('places_file', '').value or str(
            pathlib.Path(get_package_share_directory('arm_vision'))
            / 'config' / 'camera_places.yaml')
        enclosure_file = self.declare_parameter('enclosure_file', '').value or str(
            pathlib.Path(get_package_share_directory('arm_description'))
            / 'config' / 'enclosure.yaml')
        self.rough = Tracker(self.tracker.fresh_s, self.tracker.keep_s)

        self.base_catalog = tags.load_catalog(catalog)
        self.objects_dir = pathlib.Path(objects).expanduser()
        self.objects_seen = None
        self.specs = {}
        self.said = set()
        self.power = ''
        self.load_objects()
        self.box, self.places, problem = fixed_places(places_file, enclosure_file)
        self.learn = bool(self.declare_parameter('learn_places', True).value)
        self.learners = {}
        self.arm_tags = {}
        if problem:
            self.get_logger().error(f'no fixed cameras: {problem}')

        self.tf = tf2_ros.Buffer()
        self.tf_listener = tf2_ros.TransformListener(self.tf, self)
        self.pub = self.create_publisher(SceneObjects, OBJECTS_TOPIC, QoSProfile(depth=1))
        self.vicinity_pub = self.create_publisher(SceneObjects, VICINITY_TOPIC,
                                                  QoSProfile(depth=1))
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                             reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(String, POWER_TOPIC, self.on_power, latched)
        self.cameras = cameras or real_cameras(cameras_file)
        for camera in self.cameras:
            self.create_subscription(TagDetections, f'/cameras/{camera}/tags',
                                     lambda msg, c=camera: self.on_tags(c, msg), 10)
        self.create_timer(1.0 / rate if rate > 0 else 0.2, self.publish)
        if self.report_period_s > 0:
            self.create_timer(self.report_period_s, self.report)
        self.get_logger().info(
            f'placing tagged things from {", ".join(self.cameras) or "no cameras"} on '
            f'{OBJECTS_TOPIC} in {self.frame}, '
            + ('always' if self.always else f'while {POWER_TOPIC} is '
               + ' or '.join(REAL_ARM_STATES))
            + f'; {len(self.specs)} tags are on things')
        for camera in self.cameras:
            if camera in self.places:
                self.get_logger().info(f'{camera}: {place_line(self.places[camera], self.box)}')
        if any(c in self.places for c in self.cameras):
            self.get_logger().info(f"a fixed camera's things go on {VICINITY_TOPIC} only")

    @property
    def active(self) -> bool:
        return self.always or self.power in REAL_ARM_STATES

    def now_s(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def on_power(self, msg):
        was = self.active
        self.power = msg.data
        if self.active != was:
            self.get_logger().info(
                f'arm {self.power}: ' + ('placing tagged things on /objects' if self.active
                                         else 'leaving /objects to the screen arm'))
            if self.active:
                self.publish()

    def on_tags(self, camera, msg):
        placed = [d for d in msg.tags if d.has_pose and d.id in self.specs]
        if not placed:
            return
        at = self.now_s()
        here = self.fixed_place(camera)
        if here is not None:
            where = here.pose
        else:
            where = self.camera_pose(camera, msg.header)
            if where is None:
                return
        for d in placed:
            s = sighting(self.specs[d.id], d, where, camera, at, msg.header.stamp, here,
                         self.box)
            self.rough.add(s)
            if here is None:
                self.tracker.add(s)
                self.arm_saw(d, where, at, s)
            elif self.learn and self.active:
                self.share(camera, d, at)

    def learner(self, camera):
        """Return fixed `camera`'s PlaceLearner, or None; a new one for a new nominal place."""
        nominal = self.places.get(camera)
        if nominal is None:
            return None
        learner = self.learners.get(camera)
        if learner is None or learner.nominal is not nominal:
            learner = self.learners[camera] = cp.PlaceLearner(nominal)
        return learner

    def fixed_place(self, camera):
        """Return where fixed `camera` is taken to be now, learned or nominal, else None."""
        learner = self.learner(camera)
        return None if learner is None else learner.place

    def arm_saw(self, d, where, at, s):
        """Keep where the arm camera saw a tag's centre, and the time before, for share()."""
        p = d.pose.position
        centre = where[0] @ np.array([p.x, p.y, p.z]) + where[1]
        sd = math.hypot(s.own_error_m / cp.BOUND_SIGMAS, ARM_PLACE_SD_M)
        was = self.arm_tags.get(d.id)
        self.arm_tags[d.id] = (at, centre, sd, None if was is None else was[:2])

    def share(self, camera, d, at):
        """Teach fixed `camera` its place from tag `d`, if the arm camera has it still, now."""
        arm = self.arm_tags.get(d.id)
        if arm is None or at - arm[0] > PAIR_S or arm[3] is None:
            return
        seen_at, centre, sd, before = arm
        if seen_at - before[0] > STILL_S or float(np.linalg.norm(centre - before[1])) > STILL_M:
            return
        p = d.pose.position
        in_camera = np.array([p.x, p.y, p.z])
        along = place.error_share(d.side_px) * float(np.linalg.norm(in_camera)) / cp.BOUND_SIGMAS
        learner = self.learner(camera)
        held = len(learner.spots)
        result = learner.add(cp.Spot(in_camera, centre, along, sd, at))
        if result == 'moved':
            self.get_logger().warning(
                f'{camera}: {cp.MOVED_AFTER} spots shared with the arm camera in a row '
                f'disagreed with its learned place: taken to have moved, and learned '
                f'again from those. {learned_line(learner, self.box)}')
        elif result == 'taken' and len(learner.spots) != held:
            self.get_logger().info(f'{camera}: {learned_line(learner, self.box)}')
        elif result == 'turned away' and len(learner.turned_away) == 1:
            self.get_logger().info(
                f'{camera}: tag {d.id}, seen with the arm camera, is too far off its '
                f'learned place: turned away')

    def camera_pose(self, camera, header):
        """Return the camera's optical frame in self.frame at the picture's time, or None."""
        import tf2_ros
        frame = header.frame_id
        last = None
        for when in (rclpy.time.Time.from_msg(header.stamp), rclpy.time.Time()):
            try:
                t = self.tf.lookup_transform(self.frame, frame, when)
            except (tf2_ros.LookupException, tf2_ros.ConnectivityException,
                    tf2_ros.ExtrapolationException) as error:
                last = error
                continue
            if last is not None:
                self.once(f'latest {camera}', f"{camera}: no transform at its pictures' "
                          f'own time ({last}); using the latest, which is off while the '
                          f'arm moves')
            if f'none {camera}' in self.said:
                # TF can come after the first pictures (2026-10-29, a rig):
                # say so, or the warning below reads as if it still held.
                self.said.discard(f'none {camera}')
                self.get_logger().info(f'{camera}: {frame!r} found in {self.frame}; its '
                                       f'tags are placed now')
            return transform_parts(t.transform)
        self.once(f'none {camera}', f'{camera}: no place for {frame!r} in {self.frame} '
                  f'({last}); its tags are not put on {OBJECTS_TOPIC}')
        return None

    def publish(self):
        if not self.active:
            return
        now, stamp = self.now_s(), self.get_clock().now().to_msg()
        self.pub.publish(objects_msg(self.tracker.current(now), self.specs, self.frame,
                                     stamp))
        self.vicinity_pub.publish(objects_msg(self.rough.current(now), self.specs,
                                              self.frame, stamp))

    def load_objects(self):
        """Make the specs again, with the teachers' objects, if their files changed."""
        files = tags.object_files(self.objects_dir)
        try:
            stamp = tuple((str(f), f.stat().st_mtime_ns) for f in files)
        except OSError:
            stamp = None
        if stamp == self.objects_seen:
            return
        self.objects_seen = stamp
        catalog, problems = tags.with_objects(self.base_catalog, self.objects_dir)
        self.specs = specs_for(catalog)
        for problem in problems:
            self.get_logger().warning(problem)

    def report(self):
        self.load_objects()
        now = self.now_s()
        acted = {s.tag_id for s in self.tracker.current(now)}
        current = self.rough.current(now)
        if not current:
            return
        self.get_logger().info('; '.join(thing_line(s, now, s.tag_id in acted)
                                         for s in current))

    def once(self, key, text):
        if key not in self.said:
            self.said.add(key)
            self.get_logger().warning(text)


def main(args=None):
    """Spin until SIGINT or SIGTERM."""
    # A signal only asks the loop to stop: rclpy's own handlers shut the
    # context down under a publish, as tag_detector's main says.
    rclpy.init(args=args if args is not None else sys.argv,
               signal_handler_options=SignalHandlerOptions.NO)
    stopping = []
    signal.signal(signal.SIGINT, lambda signum, frame: stopping.append(signum))
    signal.signal(signal.SIGTERM, lambda signum, frame: stopping.append(signum))
    node = TagObjects()
    try:
        while not stopping and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.2)
    except ExternalShutdownException:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
