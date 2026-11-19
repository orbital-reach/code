"""
Options' "Mute the background music" (D-033, amended 2026-11-18).

The user: "like we have a toggle in the gui that lets us mute just object
sounds, can we also have a toggle that mutes just background music?"

Here: the kept tick and its file, the sound node holding every song at no
level while it is ticked (and nothing else), the tick in Options beside the
objects' one, and the bridge carrying it latched to a sound node that starts
later. Nothing makes a sound: the node is handed test_sound's fakes and runs
on a ROS domain of its own.
"""

from pathlib import Path
import re
import time

import pytest
import rclpy
from std_msgs.msg import Bool, Float32, String

from arm_station.missions.store import MissionStore
from arm_station.sound import library, object_sounds
from arm_station.sound.node import DUCK_VOLUME, MUSIC_VOLUME
from test_object_sounds import FakeObjects
from test_sound import FakeMusic, FakeVoice, song

# A domain no station or other test uses.
TEST_DOMAIN = 208


@pytest.fixture(autouse=True)
def config_home(tmp_path, monkeypatch):
    """Keep the tick in tmp_path, never the real ~/.config."""
    home = tmp_path / 'config'
    monkeypatch.setenv('XDG_CONFIG_HOME', str(home))
    return home


# --- the kept tick ----------------------------------------------------------------------

def test_no_file_is_music_on(config_home):
    assert library.read_music_muted(config_home) is False


def test_the_tick_is_kept_by_rename_and_read_back(config_home):
    path = library.save_music_muted(True, config_home)
    assert path == config_home / 'arm_station' / 'music_mute'
    assert path.read_text(encoding='utf-8') == 'muted\n'
    assert library.read_music_muted(config_home) is True
    assert not path.with_name('music_mute.tmp').exists()
    library.save_music_muted(False, config_home)
    assert path.read_text(encoding='utf-8') == 'on\n'
    assert library.read_music_muted(config_home) is False


@pytest.mark.parametrize('text', ['', 'yes\n', 'MUTED\n', 'on muted\n'])
def test_a_file_that_makes_no_sense_is_music_on(config_home, text):
    path = library.mute_file(config_home)
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding='utf-8')
    assert library.read_music_muted(config_home) is False


def test_it_is_not_the_objects_file(config_home):
    """Two switches, two files: muting one leaves the other as it was."""
    library.save_music_muted(True, config_home)
    assert object_sounds.read_muted(config_home) is False
    object_sounds.save_muted(True, config_home)
    library.save_music_muted(False, config_home)
    assert object_sounds.read_muted(config_home) is True
    assert library.mute_file(config_home) != object_sounds.settings_file(config_home)


# --- the node ---------------------------------------------------------------------------

@pytest.fixture
def ros():
    rclpy.init(domain_id=TEST_DOMAIN)
    yield
    if rclpy.ok():
        rclpy.shutdown()


@pytest.fixture
def made(ros, tmp_path):
    """Build SoundNodes on fakes, and take them down after."""
    from arm_station.sound.node import SoundNode
    built = []

    def build(**kwargs):
        kwargs.setdefault('level', 1.0)
        n = SoundNode(music=FakeMusic(), voice=FakeVoice(), objects=FakeObjects(),
                      root=tmp_path / 'data', cameras=[], arm=lambda: None, **kwargs)
        built.append(n)
        return n
    yield build
    for n in built:
        n.stop()
        n.destroy_node()


def mute(node, muted=True):
    node._on_music_muted(Bool(data=muted))


def test_the_node_listens_for_the_tick(made):
    from arm_station.sound.node import MUSIC_MUTED_TOPIC
    assert MUSIC_MUTED_TOPIC in {s.topic_name for s in made().subscriptions}


def test_muted_the_song_plays_on_at_no_level_and_comes_back_where_it_was(made, tmp_path):
    """Not stopped: unmuting is the song where it has got to, not its start."""
    node = made()
    added = library.add_song(song(tmp_path), tmp_path / 'data')
    node._on_music(String(data=str(added)))
    assert node._music.volume == MUSIC_VOLUME
    mute(node)
    assert node._music.volume == 0.0
    assert node._music.path == str(added) and node._music.played == [str(added)]
    mute(node, False)
    assert node._music.volume == MUSIC_VOLUME
    assert node._music.played == [str(added)]


def test_a_new_song_while_muted_is_muted_too(made, tmp_path):
    node = made()
    mute(node)
    added = library.add_song(song(tmp_path), tmp_path / 'data')
    node._on_music(String(data=str(added)))
    node._tick()
    assert node._music.path == str(added) and node._music.volume == 0.0


def test_the_voice_does_not_bring_the_music_back(made):
    """Reading ducks the music and its end brings it back up: neither while muted."""
    node = made()
    mute(node)
    node._on_say(String(data='Reach out.'))
    assert node._music.volume == 0.0
    node._on_stop(None)
    assert node._music.volume == 0.0
    node._tick()
    assert node._music.volume == 0.0


def test_nor_does_the_volume_slider(made):
    node = made()
    mute(node)
    node._on_volume(Float32(data=0.5))
    node._on_volume(Float32(data=1.0))
    assert node._music.volume == 0.0


def test_it_mutes_only_the_music(made):
    """The voice and the objects' sounds keep their levels."""
    node = made()
    node._tick_objects()
    mute(node)
    node._tick_objects()
    assert node._objects.masters == [1.0, 1.0]
    assert node._voice.gains == []                # never told to change
    node._on_say(String(data='Reach out.'))
    assert node._voice.said == ['Reach out.']


def test_unmuted_under_the_voice_is_the_duck(made):
    node = made()
    mute(node)
    node._on_say(String(data='Reach out.'))
    mute(node, False)
    assert node._music.volume == DUCK_VOLUME


def test_the_node_starts_at_the_kept_tick(made, config_home):
    """So a song started before the GUI's latched tick arrives is not heard."""
    assert made(music_muted=None)._music.volume == MUSIC_VOLUME      # no file yet
    library.save_music_muted(True, config_home)
    node = made(music_muted=None)
    assert node._music.volume == 0.0
    node._tick()
    assert node._music.volume == 0.0


def test_the_node_given_a_tick_ignores_the_file(made, config_home):
    library.save_music_muted(True, config_home)
    assert made(music_muted=False)._music.volume == MUSIC_VOLUME


# --- Options ----------------------------------------------------------------------------

@pytest.fixture
def view(tmp_path, qapp):
    from arm_station.ui.mission_view import MissionView
    view = MissionView(MissionStore(tmp_path / 'missions', seed_dir=tmp_path / 'no_seeds'))
    view.music_muted = []
    view.music_muted_changed.connect(view.music_muted.append)
    view.objects_muted = []
    view.objects_muted_changed.connect(view.objects_muted.append)
    return view


def test_the_tick_is_in_options_beside_the_objects_and_off_until_ticked(view, config_home):
    from arm_station.ui import mission_view as mv
    action = view.music_mute_action
    actions = view.options_menu.actions()
    assert action in actions and action.text() == mv.MUSIC_MUTE_TEXT
    assert actions.index(action) + 1 == actions.index(view.objects_mute_action)
    assert action.isCheckable() and not action.isChecked()
    action.trigger()
    assert action.isChecked() and view.music_muted == [True]
    assert library.read_music_muted(config_home)
    assert view.undo_label.text() == mv.MUSIC_MUTED_TEXT
    action.trigger()
    assert not action.isChecked() and view.music_muted == [True, False]
    assert not library.read_music_muted(config_home)
    assert view.undo_label.text() == mv.MUSIC_ON_TEXT


def test_the_two_ticks_are_apart(view, config_home):
    view.music_mute_action.trigger()
    assert not view.objects_mute_action.isChecked() and view.objects_muted == []
    assert not object_sounds.read_muted(config_home)
    view.objects_mute_action.trigger()
    assert view.music_mute_action.isChecked() and view.music_muted == [True]


def test_a_station_opened_muted_shows_the_tick(tmp_path, qapp, config_home):
    from arm_station.ui.mission_view import MissionView
    library.save_music_muted(True, config_home)
    view = MissionView(MissionStore(tmp_path / 'missions', seed_dir=tmp_path / 'no_seeds'))
    assert view.music_mute_action.isChecked()
    assert not view.objects_mute_action.isChecked()


def test_without_the_pin_the_tick_goes_back(view, monkeypatch, config_home):
    from arm_station.ui import pin_dialog
    asked = []
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: asked.append(what))
    view.music_mute_action.trigger()
    assert asked == ['change the background music']
    assert not view.music_mute_action.isChecked()
    assert view.music_muted == [] and not library.read_music_muted(config_home)


def test_a_tick_that_cannot_be_kept_goes_back_and_says_so(view, monkeypatch, config_home):
    from arm_station.ui import mission_view as mv

    def refuse(_muted, _config_home=None):
        raise PermissionError(13, 'Permission denied')
    monkeypatch.setattr(library, 'save_music_muted', refuse)
    view.music_mute_action.trigger()
    assert not view.music_mute_action.isChecked() and view.music_muted == []
    assert view.undo_label.text() == mv.MUSIC_MUTE_FAILED_TEMPLATE.format(
        error='Permission denied')


# --- the bridge and the station ---------------------------------------------------------

def pump(qapp, node, done, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.05)
        qapp.processEvents()
        if done():
            return True
    return False


def test_the_tick_is_latched_for_a_sound_node_that_starts_later(qapp, ros):
    from rclpy.node import Node
    from arm_station.ros.bridge import StationBridge
    from arm_station.sound.node import LATCHED, MUSIC_MUTED_TOPIC
    bridge = StationBridge(node_name='station_gui_music_mute_test')
    bridge.start()
    bridge.publish_music_muted(False)
    bridge.publish_music_muted(True)
    mutes = []
    late = Node('late_music_mute_test')
    late.create_subscription(Bool, MUSIC_MUTED_TOPIC, mutes.append, LATCHED)
    arrived = pump(qapp, late, lambda: mutes)
    late.destroy_node()
    bridge.stop()
    assert arrived
    assert [m.data for m in mutes] == [True]


def test_the_station_wires_the_tick():
    import arm_station.station_app as app
    source = Path(app.__file__).read_text()
    for line in ('missions.select_view.music_muted_changed.connect(bridge.publish_music_muted)',
                 'bridge.publish_music_muted(sound_library.read_music_muted())'):
        assert len(re.findall(r'^\s*' + re.escape(line) + r'$', source, re.M)) == 1, line
    # Said once ROS is up, as the objects' mute is.
    said = re.search(r'^\s*bridge\.publish_music_muted\(sound_library', source, re.M).start()
    assert said > re.search(r'^\s*bridge\.start\(\)$', source, re.M).start()
