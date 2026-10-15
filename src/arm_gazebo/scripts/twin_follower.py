#!/usr/bin/env python3
"""Copy the arm's /joint_states into the twin, so its cameras see the real pose.

The ROS side is one subscription. The Gazebo side is one Gazebo-transport
publisher per twin joint, on the topics `twin_description.py` gave the twin's
controllers - Gazebo transport rather than a ros_gz bridge, because a bridge
per joint would be twelve more ROS publishers on the station's graph for
something only the twin reads.

Mimic joints are worked out here from the twin's URDF rather than taken from
/joint_states. The mock and real arms report the gripper's one actuated joint,
and whether they also report the linkage behind it is up to the driver.

While a scene's block is held (D-038), twin_scene.py says how far open the
gripper must stay, and the follower keeps it there: the twin's jaws then stop
on the block, as the real ones would, instead of closing through it.

Stays within the partition the launch file sets (GZ_PARTITION), so a twin can
never steer a full simulation running on the same machine.
"""

import math
import sys
import xml.etree.ElementTree as ET

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from sensor_msgs.msg import JointState

from twin_description import (command_topic, HOLD_JOINT, HOLD_TOPIC, mimics,
                              movable_joints)

# Faster than the twin's cameras render (10 Hz) with room to spare, and far
# below joint_state_broadcaster's rate - every message past this is a Gazebo
# publish that changes nothing anybody can see.
SEND_HZ = 30.0


def targets(positions: dict, joints, mimic_of: dict, hold=None) -> dict:
    """Where each twin joint should be, given the arm's reported positions.

    A mimic joint follows its leader. Anything the arm has not reported is
    left out, so the twin holds it where it was rather than snapping to zero.
    `hold`, when not None, is the least HOLD_JOINT may be: a held block's
    width. Applied before the mimics, so both jaws stop on it.
    """
    if hold is not None and HOLD_JOINT in positions:
        positions = dict(positions)
        positions[HOLD_JOINT] = max(positions[HOLD_JOINT], hold)
    out = {}
    for joint in joints:
        if joint in mimic_of:
            leader, multiplier, offset = mimic_of[joint]
            if leader in positions:
                out[joint] = multiplier * positions[leader] + offset
        elif joint in positions:
            out[joint] = positions[joint]
    return out


class TwinFollower(Node):

    def __init__(self):
        super().__init__('twin_follower')
        description = self.declare_parameter('robot_description', '').value
        if not description:
            raise RuntimeError('twin_follower needs the twin robot_description')
        root = ET.fromstring(description)
        self._joints = movable_joints(root)
        self._mimic_of = mimics(root)

        # Imported here, not at the top: it is the one import that only works
        # on a machine with Gazebo, and failing inside the node says which
        # node could not start.
        from gz.msgs10.double_pb2 import Double
        from gz.transport13 import Node as GzNode
        self._double = Double
        self._gz = GzNode()
        self._pubs = {joint: self._gz.advertise(command_topic(joint), Double)
                      for joint in self._joints}
        self._hold = None
        self._gz.subscribe(Double, HOLD_TOPIC, self._on_hold)

        self._positions = {}
        self._dirty = False
        self.create_subscription(JointState, '/joint_states', self._on_states, 10)
        self.create_timer(1.0 / SEND_HZ, self._send)
        self.get_logger().info(
            f'twin_follower: {len(self._joints)} joints '
            f'({len(self._mimic_of)} mimic), sending at {SEND_HZ:.0f} Hz')

    def _on_states(self, msg) -> None:
        self._positions.update(zip(msg.name, msg.position))
        self._dirty = True

    def _on_hold(self, msg) -> None:
        # Gazebo transport's thread. One float, swapped whole.
        hold = None if math.isnan(msg.data) else float(msg.data)
        if hold != self._hold:
            self._hold = hold
            self._dirty = True

    def _send(self) -> None:
        if not self._dirty:
            return
        self._dirty = False
        for joint, value in targets(self._positions, self._joints,
                                    self._mimic_of, self._hold).items():
            self._pubs[joint].publish(self._double(data=float(value)))


def main(argv=None) -> int:
    rclpy.init(args=argv)
    node = TwinFollower()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
