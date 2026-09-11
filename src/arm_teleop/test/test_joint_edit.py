# Copyright 2025 bcdav
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""
Guards for JOINT_EDIT / HOME, which are pure joint-space arithmetic.

No ROS graph and no KDL here: clamp_joint_step() is a module-level pure
function precisely so the behaviour an operator depends on can be pinned
down without standing up a node. Chain-ordering agreement between
chain_joints() and build_chain() is checked against the real shipped
description in test_mycobot_kinematics.py.
"""
import random

from arm_teleop.cartesian_teleop import (clamp_joint_step,
                                         clamp_not_further_out,
                                         plan_joint_path, step_toward)
from arm_teleop.joint_edit_markers import (axis_quaternion, frame_to_pose,
                                           pose_to_frame, turn_about_axis)
import numpy as np
import PyKDL as kdl

# Two joints deliberately differing in both limit and speed, so a test that
# passes by using joint 0's numbers for joint 1 fails.
LIMITS = [(-2.0, 2.0), (-1.0, 1.0), (-3.14, 3.14)]
MAX_STEP = [0.02, 0.04, 0.02]


def test_jogging_one_joint_leaves_every_other_bit_identical():
    """
    The whole reason JOINT_EDIT untangles anything.

    A joint angle is defined relative to the parent link, so turning one
    joint swings the distal chain rigidly and cannot disturb another
    joint's angle. Asserted with == rather than approx on purpose: this
    is exact, not close, and an implementation that ever routed joint edit
    through IK would fail here rather than drifting quietly.
    """
    q = [0.3, -0.7, 1.1]
    for k in range(len(q)):
        deltas = [0.0] * len(q)
        deltas[k] = 0.01
        out = clamp_joint_step(q, deltas, LIMITS, MAX_STEP)
        for j in range(len(q)):
            if j != k:
                assert out[j] == q[j], f'jogging {k} disturbed {j}'
        assert out[k] != q[k]


def test_each_joint_is_capped_at_its_own_step_ceiling():
    """
    The ceiling is per joint, not global.

    It is derived from the URDF's own velocity limit, and the two shipped
    models genuinely differ (2.0 rad/s on test_arm, 1.0 on the myCobot), so
    a single shared constant here would silently let one arm be commanded
    at twice the speed its description permits.
    """
    q = [0.0, 0.0, 0.0]
    out = clamp_joint_step(q, [10.0, 10.0, -10.0], LIMITS, MAX_STEP)
    assert out == [0.02, 0.04, -0.02]


def test_a_joint_at_its_stop_travels_as_far_as_it_can():
    """
    Clamp, don't reject - the opposite of what the IK path does.

    A rejected IK solve can be retried at a smaller step, so rejecting
    costs nothing there. Here there is nothing to retry, and refusing the
    whole step because one joint ran out of room would strand the operator
    mid-untangle with the arm refusing to move at all.
    """
    q = [1.995, 0.0, 0.0]
    out = clamp_joint_step(q, [0.02, 0.0, 0.0], LIMITS, MAX_STEP)
    assert out[0] == 2.0          # travelled the remaining 0.005, then parked
    out2 = clamp_joint_step(out, [0.02, 0.0, 0.0], LIMITS, MAX_STEP)
    assert out2 == out            # already at the stop: no motion, no error


def test_a_joint_at_its_stop_still_moves_the_other_way():
    """A stop must not trap the joint, or the untangle tool traps the arm."""
    q = [2.0, 0.0, 0.0]
    out = clamp_joint_step(q, [-0.02, 0.0, 0.0], LIMITS, MAX_STEP)
    assert out[0] < q[0]


def test_zero_delta_returns_the_same_pose():
    """
    Drives the "don't republish" rule in _tick_joint_edit.

    The trajectory controller holds its own last point; streaming duplicate
    points at it only fights that, so an unchanged q must be detectable by
    equality.
    """
    q = [0.3, -0.7, 1.1]
    assert clamp_joint_step(q, [0.0, 0.0, 0.0], LIMITS, MAX_STEP) == q


# ---- HOME -----------------------------------------------------------------

def run_planner(gen):
    """Drive a plan_joint_path generator to completion, as the node does."""
    try:
        while True:
            next(gen)
    except StopIteration as done:
        return done.value


def test_step_toward_travels_the_straight_line_and_lands_exactly():
    """
    HOME walks planned segments, so it must stay ON them.

    Every intermediate point must be a convex combination of start and
    target - the segment the planner checked - and it must land exactly,
    not within a tolerance, so the next waypoint starts where this one
    ended.
    """
    start, target = [-1.2, 0.8, 2.5], [1.5, -0.9, 0.0]
    q = list(start)
    for tick in range(1000):
        if q == target:
            break
        q = step_toward(q, target, MAX_STEP)
        # Same fraction of the way along on every joint = on the line.
        fractions = {round((v - s) / (t - s), 9)
                     for v, s, t in zip(q, start, target)}
        assert len(fractions) == 1, f'tick {tick} left the segment: {q}'
    assert q == target


def test_step_toward_respects_every_joints_ceiling():
    """Scaled so the most constrained joint is exactly at its ceiling."""
    q = step_toward([0.0, 0.0, 0.0], [1.0, 1.0, 0.1], MAX_STEP)
    for v, cap in zip(q, MAX_STEP):
        assert abs(v) <= cap + 1e-15
    assert abs(q[0]) == MAX_STEP[0]


def _outside_square(lo, hi):
    """Build a 2-joint toy validity check with a forbidden square [lo, hi]^2."""
    def valid(q):
        return not (lo < q[0] < hi and lo < q[1] < hi)
    return valid


def test_planner_takes_the_straight_line_when_it_is_clear():
    """Most HOME requests need no planning; the result says so."""
    path = run_planner(plan_joint_path(
        [0.0, 0.0], [1.0, 0.5], [(-2, 2), (-2, 2)],
        lambda q: True, random.Random(0)))
    assert len(path) == 1 and list(path[0]) == [1.0, 0.5]


def test_planner_goes_round_an_obstacle_and_every_step_is_clear():
    """
    The case the planner exists for: the straight line is blocked.

    Checks the path the node will actually execute - step_toward along each
    segment at the real per-tick ceiling - rather than just the waypoints,
    because a waypoint list can be clear at every corner and still cut
    through the obstacle between two of them.
    """
    valid = _outside_square(-0.5, 0.5)
    start, goal = [-1.0, -1.0], [1.0, 1.0]
    assert not valid([0.0, 0.0])      # the straight line really is blocked

    path = run_planner(plan_joint_path(
        start, goal, [(-2, 2), (-2, 2)], valid, random.Random(0)))
    assert path is not None and list(path[-1]) == goal

    q = list(start)
    for waypoint in path:
        while q != list(waypoint):
            q = step_toward(q, list(waypoint), [0.02, 0.02])
            assert valid(q), f'executed path enters the obstacle at {q}'


def test_planner_gives_up_rather_than_running_forever():
    """A goal sealed off from the start returns None, not a hang."""
    def walled_in(q):
        return q[0] < 0.0          # the whole goal half-space is forbidden
    path = run_planner(plan_joint_path(
        [-1.0, 0.0], [1.0, 0.0], [(-2, 2), (-2, 2)],
        lambda q: not walled_in(q) or q[0] < -0.9, random.Random(0)))
    assert path is None


# ---- Cartesian target clamp -----------------------------------------------

def test_clamp_is_an_ordinary_clip_from_inside():
    lo, hi = np.array([-1.0, -1.0, 0.0]), np.array([1.0, 1.0, 1.0])
    out = clamp_not_further_out([2.0, 0.5, -3.0], [0.0, 0.0, 0.5], lo, hi)
    assert list(out) == [1.0, 0.5, 0.0]


def test_a_target_outside_the_box_is_never_pulled_in_by_a_jump():
    """
    The bug this replaced: a plain clip teleports an outside target inside.

    JOINT_EDIT, HOME and the let-go can all leave the EE outside the soft
    box. A plain clip would move the target the whole way back in on the
    next key press - a jump the IK step ceiling refuses, so the arm would
    not move at all. It must be free to move along, or back in, only.
    """
    lo, hi = np.array([-1.0, -1.0, 0.0]), np.array([1.0, 1.0, 1.0])
    current = [1.3, 0.0, 0.5]                        # 0.3 outside on +x
    # Along the wall it is outside of: allowed, x stays put.
    assert list(clamp_not_further_out([1.3, 0.2, 0.5], current, lo, hi)) == \
        [1.3, 0.2, 0.5]
    # Back toward the box: allowed.
    assert clamp_not_further_out([1.2, 0.0, 0.5], current, lo, hi)[0] == 1.2
    # Further out: held where it is, not snapped to the wall at 1.0.
    assert clamp_not_further_out([1.4, 0.0, 0.5], current, lo, hi)[0] == 1.3


# ---- RViz ring geometry ---------------------------------------------------
#
# These cover joint_edit_markers' two pieces of real arithmetic. A sign error
# in either is invisible in review - it just makes every ring drag its joint
# the wrong way - and needs no ROS graph to catch.

def test_axis_quaternion_aims_the_ring_at_the_joint_axis():
    """Aim local +x at the joint axis - ROTATE_AXIS turns about local +x."""
    for axis in (kdl.Vector(0, 0, 1), kdl.Vector(0, -1, 0),
                 kdl.Vector(1, 0, 0), kdl.Vector(0.3, -0.5, 0.81)):
        rotated = (kdl.Rotation.Quaternion(*axis_quaternion(axis))
                   * kdl.Vector(1, 0, 0))
        expected = kdl.Vector(*axis)
        expected.Normalize()
        assert (rotated - expected).Norm() < 1e-9


def test_turn_about_axis_recovers_the_angle_with_its_sign():
    """A drag of -0.4 rad must read back as -0.4, not +0.4."""
    reference = kdl.Frame(kdl.Rotation.RPY(0.2, -0.5, 1.1),
                          kdl.Vector(0.1, -0.2, 0.3))
    for axis in (kdl.Vector(0, 0, 1), kdl.Vector(0, -1, 0)):
        for angle in (0.4, -0.4, 1.25, -0.01):
            dragged = kdl.Frame(kdl.Rotation.Rot(axis, angle) * reference.M,
                                reference.p)
            assert abs(turn_about_axis(reference, dragged, axis)
                       - angle) < 1e-9


def test_an_undragged_ring_reports_no_turn():
    """The rest pose must not creep the joint."""
    reference = kdl.Frame(kdl.Rotation.RPY(0.2, -0.5, 1.1), kdl.Vector())
    assert abs(turn_about_axis(reference, kdl.Frame(reference),
                               kdl.Vector(0, 0, 1))) < 1e-12


def test_pose_round_trips_through_the_message_types():
    """Round-trip a pose, or a ring drag lands skewed."""
    frame = kdl.Frame(kdl.Rotation.RPY(0.3, -1.1, 2.2),
                      kdl.Vector(0.11, -0.22, 0.33))
    back = pose_to_frame(frame_to_pose(frame))
    assert (back.p - frame.p).Norm() < 1e-12
    assert (back.M.Inverse() * frame.M).GetRot().Norm() < 1e-12
