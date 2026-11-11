#!/usr/bin/env python3
"""
Record or pause the lidar's 3D cloud from /joy (D-059).

  /joy --> lidar_teleop --/lidar/cloud/record (Bool, True = record)--> lidar_cloud_builder
               ^                                                             |
               +--------/lidar/cloud/recording (Bool, latched)---------------+

With the lidar fitted, the gripper's controls work its cloud, as they work
the magnet with the magnet fitted (magnet_teleop):

  axis 9     gripper          pushed to close (-): record; to open (+): pause
  button 14  gripper_toggle   pause if recording, record if paused
  button 22  lidar_scan       record: SCAN THE ROOM into a paused cloud
                              would keep nothing

Recording adds what cloud_builder keeps (still scans, D-054) to the cloud;
paused, the cloud is kept and nothing is added, while the live slice and the
beams go on showing what the lidar sees. The station's OPEN and CLOSE
buttons hold the axis while pressed, so each is pressed once (axis_push.py).
cloud_builder starts paused since 2026-11-05 (docs/lidar.md s12), so
nothing goes into the cloud until a CLOSE, a toggle or SCAN THE ROOM.

PARK (cartesian_teleop's TOOL_REST_TOPIC, D-035 amended 2026-11-11)
pauses it before the arm moves, so the scans the lidar takes from the rest
pose, looking at the table, are not kept. The operator asked that the
lidar "stop sending data" there, and chose this over stopping the lidar
itself: the live slice and the beams go on.

A halt changes nothing here: recording moves nothing.
"""
from arm_teleop.axis_push import AxisPushes, CLOSE, OPEN
from arm_teleop.cartesian_teleop import TOOL_REST_TOPIC
from arm_teleop.gripper_teleop import AXIS_GRIPPER, BUTTON_GRIPPER_TOGGLE
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, qos_profile_sensor_data, QoSProfile
from sensor_msgs.msg import Joy
from std_msgs.msg import Bool, Empty

# cartesian_teleop's SCAN (D-054), named here as well; test_lidar_teleop.py
# holds the two, and the contract, together. (This was once kept from
# importing cartesian_teleop, for its KDL and URDF parser, but the
# gripper_teleop import above has always brought it in.)
BUTTON_LIDAR_SCAN = 22

RECORD_TOPIC = '/lidar/cloud/record'
RECORDING_TOPIC = '/lidar/cloud/recording'


class LidarTeleop(Node):
    """Turn the gripper's controls into record and pause for the cloud."""

    def __init__(self, **kwargs):
        super().__init__('lidar_teleop', **kwargs)
        latched = QoSProfile(depth=1,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.record_pub = self.create_publisher(Bool, RECORD_TOPIC, 10)
        self.create_subscription(Joy, '/joy', self._on_joy,
                                 qos_profile_sensor_data)
        self.create_subscription(Bool, RECORDING_TOPIC, self._on_recording,
                                 latched)
        # PARK: pause before the arm moves. Volatile: a request.
        self.create_subscription(Empty, TOOL_REST_TOPIC, self._on_rest, 10)
        self.reported = None        # what cloud_builder last said, or None
        self.axis = AxisPushes()
        self.prev_buttons = []
        self.get_logger().info(
            f'lidar_teleop: axis {AXIS_GRIPPER} closes (-) to record and '
            f'opens (+) to pause; button {BUTTON_GRIPPER_TOGGLE} toggles; '
            f'button {BUTTON_LIDAR_SCAN} records.')

    def _on_recording(self, msg: Bool):
        self.reported = bool(msg.data)

    def _pressed(self, msg: Joy, index: int) -> bool:
        now = msg.buttons[index] if len(msg.buttons) > index else 0
        was = (self.prev_buttons[index]
               if len(self.prev_buttons) > index else 0)
        return bool(now) and not was

    def _on_joy(self, msg: Joy):
        toggle = self._pressed(msg, BUTTON_GRIPPER_TOGGLE)
        scan = self._pressed(msg, BUTTON_LIDAR_SCAN)
        self.prev_buttons = list(msg.buttons)
        axis = (float(msg.axes[AXIS_GRIPPER])
                if len(msg.axes) > AXIS_GRIPPER else 0.0)

        if toggle:
            # Pause only if it said recording: unknown counts as paused,
            # which is how cloud_builder starts.
            self._send(self.reported is not True)
        if scan:
            self._send(True)
        push = self.axis.feed(axis)
        if push == CLOSE:
            self._send(True)
        elif push == OPEN:
            self._send(False)

    def _on_rest(self, _msg):
        """PARK: pause, before the arm moves."""
        self._send(False)

    def _send(self, record: bool):
        self.record_pub.publish(Bool(data=record))
        self.get_logger().info('lidar cloud: RECORD' if record
                               else 'lidar cloud: PAUSE')


def main(args=None):
    rclpy.init(args=args)
    node = LidarTeleop()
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
