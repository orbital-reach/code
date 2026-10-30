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

The travel height is only what clears the tallest thing, and what is held,
by TRAVEL_CLEAR: pointing straight down, the myCobot reaches no higher than
about 0.14-0.15 m at 0.2 m out (measured on its URDF, 2026-10-29), so
"rise to where the tool started" asked the impossible from the screen arm's
start pose, at 0.207 m.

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

ACTIONS = ('move_to', 'pick_up', 'put_down')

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
# Random restarts for a pose far from where the arm is: LMA from a tool
# pointing forward cannot find one pointing down by itself (2026-10-29, the
# screen arm's start pose). Seeded, so a pose always plans the same way.
RESTARTS = 16
RESTART_SEED = 20261029

PHASE_IDLE = 'idle'
PHASE_PLANNING = 'planning'
PHASE_TRAVELLING = 'travelling'
PHASE_ARRIVED = 'arrived'
PHASE_BLOCKED = 'blocked'
PHASE_DONE = 'done'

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

    @property
    def top(self) -> float:
        return self.z + self.sz / 2.0


def things_from_msg(msg) -> dict:
    """Return name -> Thing, from an arm_interfaces/SceneObjects."""
    out = {}
    for o in msg.objects:
        q = o.pose.orientation
        yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        out[o.name] = Thing(o.name, o.kind, o.pose.position.x, o.pose.position.y,
                            o.pose.position.z, yaw, o.size.x, o.size.y, o.size.z, o.shape)
    return out


@dataclass
class Waypoint:
    id: int  # noqa: A003 - AssistWaypoint's name for it
    object: str  # noqa: A003 - AssistWaypoint's name for it
    action: str


def wrap(angle):
    return math.atan2(math.sin(angle), math.cos(angle))


def down_rotation(theta):
    """Return the tcp pointing straight down (+z to the floor), +x (across the jaws) at theta."""
    x = kdl.Vector(math.cos(theta), math.sin(theta), 0.0)
    z = kdl.Vector(0.0, 0.0, -1.0)
    return kdl.Rotation(x, z * x, z)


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


def descent_heights(target, action, held):
    """(hover z, final z or None) for the tcp over `target`."""
    if action == 'put_down':
        held_height = held.sz if held is not None else 0.0
        hover = target.top + held_height + HOVER_CLEAR
        return hover, target.top + PUT_GAP + held_height / 2.0
    hover = target.top + HOVER_CLEAR
    if action == 'pick_up':
        return hover, target.z
    return hover, None


def travel_height(things, hover_z, held, ceiling):
    """Over the tallest thing (and what is held) with room, under the ceiling."""
    tallest = max((t.top for t in things.values()), default=0.0)
    carried = held.sz if held is not None else 0.0
    z = max(hover_z, tallest + carried + TRAVEL_CLEAR)
    return min(z, ceiling) if ceiling is not None else z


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
      violation(q) -> metres the worst link is outside the enclosure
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

    def _final(self, target, action, held):
        """(hover z, final z or None, why not) with the floor applied."""
        hover_z, final_z = descent_heights(target, action, held)
        if final_z is not None and self.floor is not None and final_z < self.floor:
            if action == 'pick_up' and self.floor >= target.top:
                return hover_z, None, (f'{target.name} is too low for the jaws to '
                                       'reach inside the enclosure')
            # Anywhere inside the thing's height still grips it (the twin's
            # rule, sim_scenes.py); a put down stops a little higher.
            final_z = self.floor
        return hover_z, final_z, None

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

    def _solve_any(self, p, thetas, seed, valid):
        """
        Solve pointing down at `p`, whichever jaw turn and seed answers.

        A generator: tries each turn in `thetas` from `seed`, the extra seeds
        and the restarts, and returns (q, theta) nearest `seed` in the
        joints, or (None, None). Yields between attempts.
        """
        best, best_theta, best_gap = None, None, None
        for k, start in enumerate([list(seed)] + self.seeds + self._restarts()):
            for theta in thetas:
                q = self._solve(kdl.Frame(down_rotation(theta), p), start)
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

    def plan(self, q0, waypoint, things, held):
        """
        Plan the leg from q0 to `waypoint`.

        A generator: yields None while working, returns (Leg, None) or
        (None, why). Slow parts yield, so it can run between control ticks.
        """
        target = things.get(waypoint.object)
        if target is None:
            return None, f'{waypoint.object} is not where anything can see it'
        if waypoint.action not in ACTIONS:
            return None, f'"{waypoint.action}" is not something the arm can do'
        if waypoint.action == 'put_down' and held is None:
            return None, 'there is nothing in the jaws to put down'
        if waypoint.action == 'pick_up' and target.kind != 'object':
            return None, f'{waypoint.object} is not something to pick up'

        limit = max(self.skin, self.violation(q0) + self.tolerance)

        def valid(q):
            return self.violation(q) <= limit

        start = self.fk(q0)
        theta = choose_theta(math.atan2(start.M.UnitX()[1], start.M.UnitX()[0]), target)
        # The jaw turns that grip the same: a box's four faces, a cylinder's
        # any (a quarter turn apart, to give the IK room).
        thetas = [theta + k * math.pi / 2.0 for k in (0, 1, -1, 2)]
        rot = down_rotation(theta)
        hover_z, final_z, why = self._final(target, waypoint.action, held)
        if why:
            return None, why
        others = {n: t for n, t in things.items() if held is None or n != held.name}
        z_travel = travel_height(others, hover_z, held, self.ceiling)
        if self.ceiling is not None and hover_z > self.ceiling:
            return None, 'it is too tall to get above inside the enclosure'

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
            carried = held.sz if held is not None else 0.0
            keep_above = min(start.p[2], tallest + carried + TRAVEL_CLEAR / 2.0) - 1e-3

            def over_things(q):
                return valid(q) and self.fk(q).p[2] >= keep_above

            q_over, theta = yield from self._solve_any(over, thetas, q0, valid)
            if q_over is None:
                return None, f'the arm cannot point straight down above {waypoint.object}'
            rot = down_rotation(theta)
            joints = yield from self.joint_plan(q0, q_over, over_things)
            if joints is None:
                return None, f'no way to above {waypoint.object} stays inside the enclosure'
            lines = [list(q) for q in joints]
        path += lines
        yield None

        # 2. Straight down, or nothing.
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

    def reachable(self, q_seeds, waypoint, things, held):
        """Why `waypoint` cannot be reached at all, or None: its end poses solved."""
        target = things.get(waypoint.object)
        if target is None:
            return f'{waypoint.object} is not where anything can see it'
        if waypoint.action == 'pick_up' and target.kind != 'object':
            return f'{waypoint.object} is not something to pick up'
        hover_z, final_z, why = self._final(target, waypoint.action, held)
        if why:
            return why
        if self.ceiling is not None and hover_z > self.ceiling:
            return 'it is too tall to get above inside the enclosure'
        seeds = list(q_seeds) + self.seeds + self._restarts()
        for z in [hover_z] + ([final_z] if final_z is not None else []):
            p = kdl.Vector(target.x, target.y, z)
            frames = [kdl.Frame(down_rotation(choose_theta(t, target)), p)
                      for t in (0.0, math.pi / 2.0)]
            if not any(self._solve(f, seed) is not None for seed in seeds for f in frames):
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
