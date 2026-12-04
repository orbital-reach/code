"""The station's Volume slider (2026-11-11): the level, its curve and its file,
the slider in the CONTROLS panel, and what the sound node does with it.

Nothing here makes a sound. The node is handed test_sound's fakes, the
players play into fakesinks, and the node runs on a ROS domain of its own.
"""

import math
from pathlib import Path
import re
import time

import pytest
import rclpy
import yaml
from std_msgs.msg import Float32, String

from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.sound import volume
from arm_station.sound.node import DUCK_VOLUME, MUSIC_VOLUME
from arm_station.sound.voice import speechd_volume
from arm_station.ui.control_panel import ControlPanel
from arm_station.ui.volume import KEEP_AFTER_MS, level_text, VolumeControl
from test_object_sounds import a_wav, FakeObjects
from test_sound import FakeMusic, FakeSpeechd, FakeVoice

# A domain no station or other test uses.
TEST_DOMAIN = 204

PACKAGE = Path(__file__).resolve().parents[1] / 'arm_station'
TELEOP_CONTRACT = (Path(__file__).resolve().parents[2]
                   / 'arm_teleop' / 'config' / 'joy_contract.yaml')


# --- the level, its curve and its file --------------------------------------------

def test_at_100_percent_the_station_sounds_as_it_did():
    assert volume.DEFAULT_LEVEL == 1.0
    assert volume.gain(volume.DEFAULT_LEVEL) == 1.0


def test_the_curve_is_the_desktops():
    """Read on this OptiPlex, 2026-11-11: `wpctl get-volume` said 0.23 for a
    sink whose channelVolumes were 0.012425, 0.2316 cubed."""
    assert volume.gain(0.2316) == pytest.approx(0.012425, rel=1e-3)
    assert volume.gain(0.5) == 0.125
    assert volume.gain(0.0) == 0.0


@pytest.mark.parametrize('given, held', [
    (3.0, 1.0), (-1.0, 0.0), (0.25, 0.25), ('0.5', 0.5),
    (float('nan'), 1.0), (float('inf'), 1.0), (None, 1.0), ('loud', 1.0)])
def test_a_level_is_held_to_0_to_1_and_nonsense_is_full(given, held):
    assert volume.clamp(given) == held


def test_the_level_is_kept_by_rename_and_read_back(tmp_path):
    path = volume.save_level(0.4, tmp_path)
    assert path == tmp_path / 'arm_station' / 'volume'
    assert path.read_text(encoding='utf-8') == '0.400\n'
    assert volume.read_level(tmp_path) == 0.4
    assert not path.with_name('volume.tmp').exists()


def test_no_file_is_full_volume(tmp_path):
    assert volume.read_level(tmp_path) == 1.0


@pytest.mark.parametrize('text', [b'', b'\n', b'loud\n', b'nan\n', b'\xff\xfe\n'])
def test_a_file_that_makes_no_sense_is_full_volume(tmp_path, text):
    (tmp_path / 'arm_station').mkdir()
    (tmp_path / 'arm_station' / 'volume').write_bytes(text)
    assert volume.read_level(tmp_path) == 1.0


def test_the_gui_and_the_node_share_one_topic_latched():
    from arm_station.sound import node
    assert node.VOLUME_TOPIC == volume.TOPIC == '/station/sound/volume'
    bridge = (PACKAGE / 'ros' / 'bridge.py').read_text(encoding='utf-8')
    assert 'VOLUME_TOPIC as SOUND_VOLUME_TOPIC' in bridge
    assert len(re.findall(
        r'create_publisher\(Float32, SOUND_VOLUME_TOPIC, LATCHED\)', bridge)) == 1
    source = (PACKAGE / 'sound' / 'node.py').read_text(encoding='utf-8')
    assert len(re.findall(
        r'create_subscription\(Float32, VOLUME_TOPIC, self\._on_volume, LATCHED\)',
        source)) == 1


def statement(text, pattern):
    """Where the one line that is exactly `pattern` starts (never a comment's mention)."""
    found = [m.start() for m in re.finditer(r'^\s*' + pattern + r'\s*$', text, re.M)]
    assert len(found) == 1, (pattern, found)
    return found[0]


def test_the_station_sets_the_kept_level_before_it_listens_and_sends_it_first():
    """Set after connecting, the start would save the level it had just read;
    sent after the first song, that song could start at 100%."""
    app = (PACKAGE / 'station_app.py').read_text(encoding='utf-8')
    set_kept = statement(app, re.escape('panel.volume.set_level(station_volume.read_level())'))
    sends = statement(app, re.escape('panel.volume.level_changed.connect(bridge.publish_volume)'))
    keeps = statement(app, re.escape('panel.volume.level_kept.connect(station_volume.save_level)'))
    start = statement(app, re.escape('bridge.start()'))
    first = statement(app, re.escape('bridge.publish_volume(panel.volume.level)'))
    song = statement(app, re.escape('sound.station_started()'))
    assert set_kept < sends and set_kept < keeps
    assert start < first < song


# --- the slider -----------------------------------------------------------------------

def test_it_starts_at_the_stations_normal_levels(qapp):
    control = VolumeControl()
    assert control.level == 1.0
    assert control.value_label.text() == '100%'
    assert not control.keeping


def test_it_reads_off_or_a_percentage():
    assert level_text(0.0) == 'OFF'
    assert level_text(0.4) == '40%'
    assert level_text(1.0) == '100%'


def test_moving_it_asks_once_per_change_and_is_held_to_0_to_1(qapp):
    control = VolumeControl()
    asked = []
    control.level_changed.connect(asked.append)
    control.set_level(0.5)
    control.set_level(0.5)
    control.set_level(-1.0)
    control.set_level(3.0)
    assert asked == [0.5, 0.0, 1.0]
    assert control.value_label.text() == '100%'


def test_a_drag_is_kept_once_where_it_comes_to_rest(qapp):
    from PyQt5.QtTest import QTest
    control = VolumeControl()
    kept = []
    control.level_kept.connect(kept.append)
    for level in (0.9, 0.7, 0.5):
        control.set_level(level)
    assert kept == [] and control.keeping
    QTest.qWait(KEEP_AFTER_MS + 300)
    assert kept == [0.5] and not control.keeping


def test_keep_now_keeps_at_once(qapp):
    control = VolumeControl()
    kept = []
    control.level_kept.connect(kept.append)
    control.set_level(0.3)
    control.keep_now()
    assert kept == [0.3] and not control.keeping


@pytest.fixture(scope='module')
def contract():
    return JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding='utf-8')))


@pytest.fixture
def panel(contract, qapp):
    made = ControlPanel(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    made.set_mode('CARTESIAN')
    return made


@pytest.mark.parametrize('mode', ['CARTESIAN', 'HEAD', 'JOINT_EDIT', 'ASSIST',
                                  'HOME', 'PARK'])
def test_it_is_in_the_panel_beside_the_flashlight_in_every_mode(panel, qapp, mode):
    """HOME and PARK have no sticks: the sticks zone hides, both sliders stay.
    One row: test_control_panel's no-scrolling test failed with it under."""
    panel.resize(1260, 350)
    panel.show()
    panel.set_mode(mode)
    qapp.processEvents()
    assert panel.volume.isVisible()
    assert panel.volume.y() == panel.flashlight.y()
    assert panel.volume.x() > panel.flashlight.x() + panel.flashlight.width()
    assert panel.volume.parent() is panel.flashlight.parent()
    panel.close()


def test_nothing_the_panel_does_to_its_sticks_moves_it(panel, qapp):
    panel.show()
    panel.volume.set_level(0.6)
    panel.set_mode('HEAD')
    panel.release_all()
    panel.set_collapsed(True)
    panel.set_collapsed(False)
    panel.hide()
    panel.show()
    qapp.processEvents()
    assert panel.volume.level == 0.6
    panel.close()


def test_it_sends_nothing_on_joy(panel):
    payloads = []
    panel.joy_ready.connect(lambda axes, buttons: payloads.append((axes, buttons)))
    panel.tick()
    before = payloads[-1]
    panel.volume.set_level(0.2)
    panel.tick()
    assert payloads[-1] == before


# --- the node ---------------------------------------------------------------------------

@pytest.fixture
def ros():
    rclpy.init(domain_id=TEST_DOMAIN)
    yield
    if rclpy.ok():
        rclpy.shutdown()


@pytest.fixture
def made(ros, tmp_path):
    """Build SoundNodes on fakes, at a given level, and take them down after."""
    from arm_station.sound.node import SoundNode
    built = []

    def build(level=1.0, **kwargs):
        kwargs.setdefault('voice', FakeVoice())
        kwargs.setdefault('music_muted', False)        # never the real ~/.config's
        n = SoundNode(music=FakeMusic(), objects=FakeObjects(), root=tmp_path / 'data',
                      cameras=[], arm=lambda: None, level=level, **kwargs)
        built.append(n)
        return n
    yield build
    for n in built:
        n.stop()
        n.destroy_node()


def test_the_music_starts_under_the_given_level(made):
    assert made(level=0.5)._music.volume == pytest.approx(MUSIC_VOLUME * 0.125)
    assert made(level=1.0)._music.volume == MUSIC_VOLUME


def test_the_node_starts_at_the_kept_level(made, tmp_path, monkeypatch):
    """So a song started before the GUI's latched level arrives is not at 100%."""
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path / 'config'))
    assert made(level=None)._music.volume == MUSIC_VOLUME          # no file yet
    volume.save_level(0.5)
    assert made(level=None)._music.volume == pytest.approx(MUSIC_VOLUME * 0.125)


def test_the_slider_turns_the_music_down_and_back_up(made):
    node = made()
    node._on_volume(Float32(data=0.5))
    assert node._music.volume == pytest.approx(MUSIC_VOLUME * 0.125)
    node._on_volume(Float32(data=1.0))
    assert node._music.volume == MUSIC_VOLUME
    node._on_volume(Float32(data=0.0))
    assert node._music.volume == 0.0


def test_the_music_still_ducks_under_the_voice_at_any_volume(made):
    node = made(level=0.5)
    node._on_say(String(data='Reach out.'))
    assert node._music.volume == pytest.approx(DUCK_VOLUME * 0.125)
    node._on_stop(None)
    assert node._music.volume == pytest.approx(MUSIC_VOLUME * 0.125)


def test_the_voice_follows_the_slider(made):
    node = made()
    node._on_volume(Float32(data=0.5))
    # speech_volume's default, 100, is a share of 1.0; under the volume, 0.125.
    assert node._voice.gains == [pytest.approx(0.125)]
    node._on_volume(Float32(data=0.5))           # the same level again
    assert len(node._voice.gains) == 1


def test_a_level_out_of_range_is_held(made):
    node = made(level=0.5)
    node._on_volume(Float32(data=5.0))
    assert node._master == 1.0
    assert node._music.volume == MUSIC_VOLUME


def test_the_objects_sounds_are_given_the_volume(made):
    node = made()
    node._tick_objects()
    node._on_volume(Float32(data=0.5))
    node._tick_objects()
    assert node._objects.masters == [1.0, pytest.approx(0.125)]


def test_espeak_starts_at_the_volume_too(made, monkeypatch):
    """The fallback when Piper dies is opened at the slider's level, not full."""
    from arm_station.sound import voice as voice_module
    opened = []
    monkeypatch.setattr(voice_module, 'SystemVoice', lambda **kwargs: opened.append(kwargs))
    node = made(level=0.5)
    node._open_system_voice()
    assert opened[-1]['volume'] == speechd_volume(0.125) == -75


def test_the_log_says_where_it_came_to_rest_once(made):
    node = made()
    node._on_volume(Float32(data=0.3))
    assert node._master_moved is not None
    node._tick()
    assert node._master_moved is not None       # still moving, as far as it knows
    node._master_moved = time.monotonic() - 2.0
    node._tick()
    assert node._master_moved is None


# --- the computer's own volume (2026-12-04) ---------------------------------------------

class FakeWpctl:
    """subprocess.run for wpctl, on a pretend default output: nothing real moves."""

    def __init__(self, volume=0.13, muted=False, missing=False, fail=None, sticks=False):
        self.volume, self.muted = volume, muted
        self.missing, self.fail, self.sticks = missing, fail, sticks
        self.calls = []

    def __call__(self, argv, **kwargs):
        import subprocess
        assert argv[0] == 'wpctl' and kwargs.get('timeout'), (argv, kwargs)
        self.calls.append(argv[1:])
        if self.missing:
            raise FileNotFoundError(2, 'No such file or directory', 'wpctl')
        word = argv[1]
        if word == self.fail:
            return subprocess.CompletedProcess(argv, 1, '', 'Could not connect to PipeWire\n')
        if word == 'set-volume' and not self.sticks:
            self.volume = float(argv[3])
        elif word == 'set-mute' and not self.sticks:
            self.muted = argv[3] == '1'
        out = (f'Volume: {self.volume:.2f}' + (' [MUTED]' if self.muted else '') + '\n'
               if word == 'get-volume' else '')
        return subprocess.CompletedProcess(argv, 0, out, '')


def test_wpctls_answer_is_read_muted_or_not():
    assert volume.read_desktop_volume('Volume: 0.13\n') == (0.13, False)
    assert volume.read_desktop_volume('Volume: 0.23 [MUTED]\n') == (0.23, True)
    assert volume.read_desktop_volume('') is None
    assert volume.read_desktop_volume('Volume: loud') is None


def test_the_computers_volume_goes_to_full_and_unmuted_on_the_default_output():
    wpctl = FakeWpctl(volume=0.13, muted=True)
    line = volume.set_desktop_volume(run=wpctl)
    assert volume.DESKTOP_VOLUME == 1.0
    assert wpctl.calls == [['get-volume', '@DEFAULT_AUDIO_SINK@'],
                           ['set-volume', '@DEFAULT_AUDIO_SINK@', '1.00'],
                           ['set-mute', '@DEFAULT_AUDIO_SINK@', '0'],
                           ['get-volume', '@DEFAULT_AUDIO_SINK@']]
    assert (wpctl.volume, wpctl.muted) == (1.0, False)
    assert line == 'desktop volume: 0.13 muted -> 1.00'


def test_never_above_full():
    """Never 1.5, which wpctl takes and plays louder than the output's own full."""
    wpctl = FakeWpctl()
    volume.set_desktop_volume(1.5, run=wpctl)
    assert wpctl.volume == 1.0


@pytest.mark.parametrize('why', ['missing', 'no sound server'])
def test_a_machine_without_wpctl_or_its_server_is_left_alone(why):
    wpctl = FakeWpctl(missing=why == 'missing', fail='get-volume')
    line = volume.set_desktop_volume(run=wpctl)
    assert len(wpctl.calls) == 1 and wpctl.volume == 0.13
    assert line.startswith('desktop volume: left alone (wpctl get-volume: '), line


def test_a_refused_change_says_so():
    line = volume.set_desktop_volume(run=FakeWpctl(fail='set-volume'))
    assert line == ('desktop volume: 0.13, not changed '
                    '(wpctl set-volume: Could not connect to PipeWire)')


def test_a_change_that_did_not_take_says_what_it_reads():
    line = volume.set_desktop_volume(run=FakeWpctl(muted=True, sticks=True))
    assert line == "desktop volume: 0.13 muted, asked for 1.00, now reads 'Volume: 0.13 [MUTED]'"


def test_the_node_puts_its_parameter_and_logs_it(made):
    node = made()
    wpctl = FakeWpctl(volume=0.4)
    lines = []
    node.get_logger = lambda: type('L', (), {'info': lambda self, m: lines.append(m)})()
    node.take_desktop_volume(run=wpctl)
    assert wpctl.volume == 1.0
    assert lines == ['desktop volume: 0.40 -> 1.00']


def test_below_0_leaves_the_computers_volume_alone(made):
    from rclpy.parameter import Parameter
    node = made()
    node.set_parameters([Parameter('desktop_volume', value=-1.0)])
    wpctl = FakeWpctl()
    node.take_desktop_volume(run=wpctl)
    assert wpctl.calls == []


def test_the_nodes_the_tests_build_never_touch_it(made, monkeypatch):
    """Only main() asks: a SoundNode built here sets nothing of the computer's.

    set_desktop_volume itself is watched, not subprocess.run, which its
    default argument holds from before any patch.
    """
    asked = []
    monkeypatch.setattr(volume, 'set_desktop_volume', lambda *a, **k: asked.append(a) or '')
    made()
    made(level=None)
    assert asked == []


def test_the_station_puts_it_at_full_once_as_the_node_starts(monkeypatch):
    from arm_station.sound import node as node_module
    calls = []

    class Started:
        def take_desktop_volume(self, run=None):
            calls.append(('desktop', run))

        def stop(self):
            calls.append('stop')

        def destroy_node(self):
            calls.append('destroyed')

    monkeypatch.setattr(node_module, 'SoundNode', Started)
    monkeypatch.setattr(node_module.rclpy, 'init', lambda: None)
    monkeypatch.setattr(node_module.rclpy, 'spin', lambda node: calls.append('spin'))
    monkeypatch.setattr(node_module.rclpy, 'ok', lambda: False)
    node_module.main()
    assert calls == [('desktop', None), 'spin', 'stop', 'destroyed']


# --- the voices and the players ---------------------------------------------------------

def test_speechd_volume_undoes_the_nodes_share():
    for v in (-100, -15, 0, 80, 100):
        assert speechd_volume((v + 100) / 200) == v
    assert speechd_volume(2.0) == 100 and speechd_volume(-1.0) == -100


def test_espeak_takes_the_new_volume():
    from arm_station.sound.voice import SystemVoice
    speechd = FakeSpeechd()
    voice = SystemVoice(language='en-us', rate=-15, volume=100, speechd=speechd)
    voice.set_gain(0.25)
    assert speechd.clients[-1].calls[-1] == ('volume', -50)


@pytest.fixture(scope='module')
def gst():
    pytest.importorskip('gi')
    from arm_station.sound import music
    return music.Gst


def test_piper_takes_the_new_volume_at_once(gst, tmp_path):
    from test_sound_piper import piper_voice
    voice = piper_voice(gst, tmp_path, a_wav(tmp_path / 'tone.wav'))
    try:
        voice.set_gain(0.3)
        assert voice._gain.get_property('volume') == pytest.approx(0.3)
        assert voice._bin.get_property('volume') == 1.0     # never the stream's
    finally:
        voice.close()


def test_the_objects_and_the_static_carry_the_volume(gst, tmp_path):
    from arm_station.sound import object_sounds as os_
    from arm_station.sound.object_player import ObjectSoundPlayer

    def sink():
        s = gst.ElementFactory.make('fakesink', None)
        s.set_property('sync', False)
        return s
    player = ObjectSoundPlayer(make_sink=sink)
    try:
        sound = {7: os_.ObjectSound(7, a_wav(tmp_path / 's.wav', seconds=0.1))}
        mix = os_.Mix({7: os_.Level(0.06, 0.0)}, 0.04)
        assert player.apply(mix, sound, 0.5) == []
        (voice,) = player.voices.values()
        assert voice._level.get_property('volume') == pytest.approx(0.06 * 0.5 * math.sqrt(2.0))
        assert player.static.volume == pytest.approx(0.02)
        # At OFF the static's pipeline stops, as it does when nothing is faint.
        player.apply(mix, sound, 0.0)
        assert voice._level.get_property('volume') == 0.0
        assert not player.static.playing
    finally:
        player.close()
