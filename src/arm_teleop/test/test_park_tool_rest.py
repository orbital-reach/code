"""
PARK puts the fitted tool to rest before the arm moves (D-035 amended).

The operator, 2026-11-11: the claw grippers close first, the magnet goes
off, and the lidar stops sending data (its cloud pauses: their choice the
same day). cartesian_teleop asks on TOOL_REST_TOPIC at PARK's first live
tick and, with jaws fitted, holds the arm still until gripper_teleop
answers on TOOL_RESTED_TOPIC or JAWS_WAIT_S has gone by. These hold
teleop's side of that against the real descriptions and the real arm's
poses, and the last test wires a real gripper_teleop to it over the two
topics, so a name or a type that does not match fails here.
"""
import pathlib
import time

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import (
    BUTTON_HALT, BUTTON_PARK, CartesianTeleop, JAWS_JOINT, JAWS_WAIT_S, MODE_PARK,
    NUM_AXES, TICK_RATE_HZ, TOOL_REST_RESEND_S,
)
from arm_teleop.gripper_teleop import GripperTeleop, REST_SETTLE_S
import pytest
import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.parameter import Parameter
from sensor_msgs.msg import JointState, Joy
from std_msgs.msg import Empty
from urdf_parser_py.urdf import URDF
import xacro
import yaml

NUM_BUTTONS = 19
SRC = pathlib.Path(__file__).resolve().parents[2]
SHARE = pathlib.Path(get_package_share_directory('arm_description'))
REAL_ARM = yaml.safe_load(
    (SRC / 'arm_hardware' / 'config' / 'mycobot_teleop.yaml').read_text()
)['cartesian_teleop']['ros__parameters']
HOME = [float(v) for v in REAL_ARM['home_positions']]
# Inside the guard and away from HOME, as test_park.py's.
START = [0.3, -0.2, -0.9, -0.5, 0.2, 0.1]
CLAWS = ('adaptive_gripper', 'flexible_gripper')
WAIT_TICKS = round(JAWS_WAIT_S * TICK_RATE_HZ)
RESEND_TICKS = round(TOOL_REST_RESEND_S * TICK_RATE_HZ)
SETTLE_TICKS = round(REST_SETTLE_S * TICK_RATE_HZ)
_URDFS = {}


def _expand(**mappings):
    return xacro.process_file(str(SHARE / 'urdf' / 'arm.urdf.xacro'),
                              mappings={'robot_model': 'mycobot_280',
                                        **mappings}).toxml()


def urdf_for(tool):
    if tool not in _URDFS:
        _URDFS[tool] = _expand(end_effector=tool)
    return _URDFS[tool]


@pytest.fixture(scope='module')
def bounds():
    return yaml.safe_load((SHARE / 'config' / 'enclosure.yaml').read_text())[
        'cartesian_teleop']['ros__parameters']


def make(tool, bounds):
    """Make a CartesianTeleop as the real arm runs it with `tool` fitted."""
    park = 'park_positions' if tool == 'none' else f'park_positions_{tool}'
    params = [
        Parameter('robot_description', Parameter.Type.STRING, urdf_for(tool)),
        Parameter('end_effector', Parameter.Type.STRING, tool),
        Parameter('home_positions', Parameter.Type.DOUBLE_ARRAY, HOME),
        Parameter(park, Parameter.Type.DOUBLE_ARRAY,
                  [float(v) for v in REAL_ARM[park]]),
    ]
    params += [Parameter(name, Parameter.Type.DOUBLE_ARRAY,
                         [float(v) for v in value])
               for name, value in bounds.items() if name != 'floor_z']
    return CartesianTeleop(parameter_overrides=params)


class Arm:
    """A live CartesianTeleop with a perfect plant; notes each tick it asked on."""

    def __init__(self, node, real_requests=False):
        self.node = node
        self.sent = []
        self.asked = []
        self.ticks = 0
        node.traj_pub.publish = lambda msg: self.sent.append(
            list(msg.points[0].positions))
        if not real_requests:
            node.tool_rest_pub.publish = lambda msg: self.asked.append(self.ticks)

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
            self.ticks += 1

    def moved(self):
        return max(abs(a - b) for a, b in zip(self.node.q_cmd, START)) > 0.0


@pytest.fixture
def ros():
    rclpy.init()
    yield
    rclpy.shutdown()


@pytest.fixture
def arm_with(ros, bounds):
    made = []

    def build(tool):
        live = Arm(make(tool, bounds))
        live.feedback(START)
        made.append(live.node)
        return live
    yield build
    for node in made:
        node.destroy_node()


# ---- which tools the arm waits for -----------------------------------------

@pytest.mark.parametrize('tool, jaws', [('none', False),
                                        ('adaptive_gripper', True),
                                        ('flexible_gripper', True)])
def test_the_arm_waits_only_where_the_description_has_jaws(arm_with, tool, jaws):
    assert arm_with(tool).node.has_jaws is jaws


@pytest.mark.parametrize('mount', [{'lidar_mount': 'rplidar_c1'},
                                   {'magnet_mount': 'adafruit_3872'}])
def test_the_lidar_and_the_magnet_have_no_jaws(mount):
    """Their nodes act on the one request; neither has anything to wait for."""
    robot = URDF.from_xml_string(_expand(end_effector='none', **mount))
    assert JAWS_JOINT not in [j.name for j in robot.joints]


# ---- without jaws -----------------------------------------------------------

def test_without_jaws_park_asks_once_and_sets_off_the_same_tick(arm_with):
    arm = arm_with('none')
    arm.press(BUTTON_PARK)
    arm.run(1)
    assert arm.asked == [0]
    assert arm.node.park_tool_rested
    arm.run(300)
    assert arm.moved()
    assert arm.asked == [0], 'asked again after it had set off'


def test_each_park_asks_again(arm_with):
    arm = arm_with('none')
    arm.press(BUTTON_PARK)
    arm.run(1)
    arm.press(BUTTON_PARK)                 # a second press cancels
    assert arm.node.mode != MODE_PARK
    arm.press(BUTTON_PARK)
    arm.run(1)
    assert arm.asked == [0, 1]


# ---- with jaws --------------------------------------------------------------

@pytest.mark.parametrize('tool', CLAWS)
def test_with_jaws_the_arm_holds_still_until_they_say_closed(arm_with, tool):
    arm = arm_with(tool)
    arm.press(BUTTON_PARK)
    arm.run(60)
    assert arm.node.mode == MODE_PARK
    assert not arm.node.park_tool_rested
    assert not arm.moved() and arm.sent == []
    assert arm.asked == list(range(0, 60, RESEND_TICKS))
    arm.node._on_tool_rested(Empty())
    arm.run(1)
    assert arm.node.park_tool_rested
    arm.run(300)
    assert arm.moved()


def test_without_an_answer_the_arm_goes_after_jaws_wait_s(arm_with):
    arm = arm_with('flexible_gripper')
    arm.press(BUTTON_PARK)
    arm.run(WAIT_TICKS - 1)
    assert not arm.node.park_tool_rested and not arm.moved()
    arm.run(1)
    assert arm.node.park_tool_rested
    arm.run(300)
    assert arm.moved()


def test_a_halt_stops_the_wait_and_it_asks_again_after(arm_with):
    """Halted ticks do not count, and a halt cancels the jaws' close, so ask again."""
    arm = arm_with('flexible_gripper')
    arm.press(BUTTON_PARK)
    arm.run(10)
    arm.press(BUTTON_HALT)
    arm.run(2 * WAIT_TICKS)
    assert arm.node.mode == MODE_PARK
    assert not arm.node.park_tool_rested and not arm.moved()
    asked = len(arm.asked)
    arm.press(BUTTON_HALT)
    arm.run(RESEND_TICKS)
    assert len(arm.asked) == asked + 1
    assert not arm.node.park_tool_rested


def test_an_answer_before_park_does_not_count(arm_with):
    arm = arm_with('flexible_gripper')
    arm.node._on_tool_rested(Empty())
    arm.press(BUTTON_PARK)
    arm.run(30)
    assert not arm.node.park_tool_rested and not arm.moved()


# ---- the two nodes, over the two topics -------------------------------------

def _stop_timers(node):
    """Cancel a node's timers: the test ticks each node itself, never twice."""
    for timer in list(node.timers):
        timer.cancel()


@pytest.mark.parametrize('tool', CLAWS)
def test_a_real_gripper_teleop_closes_the_jaws_before_the_arm_moves(ros, bounds, tool):
    teleop = make(tool, bounds)
    gripper = GripperTeleop(parameter_overrides=[
        Parameter('robot_description', Parameter.Type.STRING, urdf_for(tool))])
    executor = SingleThreadedExecutor()
    try:
        for node in (teleop, gripper):
            _stop_timers(node)
            executor.add_node(node)
        arm = Arm(teleop, real_requests=True)
        gripper.traj_pub.publish = lambda msg: None

        def jaws(position):
            msg = JointState()
            msg.name = ['gripper_joint']
            msg.position = [float(position)]
            gripper._on_joint_states(msg)

        def deliver():
            for _ in range(3):
                executor.spin_once(timeout_sec=0.002)

        deadline = time.monotonic() + 5.0
        while (teleop.tool_rest_pub.get_subscription_count() < 1
               or gripper.rested_pub.get_subscription_count() < 1):
            assert time.monotonic() < deadline, 'the two nodes never matched'
            deliver()

        arm.feedback(START)
        jaws(gripper.upper)                   # starts open, as ros2_control does
        arm.press(BUTTON_PARK)
        closed_at = rested_at = moved_at = None
        for tick in range(WAIT_TICKS + 300):
            arm.run(1)
            deliver()
            jaws(gripper.g_cmd)
            gripper._tick()
            deliver()
            if closed_at is None and gripper.g_cmd == gripper.closed:
                closed_at = tick
            if rested_at is None and teleop.park_tool_rested:
                rested_at = tick
            if moved_at is None and arm.moved():
                moved_at = tick
                break
        assert closed_at is not None, 'the jaws never closed'
        assert rested_at is not None and moved_at is not None, 'never set off'
        # On the answer, not the timeout: and the settle came first.
        assert rested_at < WAIT_TICKS - 1, rested_at
        assert rested_at - closed_at >= SETTLE_TICKS, (closed_at, rested_at)
        assert moved_at >= rested_at
    finally:
        executor.shutdown()
        teleop.destroy_node()
        gripper.destroy_node()
