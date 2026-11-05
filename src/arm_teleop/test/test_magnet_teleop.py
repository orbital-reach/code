"""
magnet_teleop, driven through the real node with real Joy and Bool messages.

It reads the gripper's own two controls, so these hold it to the meaning
D-037 gives them: the Open / close button flips what the ESP32 last
reported, a push of the hold axis to close is ON and to open is OFF, once
per push, and a halt ignores presses without switching anything off.
"""
from arm_teleop.gripper_teleop import AXIS_GRIPPER, BUTTON_GRIPPER_TOGGLE
from arm_teleop.magnet_teleop import AXIS_ACT, AXIS_REARM, MagnetTeleop
import pytest
import rclpy
from sensor_msgs.msg import Joy
from std_msgs.msg import Bool


class Magnet:
    """A live MagnetTeleop whose commands are kept in a list."""

    def __init__(self, node):
        self.node = node
        self.sent = []
        node.command_pub.publish = lambda msg: self.sent.append(msg.data)

    def joy(self, button=0, axis=0.0):
        buttons = [0] * (BUTTON_GRIPPER_TOGGLE + 1)
        buttons[BUTTON_GRIPPER_TOGGLE] = button
        axes = [0.0] * (AXIS_GRIPPER + 1)
        axes[AXIS_GRIPPER] = axis
        self.node._on_joy(Joy(buttons=buttons, axes=axes))

    def press(self):
        self.joy(button=1)
        self.joy(button=0)

    def report(self, on):
        self.node._on_state(Bool(data=on))


@pytest.fixture
def magnet():
    rclpy.init()
    node = MagnetTeleop()
    yield Magnet(node)
    node.destroy_node()
    rclpy.shutdown()


def test_the_first_press_switches_it_on(magnet):
    magnet.press()
    assert magnet.sent == [True]


def test_a_held_button_acts_once(magnet):
    for _ in range(5):
        magnet.joy(button=1)
    assert magnet.sent == [True]


def test_the_toggle_flips_what_the_esp32_reported(magnet):
    magnet.report(True)          # on, though this node never asked
    magnet.press()
    assert magnet.sent == [False]


def test_with_no_report_yet_the_toggle_flips_the_last_command(magnet):
    magnet.press()
    magnet.press()
    assert magnet.sent == [True, False]


def test_close_is_on_and_open_is_off(magnet):
    magnet.joy(axis=-1.0)
    magnet.joy(axis=0.0)
    magnet.joy(axis=1.0)
    assert magnet.sent == [True, False]


def test_a_held_axis_acts_once_per_push(magnet):
    for _ in range(5):
        magnet.joy(axis=-1.0)
    assert magnet.sent == [True]


def test_the_axis_rearms_only_near_zero(magnet):
    magnet.joy(axis=-1.0)
    magnet.joy(axis=-(AXIS_REARM + 0.05))     # eased off, not released
    magnet.joy(axis=-1.0)
    assert magnet.sent == [True]
    magnet.joy(axis=-(AXIS_REARM - 0.05))
    magnet.joy(axis=-AXIS_ACT)
    assert magnet.sent == [True, True]


def test_swung_to_the_other_side_without_letting_go_it_acts_at_once(magnet):
    """
    The user, 2026-11-05: held and swung, the second side waited for a release.

    No reading lands near zero on the way across: a dragged slider or a
    quick flick can jump the middle between two /joy messages.
    """
    magnet.joy(axis=-1.0)
    magnet.joy(axis=1.0)
    assert magnet.sent == [True, False]
    magnet.joy(axis=1.0)
    assert magnet.sent == [True, False]
    magnet.joy(axis=-AXIS_ACT)
    assert magnet.sent == [True, False, True]


def test_a_halt_ignores_presses_and_does_not_switch_it_off(magnet):
    magnet.press()
    magnet.node._on_halted(Bool(data=True))
    magnet.press()
    magnet.joy(axis=1.0)
    assert magnet.sent == [True]


def test_a_short_joy_message_is_not_a_press(magnet):
    magnet.node._on_joy(Joy(buttons=[1, 1], axes=[-1.0]))
    assert magnet.sent == []


def test_assisted_close_is_on_and_open_is_off(magnet):
    """D-053: assisted mode's grasp step, through the same _send as a press."""
    from arm_teleop.assist import GRIP_CLOSE, GRIP_OPEN
    from std_msgs.msg import String
    magnet.node._on_command(String(data=GRIP_CLOSE))
    magnet.node._on_command(String(data=GRIP_OPEN))
    magnet.node._on_command(String(data='squeeze'))
    assert magnet.sent == [True, False]
