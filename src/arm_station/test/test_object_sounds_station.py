"""The objects' sounds in the station (D-062): the editor, the card, Options, the bridge.

The rules and the player are test_object_sounds.py's. Here: a teacher gives
an object a sound in OBJECTS AND TAGS; a scan's card says it is up and when
it closes; Options mutes them all, off until ticked; and the bridge carries
all three to the sound node, the card and the mute latched. Offscreen, and
on a private ROS domain.
"""

import re
import time

import pytest

from arm_station.missions.store import MissionStore
from arm_station.objects import model
from arm_station.objects.store import ObjectStore
from arm_station.sound import object_sounds
from test_object_sounds import a_wav


@pytest.fixture(autouse=True)
def config_home(tmp_path, monkeypatch):
    """Options' choice goes to tmp_path, never the real ~/.config."""
    home = tmp_path / 'config'
    monkeypatch.setenv('XDG_CONFIG_HOME', str(home))
    return home


@pytest.fixture
def store(tmp_path):
    return ObjectStore(tmp_path / 'data', clock=lambda: '2026-11-06T12:00:00+00:00')


# --- OBJECTS AND TAGS ----------------------------------------------------------------

@pytest.fixture
def editor(qapp, store):
    from arm_station.ui.objects_editor import ObjectsEditor
    picks = {'sound': None}
    editor = ObjectsEditor(store, reserved=(501,), pick_file=lambda parent: None,
                           save_as=lambda parent, suggested: None,
                           pick_model=lambda parent: None,
                           pick_sound=lambda parent: picks['sound'])
    editor.picks = picks
    return editor


def test_a_new_object_has_no_sound_and_nothing_to_remove(editor):
    from arm_station.ui import objects_editor as oe
    assert editor.new_object()
    assert editor.sound_label.text() == oe.NO_SOUND
    assert not editor.remove_sound.isEnabled() and not editor.sound_near_box.isEnabled()
    assert editor.sound_near_box.isChecked()          # heard before a scan, unless untold


def test_a_chosen_sound_is_saved_with_the_object_and_heard_before_a_scan(editor, store, tmp_path):
    editor.new_object()
    editor.name_edit.setText('Lost satellite')
    editor.picks['sound'] = str(a_wav(tmp_path / 'Beep Beep.wav'))
    editor.choose_sound.click()
    assert editor.sound_label.text().startswith('Beep Beep.wav, saved with SAVE')
    assert editor.remove_sound.isEnabled() and editor.sound_near_box.isEnabled()
    assert editor.save()
    obj = store.load(1)
    assert obj.sound == 'sound.wav' and obj.sound_near
    assert store.sound_file(obj).is_file()
    assert editor.sound_label.text().startswith('Its sound (WAV).')
    assert set(object_sounds.read_sounds(store.root)) == {1}


def test_only_on_its_card_when_the_box_is_unticked(editor, store, tmp_path):
    editor.new_object()
    editor.name_edit.setText('Radio')
    editor.picks['sound'] = str(a_wav(tmp_path / 'radio.wav'))
    editor.choose_sound.click()
    editor.sound_near_box.setChecked(False)
    assert editor.save()
    assert store.load(1).sound_near is False
    assert object_sounds.read_sounds(store.root)[1].near is False


def test_remove_sound_takes_it_away_on_save(editor, store, tmp_path):
    store.save(model.ScanObject(tag=1, name='Radio'), new=True,
               new_sound=a_wav(tmp_path / 'radio.wav'))
    editor.refresh(select=1)
    assert editor.remove_sound.isEnabled()
    editor.remove_sound.click()
    assert not editor.remove_sound.isEnabled()
    assert editor.save()
    assert store.load(1).sound == '' and not list(store.folder(1).glob('sound.*'))


def test_a_file_that_is_not_a_sound_is_turned_away_with_why(editor, store, tmp_path):
    from arm_station.ui import objects_editor as oe
    fake = tmp_path / 'song.mp3'
    fake.write_bytes(b'%PDF-1.4' + b'\x00' * 100)
    editor.new_object()
    editor.name_edit.setText('Radio')
    editor.picks['sound'] = str(fake)
    editor.choose_sound.click()
    assert 'does not look like a music file' in editor.problems_label.text()
    assert editor.sound_label.text() == oe.NO_SOUND
    assert editor.save() and store.load(1).sound == ''


# --- the card -------------------------------------------------------------------------

def a_scan(tag=12):
    from arm_station.cameras import tags as tv
    return tv.Scan(camera_id='sim_wrist', camera_label='Arm', tag_id=tag,
                   name='Lost satellite', distance_m=0.1)


def test_the_card_says_each_scan_and_its_closing(qapp):
    from arm_station.ui.object_card import ObjectCard
    card = ObjectCard()
    shown, closed = [], []
    card.shown.connect(shown.append)
    card.closed.connect(lambda: closed.append(True))
    card.close()                                   # never up: nothing to say
    assert closed == []
    card.show_scan(a_scan(12))
    card.show_scan(a_scan(12))                     # the same tag again: plays again
    card.show_scan(a_scan(7))
    assert shown == [12, 12, 7]
    card.close_button.click()
    assert closed == [True] and not card.isVisible()


# --- Options -----------------------------------------------------------------------------

@pytest.fixture
def view(tmp_path, qapp):
    from arm_station.ui.mission_view import MissionView
    view = MissionView(MissionStore(tmp_path / 'missions', seed_dir=tmp_path / 'no_seeds'))
    view.muted = []
    view.objects_muted_changed.connect(view.muted.append)
    return view


def test_the_mute_is_in_options_and_off_until_ticked(view, config_home):
    from arm_station.ui import mission_view as mv
    action = view.objects_mute_action
    assert action in view.options_menu.actions() and action.text() == mv.OBJECT_SOUNDS_MUTE_TEXT
    assert action.isCheckable() and not action.isChecked()
    action.trigger()
    assert action.isChecked() and view.muted == [True]
    assert object_sounds.read_muted(config_home)
    assert view.undo_label.text() == mv.OBJECT_SOUNDS_MUTED_TEXT
    action.trigger()
    assert not action.isChecked() and view.muted == [True, False]
    assert not object_sounds.read_muted(config_home)


def test_a_station_opened_muted_shows_the_tick(tmp_path, qapp, config_home):
    from arm_station.ui.mission_view import MissionView
    object_sounds.save_muted(True, config_home)
    view = MissionView(MissionStore(tmp_path / 'missions', seed_dir=tmp_path / 'no_seeds'))
    assert view.objects_mute_action.isChecked()


def test_without_the_pin_the_tick_goes_back(view, monkeypatch, config_home):
    from arm_station.ui import pin_dialog
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: False)
    view.objects_mute_action.trigger()
    assert not view.objects_mute_action.isChecked()
    assert view.muted == [] and not object_sounds.read_muted(config_home)


# --- the bridge ----------------------------------------------------------------------------

@pytest.fixture
def ros_context():
    import rclpy
    rclpy.init(domain_id=199)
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


def test_the_card_and_the_mute_are_latched_for_a_sound_node_that_starts_later(qapp, ros_context):
    from rclpy.node import Node
    from std_msgs.msg import Bool, Int32
    from arm_station.ros.bridge import StationBridge
    from arm_station.sound.node import LATCHED, OBJECT_CARD_TOPIC, OBJECTS_MUTED_TOPIC
    bridge = StationBridge(node_name='station_gui_object_sounds_test')
    bridge.start()
    bridge.publish_object_card(12)
    bridge.publish_object_card_closed()
    bridge.publish_objects_muted(True)
    cards, mutes = [], []
    late = Node('late_object_sounds_test')
    late.create_subscription(Int32, OBJECT_CARD_TOPIC, cards.append, LATCHED)
    late.create_subscription(Bool, OBJECTS_MUTED_TOPIC, mutes.append, LATCHED)
    arrived = pump(qapp, late, lambda: cards and mutes)
    late.destroy_node()
    bridge.stop()
    assert arrived
    assert [m.data for m in cards] == [-1] and [m.data for m in mutes] == [True]


def test_a_mission_change_reaches_the_sound_node_as_a_reset(qapp, ros_context):
    from rclpy.node import Node
    from std_msgs.msg import Empty
    from arm_station.ros.bridge import StationBridge
    from arm_station.sound.node import OBJECTS_RESET_TOPIC, REQUEST
    bridge = StationBridge(node_name='station_gui_object_reset_test')
    bridge.start()
    resets = []
    fake = Node('fake_object_reset_test')
    fake.create_subscription(Empty, OBJECTS_RESET_TOPIC, resets.append, REQUEST)
    end = time.monotonic() + 5.0
    while not resets and time.monotonic() < end:
        bridge.request_objects_reset()
        pump(qapp, fake, lambda: bool(resets), seconds=0.2)
    fake.destroy_node()
    bridge.stop()
    assert resets


def test_the_station_wires_the_card_the_mute_and_the_missions():
    from pathlib import Path
    import arm_station.station_app as app
    source = Path(app.__file__).read_text()
    for line in ('card.shown.connect(bridge.publish_object_card)',
                 'card.closed.connect(bridge.publish_object_card_closed)',
                 'missions.select_view.objects_muted_changed.connect(bridge.publish_objects_muted)',
                 'missions.mission_started.connect(lambda _mission: bridge.request_objects_reset())',
                 'missions.mission_closed.connect(bridge.request_objects_reset)',
                 'bridge.publish_objects_muted(object_sounds.read_muted())'):
        assert len(re.findall(r'^\s*' + re.escape(line) + r'$', source, re.M)) == 1, line
    # The mute is said once ROS is up, as the attention is.
    assert source.index('bridge.publish_objects_muted(object_sounds.read_muted())') > \
        re.search(r'^\s*bridge\.start\(\)$', source, re.M).start()
