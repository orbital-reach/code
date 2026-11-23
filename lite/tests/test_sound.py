"""
Lite's sound: the station's sound node with pygame playing, and the pages Piper spoke ahead.

To SDL's dummy output (conftest.py): what is asked of the mixer is checked,
not what a speaker gives.
"""

import math
from pathlib import Path
import struct
import subprocess
import sys
import wave

import pytest

from station_lite import sound

WORKSPACE = Path(__file__).resolve().parents[2]


def tone(path: Path, seconds=0.3):
    with wave.open(str(path), 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(22050)
        frames = int(seconds * 22050)
        wav.writeframes(b''.join(struct.pack('<h', int(8000 * math.sin(i / 10)))
                                 for i in range(frames)))
    return path


def test_the_page_key_is_the_piper_helpers_for_the_nodes_settings():
    from arm_station.sound import piper_helper
    from arm_station.sound.voice import DEFAULT_LENGTH_SCALE, DEFAULT_SENTENCE_SILENCE_S
    text = 'Training mission!'
    # What the node's PiperVoice hands the helper on its command line, read back.
    settings = f'{float(str(DEFAULT_LENGTH_SCALE))} {float(str(DEFAULT_SENTENCE_SILENCE_S))}'
    assert sound.page_key('v.onnx', DEFAULT_LENGTH_SCALE, DEFAULT_SENTENCE_SILENCE_S, text) \
        == piper_helper.page_key('v.onnx', settings, text)


def test_music_plays_holds_the_same_song_and_stops(tmp_path):
    music = sound.LiteMusic()
    song = tone(tmp_path / 'song.wav')
    music.play(song)
    assert music.path == str(song) and music.poll() == []
    music.play(song)                    # the same song: left playing
    music.set_volume(2.0)
    assert music.volume == 2.0          # kept as asked; the mixer gets at most 1
    music.play(None)
    assert music.path is None
    music.play(tmp_path / 'missing.ogg')
    assert music.path is None and 'missing.ogg' in music.poll()[0]
    music.close()


def test_a_page_spoken_ahead_is_read_and_one_not_is_said_once(tmp_path):
    voice = sound.CachedVoice('v', 1.1, 0.25, folders=[tmp_path])
    text = 'Pick up the red block.'
    page = tmp_path / sound.page_key('v.onnx', 1.1, 0.25, text)
    page.mkdir()
    tone(page / '000.wav')
    tone(page / '001.wav')
    (page / sound.DONE_MARK).touch()
    voice.say(text)
    assert voice.read == 1 and voice.busy and voice.poll() == []
    voice.stop()
    assert not voice.busy
    voice.say('Not spoken ahead.')
    voice.say('Not spoken ahead.')
    assert voice.read == 1 and not voice.busy
    assert len(voice.poll()) == 1                # said once, not each time


def test_a_half_spoken_page_is_not_read(tmp_path):
    voice = sound.CachedVoice('v', 1.1, 0.25, folders=[tmp_path])
    page = tmp_path / sound.page_key('v.onnx', 1.1, 0.25, 'Half.')
    page.mkdir()
    tone(page / '000.wav')                       # no done mark: cut off while made
    assert voice.page('Half.') is None


def test_every_seed_missions_page_has_been_spoken_ahead():
    """lite/tools/make_voice.py --check: every page LISTEN can send is there."""
    if not sound.VOICE_DIR.is_dir():
        pytest.skip('lite/data/voice is not made here (lite/tools/make_voice.py)')
    done = subprocess.run([sys.executable, str(WORKSPACE / 'lite/tools/make_voice.py'),
                           '--check'], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr[-1000:]
    assert '0 not spoken yet' in done.stdout


def test_the_gripper_is_where_the_arm_says(tmp_path):
    import sim_scenes
    from station_lite import stack
    kinematics = sim_scenes.Kinematics(stack.description('adaptive_gripper'))
    tool = sound.arm_position(kinematics, lambda: {'joint1': 0.0})
    x, y, z = tool()
    assert (x, y, z) == tuple(kinematics.link_pose('tcp', {'joint1': 0.0})[:3, 3])
    assert sound.arm_position(kinematics, dict)() is None
