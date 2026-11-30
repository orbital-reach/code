"""The rest pose and home in the station (D-035, D-044): the store, arm_power's park, ARM POSES.

Teleop's side - the check, the save, the answers - is arm_teleop's
test_set_park.py and test_set_home.py. Here: that the station and arm_power
agree with it on the file and its words, that the ARM POSES menu is drawn
from what the arm reports, and that each SET asks for the PIN and a yes
before it asks teleop.
"""

from pathlib import Path
import re
import time

import pytest
import yaml

from arm_station.power import rest_pose
from arm_station.power.arm_power import park_pose, read_park_pose
from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.ui.views import (HOME_GO_TEXT, HOME_RESULTS, HOME_SET_TEXT, OpsView,
                                  POSES_REAL_ONLY_TEXT, POSES_TEXT, REST_GO_TEXT,
                                  REST_RESULTS, REST_SET_TEXT, REST_TOOL_WORDS)

SRC = Path(__file__).resolve().parents[2]
REPO = SRC.parent
TELEOP = SRC / 'arm_teleop' / 'arm_teleop' / 'cartesian_teleop.py'
ARM_CONFIG = SRC / 'arm_hardware' / 'config' / 'mycobot_teleop.yaml'
TELEOP_CONTRACT = SRC / 'arm_teleop' / 'config' / 'joy_contract.yaml'


def store_with(path, key, pose):
    """A store as teleop's save_park_pose writes it (test_set_park.py holds that)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(
        {'cartesian_teleop': {'ros__parameters': {key: pose}}}))
    return path


# --- the file ---------------------------------------------------------------------

def test_the_store_is_under_the_stations_config(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    assert rest_pose.rest_poses_file() == tmp_path / 'arm_station' / 'rest_poses.yaml'


def test_arm_stack_hands_teleop_the_same_file():
    text = (REPO / 'scripts' / 'arm_stack.sh').read_text(encoding='utf-8')
    assert ('park_store:="${XDG_CONFIG_HOME:-$HOME/.config}/arm_station/'
            + rest_pose.FILE_NAME + '"') in text


def test_both_stacks_get_the_store_and_only_the_real_arms_writes_it():
    """A pose set on the screen arm must not become the real one's (D-035).
    Since 2026-11-02 the screen arm reads the real arm's poses, so its GO
    HOME and GO TO REST POSE go where the real arm's would."""
    text = (REPO / 'scripts' / 'arm_stack.sh').read_text(encoding='utf-8')
    mock, mycobot = text.index('    mock)'), text.index('    mycobot)')
    stores = [m.start() for m in re.finditer(r'park_store:=', text)]
    assert len(stores) == 2, stores
    assert mock < stores[0] < mycobot < stores[1]
    assert 'real_arm_poses:=true' in text[mock:mycobot]
    launch = (SRC / 'arm_bringup' / 'launch' / 'robot.launch.xml').read_text(encoding='utf-8')
    assert ('<param name="park_store_read_only" '
            'value="$(if $(var real_arm) false true)"/>') in launch


def test_the_launch_file_passes_it_on_and_defaults_to_none():
    text = (SRC / 'arm_bringup' / 'launch' / 'robot.launch.xml').read_text(encoding='utf-8')
    assert '<arg name="park_store" default="none"' in text
    assert '<param name="park_store" type="str" value="$(var park_store)"/>' in text


# --- arm_power's park -----------------------------------------------------------------

def test_with_no_store_arm_power_parks_by_the_arms_own_config(tmp_path):
    shipped = read_park_pose(ARM_CONFIG, 'lidar')
    assert park_pose(ARM_CONFIG, 'lidar', tmp_path / 'none.yaml') == shipped


def test_a_saved_pose_wins_for_its_own_tool_only(tmp_path):
    store = store_with(tmp_path / 'rest_poses.yaml', 'park_positions_lidar', [0.1] * 6)
    assert park_pose(ARM_CONFIG, 'lidar', store) == [0.1] * 6
    assert park_pose(ARM_CONFIG, 'flexible_gripper', store) == read_park_pose(
        ARM_CONFIG, 'flexible_gripper')


def test_a_bad_saved_pose_falls_back_to_the_config(tmp_path):
    store = store_with(tmp_path / 'rest_poses.yaml', 'park_positions_lidar', [0.1] * 5)
    assert park_pose(ARM_CONFIG, 'lidar', store) == read_park_pose(ARM_CONFIG, 'lidar')


def test_arm_power_follows_a_set_and_ignores_every_other_answer(tmp_path):
    from arm_station.power.arm_power import ArmPower
    from std_msgs.msg import String

    class Link:
        park = [0.0] * 6

    class Node:
        _teleop_config = ARM_CONFIG
        _tool = 'lidar'
        _rest_store = store_with(tmp_path / 'rest_poses.yaml', 'park_positions_lidar',
                                 [0.2] * 6)
        _link = Link()

        def get_logger(self):
            class Quiet:
                def info(self, *_):
                    pass
            return Quiet()

    node = Node()
    ArmPower._on_park_result(node, String(data='OUTSIDE_LIMITS'))
    assert node._link.park == [0.0] * 6
    ArmPower._on_park_result(node, String(data='SET'))
    assert node._link.park == [0.2] * 6


# --- ARM POSES (D-044) -------------------------------------------------------------

@pytest.fixture
def ops(qapp):
    view = OpsView()
    view.set_tool('lidar')
    view.asked = []
    view.rest_set_requested.connect(lambda: view.asked.append('set'))
    view.rest_go_requested.connect(lambda: view.asked.append('go'))
    view.home_set_requested.connect(lambda: view.asked.append('set home'))
    view.home_go_requested.connect(lambda: view.asked.append('go home'))
    view.told = []
    view.tell = lambda title, text: view.told.append(text)
    return view


def with_controls(ops):
    """Controls that can send, and a mode said: the GOs are in the menu.

    Without them the GOs are hidden, and a hidden QAction says isEnabled()
    False whatever it was set to (Qt 5.15).
    """
    contract = JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding='utf-8')))
    ops.control_panel.set_scheme(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    ops.control_panel.set_mode('HEAD')
    return ops


def test_no_arm_poses_until_the_real_arm_is_connected(ops):
    assert ops.poses_button.isHidden()


def test_connected_offers_them_and_go_to_rest_once_there_is_a_pose(ops):
    with_controls(ops)
    ops.set_arm_connected(True)
    assert not ops.poses_button.isHidden()
    assert not ops.rest_go_action.isEnabled()
    assert all(action.isEnabled() for action in
               (ops.home_set_action, ops.rest_set_action))
    ops.set_rest_pose_known(True)
    assert ops.rest_go_action.isEnabled()
    # Off the real arm the SETs are greyed, and the GOs still work there.
    ops.set_arm_connected(False)
    assert not any(action.isEnabled() for action in
                   (ops.home_set_action, ops.rest_set_action))
    assert ops.rest_go_action.isEnabled() and ops.home_go_action.isEnabled()


def test_they_are_one_menu_in_the_arm_view_goes_first(ops):
    assert ops.poses_button.text().startswith(POSES_TEXT)
    assert ops.arm_panel.isAncestorOf(ops.poses_button)
    assert ops.poses_button.menu() is ops.poses_menu
    items = [action.text() for action in ops.poses_menu.actions()]
    # GO HOME was a button of its own 2026-10-22 to 2026-10-29. The line
    # over the SETs says why they are greyed, when they are (2026-11-02).
    assert items == [HOME_GO_TEXT, REST_GO_TEXT, '', POSES_REAL_ONLY_TEXT,
                     HOME_SET_TEXT, REST_SET_TEXT]


def test_set_asks_for_a_yes_naming_the_tool_then_asks_teleop(ops):
    named = []
    ops.confirm_rest = lambda name: named.append(name) or True
    ops.set_arm_connected(True)
    ops.rest_set_action.trigger()
    assert named == ['the lidar'] and ops.asked == ['set']


def test_set_without_a_yes_asks_nothing(ops):
    ops.confirm_rest = lambda name: False
    ops.set_arm_connected(True)
    ops.rest_set_action.trigger()
    assert ops.asked == []


def test_go_only_asks(ops):
    ops.set_arm_connected(True)
    ops.set_rest_pose_known(True)
    ops.rest_go_action.trigger()
    assert ops.asked == ['go']


def click_in_the_menu(qapp, ops, action):
    """Click an item of the open ARM POSES menu, as a person would.

    Not action.trigger(), which fires a greyed-out item too (Qt 5.15). A
    hidden item has no place in the menu, so a click "on" it would land on
    whatever is at the menu's corner, maybe a SET and its real dialog.
    """
    from PyQt5.QtCore import QPoint, Qt
    from PyQt5.QtTest import QTest
    assert action.isVisible(), action.text()
    ops.poses_menu.popup(QPoint(0, 0))
    qapp.processEvents()
    QTest.mouseClick(ops.poses_menu, Qt.LeftButton,
                     pos=ops.poses_menu.actionGeometry(action).center())
    qapp.processEvents()
    ops.poses_menu.hide()


def test_go_to_rest_with_no_pose_cannot_be_clicked(qapp, ops):
    with_controls(ops)
    ops.set_arm_connected(True)
    click_in_the_menu(qapp, ops, ops.rest_go_action)
    assert ops.asked == []
    # The same click on a live item does go through.
    ops.confirm_home = lambda name: True
    click_in_the_menu(qapp, ops, ops.home_set_action)
    assert ops.asked == ['set home']


def test_set_home_asks_for_a_yes_naming_the_tool_then_asks_teleop(ops):
    named = []
    ops.confirm_home = lambda name: named.append(name) or True
    ops.confirm_rest = lambda name: pytest.fail('the rest pose was asked about')
    ops.set_arm_connected(True)
    ops.home_set_action.trigger()
    assert named == ['the lidar'] and ops.asked == ['set home']


def test_set_home_without_a_yes_asks_nothing(ops):
    ops.confirm_home = lambda name: False
    ops.set_arm_connected(True)
    ops.home_set_action.trigger()
    assert ops.asked == []


def test_every_answer_teleop_can_give_has_words():
    codes = set(re.findall(r"^PARK_[A-Z_]+ = '([A-Z_]+)'", TELEOP.read_text(encoding='utf-8'),
                           re.M))
    assert codes and codes == set(REST_RESULTS)


def test_every_answer_teleop_can_give_set_home_has_words():
    codes = set(re.findall(r"^HOME_[A-Z_]+ = '([A-Z_]+)'", TELEOP.read_text(encoding='utf-8'),
                           re.M))
    assert codes and codes == set(HOME_RESULTS)


def test_the_answer_is_told_with_the_tool_named(ops):
    ops.show_rest_result('SET')
    assert ops.told == [REST_RESULTS['SET'].format(name='the lidar')]
    assert 'the lidar' in ops.told[0]


def test_the_home_answer_is_told_with_the_tool_named(ops):
    ops.show_home_result('SET')
    assert ops.told == [HOME_RESULTS['SET'].format(name='the lidar')]
    assert 'the lidar' in ops.told[0]
    ops.show_home_result('SOMETHING_NEW')
    assert 'SOMETHING_NEW' in ops.told[1]


def test_an_answer_this_station_does_not_know_is_still_told(ops):
    ops.show_rest_result('SOMETHING_NEW')
    assert 'SOMETHING_NEW' in ops.told[0]


def test_every_tool_has_words():
    from arm_station.power.tool import TOOLS
    assert set(TOOLS) == set(REST_TOOL_WORDS)


# --- the bridge carries it ------------------------------------------------------------

@pytest.fixture
def ros_context():
    import rclpy
    rclpy.init(domain_id=189)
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


def test_set_reaches_teleop_and_its_pose_and_answer_come_back(qapp, ros_context):
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, QoSProfile
    from sensor_msgs.msg import JointState
    from std_msgs.msg import Empty, String
    from arm_station.ros.bridge import StationBridge

    known, answers, asked = [], [], []
    bridge = StationBridge(node_name='station_gui_rest_test')
    bridge.rest_pose_known.connect(known.append)
    bridge.rest_result.connect(answers.append)
    bridge.start()
    teleop = Node('fake_teleop_rest_test')
    teleop.create_subscription(Empty, '/arm_teleop/set_park', asked.append, 10)
    pose_pub = teleop.create_publisher(
        JointState, '/arm_teleop/park',
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    result_pub = teleop.create_publisher(String, '/arm_teleop/park_result', 10)

    def send():
        bridge.request_set_rest()
        pose_pub.publish(JointState(name=['joint1'], position=[0.1]))
        result_pub.publish(String(data='SET'))
    arrived = pump(qapp, teleop, lambda: asked and known and answers, send=send)
    teleop.destroy_node()
    bridge.stop()
    assert arrived, (asked, known, answers)
    assert known[0] is True and answers[0] == 'SET'


def test_set_home_reaches_teleop_and_its_answer_comes_back(qapp, ros_context):
    from rclpy.node import Node
    from std_msgs.msg import Empty, String
    from arm_station.ros.bridge import StationBridge

    answers, asked = [], []
    bridge = StationBridge(node_name='station_gui_home_test')
    bridge.home_result.connect(answers.append)
    bridge.start()
    teleop = Node('fake_teleop_home_test')
    teleop.create_subscription(Empty, '/arm_teleop/set_home', asked.append, 10)
    result_pub = teleop.create_publisher(String, '/arm_teleop/home_result', 10)

    def send():
        bridge.request_set_home()
        result_pub.publish(String(data='OUTSIDE_WALLS'))
    arrived = pump(qapp, teleop, lambda: asked and answers, send=send)
    teleop.destroy_node()
    bridge.stop()
    assert arrived, (asked, answers)
    assert answers[0] == 'OUTSIDE_WALLS'
