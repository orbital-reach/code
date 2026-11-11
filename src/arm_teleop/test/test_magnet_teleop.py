"""
magnet_teleop, driven through the real node with real Joy and Bool messages.

It reads the gripper's own two controls, so these hold it to the meaning
D-037 gives them: the Open / close button flips what the ESP32 last
reported, a push of the hold axis to close is ON and to open is OFF, once
per push, and a halt ignores presses without switching anything off.
"""
from arm_teleop.axis_push import AXIS_ACT, AXIS_REARM
from arm_teleop.gripper_teleop import AXIS_GRIPPER, BUTTON_GRIPPER_TOGGLE
from arm_teleop.magnet_teleop import MagnetTeleop, REVERSE_S, REVERSE_TOPIC
import pytest
import rclpy
from sensor_msgs.msg import Joy
from std_msgs.msg import Bool


class Magnet:
    """A live MagnetTeleop whose commands are kept in a list."""

    def __init__(self, node):
        self.node = node
        self.sent = []
        self.reversed = []
        node.command_pub.publish = lambda msg: self.sent.append(msg.data)
        node.reverse_pub.publish = lambda msg: self.reversed.append(msg.data)
        # Its own clock, a second per message unless a test says otherwise,
        # so two pushes are a double click only where a test means one.
        self.t, self.step = 0.0, 1.0
        node.clock = lambda: self.t

    def joy(self, button=0, axis=0.0):
        buttons = [0] * (BUTTON_GRIPPER_TOGGLE + 1)
        buttons[BUTTON_GRIPPER_TOGGLE] = button
        axes = [0.0] * (AXIS_GRIPPER + 1)
        axes[AXIS_GRIPPER] = axis
        self.node._on_joy(Joy(buttons=buttons, axes=axes))
        self.t += self.step

    def click(self, axis):
        """Press the station's OPEN (+1) or CLOSE (-1) button once."""
        self.joy(axis=axis)
        self.joy(axis=0.0)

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


def test_close_double_clicked_reverses_it_for_two_seconds(magnet):
    """D-059: the first click is ON; the second, quick, asks for REVERSE."""
    magnet.step = 0.1
    magnet.click(-1.0)
    magnet.click(-1.0)
    assert magnet.sent == [True]
    assert magnet.reversed == [REVERSE_S] == [2.0]


def test_close_clicked_twice_slowly_is_on_twice(magnet):
    magnet.step = 0.25              # 0.5 s between the clicks
    magnet.click(-1.0)
    magnet.click(-1.0)
    assert magnet.sent == [True, True] and magnet.reversed == []


def test_an_open_between_two_quick_closes_is_no_double_click(magnet):
    magnet.step = 0.05
    magnet.click(-1.0)
    magnet.click(1.0)
    magnet.click(-1.0)
    assert magnet.sent == [True, False, True] and magnet.reversed == []


def test_a_third_quick_close_starts_again(magnet):
    magnet.step = 0.05
    magnet.click(-1.0)
    magnet.click(-1.0)
    magnet.click(-1.0)
    assert magnet.sent == [True, True] and magnet.reversed == [2.0]


def test_a_halt_ignores_a_reverse(magnet):
    magnet.node._on_halted(Bool(data=True))
    magnet.step = 0.1
    magnet.click(-1.0)
    magnet.click(-1.0)
    assert magnet.sent == [] and magnet.reversed == []


def test_the_reverse_goes_where_magnet_driver_listens():
    from arm_hardware import magnet_driver
    assert REVERSE_TOPIC == magnet_driver.REVERSE_TOPIC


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


def test_park_switches_it_off(magnet):
    """D-035 amended, 2026-11-11: OFF before the arm moves to its rest pose."""
    from arm_teleop.cartesian_teleop import TOOL_REST_TOPIC
    from std_msgs.msg import Empty
    assert TOOL_REST_TOPIC in {s.topic_name for s in magnet.node.subscriptions}
    magnet.step = 0.1
    magnet.click(-1.0)                    # ON
    magnet.node._on_rest(Empty())         # OFF
    magnet.click(-1.0)                    # ON again: OFF came between, no REVERSE
    assert magnet.sent == [True, False, True]
    assert magnet.reversed == []
