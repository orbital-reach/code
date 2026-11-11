#!/usr/bin/env python3
"""
Switch the electromagnet end effector on and off from /joy (D-037).

  keyboard_teleop --/joy--> magnet_teleop --/magnet/command--> magnet_driver
                                 ^                                   |
                                 +--------/magnet/state--------------+

It answers to the gripper's own two controls, so the station's Open / close
button, the keyboard's f, r and v, and a gamepad's trigger all work with no
new /joy index and no change to any input:

  button 14  gripper_toggle   ON if the magnet is off, OFF if it is on
  axis 9     gripper          pushed to close (-): ON; to open (+): OFF;
                              to close twice in double_click_s: REVERSE

Close means ON because closing is how a gripper takes hold. The axis acts
once per push, as the toggle does per press (axis_push.py), so the station's
OPEN and CLOSE buttons, which hold it while pressed (D-059), are pressed once
for ON and once for OFF.

**Close twice quickly reverses it** (D-059): a second push to close within
double_click_s (0.4 s) of the first, with no push to open between, asks
magnet_driver for a reverse of reverse_s seconds (2), after which the board
leaves it off. The first push has switched it ON already: waiting to see
whether a second comes would hold up every ON. The user chose 2 s after
being told a reversed magnet holds plain steel just as ON does and pushes
away only a magnet. Block code cannot set it off by accident: it pushes only
while the magnet is not yet what it asks for (blocks/runner.py, _Magnet), so
never to close twice without an open between.

Only one of this node and gripper_teleop runs, whichever the fitted tool
needs, so the two never both answer button 14.

Rules, following gripper_teleop's where a magnet has the same question:

  - halted (/arm_teleop/halted, latched, from cartesian_teleop): presses
    are ignored, as the jaws ignore them. The magnet is NOT switched off by
    a halt; whatever it holds stays held (the operator's call, 2026-10-13).
  - the toggle flips what the ESP32 last REPORTED (/magnet/state), and only
    falls back to this node's last command before any report has come.
  - stale /joy needs no rule: nothing here is a rate that could latch.
  - PARK (cartesian_teleop's TOOL_REST_TOPIC, D-035 amended 2026-11-11)
    switches it OFF before the arm moves, so whatever it holds drops where
    the operator left it, not under the arm at the rest pose.
"""
import time

from arm_teleop.assist import GRIP_CLOSE, GRIP_OPEN, GRIPPER_COMMAND_TOPIC
from arm_teleop.axis_push import AxisPushes, CLOSE, OPEN
from arm_teleop.cartesian_teleop import TOOL_REST_TOPIC
from arm_teleop.gripper_teleop import AXIS_GRIPPER, BUTTON_GRIPPER_TOGGLE
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, qos_profile_sensor_data, QoSProfile
from sensor_msgs.msg import Joy
from std_msgs.msg import Bool, Empty, Float32, String

# Two pushes to close this close together reverse the magnet (D-059): the
# usual desktop double-click time, ESTIMATED to suit a child's double press.
DOUBLE_CLICK_S = 0.4
# How long a reverse lasts: the user's 2 s (2026-11-05). The board ends any
# reverse by itself, and refuses one over 5 s (firmware/flashlight).
REVERSE_S = 2.0
# magnet_driver's (arm_hardware), named here because nothing in this
# package imports that one; test_magnet_teleop.py holds the two together.
REVERSE_TOPIC = '/magnet/reverse'


class MagnetTeleop(Node):
    """Turn the gripper's toggle and hold axis into magnet on/off commands."""

    def __init__(self, **kwargs):
        super().__init__('magnet_teleop', **kwargs)
        latched = QoSProfile(depth=1,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.command_pub = self.create_publisher(Bool, '/magnet/command', 10)
        self.create_subscription(Joy, '/joy', self._on_joy,
                                 qos_profile_sensor_data)
        self.create_subscription(Bool, '/magnet/state', self._on_state,
                                 latched)
        self.create_subscription(Bool, '/arm_teleop/halted', self._on_halted,
                                 latched)
        # Assisted mode's grasp step (D-053), as gripper_teleop takes it:
        # 'close' is the magnet ON, 'open' OFF.
        self.create_subscription(String, GRIPPER_COMMAND_TOPIC, self._on_command, 10)
        # PARK: OFF before the arm moves. Volatile, as the line above.
        self.create_subscription(Empty, TOOL_REST_TOPIC, self._on_rest, 10)
        self.declare_parameter('double_click_s', DOUBLE_CLICK_S)
        self.declare_parameter('reverse_s', REVERSE_S)
        self.reverse_pub = self.create_publisher(Float32, REVERSE_TOPIC, 10)
        self.reported = None       # what the ESP32 last said, or None
        self.commanded = False     # what this node last asked for
        self.halted = False
        self.axis = AxisPushes()
        self.last_close = None     # when the last push to close began
        self.clock = time.monotonic
        self.prev_buttons = []
        self.get_logger().info(
            f'magnet_teleop: /joy button {BUTTON_GRIPPER_TOGGLE} toggles, '
            f'axis {AXIS_GRIPPER} closes (-) for ON and opens (+) for OFF.')

    def _on_state(self, msg: Bool):
        self.reported = bool(msg.data)

    def _on_halted(self, msg: Bool):
        self.halted = bool(msg.data)

    def _on_joy(self, msg: Joy):
        # Bounds-checked like every other /joy read: a device that sends
        # fewer axes or buttons reports "not held" and "not pressed".
        now = (msg.buttons[BUTTON_GRIPPER_TOGGLE]
               if len(msg.buttons) > BUTTON_GRIPPER_TOGGLE else 0)
        was = (self.prev_buttons[BUTTON_GRIPPER_TOGGLE]
               if len(self.prev_buttons) > BUTTON_GRIPPER_TOGGLE else 0)
        self.prev_buttons = list(msg.buttons)
        axis = (float(msg.axes[AXIS_GRIPPER])
                if len(msg.axes) > AXIS_GRIPPER else 0.0)

        if now and not was:
            self.last_close = None
            current = self.reported if self.reported is not None \
                else self.commanded
            self._send(not current)

        push = self.axis.feed(axis)
        if push == CLOSE:
            self._close_pushed()
        elif push == OPEN:
            self.last_close = None
            self._send(False)

    def _close_pushed(self):
        """ON, or the second of two quick pushes to close: REVERSE (D-059)."""
        now = self.clock()
        window = float(self.get_parameter('double_click_s').value)
        if self.last_close is not None and now - self.last_close <= window:
            self.last_close = None
            self._reverse()
            return
        self.last_close = now
        self._send(True)

    def _reverse(self):
        seconds = float(self.get_parameter('reverse_s').value)
        if self.halted:
            self.get_logger().warning('HALTED - magnet REVERSE ignored')
            return
        self.reverse_pub.publish(Float32(data=seconds))
        self.get_logger().info(f'magnet REVERSE for {seconds:g} s')

    def _on_command(self, msg: String):
        if msg.data in (GRIP_CLOSE, GRIP_OPEN):
            self._send(msg.data == GRIP_CLOSE)

    def _on_rest(self, _msg):
        """PARK: OFF, before the arm moves."""
        self.last_close = None
        self._send(False)

    def _send(self, on):
        if self.halted:
            self.get_logger().warning(
                f'HALTED - magnet {"ON" if on else "OFF"} ignored')
            return
        self.commanded = on
        self.command_pub.publish(Bool(data=on))
        self.get_logger().info(f'magnet {"ON" if on else "OFF"}')


def main(args=None):
    rclpy.init(args=args)
    node = MagnetTeleop()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
