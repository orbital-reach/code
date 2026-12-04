"""The real lidar's silence and SCAN THE ROOM's answers, in the MISSION LOG (docs/lidar.md s22).

On 2026-12-04 the lidar's cord came out ten seconds into a scan and the 3D
view just stopped; then every press of SCAN THE ROOM was refused, in
teleop's log alone, and the button seemed dead. lidar_remote now says
whether scans arrive, teleop says what each press came to, and the station
logs both. Offscreen.
"""

import ast
from pathlib import Path
import time

import pytest

from arm_station import lidar_state
from arm_station.ui.shell import ShellController

SRC = Path(__file__).resolve().parents[2]
REMOTE = SRC / 'arm_lidar' / 'arm_lidar' / 'lidar_remote.py'
TELEOP = SRC / 'arm_teleop' / 'arm_teleop' / 'cartesian_teleop.py'


def constants(path):
    """Return the module-level string and number constants in a source file."""
    found = {}
    for node in ast.parse(path.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found[target.id] = node.value.value
    return found


def test_the_gui_names_lidar_remotes_topic_and_words():
    """arm_station imports nothing from arm_lidar: read its source, not an installed copy."""
    remote = constants(REMOTE)
    assert lidar_state.STATE_TOPIC == remote['STATE_TOPIC']
    assert lidar_state.ONLINE == remote['ONLINE']
    assert lidar_state.OFFLINE == remote['OFFLINE']


def test_the_gui_names_teleops_scan_result_topic_and_words():
    teleop = constants(TELEOP)
    assert lidar_state.SCAN_STARTED == teleop['SCAN_STARTED']
    assert lidar_state.SCAN_STOPPED == teleop['SCAN_STOPPED']
    assert lidar_state.SCAN_NO_LIDAR == teleop['SCAN_NO_LIDAR']
    text = TELEOP.read_text(encoding='utf-8')
    assert text.count(f"'{lidar_state.SCAN_RESULT_TOPIC}'") == 1


def test_station_app_joins_both_to_the_log():
    """The statements, not the comment above them that names them."""
    import re
    app = (SRC / 'arm_station' / 'arm_station' / 'station_app.py').read_text(encoding='utf-8')
    for line in (r'bridge\.scan_result\.connect\(shell\.note_scan_result\)',
                 r'bridge\.lidar_state_changed\.connect\(shell\.note_lidar\)'):
        assert len(re.findall(r'^\s*' + line + r'$', app, re.M)) == 1, line


def titles(strip):
    rows = [strip.history.item(i).text() for i in range(strip.history.count())]
    return [row.split('   ', 1)[1] for row in reversed(rows)]


@pytest.fixture
def shell(qapp):
    return ShellController()


def test_the_lidar_coming_and_going_is_logged_once_each_change(shell):
    shell.note_lidar(lidar_state.ONLINE)
    shell.note_lidar(lidar_state.ONLINE)        # a latched repeat
    shell.note_lidar(lidar_state.OFFLINE)
    shell.note_lidar(lidar_state.ONLINE)
    assert titles(shell.ops_view.log_panel) == [
        'LIDAR CONNECTED', 'NO CONTACT WITH THE LIDAR', 'LIDAR CONNECTED']


def test_a_lidar_word_it_does_not_know_logs_nothing(shell):
    shell.note_lidar('SPINNING')
    assert titles(shell.ops_view.log_panel) == []


def test_a_scan_that_starts_logs_nothing(shell):
    shell.note_scan_result(lidar_state.SCAN_STARTED)
    assert titles(shell.ops_view.log_panel) == []


@pytest.mark.parametrize('word', ['NO_POSITION', 'OUT_OF_REACH', 'OUTSIDE_WALLS',
                                  'INTO_ITSELF', 'NO_WAY', 'SOMETHING_NEW'])
def test_every_scan_that_did_not_start_says_so(shell, word):
    shell.note_scan_result(word)
    assert titles(shell.ops_view.log_panel) == ['THE SCAN DID NOT START']


def test_each_refused_press_is_a_line_of_its_own(shell):
    """21 presses were refused on 2026-12-04: each is something that happened."""
    shell.note_scan_result('INTO_ITSELF')
    shell.note_scan_result('INTO_ITSELF')
    assert titles(shell.ops_view.log_panel) == ['THE SCAN DID NOT START'] * 2


def test_a_scan_stopped_partway_says_so(shell):
    shell.note_scan_result(lidar_state.SCAN_STOPPED)
    assert titles(shell.ops_view.log_panel) == ['THE SCAN STOPPED PARTWAY']


def test_no_lidar_logs_nothing(shell):
    """SCAN THE ROOM shows only with the lidar on; the log's words are about moving the arm."""
    shell.note_scan_result(lidar_state.SCAN_NO_LIDAR)
    assert titles(shell.ops_view.log_panel) == []


@pytest.fixture
def ros_context():
    import rclpy
    rclpy.init(domain_id=188)
    yield
    if rclpy.ok():
        rclpy.shutdown()


def pump(qapp, node, done, send, seconds=5.0):
    import rclpy
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        send()
        rclpy.spin_once(node, timeout_sec=0.05)
        qapp.processEvents()
        if done():
            return True
    return False


def test_the_bridge_hands_on_teleops_answer_and_the_lidars_state(qapp, ros_context):
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, QoSProfile
    from std_msgs.msg import String
    from arm_station.ros.bridge import StationBridge

    answers, states = [], []
    bridge = StationBridge(node_name='station_gui_lidar_state_test')
    bridge.scan_result.connect(answers.append)
    bridge.lidar_state_changed.connect(states.append)
    bridge.start()
    others = Node('fake_teleop_and_lidar_remote')
    result_pub = others.create_publisher(String, lidar_state.SCAN_RESULT_TOPIC, 10)
    state_pub = others.create_publisher(
        String, lidar_state.STATE_TOPIC,
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    state_pub.publish(String(data=lidar_state.OFFLINE))

    def send():
        result_pub.publish(String(data='INTO_ITSELF'))
    arrived = pump(qapp, others, lambda: answers and states, send=send)
    others.destroy_node()
    bridge.stop()
    assert arrived, (answers, states)
    assert answers[0] == 'INTO_ITSELF'
    assert states == [lidar_state.OFFLINE]
