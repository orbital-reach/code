"""
The arm's stop on a hard hit, switched in Options (D-066, amended 2026-11-11).

On a HARD contact cartesian_teleop holds the arm and latches the stop. A
grown-up can switch that off in the mission list's Options, behind the PIN,
in case the detector stops the arm when nothing was hit; the hit is still
shown in red, with words that do not say the arm stopped. The choice is kept
in ~/.config/arm_station/contact_stop and sent latched, so a teleop started
later (every SWITCH TO REAL ARM) still has it.
"""
import re
import time

import pytest

from arm_station import contact_stop
from arm_station.health import codes
from arm_station.health.assessment import assess
from arm_station.missions.store import MissionStore
from test_assessment import code_for, healthy, level_for

# A domain of its own: this test sends a LATCHED set_contact_stop, which on
# the station's domain would switch the stop off in a teleop that is running.
TEST_DOMAIN = 203


@pytest.fixture(autouse=True)
def config_home(tmp_path, monkeypatch):
    """Options' choice goes to tmp_path, never the real ~/.config."""
    home = tmp_path / 'config'
    monkeypatch.setenv('XDG_CONFIG_HOME', str(home))
    return home


# --- the kept choice ---------------------------------------------------------------------

def test_the_stop_is_on_with_no_file(config_home):
    assert contact_stop.read_stop_on(config_home) is True


def test_the_choice_is_kept(config_home):
    contact_stop.save_stop_on(False, config_home)
    assert contact_stop.read_stop_on(config_home) is False
    contact_stop.save_stop_on(True, config_home)
    assert contact_stop.read_stop_on(config_home) is True


def test_anything_but_off_is_on(config_home):
    """A damaged file must never leave the arm without its stop."""
    path = contact_stop.settings_file(config_home)
    path.parent.mkdir(parents=True)
    for text in ('', 'of', 'OFF', 'nonsense\n', '\n'):
        path.write_text(text, encoding='utf-8')
        assert contact_stop.read_stop_on(config_home) is True, text


# --- Options -----------------------------------------------------------------------------

@pytest.fixture
def view(tmp_path, qapp):
    from arm_station.ui.mission_view import MissionView
    view = MissionView(MissionStore(tmp_path / 'missions', seed_dir=tmp_path / 'no_seeds'))
    view.stop_on = []
    view.contact_stop_changed.connect(view.stop_on.append)
    return view


def test_the_switch_is_in_options_and_unticked_until_a_grown_up_ticks_it(view, config_home):
    from arm_station.ui import mission_view as mv
    action = view.contact_stop_off_action
    assert action in view.options_menu.actions() and action.text() == mv.CONTACT_STOP_OFF_TEXT
    assert action.isCheckable() and not action.isChecked()
    action.trigger()
    assert action.isChecked() and view.stop_on == [False]
    assert contact_stop.read_stop_on(config_home) is False
    assert view.undo_label.text() == mv.CONTACT_STOP_OFF_DONE_TEXT
    action.trigger()
    assert not action.isChecked() and view.stop_on == [False, True]
    assert contact_stop.read_stop_on(config_home) is True
    assert view.undo_label.text() == mv.CONTACT_STOP_ON_DONE_TEXT


def test_both_ways_ask_for_the_pin(view, monkeypatch, config_home):
    from arm_station.ui import pin_dialog
    asked = []
    monkeypatch.setattr(pin_dialog, 'require',
                        lambda parent, what: asked.append(what) or True)
    view.contact_stop_off_action.trigger()
    view.contact_stop_off_action.trigger()
    assert len(asked) == 2


def test_without_the_pin_the_tick_goes_back(view, monkeypatch, config_home):
    from arm_station.ui import pin_dialog
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: False)
    view.contact_stop_off_action.trigger()
    assert not view.contact_stop_off_action.isChecked()
    assert view.stop_on == [] and contact_stop.read_stop_on(config_home) is True


def test_a_station_opened_with_the_stop_off_shows_the_tick(tmp_path, qapp, config_home):
    from arm_station.ui.mission_view import MissionView
    contact_stop.save_stop_on(False, config_home)
    view = MissionView(MissionStore(tmp_path / 'missions', seed_dir=tmp_path / 'no_seeds'))
    assert view.contact_stop_off_action.isChecked()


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
    bridge = StationBridge(node_name='station_gui_contact_stop_test')
    bridge.start()
    bridge.publish_contact_stop(False)
    heard = []
    # Teleop's own QoS: depth 1, transient-local.
    late = Node('late_teleop_contact_stop_test')
    late.create_subscription(
        Bool, contact_stop.SET_TOPIC, heard.append,
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    arrived = pump(qapp, late, lambda: heard)
    late.destroy_node()
    bridge.stop()
    assert arrived
    assert [m.data for m in heard] == [False]


def test_the_station_wires_the_switch():
    from pathlib import Path
    import arm_station.station_app as app
    source = Path(app.__file__).read_text()
    for line in ('missions.select_view.contact_stop_changed.connect(bridge.publish_contact_stop)',
                 'bridge.publish_contact_stop(contact_stop.read_stop_on())'):
        assert len(re.findall(r'^\s*' + re.escape(line) + r'$', source, re.M)) == 1, line
    # Said once ROS is up, as the mute is.
    assert source.index('bridge.publish_contact_stop(contact_stop.read_stop_on())') > \
        re.search(r'^\s*bridge\.start\(\)$', source, re.M).start()


def test_the_topics_are_teleops():
    """The names teleop subscribes and publishes, not a second spelling."""
    from pathlib import Path
    teleop = (Path(__file__).resolve().parents[2]
              / 'arm_teleop' / 'arm_teleop' / 'cartesian_teleop.py').read_text()
    assert f"'{contact_stop.SET_TOPIC}'" in teleop
    assert f"'{contact_stop.STATE_TOPIC}'" in teleop
    supervisor = (Path(__file__).resolve().parents[1]
                  / 'arm_station' / 'health' / 'supervisor.py').read_text()
    assert f"'{contact_stop.STATE_TOPIC}'" in supervisor


# --- the station's words -----------------------------------------------------------------

def test_with_the_stop_off_a_hard_hit_is_red_and_does_not_say_it_stopped():
    findings = assess(healthy(contact='HARD', contact_stop=False))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_PUSHING_HARD
    assert level_for(findings, codes.SUBSYSTEM_ARM) == codes.ERROR
    title = codes.load_catalog()[codes.ARM_PUSHING_HARD]['title']
    assert 'STOP' not in title


def test_with_the_stop_on_a_hard_hit_says_it_stopped():
    findings = assess(healthy(contact='HARD', halted=True))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_HIT_HARD


def test_parking_hides_it_either_way():
    findings = assess(healthy(contact='HARD', contact_stop=False, parking=True))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_READY
