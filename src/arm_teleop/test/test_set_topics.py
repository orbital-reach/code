"""
The absolute set topics, driven through the real node.

`docs/station-contracts.md` section 4 freezes these: the operator station's
control panel needs to say *what it wants*, not "the other one". A button only
knows how to flip, and a flip is wrong the moment either end misses an edge -
an on-screen switch drawn from latched state would then sit permanently
opposite the arm.

The claims worth holding up are:

- each topic reaches the SAME private setter the /joy button already calls, so
  the two can never diverge, and
- each is idempotent, because a panel is free to re-send what it believes.

Like `test_head_mode.py`, these stand up an actual CartesianTeleop rather than
reimplementing the dispatch, since dispatch is the whole feature.
"""
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import (
    BUTTON_ENCLOSURE, BUTTON_GRAVITY_LOCK, BUTTON_HALT, BUTTON_HEAD_MODE,
    CartesianTeleop, HEADING_LOCK_DOWN, HEADING_LOCK_HORIZONTAL,
    HEADING_LOCK_NONE, MODE_CARTESIAN, MODE_HEAD, MODE_HOME, MODE_JOINT_EDIT,
    NUM_AXES,
)
import pytest
import rclpy
from rclpy.parameter import Parameter
from sensor_msgs.msg import JointState, Joy
from std_msgs.msg import Bool, String
import xacro

NUM_BUTTONS = 14
HOME = [0.0, 0.11, -2.02, 1.00, -0.10, -0.10]


@pytest.fixture(scope='module')
def urdf():
    share = pathlib.Path(get_package_share_directory('arm_description'))
    doc = xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                             mappings={'robot_model': 'mycobot_280',
                                       'end_effector': 'none'})
    return doc.toxml()


class Arm:
    """A live CartesianTeleop, with what it published recorded."""

    def __init__(self, node):
        self.node = node
        self.sent = []
        self.modes = []
        self.enclosure = []
        self.halted = []
        node.traj_pub.publish = self.sent.append
        node.mode_pub.publish = lambda msg: self.modes.append(msg.data)
        node.enclosure_pub.publish = lambda msg: self.enclosure.append(msg.data)
        node.halted_pub.publish = lambda msg: self.halted.append(msg.data)

    # -- input -------------------------------------------------------------

    def joy(self, buttons=()):
        msg = Joy()
        msg.header.stamp = self.node.get_clock().now().to_msg()
        msg.axes = [0.0] * NUM_AXES
        msg.buttons = [0] * NUM_BUTTONS
        for index in buttons:
            msg.buttons[index] = 1
        self.node._on_joy(msg)

    def press(self, *buttons):
        self.joy(buttons=buttons)
        self.joy()

    def feedback(self, q):
        msg = JointState()
        msg.name = list(self.node.joint_names)
        msg.position = [float(v) for v in q]
        self.node._on_joint_states(msg)

    # -- the topics under test ---------------------------------------------

    def set_mode(self, value):
        self.node._on_set_mode(String(data=value))

    def set_heading_lock(self, value):
        self.node._on_set_heading_lock(String(data=value))

    def set_gravity_lock(self, value):
        self.node._on_set_gravity_lock(Bool(data=value))

    def set_enclosure(self, value):
        self.node._on_set_enclosure(Bool(data=value))

    def set_halted(self, value):
        self.node._on_set_halted(Bool(data=value))


@pytest.fixture
def arm(urdf):
    rclpy.init()
    node = CartesianTeleop(parameter_overrides=[
        Parameter('robot_description', Parameter.Type.STRING, urdf),
    ])
    live = Arm(node)
    live.feedback(HOME)
    yield live
    node.destroy_node()
    rclpy.shutdown()


# --- mode ------------------------------------------------------------------

@pytest.mark.parametrize('mode', [MODE_HEAD, MODE_JOINT_EDIT, MODE_HOME,
                                  MODE_CARTESIAN])
def test_every_mode_in_the_contract_can_be_set(arm, mode):
    arm.set_mode(mode)
    assert arm.node.mode == mode


def test_setting_a_mode_publishes_it(arm):
    arm.set_mode(MODE_HEAD)
    assert arm.modes[-1] == MODE_HEAD


def test_an_unknown_mode_is_ignored(arm):
    arm.set_mode(MODE_HEAD)
    arm.set_mode('TELEPORT')
    assert arm.node.mode == MODE_HEAD, 'a typo changed the mode'


def test_an_unknown_mode_does_not_take_the_node_down(arm):
    """This topic is reachable by anything on the network."""
    for junk in ('', '   ', 'cartesian mode please', '42', 'HEAD\x00'):
        arm.set_mode(junk)
    assert arm.node.mode == MODE_CARTESIAN


def test_mode_is_case_and_space_insensitive(arm):
    arm.set_mode('  head  ')
    assert arm.node.mode == MODE_HEAD


def test_setting_the_mode_it_is_already_in_changes_nothing(arm):
    arm.set_mode(MODE_HEAD)
    before = len(arm.modes)
    arm.set_mode(MODE_HEAD)
    assert len(arm.modes) == before, 'an idempotent set republished'


def test_the_button_and_the_topic_agree(arm):
    """The whole point: one setter, so a toggle and a set cannot diverge."""
    arm.set_mode(MODE_HEAD)
    assert arm.node.mode == MODE_HEAD
    arm.press(BUTTON_HEAD_MODE)          # toggles HEAD -> CARTESIAN
    assert arm.node.mode == MODE_CARTESIAN
    arm.set_mode(MODE_HEAD)
    assert arm.node.mode == MODE_HEAD


# --- heading lock ----------------------------------------------------------

@pytest.mark.parametrize('lock', [HEADING_LOCK_HORIZONTAL, HEADING_LOCK_DOWN,
                                  HEADING_LOCK_NONE])
def test_every_heading_lock_in_the_contract_can_be_set(arm, lock):
    arm.set_heading_lock(lock)
    assert arm.node.heading_lock == lock


def test_an_unknown_heading_lock_is_ignored(arm):
    arm.set_heading_lock(HEADING_LOCK_DOWN)
    arm.set_heading_lock('sideways')
    assert arm.node.heading_lock == HEADING_LOCK_DOWN


def test_heading_lock_is_case_and_space_insensitive(arm):
    arm.set_heading_lock('  GROUND-PARALLEL ')
    assert arm.node.heading_lock == HEADING_LOCK_HORIZONTAL


# --- gravity lock ----------------------------------------------------------

def test_gravity_lock_can_be_set_both_ways(arm):
    arm.set_gravity_lock(True)
    assert arm.node.levelled is True
    arm.set_gravity_lock(False)
    assert arm.node.levelled is False


def test_gravity_lock_button_and_topic_agree(arm):
    arm.set_gravity_lock(True)
    arm.press(BUTTON_GRAVITY_LOCK)       # toggles it back off
    assert arm.node.levelled is False


# --- enclosure -------------------------------------------------------------

def test_enclosure_can_be_set_both_ways(arm):
    arm.set_enclosure(False)
    assert arm.node.enclosure_on is False
    arm.set_enclosure(True)
    assert arm.node.enclosure_on is True


def test_setting_the_enclosure_publishes_it(arm):
    arm.set_enclosure(False)
    assert arm.enclosure[-1] is False


def test_resending_the_enclosure_state_republishes_nothing(arm):
    """A panel is free to re-send what it believes; that must stay quiet."""
    arm.set_enclosure(False)
    before = len(arm.enclosure)
    arm.set_enclosure(False)
    arm.set_enclosure(False)
    assert len(arm.enclosure) == before


def test_enclosure_button_and_topic_agree(arm):
    arm.set_enclosure(False)
    arm.press(BUTTON_ENCLOSURE)          # toggles it back on
    assert arm.node.enclosure_on is True


def test_turning_the_enclosure_off_clears_blocked(arm):
    """Nothing is guarding, so nothing can be refusing. See D-013."""
    arm.node.blocked = True
    arm.set_enclosure(False)
    assert arm.node.blocked is False


# --- halt ------------------------------------------------------------------

def test_halt_can_be_set_both_ways(arm):
    arm.set_halted(True)
    assert arm.node.halted is True
    arm.set_halted(False)
    assert arm.node.halted is False


def test_setting_halt_publishes_it(arm):
    arm.set_halted(True)
    assert arm.halted[-1] is True


def test_resending_halt_republishes_nothing(arm):
    arm.set_halted(True)
    before = len(arm.halted)
    arm.set_halted(True)
    assert len(arm.halted) == before


def test_halt_button_and_topic_agree(arm):
    """The halt button was an inline toggle until the set topics landed."""
    arm.set_halted(True)
    assert arm.node.halted is True
    arm.press(BUTTON_HALT)               # toggles it back off
    assert arm.node.halted is False
    arm.set_halted(True)
    assert arm.node.halted is True


def test_halting_drops_a_pending_drag(arm):
    """The behaviour the button had, which the extracted setter must keep."""
    arm.node.jog_goal['wrist'] = 1.0
    arm.set_halted(True)
    assert not arm.node.jog_goal


def test_an_idempotent_halt_does_not_drop_a_drag(arm):
    """Re-sending "halted" must not keep cancelling a drag that survived."""
    arm.set_halted(True)
    arm.node.jog_goal['wrist'] = 1.0
    arm.set_halted(True)
    assert arm.node.jog_goal, 'an idempotent set had a side effect'
