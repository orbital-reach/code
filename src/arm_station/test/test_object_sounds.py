"""Sounds on tagged objects (D-062): the rules, the files, the player, the node.

The user's rules (sound/object_sounds.py): silent until a camera has seen
the tag; faint, muffled and under static far off; only the nearest grows
louder and clearer as the arm comes near; in full, once, on its card, with
everything else quiet; silent after its card closes until scanned again;
and all of it muted by an Options switch, off by default.

No speaker is touched: the player's tests give it fakesinks, the node's a
recording stand-in, on a private ROS domain.
"""

import json
import math
from pathlib import Path
import time
import wave

import pytest
import rclpy
from std_msgs.msg import Bool, Empty, Int32, String

import arm_station
from arm_station.objects import model
from arm_station.objects.store import ObjectStore, SOUND_STEM
from arm_station.sound import object_sounds as os_
from arm_station.sound import state

assert '/src/arm_station/' in arm_station.__file__, arm_station.__file__

TEST_DOMAIN = 198


def a_wav(path, seconds=0.2, hz=440.0, rate=22050) -> Path:
    """A real, short WAV: a sine at half scale."""
    path = Path(path)
    frames = bytearray()
    for i in range(int(seconds * rate)):
        value = int(16000 * math.sin(2 * math.pi * hz * i / rate))
        frames += value.to_bytes(2, 'little', signed=True)
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return path


def sounds(*tags, near=True):
    return {t: os_.ObjectSound(t, Path(f'/data/objects/tag_{t:03d}/sound.wav'), near) for t in tags}


ARM_FAR = (0.0, 0.0, 0.5)


# --- the rules ---------------------------------------------------------------------

def test_an_object_no_camera_has_seen_is_silent():
    rules = os_.ObjectSoundRules()
    mix = rules.mix(sounds(7), {7: (0.2, 0.0, 0.02)}, ARM_FAR)
    assert mix.sounds == {} and mix.static == 0.0


def test_seen_and_far_off_it_is_faint_muffled_and_under_static():
    rules = os_.ObjectSoundRules()
    assert rules.saw([7], 1.0) == [7]
    assert rules.saw([7], 2.0) == []              # heard once is heard
    off = os_.FAR_M + 0.10                                          # past far_m
    mix = rules.mix(sounds(7), {7: (0.2, 0.0, 0.02)}, (0.2, 0.0, 0.02 + off))
    level = mix.sounds[7]
    assert level.volume == pytest.approx(os_.FAINT_VOLUME) and level.clarity == 0.0
    assert level.mode == os_.BEACON and level.cutoff_hz == pytest.approx(os_.MUFFLED_HZ)
    assert mix.static == pytest.approx(os_.STATIC_VOLUME)


def test_in_view_is_seen_within_the_last_second_and_a_mission_forgets_it():
    rules = os_.ObjectSoundRules()
    assert not rules.in_view(7, 0.0)                    # never seen
    rules.saw([7], 10.0)
    assert rules.in_view(7, 10.0) and rules.in_view(7, 10.0 + os_.IN_VIEW_S)
    assert not rules.in_view(7, 10.0 + os_.IN_VIEW_S + 0.01)
    rules.saw([7], 15.0)                                # seen again, not new
    assert rules.in_view(7, 15.5) and rules.seen[7] == 10.0
    rules.forget()
    assert not rules.in_view(7, 15.5)


def test_the_nearest_grows_louder_and_clearer_as_the_arm_comes_near():
    rules = os_.ObjectSoundRules()
    rules.saw([7], 0.0)
    thing = (0.2, 0.0, 0.02)
    levels = []
    halfway = (os_.FAR_M + os_.NEAR_M) / 2
    for off in (os_.FAR_M + 0.10, os_.FAR_M, halfway, 0.10, os_.NEAR_M, 0.02):
        mix = rules.mix(sounds(7), {7: thing}, (0.2, 0.0, 0.02 + off))
        levels.append((mix.sounds[7].volume, mix.sounds[7].clarity, mix.static))
    volumes, clarities, statics = zip(*levels)
    assert list(volumes) == sorted(volumes) and list(clarities) == sorted(clarities)
    assert list(statics) == sorted(statics, reverse=True)
    assert volumes[0] == pytest.approx(os_.FAINT_VOLUME) == volumes[1]   # from far_m in
    assert volumes[-2] == pytest.approx(os_.NEAR_VOLUME) and clarities[-2] == 1.0
    assert statics[-1] == 0.0 and volumes[-1] == volumes[-2]             # no louder than near
    # Halfway in is halfway up.
    assert volumes[2] == pytest.approx((os_.FAINT_VOLUME + os_.NEAR_VOLUME) / 2)


def test_only_the_nearest_is_ever_sort_of_loud():
    rules = os_.ObjectSoundRules()
    rules.saw([7, 8, 9], 0.0)
    where = {7: (0.20, 0.0, 0.02), 8: (0.22, 0.0, 0.02), 9: (0.0, 0.25, 0.02)}
    mix = rules.mix(sounds(7, 8, 9), where, (0.20, 0.0, 0.07))      # 5 cm over 7, 5.4 over 8
    assert mix.sounds[7].volume == pytest.approx(os_.NEAR_VOLUME)
    assert mix.sounds[8].volume == pytest.approx(os_.FAINT_VOLUME) == mix.sounds[9].volume
    assert mix.sounds[8].clarity == 0.0 == mix.sounds[9].clarity
    # Move over 8, and 7 drops back to faint.
    mix = rules.mix(sounds(7, 8, 9), where, (0.22, 0.0, 0.07))
    assert mix.sounds[8].volume == pytest.approx(os_.NEAR_VOLUME)
    assert mix.sounds[7].volume == pytest.approx(os_.FAINT_VOLUME)


def test_one_with_no_known_place_or_no_known_arm_stays_faint():
    rules = os_.ObjectSoundRules()
    rules.saw([7, 8], 0.0)
    mix = rules.mix(sounds(7, 8), {7: (0.2, 0.0, 0.02)}, (0.2, 0.0, 0.05))
    assert mix.sounds[7].volume == pytest.approx(os_.NEAR_VOLUME)
    assert mix.sounds[8].volume == pytest.approx(os_.FAINT_VOLUME)
    mix = rules.mix(sounds(7, 8), {7: (0.2, 0.0, 0.02)}, None)
    assert {t: lv.volume for t, lv in mix.sounds.items()} == pytest.approx(
        {7: os_.FAINT_VOLUME, 8: os_.FAINT_VOLUME})
    assert mix.static == pytest.approx(os_.STATIC_VOLUME)


def test_a_scan_plays_it_in_full_once_and_everything_else_goes_quiet():
    rules = os_.ObjectSoundRules()
    rules.saw([7, 8], 0.0)
    rules.show_card(7)
    mix = rules.mix(sounds(7, 8), {}, ARM_FAR)
    assert list(mix.sounds) == [7] and mix.static == 0.0
    level = mix.sounds[7]
    assert level.mode == os_.CARD and level.volume == pytest.approx(os_.FULL_VOLUME)
    assert level.clarity == 1.0 and level.cutoff_hz == pytest.approx(os_.CLEAR_HZ)
    # Read aloud on the card, it plays under the voice.
    assert rules.mix(sounds(7, 8), {}, ARM_FAR, speaking=True).sounds[7].volume == \
        pytest.approx(os_.FULL_UNDER_VOICE)


def test_after_its_card_closes_it_is_quiet_until_scanned_again():
    rules = os_.ObjectSoundRules()
    rules.saw([7, 8], 0.0)
    rules.show_card(7)
    first = rules.mix(sounds(7, 8), {}, ARM_FAR).sounds[7].scan
    rules.close_card()
    mix = rules.mix(sounds(7, 8), {}, ARM_FAR)
    assert list(mix.sounds) == [8]                 # 8 is faint again; 7 is not heard
    rules.show_card(7)                             # scanned again: in full, from the start
    again = rules.mix(sounds(7, 8), {}, ARM_FAR).sounds[7]
    assert again.mode == os_.CARD and again.scan != first
    rules.close_card()
    assert list(rules.mix(sounds(7, 8), {}, ARM_FAR).sounds) == [8]


def test_a_scan_that_replaces_a_card_leaves_the_first_quiet():
    rules = os_.ObjectSoundRules()
    rules.saw([7, 8], 0.0)
    rules.show_card(7)
    rules.show_card(8)
    assert list(rules.mix(sounds(7, 8), {}, ARM_FAR).sounds) == [8]
    rules.close_card()
    assert rules.mix(sounds(7, 8), {}, ARM_FAR).sounds == {}


def test_a_card_for_a_thing_with_no_sound_is_quiet_too():
    rules = os_.ObjectSoundRules()
    rules.saw([7, 20], 0.0)
    rules.show_card(20)
    assert rules.mix(sounds(7), {}, ARM_FAR).sounds == {}


def test_one_heard_only_when_scanned_plays_only_on_its_card():
    rules = os_.ObjectSoundRules()
    rules.saw([7], 0.0)
    quiet = sounds(7, near=False)
    assert rules.mix(quiet, {7: (0.2, 0.0, 0.02)}, (0.2, 0.0, 0.05)).sounds == {}
    rules.show_card(7)
    assert rules.mix(quiet, {}, ARM_FAR).sounds[7].mode == os_.CARD


def test_muted_nothing_plays_not_even_a_card():
    rules = os_.ObjectSoundRules()
    rules.saw([7], 0.0)
    rules.muted = True
    assert rules.mix(sounds(7), {}, ARM_FAR) == os_.Mix()
    rules.show_card(7)
    assert rules.mix(sounds(7), {}, ARM_FAR) == os_.Mix()
    rules.muted = False
    assert rules.mix(sounds(7), {}, ARM_FAR).sounds[7].mode == os_.CARD


def test_a_new_mission_has_heard_nothing_and_silenced_nothing():
    rules = os_.ObjectSoundRules()
    rules.saw([7, 8], 0.0)
    rules.show_card(8)
    rules.close_card()
    rules.forget()
    assert rules.mix(sounds(7, 8), {}, ARM_FAR).sounds == {}
    rules.saw([8], 5.0)
    assert list(rules.mix(sounds(7, 8), {}, ARM_FAR).sounds) == [8]


def test_while_a_page_is_read_the_faint_ones_and_the_static_drop():
    rules = os_.ObjectSoundRules()
    rules.saw([7], 0.0)
    mix = rules.mix(sounds(7), {}, ARM_FAR, speaking=True)
    assert mix.sounds[7].volume == pytest.approx(os_.FAINT_VOLUME * os_.VOICE_DUCK)
    assert mix.static == pytest.approx(os_.STATIC_VOLUME * os_.VOICE_DUCK)


def test_closeness_and_cutoff_at_their_ends():
    assert os_.closeness(None) == 0.0 and os_.closeness(1.0) == 0.0
    assert os_.closeness(os_.FAR_M) == 0.0 and os_.closeness(os_.NEAR_M) == 1.0
    assert os_.closeness(0.0) == 1.0
    assert os_.cutoff_hz(0.0) == pytest.approx(os_.MUFFLED_HZ)
    assert os_.cutoff_hz(1.0) == pytest.approx(os_.CLEAR_HZ)
    # Evenly in octaves: halfway is the geometric mean.
    assert os_.cutoff_hz(0.5) == pytest.approx(math.sqrt(os_.MUFFLED_HZ * os_.CLEAR_HZ))


def test_the_loud_levels_sit_round_the_musics():
    """Faint under the music's 0.5, near over it, full over it (sound/node.py).

    Near was under the music until 2026-11-10, and the operator heard
    nothing over it until the arm was beside the object.
    """
    from arm_station.sound.node import MUSIC_VOLUME
    assert (os_.STATIC_VOLUME < os_.FAINT_VOLUME < MUSIC_VOLUME < os_.NEAR_VOLUME
            <= os_.FULL_VOLUME)
    assert os_.FULL_UNDER_VOICE < os_.FULL_VOLUME


# --- the files: an object's sound, and the mute ------------------------------------

@pytest.fixture
def store(tmp_path):
    return ObjectStore(tmp_path / 'data', clock=lambda: '2026-11-06T12:00:00+00:00')


def test_a_sound_is_copied_in_and_removed_with_the_object(store, tmp_path):
    chosen = a_wav(tmp_path / 'Beep Beep.WAV')
    saved = store.save(model.ScanObject(tag=7, name='Satellite'), new=True, new_sound=chosen)
    assert saved.sound == f'{SOUND_STEM}.wav' and saved.sound_near
    assert store.sound_file(saved).read_bytes() == chosen.read_bytes()
    data = json.loads((store.folder(7) / 'object.json').read_text())
    assert data['sound'] == 'sound.wav' and data['sound_near'] is True
    again = store.save(saved, remove_sound=True)
    assert again.sound == '' and not list(store.folder(7).glob('sound.*'))
    assert store.sound_file(again) is None


def test_a_file_that_is_not_a_sound_is_refused_and_nothing_is_written(store, tmp_path):
    fake = tmp_path / 'notes.mp3'
    fake.write_bytes(b'%PDF-1.4' + b'\x00' * 100)
    with pytest.raises(model.ObjectError, match='does not look like a music file'):
        store.save(model.ScanObject(tag=7, name='Satellite'), new=True, new_sound=fake)
    assert not store.folder(7).exists()


def test_an_older_object_has_no_sound_and_a_bad_sound_name_is_refused():
    old = {'schema_version': 1, 'tag': 3, 'name': 'Rock', 'facts': []}
    obj = model.from_dict(old)
    assert obj.sound == '' and obj.sound_near is True
    assert 'its sound must be one of' in ' '.join(
        model.validate(model.ScanObject(tag=3, name='Rock', sound='sound.exe')))
    with pytest.raises(model.ObjectError, match='sound_near must be true or false'):
        model.from_dict(dict(old, sound_near='yes'))


def test_read_sounds_finds_each_objects_sound_and_skips_the_rest(store, tmp_path):
    store.save(model.ScanObject(tag=7, name='Satellite'), new=True,
               new_sound=a_wav(tmp_path / 'a.wav'))
    store.save(model.ScanObject(tag=8, name='Radio', sound_near=False), new=True,
               new_sound=a_wav(tmp_path / 'b.wav'))
    store.save(model.ScanObject(tag=9, name='Rock'), new=True)
    broken = store.objects_dir / 'tag_010'
    broken.mkdir()
    (broken / 'object.json').write_text('{not json')
    found = os_.read_sounds(store.root)
    assert set(found) == {7, 8}
    assert found[7].near and not found[8].near
    assert found[7].path == store.folder(7) / 'sound.wav'
    # A sound file gone from its folder is not offered.
    (store.folder(8) / 'sound.wav').unlink()
    assert set(os_.read_sounds(store.root)) == {7}
    assert os_.read_sounds(tmp_path / 'nowhere') == {}


def test_the_mute_is_off_until_options_says_so(tmp_path):
    assert os_.read_muted(tmp_path) is False
    os_.save_muted(True, tmp_path)
    assert os_.read_muted(tmp_path) is True
    assert (tmp_path / 'arm_station' / 'object_sounds').read_text() == 'muted\n'
    os_.save_muted(False, tmp_path)
    assert os_.read_muted(tmp_path) is False


# --- the player, on fakesinks ---------------------------------------------------------

@pytest.fixture
def player():
    from arm_station.sound.object_player import ObjectSoundPlayer
    from gi.repository import Gst

    def sink():
        s = Gst.ElementFactory.make('fakesink', None)
        s.set_property('sync', False)
        return s
    p = ObjectSoundPlayer(make_sink=sink)
    yield p
    p.close()


def settle(player, until, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        problems = player.poll()
        assert problems == [], problems
        if until():
            return True
        time.sleep(0.02)
    return False


def test_a_heard_sound_loops_with_its_level_and_filter(player, tmp_path):
    sound = {7: os_.ObjectSound(7, a_wav(tmp_path / 's.wav', seconds=0.1))}
    mix = os_.Mix({7: os_.Level(0.06, 0.0)}, 0.04)
    assert player.apply(mix, sound) == []
    (key, voice), = player.voices.items()
    assert key == (7, os_.BEACON, 0) and voice.loop
    ends = []
    voice._bin.connect('about-to-finish', lambda *_: ends.append(1))
    # Centred, raised by the pan's correction (D-064): the panner halves each side.
    assert voice._level.get_property('volume') == pytest.approx(0.06 * math.sqrt(2.0))
    assert voice._pan.get_property('panorama') == 0.0
    assert voice._muffle.get_property('cutoff') == pytest.approx(os_.MUFFLED_HZ)
    assert player.static.playing and player.static.volume == pytest.approx(0.04)
    # Each time the 0.1 s file nears its end it is queued again: it loops.
    # Unqueued, playbin says about-to-finish once and stops.
    assert settle(player, lambda: len(ends) >= 3)
    assert not voice.finished
    # Nearer: the same stream, louder and clearer.
    player.apply(os_.Mix({7: os_.Level(0.3, 1.0)}, 0.0), sound)
    assert player.voices[(7, os_.BEACON, 0)] is voice
    assert voice._level.get_property('volume') == pytest.approx(0.3 * math.sqrt(2.0))
    assert voice._muffle.get_property('cutoff') == pytest.approx(os_.CLEAR_HZ)
    assert not player.static.playing


def test_a_cards_sound_starts_over_plays_once_and_then_stops(player, tmp_path):
    sound = {7: os_.ObjectSound(7, a_wav(tmp_path / 's.wav', seconds=0.1))}
    player.apply(os_.Mix({7: os_.Level(0.06, 0.0)}), sound)
    beacon = player.voices[(7, os_.BEACON, 0)]
    player.apply(os_.Mix({7: os_.Level(1.0, 1.0, os_.CARD, 1)}), sound)
    assert list(player.voices) == [(7, os_.CARD, 1)]
    card = player.voices[(7, os_.CARD, 1)]
    assert card is not beacon and not card.loop and player.card_sounding
    assert settle(player, lambda: card.finished)
    assert not player.card_sounding
    # Still the same scan: it is not started again.
    player.apply(os_.Mix({7: os_.Level(1.0, 1.0, os_.CARD, 1)}), sound)
    assert player.voices[(7, os_.CARD, 1)] is card and card.finished
    # The next scan plays it again.
    player.apply(os_.Mix({7: os_.Level(1.0, 1.0, os_.CARD, 2)}), sound)
    assert player.card_sounding
    player.apply(os_.Mix(), sound)
    assert player.voices == {} and not player.card_sounding


def test_a_sound_that_will_not_play_is_said_and_stops(player, tmp_path):
    bad = tmp_path / 'broken.wav'
    bad.write_bytes(b'RIFF\x24\x08\x00\x00WAVE' + b'\x00' * 64)
    player.apply(os_.Mix({7: os_.Level(1.0, 1.0, os_.CARD, 1)}),
                 {7: os_.ObjectSound(7, bad)})
    deadline, problems = time.monotonic() + 5.0, []
    while not problems and time.monotonic() < deadline:
        problems = player.poll()
        time.sleep(0.02)
    assert problems and 'broken.wav' in problems[0]
    assert not player.card_sounding


# --- the node ---------------------------------------------------------------------------

class FakeObjects:
    """Records each Mix instead of playing it."""

    def __init__(self):
        self.mixes = []
        self.masters = []
        self.card_sounding = False
        self.closed = False

    def apply(self, mix, sounds, master=1.0):
        self.mixes.append((mix, dict(sounds)))
        self.masters.append(master)
        return []

    def poll(self):
        return []

    def close(self):
        self.closed = True


@pytest.fixture
def ros():
    rclpy.init(domain_id=TEST_DOMAIN)
    yield
    if rclpy.ok():
        rclpy.shutdown()


@pytest.fixture
def node(ros, store, tmp_path):
    from test_sound import FakeMusic, FakeVoice
    from arm_station.sound.node import SoundNode
    store.save(model.ScanObject(tag=7, name='Satellite'), new=True,
               new_sound=a_wav(tmp_path / 'a.wav'))
    arm = {'at': (0.2, 0.0, 0.5)}
    objects = FakeObjects()
    n = SoundNode(music=FakeMusic(), voice=FakeVoice(), root=store.root, objects=objects,
                  cameras=['sim_overhead', 'wrist'], arm=lambda: arm['at'], level=1.0,
                  music_muted=False)
    n.test_arm, n.test_objects = arm, objects
    yield n
    n.stop()
    n.destroy_node()


def detections(*tags):
    from arm_interfaces.msg import TagDetection, TagDetections
    msg = TagDetections()
    msg.tags = [TagDetection(id=t) for t in tags]
    return msg


def placed(tag, xyz):
    from arm_interfaces.msg import SceneObject, SceneObjects
    msg = SceneObjects()
    o = SceneObject(name=f'thing_{tag}', tag_id=tag)
    o.pose.position.x, o.pose.position.y, o.pose.position.z = xyz
    msg.objects = [o]
    return msg


def scene(*things):
    """A SceneObjects of (tag, (x, y, z)) each, as /objects or /objects/vicinity."""
    from arm_interfaces.msg import SceneObjects
    msg = SceneObjects()
    msg.objects = [placed(tag, xyz).objects[0] for tag, xyz in things]
    return msg


def test_the_node_listens_where_the_station_and_the_cameras_speak(node):
    from arm_station.sound import node as sound_node
    topics = {s.topic_name for s in node.subscriptions}
    assert {'/cameras/sim_overhead/tags', '/cameras/wrist/tags', sound_node.OBJECTS_TOPIC,
            sound_node.VICINITY_TOPIC, sound_node.OBJECT_CARD_TOPIC,
            sound_node.OBJECTS_MUTED_TOPIC, sound_node.OBJECTS_RESET_TOPIC} <= topics


def test_seen_heard_nearer_scanned_and_quiet_through_the_node(node):
    objects = node.test_objects
    node._tick_objects()
    assert objects.mixes[-1][0].sounds == {}                      # nobody has seen it
    assert 7 in objects.mixes[-1][1]                              # but its sound was found
    node._on_tags('sim_overhead', detections(7, 12))
    node._on_objects(placed(7, (0.2, 0.0, 0.02)))
    node.test_arm['at'] = (0.2, 0.0, 0.02 + os_.FAR_M + 0.10)     # past far_m
    node._tick_objects()
    assert objects.mixes[-1][0].sounds[7].volume == pytest.approx(os_.FAINT_VOLUME)
    node.test_arm['at'] = (0.2, 0.0, 0.05)
    node._tick_objects()
    assert objects.mixes[-1][0].sounds[7].volume == pytest.approx(os_.NEAR_VOLUME)
    node._on_card(Int32(data=7))
    node._tick_objects()
    assert objects.mixes[-1][0].sounds[7].mode == os_.CARD
    node._on_card(Int32(data=-1))
    node._tick_objects()
    assert objects.mixes[-1][0].sounds == {}


def test_a_fixed_cameras_rough_place_pans_until_the_arm_camera_places_it(node):
    """D-073: /objects first, and /objects/vicinity for what it has not placed."""
    from arm_station.sound import node as sound_node
    from std_msgs.msg import Empty
    mixes = node.test_objects.mixes
    node.test_arm['at'] = (0.15, 0.0, 0.2)                       # the arm faces +x
    node._on_tags('sim_overhead', detections(7))
    node._tick_objects()
    assert mixes[-1][0].sounds[7].pan == 0.0                     # seen, nowhere: the middle
    # Only a corner camera has it, roughly on the arm's left, 0.34 m from the
    # tool: inside far_m, but a rough place says nothing of how near.
    node._on_objects(scene())
    node._on_vicinity(scene((7, (0.0, 0.25, 0.02))))
    node._tick_objects()
    level = mixes[-1][0].sounds[7]
    assert level.pan == pytest.approx(-os_.PAN_WIDTH)
    assert level.volume == pytest.approx(os_.FAINT_VOLUME) and level.clarity == 0.0
    # The radar draws it there: what it shows is what is heard (D-064).
    seven = node._heard(mixes[-1][0], node.test_arm['at']).objects[0]
    assert seven.placed and seven.position.y == pytest.approx(0.25)
    # The arm camera places it. /objects stands, whatever the vicinity says.
    node._on_objects(scene((7, (0.05, 0.2, 0.02))))
    node._on_vicinity(scene((7, (0.0, 0.25, 0.02))))
    node._tick_objects()
    assert node._positions[7] == pytest.approx((0.05, 0.2, 0.02))
    assert mixes[-1][0].sounds[7].volume > os_.FAINT_VOLUME      # how near counts again
    # Gone from /objects (unseen there for keep_s), and a corner camera has
    # watched it carried to the arm's right: rough again, from there.
    node._on_objects(scene())
    node._on_vicinity(scene((7, (0.3, -0.2, 0.02))))
    node._tick_objects()
    level = mixes[-1][0].sounds[7]
    assert level.pan > 0.0 and level.volume == pytest.approx(os_.FAINT_VOLUME)
    node._on_reset(Empty())
    assert node._positions == {} and node._rough == set()
    assert sound_node.VICINITY_TOPIC == '/objects/vicinity'


def test_the_music_dips_under_a_near_objects_sound_by_how_loud_it_is():
    """The operator, 2026-11-10: objects were lost under the music till right beside them."""
    from arm_station.sound.node import DUCK_VOLUME, MUSIC_VOLUME
    assert os_.music_under(MUSIC_VOLUME, DUCK_VOLUME, 0.0) == pytest.approx(MUSIC_VOLUME)
    assert os_.music_under(MUSIC_VOLUME, DUCK_VOLUME, os_.NEAR_VOLUME) == pytest.approx(
        DUCK_VOLUME)
    faint = os_.music_under(MUSIC_VOLUME, DUCK_VOLUME, os_.FAINT_VOLUME)
    assert DUCK_VOLUME < faint < MUSIC_VOLUME
    assert os_.music_under(MUSIC_VOLUME, DUCK_VOLUME, 5.0) == pytest.approx(DUCK_VOLUME)
    # The nearest at its loudest is no longer under the music.
    assert os_.NEAR_VOLUME > MUSIC_VOLUME


def test_the_music_ducks_under_a_cards_sound_and_comes_back(node):
    from arm_station.sound.node import DUCK_VOLUME, MUSIC_VOLUME
    node._tick_objects()
    assert node._music.volume == pytest.approx(MUSIC_VOLUME)
    node.test_objects.card_sounding = True
    node._tick_objects()
    assert node._music.volume == pytest.approx(DUCK_VOLUME)
    node.test_objects.card_sounding = False
    node._tick_objects()
    assert node._music.volume == pytest.approx(MUSIC_VOLUME)
    # And the voice still ducks it, card or none.
    node._on_say(String(data='Satellite.'))
    assert node._state == state.SPEAKING and node._music.volume == pytest.approx(DUCK_VOLUME)


def test_mute_and_a_new_mission_through_the_node(node):
    node._on_tags('wrist', detections(7))
    node._on_muted(Bool(data=True))
    node._tick_objects()
    assert node.test_objects.mixes[-1][0] == os_.Mix()
    node._on_muted(Bool(data=False))
    node._on_reset(Empty())
    node._tick_objects()
    assert node.test_objects.mixes[-1][0].sounds == {}            # heard nothing yet
    node._on_tags('wrist', detections(7))
    node._tick_objects()
    assert list(node.test_objects.mixes[-1][0].sounds) == [7]


def test_the_node_closes_its_player(ros, tmp_path):
    from test_sound import FakeMusic, FakeVoice
    from arm_station.sound.node import SoundNode
    objects = FakeObjects()
    n = SoundNode(music=FakeMusic(), voice=FakeVoice(), root=tmp_path, objects=objects,
                  cameras=[], arm=lambda: None, level=1.0)
    n.stop()
    n.destroy_node()
    assert objects.closed



# --- the station's own: the seed objects and Sound Hunt ------------------------------

# Sound Hunt's three, with sounds; and since 2026-12-01 the manual's printed
# parts, 479-496, without (test_objects.py checks those).
SEED_TAGS = (497, 498, 499)
PART_TAGS = tuple(range(479, 497))


def test_the_seed_objects_are_copied_out_once_with_their_sounds(store):
    from arm_station.objects.store import SEED_DIR
    assert sorted(store.ensure_seeded(SEED_DIR)) == list(PART_TAGS + SEED_TAGS)
    found = os_.read_sounds(store.root)
    assert set(found) == set(SEED_TAGS) and all(s.near for s in found.values())
    assert store.ensure_seeded(SEED_DIR) == []
    # A teacher deletes one: it stays deleted.
    store.delete(498)
    assert store.ensure_seeded(SEED_DIR) == [] and not store.folder(498).exists()


def test_a_seed_never_takes_a_number_a_teachers_object_has(store, tmp_path):
    from arm_station.objects.store import SEED_DIR
    store.save(model.ScanObject(tag=497, name="A teacher's rock"), new=True)
    store.save(model.ScanObject(tag=499, name='Old one'), new=True)
    store.delete(499)
    assert store.ensure_seeded(SEED_DIR) == list(PART_TAGS) + [498]
    assert store.load(497).name == "A teacher's rock"
    assert not store.folder(499).exists()


def test_the_shipped_seeds_are_whole_and_sound_hunt_hides_exactly_them():
    import yaml
    from arm_station.objects.store import SEED_DIR
    from arm_station.missions import model as missions_model
    tags = []
    for folder in sorted(SEED_DIR.iterdir()):
        obj = model.from_dict(json.loads((folder / 'object.json').read_text(encoding='utf-8')))
        assert folder.name == f'tag_{obj.tag:03d}' and obj.facts
        if obj.tag in SEED_TAGS:
            assert obj.sound == 'sound.wav' and (folder / obj.sound).is_file()
        else:
            assert obj.sound == '', obj.tag
        tags.append(obj.tag)
    assert tuple(tags) == PART_TAGS + SEED_TAGS
    assert all(model.FIRST_TAG <= t <= model.LAST_TAG for t in tags)
    scene = Path(arm_station.__file__).resolve().parents[2] / 'arm_gazebo' / 'config' / \
        'sim_scenes' / 'sound_hunt.yaml'
    things = yaml.safe_load(scene.read_text())['scene']['platforms']
    assert sorted(t['tag'] for t in things) == list(SEED_TAGS)
    seed = Path(arm_station.__file__).parent / 'missions_seed' / 'sound_hunt' / 'mission.json'
    mission = missions_model.from_dict(json.loads(seed.read_text(encoding='utf-8')))
    assert mission.sim_scene == 'sound_hunt' and mission.music is None
    assert {thing for thing, _action in mission.waypoints} == {t['name'] for t in things}


def test_the_seed_sounds_are_made_by_the_script_beside_them():
    """Ours to ship: synthesized by scripts/make_seed_object_sounds.py, which says how loud."""
    script = Path(arm_station.__file__).resolve().parents[3] / 'scripts' / \
        'make_seed_object_sounds.py'
    text = script.read_text()
    assert 'SOUNDS = {497: satellite, 498: pulsar, 499: rover}' in text
    from arm_station.objects.store import SEED_DIR
    for tag in SEED_TAGS:
        with wave.open(str(SEED_DIR / f'tag_{tag:03d}' / 'sound.wav')) as w:
            assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 22050)
            assert 1.0 < w.getnframes() / w.getframerate() < 4.0



# --- left or right (D-064) ---------------------------------------------------------------

def test_the_arm_faces_where_its_tool_is_and_keeps_that_over_its_base():
    assert os_.heading((0.2, 0.0, 0.1)) == pytest.approx(0.0)
    assert os_.heading((0.0, 0.2, 0.1)) == pytest.approx(math.pi / 2)
    # Over the base's axis there is no bearing: the last is kept.
    assert os_.heading((0.01, 0.0, 0.3), last=1.0) == 1.0
    assert os_.heading(None, last=-0.5) == -0.5 and os_.heading(None) is None


def test_a_thing_on_the_arms_left_is_heard_on_the_left():
    facing = 0.0                                    # the arm faces +x
    assert os_.pan_for((0.0, 0.2), facing, 1.0) == pytest.approx(-1.0)   # +y is its left
    assert os_.pan_for((0.0, -0.2), facing, 1.0) == pytest.approx(1.0)
    assert os_.pan_for((0.2, 0.0), facing, 1.0) == pytest.approx(0.0)    # ahead: both
    assert os_.pan_for((-0.2, 0.0), facing, 1.0) == pytest.approx(0.0, abs=1e-9)  # behind
    # Turn the arm to face +y, and the same thing is ahead of it.
    assert os_.pan_for((0.0, 0.2), math.pi / 2, 1.0) == pytest.approx(0.0, abs=1e-9)
    assert os_.pan_for((0.0, 0.2), facing) == pytest.approx(-os_.PAN_WIDTH)
    assert os_.pan_for((0.0, 0.2), None) == 0.0 and os_.pan_for(None, facing) == 0.0


def test_the_pan_correction_keeps_the_power_whatever_the_pan():
    for p in (-1.0, -0.8, -0.3, 0.0, 0.5, 1.0):
        left, right = (1 - p) / 2, (1 + p) / 2      # the panner's split, measured
        assert (left ** 2 + right ** 2) * os_.pan_gain(p) ** 2 == pytest.approx(1.0)
        assert max(left, right) * os_.pan_gain(p) <= 1.0 + 1e-9   # no peak raised


def test_the_rules_pan_the_heard_ones_and_centre_a_card():
    rules = os_.ObjectSoundRules()
    rules.saw([7, 8], 0.0)
    where = {7: (0.0, 0.2, 0.02), 8: (0.2, 0.0, 0.02)}
    mix = rules.mix(sounds(7, 8), where, (0.15, 0.0, 0.2))        # facing +x
    assert mix.sounds[7].pan == pytest.approx(-os_.PAN_WIDTH)      # on its left
    assert mix.sounds[8].pan == pytest.approx(0.0)
    assert rules.facing == pytest.approx(0.0)
    rules.show_card(7)
    assert rules.mix(sounds(7, 8), where, (0.15, 0.0, 0.2)).sounds[7].pan == 0.0
    no_pan = os_.ObjectSoundRules(pan_width=0.0)
    no_pan.saw([7], 0.0)
    assert no_pan.mix(sounds(7), where, (0.15, 0.0, 0.2)).sounds[7].pan == 0.0


def test_a_rough_place_pans_the_sound_and_never_makes_it_the_nearest():
    """D-073: a fixed camera's place may be half a metre out (D-070)."""
    rules = os_.ObjectSoundRules()
    rules.saw([7, 8], 0.0)
    tool = (0.1, 0.15, 0.1)
    where = {7: (0.0, 0.2, 0.02), 8: (0.3, -0.1, 0.02)}
    # The tool is nearer 7, and both are inside far_m.
    assert math.dist(tool, where[7]) < math.dist(tool, where[8]) < os_.FAR_M
    exact = rules.mix(sounds(7, 8), where, tool)
    assert exact.sounds[7].volume > exact.sounds[8].volume == pytest.approx(os_.FAINT_VOLUME)
    rough = rules.mix(sounds(7, 8), where, tool, rough={7})
    assert rough.sounds[7].volume == pytest.approx(os_.FAINT_VOLUME)
    assert rough.sounds[7].clarity == 0.0
    assert rough.sounds[7].pan == pytest.approx(exact.sounds[7].pan)
    assert rough.sounds[7].pan < 0.0                             # on the arm's left
    assert rough.sounds[8].volume > os_.FAINT_VOLUME             # the nearest placed one
    # With nothing placed near, the static stays as it is far off.
    alone = rules.mix(sounds(7), where, tool, rough={7})
    assert alone.static == pytest.approx(os_.STATIC_VOLUME)


def test_what_was_heard_is_every_seen_thing_scanned_or_not():
    rules = os_.ObjectSoundRules()
    rules.saw([7, 20, 8], 0.0)
    rules.show_card(8)
    rules.close_card()
    where = {7: (0.2, 0.0, 0.02), 8: (0.1, 0.1, 0.02)}
    mix = rules.mix(sounds(7, 8), where, (0.2, 0.0, 0.05))
    heard = {h.tag: h for h in rules.heard(sounds(7, 8), where, mix)}
    assert sorted(heard) == [7, 8, 20]
    assert heard[8].scanned and not heard[7].scanned and not heard[20].scanned
    assert heard[20].position is None and not heard[20].has_sound
    assert heard[7].volume == pytest.approx(os_.NEAR_VOLUME) and heard[8].volume == 0.0
    rules.forget()
    assert rules.heard(sounds(7, 8), where, mix) == [] and rules.scanned == set()


def test_the_real_chain_pans_left_and_keeps_the_loudness(tmp_path):
    """Measured through object_player's own filter string, with GStreamer's level element."""
    from arm_station.sound import object_player
    from gi.repository import Gst
    tone = a_wav(tmp_path / 'tone.wav', seconds=1.0, hz=440.0)

    def rms(pan):
        chain = object_player.FILTER.format(cutoff=os_.CLEAR_HZ,
                                            volume=0.25 * os_.pan_gain(pan))
        chain = chain.replace('panorama=0', f'panorama={pan}')
        pipe = Gst.parse_launch(f'filesrc location={tone} ! decodebin ! {chain} ! '
                                'audio/x-raw,channels=2 ! level name=lv interval=2000000000 '
                                'post-messages=true ! fakesink')
        pipe.set_state(Gst.State.PLAYING)
        bus, found = pipe.get_bus(), None
        while True:
            msg = bus.timed_pop_filtered(5 * Gst.SECOND,
                                         Gst.MessageType.ELEMENT | Gst.MessageType.EOS
                                         | Gst.MessageType.ERROR)
            assert msg is not None and msg.type != Gst.MessageType.ERROR, msg
            if msg.type == Gst.MessageType.ELEMENT and msg.get_structure().get_name() == 'level':
                found = [float(v) for v in msg.get_structure().get_value('rms')]
            if msg.type == Gst.MessageType.EOS:
                break
        pipe.set_state(Gst.State.NULL)
        return found

    centre, left = rms(0.0), rms(-0.8)
    assert centre[0] == pytest.approx(centre[1], abs=0.05)
    assert left[0] > left[1] + 15.0                    # nearly all of it on the left
    power = lambda db: sum(10 ** (d / 10) for d in db)  # noqa: E731
    assert 10 * math.log10(power(left) / power(centre)) == pytest.approx(0.0, abs=0.2)


def test_the_node_says_what_it_heard_with_the_arms_facing_and_the_card(node):
    from arm_station.sound import node as sound_node
    node._on_tags('wrist', detections(7, 12))
    node._on_objects(placed(7, (0.0, 0.2, 0.02)))
    node._on_card(Int32(data=12))
    mix = node._rules.mix(node._sounds, node._positions, node.test_arm['at'])
    msg = node._heard(mix, node.test_arm['at'])
    assert [o.tag for o in msg.objects] == [7, 12] and msg.card == 12
    seven, twelve = msg.objects
    assert seven.placed and seven.position.y == pytest.approx(0.2) and not seven.scanned
    assert twelve.scanned and not twelve.placed
    assert seven.in_view and twelve.in_view               # the wrist saw both just now
    node._rules.last_seen[7] -= 2 * os_.IN_VIEW_S         # 7 not seen for two seconds
    assert [o.in_view for o in node._heard(mix, node.test_arm['at']).objects] == [False, True]
    assert msg.facing_known and msg.facing == pytest.approx(0.0)      # the tool at +x
    assert msg.tool_known and msg.tool.z == pytest.approx(0.5)
    topics = {p.topic_name for p in node.publishers}
    assert sound_node.HEARD_TOPIC in topics


def test_only_lenses_are_heard_never_a_drawing():
    """The radar's views on both sides, and the lidar's, see no tag (D-064)."""
    import yaml
    from arm_station.cameras import registry as reg
    from arm_station.sound.node import heard_cameras
    repo = Path(arm_station.__file__).resolve().parents[3]
    cameras = reg.from_dict(yaml.safe_load(
        (repo / 'src' / 'arm_description' / 'config' / 'cameras' / 'cameras.yaml')
        .read_text(encoding='utf-8')))
    heard = set(heard_cameras(cameras))
    drawn = {c.id for c in cameras if c.source == reg.SOURCE_RENDER}
    assert {'radar', 'sound_finder', 'sim_radar', 'sim_sound_finder', 'lidar'} <= drawn
    assert not drawn & heard, drawn & heard
    assert {'wrist', 'overhead', 'front_left', 'sim_wrist', 'sim_overhead'} <= heard, heard
