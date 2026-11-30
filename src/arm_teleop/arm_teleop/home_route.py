"""
HOME's way home, round things nobody has told it about (D-076).

Nothing tells teleop where the things in the enclosure stand, or how tall
they are: blocks, a teacher's tagged objects, a mission's decor. What is
known is that they stand on the floor, and that HOME's old way, the
straight joint-space line, often dragged the tool sideways while it was
still down among them. So HOME goes up first, across high, and down only
where HOME itself is:

  1. UP: the tool straight up from where it is (lift), holding its
     orientation while the arm can, which keeps whatever is in the jaws
     level, and tilting it by at most TILT_STEP a LIFT_STEP where it
     cannot. It stops where the arm goes no higher, or once it is as high
     as the top of HOME's column (below): higher would buy nothing,
     since the crossing is held to the lower of the two.
  2. ACROSS: a joint-space plan between the top of that lift and the top
     of HOME's column, keeping the arm no lower than the lower of the two.
  3. DOWN: HOME's column, the lift from HOME, run backwards: straight
     down into HOME. Whatever stands under HOME is under HOME's own pose
     too, so coming down there risks nothing HOME did not.

How high the arm is, is its CLEARANCE: the lowest corner of any link or
tool part further than BASE_RADIUS from the base axis. Nothing can stand
inside that radius, which is the base's own footprint (0.09 x 0.097 m),
and link1, the only moving link that never leaves it, is left out with it.

Two starts keep the straight way:

  - On PARK's line (PARK_LINE_NEAR): TURN ARM ON wakes the arm at rest and
    the station presses HOME, and the way out is PARK's own line back up,
    the move the real arm was rehearsed with (D-024). The rest pose lies
    outside the body guard, beside the table, and is no place for a new
    motion. cartesian_teleop passes park_q only when PARK comes down that
    line; when the line would dip lower than the rest pose, PARK comes
    down by this same planner instead (2026-11-30), and so does HOME go up.
  - Close by (SHORT_HOP): a straight line that never goes lower than both
    ends and moves the tool no more than SHORT_HOP sideways. Without it, h
    pressed a centimetre from HOME would go up and come back down.

When the crossing cannot be planned in CROSS_MAX_ITERS, HOME goes the old
way, the straight line or plan_joint_path round the walls, so it never
fails where it used to succeed.

Everything here is plain Python against callables cartesian_teleop hands
in, so it is tested with no ROS graph (test_home_route.py):

  fk(q) -> kdl.Frame of the tool point in base_link
  ik(frame, seed, hold) -> q within the joint limits, or None. hold True:
      the whole frame, or None if the solver did not converge. hold False:
      the position alone, whatever the solver says; the caller checks.
  valid(q) -> whether q is allowed at all (the enclosure guard)
  clearance_of(q) -> the arm's clearance at q, metres
  plan(a, b, valid, max_iters) -> a generator as plan_joint_path
"""

import math

import numpy as np
import PyKDL as kdl

# m from the base axis: corners nearer than this are the base's footprint
# and never count against the clearance. The base box is 0.09 x 0.097 m
# (half its diagonal 0.066 m); link1 reaches 0.044 m out (measured on the
# URDF over 3000 random poses, 2026-11-18).
BASE_RADIUS = 0.07
LIFT_STEP = 0.005             # m between IK samples going up
MAX_LIFT = 1.0                # m: a lift never goes further, whatever
LIFT_JUMP = 0.25              # rad between neighbouring samples; more is a flip
POSITION_TOL = 0.002          # m, an IK answer this far off its target is refused
HOLD_TOL = math.radians(3.0)  # off the orientation held: not holding it
TILT_STEP = math.radians(5.0)  # most the tool may turn in one LIFT_STEP
CLEARANCE_EPS = 1e-4          # m a lift step may dip and still count as level
# m the crossing may come under the lower of its two ends: the RRT checks
# poses every PLAN_RESOLUTION, and the walk between them is checked only
# against the walls. ESTIMATED.
CLEARANCE_SLACK = 0.005
# m the tool may move sideways on a straight line home that keeps it no
# lower than both ends: closer than this, HOME goes straight. ESTIMATED.
SHORT_HOP = 0.03
HOP_RESOLUTION = 0.02         # rad between checks of that line
# rad: a start this near PARK's line (largest joint gap) goes back along it.
# Wider than the real arm's few degrees between command and reading.
# ESTIMATED.
PARK_LINE_NEAR = 0.1
# RRT iterations for the crossing before HOME goes the old way instead.
CROSS_MAX_ITERS = 1000

ROUTE_OVER = 'over'           # up, across, down
ROUTE_NEAR = 'near'           # close by: the straight line
ROUTE_PARK_LINE = 'park line'  # back along PARK's line
ROUTE_DIRECT = 'direct'       # the old way: the crossing could not be planned


def clearance(points, base_radius=BASE_RADIUS):
    """Lowest z of the points (rows x, y, z) further than base_radius out; inf if none."""
    pts = np.asarray(points, dtype=float).reshape(-1, 3)
    far = pts[np.hypot(pts[:, 0], pts[:, 1]) > base_radius]
    return float(far[:, 2].min()) if len(far) else math.inf


def turn_between(a, b):
    """Return the angle, rad, of the rotation from kdl.Rotation a to b."""
    return (a.Inverse() * b).GetRotAngle()[0]


def near_line(q, a, b, tol):
    """Whether q is within tol (largest joint gap) of the joint-space segment a-b."""
    q, a, b = (np.asarray(v, dtype=float) for v in (q, a, b))
    d = b - a
    length2 = float(d @ d)
    s = 0.0 if length2 == 0.0 else min(1.0, max(0.0, float((q - a) @ d) / length2))
    return float(np.max(np.abs(q - (a + s * d)))) <= tol


def _lift_step(target, seed, fk, ik):
    """One sample up: holding the orientation if the arm can, else tilting a little."""
    for hold, turn_ok in ((True, HOLD_TOL), (False, TILT_STEP)):
        q = ik(target, seed, hold)
        if q is None:
            continue
        got = fk(q)
        if (got.p - target.p).Norm() > POSITION_TOL:
            continue
        if turn_between(got.M, target.M) > turn_ok:
            continue
        if max(abs(a - b) for a, b in zip(q, seed)) > LIFT_JUMP:
            continue
        return q, got
    return None, None


def lift(q0, fk, ik, valid, clearance_of, cap=math.inf):
    """
    Take the tool straight up from q0. A generator; returns the joint vectors.

    Samples LIFT_STEP apart, q0 not among them; [] if the first step up
    cannot be taken. Stops at the first sample the arm cannot reach
    (_lift_step), that is not `valid`, or that would lower the clearance,
    and once the clearance is `cap` or more.
    """
    start = fk(q0)
    x, y, z0 = start.p[0], start.p[1], start.p[2]
    rot, seed, height = start.M, list(q0), clearance_of(q0)
    out = []
    k = 0
    while height < cap and (k + 1) * LIFT_STEP <= MAX_LIFT:
        k += 1
        q, got = _lift_step(kdl.Frame(rot, kdl.Vector(x, y, z0 + k * LIFT_STEP)), seed, fk, ik)
        if q is None or not valid(q):
            break
        c = clearance_of(q)
        if c < height - CLEARANCE_EPS:
            break
        out.append(q)
        seed, rot, height = q, got.M, c
        yield None
    return out


def _sideways(fk, qs):
    """Return how far, m, the tool point moves across the floor through qs."""
    total, prev = 0.0, fk(qs[0]).p
    for q in qs[1:]:
        p = fk(q).p
        total += math.hypot(p[0] - prev[0], p[1] - prev[1])
        prev = p
    return total


def _near(q0, q_home, fk, valid, clearance_of):
    """
    Whether the straight line q0 -> q_home is a short hop. A generator.

    It must keep the arm no lower than both ends (less CLEARANCE_SLACK)
    and move the tool no more than SHORT_HOP across the floor.
    """
    a, b = np.asarray(q0, dtype=float), np.asarray(q_home, dtype=float)
    n = max(1, int(math.ceil(float(np.max(np.abs(b - a))) / HOP_RESOLUTION)))
    floor = min(clearance_of(q0), clearance_of(q_home)) - CLEARANCE_SLACK
    prev = fk(list(a)).p
    moved = 0.0
    for k in range(1, n + 1):
        q = list(a + (b - a) * (k / n))
        p = fk(q).p
        moved += math.hypot(p[0] - prev[0], p[1] - prev[1])
        prev = p
        if moved > SHORT_HOP or not valid(q) or clearance_of(q) < floor:
            return False
        if k % 8 == 0:
            yield None
    return True


def plan_home(q0, q_home, fk, ik, valid, clearance_of, plan, park_q=None):
    """
    Plan HOME's way from q0 to q_home. A generator; returns (path, how, floor).

    path: joint vectors after q0, ending exactly at q_home, or None if
    there is no way at all. how: one of the ROUTE_ names. floor: the
    clearance the crossing kept to, m, for ROUTE_OVER; else None.
    """
    q0, q_home = list(q0), list(q_home)
    if park_q and near_line(q0, q_home, park_q, PARK_LINE_NEAR):
        path = yield from plan(q0, q_home, valid, None)
        return _finish(path), ROUTE_PARK_LINE, None
    if (yield from _near(q0, q_home, fk, valid, clearance_of)):
        return [list(q_home)], ROUTE_NEAR, None

    down = yield from lift(q_home, fk, ik, valid, clearance_of)
    column_top = down[-1] if down else q_home
    up = yield from lift(q0, fk, ik, valid, clearance_of, cap=clearance_of(column_top))
    a = up[-1] if up else q0
    floor = min(clearance_of(a), clearance_of(column_top)) - CLEARANCE_SLACK

    def high(q):
        return valid(q) and clearance_of(q) >= floor

    across = yield from plan(a, column_top, high, CROSS_MAX_ITERS)
    if across is not None:
        path = ([list(q) for q in up] + [list(q) for q in across]
                + [list(q) for q in reversed(down[:-1])])
        if down:
            path.append(list(q_home))
        return _finish(path), ROUTE_OVER, floor

    path = yield from plan(q0, q_home, valid, None)
    return _finish(path), ROUTE_DIRECT, None


def _finish(path):
    """Return the path as lists, or None."""
    return None if path is None else [list(q) for q in path]
