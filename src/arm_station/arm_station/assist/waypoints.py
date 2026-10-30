"""The station's list of assisted-mode waypoints (D-053, docs/assisted-mode.md).

The station owns the LIST: which things, in which order, to do what. Teleop
owns the MOTION along it (arm_teleop/assist.py), and says how each waypoint
stands. The list goes to teleop whole, as an AssistPlan, every time it
changes; teleop's AssistState comes back, and the panel draws from that.

**An id is never given out twice**, not even after CLEAR ALL: teleop keeps a
waypoint's "reached" by its id, so an old id on a new waypoint would arrive
already reached (AssistWaypoint.msg). The counter lives as long as the
station does; a teleop restarted with it loses nothing it needs, since its
statuses start again from the latched plan.

**Which purposes a thing offers** follows its kind on /objects and what
teleop's planner accepts: MOVE TO anything; PICK UP only an `object`; PUT
DOWN onto anything, as long as something earlier in the list is picked up
and not yet put down. The planner refuses the rest anyway, with a reason;
offering only what can work saves a child the refusal.
"""

from dataclasses import dataclass, replace

MOVE_TO = 'move_to'
PICK_UP = 'pick_up'
PUT_DOWN = 'put_down'
ACTIONS = (MOVE_TO, PICK_UP, PUT_DOWN)
ACTION_WORDS = {MOVE_TO: 'Move to', PICK_UP: 'Pick up', PUT_DOWN: 'Put down on'}

# AssistState.status words, as teleop sends them.
PENDING = 'pending'
CURRENT = 'current'
REACHED = 'reached'
UNREACHABLE = 'unreachable'


@dataclass(frozen=True)
class Waypoint:
    id: int  # noqa: A003 - AssistWaypoint's name for it
    object: str  # noqa: A003 - the same
    action: str


@dataclass(frozen=True)
class PlanState:
    """AssistState, as plain data at the bridge's boundary."""

    active: bool = False
    paused: bool = False
    target: int = -1
    phase: str = 'idle'
    progress: float = 0.0
    message: str = ''
    ids: tuple = ()
    status: tuple = ()
    reasons: tuple = ()
    held: str = ''

    def status_of(self, waypoint_id):
        """(status, why) for one waypoint, or (None, '') if teleop has not seen it."""
        if waypoint_id in self.ids:
            i = self.ids.index(waypoint_id)
            return self.status[i], self.reasons[i] if i < len(self.reasons) else ''
        return None, ''


def state_from_msg(msg) -> PlanState:
    return PlanState(active=bool(msg.active), paused=bool(msg.paused), target=int(msg.target),
                     phase=str(msg.phase), progress=float(msg.progress),
                     message=str(msg.message), ids=tuple(int(i) for i in msg.ids),
                     status=tuple(msg.status), reasons=tuple(msg.reasons), held=str(msg.held))


def scene_things(scene, share_dir=None) -> tuple:
    """((name, kind), ...) of a simulation scene's file (arm_gazebo config/sim_scenes).

    Blocks are `object`s, platforms `place`s, as sim_objects publishes them.
    () if the scene, or arm_gazebo, is not here: the editor then takes typed
    names only.
    """
    if not scene:
        return ()
    import pathlib
    import yaml
    try:
        if share_dir is None:
            from ament_index_python.packages import get_package_share_directory
            share_dir = get_package_share_directory('arm_gazebo')
        data = yaml.safe_load((pathlib.Path(share_dir) / 'config' / 'sim_scenes'
                               / f'{scene}.yaml').read_text()) or {}
    except Exception:                               # noqa: BLE001 - soft, as said
        return ()
    body = data.get('scene') or {}
    out = [(str(b.get('name')), 'object') for b in body.get('blocks') or () if b.get('name')]
    out += [(str(p.get('name')), 'place') for p in body.get('platforms') or () if p.get('name')]
    return tuple(out)


def label(name: str) -> str:
    """'red_block' -> 'Red block', as the tiles name things."""
    words = name.replace('_', ' ').strip()
    return words[:1].upper() + words[1:] if words else name


def describe(waypoint) -> str:
    return f'{ACTION_WORDS.get(waypoint.action, waypoint.action)} {label(waypoint.object)}'


class WaypointList:
    """The waypoints in visiting order. Every change returns True if it changed anything."""

    def __init__(self):
        self._items = []
        self._next_id = 1

    @property
    def items(self) -> tuple:
        return tuple(self._items)

    def __len__(self):
        return len(self._items)

    def add(self, obj: str, action: str, at=None) -> Waypoint:
        if action not in ACTIONS:
            raise ValueError(f'{action!r} is not one of {ACTIONS}')
        w = Waypoint(self._next_id, obj, action)
        self._next_id += 1
        if at is None or not 0 <= at <= len(self._items):
            self._items.append(w)
        else:
            self._items.insert(at, w)
        return w

    def remove(self, waypoint_id: int) -> bool:
        before = len(self._items)
        self._items = [w for w in self._items if w.id != waypoint_id]
        return len(self._items) != before

    def clear(self) -> bool:
        changed = bool(self._items)
        self._items = []
        return changed

    def index_of(self, waypoint_id: int) -> int:
        for i, w in enumerate(self._items):
            if w.id == waypoint_id:
                return i
        return -1

    def move_to(self, waypoint_id: int, index: int) -> bool:
        """Give a waypoint a new place (its number - 1) in the order."""
        i = self.index_of(waypoint_id)
        if i < 0:
            return False
        index = max(0, min(index, len(self._items) - 1))
        if index == i:
            return False
        w = self._items.pop(i)
        self._items.insert(index, w)
        return True

    def move(self, waypoint_id: int, delta: int) -> bool:
        i = self.index_of(waypoint_id)
        return i >= 0 and self.move_to(waypoint_id, i + delta)

    def set_action(self, waypoint_id: int, action: str) -> bool:
        i = self.index_of(waypoint_id)
        if i < 0 or action not in ACTIONS or self._items[i].action == action:
            return False
        self._items[i] = replace(self._items[i], action=action)
        return True

    def holding_before(self, index: int) -> str:
        """What the list has picked up and not put down before `index`; '' if nothing."""
        held = ''
        for w in self._items[:max(0, index)]:
            if w.action == PICK_UP:
                held = w.object
            elif w.action == PUT_DOWN:
                held = ''
        return held

    def actions_for(self, kind: str, obj: str, at=None) -> list:
        """The purposes worth offering for `obj`, if added at `at` (default the end)."""
        at = len(self._items) if at is None else at
        held = self.holding_before(at)
        out = [MOVE_TO]
        if kind == 'object' and not held:
            out.append(PICK_UP)
        if held and held != obj:
            out.append(PUT_DOWN)
        return out
