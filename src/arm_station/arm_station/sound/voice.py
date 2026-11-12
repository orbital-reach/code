"""The voice that reads a mission page aloud (D-033).

Two voices, one shape: `say`, `stop`, `busy`, `poll` and `close`. The node
does not care which it has.

- **PiperVoice**, natural, the default where scripts/install_voice.sh has run:
  Piper in its own venv under VOICE_HOME, kept loaded in a helper process
  (piper_helper.py), each sentence played as soon as it is made.
- **SystemVoice**, robotic, the fallback everywhere: speech-dispatcher with
  espeak-ng, which Ubuntu's desktop already has for its screen reader.

Which one: the word in ~/.config/arm_station/voice, a Piper voice's name or
`espeak`; with no file, DEFAULT_PIPER_VOICE if it is installed, else espeak.

Both play through PipeWire, so the voice goes wherever the music goes:
headphones when they are in, the speaker when not.

**`busy` follows one utterance at a time.** A new page cuts off the one being
read, and whatever comes back for the old one must not mark the new one
finished, so each utterance carries its number and only the latest one's
news counts. speechd's own client says a callback can arrive before it is
registered (a TODO in its `speak`), in which case it is lost; the node's
time limit is what ends SPEAKING then.
"""

import json
import os
from pathlib import Path
import subprocess
import threading

# --- speech-dispatcher ---
# ESTIMATED: a little slower than espeak's default, for young readers. -100
# to 100, where 0 is the default. Tune by ear with the node's speech_rate.
DEFAULT_RATE = -15
DEFAULT_LANGUAGE = 'en-us'
# -100 to 100. speech-dispatcher's own default is the loudest, 100.
DEFAULT_VOLUME = 100


def speechd_volume(share: float) -> int:
    """speech-dispatcher's -100 to 100 for `share` of full, 0 to 1.

    The inverse of the node's (speech_volume + 100) / 200 for Piper, so the
    node can hand both voices one number. Taken as a straight line, as the
    node already took it; how loud espeak is at each step: not measured.
    """
    share = max(0.0, min(1.0, float(share)))
    return int(round(share * 200 - 100))

# --- Piper ---
ESPEAK = 'espeak'
# Public domain (LJ Speech), trained from scratch: no licence to register.
# The operator's choice by ear from the three samples, 2026-10-13. Cleaner
# than the medium version and ~5x slower to make, which costs 0.14 s to
# the first sentence through the helper against 0.05 s (OptiPlex).
DEFAULT_PIPER_VOICE = 'en_US-ljspeech-high'
# ESTIMATED, both. Piper's speed (above 1 is slower) and a pause after each
# sentence, for young listeners. Tune by ear with the node's parameters.
DEFAULT_LENGTH_SCALE = 1.1
DEFAULT_SENTENCE_SILENCE_S = 0.25
HELPER = Path(__file__).resolve().parent / 'piper_helper.py'
CHOICE_FILE = 'voice'


def voice_home() -> Path:
    """Where install_voice.sh puts Piper's venv and voices."""
    base = os.environ.get('XDG_DATA_HOME') or str(Path.home() / '.local' / 'share')
    return Path(base) / 'arm_station_voice'


def speech_cache() -> Path:
    base = os.environ.get('XDG_CACHE_HOME') or str(Path.home() / '.cache')
    return Path(base) / 'arm_station' / 'speech'


def read_voice_choice(config_home=None):
    """The word in ~/.config/arm_station/voice, or None if there is none."""
    base = config_home or os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config')
    try:
        text = (Path(base) / 'arm_station' / CHOICE_FILE).read_text(encoding='utf-8')
    except OSError:
        return None
    word = text.strip().split('\n')[0].strip() if text.strip() else ''
    return word or None


def piper_files(name, home=None):
    """(the venv's python, the voice's model) if both are there, else None."""
    home = Path(home or voice_home())
    python = home / 'venv' / 'bin' / 'python'
    model = home / 'voices' / f'{name}.onnx'
    if python.is_file() and model.is_file() and model.with_suffix('.onnx.json').is_file():
        return python, model
    return None


class SystemVoice:

    dead = False

    def __init__(self, language=DEFAULT_LANGUAGE, rate=DEFAULT_RATE, volume=DEFAULT_VOLUME,
                 speechd=None):
        """`speechd` replaces the speechd module; the tests' records instead of speaking."""
        if speechd is None:
            import speechd
        self._speechd = speechd
        self._language = language
        self._rate = rate
        self._volume = volume
        self._lock = threading.Lock()
        self._number = 0
        self._busy = False
        self._client = self._connect()

    def _connect(self):
        client = self._speechd.SSIPClient('arm_station')
        client.set_language(self._language)
        client.set_rate(self._rate)
        client.set_volume(self._volume)
        return client

    @property
    def busy(self) -> bool:
        return self._busy

    def say(self, text: str) -> None:
        """Read `text`, cutting off whatever was being read."""
        with self._lock:
            self._number += 1
            number = self._number
            self._busy = True
        kinds = (self._speechd.CallbackType.END, self._speechd.CallbackType.CANCEL)

        def ended(_kind, *_args, **_kwargs):
            self._ended(number)
        try:
            self._send(text, ended, kinds)
        except (self._speechd.SSIPError, OSError):
            # The connection went with a speech-dispatcher that exited or
            # restarted. Once more on a fresh one; a second failure is real.
            self._client = self._connect()
            self._send(text, ended, kinds)

    def _send(self, text, ended, kinds) -> None:
        self._client.cancel()
        self._client.speak(text, callback=ended, event_types=kinds)

    def _ended(self, number) -> None:
        with self._lock:
            if number == self._number:
                self._busy = False

    def poll(self) -> list[str]:
        return []

    def set_gain(self, share: float) -> None:
        """The station's volume moved (sound/volume.py): `share` of full, 0 to 1.

        speech-dispatcher takes it for the next page, not the one being read.
        """
        self._volume = speechd_volume(share)
        try:
            self._client.set_volume(self._volume)
        except (self._speechd.SSIPError, OSError):
            pass        # the next say() connects afresh, at the new volume

    def stop(self) -> None:
        with self._lock:
            self._number += 1
            self._busy = False
        try:
            self._client.cancel()
        except (self._speechd.SSIPError, OSError):
            pass

    def close(self) -> None:
        try:
            self._client.cancel()
            self._client.close()
        except (self._speechd.SSIPError, OSError):
            pass


class PiperVoice:
    """Piper through piper_helper.py, each sentence played as it arrives.

    Three threads touch it: the node's (say, stop, poll), the reader of the
    helper's replies, and GStreamer's (about-to-finish). Everything they
    share is under one lock. Sentences play back to back with no gap: as
    one finishes, playbin is handed the next if it is there; if it is not
    yet, the sentence ends, and the next is started when it arrives.
    """

    def __init__(self, python, model, cache=None, length_scale=DEFAULT_LENGTH_SCALE,
                 sentence_silence_s=DEFAULT_SENTENCE_SILENCE_S, volume=1.0, sink=None,
                 command=None):
        """`sink` replaces the sound output and `command` the helper's
        command line; the tests' are a fakesink and a fake helper."""
        # Through music.py, which makes GStreamer safe beside ROS first.
        from arm_station.sound.music import Gst
        self._gst = Gst
        self._lock = threading.Lock()
        self._number = 0
        self._files = []          # the current page's sentences, in order
        self._next = 0            # the index of the next one to play
        self._done = False        # the helper has sent them all
        self._playing = False
        self._busy = False
        self._problems = []
        self.dead = False
        self.ready = False

        self._bin = Gst.ElementFactory.make('playbin', 'station_voice')
        if self._bin is None:
            raise RuntimeError('GStreamer has no playbin')
        self._bin.set_property('video-sink', Gst.ElementFactory.make('fakesink', None))
        # Its own stream name and its own gain, never the stream's volume:
        # music.py says why.
        from arm_station.sound.music import gain, station_sink, VOICE_STREAM
        sink = sink if sink is not None else station_sink(VOICE_STREAM)
        if sink is not None:
            self._bin.set_property('audio-sink', sink)
        self._gain = gain(self._bin, 'voice_level')
        self._gain.set_property('volume', float(volume))
        self._bin.connect('about-to-finish', self._about_to_finish)

        command = command or [
            str(python), str(HELPER), '--model', str(model),
            '--cache', str(cache or speech_cache()),
            '--length-scale', str(length_scale),
            '--sentence-silence', str(sentence_silence_s)]
        # The helper's own complaints go to the node's log file, with its own.
        self._process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         text=True, bufsize=1)
        self._reader = threading.Thread(target=self._read, name='piper', daemon=True)
        self._reader.start()

    @property
    def busy(self) -> bool:
        return self._busy

    def say(self, text: str) -> None:
        """Read `text`, cutting off whatever was being read."""
        with self._lock:
            self._number += 1
            number = self._number
            self._files, self._next, self._done = [], 0, False
            self._playing = False
            self._busy = True
        self._silence()
        try:
            self._process.stdin.write(json.dumps({'id': number, 'text': text}) + '\n')
            self._process.stdin.flush()
        except (OSError, ValueError) as error:
            with self._lock:
                self._busy = False
                self.dead = True
            raise RuntimeError(f'the Piper helper is gone ({error})')

    def set_gain(self, share: float) -> None:
        """The station's volume moved (sound/volume.py): `share` of full, 0 to 1.

        The pipeline's own gain, so it takes at once, mid-sentence.
        """
        self._gain.set_property('volume', max(0.0, float(share)))

    def stop(self) -> None:
        with self._lock:
            self._number += 1
            self._files, self._next, self._done = [], 0, False
            self._playing = False
            self._busy = False
        self._silence()

    def _silence(self) -> None:
        """Stop playing. Going to NULL also empties the bus (playbin's
        auto-flush-bus, on by default): an old sentence's end, read after
        the next page has started, would otherwise cut that page's first
        sentence short. test_an_old_sentences_end_does_not_cut_the_next_page."""
        self._bin.set_state(self._gst.State.NULL)

    def _read(self) -> None:
        for line in self._process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if message.get('ready'):
                self.ready = True
                continue
            start = False
            with self._lock:
                if message.get('id') != self._number:
                    continue              # an earlier page's, cut off
                if 'file' in message:
                    self._files.append(message['file'])
                    start = not self._playing
                elif message.get('done'):
                    self._done = True
                    self._busy = self._playing or self._next < len(self._files)
                elif 'error' in message:
                    self._problems.append(f'Piper: {message["error"]}')
                    self._done = True
                    self._busy = self._playing
            if start:
                self._play_next()
        with self._lock:
            self.dead = True
            self._busy = False
            self._problems.append('the Piper helper stopped')

    def _take_next(self):
        """The next sentence's path, or None. Call with the lock held."""
        if self._next >= len(self._files):
            return None
        path = self._files[self._next]
        self._next += 1
        return path

    def _play_next(self) -> None:
        with self._lock:
            path = self._take_next()
            if path is None:
                return
            self._playing = True
        self._bin.set_state(self._gst.State.NULL)
        self._bin.set_property('uri', self._gst.filename_to_uri(path))
        self._bin.set_state(self._gst.State.PLAYING)

    def _about_to_finish(self, playbin) -> None:
        with self._lock:
            path = self._take_next()
        if path is not None:
            playbin.set_property('uri', self._gst.filename_to_uri(path))

    def poll(self) -> list[str]:
        """Notice sentences ending. Returns what went wrong since the last call."""
        problems = []
        bus = self._bin.get_bus()
        while True:
            message = bus.pop()
            if message is None:
                break
            if message.type == self._gst.MessageType.ERROR:
                error, _debug = message.parse_error()
                problems.append(f'voice: {error.message}')
                self.stop()
            elif message.type == self._gst.MessageType.EOS:
                with self._lock:
                    self._playing = False
                    more = self._next < len(self._files)
                    if not more and self._done:
                        self._busy = False
                if more:
                    self._play_next()
        with self._lock:
            problems += self._problems
            self._problems = []
        return problems

    def close(self) -> None:
        self.stop()
        try:
            self._process.stdin.close()   # the helper ends at the end of its input
            self._process.wait(timeout=3)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            self._process.kill()
        self._bin.set_state(self._gst.State.NULL)
