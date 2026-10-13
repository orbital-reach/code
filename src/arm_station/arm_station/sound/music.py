"""One song on a loop, through whatever the machine's sound output is (D-033).

GStreamer's playbin, which the station host has with its desktop: MP3, M4A,
Ogg, Opus, FLAC and WAV each decoded to its end, into a fakesink, on
2026-10-13. It plays to PipeWire's default output, so headphones in the jack
take over from the speaker without anything here knowing: that is
WirePlumber's job.

**The station's levels live inside its pipelines, never on PipeWire's
streams.** WirePlumber remembers each output stream's volume under the
stream's name, saves every change to it, and puts the remembered volume on
the next stream of that name. The music and the voice once shared a name
and set their levels on their streams, so each new page's voice stream was
given the music's ducked level, and the operator heard the voice dim
(2026-10-13; docs/sound.md section 5). So each has its own name
(station_sink) and its own `volume` element, its gain, which nothing
outside this process remembers. The streams' own volumes are left for
the desktop's sound settings, one slider each.

**The loop has no gap.** On `about-to-finish` playbin is handed the same
song again and queues it behind the one ending. That signal arrives on
GStreamer's own thread, so no GLib main loop is needed; the node calls
`poll` from its timer instead, which also keeps the bus from filling up
over a day's play.

Only the sound node imports this: the GUI never touches the sound device
(contracts invariant 5), and the tests hand the player a fakesink.
"""

import ctypes
from pathlib import Path

# BEFORE GStreamer loads, or a ROS node in this process can abort.
# libgstreamer links libunwind, and GObject loads it into the global symbol
# scope, so its _Unwind_* functions take over C++ exception handling for
# every library that has not unwound yet. Fast DDS throws and catches
# exceptions while it sets up, and through libunwind's they cannot be caught:
#   terminate called after throwing an instance of 'boost::interprocess::interprocess_exception'
# Measured 2026-10-13: GStreamer started before the first rclpy Node aborted
# 3 of 3 runs; with the C++ runtime's own unwinder made global first, 3 of 3
# ran. docs/sound.md section 5 has the backtrace.
ctypes.CDLL('libgcc_s.so.1', mode=ctypes.RTLD_GLOBAL)

import gi  # noqa: E402

gi.require_version('Gst', '1.0')
from gi.repository import Gst  # noqa: E402

# At import, so that a test can make its fakesink before the player exists.
Gst.init(None)

# What the desktop's sound settings call each stream, and what WirePlumber
# remembers its volume under. Never the same for two kinds of sound. Not
# 'Arm station music', which both used to share: WirePlumber still holds a
# volume for that name (0.5, 2026-10-13), and would put it on a new stream.
MUSIC_STREAM = 'Arm station: music'
VOICE_STREAM = 'Arm station: voice'


def station_sink(name):
    """A sound output whose stream is called `name`; None if there is no
    pulsesink, and playbin then picks its own (named after the program)."""
    sink = Gst.ElementFactory.make('pulsesink', None)
    if sink is not None:
        sink.set_property('client-name', name)
    return sink


def gain(bin_, name):
    """A `volume` element set as `bin_`'s audio filter: the level, kept in
    this process, where WirePlumber neither saves nor restores it."""
    element = Gst.ElementFactory.make('volume', name)
    if element is None:
        raise RuntimeError('GStreamer has no volume element')
    bin_.set_property('audio-filter', element)
    return element


class MusicPlayer:

    def __init__(self, sink=None):
        """`sink` replaces the sound output; the tests' is a fakesink."""
        self._bin = Gst.ElementFactory.make('playbin', 'station_music')
        if self._bin is None:
            raise RuntimeError('GStreamer has no playbin')
        # Sound only. A song with cover art would otherwise open a window.
        self._bin.set_property('video-sink', Gst.ElementFactory.make('fakesink', None))
        sink = sink if sink is not None else station_sink(MUSIC_STREAM)
        if sink is not None:
            self._bin.set_property('audio-sink', sink)
        self._gain = gain(self._bin, 'music_level')
        self._bin.connect('about-to-finish', self._again)
        self._uri = None
        self.path = None
        self.volume = 1.0

    def play(self, path) -> None:
        """Play `path` on a loop from its start; None is silence.

        The song already playing is left alone, so a station that publishes
        it again (a mission opened twice) does not start it over.
        """
        path = str(path) if path else None
        if path == self.path:
            return
        self._bin.set_state(Gst.State.NULL)
        self.path = path
        self._uri = Gst.filename_to_uri(path) if path else None
        if path is None:
            return
        self._bin.set_property('uri', self._uri)
        self._bin.set_state(Gst.State.PLAYING)

    def _again(self, playbin) -> None:
        uri = self._uri
        if uri:
            playbin.set_property('uri', uri)

    def set_volume(self, volume: float) -> None:
        """1.0 is the song as recorded; the machine's own volume is on top."""
        self.volume = float(volume)
        self._gain.set_property('volume', self.volume)

    def poll(self) -> list[str]:
        """Empty the bus. Returns what went wrong since the last call.

        A song that will not play is stopped, and said once: silence is the
        right failure in front of children, and the next mission's song, or
        the same one asked for again, is tried afresh.
        """
        problems = []
        bus = self._bin.get_bus()
        while True:
            message = bus.pop()
            if message is None:
                break
            if message.type == Gst.MessageType.ERROR:
                error, _debug = message.parse_error()
                name = Path(self.path).name if self.path else 'music'
                problems.append(f'{name}: {error.message}')
            elif message.type == Gst.MessageType.EOS and self.path:
                # The loop above should never let a song end. If it does,
                # start it over rather than fall silent.
                self._bin.seek_simple(Gst.Format.TIME, Gst.SeekFlags.FLUSH, 0)
        if problems:
            self._bin.set_state(Gst.State.NULL)
            self.path = self._uri = None
        return problems

    def position_s(self):
        """Seconds into the song, or None if nothing is playing."""
        ok, position = self._bin.query_position(Gst.Format.TIME)
        return position / Gst.SECOND if ok and self.path else None

    def close(self) -> None:
        self._bin.set_state(Gst.State.NULL)
        self.path = self._uri = None
