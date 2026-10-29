"""The simulation scene, as block code sees it (D-050, with D-038's scenes).

A mission with a `sim_scene` puts blocks and platforms in the twin, where
the students see them in the cameras window's SIMULATION views. The twin's
`twin_scene` says how the scene stands on /station/sim_scene/state
(`arm_interfaces/SceneState`), and this module turns that into what the
blocks need: a thing found by its name, the point above it, and the message
the extension's stage and menus draw from. No ROS here: `blocks/node.py`
hands it plain values.

**The scene is only there while the twin runs**: while the cameras window
shows SIMULATION. twin_scene sends its state at least once a second, so one
older than STALE_S means the twin has gone, and the blocks say so.
"""

from dataclasses import dataclass, field
from pathlib import Path

# s. A state older than this is a twin that has gone (it sends every 1 s).
STALE_S = 3.0
# m. "Move above" stops the grasp point this far above the top of the
# highest thing there. The flexible gripper's tips reach 35 mm past it
# (arm_description/config/end_effectors/flexible_gripper.yaml: tcp at 105 mm,
# tips at 140), so they pass 15 mm over the top, and a held 30 mm block's
# bottom 35 mm over it.
CLEARANCE_M = 0.05
# m. Things whose centre is this close, sideways, to the one asked for are
# "there" too: the blocks already stacked on a pad.
NEAR_M = 0.03

SAID_NO_TWIN = ("The blocks are in the simulation: show the SIMULATION views "
                "in the camera window first.")
SAID_NO_SCENE = ("This mission has nothing in the simulation. Open a mission "
                 "that does, like Block Tower Training.")

# Colours by name, as arm_gazebo's sim_scenes.COLOURS has them (test_blocks.py
# holds the two together): a thing added by name is named for its colour.
COLOURS = {
    'red': (0.90, 0.15, 0.15, 1.0), 'orange': (1.0, 0.55, 0.1, 1.0),
    'yellow': (0.95, 0.85, 0.15, 1.0), 'green': (0.15, 0.75, 0.25, 1.0),
    'blue': (0.15, 0.40, 0.95, 1.0), 'purple': (0.6, 0.25, 0.85, 1.0),
    'pink': (1.0, 0.5, 0.75, 1.0), 'white': (0.95, 0.95, 0.95, 1.0),
    'black': (0.12, 0.12, 0.14, 1.0), 'grey': (0.55, 0.57, 0.62, 1.0),
}


class SceneError(ValueError):
    """Why a scene block cannot be done, in the student's words."""


@dataclass(frozen=True)
class Thing:
    name: str
    kind: str                 # 'platform' or 'block'
    shape: str                # 'box' or 'cylinder'
    centre: tuple             # m, base_link
    yaw: float
    size: tuple               # the bounding box, m
    rgba: tuple
    visible: bool = True

    @property
    def top(self) -> float:
        return self.centre[2] + self.size[2] / 2.0

    @property
    def label(self) -> str:
        return label(self.name)


@dataclass
class View:
    """One SceneState, as heard at `heard_at` (monotonic seconds)."""

    scene: str = ''
    label: str = ''
    generation: int = 0
    things: list = field(default_factory=list)
    held: str = ''
    has_goal: bool = False
    goal_met: bool = False
    goal_platform: str = ''
    goal_count: int = 0
    tower: list = field(default_factory=list)
    heard_at: float = 0.0
    sky: tuple | None = None          # rgba, or None for the world's own grey
    ground: tuple | None = None
    light: str = 'day'
    light_colour: tuple | None = None
    flashlight: bool = False


def label(name: str) -> str:
    """A thing's name as a student reads it: red_block -> red block."""
    return name.replace('_', ' ').strip()


# The colour that means a thing's own colours, for things added.
NORMAL = 'normal'
# Offered when the catalogue cannot be read: config/things.yaml's everyday ones.
EVERYDAY = [('block', 'block'), ('ball', 'ball'), ('crate', 'crate'),
            ('stand', 'stand'), ('pad', 'pad')]


def read_kinds(path):
    """[(name, label, missions)] from arm_gazebo's config/things.yaml, in order.
    [] where it cannot be read."""
    import yaml
    try:
        data = yaml.safe_load(Path(path).read_text())
        out = []
        for raw in data['things']:
            name = str(raw['name'])
            out.append((name, str(raw.get('label', label(name))),
                        tuple(raw.get('missions') or ())))
        return out
    except (OSError, KeyError, TypeError, yaml.YAMLError):
        return []


def kinds_for(kinds, scene_name):
    """[(name, label)] to offer in a scene: its own first, then the everyday ones."""
    if not kinds:
        return list(EVERYDAY)
    own = [(n, lab) for n, lab, missions in kinds if scene_name in missions]
    everyday = [(n, lab) for n, lab, missions in kinds if not missions]
    if not own:
        # No mission's things: everything, everyday first (as sim_scenes).
        return everyday + [(n, lab) for n, lab, missions in kinds if missions]
    return own + everyday


def colour(value):
    """(rgba, its word) for a colour's name or a '#rrggbb' (Scratch's colour
    picker). SceneError if it is neither."""
    text = str(value).strip().lower()
    if text in COLOURS:
        return COLOURS[text], text
    if len(text) == 7 and text.startswith('#'):
        try:
            rgb = [int(text[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
        except ValueError:
            rgb = None
        if rgb is not None:
            return (*rgb, 1.0), ''
    raise SceneError(f'The colours are {", ".join(COLOURS)}.')


def _rgba(c):
    """A ColorRGBA as rgba, or None where its alpha says there is none."""
    return (c.r, c.g, c.b, c.a) if c.a > 0 else None


def from_msg(msg, now: float) -> View:
    """A View of an arm_interfaces/SceneState."""
    things = []
    for i, name in enumerate(msg.names):
        c, s, col = msg.centres[i], msg.sizes[i], msg.colors[i]
        things.append(Thing(
            name=name, kind=msg.kinds[i], shape=msg.shapes[i],
            centre=(c.x, c.y, c.z), yaw=msg.yaws[i], size=(s.x, s.y, s.z),
            rgba=(col.r, col.g, col.b, col.a),
            visible=bool(msg.visible[i]) if i < len(msg.visible) else True))
    return View(scene=msg.scene, label=msg.label, generation=msg.generation,
                things=things, held=msg.held, has_goal=msg.has_goal,
                goal_met=msg.goal_met, goal_platform=msg.goal_platform,
                goal_count=msg.goal_count, tower=list(msg.tower), heard_at=now,
                sky=_rgba(msg.sky), ground=_rgba(msg.ground), light=msg.light or 'day',
                light_colour=_rgba(msg.light_colour) if msg.light == 'colour' else None,
                flashlight=msg.flashlight)


def current(view, now: float):
    """The view if the twin is still sending, else None."""
    if view is None or now - view.heard_at > STALE_S:
        return None
    return view


def running(view, now: float) -> View:
    """The view of a twin that is running, scene or not; SceneError if none."""
    found = current(view, now)
    if found is None:
        raise SceneError(SAID_NO_TWIN)
    return found


def usable(view, now: float) -> View:
    """The view, or a SceneError saying why there is none to use."""
    found = current(view, now)
    if found is None:
        raise SceneError(SAID_NO_TWIN)
    if not found.scene or not found.things:
        raise SceneError(SAID_NO_SCENE)
    return found


def find(view: View, wanted: str) -> Thing:
    """A thing by its name or its label, any case. SceneError if not there."""
    key = label(wanted).lower()
    for thing in view.things:
        if thing.name.lower() == wanted.lower() or thing.label.lower() == key:
            return thing
    raise SceneError(f'There is no {label(wanted)} in this mission.')


def above(view: View, wanted: str):
    """The point to move the grasp point to, to be above a thing. Metres.

    Over its centre, CLEARANCE_M above the highest thing there - the thing,
    or what is stacked on it - not counting a block the gripper holds.
    """
    thing = find(view, wanted)
    if thing.name == view.held:
        raise SceneError(f'The gripper is holding the {thing.label}.')
    x, y = thing.centre[0], thing.centre[1]
    top = thing.top
    for other in view.things:
        if other.name == view.held:
            continue
        if (other.centre[0] - x) ** 2 + (other.centre[1] - y) ** 2 <= NEAR_M ** 2:
            top = max(top, other.top)
    return (x, y, top + CLEARANCE_M)


def message(view, now: float, kinds=()) -> dict:
    """What the extension gets: the scene for its stage and menus, or None.
    `kinds` is read_kinds(): what the "add" block offers in this scene."""
    found = current(view, now)
    if found is None:
        # The whole catalogue still, for the "add" block's menu: a menu
        # opened before the twin is up offered the five everyday things
        # only, and none of the spaceships or rocks (2026-10-29).
        return {'scene': None,
                'kinds': [{'name': n, 'label': lab} for n, lab in kinds_for(kinds, '')]}
    return {'scene': {
        'kinds': [{'name': n, 'label': lab} for n, lab in kinds_for(kinds, found.scene)],
        'name': found.scene, 'label': found.label, 'generation': found.generation,
        'things': [{'name': t.name, 'label': t.label, 'kind': t.kind,
                    'shape': t.shape, 'visible': t.visible,
                    'centre': [round(v, 4) for v in t.centre],
                    'yaw': round(t.yaw, 3),
                    'size': [round(v, 4) for v in t.size],
                    'rgba': [round(v, 3) for v in t.rgba]}
                   for t in found.things],
        'held': found.held, 'has_goal': found.has_goal,
        'goal_met': found.goal_met, 'goal_platform': found.goal_platform,
        'goal_count': found.goal_count, 'tower': list(found.tower),
        'sky': _round(found.sky), 'ground': _round(found.ground),
        'light': found.light, 'light_colour': _round(found.light_colour),
        'flashlight': found.flashlight}}


def _round(rgba):
    return [round(v, 3) for v in rgba] if rgba is not None else None


def look_message(msg) -> dict:
    """What the extension gets of an arm_interfaces/SceneLook: the scenery,
    sky, ground, grid and each thing's parts, for its stage to draw."""
    def xyz(p):
        return [round(p.x, 4), round(p.y, 4), round(p.z, 4)]
    return {'look': {
        'background': msg.background, 'walls': bool(msg.walls),
        'groups': [{'name': name, 'xyz': xyz(msg.group_xyz[i]),
                    'yaw': round(msg.group_yaws[i], 4)}
                   for i, name in enumerate(msg.groups)],
        'parts': [{'owner': part.owner, 'shape': part.shape,
                   'size': xyz(part.size), 'xyz': xyz(part.xyz),
                   'rpy': xyz(part.rpy),
                   'rgba': [round(part.rgba.r, 3), round(part.rgba.g, 3),
                            round(part.rgba.b, 3), round(part.rgba.a, 3)],
                   'glow': bool(part.glow)}
                  for part in msg.parts]}}
