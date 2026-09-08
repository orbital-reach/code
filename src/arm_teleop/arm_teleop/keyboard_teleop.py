#!/usr/bin/env python3
"""
Keyboard stand-in for a real joystick/controller. Publishes
geometry_msgs/TwistStamped on /teleop/raw_cmd — this topic+type is the
contract every future input device (joystick, steering wheel, touch UI)
must also publish to. Nothing downstream (mode manager, Servo) needs to
know keyboard exists.

Keys:
  w/s -> +x/-x   a/d -> +y/-y   r/f -> +z/-z
  j/l -> +yaw/-yaw   i/k -> +pitch/-pitch   u/o -> +roll/-roll
  q   -> quit
"""
import sys
import termios
import tty
import select

import rclpy
from rclpy.node import Node
from geometry_msgs.msg import TwistStamped

LINEAR_SPEED = 0.05   # m/s equivalent per tick
ANGULAR_SPEED = 0.3   # rad/s equivalent per tick

KEY_MAP = {
    'w': (1, 0, 0, 0, 0, 0), 's': (-1, 0, 0, 0, 0, 0),
    'a': (0, 1, 0, 0, 0, 0), 'd': (0, -1, 0, 0, 0, 0),
    'r': (0, 0, 1, 0, 0, 0), 'f': (0, 0, -1, 0, 0, 0),
    'u': (0, 0, 0, 1, 0, 0), 'o': (0, 0, 0, -1, 0, 0),  # roll
    'i': (0, 0, 0, 0, 1, 0), 'k': (0, 0, 0, 0, -1, 0),  # pitch
    'j': (0, 0, 0, 0, 0, 1), 'l': (0, 0, 0, 0, 0, -1),  # yaw
}


class KeyboardTeleop(Node):
    def __init__(self):
        super().__init__('keyboard_teleop')
        self.pub = self.create_publisher(TwistStamped, '/teleop/raw_cmd', 10)
        self.frame_id = self.declare_parameter('frame_id', 'ee_mount').value
        self.timer = self.create_timer(0.05, self.tick)  # 20 Hz
        self.settings = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin.fileno())
        self.get_logger().info('Keyboard teleop running. w/a/s/d/r/f translate, '
                                'u/o/i/k/j/l rotate, q to quit.')

    def get_key(self):
        if select.select([sys.stdin], [], [], 0)[0]:
            return sys.stdin.read(1)
        return ''

    def tick(self):
        key = self.get_key()
        if key == 'q':
            self.get_logger().info('Quit requested.')
            rclpy.shutdown()
            return

        msg = TwistStamped()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = self.frame_id

        if key in KEY_MAP:
            dx, dy, dz, droll, dpitch, dyaw = KEY_MAP[key]
            msg.twist.linear.x = dx * LINEAR_SPEED
            msg.twist.linear.y = dy * LINEAR_SPEED
            msg.twist.linear.z = dz * LINEAR_SPEED
            msg.twist.angular.x = droll * ANGULAR_SPEED
            msg.twist.angular.y = dpitch * ANGULAR_SPEED
            msg.twist.angular.z = dyaw * ANGULAR_SPEED
        # else: no key pressed this tick -> publish zero twist (stop).
        # Always publishing (even zeros) means Servo/downstream never
        # stalls waiting on a message that never comes.

        self.pub.publish(msg)

    def restore_terminal(self):
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self.settings)


def main():
    rclpy.init()
    node = KeyboardTeleop()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.restore_terminal()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()