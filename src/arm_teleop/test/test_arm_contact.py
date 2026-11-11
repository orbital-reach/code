"""
A hard contact holds the arm where it is and stops it until STOP (D-036).

mycobot_bridge publishes /arm/contact from the servos' own replies. A
CONTACT is only a notice, since picking things up is meant to touch them;
on HARD cartesian_teleop commands the measured pose the message carries -
so the servos stop pushing into whatever was hit - and then latches the
halt, as the STOP button does. Not in PARK, whose last stretch lays the arm
on the table on purpose. Driven on a live node with test_park's perfect
plant, which records every command.
"""
import math
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_interfaces.msg import ArmContact
from arm_teleop.cartesian_teleop import (BUTTON_HALT, BUTTON_PARK,
                                         MODE_CARTESIAN, MODE_PARK)
import pytest
import rclpy
from test_park import Arm, HOME, make, PARK, START
import xacro
import yaml

HOLD = [0.25, -0.25, -0.85, -0.45, 0.2, 0.1]


@pytest.fixture(scope='module')
def urdf():
    """Build the bare myCobot's description, as test_park does."""
    share = pathlib.Path(get_package_share_directory('arm_description'))
    return xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                              mappings={'robot_model': 'mycobot_280',
                                        'end_effector': 'none'}).toxml()


@pytest.fixture(scope='module')
def bounds():
    """Read the enclosure bounds teleop runs with."""
    share = pathlib.Path(get_package_share_directory('arm_description'))
    return yaml.safe_load((share / 'config' / 'enclosure.yaml').read_text())[
        'cartesian_teleop']['ros__parameters']


@pytest.fixture
def ros():
    """Bring rclpy up for one test."""
    rclpy.init()
    yield
    rclpy.shutdown()


@pytest.fixture
def arm(ros, urdf, bounds):
    """Use a live teleop node, fed START, recording what it commands."""
    node = make(urdf, bounds, home_positions=HOME, park_positions=PARK)
    live = Arm(node)
    live.feedback(START)
    live.run(2)
    yield live
    node.destroy_node()


def contact(arm, level, hold=HOLD, joint='joint2', why='current'):
    """Deliver one /arm/contact message to the node."""
    msg = ArmContact(level=level, joint=joint, why=why)
    if hold is not None:
        msg.hold_name = list(arm.node.joint_names)
        msg.hold_position = [float(v) for v in hold]
    arm.node._on_contact(msg)


def test_hard_commands_the_hold_then_halts(arm):
    """The measured pose goes out once, then nothing until STOP."""
    contact(arm, 'HARD')
    assert arm.sent[-1] == pytest.approx(HOLD)
    assert arm.node.q_cmd == pytest.approx(HOLD)
    assert arm.node.halted
    count = len(arm.sent)
    arm.run(20)
    assert len(arm.sent) == count


def test_contact_alone_changes_nothing(arm):
    """A notice: no command, no halt."""
    before = list(arm.node.q_cmd)
    count = len(arm.sent)
    contact(arm, 'CONTACT')
    assert len(arm.sent) == count and not arm.node.halted
    assert arm.node.q_cmd == pytest.approx(before)


def test_hard_acts_once_until_it_has_cleared(arm):
    """A repeated HARD is the same contact; HARD after NONE is a new one."""
    contact(arm, 'HARD')
    arm.press(BUTTON_HALT)                  # STOP, pressed again: go on
    assert not arm.node.halted
    contact(arm, 'HARD', hold=START)
    assert not arm.node.halted
    contact(arm, 'NONE', hold=None)
    contact(arm, 'HARD', hold=START)
    assert arm.node.halted
    assert arm.sent[-1] == pytest.approx(START)


def test_after_stop_it_carries_on_from_the_hold(arm):
    """Released, the arm does not snap back to the goal it was pushing at."""
    contact(arm, 'HARD')
    arm.press(BUTTON_HALT)
    count = len(arm.sent)
    arm.run(20)
    assert arm.node.mode == MODE_CARTESIAN
    for q in arm.sent[count:]:
        assert q == pytest.approx(HOLD, abs=1e-6)


def test_hard_during_park_is_not_a_stop(arm):
    """PARK lays the arm on the table on purpose; it carries on."""
    arm.press(BUTTON_PARK)
    arm.run(10)
    assert arm.node.mode == MODE_PARK
    count = len(arm.sent)
    contact(arm, 'HARD')
    assert not arm.node.halted
    arm.run(5)
    assert len(arm.sent) > count
    assert arm.sent[-1] != pytest.approx(HOLD)


def test_hard_without_a_whole_pose_still_stops(arm):
    """No pose for every joint: halt, and leave the command alone."""
    before = list(arm.node.q_cmd)
    count = len(arm.sent)
    contact(arm, 'HARD', hold=None)
    assert arm.node.halted
    assert len(arm.sent) == count
    assert arm.node.q_cmd == pytest.approx(before)


def test_a_hold_far_from_the_command_is_not_sent(arm):
    """
    A hold 86 deg away is a wrong reading, not where the arm is.

    The rehearsal against a recording sent exactly that before the guard:
    its hold came from the recording, not the fake arm. Halt, send nothing.
    """
    before = list(arm.node.q_cmd)
    count = len(arm.sent)
    far = list(before)
    far[0] += math.radians(86.0)
    contact(arm, 'HARD', hold=far)
    assert arm.node.halted
    assert len(arm.sent) == count
    assert arm.node.q_cmd == pytest.approx(before)


def test_a_rest_hold_far_from_the_command_is_sent(arm):
    """
    The rest check's hold is where the arm read itself, once stopped (D-066).

    A goal driven 20 deg on into a wall is the case it is for, so the 10 deg
    guard against wrong bus readings does not refuse it.
    """
    far = list(arm.node.q_cmd)
    far[1] += math.radians(20.0)
    contact(arm, 'HARD', hold=far, why='rest')
    assert arm.sent[-1] == pytest.approx(far)
    assert arm.node.halted


def test_a_hold_just_inside_the_limit_is_sent(arm):
    """Nine degrees off on one joint: still where the arm can be."""
    near = list(arm.node.q_cmd)
    near[1] += math.radians(9.0)
    contact(arm, 'HARD', hold=near)
    assert arm.sent[-1] == pytest.approx(near)
