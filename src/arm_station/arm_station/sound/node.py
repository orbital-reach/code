"""The sound node: plays the station's music and reads mission pages aloud.

    ros2 run arm_station sound

The GUI never touches hardware (contracts invariant 5), so it publishes what
should be heard and this node owns the sound output. D-033 in
docs/station-decisions.md has the reasoning; docs/sound.md how to test it.
Everything plays to the machine's default output: the headphone jack when
something is plugged into it, the speaker when not.

**The music topic is latched, the speech topics are not.** "This song
should be playing" is state, like the lights' scene: it stays true until
replaced, and a restarted node must pick it up again. A page to read is a
request: replayed to a restarted node, it would read a page nobody asked
for, perhaps not the one on screen.

/station/sound/state is one code from sound/state.py. The music plays below
the voice's level all the time, and drops further (ducks) while it reads.

**The voice is Piper where it is installed** (scripts/install_voice.sh),
else espeak; voice.py says how one is chosen. If Piper's helper dies, the
node reads with espeak from then on rather than going quiet.
"""

import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Empty, String

from arm_station.missions.store import data_root
from arm_station.sound import library, state
from arm_station.sound.voice import (DEFAULT_LANGUAGE, DEFAULT_LENGTH_SCALE,
                                    DEFAULT_PIPER_VOICE, DEFAULT_RATE,
                                    DEFAULT_SENTENCE_SILENCE_S, DEFAULT_VOLUME, ESPEAK,
                                    piper_files, read_voice_choice)

LATCHED = QoSProfile(depth=1,
                     durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)

# Requests are volatile, never latched: see the module docstring.
REQUEST = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)

MUSIC_TOPIC = '/station/sound/music'
SAY_TOPIC = '/station/sound/say'
STOP_TOPIC = '/station/sound/stop'
STATE_TOPIC = '/station/sound/state'

# The music's level, as a share of the song as recorded: always, and while
# the voice reads. From levels measured 2026-10-13 (docs/sound.md section
# 7), median over 0.4 s while sounding: the operator's two songs at -16.2
# and -15.4 dBFS, Piper's speech at -19.3, which cannot be raised (its
# peaks are at full scale). With the music at full level, ducking it left
# a voice quieter than the music had been, and the operator heard both
# dim. At half (-6 dB) the songs sit under the voice; at a tenth (-20 dB)
# about 17 dB under it while it reads, a usual gap under narration.
# Parameters music_volume and duck_volume; test_sound.py holds the
# relation to the measurements.
MUSIC_VOLUME = 0.5
DUCK_VOLUME = 0.1

# How often the music's errors and the voice's end are looked for.
TICK_S = 0.1

# SPEAKING ends on the voice's own word, or after this long at the latest:
# speechd can lose that word (voice.py). 10 s plus 0.15 s a character is
# slower than any voice reads (ESTIMATED), so it never cuts one short.
SPEECH_LIMIT_S = 10.0
SPEECH_LIMIT_PER_CHAR_S = 0.15


class SoundNode(Node):

    def __init__(self, music=None, voice=None, root=None):
        """`music` and `voice` replace the real player and voice; the tests'
        record instead of making a sound. `root` is the data folder."""
        super().__init__('sound')
        # Which voice: '' means ~/.config/arm_station/voice, else the default.
        self._voice_name = str(self.declare_parameter('voice', '').value)
        self._language = self.declare_parameter('speech_language', DEFAULT_LANGUAGE).value
        self._rate = int(self.declare_parameter('speech_rate', DEFAULT_RATE).value)
        self._volume = int(self.declare_parameter('speech_volume', DEFAULT_VOLUME).value)
        self._length_scale = float(
            self.declare_parameter('piper_length_scale', DEFAULT_LENGTH_SCALE).value)
        self._sentence_silence = float(
            self.declare_parameter('piper_sentence_silence', DEFAULT_SENTENCE_SILENCE_S).value)
        self._level = float(self.declare_parameter('music_volume', MUSIC_VOLUME).value)
        self._duck = float(self.declare_parameter('duck_volume', DUCK_VOLUME).value)
        self._root = root or data_root()
        self._pub = self.create_publisher(String, STATE_TOPIC, LATCHED)
        self._state = None
        self._deadline = None

        self._music = music if music is not None else self._open_music()
        if self._music is not None:
            self._music.set_volume(self._level)
        self._voice = voice if voice is not None else self._open_voice()
        self._report(state.READY if self._voice is not None else state.NO_VOICE)

        self.create_subscription(String, MUSIC_TOPIC, self._on_music, LATCHED)
        self.create_subscription(String, SAY_TOPIC, self._on_say, REQUEST)
        self.create_subscription(Empty, STOP_TOPIC, self._on_stop, REQUEST)
        self.create_timer(TICK_S, self._tick)

    def _open_music(self):
        try:
            from arm_station.sound.music import MusicPlayer
            return MusicPlayer()
        except (ImportError, ValueError, RuntimeError) as error:
            self.get_logger().warning(f'no music: GStreamer could not start ({error})')
            return None

    def _open_voice(self):
        """Piper if it is chosen (or nothing is) and installed; else espeak."""
        chosen = self._voice_name or read_voice_choice()
        name = chosen or DEFAULT_PIPER_VOICE
        if name == ESPEAK:
            return self._open_system_voice()
        files = piper_files(name)
        if files is None:
            say = self.get_logger().warning if chosen else self.get_logger().info
            say(f'voice {name} is not installed (scripts/install_voice.sh); using espeak')
            return self._open_system_voice()
        try:
            from arm_station.sound.voice import PiperVoice
            voice = PiperVoice(*files, length_scale=self._length_scale,
                               sentence_silence_s=self._sentence_silence,
                               volume=(self._volume + 100) / 200)
        except Exception as error:                    # noqa: BLE001 - espeak is the fallback
            self.get_logger().warning(f'voice {name} could not start ({error}); using espeak')
            return self._open_system_voice()
        self.get_logger().info(
            f'voice: Piper {name}, speed {self._length_scale}, '
            f'{self._sentence_silence} s between sentences, volume {self._volume}')
        return voice

    def _open_system_voice(self):
        try:
            from arm_station.sound.voice import SystemVoice
            voice = SystemVoice(language=self._language, rate=self._rate, volume=self._volume)
        except Exception as error:                    # noqa: BLE001 - any failure means no voice
            self.get_logger().warning(f'no voice: speech-dispatcher did not answer ({error})')
            return None
        self.get_logger().info(f'voice: speech-dispatcher, {self._language}, '
                               f'rate {self._rate}, volume {self._volume}')
        return voice

    # --- requests ----------------------------------------------------------

    def _on_music(self, msg) -> None:
        path = msg.data.strip()
        if self._music is None:
            return
        if not path:
            self.get_logger().info('music: none')
            self._music.play(None)
        elif not library.playable(path, self._root):
            self.get_logger().warning(f'music: refused {path}: not a song in {self._root}')
            self._music.play(None)
        else:
            if path != self._music.path:
                self.get_logger().info(f'music: {path}')
            self._music.play(path)

    def _on_say(self, msg) -> None:
        text = msg.data.strip()
        if not text or self._voice is None:
            return
        try:
            self._voice.say(text)
        except Exception as error:                    # noqa: BLE001 - a voice that fails is silence
            self.get_logger().warning(f'voice: could not speak ({error})')
            self._quiet()
            return
        self._deadline = time.monotonic() + SPEECH_LIMIT_S + SPEECH_LIMIT_PER_CHAR_S * len(text)
        if self._music is not None:
            self._music.set_volume(self._duck)
        self._report(state.SPEAKING)

    def _on_stop(self, _msg) -> None:
        if self._voice is not None:
            self._voice.stop()
            self._quiet()

    # --- the clock -----------------------------------------------------------

    def _tick(self) -> None:
        if self._music is not None:
            for problem in self._music.poll():
                self.get_logger().warning(f'music: {problem}')
        if self._voice is not None:
            for problem in self._voice.poll():
                self.get_logger().warning(problem)
            if self._voice.dead:
                self.get_logger().warning('voice: Piper stopped; reading with espeak from now on')
                self._voice.close()
                self._voice = self._open_system_voice()
                self._quiet()
        if self._state != state.SPEAKING:
            return
        if not self._voice.busy:
            self._quiet()
        elif time.monotonic() > self._deadline:
            self.get_logger().warning('voice: no word that it finished; stopping it')
            self._voice.stop()
            self._quiet()

    def _quiet(self) -> None:
        """The voice is done: music back up, buttons back to READY."""
        self._deadline = None
        if self._music is not None:
            self._music.set_volume(self._level)
        self._report(state.READY if self._voice is not None else state.NO_VOICE)

    def _report(self, code: str) -> None:
        if code == self._state:
            return
        self._state = code
        self._pub.publish(String(data=code))

    def stop(self) -> None:
        if self._voice is not None:
            self._voice.close()
        if self._music is not None:
            self._music.close()


def main():
    rclpy.init()
    node = SoundNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.stop()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
