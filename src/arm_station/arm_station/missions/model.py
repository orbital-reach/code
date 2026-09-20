"""Missions as data. No Qt and no filesystem.

A mission is a directory holding `mission.json` and its pictures
(station-contracts.md section 6). This module turns that JSON into a `Mission`
and back, says everything that is wrong with one that will not parse, and
upgrades older schema versions. Where the directories live, and how a save
stays atomic, is store.py's business.

A mission from a NEWER station than this one still loads, read-only and
flagged, as long as the fields this build understands still make sense. The
contract is that it never crashes the list. The reverse direction, an old
file, goes through MIGRATIONS and is rewritten at the current version the
next time it is saved.
"""

from dataclasses import dataclass, field
import re
from typing import Callable
import unicodedata

SCHEMA_VERSION = 1

MIN_DIFFICULTY = 1
MAX_DIFFICULTY = 5

# Directory names double as ids, so they have to be safe on every filesystem a
# USB stick might carry them across. Lower case, digits and underscore.
ID_PATTERN = re.compile(r'^[a-z0-9][a-z0-9_]{0,63}$')

# What Qt5 on the Pi can decode (QImageReader.supportedImageFormats). WebP and
# HEIC, the formats phones like, are deliberately absent: a picture the Ops
# window cannot draw is worse than one the editor refused up front.
IMAGE_EXTENSIONS = ('.png', '.jpg', '.jpeg', '.gif', '.bmp')

# Old version -> function turning a dict at that version into one at the next.
# Empty while there is only version 1. The first schema change adds 1 here and
# bumps SCHEMA_VERSION; test_missions.py pins that every step is present.
MIGRATIONS: dict[int, Callable[[dict], dict]] = {}


class MissionError(ValueError):
    """A mission.json that cannot be shown. Carries every problem, not the first."""

    def __init__(self, problems):
        self.problems = tuple(problems)
        super().__init__('; '.join(self.problems))


@dataclass(frozen=True)
class Step:
    text: str
    images: tuple[str, ...] = ()


@dataclass(frozen=True)
class Mission:
    """One mission, with image paths relative to its own directory."""

    id: str
    name: str
    difficulty: int = MIN_DIFFICULTY
    visible: bool = True
    created: str = ''
    modified: str = ''
    briefing_text: str = ''
    briefing_image: str | None = None
    steps: tuple[Step, ...] = ()
    complete_image: str | None = None
    schema_version: int = SCHEMA_VERSION

    read_only: bool = field(default=False, compare=False)
    """Written by a newer station. Shown, never saved - saving would silently
    drop whatever the newer schema added."""

    def images(self) -> list[str]:
        """Every picture this mission refers to, each once, in reading order."""
        seen = []
        for path in ([self.briefing_image]
                     + [p for s in self.steps for p in s.images]
                     + [self.complete_image]):
            if path and path not in seen:
                seen.append(path)
        return seen


def is_safe_image_path(path) -> bool:
    """Relative, inside the mission directory, and a format Qt can draw.

    Missions arrive on USB sticks. A path that climbs out with '..', or an
    absolute one, would let a mission show - or, via the editor's prune on
    save, delete - files that are not its own.
    """
    if not isinstance(path, str) or not path or '\\' in path:
        return False
    if path.startswith('/') or ':' in path:
        return False
    parts = path.split('/')
    if any(part in ('', '.', '..') for part in parts):
        return False
    return path.lower().endswith(IMAGE_EXTENSIONS)


def slugify(name: str) -> str:
    """A directory-safe id from a mission name. Never empty.

    Accents are folded rather than dropped, so "Wäll" gives "wall", not "w_ll".
    """
    ascii_name = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode()
    slug = re.sub(r'[^a-z0-9]+', '_', ascii_name.lower()).strip('_')[:48].strip('_')
    return slug or 'mission'


def migrate(data: dict) -> dict:
    """Bring an older mission dict up to SCHEMA_VERSION. Newer ones pass through."""
    version = data.get('schema_version')
    while isinstance(version, int) and version < SCHEMA_VERSION:
        step = MIGRATIONS.get(version)
        if step is None:
            raise MissionError([f'no migration from schema_version {version}'])
        data = step(dict(data))
        version = data.get('schema_version')
    return data


def from_dict(data, mission_id: str | None = None) -> Mission:
    """Parse one mission.json. Raises MissionError listing every problem.

    `mission_id` is the directory name, and wins over the `id` inside the
    file: the directory is what edit, delete and a USB-stick copy act on, so
    it is the identity. A disagreeing `id` is corrected on the next save.
    """
    if not isinstance(data, dict):
        raise MissionError(['mission.json is not a JSON object'])

    version = data.get('schema_version')
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise MissionError(['schema_version is missing or not a positive whole number'])
    data = migrate(data)
    version = data['schema_version']

    problems = []
    mission_id = mission_id if mission_id is not None else data.get('id')
    if not isinstance(mission_id, str) or not ID_PATTERN.match(mission_id):
        problems.append(f'id {mission_id!r} is not lower_case_with_underscores')

    name = data.get('name')
    if not isinstance(name, str) or not name.strip():
        problems.append('name is missing')

    difficulty = data.get('difficulty', MIN_DIFFICULTY)
    if (not isinstance(difficulty, int) or isinstance(difficulty, bool)
            or not MIN_DIFFICULTY <= difficulty <= MAX_DIFFICULTY):
        problems.append(f'difficulty must be {MIN_DIFFICULTY} to {MAX_DIFFICULTY}')

    visible = data.get('visible', True)
    if not isinstance(visible, bool):
        problems.append('visible must be true or false')

    stamps = {}
    for key in ('created', 'modified'):
        stamps[key] = data.get(key, '')
        if not isinstance(stamps[key], str):
            problems.append(f'{key} must be a date string')

    briefing = data.get('briefing', {})
    if not isinstance(briefing, dict):
        problems.append('briefing must be an object')
        briefing = {}
    briefing_text = briefing.get('text', '')
    if not isinstance(briefing_text, str):
        problems.append('briefing text must be text')
    briefing_image = _image(briefing.get('image'), 'briefing image', problems)

    steps = []
    raw_steps = data.get('steps')
    if not isinstance(raw_steps, list) or not raw_steps:
        problems.append('a mission needs at least one step')
        raw_steps = []
    for number, raw in enumerate(raw_steps, start=1):
        if not isinstance(raw, dict):
            problems.append(f'step {number} must be an object')
            continue
        text = raw.get('text')
        if not isinstance(text, str) or not text.strip():
            problems.append(f'step {number} has no text')
        images = raw.get('images', [])
        if not isinstance(images, list):
            problems.append(f'step {number} images must be a list')
            images = []
        step_images = tuple(p for p in (_image(p, f'step {number} image', problems)
                                        for p in images) if p)
        steps.append(Step(text=text if isinstance(text, str) else '',
                          images=step_images))

    complete = data.get('complete', {})
    if not isinstance(complete, dict):
        problems.append('complete must be an object')
        complete = {}
    complete_image = _image(complete.get('image'), 'complete image', problems)

    if problems:
        raise MissionError(problems)

    return Mission(
        id=mission_id,
        name=name.strip(),
        difficulty=difficulty,
        visible=visible,
        created=stamps['created'],
        modified=stamps['modified'],
        briefing_text=briefing_text,
        briefing_image=briefing_image,
        steps=tuple(steps),
        complete_image=complete_image,
        schema_version=min(version, SCHEMA_VERSION),
        read_only=version > SCHEMA_VERSION,
    )


def _image(value, label, problems):
    if value is None or value == '':
        return None
    if not is_safe_image_path(value):
        problems.append(f'{label} {value!r} is not a picture inside the mission folder')
        return None
    return value


def to_dict(mission: Mission) -> dict:
    """The mission.json form, always at the CURRENT schema version."""
    return {
        'schema_version': SCHEMA_VERSION,
        'id': mission.id,
        'name': mission.name,
        'difficulty': mission.difficulty,
        'visible': mission.visible,
        'created': mission.created,
        'modified': mission.modified,
        'briefing': {'image': mission.briefing_image, 'text': mission.briefing_text},
        'steps': [{'images': list(s.images), 'text': s.text} for s in mission.steps],
        'complete': {'image': mission.complete_image},
    }


def validate(mission: Mission) -> list[str]:
    """Problems that would stop `mission` round-tripping. Empty means savable.

    The editor calls this before saving, so a teacher sees "step 2 has no
    text" in the form rather than a mission that vanishes from the list.
    """
    try:
        from_dict(to_dict(mission), mission.id)
    except MissionError as error:
        return list(error.problems)
    return []
