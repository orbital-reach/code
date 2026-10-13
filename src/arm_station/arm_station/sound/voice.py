"""The voice that reads a mission page aloud (D-033).

speech-dispatcher with espeak-ng, which Ubuntu's desktop already has for its
screen reader: nothing to download, works offline, and starts speaking at
once. It sounds robotic. A natural voice (Piper) would be a second class
here with the same three members, `say`, `stop` and `busy`; the node does
not care which it has.

speech-dispatcher plays through PipeWire itself, as its own stream beside
the music, so the voice also goes wherever the music goes: headphones when
they are in, the speaker when not.

**`busy` follows one utterance at a time.** A new page cancels the one
being read, and the CANCEL that comes back for the old one must not mark the
new one finished, so each utterance carries its number and only the latest
one's END or CANCEL counts. speechd's own client says a callback can arrive
before it is registered (a TODO in its `speak`), in which case it is lost;
the node's time limit is what ends SPEAKING then.
"""

import threading

# ESTIMATED: a little slower than espeak's default, for young readers. -100
# to 100, where 0 is the default. Tune by ear with the node's speech_rate.
DEFAULT_RATE = -15
DEFAULT_LANGUAGE = 'en-us'
# -100 to 100. speech-dispatcher's own default is the loudest, 100.
DEFAULT_VOLUME = 100


class SystemVoice:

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
