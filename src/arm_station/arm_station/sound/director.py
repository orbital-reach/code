"""Which music the station should play, and the words a page reads aloud.

The operator's rules (D-033): the song chosen in Options while no mission is
open, a mission's own song from the moment it opens until it closes, and
silence in a mission that has none. A new choice in Options plays at once,
unless a mission is open. Since 2026-11-11 a mission may also have a song
for its finished page: from MISSION ACCOMPLISHED it takes over, on a loop,
until the mission closes. A mission without one keeps its own song playing.

No Qt and no ROS, like lights/director.py: `publish_music` is handed in and
takes a path as text, '' for silence, so test_sound_station.py can watch
what would have been sent. The sound node ignores a song it is already
playing, so publishing one twice never restarts it.
"""

from arm_station.sound import library


def page_words(heading: str, body: str) -> str:
    """What a page's speaker button reads: its heading, then its words.

    Headings are drawn in capitals ("STEP 2 OF 4"), and a voice may spell a
    word in capitals out letter by letter, so one in capitals is read as a
    sentence instead. A full stop after it makes the voice pause there.
    """
    heading = heading.strip()
    if heading.isupper():
        heading = heading.capitalize()
    if heading and heading[-1] not in '.!?':
        heading += '.'
    return '\n'.join(part for part in (heading, body.strip()) if part)


class SoundDirector:

    def __init__(self, publish_music, music_file, idle_song=library.idle_song,
                 complete_music_file=lambda _mission: None):
        self._publish = publish_music
        self._music_file = music_file   # a Mission -> its song's Path, or None
        self._idle_song = idle_song     # () -> the Options song's Path, or None
        # A Mission -> its finished page's song's Path, or None.
        self._complete_music_file = complete_music_file
        self._mission = None
        self.playing = None             # the last text published, for tests

    def station_started(self) -> None:
        self._mission = None
        self._play(self._idle_song())

    def mission_opened(self, mission) -> None:
        self._mission = mission
        self._play(self._music_file(mission))

    def mission_completed(self, mission) -> None:
        """MISSION ACCOMPLISHED: the finished page's song, where there is one.

        Without one the mission's own song is published again, which the
        sound node ignores, so it carries on without starting over.
        """
        self._mission = mission
        self._play(self._complete_music_file(mission) or self._music_file(mission))

    def mission_closed(self) -> None:
        self._mission = None
        self._play(self._idle_song())

    def idle_changed(self) -> None:
        """The song for between missions was changed in Options."""
        if self._mission is None:
            self._play(self._idle_song())

    def _play(self, path) -> None:
        self.playing = str(path) if path else ''
        self._publish(self.playing)
