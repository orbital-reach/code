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
An arm that starts outside its joint limits: back in, never further out.

On 2026-11-20 the real arm rested with joint6 at -144 deg, under the -135
limit c1e7d58 gave it two days before, and SWITCH TO REAL ARM could not
connect (docs/mycobot-hardware.md s9). These pin what teleop then does.
"""
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import (BUTTON_GO_HOME, clamp_joint_step,
                                         HOME_OUTSIDE_LIMITS, limits_holding,
                                         MODE_HOME, MODE_JOINT_EDIT)
from control_msgs.msg import JointJog
import pytest
import rclpy
from test_park import Arm, HOME, TICKS
from test_set_park import description, make
import yaml

LIMITS = [(-2.0, 2.0), (-1.0, 1.0)]
STEP = [0.02, 0.02]
J6 = 5
PAST = 0.15     # rad, about joint6's 9 deg on 2026-11-20


# --- the rule, without a node ----------------------------------------------

def test_inside_the_limits_nothing_changes():
    assert limits_holding(LIMITS, [0.5, -0.3]) == LIMITS


def test_a_joint_outside_widens_its_own_side_only():
    assert limits_holding(LIMITS, [-2.5, 1.4]) == [(-2.5, 2.0), (-1.0, 1.4)]


def test_with_no_command_yet_the_limits_are_the_limits():
    assert limits_holding(LIMITS, None) == LIMITS


def test_stepping_another_joint_does_not_pull_it_in():
    """The jump this replaces: any step clamped every joint to its limit."""
    q = [-2.5, 0.0]
    out = clamp_joint_step(q, [0.0, 0.02], limits_holding(LIMITS, q), STEP)
    assert out == [-2.5, 0.02]


def test_it_cannot_go_further_out():
    q = [-2.5, 0.0]
    out = clamp_joint_step(q, [-0.02, 0.0], limits_holding(LIMITS, q), STEP)
    assert out[0] == -2.5


def test_it_comes_back_in_at_its_usual_speed():
    q = [-2.5, 0.0]
    out = clamp_joint_step(q, [0.05, 0.0], limits_holding(LIMITS, q), STEP)
    assert out[0] == pytest.approx(-2.48)


def test_once_back_in_it_cannot_leave_again():
    """The widening follows the command, so it ratchets shut."""
    q = [-2.5, 0.0]
    for _ in range(40):
        q = clamp_joint_step(q, [0.02, 0.0], limits_holding(LIMITS, q), STEP)
    assert q[0] > -2.0
    assert limits_holding(LIMITS, q) == LIMITS
    out = clamp_joint_step(q, [-1.0, 0.0], limits_holding(LIMITS, q), STEP)
    assert out[0] >= -2.0


# --- the node ----------------------------------------------------------------

@pytest.fixture(scope='module')
def urdf():
    return description(end_effector='none')


@pytest.fixture(scope='module')
def bounds():
    share = pathlib.Path(get_package_share_directory('arm_description'))
    return yaml.safe_load((share / 'config' / 'enclosure.yaml').read_text())[
        'cartesian_teleop']['ros__parameters']


@pytest.fixture
def ros():
    rclpy.init()
    yield
    rclpy.shutdown()


@pytest.fixture
def arm(ros, urdf, bounds, tmp_path):
    node = make(urdf, bounds, tmp_path / 'rest_poses.yaml', home_positions=HOME)
    live = Arm(node)
    lo = node.base_limits[J6][0]
    live.start = HOME[:J6] + [lo - PAST] + HOME[J6 + 1:]
    live.feedback(live.start)
    yield live
    node.destroy_node()


def jog(arm, joint, d):
    msg = JointJog()
    msg.joint_names = [joint]
    msg.displacements = [float(d)]
    arm.node._on_joint_jog(msg)


def test_the_arm_is_seeded_where_it_is(arm):
    assert arm.node.q_cmd[J6] == arm.start[J6]
    assert arm.node.limits[J6][0] == arm.start[J6]
    assert arm.node.base_limits[J6][0] > arm.start[J6]


def test_jogging_another_joint_leaves_joint6_where_it_is(arm):
    arm.node._set_mode(MODE_JOINT_EDIT)
    jog(arm, 'joint1', 0.05)
    arm.run(50)
    assert arm.sent, 'joint1 never moved'
    assert all(q[J6] == arm.start[J6] for q in arm.sent)


def steps(arm):
    """Joint6's every move, from where it started."""
    qs = [arm.start[J6]] + [q[J6] for q in arm.sent]
    return [b - a for a, b in zip(qs, qs[1:])]


def test_joint6_will_not_turn_further_out(arm):
    """Nor jump to its limit instead, which a plain clamp did."""
    arm.node._set_mode(MODE_JOINT_EDIT)
    jog(arm, 'joint6', -0.1)
    arm.run(50)
    assert all(q[J6] == arm.start[J6] for q in arm.sent)


def test_joint6_turns_back_in_and_the_limit_closes_behind_it(arm):
    arm.node._set_mode(MODE_JOINT_EDIT)
    jog(arm, 'joint6', PAST + 0.1)
    arm.run(200)
    assert max(abs(d) for d in steps(arm)) <= arm.node.max_step[J6] + 1e-12
    lo = arm.node.base_limits[J6][0]
    assert arm.node.q_cmd[J6] == pytest.approx(lo + 0.1, abs=0.01)
    assert arm.node.limits == arm.node.base_limits


def test_home_from_out_there_reaches_home(arm):
    arm.press(BUTTON_GO_HOME)
    for _ in range(TICKS):
        if arm.node.mode != MODE_HOME:
            break
        arm.run(1)
    assert arm.sent[-1] == pytest.approx(HOME, abs=1e-9)
    assert all(q[J6] >= arm.start[J6] for q in arm.sent)
    assert max(abs(d) for d in steps(arm)) <= arm.node.max_step[J6] + 1e-12


def test_the_ik_still_solves_where_the_arm_is(arm):
    """Flying the head: the plain limits refused every solve, 'at its limit'."""
    node = arm.node
    q, why = node._solve(node._fk(arm.start), arm.start, node.ik_solver,
                         arm.start)
    assert why is None
    assert q[J6] >= arm.start[J6] - 1e-9


def test_set_home_out_there_is_still_refused(arm):
    """A saved pose is somewhere the arm is SENT: the strict limits."""
    assert arm.node._set_home_here() == HOME_OUTSIDE_LIMITS
