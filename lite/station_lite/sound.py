"""
Sound in Station Lite: the station's own sound node, with pygame playing it. D-069.

On the station, arm_station's `sound/node.py` (SoundNode) plays the
missions' music, reads their pages aloud (LISTEN), and sounds teachers'
objects, through GStreamer, with Piper for the voice. Lite runs that same
node, with every rule of it (the music under the voice and ducking while it
reads, the station's volume, muting, the state codes the GUI draws LISTEN
from), and hands it its players through the arguments its own tests use:

    music=LiteMusic()      pygame's mixer.music, in GStreamer's place:
                           pygame carries its own decoders, so a laptop's
                           codecs do not matter (s3)
    voice=CachedVoice()    the pages Piper spoke ahead, played: nothing
                           about speech runs on the laptop (s3). A page is
                           found by the key Piper's helper files it under
                           (sound/piper_helper.py, `page_key`), so a page
                           spoken by lite/tools/make_voice.py, with the
                           station's own helper, voice and settings, is the
                           page the node asks for. A page not spoken ahead
                           (a teacher's new mission) is not read: said once
                           in the log, never an error in front of children.
    objects=NoObjectSounds()   not yet: a teacher's objects make no sound
                           in Lite (s7). Passed so the node never reaches
                           for GStreamer, which this Linux machine has and a
                           laptop will not.
    arm=a function         where the gripper is, from the arm's own joints,
                           in place of the node's tf listener

Not run on Windows yet, nor on a speaker: the tests play to SDL's dummy
output and check what was asked of it.
"""

import os
from pathlib import Path
import wave

os.environ.setdefault('PYGAME_HIDE_SUPPORT_PROMPT', '1')

LITE = Path(__file__).resolve().parents[1]
VOICE_DIR = LITE / 'data' / 'voice'       # made by lite/tools/make_voice.py
DONE_MARK = 'done'                       # piper_helper's mark of a whole page


def _mixer():
    """pygame's mixer, started once; None where there is no sound output."""
    import pygame
    if not pygame.mixer.get_init():
        try:
            pygame.mixer.init()
        except pygame.error:
            return None
    return pygame.mixer


class LiteMusic:
    """MusicPlayer's calls (sound/music.py), on pygame's mixer.music."""

    def __init__(self):
        self.path = None
        self.volume = 1.0
        self._problems = []

    def play(self, path) -> None:
        """`path` on a loop from its start; None is silence; the same song is left playing."""
        path = str(path) if path else None
        if path == self.path:
            return
        mixer = _mixer()
        self.path = path
        if mixer is None:
            return
        mixer.music.stop()
        if path is None:
            return
        try:
            mixer.music.load(path)
            mixer.music.set_volume(min(max(self.volume, 0.0), 1.0))
            mixer.music.play(loops=-1)
        except Exception as error:      # noqa: BLE001 - pygame's errors are many
            self._problems.append(f'{Path(path).name}: {error}')
            self.path = None

    def set_volume(self, volume: float) -> None:
        self.volume = float(volume)
        mixer = _mixer()
        if mixer is not None:
            mixer.music.set_volume(min(max(self.volume, 0.0), 1.0))

    def poll(self) -> list:
        problems, self._problems = self._problems, []
        return problems

    def close(self) -> None:
        mixer = _mixer()
        if mixer is not None:
            mixer.music.stop()


def page_key(model_name: str, length_scale: float, sentence_silence: float, text: str) -> str:
    """The folder Piper's helper files a page under, as the node's PiperVoice asks it."""
    from arm_station.sound.piper_helper import page_key as helper_key
    return helper_key(model_name, f'{length_scale} {sentence_silence}', text)


class CachedVoice:
    """PiperVoice's calls (sound/voice.py), reading pages Piper spoke ahead."""

    def __init__(self, voice, length_scale, sentence_silence, folders=None, volume=1.0):
        self.model_name = f'{voice}.onnx'
        self.length_scale, self.sentence_silence = length_scale, sentence_silence
        self.folders = [Path(f) for f in (folders if folders is not None else (VOICE_DIR,))]
        self.dead = False
        self._gain = float(volume)
        self._queue = []
        self._channel = None
        self._problems = []
        self._unspoken = set()
        self.read = 0                    # pages begun, for tests and the log

    @property
    def busy(self) -> bool:
        return bool(self._queue) or (self._channel is not None and self._channel.get_busy())

    def page(self, text: str):
        """The folder holding `text` spoken whole, or None."""
        key = page_key(self.model_name, self.length_scale, self.sentence_silence, text)
        for folder in self.folders:
            if (folder / key / DONE_MARK).exists():
                return folder / key
        return None

    def say(self, text: str) -> None:
        self.stop()
        folder = self.page(text)
        if folder is None:
            if text not in self._unspoken:
                self._unspoken.add(text)
                self._problems.append(f'not spoken ahead, not read: {text[:60]!r}')
            return
        self._queue = sorted(folder.glob('*.wav'))
        self.read += 1
        self._play_next()

    def _play_next(self) -> None:
        mixer = _mixer()
        if mixer is None or not self._queue:
            self._queue = [] if mixer is None else self._queue
            return
        sound = mixer.Sound(str(self._queue.pop(0)))
        self._channel = sound.play()
        if self._channel is not None:
            self._channel.set_volume(min(max(self._gain, 0.0), 1.0))

    def set_gain(self, share: float) -> None:
        self._gain = float(share)
        if self._channel is not None:
            self._channel.set_volume(min(max(self._gain, 0.0), 1.0))

    def stop(self) -> None:
        self._queue = []
        if self._channel is not None:
            self._channel.stop()
            self._channel = None

    def poll(self) -> list:
        """Go on to the page's next sentence when one ends; what went wrong since last."""
        if self._queue and (self._channel is None or not self._channel.get_busy()):
            self._play_next()
        problems, self._problems = self._problems, []
        return problems

    def close(self) -> None:
        self.stop()


class NoObjectSounds:
    """ObjectSoundPlayer's calls (sound/object_player.py), playing nothing yet."""

    voices = {}
    static = None
    card_sounding = False

    def apply(self, mix, sounds, master=1.0) -> list:
        return []

    def poll(self) -> list:
        return []

    def close(self) -> None:
        pass


def arm_position(kinematics, positions):
    """A function giving the gripper's (x, y, z) in base_link, from the arm's joints."""
    def tool():
        where = positions()
        if not where or not kinematics.has_link('tcp'):
            return None
        x, y, z = kinematics.link_pose('tcp', where)[:3, 3]
        return (float(x), float(y), float(z))
    return tool


def wav_seconds(path) -> float:
    with wave.open(str(path)) as wav:
        return wav.getnframes() / float(wav.getframerate())


def make_sound_node(description: str, positions, config_home=None):
    """The station's SoundNode, with Lite's players (this module's docstring)."""
    import sim_scenes
    from arm_station.sound.node import SoundNode
    from arm_station.sound.voice import (DEFAULT_LENGTH_SCALE, DEFAULT_PIPER_VOICE,
                                         DEFAULT_SENTENCE_SILENCE_S, read_voice_choice)
    from arm_station.sound.voice import speech_cache
    voice = CachedVoice(read_voice_choice(config_home) or DEFAULT_PIPER_VOICE,
                        DEFAULT_LENGTH_SCALE, DEFAULT_SENTENCE_SILENCE_S,
                        folders=(VOICE_DIR, speech_cache()))
    return SoundNode(music=LiteMusic(), voice=voice, objects=NoObjectSounds(),
                     arm=arm_position(sim_scenes.Kinematics(description), positions))
