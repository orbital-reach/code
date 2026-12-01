"""
Assisted mode's legs and waypoints (D-053, docs/assisted-mode.md s3).

The station sends a plan: waypoints, each at an object on /objects, each a
MOVE TO, a PICK UP or a PUT DOWN. The arm goes one LEG at a time, from
wherever it is to the current waypoint, and only while the stick says so:
forward along the leg, back along it. Arriving stops it until the confirm.
cartesian_teleop wires this to /joy and its own IK and guard; everything
here is plain Python against callables it is handed, so it is tested with
no ROS graph.

A LEG is joint vectors, close together, planned and checked before the
first step:

  1. to above the waypoint at the travel height, pointing straight down
     (tcp +z to the floor) and turned to suit the object. From a tool that
     already points down (after a grasp), straight up or down to the travel
     height and straight across; from anything else, a joint-space plan
     round the walls (plan_joint_path, as HOME), since pointing down from a
     tool aimed forward is a turn no straight line in space makes;
  2. straight down to the hover height (MOVE TO stops here), and on to the
     object (PICK UP: the grasp point inside it) or onto it (PUT DOWN: the
     held thing's bottom just clear of its top). Straight or nothing: a
     descent that wanders sideways is the one that knocks the tower over.

The travel height is the HIGHEST the arm can point straight down at over
the waypoint, searched from the best (the tallest thing, and what hangs
from the jaws, cleared by TRAVEL_CLEAR; the waypoint's own top by
HOVER_CLEAR) down to the least (MIN_CLEAR) in HEIGHT_STEPs (over_heights).
Pointing straight down, the myCobot reaches no higher than about
0.14-0.15 m at 0.2 m out (measured on its URDF, 2026-10-29): "rise to where
the tool started" asked the impossible from the screen arm's start pose, at
0.207 m, and the old fixed hover over a tower did too: 0.155 m for its
second block, Block Tower Training's fourth waypoint, refused on a private
twin the same day ("the arm cannot point straight down above red_block").
The hover is the best, or the travel height if that is lower.

What hangs below the jaws is the held thing's half height plus `grip`, how
far above its centre they closed: the guard stops a pick up short of the
centre (MIN_GRIP_DEPTH), and cartesian_teleop notes the shortfall at the
confirm, so a put down does not press the thing into the one below.

**A MOVE TO the arm cannot point straight down over is gone to tilted**
(2026-10-30). The operator's test cube, set down 0.295 m out on the real
arm, was refused ("the arm cannot point straight down above tag_501"):
pointing straight down, the arm reaches 0.28 m out only at 0.03 m up and
0.295 m at no height (measured on the URDF the same night, walls on or off).
And the operator: "maybe just traveling close enough to switch to manual
control to pick them up is fine". So a MOVE TO then looks at the thing's
top from nearer the base, the head tipped out towards it by TILTS, and
STANDOFFS from it along the tool's axis: the closest first, then the least
tipped (tilted_approaches). Its leg is a joint-space plan to a point back
along that axis high enough to clear the things, then straight in along it.
A PICK UP and a PUT DOWN still point straight down or are refused.

**What is held is also what /objects says is held** (`held`, the twin's
truth), or the object whose box the tcp is inside (holding()): a thing
picked up by hand, in a driving mode, is carried, not flown round as an
obstacle the next leg starts inside. How far above its centre the jaws
hold it is then measured from where it is.

**A thing only a fixed camera has seen is looked for first** (D-075,
2026-11-18). /objects/vicinity puts it only roughly, up to half a metre
out (D-070), which is no place to grab at. So its step's first legs are
LOOKs: to above a spot, pointing straight down (or tilted, as a MOVE TO
past reach), from as high as the arm can, and no further: the arm
camera looks along the tool. The first spot is the rough place; each
round of looking around after is a ring LOOK_RING_M further out
(look_spots). Once the arm camera puts the thing on /objects, its step's
own leg is planned from wherever the arm is. A rough place aims the
camera, nothing else.

Every pose on a leg is checked with HOME's rule, anchored where the leg
starts: no link further outside the enclosure than it already was.

Heights are ESTIMATED, picked for the twin's 30 mm blocks: HOVER_CLEAR
keeps the jaws well above the thing, which is what makes MOVE TO forgiving;
a PICK UP has no such margin, which is why its confirm is the child's.
"""

from dataclasses import dataclass, field
import math

import numpy as np
import PyKDL as kdl

MOVE_TO, PICK_UP, PUT_DOWN = 'move_to', 'pick_up', 'put_down'
ACTIONS = (MOVE_TO, PICK_UP, PUT_DOWN)
# Never a station's step: the legs teleop plans to look for a thing first.
LOOK = 'look'

HOVER_CLEAR = 0.06       # m, tcp above the thing's top at the hover
TRAVEL_CLEAR = 0.03      # m, the carried thing's bottom (or the tcp) above the tallest top
PUT_GAP = 0.004          # m, the held thing's bottom above the surface at PUT DOWN
SAMPLE_STEP = 0.005      # m between IK samples on a straight segment
MAX_JOINT_JUMP = 0.25    # rad between neighbouring samples; more is a flip
POSITION_TOL = 0.002     # m, an IK answer this far off its target is refused
POINTING_TOL = math.radians(3.0)   # off straight down, the same
ALREADY_DOWN = math.radians(10.0)  # pointing this near down: lift in a line
ARRIVED_EPS = 1e-6
# The last few cm down go only as far as the enclosure guard allows, which
# takes the jaws' worst case over their whole swing: with the flexible
# gripper's tcp at 0.05 m a finger is 4.9 mm through body_bounds' 0.02 m
# floor (measured 2026-10-29), the same limit block code met ("Stopped 5.4
# cm up"). So a descent stops at its last allowed pose, if that is still a
# grip (MIN_GRIP_DEPTH inside the thing's top) or a put down (the held
# thing within MAX_DROP of the surface). ESTIMATED, for 30 mm blocks.
MIN_GRIP_DEPTH = 0.008
MAX_DROP = 0.015
# The least room left over a thing's top when the arm cannot reach the full
# clearance, and the step the search for a reachable height takes (2026-10-29:
# Block Tower Training's second put down asked for 0.155 m over the pad, out
# of reach; ESTIMATED).
MIN_CLEAR = 0.015
HEIGHT_STEP = 0.005
# Random restarts for a pose far from where the arm is: LMA from a tool
# pointing forward cannot find one pointing down by itself (2026-10-29, the
# screen arm's start pose). Seeded, so a pose always plans the same way.
RESTARTS = 16
RESTART_SEED = 20261029
# A MOVE TO the arm cannot point straight down over: how far the head tips
# out towards the thing, and how far back along its axis the tcp stays from
# the thing's top (the hover's clearance, then further). ESTIMATED, for the
# real arm's reach of 0.28-0.3 m (module docstring).
TILTS = tuple(math.radians(a) for a in (15.0, 30.0, 45.0, 60.0))
STANDOFFS = (HOVER_CLEAR, 1.5 * HOVER_CLEAR, 2.0 * HOVER_CLEAR)
# The tcp inside an object's box, grown by this, is holding it (holding()).
HELD_MARGIN = 0.005
# A LOOK's tcp above the rough thing's top, at best: the higher, the more
# the arm camera sees (the arm reaches about 0.14 m pointing down at 0.2 m
# out, so it is lower in practice). And how far apart the rings of look
# spots are, m: pointing down from there the arm camera, 39 mm off the
# tool's axis and 62 degrees across (the description), sees about 0.1 m
# each way on the floor. Both ESTIMATED.
LOOK_CLEAR = 0.12
LOOK_RING_M = 0.10

PHASE_IDLE = 'idle'
PHASE_PLANNING = 'planning'
PHASE_TRAVELLING = 'travelling'
PHASE_ARRIVED = 'arrived'
PHASE_BLOCKED = 'blocked'
PHASE_DONE = 'done'
# A thing only roughly placed (D-075): on the way to look, or looking;
# then not found where it was looked for, waiting for LOOK AROUND or FLY IT
# YOURSELF.
PHASE_LOOKING = 'looking'
PHASE_NOT_FOUND = 'not_found'

STATUS_PENDING = 'pending'
STATUS_CURRENT = 'current'
STATUS_REACHED = 'reached'
STATUS_UNREACHABLE = 'unreachable'

# Assisted mode's open and close, which gripper_teleop and magnet_teleop
# take: here, not in gripper_teleop, which imports cartesian_teleop.
GRIPPER_COMMAND_TOPIC = '/arm_teleop/gripper_command'
GRIP_CLOSE = 'close'
GRIP_OPEN = 'open'


@dataclass(frozen=True)
class Thing:
    """One SceneObject, as much of it as a leg needs."""

    name: str
    kind: str
    x: float
    y: float
    z: float           # its box's centre
    yaw: float         # about world z
    sx: float
    sy: float
    sz: float
    shape: str = 'box'
    held: bool = False  # /objects says it is between the jaws

    @property
    def top(self) -> float:
        return self.z + self.sz / 2.0

    def holds(self, p, margin=HELD_MARGIN) -> bool:
        """Whether point `p` (x, y, z) is inside this thing's box, grown by `margin`."""
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        dx, dy = p[0] - self.x, p[1] - self.y
        u, v = c * dx + s * dy, -s * dx + c * dy
        return (abs(u) <= self.sx / 2.0 + margin and abs(v) <= self.sy / 2.0 + margin
                and abs(p[2] - self.z) <= self.sz / 2.0 + margin)


def things_from_msg(msg) -> dict:
    """Return name -> Thing, from an arm_interfaces/SceneObjects."""
    out = {}
    for o in msg.objects:
        q = o.pose.orientation
        yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        out[o.name] = Thing(o.name, o.kind, o.pose.position.x, o.pose.position.y,
                            o.pose.position.z, yaw, o.size.x, o.size.y, o.size.z, o.shape,
                            bool(o.held))
    return out


def holding(things, tcp, reaching=''):
    """
    Return the thing in the jaws, or None, for a grab nobody confirmed.

    The one /objects says is held, else an `object` whose box the tcp
    (x, y, z) is inside: a tag localiser does not know what is held, but a
    cube seen in the jaws is placed round them. Not `reaching`, the thing
    a PICK UP is going down into, which is round the jaws before it is held.
    """
    for t in things.values():
        if t.held:
            return t
    for t in things.values():
        if t.kind == 'object' and t.name != reaching and t.holds(tcp):
            return t
    return None


@dataclass
class Waypoint:
    id: int  # noqa: A003 - AssistWaypoint's name for it
    object: str  # noqa: A003 - AssistWaypoint's name for it
    action: str


def look_spots(centre, ring, low=None, high=None, step=LOOK_RING_M):
    """
    Return the (x, y) spots of one round of looking for a thing roughly at `centre`.

    Round 0 is `centre` itself, moved inside `low` and `high` (the tcp's
    bounds) if it is past them: a thing by a wall is looked at from as near
    as the tool may go. Round k is 6k spots on a circle k `step`s out, from
    the side towards the arm's base round, those past the bounds left out.
    """
    x, y = float(centre[0]), float(centre[1])
    if ring <= 0:
        if low is not None and high is not None:
            x, y = min(max(x, low[0]), high[0]), min(max(y, low[1]), high[1])
        return [(x, y)]
    start = math.atan2(-y, -x)
    n = 6 * ring
    spots = [(x + ring * step * math.cos(start + 2.0 * math.pi * k / n),
              y + ring * step * math.sin(start + 2.0 * math.pi * k / n)) for k in range(n)]
    if low is not None and high is not None:
        spots = [(a, b) for a, b in spots
                 if low[0] <= a <= high[0] and low[1] <= b <= high[1]]
    return spots


def rings_left(centre, ring, low, high, step=LOOK_RING_M):
    """Whether any round after `ring` has a spot inside the walls."""
    far = max(math.hypot(a - centre[0], b - centre[1])
              for a in (low[0], high[0]) for b in (low[1], high[1]))
    return (ring + 1) * step <= far


@dataclass
class Look:
    """Looking for a step's thing that only a fixed camera has seen (D-075)."""

    waypoint_id: int
    object: str  # noqa: A003 - the waypoint's name for it
    centre: tuple          # (x, y) the rough place when the looking began
    ring: int = 0
    spots: list = field(default_factory=list)
    index: int = 0         # the spot looked at, or being gone to, now
    arrived_at: float = None   # monotonic, when the arm got to that spot

    @property
    def spot(self):
        return self.spots[self.index] if self.index < len(self.spots) else None


def wrap(angle):
    return math.atan2(math.sin(angle), math.cos(angle))


def down_rotation(theta):
    """Return the tcp pointing straight down (+z to the floor), +x (across the jaws) at theta."""
    x = kdl.Vector(math.cos(theta), math.sin(theta), 0.0)
    z = kdl.Vector(0.0, 0.0, -1.0)
    return kdl.Rotation(x, z * x, z)


def tilted_rotation(theta, heading, tilt):
    """
    Return the tcp pointing down and tipped out by `tilt` towards `heading`.

    down_rotation(theta), turned about the horizontal across `heading`, so
    its +z leans away from the base: (cos h sin t, sin h sin t, -cos t).
    """
    if not tilt:
        return down_rotation(theta)
    axis = kdl.Vector(-math.sin(heading), math.cos(heading), 0.0)
    return kdl.Rotation.Rot(axis, -tilt) * down_rotation(theta)


def approach_point(target, heading, tilt, standoff):
    """Return the tcp `standoff` back along a tool tipped by `tilt` from `target`'s top centre."""
    back = standoff * math.sin(tilt)
    return kdl.Vector(target.x - back * math.cos(heading), target.y - back * math.sin(heading),
                      target.top + standoff * math.cos(tilt))


def tilted_approaches():
    """(tilt, standoff) to try for a MOVE TO, in order: the closest, then the least tipped."""
    return [(tilt, standoff) for standoff in STANDOFFS for tilt in TILTS]


def choose_theta(current, thing):
    """
    Return where to turn the jaws.

    Across one of a box's faces, the turn nearest `current` (the tcp's +x
    heading now). A cylinder is the same from every side, so it keeps
    `current`. The jaws are symmetric, so a quarter turn covers every face
    either way round.
    """
    if thing is None or thing.shape == 'cylinder':
        return current
    options = [thing.yaw + k * math.pi / 2.0 for k in range(4)]
    return min(options, key=lambda t: abs(wrap(t - current)))


def hanging(held, grip=0.0):
    """
    Return how far, m, the held thing's bottom hangs below the tcp; 0 with nothing held.

    `grip` is how far above the thing's centre the jaws closed (teleop notes
    it at the confirm): the guard stops a pick up short of the centre.
    """
    return 0.0 if held is None else held.sz / 2.0 + grip


def descent_heights(target, action, held, grip=0.0):
    """(best hover z, lowest hover z, final z or None) for the tcp over `target`."""
    below = hanging(held, grip)
    if action == LOOK:
        return target.top + below + LOOK_CLEAR, target.top + below + 2 * MIN_CLEAR, None
    if action == 'put_down':
        return (target.top + below + HOVER_CLEAR, target.top + below + MIN_CLEAR,
                target.top + PUT_GAP + below)
    final = target.z if action == 'pick_up' else None
    return target.top + HOVER_CLEAR, target.top + 2 * MIN_CLEAR, final


def over_heights(things, best_hover, low_hover, held, grip, ceiling):
    """
    Return the heights to try for the point above a waypoint, highest first.

    The best clears the tallest thing (and what hangs from the jaws) by
    TRAVEL_CLEAR and the thing itself by HOVER_CLEAR; the lowest leaves
    MIN_CLEAR. Pointing straight down the myCobot reaches only so high
    (about 0.14 m at 0.2 m out), so the leg takes the highest of these it
    can reach: a tower's third block is put down from lower than its first.
    """
    tallest = max((t.top for t in things.values()), default=0.0)
    below = hanging(held, grip)
    best = max(best_hover, tallest + below + TRAVEL_CLEAR)
    low = max(low_hover, tallest + below + MIN_CLEAR)
    if ceiling is not None:
        best = min(best, ceiling)
    if low > best + 1e-9:
        return []
    steps = int(math.floor((best - low) / HEIGHT_STEP + 1e-9))
    return [best - k * HEIGHT_STEP for k in range(steps + 1)] + (
        [low] if best - steps * HEIGHT_STEP > low + 1e-9 else [])


def pointing_error(frame):
    """Angle, rad, between the tool's +z and straight down."""
    z = frame.M.UnitZ()
    return math.acos(max(-1.0, min(1.0, -z[2] / max(z.Norm(), 1e-12))))


@dataclass
class Leg:
    """A planned leg: joint vectors from its start to the waypoint."""

    path: list
    waypoint_id: int
    s: float = 0.0              # where the arm is along it: 0 .. len(path) - 1
    target_at: tuple = ()       # where the waypoint's thing was when planned
    approached: bool = False    # moved by hand once there: it no longer follows its target

    @property
    def end(self) -> float:
        return float(len(self.path) - 1)

    @property
    def arrived(self) -> bool:
        return self.s >= self.end - ARRIVED_EPS

    @property
    def progress(self) -> float:
        return 1.0 if self.end <= 0 else self.s / self.end

    def at(self, s):
        i = min(int(math.floor(s)), len(self.path) - 2) if len(self.path) > 1 else 0
        if len(self.path) == 1:
            return list(self.path[0])
        f = s - i
        a, b = self.path[i], self.path[i + 1]
        return [float(x + (y - x) * f) for x, y in zip(a, b)]


def advance(leg, direction, ceilings):
    """
    Move `leg.s` one tick, and return the joint vector to command.

    Forward (direction > 0) or back, no joint faster than its ceiling (rad
    this tick).
    """
    budget = 1.0
    s = leg.s
    while budget > 1e-12:
        if direction > 0:
            if s >= leg.end - ARRIVED_EPS:
                s = leg.end
                break
            i = int(math.floor(s + 1e-12))
            i = min(i, len(leg.path) - 2)
            frac = s - i
            span = max(abs(b - a) / max(c, 1e-12)
                       for a, b, c in zip(leg.path[i], leg.path[i + 1], ceilings))
            left = (1.0 - frac) * span
            if span <= 1e-12 or budget >= left:
                s = float(i + 1)
                budget -= left
            else:
                s += budget / span
                budget = 0.0
        else:
            if s <= ARRIVED_EPS:
                s = 0.0
                break
            i = int(math.ceil(s - 1e-12))
            i = max(i, 1)
            frac = i - s
            span = max(abs(b - a) / max(c, 1e-12)
                       for a, b, c in zip(leg.path[i - 1], leg.path[i], ceilings))
            left = (1.0 - frac) * span
            if span <= 1e-12 or budget >= left:
                s = float(i - 1)
                budget -= left
            else:
                s -= budget / span
                budget = 0.0
    leg.s = s
    return leg.at(s)


class LegPlanner:
    """
    Plans legs against the arm it is handed.

      fk(q) -> kdl.Frame of the tcp in base_link
      ik(frame, seed) -> q, or None if it did not converge within the stops
      violation(q) -> metres the worst link is outside the enclosure, or an
                      array of such depths, each held to its own start
                      (teleop gives two: the walls and the self check)
      joint_plan(a, b, valid) -> a generator as plan_joint_path, returning
                                 waypoints after a, or None
      ceiling, floor -> the highest and lowest the tcp may go, or None:
                        teleop's ee_bounds, which its own jogging keeps to
      skin, tolerance -> the guard's BODY_SKIN and BODY_TOLERANCE
    """

    def __init__(self, fk, ik, violation, joint_plan, ceiling, skin, tolerance,
                 floor=None, limits=None, seeds=()):
        self.fk = fk
        self.ik = ik
        self.limits = limits
        self.seeds = list(seeds)
        self.violation = violation
        self.joint_plan = joint_plan
        self.ceiling = ceiling
        self.floor = floor
        self.skin = skin
        self.tolerance = tolerance

    def _final(self, target, action, held, grip=0.0):
        """(best hover z, lowest hover z, final z or None, why not), the floor applied."""
        best, low, final_z = descent_heights(target, action, held, grip)
        if final_z is not None and self.floor is not None and final_z < self.floor:
            if action == 'pick_up' and self.floor >= target.top:
                return best, low, None, (f'{target.name} is too low for the jaws to '
                                         'reach inside the enclosure')
            # Anywhere inside the thing's height still grips it (the twin's
            # rule, sim_scenes.py); a put down stops a little higher.
            final_z = self.floor
        return best, low, final_z, None

    # --- pieces -------------------------------------------------------------

    def _solve(self, frame, seed):
        q = self.ik(frame, seed)
        if q is None:
            return None
        got = self.fk(q)
        if (got.p - frame.p).Norm() > POSITION_TOL:
            return None
        if abs(pointing_error(got) - pointing_error(frame)) > POINTING_TOL:
            return None
        return q

    def _restarts(self):
        if not self.limits:
            return []
        rng = np.random.default_rng(RESTART_SEED)
        lows = np.array([lo for lo, _ in self.limits])
        highs = np.array([hi for _, hi in self.limits])
        return [list(lows + (highs - lows) * rng.random(len(lows))) for _ in range(RESTARTS)]

    def _solve_any(self, p, thetas, seed, valid, tilt=0.0, heading=0.0):
        """
        Solve pointing down at `p` (tipped by `tilt`), whichever jaw turn and seed answers.

        A generator: tries each turn in `thetas` from `seed`, the extra seeds
        and the restarts, and returns (q, theta) nearest `seed` in the
        joints, or (None, None). Yields between attempts.
        """
        best, best_theta, best_gap = None, None, None
        for k, start in enumerate([list(seed)] + self.seeds + self._restarts()):
            for theta in thetas:
                q = self._solve(kdl.Frame(tilted_rotation(theta, heading, tilt), p), start)
                if q is not None and valid(q):
                    gap = max(abs(a - b) for a, b in zip(q, seed))
                    if best is None or gap < best_gap:
                        best, best_theta, best_gap = q, theta, gap
            if best is not None and k == 0:
                break                       # found from where the arm is: nearest
            yield None
        return best, best_theta

    def _line(self, q_start, p_from, p_to, rot, valid, partial=False):
        """
        Joint vectors along the straight line p_from -> p_to, or None.

        `partial`: stop at the last pose the guard allows instead, and
        return what came before it (possibly nothing).
        """
        length = (p_to - p_from).Norm()
        steps = max(1, int(math.ceil(length / SAMPLE_STEP)))
        out, seed = [], q_start
        for k in range(1, steps + 1):
            p = p_from + (p_to - p_from) * (k / steps)
            q = self._solve(kdl.Frame(rot, p), seed)
            if q is None or max(abs(a - b) for a, b in zip(q, seed)) > MAX_JOINT_JUMP:
                return out if partial else None
            if not valid(q):
                return out if partial else None
            out.append(q)
            seed = q
        return out

    # --- a whole leg --------------------------------------------------------

    def plan(self, q0, waypoint, things, held, grip=0.0):
        """
        Plan the leg from q0 to `waypoint`.

        A generator: yields None while working, returns (Leg, None) or
        (None, why). Slow parts yield, so it can run between control ticks.
        """
        target = things.get(waypoint.object)
        if target is None:
            return None, f'{waypoint.object} is not where anything can see it'
        if waypoint.action not in ACTIONS + (LOOK,):
            return None, f'"{waypoint.action}" is not something the arm can do'
        if waypoint.action == 'put_down' and held is None:
            return None, 'there is nothing in the jaws to put down'
        if waypoint.action == 'pick_up' and target.kind != 'object':
            return None, f'{waypoint.object} is not something to pick up'
        if held is not None and held.name == waypoint.object:
            return None, f'{waypoint.object} is in the jaws already'

        # violation() may give several depths (teleop's walls and its self
        # check), each held to its own start: elementwise.
        limit = np.maximum(self.skin, np.asarray(self.violation(q0)) + self.tolerance)

        def valid(q):
            return bool(np.all(np.asarray(self.violation(q)) <= limit))

        start = self.fk(q0)
        theta = choose_theta(math.atan2(start.M.UnitX()[1], start.M.UnitX()[0]), target)
        # The jaw turns that grip the same: a box's four faces, a cylinder's
        # any (a quarter turn apart, to give the IK room).
        thetas = [theta + k * math.pi / 2.0 for k in (0, 1, -1, 2)]
        rot = down_rotation(theta)
        best_hover, low_hover, final_z, why = self._final(target, waypoint.action, held, grip)
        if why:
            return None, why
        others = {n: t for n, t in things.items() if held is None or n != held.name}
        heights = over_heights(others, best_hover, low_hover, held, grip, self.ceiling)
        if not heights:
            return None, 'it is too tall to get above inside the enclosure'

        # The highest point above it the arm can point straight down at.
        q_over = None
        for z in heights:
            q_over, found = yield from self._solve_any(
                kdl.Vector(target.x, target.y, z), thetas, q0, valid)
            if q_over is not None:
                z_travel, theta = z, found
                break
        if q_over is None:
            if waypoint.action in (MOVE_TO, LOOK):
                return (yield from self._plan_tilted(q0, waypoint, target, others, held, grip,
                                                     thetas, valid, start))
            return None, f'the arm cannot point straight down above {waypoint.object}'
        rot = down_rotation(theta)
        # A LOOK stops where it got to: no lower than it has to be.
        hover_z = z_travel if waypoint.action == LOOK else min(best_hover, z_travel)
        up = kdl.Vector(start.p[0], start.p[1], z_travel)
        over = kdl.Vector(target.x, target.y, z_travel)
        hover = kdl.Vector(target.x, target.y, hover_z)
        path = [list(q0)]
        yield None

        # 1. To above it, pointing down: in straight lines from a tool that
        # already points down, else by a joint-space plan.
        lines = None
        if pointing_error(start) <= ALREADY_DOWN:
            rise = self._line(q0, start.p, up, rot, valid)
            if rise is not None:
                across = self._line(rise[-1] if rise else q0, up, over, rot, valid)
                if across is not None:
                    lines = rise + across
        if lines is None:
            # The joint-space way there keeps the tcp, and what it carries,
            # over the tallest thing (or no lower than it started): the walls
            # alone would let it sweep through a tower on the way. The tcp
            # only; the links and jaws are not checked against the things.
            tallest = max((o.top for o in others.values()), default=0.0)
            keep_above = min(start.p[2], tallest + hanging(held, grip) + MIN_CLEAR) - 1e-3

            def over_things(q):
                return valid(q) and self.fk(q).p[2] >= keep_above

            joints = yield from self.joint_plan(q0, q_over, over_things)
            if joints is None:
                return None, f'no way to above {waypoint.object} stays inside the enclosure'
            lines = [list(q) for q in joints]
        path += lines
        yield None

        # 2. Straight down, or nothing.
        if hover_z < z_travel - 1e-9:
            down = self._line(path[-1], over, hover, rot, valid)
            if down is None:
                return None, f'the arm cannot come straight down over {waypoint.object}'
            path += down
        if final_z is not None:
            last = self._line(path[-1], hover, kdl.Vector(target.x, target.y, final_z), rot,
                              valid, partial=True)
            reached = self.fk(last[-1]).p[2] if last else hover_z
            if waypoint.action == 'pick_up' and reached > target.top - MIN_GRIP_DEPTH:
                return None, (f'the jaws cannot get low enough round {waypoint.object} '
                              'inside the enclosure')
            if waypoint.action == 'put_down' and reached > final_z + MAX_DROP:
                return None, (f'the arm cannot get low enough to put it down on '
                              f'{waypoint.object}')
            path += last
        return Leg(path=[np.array(q, dtype=float) for q in path], waypoint_id=waypoint.id,
                   target_at=(target.x, target.y, target.z)), None

    def _plan_tilted(self, q0, waypoint, target, others, held, grip, thetas, valid, start):
        """
        Plan a MOVE TO the arm cannot point straight down over: near it, looking at it.

        A generator, as plan(). The first of tilted_approaches() the arm
        reaches inside the floor and ceiling. The way there is a joint-space
        plan keeping the tcp over the things, as plan()'s is, to a point back
        along the tool's axis high enough for that rule, then straight in.
        """
        tallest = max((o.top for o in others.values()), default=0.0)
        keep_above = min(start.p[2], tallest + hanging(held, grip) + MIN_CLEAR) - 1e-3
        heading = math.atan2(target.y, target.x)

        def over_things(q):
            return valid(q) and self.fk(q).p[2] >= keep_above

        why = f"{waypoint.object} is out of the arm's reach"
        for tilt, standoff in tilted_approaches():
            p = approach_point(target, heading, tilt, standoff)
            if (self.floor is not None and p[2] < self.floor) or (
                    self.ceiling is not None and p[2] > self.ceiling):
                continue
            rise = max(0.0, keep_above + 1e-3 - p[2])
            back = approach_point(target, heading, tilt, standoff + rise / math.cos(tilt))
            if self.ceiling is not None and back[2] > self.ceiling:
                continue
            q_back, theta = yield from self._solve_any(back, thetas, q0, valid, tilt, heading)
            if q_back is None:
                continue
            closing = []
            if rise > 0.0:
                closing = self._line(q_back, back, p, tilted_rotation(theta, heading, tilt),
                                     valid)
                if closing is None:
                    continue
            joints = yield from self.joint_plan(q0, q_back, over_things)
            if joints is None:
                why = f'no way to near {waypoint.object} stays inside the enclosure'
                continue
            path = [list(q0)] + [list(q) for q in joints] + [list(q) for q in closing]
            return Leg(path=[np.array(q, dtype=float) for q in path], waypoint_id=waypoint.id,
                       target_at=(target.x, target.y, target.z)), None
        return None, why

    def _reaches_tilted(self, seeds, target):
        """Whether any of tilted_approaches() to `target` has an IK answer."""
        heading = math.atan2(target.y, target.x)
        for tilt, standoff in tilted_approaches():
            p = approach_point(target, heading, tilt, standoff)
            if (self.floor is not None and p[2] < self.floor) or (
                    self.ceiling is not None and p[2] > self.ceiling):
                continue
            frames = [kdl.Frame(tilted_rotation(choose_theta(t, target), heading, tilt), p)
                      for t in (0.0, math.pi / 2.0)]
            if any(self._solve(f, seed) is not None for seed in seeds for f in frames):
                return True
        return False

    def reachable(self, q_seeds, waypoint, things, held, grip=0.0):
        """
        Say why `waypoint` cannot be reached at all, or None if it can.

        Its lowest hover and its end pose are solved.
        """
        target = things.get(waypoint.object)
        if target is None:
            return f'{waypoint.object} is not where anything can see it'
        if waypoint.action == 'pick_up' and target.kind != 'object':
            return f'{waypoint.object} is not something to pick up'
        if held is not None and held.name == waypoint.object:
            # A GO TO to it is done when its leg starts (cartesian_teleop).
            if waypoint.action == MOVE_TO:
                return None
            return f'{waypoint.object} is in the jaws already'
        _best, low_hover, final_z, why = self._final(target, waypoint.action, held, grip)
        if why:
            return why
        if self.ceiling is not None and low_hover > self.ceiling:
            return 'it is too tall to get above inside the enclosure'
        seeds = list(q_seeds) + self.seeds + self._restarts()
        for z in [low_hover] + ([final_z] if final_z is not None else []):
            p = kdl.Vector(target.x, target.y, z)
            frames = [kdl.Frame(down_rotation(choose_theta(t, target)), p)
                      for t in (0.0, math.pi / 2.0)]
            if not any(self._solve(f, seed) is not None for seed in seeds for f in frames):
                if waypoint.action == MOVE_TO:
                    if self._reaches_tilted(seeds, target):
                        return None
                    return f"{waypoint.object} is out of the arm's reach"
                return f'the arm cannot reach {waypoint.object} pointing down'
        return None


def moved_since_planned(leg, thing):
    """Return how far, m, `thing` is from where `leg` was planned to it."""
    if leg is None or thing is None or not leg.target_at:
        return 0.0
    x, y, z = leg.target_at
    return math.sqrt((thing.x - x) ** 2 + (thing.y - y) ** 2 + (thing.z - z) ** 2)


@dataclass
class Sequencer:
    """
    Which waypoint is current, which are reached, and what is held.

    The motion is a Leg; this is the bookkeeping round it: the plan as the
    station last sent it, statuses that follow each waypoint's id through a
    reorder, and the confirm's effect.
    """

    plan: list = field(default_factory=list)
    reached: set = field(default_factory=set)
    unreachable: dict = field(default_factory=dict)   # id -> why
    target: int = -1
    held: str = ''

    def set_plan(self, waypoints):
        """Take a new list. The current waypoint stays current if it is still in it."""
        current = self.plan[self.target].id if 0 <= self.target < len(self.plan) else None
        self.plan = list(waypoints)
        ids = {w.id for w in self.plan}
        self.reached &= ids
        self.unreachable = {i: w for i, w in self.unreachable.items() if i in ids}
        index = [w.id for w in self.plan]
        if current in index:
            self.target = index.index(current)
        else:
            self.target = self.first_pending()

    def first_pending(self):
        for i, w in enumerate(self.plan):
            if w.id not in self.reached:
                return i
        return -1

    @property
    def current(self):
        return self.plan[self.target] if 0 <= self.target < len(self.plan) else None

    @property
    def done(self) -> bool:
        return bool(self.plan) and all(w.id in self.reached for w in self.plan)

    def step(self, delta):
        """Make the previous or next waypoint current. False if there is none."""
        if not self.plan:
            return False
        new = self.target + delta if self.target >= 0 else (0 if delta > 0 else len(self.plan) - 1)
        if not 0 <= new < len(self.plan):
            return False
        self.target = new
        return True

    def confirm(self):
        """Mark the current waypoint reached. Returns the gripper command, or None."""
        w = self.current
        if w is None:
            return None
        self.reached.add(w.id)
        grip = None
        if w.action == 'pick_up':
            self.held, grip = w.object, GRIP_CLOSE
        elif w.action == 'put_down':
            self.held, grip = '', GRIP_OPEN
        following = [i for i in range(self.target + 1, len(self.plan))
                     if self.plan[i].id not in self.reached]
        self.target = following[0] if following else self.first_pending()
        return grip

    def statuses(self):
        out = []
        for i, w in enumerate(self.plan):
            if w.id in self.reached:
                out.append(STATUS_REACHED)
            elif w.id in self.unreachable:
                out.append(STATUS_UNREACHABLE)
            elif i == self.target:
                out.append(STATUS_CURRENT)
            else:
                out.append(STATUS_PENDING)
        return out
