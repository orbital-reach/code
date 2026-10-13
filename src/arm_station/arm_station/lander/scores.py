"""Lunar Lander's high scores, and how many Space Cadets there have been.

    ${ARM_STATION_DATA:-$HOME/.local/share/arm_station}/lander/scores.json

Under the station's data folder, never install/ (invariant 1): the scores are
the children's, and have to survive a rebuild just as the missions do.

One small JSON file, always rewritten whole through a temporary file and a
rename, so a power cut mid-save leaves the old board or the new one. A file
that will not parse is moved aside to `scores.unreadable.json` the next time
a score is saved, never silently overwritten, and the game opens with an
empty board meanwhile: a high-score table is never worth a game that will
not start.

**A player who types no name is a Space Cadet**, numbered: the first is Space
Cadet 1, the next Space Cadet 2. The count is kept in the same file and only
moves when a number is handed out (`claim_cadet_name`), so the name shown in
the empty name box (`next_cadet_name`) is the one that player will get.

Clearing the board (the station's Options, behind the PIN) keeps the old file
as `scores.cleared.json`, so a mistaken clear can be put back by hand.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import unicodedata

from arm_station.missions.store import data_root

FOLDER = 'lander'
FILE_NAME = 'scores.json'
UNREADABLE_NAME = 'scores.unreadable.json'
CLEARED_NAME = 'scores.cleared.json'
VERSION = 1

KEPT = 100               # scores remembered
SHOWN = 10               # scores on the start page
MAX_NAME = 16
CADET_TEMPLATE = 'Space Cadet {number}'


@dataclass(frozen=True)
class Score:
    name: str
    score: int
    level: int = 1           # the level reached
    world: str = ''          # and the world it was on
    when: str = ''           # UTC, ISO 8601


def clean_name(text) -> str:
    """A name as it goes on the board: no control characters, one space
    between words, at most MAX_NAME characters. '' if nothing is left."""
    if not isinstance(text, str):
        return ''
    # Split first: a tab or a newline is a control character too, and taken
    # out before the split it would glue two words together.
    words = (''.join(ch for ch in word if not unicodedata.category(ch).startswith('C'))
             for word in text.split())
    return ' '.join(word for word in words if word)[:MAX_NAME].strip()


def scores_path(root=None) -> Path:
    return Path(data_root() if root is None else root) / FOLDER / FILE_NAME


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _ranked(scores) -> list:
    """Highest first; of two equal scores, the one made first ranks higher."""
    return sorted(scores, key=lambda s: (-s.score, s.when))


def _parse(data) -> tuple:
    """(scores, cadets) from a loaded file. Bad entries are dropped, one by one."""
    if not isinstance(data, dict):
        raise ValueError('not a JSON object')
    cadets = data.get('cadets', 0)
    if not isinstance(cadets, int) or isinstance(cadets, bool) or cadets < 0:
        cadets = 0
    scores = []
    for raw in data.get('scores', []) if isinstance(data.get('scores'), list) else []:
        if not isinstance(raw, dict):
            continue
        name = clean_name(raw.get('name'))
        points = raw.get('score')
        level = raw.get('level', 1)
        if (not name or not isinstance(points, int) or isinstance(points, bool)
                or points < 0):
            continue
        if not isinstance(level, int) or isinstance(level, bool) or level < 1:
            level = 1
        world = raw.get('world', '')
        when = raw.get('when', '')
        scores.append(Score(name=name, score=points, level=level,
                            world=world if isinstance(world, str) else '',
                            when=when if isinstance(when, str) else ''))
    return _ranked(scores), cadets


class Board:
    """The high-score file. Every call reads it fresh, so two games - or the
    game and the station's Options - never work from a stale copy."""

    def __init__(self, root=None, clock=_now):
        self.path = scores_path(root)
        self._clock = clock

    # --- reading -----------------------------------------------------------

    def _read(self) -> tuple:
        """(scores, cadets, readable). A missing file is an empty, readable board."""
        try:
            text = self.path.read_text(encoding='utf-8')
        except FileNotFoundError:
            return [], 0, True
        except OSError:
            return [], 0, False
        try:
            scores, cadets = _parse(json.loads(text))
        except ValueError:
            return [], 0, False
        return scores, cadets, True

    def top(self, count: int = SHOWN) -> list:
        return self._read()[0][:count]

    def next_cadet_name(self) -> str:
        """The name the next player with an empty name box will get."""
        return CADET_TEMPLATE.format(number=self._read()[1] + 1)

    # --- writing -----------------------------------------------------------

    def claim_cadet_name(self) -> str:
        """Hand out the next Space Cadet number, and count it."""
        scores, cadets, _ = self._read()
        self._write(scores, cadets + 1)
        return CADET_TEMPLATE.format(number=cadets + 1)

    def record(self, name: str, score: int, level: int = 1, world: str = ''):
        """Put a finished game on the board. Returns its place (1 is best),
        or None if it is not among the KEPT best."""
        entry = Score(name=clean_name(name) or CADET_TEMPLATE.format(number='?'),
                      score=max(0, int(score)), level=max(1, int(level)),
                      world=str(world), when=self._clock())
        scores, cadets, _ = self._read()
        # Below every score as good as it: an equal score made earlier keeps
        # the higher place.
        place = 1 + sum(1 for s in scores if s.score >= entry.score)
        scores.insert(place - 1, entry)
        self._write(scores[:KEPT], cadets)
        return place if place <= KEPT else None

    def clear(self) -> None:
        """Empty the board and start the Space Cadets from 1 again."""
        if self.path.exists():
            os.replace(self.path, self.path.with_name(CLEARED_NAME))

    def _write(self, scores, cadets: int) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and not self._read()[2]:
            os.replace(self.path, self.path.with_name(UNREADABLE_NAME))
        data = {'version': VERSION, 'cadets': cadets,
                'scores': [{'name': s.name, 'score': s.score, 'level': s.level,
                            'world': s.world, 'when': s.when} for s in scores]}
        handle, temporary = tempfile.mkstemp(prefix='.scores-', suffix='.json',
                                             dir=self.path.parent)
        try:
            with os.fdopen(handle, 'w', encoding='utf-8') as out:
                json.dump(data, out, indent=1)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temporary, self.path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
