"""Missions as data. No Qt and no filesystem.

A mission is a directory holding `mission.json`, its pictures and its music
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

SCHEMA_VERSION = 7

MIN_DIFFICULTY = 1
MAX_DIFFICULTY = 5

# Directory names double as ids, so they have to be safe on every filesystem a
# USB stick might carry them across. Lower case, digits and underscore.
ID_PATTERN = re.compile(r'^[a-z0-9][a-z0-9_]{0,63}$')

# A simulation scene's name (D-038): a file in arm_gazebo's config/sim_scenes,
# by its stem, which arm_gazebo's sim_scenes.py names the same way.
SIM_SCENE_PATTERN = ID_PATTERN

# Assisted mode's waypoints a mission brings (D-053): a thing's name on
# /objects (a scene's block or platform, or tag_<n>) and what to do there,
# as assist/waypoints.py and teleop's planner name them.
WAYPOINT_OBJECT_PATTERN = ID_PATTERN
WAYPOINT_ACTIONS = ('move_to', 'pick_up', 'put_down')
MAX_WAYPOINTS = 30

# What Qt5 on the Pi can decode (QImageReader.supportedImageFormats). WebP and
# HEIC, the formats phones like, are deliberately absent: a picture the Ops
# window cannot draw is worse than one the editor refused up front.
IMAGE_EXTENSIONS = ('.png', '.jpg', '.jpeg', '.gif', '.bmp')

# Background music (D-033): what GStreamer on the station host decodes,
# each decoded to its end, not listened to, on 2026-10-13. M4A needs gstreamer1.0-libav's AAC
# decoder, which the OptiPlex has; .m4p (iTunes DRM) never plays.
MUSIC_EXTENSIONS = ('.mp3', '.m4a', '.ogg', '.oga', '.opus', '.flac', '.wav')

# Room lighting (D-030). Brightness is 0-1 as the eye sees it; the lights
# node maps it to the LEDs through each machine's lights.toml. The blink floor
# is seizure safety: faster flashing can trigger photosensitive epilepsy, and
# these light a whole room for children.
DEFAULT_LIGHT_COLOR = (255, 255, 255)
DEFAULT_LIGHT_BRIGHTNESS = 0.4
MIN_BLINK_INTERVAL_S = 0.5
MAX_BLINK_INTERVAL_S = 10.0
COLOR_PATTERN = re.compile(r'^#[0-9A-Fa-f]{6}$')


def _v1_to_v2(data: dict) -> dict:
    """Version 2 added room lighting. A version 1 mission has none: dim white."""
    data['lighting'] = None
    data['schema_version'] = 2
    return data


def _v2_to_v3(data: dict) -> dict:
    """Version 3 added background music (D-033). A version 2 mission is silent."""
    data['music'] = None
    data['schema_version'] = 3
    return data


def _v3_to_v4(data: dict) -> dict:
    """Version 4 added the Lunar Lander button (D-034). A version 3 mission has none."""
    data['lander_game'] = False
    data['schema_version'] = 4
    return data


def _v4_to_v5(data: dict) -> dict:
    """Version 5 added a simulation scene (D-038). A version 4 mission has the default."""
    data['sim_scene'] = None
    data['schema_version'] = 5
    return data


def _v5_to_v6(data: dict) -> dict:
    """Version 6 added assisted mode's waypoints (D-053). A version 5 mission brings none."""
    data['waypoints'] = []
    data['schema_version'] = 6
    return data


def _v6_to_v7(data: dict) -> dict:
    """Version 7 added a song for the finished page (D-033, amended 2026-11-11).

    A version 6 mission has none, so its own song carries on to the end.
    A `complete` that is not an object is left for from_dict to report.
    """
    complete = data.get('complete', {})
    if isinstance(complete, dict):
        data['complete'] = {**complete, 'music': None}
    data['schema_version'] = 7
    return data


# Old version -> function turning a dict at that version into one at the next.
# test_missions.py pins that every step is present.
MIGRATIONS: dict[int, Callable[[dict], dict]] = {1: _v1_to_v2, 2: _v2_to_v3,
                                                 3: _v3_to_v4, 4: _v4_to_v5,
                                                 5: _v5_to_v6, 6: _v6_to_v7}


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
class Blink:
    enabled: bool = False
    interval_s: float = 1.0   # one full on-and-off cycle
    fade: bool = False        # a smooth pulse rather than a hard blink


@dataclass(frozen=True)
class StripLighting:
    """How one strip, or every strip at once, is lit."""

    color: tuple[int, int, int] = DEFAULT_LIGHT_COLOR
    brightness: float = DEFAULT_LIGHT_BRIGHTNESS   # 0 is off
    blink: Blink = field(default_factory=Blink)


@dataclass(frozen=True)
class Lighting:
    """A mission's room lighting.

    `strips` is kept even while `same_for_all` is on, so unticking it in the
    editor brings back what each strip had. Strips are named by their id in a
    machine's lights.toml; one the mission does not name gets the station's
    dim white. There is room for lighting per step later (D-030).
    """

    same_for_all: bool = True
    all: StripLighting = field(default_factory=StripLighting)
    strips: tuple[tuple[str, StripLighting], ...] = ()

    def for_strip(self, strip_id: str) -> StripLighting | None:
        """What `strip_id` shows under this lighting; None means the default."""
        if self.same_for_all:
            return self.all
        return dict(self.strips).get(strip_id)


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
    lighting: Lighting | None = None   # None: the station's dim white
    music: str | None = None           # under music/, played on a loop; None: silence
    # Under music/ too, looped from MISSION ACCOMPLISHED until the mission
    # closes; None: `music` carries on (D-033, amended 2026-11-11).
    complete_music: str | None = None
    # A PLAY LUNAR LANDER button on the finished page, for the wait for the
    # teacher (D-034).
    lander_game: bool = False
    # The scene the SIMULATION views show while this mission is open, by
    # name (D-038); None for the twin's default world. Pre-made missions
    # only, for now: the editor keeps it but does not offer it.
    sim_scene: str | None = None
    # Assisted mode's waypoints (D-053), ((thing, action), ...) in visiting
    # order: PATH takes them when the mission opens, editable as any others.
    waypoints: tuple[tuple[str, str], ...] = ()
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

    def songs(self) -> list[str]:
        """Every song this mission refers to, each once: its own, then its finish."""
        seen = []
        for path in (self.music, self.complete_music):
            if path and path not in seen:
                seen.append(path)
        return seen


def is_safe_image_path(path) -> bool:
    """Relative, inside the mission directory, and a format Qt can draw.

    Missions arrive on USB sticks. A path that climbs out with '..', or an
    absolute one, would let a mission show - or, via the editor's prune on
    save, delete - files that are not its own.
    """
    return _is_inside(path) and path.lower().endswith(IMAGE_EXTENSIONS)


def is_safe_music_path(path) -> bool:
    """Relative, inside the mission directory, and a format the station plays.

    The same rule as a picture's, for the same reason: the sound node plays
    whatever file this names, and the store's prune deletes what it does not.
    """
    return _is_inside(path) and path.lower().endswith(MUSIC_EXTENSIONS)


def _is_inside(path) -> bool:
    if not isinstance(path, str) or not path or '\\' in path:
        return False
    if path.startswith('/') or ':' in path:
        return False
    parts = path.split('/')
    return not any(part in ('', '.', '..') for part in parts)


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
    complete_music = _music(complete.get('music'), 'complete music', problems)

    lighting = _lighting(data.get('lighting'), problems)

    music = _music(data.get('music'), 'music', problems)

    lander_game = data.get('lander_game', False)
    if not isinstance(lander_game, bool):
        problems.append('lander_game must be true or false')

    sim_scene = data.get('sim_scene')
    if sim_scene in (None, ''):
        sim_scene = None
    elif not isinstance(sim_scene, str) or not SIM_SCENE_PATTERN.match(sim_scene):
        problems.append(f'sim_scene {sim_scene!r} is not a scene name')
        sim_scene = None

    waypoints = _waypoints(data.get('waypoints', []), problems)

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
        lighting=lighting,
        music=music,
        complete_music=complete_music,
        lander_game=lander_game,
        sim_scene=sim_scene,
        waypoints=waypoints,
        schema_version=min(version, SCHEMA_VERSION),
        read_only=version > SCHEMA_VERSION,
    )


def _waypoints(raw, problems):
    """((thing, action), ...) from mission.json's waypoints, problems noted."""
    if not isinstance(raw, list):
        problems.append('waypoints must be a list')
        return ()
    if len(raw) > MAX_WAYPOINTS:
        problems.append(f'a mission brings at most {MAX_WAYPOINTS} waypoints')
    out = []
    for number, entry in enumerate(raw, start=1):
        if not isinstance(entry, dict):
            problems.append(f'waypoint {number} must be an object')
            continue
        thing, action = entry.get('object'), entry.get('action')
        if not isinstance(thing, str) or not WAYPOINT_OBJECT_PATTERN.match(thing):
            problems.append(f'waypoint {number}: {thing!r} is not a thing\'s name')
            continue
        if action not in WAYPOINT_ACTIONS:
            problems.append(f'waypoint {number}: {action!r} must be one of '
                            f'{", ".join(WAYPOINT_ACTIONS)}')
            continue
        out.append((thing, action))
    return tuple(out)


def _image(value, label, problems):
    if value is None or value == '':
        return None
    if not is_safe_image_path(value):
        problems.append(f'{label} {value!r} is not a picture inside the mission folder')
        return None
    return value


def _music(value, label, problems):
    if value is None or value == '':
        return None
    if not is_safe_music_path(value):
        problems.append(f'{label} {value!r} is not a sound file inside the mission folder')
        return None
    return value


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _strip_lighting(raw, label, problems) -> StripLighting:
    if not isinstance(raw, dict):
        problems.append(f'{label} must be an object')
        return StripLighting()
    color = raw.get('color', '#FFFFFF')
    if not isinstance(color, str) or not COLOR_PATTERN.match(color):
        problems.append(f'{label} colour must be like #FF8000')
        color = '#FFFFFF'
    brightness = raw.get('brightness', DEFAULT_LIGHT_BRIGHTNESS)
    if not _number(brightness) or not 0 <= brightness <= 1:
        problems.append(f'{label} brightness must be 0 to 1')
        brightness = DEFAULT_LIGHT_BRIGHTNESS
    blink_raw = raw.get('blink', {})
    if not isinstance(blink_raw, dict):
        problems.append(f'{label} blink must be an object')
        blink_raw = {}
    enabled = blink_raw.get('enabled', False)
    fade = blink_raw.get('fade', False)
    interval = blink_raw.get('interval_s', 1.0)
    if not isinstance(enabled, bool) or not isinstance(fade, bool):
        problems.append(f'{label} blink enabled and fade must be true or false')
        enabled, fade = False, False
    if not _number(interval) or not MIN_BLINK_INTERVAL_S <= interval <= MAX_BLINK_INTERVAL_S:
        problems.append(f'{label} blink interval must be {MIN_BLINK_INTERVAL_S:g} to '
                        f'{MAX_BLINK_INTERVAL_S:g} seconds')
        interval = 1.0
    return StripLighting(
        color=tuple(int(color[i:i + 2], 16) for i in (1, 3, 5)),
        brightness=float(brightness),
        blink=Blink(enabled=enabled, interval_s=float(interval), fade=fade))


def _lighting(raw, problems) -> Lighting | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        problems.append('lighting must be an object')
        return None
    same = raw.get('same_for_all', True)
    if not isinstance(same, bool):
        problems.append('lighting same_for_all must be true or false')
        same = True
    every = _strip_lighting(raw.get('all', {}), 'lighting for all strips', problems)
    strips_raw = raw.get('strips', {})
    if not isinstance(strips_raw, dict):
        problems.append('lighting strips must be an object')
        strips_raw = {}
    strips = []
    for strip_id, value in strips_raw.items():
        if not isinstance(strip_id, str) or not strip_id:
            problems.append('a lighting strip has no name')
            continue
        strips.append((strip_id, _strip_lighting(value, f'lighting for {strip_id}', problems)))
    return Lighting(same_for_all=same, all=every, strips=tuple(strips))


def _strip_lighting_dict(lit: StripLighting) -> dict:
    return {'color': '#{:02X}{:02X}{:02X}'.format(*lit.color),
            'brightness': lit.brightness,
            'blink': {'enabled': lit.blink.enabled, 'interval_s': lit.blink.interval_s,
                      'fade': lit.blink.fade}}


def _lighting_dict(lighting: Lighting | None):
    if lighting is None:
        return None
    return {'same_for_all': lighting.same_for_all,
            'all': _strip_lighting_dict(lighting.all),
            'strips': {strip_id: _strip_lighting_dict(lit) for strip_id, lit in lighting.strips}}


def lighting_from_dict(raw) -> tuple[Lighting | None, list[str]]:
    """Lighting in mission.json's form, read the way a mission's is, and its problems.

    For lighting kept outside a mission: the lighting between missions
    (lights/idle.py) is stored in the same form, so it is checked the same way.
    """
    problems: list[str] = []
    return _lighting(raw, problems), problems


def lighting_to_dict(lighting: Lighting | None):
    """The mission.json form of `lighting`; None stays None."""
    return _lighting_dict(lighting)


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
        'complete': {'image': mission.complete_image, 'music': mission.complete_music},
        'lighting': _lighting_dict(mission.lighting),
        'music': mission.music,
        'lander_game': mission.lander_game,
        'sim_scene': mission.sim_scene,
        'waypoints': [{'object': thing, 'action': action} for thing, action in mission.waypoints],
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
