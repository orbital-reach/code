"""
The door holding the real arm, and DOOR SENSOR OFF (D-061, amended 2026-11-30).

The real arm's cartesian_teleop holds the arm while the door is not shut and
says so on /arm_teleop/door_frozen; the MISSION LOG says THE ARM WAITS FOR
THE DOOR, then THE ARM CAN MOVE AGAIN. A grown-up can switch the door's hold
off in the mission list's Options, behind the PIN, for a broken sensor. The
choice is kept in ~/.config/arm_station/door_sensor and sent latched, so a
teleop started later (every SWITCH TO REAL ARM) still has it. As
test_contact_stop.py, whose switch this one copies.
"""
import re
import time

import pytest

from arm_station import door
from arm_station.missions.store import MissionStore
from arm_station.ui.shell import ShellController

# A domain of its own: this test sends a LATCHED set_door_stop, which on the
# station's domain would switch the door's hold off in a running teleop.
TEST_DOMAIN = 204


@pytest.fixture(autouse=True)
def config_home(tmp_path, monkeypatch):
    """Options' choice goes to tmp_path, never the real ~/.config."""
    home = tmp_path / 'config'
    monkeypatch.setenv('XDG_CONFIG_HOME', str(home))
    return home


# --- the kept choice ---------------------------------------------------------------------

def test_the_sensor_is_on_with_no_file(config_home):
    assert door.read_sensor_on(config_home) is True


def test_the_choice_is_kept(config_home):
    door.save_sensor_on(False, config_home)
    assert door.read_sensor_on(config_home) is False
    door.save_sensor_on(True, config_home)
    assert door.read_sensor_on(config_home) is True


def test_anything_but_off_is_on(config_home):
    """A damaged file must never let the real arm move with the door open."""
    path = door.settings_file(config_home)
    path.parent.mkdir(parents=True)
    for text in ('', 'of', 'OFF', 'nonsense\n', '\n'):
        path.write_text(text, encoding='utf-8')
        assert door.read_sensor_on(config_home) is True, text


def test_its_file_is_not_the_contact_stops(config_home):
    from arm_station import contact_stop
    assert door.settings_file(config_home) != contact_stop.settings_file(config_home)


# --- Options -----------------------------------------------------------------------------

@pytest.fixture
def view(tmp_path, qapp):
    from arm_station.ui.mission_view import MissionView
    view = MissionView(MissionStore(tmp_path / 'missions', seed_dir=tmp_path / 'no_seeds'))
    view.sensor_on = []
    view.door_stop_changed.connect(view.sensor_on.append)
    return view


def test_the_switch_is_in_options_and_unticked_until_a_grown_up_ticks_it(view, config_home):
    from arm_station.ui import mission_view as mv
    action = view.door_sensor_off_action
    assert action in view.options_menu.actions() and action.text() == mv.DOOR_SENSOR_OFF_TEXT
    assert action.isCheckable() and not action.isChecked()
    action.trigger()
    assert action.isChecked() and view.sensor_on == [False]
    assert door.read_sensor_on(config_home) is False
    assert view.undo_label.text() == mv.DOOR_SENSOR_OFF_DONE_TEXT
    action.trigger()
    assert not action.isChecked() and view.sensor_on == [False, True]
    assert door.read_sensor_on(config_home) is True
    assert view.undo_label.text() == mv.DOOR_SENSOR_ON_DONE_TEXT


def test_both_ways_ask_for_the_pin(view, monkeypatch, config_home):
    from arm_station.ui import pin_dialog
    asked = []
    monkeypatch.setattr(pin_dialog, 'require',
                        lambda parent, what: asked.append(what) or True)
    view.door_sensor_off_action.trigger()
    view.door_sensor_off_action.trigger()
    assert len(asked) == 2


def test_without_the_pin_the_tick_goes_back(view, monkeypatch, config_home):
    from arm_station.ui import pin_dialog
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: False)
    view.door_sensor_off_action.trigger()
    assert not view.door_sensor_off_action.isChecked()
    assert view.sensor_on == [] and door.read_sensor_on(config_home) is True


def test_a_station_opened_with_the_sensor_off_shows_the_tick(tmp_path, qapp, config_home):
    from arm_station.ui.mission_view import MissionView
    door.save_sensor_on(False, config_home)
    view = MissionView(MissionStore(tmp_path / 'missions', seed_dir=tmp_path / 'no_seeds'))
    assert view.door_sensor_off_action.isChecked()


def test_it_has_the_switch_icon(view):
    """_mark_options gives every checkable line the switch."""
    assert not view.door_sensor_off_action.icon().isNull()


# --- the bridge --------------------------------------------------------------------------

@pytest.fixture
def ros_context():
    import rclpy
    rclpy.init(domain_id=TEST_DOMAIN)
    yield
    if rclpy.ok():
        rclpy.shutdown()


def pump(qapp, node, done, seconds=5.0):
    import rclpy
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.05)
        qapp.processEvents()
        if done():
            return True
    return False


def test_the_choice_is_latched_for_a_teleop_that_starts_later(qapp, ros_context):
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, QoSProfile
    from std_msgs.msg import Bool
    from arm_station.ros.bridge import StationBridge
    bridge = StationBridge(node_name='station_gui_door_sensor_test')
    bridge.start()
    bridge.publish_door_stop(False)
    heard = []
    # Teleop's own QoS: depth 1, transient-local.
    late = Node('late_teleop_door_sensor_test')
    late.create_subscription(
        Bool, door.SET_TOPIC, heard.append,
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    arrived = pump(qapp, late, lambda: heard)
    late.destroy_node()
    bridge.stop()
    assert arrived
    assert [m.data for m in heard] == [False]


def test_the_bridge_hears_teleops_latched_door_frozen(qapp, ros_context):
    """Said before the GUI started, as a running real arm's teleop has."""
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, QoSProfile
    from std_msgs.msg import Bool
    from arm_station.ros.bridge import StationBridge
    teleop = Node('teleop_door_frozen_test')
    pub = teleop.create_publisher(
        Bool, door.FROZEN_TOPIC,
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    pub.publish(Bool(data=True))
    bridge = StationBridge(node_name='station_gui_door_frozen_test')
    heard = []
    bridge.door_frozen_changed.connect(heard.append)
    bridge.start()
    arrived = pump(qapp, teleop, lambda: heard)
    bridge.stop()
    teleop.destroy_node()
    assert arrived
    assert heard == [True]


def test_the_station_wires_the_switch_and_the_log():
    from pathlib import Path
    import arm_station.station_app as app
    source = Path(app.__file__).read_text()
    for line in ('missions.select_view.door_stop_changed.connect(bridge.publish_door_stop)',
                 'bridge.publish_door_stop(door.read_sensor_on())',
                 'bridge.door_frozen_changed.connect(shell.note_door_frozen)'):
        assert len(re.findall(r'^\s*' + re.escape(line) + r'$', source, re.M)) == 1, line
    # Said once ROS is up, as the contact stop is.
    assert source.index('bridge.publish_door_stop(door.read_sensor_on())') > \
        re.search(r'^\s*bridge\.start\(\)$', source, re.M).start()


def test_the_topics_are_teleops():
    """The names teleop subscribes and publishes, not a second spelling."""
    from pathlib import Path
    teleop = (Path(__file__).resolve().parents[2]
              / 'arm_teleop' / 'arm_teleop' / 'cartesian_teleop.py').read_text()
    for name in (door.SET_TOPIC, door.STOP_TOPIC, door.FROZEN_TOPIC, door.STATE_TOPIC):
        assert f"'{name}'" in teleop, name


# --- the MISSION LOG ---------------------------------------------------------------------

def titles(strip):
    rows = [strip.history.item(i).text() for i in range(strip.history.count())]
    return [row.split('   ', 1)[1] for row in reversed(rows)]


@pytest.fixture
def shell(qapp):
    return ShellController()


def test_held_and_let_go_are_logged_once_each_change(shell):
    shell.note_door_frozen(True)
    shell.note_door_frozen(True)             # a latched repeat
    shell.note_door_frozen(False)
    shell.note_door_frozen(False)
    shell.note_door_frozen(True)
    assert titles(shell.ops_view.log_panel) == [
        'THE ARM WAITS FOR THE DOOR', 'THE ARM CAN MOVE AGAIN',
        'THE ARM WAITS FOR THE DOOR']


def test_a_teleop_that_never_held_says_nothing(shell):
    """The screen arm's teleop says False at its start: no line."""
    shell.note_door_frozen(False)
    assert titles(shell.ops_view.log_panel) == []
