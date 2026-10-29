#!/usr/bin/env python3
"""Scenes a mission can bring into the twin, and the rules they play by. D-038.

A scene is a file in `config/sim_scenes/`, named by its stem: platforms that
stay put, blocks the gripper can pick up, and optionally a goal. The station
names the scene of the open mission on `/station/sim_scene`, and
`twin_scene.py` builds it in the twin's Gazebo; with no mission open the
twin shows its default world, with nothing added.

**Nothing here is physics.** The twin has none to offer: its arm has no
collisions and follows `/joint_states` wherever they go, and its world has no
gravity (`twin_description.py`). So picking up and stacking are RULES, worked
out here each tick and shown by moving the blocks:

- **A block is picked up** when the jaws close past its width with the
  gripper's grasp point (`tcp`) inside it. Closing, not closed: jaws already
  shut when they reach a block pass through it, as they would bump it on the
  real arm. While held it moves with the `tcp`, and the twin's jaws are held
  at its width (`hold_position`), so they are seen gripping it.
- **Anywhere between the open jaws counts** (2026-10-15, the user could not
  grip with the flexible gripper). Along the line the jaws close on, the
  `tcp`'s x axis on both grippers, a block whose centre was between them
  when they started closing is picked up and moved onto that line, as real
  jaws would push it. The flexible gripper opens to 141 mm, and "inside the
  block" alone missed blocks plainly between its jaws. Jaws open less than
  twice the block's width change nothing: there a jaw would come down on
  the block, not beside it.
- **A close on nothing is recorded** (`missed`): the nearest block, where it
  was from the `tcp`, and how wide the jaws had been, so a miss can be
  measured rather than guessed.
- **A block let go of falls straight down**, upright, onto the highest thing
  under its centre: a platform, another block, or the floor. If its centre
  is off the edge of what it would land on, it tips off that and falls past.
- **The arm passes through everything.** There is nothing to collide with.
- **A block on the floor goes back where it started** after RESPAWN_S. The
  arm cannot reach the floor (teleop stops the `tcp` 50 mm above it), and a
  mission must never be left with a block nobody can get.

**Decoration is drawn, never touched** (2026-10-15, the space missions).
A platform or block may carry `parts`: extra boxes, cylinders and spheres
in its own frame, moving with it, so a 30 mm block can be drawn as an
astronaut or a rocket stage. `visible: false` leaves the thing's own shape
undrawn, so only its parts show, or nothing: a stand an astronaut floats
on. `decor` is scenery that never moves: a rover, a launch tower. `ground`
lays a coloured sheet over the world's grey floor, and `sky` stands glowing
walls far out, with stars if asked. The rules above read only the things'
own shapes, so none of this changes what can be picked up or stacked.

No ROS and no Gazebo in this file, so all of it is tested on its own
(`test/test_sim_scenes.py`); `twin_scene.py` is the node around it.

Usage, to list the installed scenes:
    sim_scenes.py
"""

from dataclasses import dataclass, field
import math
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

import numpy as np
import yaml

SCENE_SUFFIX = '.yaml'
NAME_PATTERN = re.compile(r'^[a-z0-9][a-z0-9_]{0,63}$')
SHAPES = ('box', 'cylinder')

# Every model a scene adds is named with this in front, so it can never take
# the name of something the twin's world already has (arm, enclosure,
# ground_plane) and a scene change removes exactly what the last one added.
MODEL_PREFIX = 'scene_'
BEACON_NAME = 'goal_beacon'

# How far outside a block the tcp may be and still count as inside it, m.
# Generous on purpose: these are for children, and on the real arm the jaws
# themselves would centre a block that is a little off. The jaws of the
# adaptive gripper open 13 mm wider than a 30 mm block, the flexible
# gripper's far more.
GRAB_TOLERANCE_XY = 0.008
GRAB_TOLERANCE_Z = 0.008
# The jaws count as closed on a block once they are this close to its width,
# and as let go once they are this much wider. The gap between the two is
# hysteresis: a gripper resting on the threshold must not grab and drop
# every tick.
GRAB_SLACK = 0.002
RELEASE_SLACK = 0.006

# m/s^2. Earth's: the blocks are toy blocks, and the twin has no gravity of
# its own to borrow.
GRAVITY = 9.81
# s a block lies on the floor before it goes back to where it started.
RESPAWN_S = 2.0
# m. Two heights closer than this are the same height.
HEIGHT_EPS = 0.001
# m. How far a block tipping off an edge is moved out at a time, and how far
# at most: past that, it is left where it is and simply falls.
TIP_STEP = 0.002
TIP_MAX = 0.2

# --- decoration -----------------------------------------------------------------
PART_SHAPES = ('box', 'cylinder', 'sphere')
# The decor names a scene's `ground` and `sky` take; a scene's own things
# may not use them.
GROUND_NAME = 'ground'
SKY_NAME = 'sky'
# m. The ground sheet's top is this far above the world's own ground plane,
# which it would flicker against at the same height. A platform starts at
# 0, so its foot stands half a millimetre inside the sheet, unseen.
GROUND_TOP = 0.0005
GROUND_THICKNESS = 0.002
GROUND_SIZE = 6.0
# m. The sky's four walls stand this far out and this high, with a lid.
# They glow, so the sun does not shade one side darker than another.
SKY_DISTANCE = 4.0
SKY_HEIGHT = 3.0
SKY_THICKNESS = 0.05
# m. Stars: on the sky's walls, and flat on a dark ground outside the
# enclosure (its walls are at 0.30), out to GROUND_STARS_TO.
SKY_STAR_SIZE = 0.03
GROUND_STAR_SIZE = 0.007
GROUND_STARS_FROM = 0.34
GROUND_STARS_TO = 2.5
STAR_RGBA = (1.0, 1.0, 0.95, 1.0)


class SceneError(ValueError):
    """A scene file that cannot be built. Carries every problem, not the first."""

    def __init__(self, problems):
        self.problems = tuple(problems)
        super().__init__('; '.join(self.problems))


@dataclass(frozen=True)
class Thing:
    """
    One platform or block.

    `size` is the bounding box; a cylinder's x and y are its diameter. `z`
    is where its BOTTOM starts.
    """

    name: str
    shape: str
    size: tuple
    xy: tuple
    yaw: float
    rgba: tuple
    z: float = 0.0
    # Decoration (module docstring): drawn with it, never read by the rules.
    parts: tuple = ()
    visible: bool = True

    @property
    def height(self) -> float:
        return self.size[2]

    @property
    def grip_width(self) -> float:
        """Return the narrowest way across: the way the jaws close on it."""
        return min(self.size[0], self.size[1])


@dataclass(frozen=True)
class Goal:
    platform: str
    count: int
    # Where the glowing ring goes: 'floor', round the goal's foot, or 'top',
    # a collar just under its top edge, for a goal standing in decor that
    # would hide the floor (a rover's deck, a ship's hull).
    ring: str = 'floor'


@dataclass(frozen=True)
class Part:
    """One decorative shape, in its owner's frame. Drawn, never touched.

    `size` is as for a Thing: a box's sides, a cylinder's diameter twice and
    its length, a sphere's diameter three times.
    """

    shape: str
    size: tuple
    xyz: tuple = (0.0, 0.0, 0.0)
    rpy: tuple = (0.0, 0.0, 0.0)
    rgba: tuple = (0.8, 0.8, 0.8, 1.0)
    glow: bool = False


@dataclass(frozen=True)
class Decor:
    """Scenery that never moves: a model of parts, at `xyz`, turned by `yaw`."""

    name: str
    xyz: tuple
    yaw: float
    parts: tuple


@dataclass(frozen=True)
class Scene:
    name: str
    label: str
    platforms: tuple = ()
    blocks: tuple = ()
    goal: Goal | None = None
    decor: tuple = ()


# --- scene files ------------------------------------------------------------

def scene_dir(share_dir=None) -> Path:
    if share_dir is None:
        from ament_index_python.packages import get_package_share_directory
        share_dir = get_package_share_directory('arm_gazebo')
    return Path(share_dir) / 'config' / 'sim_scenes'


def scene_names(directory) -> list:
    return sorted(p.stem for p in Path(directory).glob('*' + SCENE_SUFFIX)
                  if NAME_PATTERN.match(p.stem))


def load_scene(directory, name: str) -> Scene:
    """Return the scene called `name` in `directory`. Raises SceneError."""
    if not isinstance(name, str) or not NAME_PATTERN.match(name):
        raise SceneError([f'{name!r} is not a scene name'])
    path = Path(directory) / (name + SCENE_SUFFIX)
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise SceneError([f'there is no scene called {name!r} in {directory}'])
    except (OSError, yaml.YAMLError) as error:
        raise SceneError([f'{path} cannot be read: {error}'])
    return parse_scene(name, data)


def _numbers(value, count) -> bool:
    return (isinstance(value, list) and len(value) == count
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value))


def _thing(raw, label, problems, shapes=SHAPES) -> Thing | None:
    if not isinstance(raw, dict):
        problems.append(f'{label} is not a mapping')
        return None
    name = raw.get('name')
    if not isinstance(name, str) or not NAME_PATTERN.match(name):
        problems.append(f'{label} has no lower_case name')
        return None
    shape = raw.get('shape', 'box')
    if shape not in shapes:
        problems.append(f'{name}: shape must be one of {", ".join(shapes)}')
        return None
    if shape == 'box':
        if not _numbers(raw.get('size'), 3) or min(raw['size']) <= 0:
            problems.append(f'{name}: size must be three positive lengths, m')
            return None
        size = tuple(float(v) for v in raw['size'])
    else:
        radius, height = raw.get('radius'), raw.get('height')
        if not _numbers([radius, height], 2) or radius <= 0 or height <= 0:
            problems.append(f'{name}: a cylinder needs a positive radius and height, m')
            return None
        size = (2.0 * radius, 2.0 * radius, float(height))
    if not _numbers(raw.get('xy'), 2):
        problems.append(f'{name}: xy must be two numbers, m')
        return None
    yaw = raw.get('yaw', 0.0)
    if not _numbers([yaw], 1):
        problems.append(f'{name}: yaw must be a number, rad')
        return None
    rgba = raw.get('rgba', [0.8, 0.8, 0.8, 1.0])
    if not _numbers(rgba, 4) or not all(0.0 <= v <= 1.0 for v in rgba):
        problems.append(f'{name}: rgba must be four numbers from 0 to 1')
        return None
    visible = raw.get('visible', True)
    if not isinstance(visible, bool):
        problems.append(f'{name}: visible must be true or false')
        return None
    return Thing(name=name, shape=shape, size=size,
                 xy=(float(raw['xy'][0]), float(raw['xy'][1])), yaw=float(yaw),
                 rgba=tuple(float(v) for v in rgba),
                 parts=_parts(raw.get('parts'), name, problems, rgba),
                 visible=visible)


def _part(raw, label, problems, rgba) -> Part | None:
    if not isinstance(raw, dict):
        problems.append(f'{label} is not a mapping')
        return None
    shape = raw.get('shape', 'box')
    if shape not in PART_SHAPES:
        problems.append(f'{label}: shape must be one of {", ".join(PART_SHAPES)}')
        return None
    if shape == 'box':
        if not _numbers(raw.get('size'), 3) or min(raw['size']) <= 0:
            problems.append(f'{label}: size must be three positive lengths, m')
            return None
        size = tuple(float(v) for v in raw['size'])
    elif shape == 'cylinder':
        radius, length = raw.get('radius'), raw.get('length')
        if not _numbers([radius, length], 2) or radius <= 0 or length <= 0:
            problems.append(f'{label}: a cylinder needs a positive radius and length, m')
            return None
        size = (2.0 * radius, 2.0 * radius, float(length))
    else:
        radius = raw.get('radius')
        if not _numbers([radius], 1) or radius <= 0:
            problems.append(f'{label}: a sphere needs a positive radius, m')
            return None
        size = (2.0 * radius,) * 3
    xyz, rpy = raw.get('xyz', [0.0, 0.0, 0.0]), raw.get('rpy', [0.0, 0.0, 0.0])
    if not _numbers(xyz, 3) or not _numbers(rpy, 3):
        problems.append(f'{label}: xyz and rpy must be three numbers each')
        return None
    colour = raw.get('rgba', list(rgba))
    if not _numbers(colour, 4) or not all(0.0 <= v <= 1.0 for v in colour):
        problems.append(f'{label}: rgba must be four numbers from 0 to 1')
        return None
    glow = raw.get('glow', False)
    if not isinstance(glow, bool):
        problems.append(f'{label}: glow must be true or false')
        return None
    return Part(shape=shape, size=size, xyz=tuple(float(v) for v in xyz),
                rpy=tuple(float(v) for v in rpy),
                rgba=tuple(float(v) for v in colour), glow=glow)


def _parts(raw, owner, problems, rgba) -> tuple:
    """An owner's `parts`, each defaulting to the owner's colour."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        problems.append(f'{owner}: parts must be a list')
        return ()
    parts = [_part(item, f'{owner} part {i + 1}', problems, rgba)
             for i, item in enumerate(raw)]
    return tuple(part for part in parts if part is not None)


def _decor(raw, label, problems) -> Decor | None:
    if not isinstance(raw, dict):
        problems.append(f'{label} is not a mapping')
        return None
    name = raw.get('name')
    if not isinstance(name, str) or not NAME_PATTERN.match(name):
        problems.append(f'{label} has no lower_case name')
        return None
    xyz, yaw = raw.get('xyz', [0.0, 0.0, 0.0]), raw.get('yaw', 0.0)
    if not _numbers(xyz, 3) or not _numbers([yaw], 1):
        problems.append(f'{name}: xyz must be three numbers, m, and yaw one, rad')
        return None
    parts = _parts(raw.get('parts'), name, problems, (0.8, 0.8, 0.8, 1.0))
    if not parts:
        problems.append(f'{name}: decor needs at least one part')
        return None
    return Decor(name=name, xyz=tuple(float(v) for v in xyz), yaw=float(yaw),
                 parts=parts)


def _rgba_and_stars(raw, what, problems):
    """(rgba, star count, seed) from a `ground` or `sky` mapping, or None."""
    if not isinstance(raw, dict):
        problems.append(f'{what} must be a mapping')
        return None
    rgba, stars, seed = raw.get('rgba'), raw.get('stars', 0), raw.get('seed', 1)
    if not _numbers(rgba, 4) or not all(0.0 <= v <= 1.0 for v in rgba):
        problems.append(f'{what}: rgba must be four numbers from 0 to 1')
        return None
    if (not isinstance(stars, int) or isinstance(stars, bool) or not 0 <= stars <= 500
            or not isinstance(seed, int) or isinstance(seed, bool)):
        problems.append(f'{what}: stars must be 0 to 500, and seed a whole number')
        return None
    return tuple(float(v) for v in rgba), stars, seed


def ground_decor(rgba, stars=0, seed=1) -> Decor:
    """A coloured sheet over the floor, and stars lying on it outside the walls."""
    rng = np.random.default_rng(seed)
    parts = [Part('box', (GROUND_SIZE, GROUND_SIZE, GROUND_THICKNESS),
                  (0.0, 0.0, GROUND_TOP - GROUND_THICKNESS / 2.0), rgba=rgba)]
    for _ in range(stars):
        # Even over the area, not the radius: sqrt, or they bunch in close.
        r = math.sqrt(rng.uniform(GROUND_STARS_FROM ** 2, GROUND_STARS_TO ** 2))
        angle = rng.uniform(0.0, 2.0 * math.pi)
        side = GROUND_STAR_SIZE * rng.choice((0.6, 1.0, 1.0, 1.6))
        parts.append(Part('box', (side, side, 0.0005),
                          (r * math.cos(angle), r * math.sin(angle), GROUND_TOP + 0.00025),
                          rgba=STAR_RGBA, glow=True))
    return Decor(GROUND_NAME, (0.0, 0.0, 0.0), 0.0, tuple(parts))


def sky_decor(rgba, stars=0, seed=1) -> Decor:
    """Four glowing walls far out and a lid, with stars just inside them."""
    d, h, t = SKY_DISTANCE, SKY_HEIGHT, SKY_THICKNESS
    parts = [Part('box', (2 * d, t, h), (0.0, d, h / 2), rgba=rgba, glow=True),
             Part('box', (2 * d, t, h), (0.0, -d, h / 2), rgba=rgba, glow=True),
             Part('box', (t, 2 * d, h), (d, 0.0, h / 2), rgba=rgba, glow=True),
             Part('box', (t, 2 * d, h), (-d, 0.0, h / 2), rgba=rgba, glow=True),
             Part('box', (2 * d, 2 * d, t), (0.0, 0.0, h), rgba=rgba, glow=True)]
    rng = np.random.default_rng(seed)
    inside = d - t
    for _ in range(stars):
        along, z = rng.uniform(-inside, inside), rng.uniform(0.05, h - 0.05)
        side = SKY_STAR_SIZE * rng.choice((0.6, 1.0, 1.0, 1.6))
        wall = rng.integers(4)
        xyz = ((along, inside, z), (along, -inside, z),
               (inside, along, z), (-inside, along, z))[wall]
        parts.append(Part('box', (side, side, side), xyz, rgba=STAR_RGBA, glow=True))
    return Decor(SKY_NAME, (0.0, 0.0, 0.0), 0.0, tuple(parts))


def parse_scene(name: str, data) -> Scene:
    """Build a Scene from a scene file's contents. Raises SceneError."""
    if not isinstance(data, dict) or not isinstance(data.get('scene'), dict):
        raise SceneError([f'{name}: the file has no "scene:" mapping'])
    data = data['scene']
    problems = []
    label = data.get('label', name)
    if not isinstance(label, str) or not label.strip():
        problems.append(f'{name}: label must be text')
        label = name
    platforms = [_thing(raw, f'platform {i + 1}', problems)
                 for i, raw in enumerate(data.get('platforms') or [])]
    # Blocks are boxes: a gripper closing on a cylinder works the same, but
    # nothing has asked for one, and a box is what stacks.
    blocks = [_thing(raw, f'block {i + 1}', problems, shapes=('box',))
              for i, raw in enumerate(data.get('blocks') or [])]
    platforms = [p for p in platforms if p is not None]
    blocks = [b for b in blocks if b is not None]
    raw_decor = data.get('decor') or []
    if not isinstance(raw_decor, list):
        problems.append(f'{name}: decor must be a list')
        raw_decor = []
    decor = [_decor(raw, f'decor {i + 1}', problems) for i, raw in enumerate(raw_decor)]
    decor = [d for d in decor if d is not None]
    for key, make in (('ground', ground_decor), ('sky', sky_decor)):
        if data.get(key) is not None:
            settings = _rgba_and_stars(data[key], f'{name}: {key}', problems)
            if settings is not None:
                decor.insert(0, make(*settings))
    names = [t.name for t in platforms + blocks] + [d.name for d in decor]
    for duplicate in sorted({n for n in names if names.count(n) > 1}):
        problems.append(f'{name}: two things are called {duplicate}')
    if BEACON_NAME in names:
        problems.append(f"{name}: {BEACON_NAME} is the goal beacon's name")

    goal = None
    raw_goal = data.get('goal')
    if raw_goal is not None:
        if (not isinstance(raw_goal, dict)
                or raw_goal.get('platform') not in [p.name for p in platforms]):
            problems.append(f'{name}: the goal must name one of the platforms')
        elif (not isinstance(raw_goal.get('count'), int) or isinstance(raw_goal['count'], bool)
              or not 1 <= raw_goal['count'] <= len(blocks)):
            problems.append(f'{name}: the goal count must be 1 to the number of blocks')
        elif raw_goal.get('ring', 'floor') not in GOAL_RINGS:
            problems.append(f'{name}: the goal ring must be one of {", ".join(GOAL_RINGS)}')
        else:
            goal = Goal(platform=raw_goal['platform'], count=raw_goal['count'],
                        ring=raw_goal.get('ring', 'floor'))
    if problems:
        raise SceneError(problems)
    return Scene(name=name, label=label.strip(), platforms=tuple(platforms),
                 blocks=tuple(blocks), goal=goal, decor=tuple(decor))


# --- poses --------------------------------------------------------------------

def _rot_z(yaw):
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def _rot_axis(axis, angle):
    """Rodrigues: a rotation of `angle` about the unit vector `axis`."""
    x, y, z = axis
    c, s, t = math.cos(angle), math.sin(angle), 1.0 - math.cos(angle)
    return np.array([[t * x * x + c, t * x * y - s * z, t * x * z + s * y],
                     [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
                     [t * x * z - s * y, t * y * z + s * x, t * z * z + c]])


def _rpy(roll, pitch, yaw):
    """Rotate by URDF's fixed-axis roll, pitch, yaw: Rz(yaw) Ry(pitch) Rx(roll)."""
    cr, sr = math.cos(roll), math.sin(roll)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cy, sy = math.cos(yaw), math.sin(yaw)
    return np.array([[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
                     [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
                     [-sp, cp * sr, cp * cr]])


def frame(rotation=None, position=(0.0, 0.0, 0.0)):
    out = np.eye(4)
    if rotation is not None:
        out[:3, :3] = rotation
    out[:3, 3] = position
    return out


def upright(x, y, z, yaw):
    """Return a frame at (x, y, z) turned `yaw` about the vertical."""
    return frame(_rot_z(yaw), (x, y, z))


def yaw_of(pose) -> float:
    return math.atan2(pose[1, 0], pose[0, 0])


def quaternion(rotation):
    """(x, y, z, w) of a rotation matrix."""
    m = rotation
    trace = m[0, 0] + m[1, 1] + m[2, 2]
    if trace > 0:
        s = 0.5 / math.sqrt(trace + 1.0)
        return ((m[2, 1] - m[1, 2]) * s, (m[0, 2] - m[2, 0]) * s,
                (m[1, 0] - m[0, 1]) * s, 0.25 / s)
    if m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = 2.0 * math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2])
        return (0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s,
                (m[2, 1] - m[1, 2]) / s)
    if m[1, 1] > m[2, 2]:
        s = 2.0 * math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2])
        return ((m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s,
                (m[0, 2] - m[2, 0]) / s)
    s = 2.0 * math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1])
    return ((m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s,
            (m[1, 0] - m[0, 1]) / s)


# --- the arm, from the twin's own description ---------------------------------

class Kinematics:
    """Where a link of the twin's arm is, from joint positions.

    From the TWIN's URDF rather than from /tf: the twin's arm can differ from
    the one publishing /tf (it keeps the wrist camera bracket for the
    sim_wrist view, which moves the gripper; measured 8 mm on the flexible
    gripper), and a block has to sit in the jaws the cameras SEE.

    URDF's meaning, written out: a joint's <origin> places it in its parent's
    frame, and it then turns (or slides) about its <axis> in its own.
    `test_sim_scenes.py` checks this against KDL's FK, the way
    cartesian_teleop builds it.
    """

    def __init__(self, urdf: str):
        root = ET.fromstring(urdf)
        self._by_child = {}
        for joint in root.findall('joint'):
            origin = joint.find('origin')
            xyz = [float(v) for v in (origin.get('xyz', '0 0 0') if origin is not None
                                      else '0 0 0').split()]
            rpy = [float(v) for v in (origin.get('rpy', '0 0 0') if origin is not None
                                      else '0 0 0').split()]
            axis = joint.find('axis')
            axis = np.array([float(v) for v in (axis.get('xyz') if axis is not None
                                                else '1 0 0').split()])
            norm = np.linalg.norm(axis)
            mimic = joint.find('mimic')
            self._by_child[joint.find('child').get('link')] = (
                joint.get('name'), joint.get('type'), joint.find('parent').get('link'),
                frame(_rpy(*rpy), xyz), axis / norm if norm else axis,
                None if mimic is None else (mimic.get('joint'),
                                            float(mimic.get('multiplier', 1.0)),
                                            float(mimic.get('offset', 0.0))))

    def has_link(self, link: str) -> bool:
        return link in self._by_child

    def link_pose(self, link: str, positions: dict):
        """
        Return the 4x4 pose of `link` in the root link's frame.

        A joint not in `positions` is at zero, as the twin's joints start.
        """
        pose = np.eye(4)
        while link in self._by_child:
            name, kind, parent, origin, axis, mimic = self._by_child[link]
            if mimic is not None:
                leader, multiplier, offset = mimic
                q = multiplier * positions.get(leader, 0.0) + offset
            else:
                q = positions.get(name, 0.0)
            if kind in ('revolute', 'continuous'):
                motion = frame(_rot_axis(axis, q))
            elif kind == 'prismatic':
                motion = frame(position=axis * q)
            else:
                motion = np.eye(4)
            pose = origin @ motion @ pose
            link = parent
        return pose


# --- the jaws -------------------------------------------------------------------

@dataclass(frozen=True)
class Jaws:
    """How wide the jaws are at the tcp, from the gripper joint's position.

    Closed is the joint's lower limit on both grippers here, so a smaller
    position is always a narrower gap.
    """

    joint: str
    closed: float
    opened: float
    gap_at: object = field(compare=False)

    def gap(self, q: float) -> float:
        return self.gap_at(min(max(q, self.closed), self.opened))

    def position_for(self, gap: float) -> float:
        """Return the joint position at which the jaws are `gap` apart (bisection)."""
        lo, hi = self.closed, self.opened
        if gap <= self.gap(lo):
            return lo
        if gap >= self.gap(hi):
            return hi
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if self.gap(mid) < gap:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)


# The adaptive gripper's fingers ride a parallelogram, staying parallel, so
# the pads' gap changes exactly as the fingers' spacing does: a + b cos(q) +
# c sin(q), from the crank and finger joint origins in
# config/end_effectors/adaptive_gripper.yaml, offset so that closed is
# Elephant's CAD 3.57 mm. It then gives the CAD's 43.45 mm open as well.
# A straight line between those two was 4.2 mm out mid-stroke.
# test_sim_scenes.py measures it on the URDF.
ADAPTIVE_GAP = (-0.014732, 0.054, 0.032)


def _adaptive_gap(q):
    a, b, c = ADAPTIVE_GAP
    return a + b * math.cos(q) + c * math.sin(q)


# The flexible gripper's two jaws swing about their pivots
# (config/end_effectors/flexible_gripper.yaml), tilting their pads as they
# go, so the gap between the pads' inner faces, at the tcp's height, is
# a + b / cos(q) + c tan(q): a the pivots' spacing, b the inner faces'
# spacing on the pivots' line, c how far the tcp is past the two pivots.
# test_sim_scenes.py measures the gap on the URDF and fails if these drift.
FLEXIBLE_GAP = (0.0066, -0.00666, 0.14378)


def _flexible_gap(q):
    a, b, c = FLEXIBLE_GAP
    return a + b / math.cos(q) + c * math.tan(q)


JAWS = {
    'adaptive_gripper': Jaws('gripper_joint', -0.74, 0.15, _adaptive_gap),
    'flexible_gripper': Jaws('gripper_joint', 0.0, 0.78540, _flexible_gap),
}


# --- the scene as it is now -----------------------------------------------------

RESTING = 'resting'
FALLING = 'falling'
HELD = 'held'
ON_FLOOR = 'on_floor'


@dataclass
class Block:
    thing: Thing
    pose: np.ndarray            # the block's centre, 4x4, in the world
    state: str = RESTING
    support: str | None = None  # what it rests on: a platform's name, a block's, or None
    speed: float = 0.0          # m/s downward, while falling
    since: float = 0.0          # when it reached the floor
    grip: np.ndarray | None = None   # the block in the tcp's frame, while held

    @property
    def bottom(self) -> float:
        return self.pose[2, 3] - self.thing.height / 2.0

    @property
    def top(self) -> float:
        return self.pose[2, 3] + self.thing.height / 2.0


def _footprint_contains(thing, x, y, cx, cy, yaw, margin):
    """
    Say whether (x, y) lies on the footprint of `thing`.

    The footprint is centred (cx, cy), turned `yaw`, grown by `margin` on
    every side.
    """
    dx, dy = x - cx, y - cy
    if thing.shape == 'cylinder':
        return math.hypot(dx, dy) <= thing.size[0] / 2.0 + margin
    c, s = math.cos(-yaw), math.sin(-yaw)
    lx, ly = c * dx - s * dy, s * dx + c * dy
    return (abs(lx) <= thing.size[0] / 2.0 + margin
            and abs(ly) <= thing.size[1] / 2.0 + margin)


@dataclass(frozen=True)
class _Support:
    """Something a block can stand on, as it is this tick."""

    name: str
    thing: Thing
    x: float
    y: float
    yaw: float
    bottom: float
    top: float

    def under(self, x, y, margin=0.0) -> bool:
        return _footprint_contains(self.thing, x, y, self.x, self.y, self.yaw, margin)


class SceneWorld:
    """The scene's blocks, moved by the rules in the module docstring.

    `step` is called every tick with where the tcp is and how wide the jaws
    are, and returns the blocks whose pose changed, for the node to send to
    Gazebo. Times are seconds on any monotonic clock.
    """

    def __init__(self, scene: Scene, now: float = 0.0):
        self.scene = scene
        self._platforms = [
            _Support(p.name, p, p.xy[0], p.xy[1], p.yaw, 0.0, p.height)
            for p in scene.platforms]
        self.blocks = {}
        for thing in scene.blocks:
            block = Block(thing, upright(thing.xy[0], thing.xy[1], 0.0, thing.yaw))
            self.blocks[thing.name] = block
            self._settle_at_start(block, now)
        self._last_gap = None
        # How wide the jaws were when they last started closing: the span a
        # close sweeps a block in from.
        self._open_gap = None
        # The last close that picked nothing up: (block name, its centre in
        # the tcp's frame in m, the open gap in m). None until one happens.
        self.missed = None
        self._last_time = now

    # --- starting places --------------------------------------------------

    def start_pose(self, thing):
        """Where `thing` starts: dropped onto whatever is under its xy."""
        probe = Block(thing, upright(thing.xy[0], thing.xy[1], 10.0, thing.yaw))
        top, support = self._landing(probe, exclude=thing.name)
        return upright(thing.xy[0], thing.xy[1], top + thing.height / 2.0,
                       thing.yaw), support

    def _settle_at_start(self, block, now):
        block.pose, block.support = self.start_pose(block.thing)
        block.state = ON_FLOOR if block.support is None else RESTING
        block.speed, block.grip, block.since = 0.0, None, now

    # --- what is where ----------------------------------------------------

    @property
    def held(self):
        return next((b for b in self.blocks.values() if b.state == HELD), None)

    def _supports(self, exclude):
        out = list(self._platforms)
        for block in self.blocks.values():
            if block.thing.name != exclude and block.state in (RESTING, ON_FLOOR):
                out.append(_Support(block.thing.name, block.thing, block.pose[0, 3],
                                    block.pose[1, 3], yaw_of(block.pose),
                                    block.bottom, block.top))
        return out

    def _landing(self, block, exclude):
        """(height its bottom comes to rest at, what it rests on or None).

        Moves the block sideways when it tips off an edge, which is why it
        takes the block itself.
        """
        half = block.thing.grip_width / 2.0
        centre_z = block.pose[2, 3]
        supports = self._supports(exclude)
        moved = 0.0
        while True:
            x, y = block.pose[0, 3], block.pose[1, 3]
            # Overlapping it, and starting below its middle: a block let go
            # partly inside another comes to rest on top of it.
            under = [s for s in supports
                     if s.under(x, y, margin=half) and s.bottom < centre_z - HEIGHT_EPS]
            if not under:
                return 0.0, None
            highest = max(under, key=lambda s: s.top)
            if highest.under(x, y) or moved >= TIP_MAX:
                return highest.top, highest.name
            # Its centre is off the edge: it tips off, away from the middle
            # of what it would have landed on.
            away = np.array([x - highest.x, y - highest.y])
            norm = np.linalg.norm(away)
            away = away / norm if norm > 1e-9 else np.array([1.0, 0.0])
            block.pose[0, 3] += TIP_STEP * away[0]
            block.pose[1, 3] += TIP_STEP * away[1]
            moved += TIP_STEP

    def tower(self) -> list:
        """
        Return the blocks standing on the goal platform, bottom first.

        Each stands on the platform or on the one before it in the list.
        """
        goal = self.scene.goal
        if goal is None:
            return []
        stack, base = [], goal.platform
        resting = [b for b in self.blocks.values() if b.state == RESTING]
        while True:
            on = next((b for b in resting if b.support == base), None)
            if on is None:
                return stack
            stack.append(on.thing.name)
            base = on.thing.name

    @property
    def goal_met(self) -> bool:
        goal = self.scene.goal
        return goal is not None and len(self.tower()) >= goal.count

    def snapshot(self) -> dict:
        """
        Return the scene as it is now, for /station/sim_scene/state (D-050).

        Every thing, platforms first, with its centre, turn, size and colour;
        what is held; and the goal. Block code reads it to find things and
        to tell a program whether its tower is built; the stage draws it.
        """
        things = [{'name': p.name, 'kind': 'platform', 'shape': p.shape,
                   'centre': (p.xy[0], p.xy[1], p.z + p.height / 2.0),
                   'yaw': p.yaw, 'size': tuple(p.size), 'rgba': tuple(p.rgba),
                   'visible': p.visible}
                  for p in self.scene.platforms]
        for block in self.blocks.values():
            thing = block.thing
            things.append({'name': thing.name, 'kind': 'block', 'shape': thing.shape,
                           'centre': tuple(float(v) for v in block.pose[:3, 3]),
                           'yaw': yaw_of(block.pose), 'size': tuple(thing.size),
                           'rgba': tuple(thing.rgba), 'visible': thing.visible})
        goal = self.scene.goal
        held = self.held
        return {'things': things,
                'held': held.thing.name if held is not None else '',
                'has_goal': goal is not None, 'goal_met': self.goal_met,
                'goal_platform': goal.platform if goal is not None else '',
                'goal_count': goal.count if goal is not None else 0,
                'tower': self.tower()}

    # --- the jaws ---------------------------------------------------------

    def hold_position(self, jaws):
        """Where the twin's jaws should stop while a block is held, or None."""
        held = self.held
        if held is None or jaws is None:
            return None
        return jaws.position_for(held.thing.grip_width)

    def _swept_point(self, block, tcp):
        """The point of the jaws' line nearest `block`, within the sweep.

        The jaws close along the tcp's x axis. A block whose centre is
        between them as they open (`_open_gap`) is pushed onto their line, so
        the grasp point is tested anywhere along it as far as the opening
        allows beyond the block's own half width. Returns (point, offset
        along the line from the tcp to the block's centre).
        """
        axis, origin = tcp[:3, 0], tcp[:3, 3]
        along = float((block.pose[:3, 3] - origin) @ axis)
        reach = 0.0
        if self._open_gap is not None:
            width = block.thing.grip_width
            reach = max(0.0, (self._open_gap - width) / 2.0 - width / 2.0)
        return origin + max(-reach, min(reach, along)) * axis, along

    def _inside(self, block, tcp_position) -> bool:
        local = np.linalg.inv(block.pose) @ np.append(tcp_position, 1.0)
        size = block.thing.size
        return (abs(local[0]) <= size[0] / 2.0 + GRAB_TOLERANCE_XY
                and abs(local[1]) <= size[1] / 2.0 + GRAB_TOLERANCE_XY
                and abs(local[2]) <= size[2] / 2.0 + GRAB_TOLERANCE_Z)

    # --- one tick ---------------------------------------------------------

    def step(self, now: float, tcp=None, gap=None) -> list:
        """
        Advance to `now`, and return the names of the blocks that moved.

        `tcp` is the grasp point's 4x4 pose, `gap` how far apart the jaws
        are; either None when unknown, and then nothing is picked up or let
        go of.
        """
        dt = max(0.0, now - self._last_time)
        self._last_time = now
        moved = set()

        held = self.held
        if held is not None and tcp is not None and gap is not None \
                and gap > held.thing.grip_width + RELEASE_SLACK:
            held.state, held.grip, held.speed = FALLING, None, 0.0
            # Let go upright, turned as it was about the vertical.
            p = held.pose[:3, 3].copy()
            held.pose = upright(p[0], p[1], p[2], yaw_of(held.pose))
            moved.add(held.thing.name)
            held = None
        elif held is not None and tcp is not None:
            held.pose = tcp @ held.grip
            moved.add(held.thing.name)

        if gap is not None and (self._last_gap is None or gap >= self._last_gap):
            # Opening, or still: a close from here sweeps this wide.
            self._open_gap = gap
        if held is None and tcp is not None and gap is not None \
                and self._last_gap is not None:
            crossed = [b for b in self.blocks.values()
                       if b.state != HELD
                       and self._last_gap > b.thing.grip_width + GRAB_SLACK >= gap]
            closing = [b for b in crossed
                       if self._inside(b, self._swept_point(b, tcp)[0])]
            if closing:
                grab = min(closing, key=lambda b: np.linalg.norm(
                    b.pose[:3, 3] - tcp[:3, 3]))
                # Onto the jaws' line, as closing jaws push it.
                along = self._swept_point(grab, tcp)[1]
                grab.pose = grab.pose.copy()
                grab.pose[:3, 3] -= along * tcp[:3, 0]
                grab.state, grab.support, grab.speed = HELD, None, 0.0
                grab.grip = np.linalg.inv(tcp) @ grab.pose
                moved.add(grab.thing.name)
            elif crossed:
                near = min(crossed, key=lambda b: np.linalg.norm(
                    b.pose[:3, 3] - tcp[:3, 3]))
                local = (np.linalg.inv(tcp) @ np.append(near.pose[:3, 3], 1.0))[:3]
                self.missed = (near.thing.name, tuple(float(v) for v in local),
                               self._open_gap)
        if gap is not None:
            self._last_gap = gap

        # Whatever lost what it stood on falls; lowest first, so a tower
        # comes down in order.
        for block in sorted(self.blocks.values(), key=lambda b: b.bottom):
            if block.state == RESTING and block.support in self.blocks \
                    and self._sunk_from_under(block):
                block.state, block.speed = FALLING, 0.0
            if block.state == FALLING:
                self._fall(block, dt, now)
                moved.add(block.thing.name)
            elif block.state == ON_FLOOR and now - block.since >= RESPAWN_S:
                self._settle_at_start(block, now)
                moved.add(block.thing.name)
        return sorted(moved)

    def _sunk_from_under(self, block) -> bool:
        under = self.blocks[block.support]
        return under.state != RESTING or abs(under.top - block.bottom) > HEIGHT_EPS

    def _fall(self, block, dt, now):
        rest, support = self._landing(block, exclude=block.thing.name)
        if block.bottom <= rest + HEIGHT_EPS:
            # Let go inside something: up onto it, at once.
            self._land(block, rest, support, now)
            return
        block.speed += GRAVITY * dt
        drop = block.speed * dt
        if block.bottom - drop <= rest:
            self._land(block, rest, support, now)
        else:
            block.pose[2, 3] -= drop

    def _land(self, block, rest, support, now):
        block.pose[2, 3] = rest + block.thing.height / 2.0
        block.speed, block.support = 0.0, support
        block.state = RESTING if support is not None else ON_FLOOR
        block.since = now


# --- SDF for Gazebo ----------------------------------------------------------------

def _colour(rgba):
    return ' '.join(f'{v:g}' for v in rgba)


def _geometry(shape, size) -> str:
    if shape == 'box':
        return f'<box><size>{" ".join(f"{v:g}" for v in size)}</size></box>'
    if shape == 'sphere':
        return f'<sphere><radius>{size[0] / 2.0:g}</radius></sphere>'
    return (f'<cylinder><radius>{size[0] / 2.0:g}</radius>'
            f'<length>{size[2]:g}</length></cylinder>')


def _part_visuals(parts) -> str:
    """Each part as a <visual>, glowing ones lit by themselves."""
    out = []
    for index, part in enumerate(parts):
        colour = _colour(part.rgba)
        pose = ' '.join(f'{v:g}' for v in part.xyz + part.rpy)
        emissive = f'<emissive>{colour}</emissive>' if part.glow else ''
        alpha = part.rgba[3]
        transparency = f'<transparency>{1.0 - alpha:g}</transparency>' if alpha < 1.0 else ''
        out.append(
            f'<visual name="part{index}"><pose>{pose}</pose>'
            f'<geometry>{_geometry(part.shape, part.size)}</geometry>'
            f'<material><ambient>{colour}</ambient><diffuse>{colour}</diffuse>'
            f'<specular>0.1 0.1 0.1 1</specular>{emissive}</material>'
            f'{transparency}</visual>')
    return ''.join(out)


def model_sdf(name: str, thing: Thing, static: bool) -> str:
    """One scene thing as an SDF model, its origin at its centre.

    Visual only: the twin has no collisions to give it (module docstring).
    A block is not static, because Gazebo moves a static model's pose and
    not always what is drawn; with no gravity and nothing to touch, a
    dynamic one stays exactly where it is put (measured 2026-10-15). Its
    `parts` ride along; with `visible` false, only they are drawn.
    """
    colour = _colour(thing.rgba)
    alpha = thing.rgba[3]
    transparency = f'<transparency>{1.0 - alpha:g}</transparency>' if alpha < 1.0 else ''
    own = (f'<visual name="visual"><geometry>{_geometry(thing.shape, thing.size)}'
           f'</geometry><material><ambient>{colour}</ambient><diffuse>{colour}</diffuse>'
           f'<specular>0.2 0.2 0.2 1</specular></material>{transparency}'
           '</visual>') if thing.visible else ''
    return (
        '<?xml version="1.0"?><sdf version="1.9">'
        f'<model name="{name}"><static>{"true" if static else "false"}</static>'
        '<link name="body"><gravity>false</gravity>'
        f'{own}{_part_visuals(thing.parts)}</link></model></sdf>')


def decor_sdf(name: str, decor: Decor) -> str:
    """Scenery as a static SDF model, its origin at the decor's `xyz`."""
    return (
        '<?xml version="1.0"?><sdf version="1.9">'
        f'<model name="{name}"><static>true</static><link name="body">'
        f'{_part_visuals(decor.parts)}</link></model></sdf>')


def beacon(scene: Scene) -> Thing | None:
    """
    Return the goal's 'done' light, as a Thing, or None with no goal.

    A column around the goal platform, as tall as the finished tower and a
    little more. Drawn by beacon_sdf.
    """
    goal = scene.goal
    if goal is None:
        return None
    pad = next(p for p in scene.platforms if p.name == goal.platform)
    tallest = max(b.height for b in scene.blocks)
    radius = max(pad.size[0], pad.size[1]) / 2.0 + 0.012
    height = pad.height + goal.count * tallest + 0.03
    return Thing(name=BEACON_NAME, shape='cylinder',
                 size=(2.0 * radius, 2.0 * radius, height), xy=pad.xy, yaw=0.0,
                 rgba=(0.2, 1.0, 0.35, 0.15))


GOAL_RINGS = ('floor', 'top')


def beacon_ring_lift(scene: Scene) -> float:
    """How far up the ring sits, m: 0 on the floor, else just under the goal's top."""
    goal = scene.goal
    if goal is None or goal.ring == 'floor':
        return 0.0
    pad = next(p for p in scene.platforms if p.name == goal.platform)
    return pad.height - BEACON_RING_HEIGHT - 0.001


# The ring at the beacon's foot, m. Glowing and solid, so it reads as "on"
# from every view; the column above it is faint, because a glowing column
# turned the tower inside it green (seen in the twin's views, 2026-10-15).
BEACON_RING_HEIGHT = 0.006


def beacon_sdf(name: str, thing: Thing, ring_lift: float = 0.0) -> str:
    """
    Return the beacon's SDF, its origin at the column's centre.

    A glowing green ring on the floor round the goal, or `ring_lift` above
    it (beacon_ring_lift), and a faint see-through column standing on the
    floor.
    """
    radius, height = thing.size[0] / 2.0, thing.height
    green = '0.2 1 0.35 1'
    ring_z = -height / 2.0 + ring_lift + BEACON_RING_HEIGHT / 2.0
    return (
        '<?xml version="1.0"?><sdf version="1.9">'
        f'<model name="{name}"><static>true</static><link name="body">'
        f'<visual name="ring"><pose>0 0 {ring_z:g} 0 0 0</pose><geometry><cylinder>'
        f'<radius>{radius + 0.006:g}</radius><length>{BEACON_RING_HEIGHT:g}</length>'
        f'</cylinder></geometry><material><ambient>{green}</ambient>'
        f'<diffuse>{green}</diffuse><emissive>{green}</emissive></material></visual>'
        f'<visual name="column"><geometry><cylinder><radius>{radius:g}</radius>'
        f'<length>{height:g}</length></cylinder></geometry><material>'
        f'<ambient>{_colour(thing.rgba)}</ambient><diffuse>{_colour(thing.rgba)}</diffuse>'
        f'</material><transparency>{1.0 - thing.rgba[3]:g}</transparency></visual>'
        '</link></model></sdf>')


def main(argv=None) -> int:
    directory = scene_dir()
    for name in scene_names(directory):
        try:
            scene = load_scene(directory, name)
            print(f'{name}: {scene.label} - {len(scene.platforms)} platforms, '
                  f'{len(scene.blocks)} blocks')
        except SceneError as error:
            print(f'{name}: BROKEN - {error}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
