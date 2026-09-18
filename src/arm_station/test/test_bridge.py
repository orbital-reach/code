"""A ROS message has to cross a thread boundary and arrive as a Qt signal.

This is the one mechanism the whole GUI rests on, and it is the one most likely
to break silently: a signal emitted from the executor thread that never reaches
the main thread looks exactly like a stack that never became ready. So it is
tested against a real publisher rather than a mock.
"""

import time

import pytest
import rclpy
from rclpy.node import Node
from std_msgs.msg import Bool

from arm_station.ros.bridge import LATCHED, StationBridge


@pytest.fixture
def ros_context():
    rclpy.init()
    yield
    if rclpy.ok():
        rclpy.shutdown()


def test_ready_message_arrives_as_a_qt_signal(qapp, ros_context):
    received = []
    bridge = StationBridge(node_name='station_gui_under_test')
    bridge.ready_changed.connect(received.append)
    bridge.start()

    publisher_node = Node('station_ready_test_publisher')
    publisher = publisher_node.create_publisher(Bool, '/station/ready', LATCHED)

    deadline = time.time() + 10.0
    while time.time() < deadline and not received:
        publisher.publish(Bool(data=True))
        rclpy.spin_once(publisher_node, timeout_sec=0.05)
        qapp.processEvents()

    publisher_node.destroy_node()
    bridge.stop()

    assert received, 'no ready signal reached the Qt thread within 10 s'
    assert received[0] is True


def test_stop_is_safe_before_start(qapp, ros_context):
    StationBridge(node_name='never_started').stop()
