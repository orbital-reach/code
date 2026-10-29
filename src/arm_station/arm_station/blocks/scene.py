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


def label(name: str) -> str:
    """A thing's name as a student reads it: red_block -> red block."""
    return name.replace('_', ' ').strip()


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
                goal_count=msg.goal_count, tower=list(msg.tower), heard_at=now)


def current(view, now: float):
    """The view if the twin is still sending, else None."""
    if view is None or now - view.heard_at > STALE_S:
        return None
    return view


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


def message(view, now: float) -> dict:
    """What the extension gets: the scene for its stage and menus, or None."""
    found = current(view, now)
    if found is None:
        return {'scene': None}
    return {'scene': {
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
        'goal_count': found.goal_count, 'tower': list(found.tower)}}
