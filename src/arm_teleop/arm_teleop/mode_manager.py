#!/usr/bin/env python3
"""
Mode manager — sits between input devices and MoveIt Servo.

Today: pure passthrough, /teleop/raw_cmd -> /servo_node/delta_twist_cmds.

This is deliberately its own node (not input publishing straight to
Servo) so that:
  - input nodes never need to know Servo's topic name/type. If Servo
    is swapped for something else later, only this file changes.
  - manual vs. assisted mode switching, and the "lock EE parallel /
    perpendicular to ground" behaviors, get added HERE later without
    touching keyboard_teleop.py or Servo config.

Future manual-mode additions will likely live in a callback that
rewrites/clamps components of the twist (e.g. zero out linear.z while
a "stay parallel" button is held) before republishing.
"""
import rclpy
from rclpy.node import Node
from geometry_msgs.msg import TwistStamped


class ModeManager(Node):
    def __init__(self):
        super().__init__('mode_manager')
        self.mode = self.declare_parameter('mode', 'manual').value

        self.sub = self.create_subscription(
            TwistStamped, '/teleop/raw_cmd', self.on_raw_cmd, 10)
        self.pub = self.create_publisher(
            TwistStamped, '/servo_node/delta_twist_cmds', 10)

        self.get_logger().info(f'Mode manager running in "{self.mode}" mode '
                                f'(passthrough only for now).')

    def on_raw_cmd(self, msg: TwistStamped):
        if self.mode == 'manual':
            # Passthrough. Hook point for future constraint logic:
            # e.g. if self.lock_parallel: msg.twist.angular.x = 0.0 ...
            self.pub.publish(msg)
        else:
            # 'assisted' mode: not implemented yet. Drop raw cartesian
            # commands rather than forwarding them, since assisted
            # mode will use a different command path (step/path
            # progress), not free-form twists.
            pass


def main():
    rclpy.init()
    node = ModeManager()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()