"""
The enclosure's door holds the real arm still (D-061, amended 2026-11-30).

flashlight_driver says OPEN, CLOSED or UNKNOWN on /station/door/state. With
door_freeze on, which only the real arm's launch passes, cartesian_teleop
sends nothing while the door is anything but CLOSED, nothing heard included
(the user chose UNKNOWN to hold too). It drops HOME, PARK and a SCAN as it
holds, and refuses them while it holds, so shutting the door never sets the
arm off by itself. The station's DOOR SENSOR OFF lets the arm move anyway,
for a broken sensor. Driven on a live node with test_park's perfect plant,
which records every command.
"""
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import (BUTTON_GO_HOME, BUTTON_JOINT_EDIT,
                                         BUTTON_PARK, CartesianTeleop,
                                         MODE_CARTESIAN, MODE_HOME,
                                         MODE_JOINT_EDIT, NUM_AXES)
from control_msgs.msg import JointJog
import pytest
import rclpy
from rclpy.parameter import Parameter
from rclpy.qos import DurabilityPolicy
from sensor_msgs.msg import Joy
from std_msgs.msg import Bool, String
from test_park import Arm, HOME, NUM_BUTTONS, PARK, START
import xacro
import yaml

STICK_AXIS = 0     # x, in CARTESIAN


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


def make(urdf, bounds, door_freeze):
    """Build test_park's node, with door_freeze said outright."""
    params = [Parameter('robot_description', Parameter.Type.STRING, urdf),
              Parameter('door_freeze', Parameter.Type.BOOL, door_freeze),
              Parameter('home_positions', Parameter.Type.DOUBLE_ARRAY, HOME),
              Parameter('park_positions', Parameter.Type.DOUBLE_ARRAY, PARK)]
    params += [Parameter(name, Parameter.Type.DOUBLE_ARRAY,
                         [float(v) for v in value])
               for name, value in bounds.items() if name != 'floor_z']
    return CartesianTeleop(parameter_overrides=params)


def live(node):
    """Wrap the node in test_park's recording plant, fed START."""
    arm = Arm(node)
    arm.feedback(START)
    arm.run(2)
    return arm


@pytest.fixture
def real(ros, urdf, bounds):
    """Use the real arm's teleop, where the door counts."""
    node = make(urdf, bounds, True)
    yield live(node)
    node.destroy_node()


@pytest.fixture
def screen(ros, urdf, bounds):
    """Use any other arm's, door_freeze left at its default."""
    params = [Parameter('robot_description', Parameter.Type.STRING, urdf)]
    params += [Parameter(name, Parameter.Type.DOUBLE_ARRAY,
                         [float(v) for v in value])
               for name, value in bounds.items() if name != 'floor_z']
    node = CartesianTeleop(parameter_overrides=params)
    yield live(node)
    node.destroy_node()


def door(arm, state):
    """Deliver one /station/door/state message."""
    arm.node._on_door_state(String(data=state))


def sensor(arm, on):
    """Deliver one /arm_teleop/set_door_stop message (DOOR SENSOR OFF)."""
    arm.node._on_set_door_stop(Bool(data=on))


def push(arm, ticks=10, value=1.0):
    """Hold the stick forward for some ticks; return how many commands went out."""
    count = len(arm.sent)
    for _ in range(ticks):
        msg = Joy()
        msg.header.stamp = arm.node.get_clock().now().to_msg()
        msg.axes = [0.0] * NUM_AXES
        msg.axes[STICK_AXIS] = value
        msg.buttons = [0] * NUM_BUTTONS
        arm.node._on_joy(msg)
        arm.feedback(arm.node.q_cmd)
        arm.node._tick()
    return len(arm.sent) - count


def test_the_stick_moves_the_arm_here(real):
    """The control: with the door shut, the same push sends commands."""
    door(real, 'CLOSED')
    assert push(real) > 0


def test_nothing_heard_holds_the_real_arm(real):
    """No word from the board yet counts as not shut."""
    assert real.node.door_state is None
    assert real.node.door_frozen
    assert push(real) == 0


@pytest.mark.parametrize('state', ['OPEN', 'UNKNOWN'])
def test_open_or_unknown_holds_it(real, state):
    """Open, and the board not answering, alike (the user, 2026-11-30)."""
    door(real, 'CLOSED')
    assert push(real) > 0
    door(real, state)
    assert real.node.door_frozen
    assert push(real) == 0


def test_shut_again_it_goes_on_when_driven_and_not_before(real):
    """Letting go moves nothing; the stick moves it again."""
    door(real, 'CLOSED')
    door(real, 'OPEN')
    door(real, 'CLOSED')
    assert not real.node.door_frozen
    count = len(real.sent)
    real.run(20)
    assert len(real.sent) == count
    assert push(real) > 0


def test_the_screen_arm_flies_with_the_door_open(screen):
    """door_freeze off, its default: the door changes nothing."""
    door(screen, 'OPEN')
    assert not screen.node.door_frozen
    assert push(screen) > 0


def test_opening_cancels_home(real):
    """HOME would carry on by itself the moment the door shut."""
    door(real, 'CLOSED')
    real.press(BUTTON_GO_HOME)
    real.run(3)
    assert real.node.mode == MODE_HOME
    door(real, 'OPEN')
    assert real.node.mode == MODE_CARTESIAN
    door(real, 'CLOSED')
    count = len(real.sent)
    real.run(30)
    assert len(real.sent) == count


@pytest.mark.parametrize('button', [BUTTON_GO_HOME, BUTTON_PARK])
def test_home_and_park_are_refused_while_held(real, button):
    """Pressed with the door open, nothing is waiting when it shuts."""
    door(real, 'OPEN')
    real.press(button)
    assert real.node.mode == MODE_CARTESIAN
    door(real, 'CLOSED')
    count = len(real.sent)
    real.run(30)
    assert len(real.sent) == count


def test_a_ring_drag_with_the_door_open_sends_nothing(real):
    """The drag's goal needs no stick, so the tick itself must hold."""
    door(real, 'CLOSED')
    real.press(BUTTON_JOINT_EDIT)
    assert real.node.mode == MODE_JOINT_EDIT
    door(real, 'OPEN')
    msg = JointJog()
    msg.joint_names = [real.node.joint_names[0]]
    msg.displacements = [0.3]
    real.node._on_joint_jog(msg)
    count = len(real.sent)
    real.run(20)
    assert len(real.sent) == count


def test_door_sensor_off_lets_it_move_with_the_door_open(real):
    """For a broken sensor; switched back on, it holds again."""
    door(real, 'OPEN')
    sensor(real, False)
    assert not real.node.door_frozen
    assert push(real) > 0
    sensor(real, True)
    assert real.node.door_frozen
    assert push(real) == 0


def test_door_frozen_goes_out_latched_once_per_change(real):
    """gripper_teleop and the station read it; repeats are not resent."""
    node = real.node
    sent = []
    node.door_frozen_pub.publish = lambda msg: sent.append(msg.data)
    door(real, 'OPEN')          # still held: nothing new
    door(real, 'CLOSED')
    door(real, 'CLOSED')
    door(real, 'UNKNOWN')
    sensor(real, False)
    assert sent == [False, True, False]
    assert (node.door_frozen_pub.qos_profile.durability
            == DurabilityPolicy.TRANSIENT_LOCAL)


@pytest.mark.parametrize('topic', ['/station/door/state',
                                   '/arm_teleop/set_door_stop'])
def test_the_door_and_the_switch_are_heard_latched(real, topic):
    """Every SWITCH TO REAL ARM starts a new teleop, after both were sent."""
    subs = [s for s in real.node.subscriptions if s.topic_name == topic]
    assert len(subs) == 1, subs
    assert subs[0].qos_profile.durability == DurabilityPolicy.TRANSIENT_LOCAL


def test_the_station_and_the_driver_name_the_same_topics():
    """Teleop's names against the GUI's door.py and the driver's own."""
    from arm_teleop import cartesian_teleop as t
    root = pathlib.Path(__file__).resolve().parents[2]
    gui = (root / 'arm_station' / 'arm_station' / 'door.py').read_text()
    driver = (root / 'arm_hardware' / 'arm_hardware' / 'flashlight_driver.py').read_text()
    for name in (t.DOOR_SET_TOPIC, t.DOOR_STOP_TOPIC, t.DOOR_FROZEN_TOPIC,
                 t.DOOR_STATE_TOPIC):
        assert f"'{name}'" in gui, name
    assert f"'{t.DOOR_STATE_TOPIC}'" in driver
    assert f"'{t.DOOR_CLOSED}'" in driver
