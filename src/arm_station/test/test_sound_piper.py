"""The natural voice (D-033): Piper's helper, the voice that plays it, the choice.

Nothing here makes a sound and nothing needs Piper installed, except the one
test at the end, which uses the real voice if scripts/install_voice.sh has
run and is skipped if not. The helper is run against a fake `piper` module;
PiperVoice against a fake helper and a fakesink.
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import time

import pytest
import rclpy
from std_msgs.msg import String

from arm_station.sound import state, voice as voice_module
from arm_station.sound.voice import piper_files, read_voice_choice

HELPER = Path(voice_module.__file__).resolve().parent / 'piper_helper.py'
TEST_DOMAIN = 198

# A fake piper: each sentence ends in '.', and is one chunk of 0.1 s of a
# steady tone. Enough for the helper's protocol, cache and WAV writing.
FAKE_PIPER = textwrap.dedent('''
    import array
    class _Chunk:
        sample_rate = 16000
        sample_width = 2
        sample_channels = 1
        def __init__(self):
            self.audio_int16_bytes = array.array('h', [1000] * 1600).tobytes()
    class SynthesisConfig:
        def __init__(self, length_scale=None, **_):
            self.length_scale = length_scale
    class PiperVoice:
        calls = 0
        @staticmethod
        def load(model):
            return PiperVoice()
        def synthesize(self, text, syn_config=None):
            import time
            if 'BROKEN' in text:
                raise RuntimeError('cannot say that')
            for sentence in [s for s in text.split('.') if s.strip()]:
                if 'SLOW' in text:
                    time.sleep(0.1)
                yield _Chunk()
''')


# --- the helper, against a fake piper --------------------------------------------

@pytest.fixture
def helper(tmp_path):
    fake = tmp_path / 'fake_piper'
    (fake / 'piper').mkdir(parents=True)
    (fake / 'piper' / '__init__.py').write_text(FAKE_PIPER)
    env = dict(os.environ, PYTHONPATH=str(fake))
    process = subprocess.Popen(
        [sys.executable, str(HELPER), '--model', str(tmp_path / 'voice.onnx'),
         '--cache', str(tmp_path / 'cache'), '--sentence-silence', '0.5'],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, bufsize=1, env=env)
    process.cache = tmp_path / 'cache'
    yield process
    process.kill()
    process.wait()


def ask(process, number, text):
    process.stdin.write(json.dumps({'id': number, 'text': text}) + '\n')
    process.stdin.flush()
    replies = []
    while True:
        reply = json.loads(process.stdout.readline())
        replies.append(reply)
        if reply.get('done') or 'error' in reply:
            return replies


def test_the_helper_says_when_it_is_ready(helper):
    assert json.loads(helper.stdout.readline()) == {'ready': True}


def test_each_sentence_is_its_own_file_then_done(helper):
    helper.stdout.readline()
    replies = ask(helper, 1, 'Step one of two. Reach out.')
    assert [Path(r['file']).name for r in replies[:-1]] == ['000.wav', '001.wav']
    assert replies[-1] == {'id': 1, 'done': True}


def test_a_sentence_file_has_the_pause_after_it(helper):
    import wave
    helper.stdout.readline()
    first = ask(helper, 1, 'Hello.')[0]['file']
    with wave.open(first) as wav:
        seconds = wav.getnframes() / wav.getframerate()
    assert seconds == pytest.approx(0.1 + 0.5, abs=0.01)


def test_a_page_read_twice_comes_from_the_cache(helper):
    helper.stdout.readline()
    first = ask(helper, 1, 'Hello. Again.')
    second = ask(helper, 2, 'Hello. Again.')
    assert [r.get('file') for r in first[:-1]] == [r.get('file') for r in second[:-1]]
    assert second[-1] == {'id': 2, 'done': True}


def test_a_newer_page_cuts_the_one_being_made(helper):
    helper.stdout.readline()
    helper.stdin.write(json.dumps({'id': 1, 'text': 'SLOW. ' * 20}) + '\n')
    helper.stdin.flush()
    time.sleep(0.25)
    start = time.monotonic()
    replies = ask(helper, 2, 'Short.')
    took = time.monotonic() - start
    old = [r for r in replies if r.get('id') == 1]
    assert replies[-1] == {'id': 2, 'done': True}
    assert len(old) < 20 and {'id': 1, 'done': True} not in old
    assert took < 0.5, f'the new page waited {took:.2f} s for the old one'


def test_a_cut_page_is_made_again_whole_next_time(helper):
    helper.stdout.readline()
    helper.stdin.write(json.dumps({'id': 1, 'text': 'SLOW. ' * 20}) + '\n')
    helper.stdin.flush()
    time.sleep(0.25)
    ask(helper, 2, 'Short.')
    again = ask(helper, 3, 'SLOW. ' * 20)
    assert len([r for r in again if 'file' in r]) == 20


def test_what_cannot_be_said_is_an_error_not_an_exit(helper):
    helper.stdout.readline()
    replies = ask(helper, 1, 'BROKEN.')
    assert 'cannot say that' in replies[-1]['error']
    assert ask(helper, 2, 'Fine.')[-1] == {'id': 2, 'done': True}


def test_junk_on_the_pipe_is_ignored(helper):
    helper.stdout.readline()
    helper.stdin.write('not json\n{"text": "no id"}\n')
    assert ask(helper, 3, 'Fine.')[-1] == {'id': 3, 'done': True}


def test_the_helper_ends_with_its_input(helper):
    helper.stdout.readline()
    helper.stdin.close()
    assert helper.wait(timeout=10) == 0


def test_ctrl_c_is_left_to_the_node(helper):
    """Ctrl+C at the station's terminal reaches the helper too. It must
    not die there with a traceback in the node's log (seen 2026-10-13):
    it ends when the node closes its input."""
    import signal
    helper.stdout.readline()
    helper.send_signal(signal.SIGINT)
    assert ask(helper, 1, 'Still here.')[-1] == {'id': 1, 'done': True}
    helper.stdin.close()
    assert helper.wait(timeout=10) == 0
    assert 'Traceback' not in helper.stderr.read()


def test_the_oldest_pages_are_trimmed_first(tmp_path):
    sys.path.insert(0, str(HELPER.parent))
    try:
        import piper_helper
    finally:
        sys.path.remove(str(HELPER.parent))
    for age, name in enumerate(['old', 'middle', 'new']):
        folder = tmp_path / name
        folder.mkdir()
        (folder / '000.wav').write_bytes(b'x' * 1000)
        os.utime(folder, (1000 + age, 1000 + age))
    piper_helper.trim_cache(tmp_path, limit=2000)
    assert sorted(p.name for p in tmp_path.iterdir()) == ['middle', 'new']


def test_the_helper_imports_nothing_from_the_station():
    """It runs in Piper's venv, where neither ROS nor arm_station exists."""
    text = HELPER.read_text(encoding='utf-8')
    assert 'arm_station' not in text.split('"""', 2)[2]
    assert 'rclpy' not in text


# --- which voice ---------------------------------------------------------------

def test_no_choice_file_is_no_choice(tmp_path):
    assert read_voice_choice(config_home=tmp_path) is None


def test_the_choice_is_one_word(tmp_path):
    (tmp_path / 'arm_station').mkdir()
    (tmp_path / 'arm_station' / 'voice').write_text('en_US-kristin-medium\n')
    assert read_voice_choice(config_home=tmp_path) == 'en_US-kristin-medium'


def test_a_voice_needs_its_venv_its_model_and_its_config(tmp_path):
    (tmp_path / 'venv' / 'bin').mkdir(parents=True)
    (tmp_path / 'voices').mkdir()
    (tmp_path / 'venv' / 'bin' / 'python').write_text('')
    (tmp_path / 'voices' / 'v.onnx').write_text('')
    assert piper_files('v', tmp_path) is None
    (tmp_path / 'voices' / 'v.onnx.json').write_text('{}')
    assert piper_files('v', tmp_path) == (tmp_path / 'venv' / 'bin' / 'python',
                                          tmp_path / 'voices' / 'v.onnx')
    assert piper_files('other', tmp_path) is None


# --- PiperVoice, against a fake helper and a fakesink ------------------------------

FAKE_HELPER = textwrap.dedent('''
    import json, sys, time
    wav, long_wav, pause = sys.argv[1], sys.argv[2], float(sys.argv[3])
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        request = json.loads(line)
        if request["text"] == "die":
            sys.exit(3)
        if request["text"] == "fail":
            print(json.dumps({"id": request["id"], "error": "no"}), flush=True)
            continue
        tone = long_wav if request["text"].startswith("LONG") else wav
        for _ in range(request["text"].count(".")):
            time.sleep(pause)
            print(json.dumps({"id": request["id"], "file": tone}), flush=True)
        print(json.dumps({"id": request["id"], "done": True}), flush=True)
''')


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
    return path


@pytest.fixture
def long_wav(tmp_path, gst):
    """A 1.0 s tone: an old page's sentence, long enough to show if it leaks."""
    path = tmp_path / 'long.wav'
    pipeline = gst.parse_launch(
        f'audiotestsrc num-buffers=43 ! audioconvert ! wavenc ! filesink location={path}')
    pipeline.set_state(gst.State.PLAYING)
    pipeline.get_bus().timed_pop_filtered(5 * gst.SECOND,
                                          gst.MessageType.EOS | gst.MessageType.ERROR)
    pipeline.set_state(gst.State.NULL)
    return path


def piper_voice(gst, tmp_path, wav, pause=0.0, long_wav=None):
    from arm_station.sound.voice import PiperVoice
    script = tmp_path / 'fake_helper.py'
    script.write_text(FAKE_HELPER)
    sink = gst.ElementFactory.make('fakesink', None)
    sink.set_property('sync', True)
    return PiperVoice(None, None, sink=sink,
                      command=[sys.executable, str(script), str(wav), str(long_wav or wav),
                               str(pause)])


def until(voice, done, seconds=5.0):
    """Poll `voice` like the node's tick until `done()`. Returns (done, problems)."""
    problems = []
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        problems += voice.poll()
        if done():
            return True, problems
        time.sleep(0.02)
    return False, problems


def test_a_page_plays_every_sentence_then_is_not_busy(gst, tmp_path, wav):
    voice = piper_voice(gst, tmp_path, wav)
    try:
        start = time.monotonic()
        voice.say('One. Two. Three.')
        assert voice.busy
        finished, problems = until(voice, lambda: not voice.busy)
        took = time.monotonic() - start
        assert finished and problems == []
        assert took >= 3 * 0.23 - 0.05, f'three 0.23 s sentences ended in {took:.2f} s'
    finally:
        voice.close()


def test_sentences_that_arrive_late_still_all_play(gst, tmp_path, wav):
    """The helper slower than the speech: each sentence ends before the next
    arrives, and the next must still be started when it does."""
    voice = piper_voice(gst, tmp_path, wav, pause=0.4)
    try:
        start = time.monotonic()
        voice.say('One. Two.')
        finished, _ = until(voice, lambda: not voice.busy)
        assert finished and time.monotonic() - start >= 2 * 0.4 + 0.23 - 0.05
    finally:
        voice.close()


def test_a_sentence_that_comes_as_the_last_one_ends_is_still_started(gst, tmp_path, wav):
    """The narrow case: the next sentence arrives after the last one has
    ended but before the node's tick has seen it end. Nothing is polled
    until both have happened, so only the tick can start it."""
    voice = piper_voice(gst, tmp_path, wav, pause=0.4)
    try:
        voice.say('One. Two.')
        time.sleep(0.4 + 0.23 + 0.4 + 0.1)     # one played out, two arrived
        finished, _ = until(voice, lambda: not voice.busy, seconds=2.0)
        assert finished, 'the second sentence was never started'
    finally:
        voice.close()


def test_stop_is_quiet_at_once(gst, tmp_path, wav):
    voice = piper_voice(gst, tmp_path, wav, pause=0.1)
    try:
        voice.say('One. Two. Three. Four. Five. Six.')
        until(voice, lambda: False, seconds=0.25)
        voice.stop()
        assert not voice.busy
        until(voice, lambda: False, seconds=0.6)   # the rest of the page arrives
        assert not voice.busy and not voice._playing, 'a stopped page came back'
    finally:
        voice.close()


def test_a_new_page_is_not_padded_by_the_old_one(gst, tmp_path, wav, long_wav, monkeypatch):
    """The old page's sentences keep arriving after the new page starts.
    None may play: what plays is recorded as it is handed to playbin."""
    voice = piper_voice(gst, tmp_path, wav, pause=0.1, long_wav=long_wav)
    played = []
    real = voice._gst.filename_to_uri
    monkeypatch.setattr(voice._gst, 'filename_to_uri',
                        lambda path: played.append(path) or real(path))
    try:
        voice.say('LONG. One. Two. Three. Four. Five.')
        until(voice, lambda: False, seconds=0.15)
        played.clear()
        voice.say('A. B.')
        finished, _ = until(voice, lambda: not voice.busy, seconds=5.0)
        assert finished
        assert played == [str(wav), str(wav)], played
    finally:
        voice.close()


def test_an_old_sentences_end_does_not_cut_the_next_page(gst, tmp_path, wav):
    """A sentence ends with nobody polling, then a new page starts: that
    stale end must not move the new page on a sentence."""
    voice = piper_voice(gst, tmp_path, wav)
    try:
        voice.say('Old.')
        time.sleep(0.6)                        # it ended; its end is unread
        start = time.monotonic()
        voice.say('One. Two. Three.')
        finished, _ = until(voice, lambda: not voice.busy)
        took = time.monotonic() - start
        assert finished and took >= 3 * 0.23 - 0.05, f'three sentences took {took:.2f} s'
    finally:
        voice.close()


def test_what_piper_cannot_say_is_reported_and_ends_the_page(gst, tmp_path, wav):
    voice = piper_voice(gst, tmp_path, wav)
    try:
        voice.say('fail')
        finished, problems = until(voice, lambda: not voice.busy)
        assert finished and problems == ['Piper: no']
    finally:
        voice.close()


def test_a_helper_that_dies_is_noticed(gst, tmp_path, wav):
    voice = piper_voice(gst, tmp_path, wav)
    try:
        voice.say('die')
        finished, problems = until(voice, lambda: voice.dead)
        assert finished and not voice.busy
        assert 'the Piper helper stopped' in problems
    finally:
        voice.close()


def test_the_voice_level_is_a_gain_never_the_streams_volume(gst, tmp_path, wav):
    voice = piper_voice(gst, tmp_path, wav)
    try:
        assert voice._gain.get_property('volume') == 1.0
        assert voice._bin.get_property('volume') == 1.0
        assert voice._bin.get_property('audio-filter') is voice._gain
    finally:
        voice.close()


def test_the_voice_names_its_own_stream(gst, tmp_path, wav):
    from arm_station.sound import music
    from arm_station.sound.voice import PiperVoice
    if music.station_sink(music.VOICE_STREAM) is None:
        pytest.skip('no pulsesink here')
    script = tmp_path / 'fake_helper.py'
    script.write_text(FAKE_HELPER)
    voice = PiperVoice(None, None, volume=0.5,
                       command=[sys.executable, str(script), str(wav), str(wav), '0'])
    try:
        assert voice._bin.get_property('audio-sink').get_property('client-name') == music.VOICE_STREAM
        assert voice._gain.get_property('volume') == 0.5
    finally:
        voice.close()


def test_closing_ends_the_helper(gst, tmp_path, wav):
    voice = piper_voice(gst, tmp_path, wav)
    voice.close()
    assert voice._process.poll() is not None


# --- the node's choice ---------------------------------------------------------------

class FakeMusic:
    path = None
    volume = 1.0

    def play(self, path):
        self.path = path

    def set_volume(self, volume):
        self.volume = volume

    def poll(self):
        return []

    def close(self):
        pass


class RecordingVoice:
    dead = False
    busy = False

    def __init__(self, kind):
        self.kind = kind
        self.closed = False

    def say(self, text):
        self.busy = True

    def stop(self):
        self.busy = False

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
def choose(ros, tmp_path, monkeypatch):
    """Build a SoundNode whose voices are recorded, with `installed` voices."""
    from arm_station.sound import node as node_module

    def build(choice=None, installed=()):
        config = tmp_path / 'config'
        (config / 'arm_station').mkdir(parents=True, exist_ok=True)
        if choice:
            (config / 'arm_station' / 'voice').write_text(choice + '\n')
        monkeypatch.setenv('XDG_CONFIG_HOME', str(config))
        monkeypatch.setattr(node_module, 'piper_files',
                            lambda name: ('py', name) if name in installed else None)
        monkeypatch.setattr(voice_module, 'PiperVoice',
                            lambda python, model, **_: RecordingVoice(f'piper {model}'))
        monkeypatch.setattr(voice_module, 'SystemVoice',
                            lambda **_: RecordingVoice('espeak'))
        n = node_module.SoundNode(music=FakeMusic(), root=tmp_path)
        built.append(n)
        return n
    built = []
    yield build
    for n in built:
        n.destroy_node()


def test_piper_is_the_default_where_it_is_installed(choose):
    from arm_station.sound.voice import DEFAULT_PIPER_VOICE
    n = choose(installed=(DEFAULT_PIPER_VOICE,))
    assert n._voice.kind == f'piper {DEFAULT_PIPER_VOICE}'


def test_espeak_where_piper_is_not_installed(choose):
    assert choose()._voice.kind == 'espeak'


def test_the_choice_file_picks_the_voice(choose):
    n = choose(choice='en_US-kristin-medium', installed=('en_US-kristin-medium',))
    assert n._voice.kind == 'piper en_US-kristin-medium'


def test_espeak_can_be_chosen_over_piper(choose):
    from arm_station.sound.voice import DEFAULT_PIPER_VOICE
    assert choose(choice='espeak', installed=(DEFAULT_PIPER_VOICE,))._voice.kind == 'espeak'


def test_a_chosen_voice_that_is_missing_falls_back_to_espeak(choose):
    assert choose(choice='en_US-nobody-medium')._voice.kind == 'espeak'


def test_a_dead_piper_is_replaced_by_espeak(choose):
    from arm_station.sound.voice import DEFAULT_PIPER_VOICE
    n = choose(installed=(DEFAULT_PIPER_VOICE,))
    piper = n._voice
    n._on_say(String(data='hello'))
    piper.dead = True
    n._tick()
    assert piper.closed and n._voice.kind == 'espeak'
    assert n._state == state.READY


# --- the real thing, where it is installed ----------------------------------------

def test_the_installed_default_voice_makes_speech():
    """Skipped unless scripts/install_voice.sh has run on this machine."""
    from arm_station.sound.voice import DEFAULT_PIPER_VOICE
    files = piper_files(DEFAULT_PIPER_VOICE)
    if files is None:
        pytest.skip(f'{DEFAULT_PIPER_VOICE} is not installed here')
    import tempfile
    import wave
    python, model = files
    with tempfile.TemporaryDirectory() as cache:
        process = subprocess.Popen([str(python), str(HELPER), '--model', str(model),
                                    '--cache', cache], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, text=True, bufsize=1)
        try:
            assert json.loads(process.stdout.readline()) == {'ready': True}
            replies = ask(process, 1, 'Step one of two. Reach out.')
            assert replies[-1] == {'id': 1, 'done': True}
            with wave.open(replies[0]['file']) as first:
                assert first.getnframes() / first.getframerate() > 0.5
        finally:
            process.stdin.close()
            process.wait(timeout=10)
