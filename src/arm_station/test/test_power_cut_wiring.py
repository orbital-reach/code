"""THE POWER WAS CUT's topics, end to end over ROS on a private domain (D-080).

The station's bridge asks, and the real power nodes take the request up; the
supervisor hears the power nodes. Each node is built with its worker loop
switched off, so no sequence runs: nothing pings, reads a plug or swaps a
stack. A real wake on the station host could switch the camera Pi's plug on.
"""

import time

import pytest

TEST_DOMAIN = 211


@pytest.fixture
def ros_context():
    import rclpy
    rclpy.init(domain_id=TEST_DOMAIN)
    yield
    if rclpy.ok():
        rclpy.shutdown()


def until(qapp, node, ask, done, seconds=10.0):
    """Ask again every 0.2 s until done: a volatile request sent before the
    subscription has matched is dropped."""
    import rclpy
    end = time.monotonic() + seconds
    next_ask = 0.0
    while time.monotonic() < end:
        if ask is not None and time.monotonic() >= next_ask:
            ask()
            next_ask = time.monotonic() + 0.2
        rclpy.spin_once(node, timeout_sec=0.05)
        qapp.processEvents()
        if done():
            return True
    return False


@pytest.fixture
def bridge(qapp, ros_context):
    from arm_station.ros.bridge import StationBridge
    made = StationBridge(node_name='station_gui_power_cut_test')
    made.start()
    yield made
    made.stop()


def test_restart_everything_reaches_arm_power(qapp, bridge, monkeypatch, tmp_path):
    from arm_station.power import arm_power
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    monkeypatch.setattr(arm_power.ArmPower, '_run', lambda self: None)
    node = arm_power.ArmPower()
    try:
        assert until(qapp, node, bridge.request_arm_restart,
                     lambda: node._wanted == ('restart', True))
    finally:
        node.stop()
        node.destroy_node()


def test_restart_everything_reaches_camera_pi_power(qapp, bridge, monkeypatch):
    from arm_station.power import camera_pi_power
    from arm_station.power import sequence
    monkeypatch.setattr(camera_pi_power.CameraPiPower, '_run', lambda self: None)
    node = camera_pi_power.CameraPiPower()
    try:
        assert until(qapp, node, bridge.request_camera_pi_wake,
                     lambda: node._wanted is sequence.wake)
    finally:
        node.stop()
        node.destroy_node()


def published_topics() -> dict:
    """Where each power node publishes its state, read from the nodes
    themselves, not from the supervisor that listens."""
    import re
    from pathlib import Path
    from arm_station.lights import node as lights_node
    from arm_station.power import arm_power, camera_pi_power
    topics = {'arm': '/station/arm/power', 'camera_pi': '/station/camera_pi/power'}
    for name, module in (('arm', arm_power), ('camera_pi', camera_pi_power)):
        source = Path(module.__file__).read_text(encoding='utf-8')
        # Its state publisher is self._pub; arm_power has latched tool topics too.
        found = re.findall(r"self\._pub = self\.create_publisher\(String, '([^']+)', LATCHED\)",
                           source)
        assert found == [topics[name]], (name, found)
    topics['lights'] = lights_node.STATE_TOPIC
    return topics


def test_the_supervisor_hears_each_power_node(ros_context):
    from rclpy.node import Node
    from rclpy.parameter import Parameter
    from std_msgs.msg import String
    from arm_station.health import supervisor as sv
    # No camera Pi to ping, and no lights.toml here: nothing is pinged.
    node = sv.Supervisor(parameter_overrides=[Parameter('camera_pi_host', value='')])
    talker = Node('power_cut_test_power_nodes')
    sent = {'arm': 'STOPPING', 'camera_pi': 'BOOTING', 'lights': 'POWERING_OFF'}
    pubs = {name: talker.create_publisher(String, topic, sv.LATCHED)
            for name, topic in published_topics().items()}
    for name, pub in pubs.items():
        pub.publish(String(data=sent[name]))
    try:
        import rclpy
        end = time.monotonic() + 10.0
        while time.monotonic() < end and node._power_states != sent:
            rclpy.spin_once(node, timeout_sec=0.05)
            rclpy.spin_once(talker, timeout_sec=0.0)
        assert node._power_states == sent
    finally:
        node._reachability.stop()
        talker.destroy_node()
        node.destroy_node()
