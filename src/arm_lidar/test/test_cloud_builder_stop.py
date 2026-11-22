"""
A stopped cloud_builder leaves nothing in the ARM VIEW (2026-11-21).

The user: "when switching to another end effector after using the lidar,
the most recent lidar scan stays on the 3d sim view and cant be cleared
because the end effector has been switched already". RViz keeps the last
cloud it was sent, and a TOOL change stops the lidar's nodes with SIGTERM
to the stack's group (run_robot.sh's cleanup).

Here the real node runs as its own process on a ROS domain of its own,
localhost only, is given a scan to keep, and is sent SIGTERM. Subscribers
with the QoS of station_arm.rviz's LidarCloud and LidarLive must have an
empty cloud and slice from it before it exits, and it must exit 0.
"""
import os
import pathlib
import signal
import subprocess
import sys
import time

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1]
# A domain no other test here uses.
TEST_DOMAIN = 211


@pytest.fixture
def ros(monkeypatch):
    """Start rclpy on the test's own domain, without the shell's DDS profile."""
    import rclpy
    monkeypatch.setenv('ROS_AUTOMATIC_DISCOVERY_RANGE', 'LOCALHOST')
    monkeypatch.delenv('FASTRTPS_DEFAULT_PROFILES_FILE', raising=False)
    rclpy.init(domain_id=TEST_DOMAIN)
    yield rclpy
    if rclpy.ok():
        rclpy.shutdown()


def start_builder(signal_name):
    """Start cloud_builder from this tree, recording, on the test's domain."""
    env = dict(os.environ, ROS_DOMAIN_ID=str(TEST_DOMAIN),
               ROS_AUTOMATIC_DISCOVERY_RANGE='LOCALHOST', PYTHONUNBUFFERED='1')
    env.pop('FASTRTPS_DEFAULT_PROFILES_FILE', None)
    return subprocess.Popen(
        [sys.executable, '-m', 'arm_lidar.cloud_builder', '--ros-args',
         '-p', 'recording:=true', '-r', '__node:=cloud_builder_stop_test_'
         + signal_name.lower()],
        cwd=str(PKG), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True)


@pytest.mark.parametrize('signal_name', ['SIGTERM', 'SIGINT'])
def test_a_stopped_builder_empties_the_cloud_and_slice_rviz_shows(ros, signal_name):
    from geometry_msgs.msg import TransformStamped
    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import LaserScan, PointCloud2
    from tf2_msgs.msg import TFMessage

    node = ros.create_node('cloud_builder_stop_probe')
    # As station_arm.rviz subscribes: depth 1, reliable; the cloud latched.
    cloud_qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                           durability=DurabilityPolicy.TRANSIENT_LOCAL)
    live_qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)
    clouds, lives = [], []
    node.create_subscription(PointCloud2, '/lidar/cloud',
                             lambda m: clouds.append(m.width), cloud_qos)
    node.create_subscription(PointCloud2, '/lidar/live',
                             lambda m: lives.append(m.width), live_qos)
    tf_pub = node.create_publisher(
        TFMessage, '/tf_static',
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    t = TransformStamped()
    t.header.frame_id, t.child_frame_id = 'base_link', 'lidar_link'
    t.transform.rotation.w = 1.0
    tf_pub.publish(TFMessage(transforms=[t]))
    scan_pub = node.create_publisher(LaserScan, '/lidar/scan', 10)
    msg = LaserScan()
    msg.angle_min, msg.angle_increment = -3.14159, 2 * 3.14159 / 360
    msg.range_min, msg.range_max = 0.05, 12.0
    msg.ranges = [float('inf')] * 360
    msg.ranges[180] = 1.0

    proc = start_builder(signal_name)
    try:
        end = time.monotonic() + 20.0
        while time.monotonic() < end and not (clouds and clouds[-1] > 0 and lives):
            scan_pub.publish(msg)
            ros.spin_once(node, timeout_sec=0.1)
        assert clouds and clouds[-1] == 1 and lives and lives[-1] == 1, (clouds, lives)
        # Nothing more in flight before the signal.
        end = time.monotonic() + 0.5
        while time.monotonic() < end:
            ros.spin_once(node, timeout_sec=0.05)
        before = len(clouds), len(lives)
        proc.send_signal(getattr(signal, signal_name))
        end = time.monotonic() + 8.0
        while time.monotonic() < end and proc.poll() is None:
            ros.spin_once(node, timeout_sec=0.05)
        for _ in range(10):
            ros.spin_once(node, timeout_sec=0.05)
    finally:
        if proc.poll() is None:
            proc.kill()
        out = proc.communicate(timeout=5)[0]
        node.destroy_node()
    assert proc.returncode == 0, out
    assert 'Traceback' not in out, out
    assert clouds[before[0]:] == [0], (clouds, out)
    assert lives[before[1]:] == [0], (lives, out)
    assert 'sent the ARM VIEW an empty cloud' in out, out
    assert 'not acknowledged' not in out, out
