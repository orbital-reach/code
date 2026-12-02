"""A slot connected after bridge.start() still hears the arm's latched state.

On 2026-11-20 the station opened with arm_power saying ON_SCREEN, and the
ARM VIEW had neither SWITCH TO REAL ARM nor TOOL: the two drawn by slots
station_app connects after bridge.start(), when a latched message may
already have been emitted to nobody (station-gui-testing.md s4,
2026-10-31). connect_latched hands a late slot the value already heard.
"""
from pathlib import Path
import re
import time

import pytest
import rclpy
from rclpy.node import Node
from std_msgs.msg import Bool, String

from arm_station.ros.bridge import KEPT_SIGNALS, LATCHED, StationBridge

PACKAGE = Path(__file__).resolve().parents[1] / 'arm_station'


@pytest.fixture
def ros_context():
    rclpy.init()
    yield
    if rclpy.ok():
        rclpy.shutdown()


def test_a_slot_connected_late_is_handed_the_value_heard(qapp):
    bridge = StationBridge(node_name='never_started')
    bridge._keep('arm_power_changed', 'ON_SCREEN')
    plain, late = [], []
    bridge.arm_power_changed.connect(plain.append)
    bridge.connect_latched('arm_power_changed', late.append)
    assert plain == []          # the hazard: an emit before connect is gone
    assert late == ['ON_SCREEN']


def test_and_then_hears_what_comes_after(qapp):
    bridge = StationBridge(node_name='never_started')
    bridge._keep('tool_changed', 'gripper')
    late = []
    bridge.connect_latched('tool_changed', late.append)
    bridge._keep('tool_changed', 'magnet')
    assert late == ['gripper', 'magnet']


def test_with_nothing_heard_nothing_is_handed(qapp):
    bridge = StationBridge(node_name='never_started')
    late = []
    bridge.connect_latched('rest_pose_known', late.append)
    assert late == []


def test_only_kept_signals_can_be_connected_so(qapp):
    """An event, such as a rest_result, must never be handed over twice."""
    bridge = StationBridge(node_name='never_started')
    with pytest.raises(ValueError):
        bridge.connect_latched('rest_result', print)


def test_a_real_latched_message_reaches_a_slot_connected_after_it(qapp, ros_context):
    """The 2026-11-20 order: arm_power publishes, the GUI starts, slots come after."""
    publisher_node = Node('arm_power_stand_in_test')
    publisher = publisher_node.create_publisher(String, '/station/arm/power', LATCHED)
    publisher.publish(String(data='ON_SCREEN'))
    bridge = StationBridge(node_name='station_gui_latched_test')
    heard = []
    try:
        bridge.start()
        deadline = time.time() + 10.0
        while (time.time() < deadline
               and 'arm_power_changed' not in bridge._latest):
            rclpy.spin_once(publisher_node, timeout_sec=0.05)
            qapp.processEvents()
        assert bridge._latest.get('arm_power_changed') == 'ON_SCREEN', \
            'the latched message never arrived'
        bridge.connect_latched('arm_power_changed', heard.append)
        qapp.processEvents()
    finally:
        bridge.stop()
        publisher_node.destroy_node()
    assert heard and set(heard) == {'ON_SCREEN'}, heard


def test_every_kept_signal_is_kept_where_it_is_emitted():
    text = (PACKAGE / 'ros' / 'bridge.py').read_text(encoding='utf-8')
    for name in KEPT_SIGNALS:
        assert f"self._keep('{name}'," in text, name
        assert f'self.{name}.emit(' not in text, name


def test_no_kept_signal_is_plainly_connected_after_start():
    text = (PACKAGE / 'station_app.py').read_text(encoding='utf-8')
    # The call, not the comments that name it.
    calls = [m.start() for m in re.finditer(r'^\s*bridge\.start\(\)$', text, re.M)]
    assert len(calls) == 1, calls
    after = text[calls[0]:]
    plain = re.findall(r'bridge\.(\w+)\.connect\(', after)
    assert not set(plain) & set(KEPT_SIGNALS), plain
    assert re.search(r"bridge\.connect_latched\(\s*'arm_power_changed'", after)


def test_arm_powers_tool_open_reaches_the_dropdowns_slot(qapp, ros_context):
    """/station/arm/tool_open (2026-12-02): the dropdown greys from it."""
    publisher_node = Node('arm_power_tool_open_test')
    publisher = publisher_node.create_publisher(Bool, '/station/arm/tool_open', LATCHED)
    publisher.publish(Bool(data=False))
    bridge = StationBridge(node_name='station_gui_tool_open_test')
    heard = []
    try:
        bridge.start()
        deadline = time.time() + 10.0
        while (time.time() < deadline
               and 'tool_open_changed' not in bridge._latest):
            rclpy.spin_once(publisher_node, timeout_sec=0.05)
            qapp.processEvents()
        bridge.connect_latched('tool_open_changed', heard.append)
        qapp.processEvents()
    finally:
        bridge.stop()
        publisher_node.destroy_node()
    assert heard == [False], heard


def test_the_tool_dropdown_greys_from_tool_open_not_from_the_power_state():
    """
    STARTING greyed it through the start-up check's boot (2026-12-02).

    arm_power says when it takes a tool; the power state cannot, since the
    check's STARTING and TURN ARM ON's look the same.
    """
    text = (PACKAGE / 'station_app.py').read_text(encoding='utf-8')
    assert re.search(r"connect_latched\(\s*'tool_open_changed',\s*"
                     r"lambda taken: shell\.ops_view\.set_tool_busy\(not taken\)\)", text)
    assert len(re.findall(r'set_tool_busy\(', text)) == 1
