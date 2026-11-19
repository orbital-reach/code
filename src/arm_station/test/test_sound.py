"""Sound (D-033): song files, which music plays when, the voice, and the node.

Nothing here makes a sound. The music player plays into a fakesink, the
voice is handed a fake speechd that records what it is asked to say, and the
node is handed fakes of both. The node runs on a ROS domain of its own, so
its latched state never reaches a station running on this machine.
"""

from pathlib import Path
import time

import pytest
import rclpy
from rclpy.qos import DurabilityPolicy, ReliabilityPolicy
from std_msgs.msg import Empty, String

from arm_station.missions import model
from arm_station.sound import library, state
from arm_station.sound.director import page_words, SoundDirector
from arm_station.sound.node import DUCK_VOLUME, MUSIC_VOLUME

# A domain no station uses: the node under test publishes a latched state.
TEST_DOMAIN = 197

MP3_HEAD = b'ID3\x04\x00\x00\x00\x00\x00\x00\x00\x00'


def song(folder, name='Space Song.mp3', head=MP3_HEAD, size=200) -> Path:
    path = Path(folder) / name
    path.write_bytes(head + b'\x00' * (size - len(head)))
    return path


# --- what counts as a song -----------------------------------------------------

@pytest.mark.parametrize('head', [
    b'ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00',     # MP3 with a tag
    b'\xff\xfb\x90\x44\x00\x00\x00\x00\x00\x00\x00\x00',  # MP3 without one
    b'OggS\x00\x02\x00\x00\x00\x00\x00\x00',         # Ogg and Opus
    b'fLaC\x00\x00\x00\x22\x12\x00\x12\x00',         # FLAC
    b'RIFF\x24\x08\x00\x00WAVE',                     # WAV
    b'\x00\x00\x00\x20ftypM4A ',                     # M4A
])
def test_every_kind_of_song_we_play_is_recognised(head):
    assert library.looks_like_music(head)


@pytest.mark.parametrize('head', [b'%PDF-1.7\n%\xe2\xe3', b'hello world!', b'', b'RIFF\x00\x00\x00\x00AVI '])
def test_other_files_are_not_songs(head):
    assert not library.looks_like_music(head)


def test_a_real_song_is_accepted(tmp_path):
    library.check_song(song(tmp_path))


def test_a_renamed_document_is_refused_by_what_is_inside(tmp_path):
    fake = song(tmp_path, 'homework.mp3', head=b'%PDF-1.7\n%\xe2\xe3')
    with pytest.raises(library.SongError, match='does not look like a music file'):
        library.check_song(fake)


def test_a_kind_we_do_not_play_is_refused_by_name(tmp_path):
    with pytest.raises(library.SongError, match='MP3'):
        library.check_song(song(tmp_path, 'tune.wma'))


def test_a_huge_file_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(library, 'MAX_SONG_BYTES', 100)
    with pytest.raises(library.SongError, match='MB'):
        library.check_song(song(tmp_path, size=101))


def test_a_missing_file_is_a_song_error_not_a_crash(tmp_path):
    with pytest.raises(library.SongError, match='could not be read'):
        library.check_song(tmp_path / 'gone.mp3')


def test_the_file_filter_names_every_kind():
    for extension in model.MUSIC_EXTENSIONS:
        assert f'*{extension}' in library.FILE_FILTER


# --- the music folder and the song for between missions ----------------------

def test_adding_a_song_copies_it_in_under_a_safe_name(tmp_path):
    source = song(tmp_path, 'Space Song!.MP3')
    added = library.add_song(source, tmp_path / 'data')
    assert added == tmp_path / 'data' / 'music' / 'space_song.mp3'
    assert added.read_bytes() == source.read_bytes()
    assert source.exists()


def test_adding_the_same_song_twice_never_overwrites(tmp_path):
    source = song(tmp_path)
    first = library.add_song(source, tmp_path / 'data')
    second = library.add_song(source, tmp_path / 'data')
    assert first != second and first.exists() and second.exists()


def test_a_bad_song_never_reaches_the_folder(tmp_path):
    with pytest.raises(library.SongError):
        library.add_song(song(tmp_path, 'x.mp3', head=b'not a song!!'), tmp_path / 'data')
    assert library.songs(tmp_path / 'data') == []


def test_songs_are_listed_a_to_z_and_only_songs(tmp_path):
    folder = tmp_path / 'music'
    folder.mkdir()
    for name in ('b.ogg', 'A.mp3', 'notes.txt', '.hidden.mp3', 'c.wav.part'):
        song(folder, name)
    assert [p.name for p in library.songs(tmp_path)] == ['A.mp3', 'b.ogg']


def test_no_music_folder_is_no_songs(tmp_path):
    assert library.songs(tmp_path / 'nowhere') == []


def test_the_choice_is_remembered_by_name(tmp_path):
    library.save_idle_choice('space_song.mp3', config_home=tmp_path)
    assert library.read_idle_choice(config_home=tmp_path) == 'space_song.mp3'
    assert (tmp_path / 'arm_station' / 'idle_music').read_text() == 'space_song.mp3\n'


def test_no_music_is_a_choice_too(tmp_path):
    library.save_idle_choice('a.mp3', config_home=tmp_path)
    library.save_idle_choice(None, config_home=tmp_path)
    assert library.read_idle_choice(config_home=tmp_path) is None


@pytest.mark.parametrize('text', ['', '../escape.mp3', '/etc/passwd', 'notes.txt', '.hidden.mp3'])
def test_a_choice_file_that_makes_no_sense_is_no_music(tmp_path, text):
    path = tmp_path / 'arm_station' / 'idle_music'
    path.parent.mkdir()
    path.write_text(text + '\n')
    assert library.read_idle_choice(config_home=tmp_path) is None


def test_a_path_is_never_saved_as_the_choice(tmp_path):
    with pytest.raises(ValueError):
        library.save_idle_choice('../a.mp3', config_home=tmp_path)


def test_a_chosen_song_that_was_deleted_is_no_music(tmp_path):
    added = library.add_song(song(tmp_path), tmp_path / 'data')
    library.save_idle_choice(added.name, config_home=tmp_path)
    assert library.idle_song(tmp_path / 'data', config_home=tmp_path) == added
    added.unlink()
    assert library.idle_song(tmp_path / 'data', config_home=tmp_path) is None


def test_the_node_plays_only_songs_inside_the_data_folder(tmp_path):
    data = tmp_path / 'data'
    inside = library.add_song(song(tmp_path), data)
    assert library.playable(inside, data)
    assert library.playable(data / 'music' / '..' / 'music' / inside.name, data)
    assert not library.playable(song(tmp_path, 'outside.mp3'), data)
    assert not library.playable(data / 'music' / 'missing.mp3', data)
    (data / 'notes.txt').write_text('hi')
    assert not library.playable(data / 'notes.txt', data)


def test_a_link_out_of_the_data_folder_is_refused(tmp_path):
    data = tmp_path / 'data'
    (data / 'music').mkdir(parents=True)
    link = data / 'music' / 'sneaky.mp3'
    link.symlink_to(song(tmp_path, 'elsewhere.mp3'))
    assert not library.playable(link, data)


# --- what a page reads ----------------------------------------------------------

def test_a_heading_in_capitals_is_read_as_a_sentence():
    assert page_words('STEP 2 OF 4', 'Grab the panel.') == 'Step 2 of 4.\nGrab the panel.'


def test_a_mission_name_is_read_as_written():
    assert page_words('First Flight', 'Welcome, pilot!') == 'First Flight.\nWelcome, pilot!'


def test_a_heading_that_ends_a_sentence_is_left_alone():
    assert page_words('Ready?', '') == 'Ready?'


# --- which music plays when ------------------------------------------------------

class Mission:
    def __init__(self, song=None, finish=None):
        self.song = song
        self.finish = finish


@pytest.fixture
def director():
    sent = []
    idle = {'song': Path('/data/music/idle.mp3')}
    d = SoundDirector(sent.append, music_file=lambda m: m.song,
                      idle_song=lambda: idle['song'],
                      complete_music_file=lambda m: m.finish)
    d.sent, d.idle = sent, idle
    return d


def test_the_options_song_plays_when_the_station_starts(director):
    director.station_started()
    assert director.sent == ['/data/music/idle.mp3']


def test_a_mission_plays_its_own_song(director):
    director.mission_opened(Mission(Path('/data/missions/a/music/theme.mp3')))
    assert director.sent[-1] == '/data/missions/a/music/theme.mp3'


def test_a_mission_with_no_song_is_silent(director):
    director.mission_opened(Mission(None))
    assert director.sent[-1] == ''


def test_closing_a_mission_goes_back_to_the_options_song(director):
    director.mission_opened(Mission(Path('/x.mp3')))
    director.mission_closed()
    assert director.sent[-1] == '/data/music/idle.mp3'


def test_a_new_options_song_plays_at_once_between_missions(director):
    director.station_started()
    director.idle['song'] = Path('/data/music/new.mp3')
    director.idle_changed()
    assert director.sent[-1] == '/data/music/new.mp3'


def test_a_new_options_song_waits_while_a_mission_is_open(director):
    director.mission_opened(Mission(Path('/x.mp3')))
    director.idle['song'] = Path('/data/music/new.mp3')
    director.idle_changed()
    assert director.sent[-1] == '/x.mp3'
    director.mission_closed()
    assert director.sent[-1] == '/data/music/new.mp3'


def test_no_options_song_is_silence(director):
    director.idle['song'] = None
    director.station_started()
    assert director.sent == ['']


def test_the_finish_song_plays_at_mission_accomplished(director):
    mission = Mission(Path('/m/theme.mp3'), finish=Path('/m/hooray.mp3'))
    director.mission_opened(mission)
    director.mission_completed(mission)
    assert director.sent == ['/m/theme.mp3', '/m/hooray.mp3']


def test_with_no_finish_song_the_missions_own_is_sent_again_not_silence(director):
    mission = Mission(Path('/m/theme.mp3'))
    director.mission_opened(mission)
    director.mission_completed(mission)
    assert director.sent == ['/m/theme.mp3', '/m/theme.mp3']


def test_a_silent_mission_with_no_finish_song_stays_silent(director):
    director.mission_opened(Mission())
    director.mission_completed(Mission())
    assert director.sent == ['', '']


def test_closing_after_the_finish_goes_back_to_the_options_song(director):
    mission = Mission(Path('/m/theme.mp3'), finish=Path('/m/hooray.mp3'))
    director.mission_opened(mission)
    director.mission_completed(mission)
    director.mission_closed()
    assert director.sent[-1] == '/data/music/idle.mp3'


def test_a_new_options_song_waits_on_the_finished_page_too(director):
    mission = Mission(finish=Path('/m/hooray.mp3'))
    director.mission_opened(mission)
    director.mission_completed(mission)
    director.idle['song'] = Path('/data/music/new.mp3')
    director.idle_changed()
    assert director.sent[-1] == '/m/hooray.mp3'


def test_a_director_made_without_finish_songs_keeps_the_missions_own():
    sent = []
    d = SoundDirector(sent.append, music_file=lambda m: m.song, idle_song=lambda: None)
    mission = Mission(Path('/m/theme.mp3'), finish=Path('/m/hooray.mp3'))
    d.mission_opened(mission)
    d.mission_completed(mission)
    assert sent == ['/m/theme.mp3', '/m/theme.mp3']


# --- the voice ------------------------------------------------------------------

class FakeSpeechd:
    """Enough of the speechd module for SystemVoice, recording every call."""

    class CallbackType:
        END = 'end'
        CANCEL = 'cancel'

    class SSIPError(Exception):
        pass

    def __init__(self):
        self.clients = []
        self.fail_next_speak = False
        fake = self

        class SSIPClient:
            def __init__(self, name):
                self.name = name
                self.calls = []
                self.callbacks = []
                fake.clients.append(self)

            def set_language(self, language):
                self.calls.append(('language', language))

            def set_rate(self, rate):
                self.calls.append(('rate', rate))

            def set_volume(self, volume):
                self.calls.append(('volume', volume))

            def cancel(self):
                self.calls.append(('cancel',))

            def speak(self, text, callback=None, event_types=None):
                if fake.fail_next_speak:
                    fake.fail_next_speak = False
                    raise fake.SSIPError('connection lost')
                self.calls.append(('speak', text))
                self.callbacks.append(callback)

            def close(self):
                self.calls.append(('close',))

        self.SSIPClient = SSIPClient


@pytest.fixture
def speechd():
    return FakeSpeechd()


def make_voice(speechd):
    from arm_station.sound.voice import SystemVoice
    return SystemVoice(language='en-us', rate=-15, volume=80, speechd=speechd)


def test_the_voice_is_set_up_slow_and_english(speechd):
    make_voice(speechd)
    assert speechd.clients[0].calls == [('language', 'en-us'), ('rate', -15), ('volume', 80)]


def test_a_new_page_cuts_off_the_old_one(speechd):
    voice = make_voice(speechd)
    voice.say('page one')
    voice.say('page two')
    calls = speechd.clients[0].calls[3:]
    assert calls == [('cancel',), ('speak', 'page one'), ('cancel',), ('speak', 'page two')]


def test_the_voice_is_busy_until_it_says_it_finished(speechd):
    voice = make_voice(speechd)
    voice.say('hello')
    assert voice.busy
    speechd.clients[0].callbacks[-1](FakeSpeechd.CallbackType.END)
    assert not voice.busy


def test_the_old_pages_cancel_does_not_end_the_new_one(speechd):
    voice = make_voice(speechd)
    voice.say('page one')
    voice.say('page two')
    speechd.clients[0].callbacks[0](FakeSpeechd.CallbackType.CANCEL)
    assert voice.busy, 'page one being cancelled ended page two'


def test_stop_cancels_and_is_not_busy(speechd):
    voice = make_voice(speechd)
    voice.say('hello')
    voice.stop()
    assert not voice.busy and speechd.clients[0].calls[-1] == ('cancel',)


def test_a_lost_connection_is_made_again_once(speechd):
    voice = make_voice(speechd)
    speechd.fail_next_speak = True
    voice.say('hello')
    assert len(speechd.clients) == 2
    assert ('speak', 'hello') in speechd.clients[1].calls


# --- the music player, through GStreamer into a fakesink -------------------------

@pytest.fixture(scope='module')
def gst():
    pytest.importorskip('gi')
    from arm_station.sound import music
    return music.Gst


@pytest.fixture
def wav(tmp_path, gst):
    """A 0.23 s tone, made by GStreamer itself so it surely decodes."""
    path = tmp_path / 'tone.wav'
    pipeline = gst.parse_launch(
        f'audiotestsrc num-buffers=10 ! audioconvert ! wavenc ! filesink location={path}')
    pipeline.set_state(gst.State.PLAYING)
    pipeline.get_bus().timed_pop_filtered(5 * gst.SECOND,
                                          gst.MessageType.EOS | gst.MessageType.ERROR)
    pipeline.set_state(gst.State.NULL)
    assert path.stat().st_size > 1000
    return path


def player(gst):
    from arm_station.sound.music import MusicPlayer
    sink = gst.ElementFactory.make('fakesink', None)
    sink.set_property('sync', True)     # in real time, as a sound card takes it
    return MusicPlayer(sink=sink)


def run(p, seconds):
    """Poll `p` for `seconds`. Returns (problems, times the song started over)."""
    problems, laps, last = [], 0, -1.0
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        problems += p.poll()
        position = p.position_s()
        if position is not None:
            if position + 0.05 < last:
                laps += 1
            last = position
        time.sleep(0.02)
    return problems, laps


def test_a_song_plays_over_and_over(gst, wav):
    p = player(gst)
    try:
        p.play(wav)
        problems, laps = run(p, 1.0)
        assert problems == []
        assert laps >= 2, f'a 0.23 s song started over {laps} times in 1 s'
    finally:
        p.close()


def test_the_same_song_again_is_not_started_over(gst, wav):
    p = player(gst)
    try:
        p.play(wav)
        run(p, 0.15)
        before = p.position_s()
        p.play(str(wav))
        assert p.position_s() >= before
    finally:
        p.close()


def test_silence_stops_it(gst, wav):
    p = player(gst)
    try:
        p.play(wav)
        run(p, 0.1)
        p.play(None)
        assert p.position_s() is None and p.path is None
    finally:
        p.close()


def test_a_file_that_will_not_play_is_said_and_silenced(gst, tmp_path):
    junk = song(tmp_path, 'junk.mp3', head=b'ID3' + b'\x00' * 9, size=4000)
    p = player(gst)
    try:
        p.play(junk)
        problems, _ = run(p, 1.0)
        assert problems and 'junk.mp3' in problems[0]
        assert p.path is None
    finally:
        p.close()


def test_the_volume_is_the_players_own(gst):
    p = player(gst)
    p.set_volume(0.25)
    assert p.volume == 0.25
    p.close()


def test_the_level_is_a_gain_in_the_pipeline_never_the_streams_volume(gst):
    """WirePlumber remembers a stream's volume by name and puts it on the
    next stream of that name: set there, the music's duck reached the voice
    (2026-10-13). playbin's own volume is the stream's, so it stays 1.0."""
    p = player(gst)
    try:
        p.set_volume(0.1)
        assert p._gain.get_property('volume') == pytest.approx(0.1)
        assert p._bin.get_property('volume') == 1.0
        assert p._bin.get_property('audio-filter') is p._gain
    finally:
        p.close()


def test_the_music_and_the_voice_have_their_own_stream_names(gst):
    from arm_station.sound import music
    assert music.MUSIC_STREAM != music.VOICE_STREAM
    # The name both once shared still has a remembered volume (0.5).
    assert 'Arm station music' not in (music.MUSIC_STREAM, music.VOICE_STREAM)
    sink = music.station_sink(music.VOICE_STREAM)
    if sink is None:
        pytest.skip('no pulsesink here')
    assert sink.get_property('client-name') == music.VOICE_STREAM


def test_the_music_player_names_its_own_stream(gst):
    from arm_station.sound import music
    if music.station_sink(music.MUSIC_STREAM) is None:
        pytest.skip('no pulsesink here')
    p = music.MusicPlayer()
    try:
        assert p._bin.get_property('audio-sink').get_property('client-name') == music.MUSIC_STREAM
    finally:
        p.close()


# --- the node --------------------------------------------------------------------

class FakeMusic:
    def __init__(self):
        self.path = None
        self.volume = 1.0
        self.played = []
        self.problems = []

    def play(self, path):
        self.path = str(path) if path else None
        self.played.append(self.path)

    def set_volume(self, volume):
        self.volume = volume

    def poll(self):
        problems, self.problems = self.problems, []
        return problems

    def close(self):
        self.path = None


class FakeVoice:
    dead = False

    def __init__(self):
        self.busy = False
        self.said = []
        self.stopped = 0
        self.gains = []

    def set_gain(self, share):
        self.gains.append(share)

    def say(self, text):
        self.said.append(text)
        self.busy = True

    def stop(self):
        self.stopped += 1
        self.busy = False

    def poll(self):
        return []

    def close(self):
        pass


@pytest.fixture
def ros():
    rclpy.init(domain_id=TEST_DOMAIN)
    yield
    if rclpy.ok():
        rclpy.shutdown()


@pytest.fixture
def node(ros, tmp_path):
    from arm_station.sound.node import SoundNode
    # level and music_muted: the station's normal levels, never the real
    # ~/.config's volume or music mute.
    n = SoundNode(music=FakeMusic(), voice=FakeVoice(), root=tmp_path / 'data', level=1.0,
                  music_muted=False)
    yield n
    n.stop()
    n.destroy_node()


def test_a_node_with_a_voice_is_ready(node):
    assert node._state == state.READY


def test_a_node_without_a_voice_says_so(ros, tmp_path, monkeypatch):
    from arm_station.sound.node import SoundNode
    monkeypatch.setattr(SoundNode, '_open_voice', lambda self: None)
    n = SoundNode(music=FakeMusic(), root=tmp_path, level=1.0, music_muted=False)
    try:
        assert n._state == state.NO_VOICE
        n._on_say(String(data='hello'))
        assert n._state == state.NO_VOICE
    finally:
        n.destroy_node()


def test_a_song_in_the_data_folder_plays(node, tmp_path):
    added = library.add_song(song(tmp_path), tmp_path / 'data')
    node._on_music(String(data=str(added)))
    assert node._music.path == str(added)


def test_a_song_outside_the_data_folder_is_refused(node, tmp_path):
    node._on_music(String(data=str(song(tmp_path, 'outside.mp3'))))
    assert node._music.path is None


def test_an_empty_song_is_silence(node, tmp_path):
    added = library.add_song(song(tmp_path), tmp_path / 'data')
    node._on_music(String(data=str(added)))
    node._on_music(String(data=''))
    assert node._music.played[-1] is None


def test_reading_turns_the_music_down_and_says_speaking(node):
    node._on_say(String(data='Step 1 of 2.\nReach out.'))
    assert node._voice.said == ['Step 1 of 2.\nReach out.']
    assert node._music.volume == DUCK_VOLUME
    assert node._state == state.SPEAKING


def test_the_music_starts_at_its_own_level_not_the_songs(node):
    assert node._music.volume == MUSIC_VOLUME


def test_the_music_sits_under_the_voice_always_and_well_under_it_while_it_reads():
    """The levels measured 2026-10-13 (docs/sound.md section 7): the
    operator's loudest song, median while sounding, and Piper's speech.
    With the music at full level, ducking left the voice quieter than the
    music had been, and the operator heard both dim."""
    import math
    loudest_song_dbfs, voice_dbfs = -15.4, -19.3
    def db(gain):
        return 20 * math.log10(gain)
    assert loudest_song_dbfs + db(MUSIC_VOLUME) < voice_dbfs
    assert loudest_song_dbfs + db(DUCK_VOLUME) <= voice_dbfs - 12


def test_when_the_voice_finishes_the_music_comes_back(node):
    node._on_say(String(data='hello'))
    node._voice.busy = False
    node._tick()
    assert node._music.volume == MUSIC_VOLUME and node._state == state.READY


def test_stop_stops_the_voice_and_brings_the_music_back(node):
    node._on_say(String(data='hello'))
    node._on_stop(Empty())
    assert node._voice.stopped == 1
    assert node._music.volume == MUSIC_VOLUME and node._state == state.READY


def test_a_voice_that_never_says_it_finished_is_stopped_in_time(node):
    node._on_say(String(data='hello'))
    node._deadline = time.monotonic() - 1
    node._tick()
    assert node._voice.stopped == 1 and node._state == state.READY


def test_the_time_limit_grows_with_the_words(node):
    from arm_station.sound.node import SPEECH_LIMIT_PER_CHAR_S, SPEECH_LIMIT_S
    node._on_say(String(data='x' * 100))
    left = node._deadline - time.monotonic()
    assert left == pytest.approx(SPEECH_LIMIT_S + 100 * SPEECH_LIMIT_PER_CHAR_S, abs=0.5)


def test_nothing_to_read_reads_nothing(node):
    node._on_say(String(data='   '))
    assert node._voice.said == [] and node._state == state.READY


def test_a_voice_that_fails_leaves_the_station_ready(node):
    def broken(_text):
        raise RuntimeError('no speech-dispatcher')
    node._voice.say = broken
    node._on_say(String(data='hello'))
    assert node._state == state.READY and node._music.volume == MUSIC_VOLUME


def test_music_problems_are_emptied_each_tick(node):
    node._music.problems = ['junk.mp3: could not decode']
    node._tick()
    assert node._music.problems == []


def test_the_song_is_latched_and_the_requests_are_not():
    from arm_station.sound.node import LATCHED, REQUEST
    assert LATCHED.durability == DurabilityPolicy.TRANSIENT_LOCAL
    assert LATCHED.reliability == ReliabilityPolicy.RELIABLE
    assert REQUEST.durability != DurabilityPolicy.TRANSIENT_LOCAL


def test_the_sound_entry_point_exists():
    text = (Path(__file__).resolve().parents[1] / 'setup.py').read_text(encoding='utf-8')
    assert "'sound = arm_station.sound.node:main'" in text


def test_every_state_code_is_one_word():
    assert all(code.isupper() and ' ' not in code for code in state.STATES)
    assert set(state.VOICE_STATES) <= set(state.STATES)


def test_gstreamer_first_does_not_break_ros_in_the_same_process(tmp_path):
    """music.py makes the C++ runtime's unwinder global before GStreamer loads.

    Without that, GStreamer's libunwind takes over exception handling and the
    first rclpy Node made after it aborts the process (2026-10-13, 3 of 3;
    docs/sound.md section 5). In a child process, so a regression fails this
    test rather than killing the whole suite.
    """
    import subprocess
    import sys
    script = tmp_path / 'order.py'
    script.write_text(
        'import sys\n'
        f'sys.path.insert(0, {str(Path(__file__).resolve().parents[1])!r})\n'
        # The order that aborted: rclpy imported, GStreamer started, and
        # only then the first Node. GStreamer before rclpy did not.
        'import rclpy\n'
        'from rclpy.node import Node\n'
        'from arm_station.sound.music import Gst\n'
        f'rclpy.init(domain_id={TEST_DOMAIN})\n'
        "Node('after_gstreamer').destroy_node()\n"
        'rclpy.shutdown()\n'
        "print('NODE MADE')\n")
    done = subprocess.run([sys.executable, str(script)], capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 0 and 'NODE MADE' in done.stdout, done.stderr[-2000:]
