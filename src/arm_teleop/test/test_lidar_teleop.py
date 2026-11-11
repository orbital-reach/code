"""
lidar_teleop, driven through the real node with real Joy and Bool messages.

With the lidar fitted the gripper's controls record and pause its 3D cloud
(D-059): CLOSE records, OPEN pauses, the toggle flips what cloud_builder
last said, and teleop's SCAN records, since a room scan into a paused cloud
would keep nothing.
"""
from arm_teleop import cartesian_teleop as ct
from arm_teleop.gripper_teleop import AXIS_GRIPPER, BUTTON_GRIPPER_TOGGLE
from arm_teleop.lidar_teleop import (BUTTON_LIDAR_SCAN, LidarTeleop,
                                     RECORD_TOPIC, RECORDING_TOPIC)
import pytest
import rclpy
from sensor_msgs.msg import Joy
from std_msgs.msg import Bool


class Lidar:
    """A live LidarTeleop whose requests are kept in a list."""

    def __init__(self, node):
        self.node = node
        self.sent = []
        node.record_pub.publish = lambda msg: self.sent.append(msg.data)

    def joy(self, axis=0.0, toggle=0, scan=0):
        buttons = [0] * (max(BUTTON_GRIPPER_TOGGLE, BUTTON_LIDAR_SCAN) + 1)
        buttons[BUTTON_GRIPPER_TOGGLE] = toggle
        buttons[BUTTON_LIDAR_SCAN] = scan
        axes = [0.0] * (AXIS_GRIPPER + 1)
        axes[AXIS_GRIPPER] = axis
        self.node._on_joy(Joy(buttons=buttons, axes=axes))

    def report(self, recording):
        self.node._on_recording(Bool(data=recording))


@pytest.fixture
def lidar():
    rclpy.init()
    node = LidarTeleop()
    yield Lidar(node)
    node.destroy_node()
    rclpy.shutdown()


def test_close_records_and_open_pauses(lidar):
    lidar.joy(axis=-1.0)
    lidar.joy(axis=0.0)
    lidar.joy(axis=1.0)
    assert lidar.sent == [True, False]


def test_a_held_button_acts_once(lidar):
    for _ in range(5):
        lidar.joy(axis=1.0)
    assert lidar.sent == [False]


def test_swung_across_without_letting_go_acts_at_once(lidar):
    lidar.joy(axis=1.0)
    lidar.joy(axis=-1.0)
    assert lidar.sent == [False, True]


def test_the_toggle_flips_what_the_cloud_said(lidar):
    # Nothing heard yet counts as paused, as cloud_builder starts.
    lidar.joy(toggle=1)
    lidar.joy(toggle=0)
    lidar.report(True)
    lidar.joy(toggle=1)
    lidar.joy(toggle=0)
    lidar.report(False)
    lidar.joy(toggle=1)
    assert lidar.sent == [True, False, True]


def test_scan_the_room_records(lidar):
    lidar.joy(scan=1)
    lidar.joy(scan=1)
    assert lidar.sent == [True]


def test_its_numbers_and_names_are_the_others():
    """The scan button is teleop's, the topics cloud_builder's."""
    from arm_lidar import cloud_builder
    assert BUTTON_LIDAR_SCAN == ct.BUTTON_LIDAR_SCAN
    assert RECORD_TOPIC == cloud_builder.RECORD_TOPIC
    assert RECORDING_TOPIC == cloud_builder.RECORDING_TOPIC


def test_park_pauses_the_cloud(lidar):
    """D-035 amended, 2026-11-11: paused before the arm moves to its rest pose."""
    from std_msgs.msg import Empty
    assert ct.TOOL_REST_TOPIC in {s.topic_name for s in lidar.node.subscriptions}
    lidar.joy(axis=-1.0)
    lidar.joy()
    lidar.node._on_rest(Empty())
    assert lidar.sent == [True, False]
