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
  axis 9     gripper          pushed to close (-): ON; to open (+): OFF

Close means ON because closing is how a gripper takes hold. The axis acts
once per push, as the toggle does per press, so holding it does not repeat:
it acts again once it has come back near zero, or at once when pushed to the
other side. The user, 2026-11-05: held and swung from one side to the
other, the second side did nothing until it was let go, because no reading
had landed near zero on the way across.

Only one of this node and gripper_teleop runs, whichever the fitted tool
needs, so the two never both answer button 14.

Rules, following gripper_teleop's where a magnet has the same question:

  - halted (/arm_teleop/halted, latched, from cartesian_teleop): presses
    are ignored, as the jaws ignore them. The magnet is NOT switched off by
    a halt; whatever it holds stays held (the operator's call, 2026-10-13).
  - the toggle flips what the ESP32 last REPORTED (/magnet/state), and only
    falls back to this node's last command before any report has come.
  - stale /joy needs no rule: nothing here is a rate that could latch.
"""
from arm_teleop.assist import GRIP_CLOSE, GRIP_OPEN, GRIPPER_COMMAND_TOPIC
from arm_teleop.gripper_teleop import AXIS_GRIPPER, BUTTON_GRIPPER_TOGGLE
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, qos_profile_sensor_data, QoSProfile
from sensor_msgs.msg import Joy
from std_msgs.msg import Bool, String

# The axis acts when pushed past ACT and re-arms back inside REARM, so a
# trigger resting near a threshold cannot chatter; past ACT on the other
# side, it acts at once.
AXIS_ACT = 0.5
AXIS_REARM = 0.2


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
        self.reported = None       # what the ESP32 last said, or None
        self.commanded = False     # what this node last asked for
        self.halted = False
        self.axis_side = 0         # -1 close or +1 open: acted this push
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
            current = self.reported if self.reported is not None \
                else self.commanded
            self._send(not current)

        if abs(axis) <= AXIS_REARM:
            self.axis_side = 0
        elif abs(axis) >= AXIS_ACT:
            side = -1 if axis < 0.0 else 1
            if side != self.axis_side:
                self.axis_side = side
                self._send(side < 0)

    def _on_command(self, msg: String):
        if msg.data in (GRIP_CLOSE, GRIP_OPEN):
            self._send(msg.data == GRIP_CLOSE)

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
