"""Plays the objects' sounds as object_sounds.py's Mix says (D-062).

One playbin per sound that is heard, each with its own low-pass filter,
level and pan as its audio filter (mono, `audiocheblimit`, `volume`,
`audiopanorama`), and one pink-noise source for the static under the faint
ones. A heard sound
loops with no gap, as the music does (music.py); a card's plays once from
its start, and is not started again until the next scan.

**Levels live inside the pipelines**, for music.py's reason: WirePlumber
remembers a stream's volume under its name and would put it on the next
one. Every stream here is called OBJECTS_STREAM, and none sets its own.

**The filter does nothing past the file's Nyquist frequency**, measured
2026-11-06 on white noise: a 30 kHz cutoff read the same as no filter at
22.05 and 48 kHz (-6.66 and -6.74 dBFS against -6.74), where 20 kHz still
took 0.6 dB off at 48 kHz. So "clear" is 30 kHz (object_sounds.CLEAR_HZ).

**Mono, then panned** (D-064): a stereo file and a mono one pan alike only
from one channel, so every sound is mixed down first. The panner's
psychoacoustic method splits a mono sound (1 - p) / 2 left and (1 + p) / 2
right (measured 2026-11-06: a 440 Hz sine at -4.9 dBFS read -11.0 in each
channel at 0, -7.4 and -17.0 at -0.5, all of it left at -1), so the level
is raised by object_sounds.pan_gain to keep it as loud wherever it is.

Only the sound node imports this (contracts invariant 5); the tests hand it
fakesinks.
"""

import ctypes
from pathlib import Path

# Before GStreamer loads: music.py has why.
ctypes.CDLL('libgcc_s.so.1', mode=ctypes.RTLD_GLOBAL)

import gi  # noqa: E402

gi.require_version('Gst', '1.0')
from gi.repository import Gst  # noqa: E402

from arm_station.sound import object_sounds  # noqa: E402
from arm_station.sound.music import station_sink  # noqa: E402

Gst.init(None)

# What the desktop's sound settings call these streams. Never the music's
# or the voice's name (music.py).
OBJECTS_STREAM = 'Arm station: objects'
# Two poles, 12 dB an octave: object_sounds.MUFFLED_HZ has why.
FILTER = ('audioconvert ! audio/x-raw,channels=1 ! '
          'audiocheblimit name=muffle mode=low-pass poles=2 cutoff={cutoff} ! '
          'volume name=level volume={volume} ! '
          'audiopanorama name=pan method=psychoacoustic panorama=0 ! audioconvert')


class ObjectVoice:
    """One object's sound: a playbin, its filter and its level."""

    def __init__(self, path, loop: bool, sink=None):
        self.path = Path(path)
        self.loop = loop
        self.finished = False
        self._bin = Gst.ElementFactory.make('playbin', None)
        if self._bin is None:
            raise RuntimeError('GStreamer has no playbin')
        self._bin.set_property('video-sink', Gst.ElementFactory.make('fakesink', None))
        sink = sink if sink is not None else station_sink(OBJECTS_STREAM)
        if sink is not None:
            self._bin.set_property('audio-sink', sink)
        chain = Gst.parse_bin_from_description(
            FILTER.format(cutoff=object_sounds.CLEAR_HZ, volume=0.0), True)
        self._muffle = chain.get_by_name('muffle')
        self._level = chain.get_by_name('level')
        self._pan = chain.get_by_name('pan')
        self._bin.set_property('audio-filter', chain)
        self._uri = Gst.filename_to_uri(str(self.path))
        self._bin.set_property('uri', self._uri)
        self._bin.connect('about-to-finish', self._again)
        self.volume = 0.0
        self.cutoff = object_sounds.CLEAR_HZ
        self.pan = 0.0

    def start(self) -> None:
        self._bin.set_state(Gst.State.PLAYING)

    def _again(self, playbin) -> None:
        if self.loop:
            playbin.set_property('uri', self._uri)

    def set(self, volume: float, cutoff: float, pan: float = 0.0) -> None:
        """The level as the rules gave it, the filter's cutoff, and where between the speakers."""
        if volume != self.volume or pan != self.pan:
            self.volume, self.pan = float(volume), float(pan)
            self._level.set_property('volume', self.volume * object_sounds.pan_gain(self.pan))
            self._pan.set_property('panorama', self.pan)
        if cutoff != self.cutoff:
            self.cutoff = float(cutoff)
            self._muffle.set_property('cutoff', self.cutoff)

    def poll(self) -> list:
        """Empty the bus: what went wrong. A once-through sound that ended is finished."""
        problems = []
        bus = self._bin.get_bus()
        while True:
            message = bus.pop()
            if message is None:
                break
            if message.type == Gst.MessageType.ERROR:
                error, _debug = message.parse_error()
                problems.append(f'{self.path.parent.name}/{self.path.name}: {error.message}')
            elif message.type == Gst.MessageType.EOS:
                if self.loop:
                    self._bin.seek_simple(Gst.Format.TIME, Gst.SeekFlags.FLUSH, 0)
                else:
                    self.finished = True
        if problems:
            self.finished = True
            self._bin.set_state(Gst.State.NULL)
        return problems

    def position_s(self):
        ok, position = self._bin.query_position(Gst.Format.TIME)
        return position / Gst.SECOND if ok else None

    def close(self) -> None:
        self._bin.set_state(Gst.State.NULL)


class StaticNoise:
    """The hiss under the faint sounds: pink noise, stopped while it is silent."""

    def __init__(self, sink=None):
        self._pipe = Gst.Pipeline.new('object_static')
        source = Gst.ElementFactory.make('audiotestsrc', None)
        source.set_property('wave', 'pink-noise')
        source.set_property('is-live', True)
        convert = Gst.ElementFactory.make('audioconvert', None)
        self._level = Gst.ElementFactory.make('volume', 'static_level')
        sink = sink if sink is not None else (station_sink(OBJECTS_STREAM)
                                              or Gst.ElementFactory.make('autoaudiosink', None))
        for element in (source, convert, self._level, sink):
            self._pipe.add(element)
        source.link(convert)
        convert.link(self._level)
        self._level.link(sink)
        self.volume = 0.0
        self.playing = False

    def set(self, volume: float) -> None:
        self.volume = float(volume)
        self._level.set_property('volume', self.volume)
        wanted = self.volume > 0.0
        if wanted != self.playing:
            self._pipe.set_state(Gst.State.PLAYING if wanted else Gst.State.NULL)
            self.playing = wanted

    def poll(self) -> list:
        problems = []
        bus = self._pipe.get_bus()
        while True:
            message = bus.pop()
            if message is None:
                break
            if message.type == Gst.MessageType.ERROR:
                error, _debug = message.parse_error()
                problems.append(f'static: {error.message}')
        return problems

    def close(self) -> None:
        self._pipe.set_state(Gst.State.NULL)
        self.playing = False


class ObjectSoundPlayer:
    """Makes the speakers do what a Mix says."""

    def __init__(self, make_sink=None):
        """`make_sink` gives each new stream its output; the tests' gives fakesinks."""
        self._make_sink = make_sink or (lambda: None)
        self._voices = {}        # (tag, mode, scan) -> ObjectVoice
        self._static = StaticNoise(self._make_sink())

    @property
    def voices(self) -> dict:
        return dict(self._voices)

    @property
    def static(self) -> StaticNoise:
        return self._static

    def apply(self, mix, sounds: dict, master: float = 1.0) -> list:
        """Start, change and stop sounds to match `mix`. Returns what went wrong.

        `master` is the station's volume (sound/volume.py), on every level.
        """
        problems = []
        wanted = {}
        for tag, level in mix.sounds.items():
            sound = sounds.get(tag)
            if sound is None:
                continue
            scan = level.scan if level.mode == object_sounds.CARD else 0
            wanted[(tag, level.mode, scan)] = (sound, level)
        for key in [k for k in self._voices if k not in wanted]:
            self._voices.pop(key).close()
        for key, (sound, level) in wanted.items():
            voice = self._voices.get(key)
            if voice is not None and voice.path != Path(sound.path):
                self._voices.pop(key).close()     # a teacher changed its sound
                voice = None
            if voice is None:
                try:
                    voice = ObjectVoice(sound.path, loop=level.mode == object_sounds.BEACON,
                                        sink=self._make_sink())
                except (RuntimeError, ValueError) as error:
                    problems.append(f'tag {key[0]}: {error}')
                    continue
                voice.set(level.volume * master, level.cutoff_hz, level.pan)
                voice.start()
                self._voices[key] = voice
            else:
                voice.set(level.volume * master, level.cutoff_hz, level.pan)
        self._static.set(mix.static * master)
        return problems

    def poll(self) -> list:
        problems = self._static.poll()
        for voice in self._voices.values():
            problems.extend(voice.poll())
        return problems

    @property
    def card_sounding(self) -> bool:
        """A card's sound is playing and has not reached its end."""
        return any(mode == object_sounds.CARD and not voice.finished
                   for (_tag, mode, _scan), voice in self._voices.items())

    def close(self) -> None:
        for voice in self._voices.values():
            voice.close()
        self._voices.clear()
        self._static.close()
