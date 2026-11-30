"""
PARK: HOME, then one slow straight line into park_positions.

The park pose is a resting pose the real myCobot survives a power cut in, and
it lies OUTSIDE the body guard (docs/mycobot-hardware.md s13). So PARK is the
one place the guard is off, and these tests pin down how narrow that place is:
only after a completed HOME leg, only along the straight line from HOME, only
at SLOW's step, and gone the moment PARK is cancelled.

That is for a line that goes no lower than the rest pose, as the shipped
poses' do. From a HOME whose line would dip lower, PARK plans its way down
instead (2026-11-30), held no further out than the rest pose itself:
test_set_home.py and test_floor_height.py.

Run against the shipped enclosure and the real arm's own HOME and park poses,
read from arm_hardware's config in the source tree, so a change to either pose
is tested here before it is ever driven.
"""
import math
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import (
    BUTTON_GO_HOME, BUTTON_HALT, BUTTON_JOINT_EDIT, BUTTON_PARK, CartesianTeleop,
    MODE_CARTESIAN, MODE_HOME, MODE_JOINT_EDIT, MODE_PARK, NUM_AXES, SPEED_SHARES,
    SPEED_SLOW,
)
import numpy as np
import pytest
import rclpy
from rclpy.parameter import Parameter
from sensor_msgs.msg import JointState, Joy
from std_msgs.msg import String
import xacro
import yaml

NUM_BUTTONS = 19
SRC = pathlib.Path(__file__).resolve().parents[2]
REAL_ARM = yaml.safe_load(
    (SRC / 'arm_hardware' / 'config' / 'mycobot_teleop.yaml').read_text()
)['cartesian_teleop']['ros__parameters']
HOME = [float(v) for v in REAL_ARM['home_positions']]
PARK = [float(v) for v in REAL_ARM['park_positions']]
# Somewhere inside the guard and away from HOME, so the HOME leg has work to do.
START = [0.3, -0.2, -0.9, -0.5, 0.2, 0.1]
TICKS = 6000


@pytest.fixture(scope='module')
def urdf():
    share = pathlib.Path(get_package_share_directory('arm_description'))
    doc = xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                             mappings={'robot_model': 'mycobot_280',
                                       'end_effector': 'none'})
    return doc.toxml()


@pytest.fixture(scope='module')
def bounds():
    share = pathlib.Path(get_package_share_directory('arm_description'))
    return yaml.safe_load((share / 'config' / 'enclosure.yaml').read_text())[
        'cartesian_teleop']['ros__parameters']


class Arm:
    """A live CartesianTeleop with a perfect plant, recording every command."""

    def __init__(self, node):
        self.node = node
        self.sent = []
        node.traj_pub.publish = lambda msg: self.sent.append(
            list(msg.points[0].positions))

    def joy(self, buttons=()):
        msg = Joy()
        msg.header.stamp = self.node.get_clock().now().to_msg()
        msg.axes = [0.0] * NUM_AXES
        msg.buttons = [0] * NUM_BUTTONS
        for index in buttons:
            msg.buttons[index] = 1
        self.node._on_joy(msg)

    def press(self, *buttons):
        self.joy(buttons)
        self.joy()

    def feedback(self, q):
        msg = JointState()
        msg.name = list(self.node.joint_names)
        msg.position = [float(v) for v in q]
        self.node._on_joint_states(msg)

    def run(self, ticks=1):
        for _ in range(ticks):
            self.joy()
            self.feedback(self.node.q_cmd)
            self.node._tick()

    def run_while_parking(self):
        for _ in range(TICKS):
            if self.node.mode != MODE_PARK:
                return
            self.run(1)
        raise AssertionError(f'still parking after {TICKS} ticks')


def make(urdf, bounds, **overrides):
    params = [Parameter('robot_description', Parameter.Type.STRING, urdf)]
    params += [Parameter(name, Parameter.Type.DOUBLE_ARRAY,
                         [float(v) for v in value])
               for name, value in bounds.items() if name != 'floor_z']
    params += [Parameter(name, Parameter.Type.DOUBLE_ARRAY, value)
               for name, value in overrides.items()]
    return CartesianTeleop(parameter_overrides=params)


@pytest.fixture
def ros():
    rclpy.init()
    yield
    rclpy.shutdown()


@pytest.fixture
def arm(ros, urdf, bounds):
    node = make(urdf, bounds, home_positions=HOME, park_positions=PARK)
    live = Arm(node)
    live.feedback(START)
    yield live
    node.destroy_node()


def _home_index(sent):
    for i, q in enumerate(sent):
        if max(abs(a - b) for a, b in zip(q, HOME)) <= 1e-9:
            return i
    raise AssertionError('the HOME leg never reached HOME')


def test_the_real_arms_park_pose_is_outside_the_guard_and_home_is_not(arm):
    """The premise of the whole mode: without it PARK would not need to exist."""
    assert arm.node._body_violation(PARK)[0] > 0.01
    assert arm.node._body_violation(HOME)[0] == 0.0


def test_park_goes_home_first_then_ends_exactly_on_the_park_pose(arm):
    arm.press(BUTTON_PARK)
    assert arm.node.mode == MODE_PARK
    arm.run_while_parking()
    assert arm.node.mode == MODE_CARTESIAN
    assert arm.node.q_cmd == pytest.approx(PARK, abs=1e-9)
    assert _home_index(arm.sent) > 0


def test_the_descent_is_the_straight_line_from_home(arm):
    arm.press(BUTTON_PARK)
    arm.run_while_parking()
    home, park = np.array(HOME), np.array(PARK)
    span = park - home
    last = 0.0
    for q in arm.sent[_home_index(arm.sent) + 1:]:
        along = float(np.dot(np.array(q) - home, span) / np.dot(span, span))
        off = np.linalg.norm(np.array(q) - (home + along * span))
        assert off < 1e-9, f'{off:.2e} rad off the line'
        assert last - 1e-12 <= along <= 1.0 + 1e-12, 'the line went backwards'
        last = along


def test_the_descent_moves_at_slow_whatever_the_speed(arm):
    arm.node._set_speed('fast')
    arm.press(BUTTON_PARK)
    arm.run_while_parking()
    slow = [s * SPEED_SHARES[SPEED_SLOW] for s in arm.node.full_step]
    descent = arm.sent[_home_index(arm.sent):]
    for a, b in zip(descent, descent[1:]):
        for i, (x, y) in enumerate(zip(a, b)):
            assert abs(y - x) <= slow[i] * (1 + 1e-9), f'joint {i} too fast'


def test_only_the_descent_leaves_the_guard(arm):
    """The HOME leg keeps the "never further out" rule; the line alone ignores it."""
    arm.press(BUTTON_PARK)
    arm.run_while_parking()
    split = _home_index(arm.sent)
    assert all(arm.node._body_violation(q)[0] == 0.0 for q in arm.sent[:split + 1])
    assert arm.node._body_violation(arm.sent[-1])[0] > 0.01


def test_a_second_press_cancels_and_the_next_park_goes_home_again(arm):
    arm.press(BUTTON_PARK)
    for _ in range(TICKS):
        arm.run(1)
        if arm.node.park_descending:
            break
    arm.run(50)                         # partway down the line
    arm.press(BUTTON_PARK)
    assert arm.node.mode == MODE_CARTESIAN
    stopped = list(arm.node.q_cmd)
    count = len(arm.sent)
    arm.run(20)
    assert len(arm.sent) == count, 'a cancelled PARK kept commanding'

    arm.sent.clear()
    arm.press(BUTTON_PARK)
    arm.run_while_parking()
    assert _home_index(arm.sent) > 0, 'the descent restarted without going home'
    assert stopped != pytest.approx(HOME)


def test_halt_holds_park_where_it_is(arm):
    arm.press(BUTTON_PARK)
    arm.run(30)
    arm.press(BUTTON_HALT)
    count = len(arm.sent)
    arm.run(30)
    assert len(arm.sent) == count
    assert arm.node.mode == MODE_PARK


def test_halt_holds_home_where_it_is(arm):
    """
    The station's warning while the arm goes home says to press STOP.

    (arm_station's control_panel.AUTO_MOVE_WARNING, 2026-11-21.) The PARK
    test above holds it for PARK.
    """
    arm.press(BUTTON_GO_HOME)
    arm.run(30)
    assert arm.node.mode == MODE_HOME
    assert arm.sent, 'HOME never started moving, so there was nothing to stop'
    assert arm.node.q_cmd != pytest.approx(HOME), 'HOME was over before the halt'
    arm.press(BUTTON_HALT)
    count = len(arm.sent)
    arm.run(30)
    assert len(arm.sent) == count
    assert arm.node.mode == MODE_HOME


def test_joint_edit_ends_park(arm):
    arm.press(BUTTON_PARK)
    arm.run(30)
    arm.press(BUTTON_JOINT_EDIT)
    assert arm.node.mode == MODE_JOINT_EDIT
    assert not arm.node.park_descending


def test_the_mode_topic_cannot_start_park(arm):
    """PARK exists for the station's power-off; it is a button, not a mode to pick."""
    arm.node._on_set_mode(String(data='PARK'))
    assert arm.node.mode == MODE_CARTESIAN


def test_without_park_positions_park_moves_nothing(ros, urdf, bounds):
    node = make(urdf, bounds, home_positions=HOME)
    try:
        arm = Arm(node)
        arm.feedback(START)
        arm.press(BUTTON_PARK)
        arm.run(20)
        assert node.mode == MODE_CARTESIAN
        assert arm.sent == []
    finally:
        node.destroy_node()


@pytest.mark.parametrize('overrides,words', [
    ({'home_positions': HOME, 'park_positions': PARK[:5]}, 'park_positions has 5'),
    ({'park_positions': PARK}, 'home_positions is not'),
    ({'home_positions': HOME,
      'park_positions': PARK[:1] + [math.radians(170.0)] + PARK[2:]},
     'outside'),
])
def test_a_park_pose_it_cannot_use_stops_the_node(ros, urdf, bounds, overrides, words):
    with pytest.raises(RuntimeError, match=words):
        make(urdf, bounds, **overrides)


# ---- with the flexible gripper fitted (docs/gripper-handoff.md) --------------

GRIPPER_PARK = [float(v) for v in REAL_ARM['park_positions_flexible_gripper']]


@pytest.fixture(scope='module')
def gripper_urdf():
    """Return the description with the flexible gripper on, as the real arm has it."""
    share = pathlib.Path(get_package_share_directory('arm_description'))
    doc = xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                             mappings={'robot_model': 'mycobot_280',
                                       'end_effector': 'flexible_gripper'})
    return doc.toxml()


def make_fitted(urdf, bounds, end_effector, **arrays):
    """Build make()'s node, plus the end_effector string parameter."""
    params = [Parameter('robot_description', Parameter.Type.STRING, urdf),
              Parameter('end_effector', Parameter.Type.STRING, end_effector)]
    params += [Parameter(name, Parameter.Type.DOUBLE_ARRAY,
                         [float(v) for v in value])
               for name, value in bounds.items() if name != 'floor_z']
    params += [Parameter(name, Parameter.Type.DOUBLE_ARRAY, value)
               for name, value in arrays.items()]
    return CartesianTeleop(parameter_overrides=params)


def test_with_the_gripper_fitted_park_ends_on_the_grippers_own_pose(ros, gripper_urdf, bounds):
    node = make_fitted(gripper_urdf, bounds, 'flexible_gripper', home_positions=HOME,
                       park_positions=PARK,
                       park_positions_flexible_gripper=GRIPPER_PARK)
    live = Arm(node)
    live.feedback(START)
    live.press(BUTTON_PARK)
    live.run_while_parking()
    assert live.sent[-1] == pytest.approx(GRIPPER_PARK, abs=1e-9)
    assert max(abs(a - b) for a, b in zip(live.sent[-1], PARK)) > 0.5
    node.destroy_node()


def test_a_gripper_with_no_park_of_its_own_parks_nowhere(ros, gripper_urdf, bounds):
    """The bare pose would lay the gripper into the table: no pose, no PARK."""
    node = make_fitted(gripper_urdf, bounds, 'flexible_gripper', home_positions=HOME,
                       park_positions=PARK)
    try:
        live = Arm(node)
        live.feedback(START)
        live.press(BUTTON_PARK)
        live.run(20)
        # Not merely "has not got there yet": PARK never starts, so nothing
        # is sent at all - the same proof as the bare arm with no pose.
        assert node.mode == MODE_CARTESIAN
        assert live.sent == []
    finally:
        node.destroy_node()
