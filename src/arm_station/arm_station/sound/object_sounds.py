"""Sounds on tagged objects (D-062): which plays, how loud, and how clear.

A teacher may give an object a sound (objects/model.py). The user's rules,
2026-11-06:

- **Silent until a camera has seen its tag.** Before that the station has
  no idea where the sound would come from. Seen once, it keeps playing
  (until a mission opens or closes, `forget`), wherever the cameras look.
- **Faint, muffled and under static** while it is far from the arm.
- **Only the nearest is ever "sort of loud".** It grows louder and clearer
  as the arm's tool comes near it: from `far_m` off it starts to, and at
  `near_m` it is at `near` and clear. Every other one stays faint, so they
  cannot all be loud at once and blur together.
- **Truly loud only when scanned.** A scan opens the object's card, and
  its sound plays from the start, once, in full; every other object is
  quiet while a card is open. Closing the card silences that object until
  it is scanned again, when it plays in full once more.
- **An Options switch mutes them all** (off by default): `read_muted`.

`sound_near` false on an object keeps it silent until scanned: then only
its card plays it.

**Left or right by where it is from the arm** (D-064): the station's
speakers are a stereo pair (the user's, 2026-11-06, on the OptiPlex's
jack). A heard sound is panned by its bearing from the arm's base against
the way the arm faces over the table (the tcp's own bearing): one on the
arm's left plays from the left speaker, one ahead or behind from both. A
card's sound plays from both. The radar and the sound finder (radar/) use
the same bearing, so what they show matches what is heard.

Distances are the arm's tool point (`tcp`) to the object's centre, both in
base_link, from /objects: the twin's truth in the simulation (arm_gazebo's
sim_objects), the tag localiser on the real arm (arm_vision's
tag_objects). An object a camera has seen but nothing has placed has no
distance, and stays faint.

**A fixed camera's rough place gives a direction, not a distance**
(D-073). On the real arm a thing only a corner or the overhead camera has
seen is not on /objects, only on /objects/vicinity, up to about half a
metre out (D-070). Its sound pans by that place, so it starts from
roughly the right side, but it stays faint: it is never the nearest, nor
louder for the tool coming to a place that may be the wrong one. Once
the arm camera places it, it is on /objects, and distance counts again.

No ROS, no Qt and no GStreamer here: the sound node hands in what it heard
and plays the `Mix` that comes back (sound/object_player.py), so the rules
are tested on their own (test_object_sounds.py). The levels are gains on
the file as recorded, as the music's are (sound/node.py), and every one is
a node parameter. **All of them are ESTIMATED**, chosen before anyone had
listened: the user is to tune them by ear (docs/sound.md s9).
"""

from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path

# Gains on the sound as recorded. The music plays at 0.5 (sound/node.py).
# Raised 2026-11-10 from 0.06 and 0.3, both still ESTIMATED: the operator
# heard them under the music until the arm was right beside the object.
# The music now dips under them too (music_under).
FAINT_VOLUME = 0.15         # every heard object, far off
NEAR_VOLUME = 0.9           # the nearest, at near_m or closer
FULL_VOLUME = 1.0           # on its card
FULL_UNDER_VOICE = 0.25     # on its card while LISTEN reads it
STATIC_VOLUME = 0.025       # the hiss under the faint ones; gone near one
VOICE_DUCK = 0.3            # the faint ones and the static, while a page is read

# Metres from the tcp to the object's centre. From far_m in, the nearest
# grows louder and clearer; at near_m it is as loud and clear as it gets.
# A 30 mm block's centre is 15 mm under the tcp at its closest. FAR_M was
# 0.30 until 2026-11-10, when the box grew to +-0.381 m and the operator
# asked for the sounds to carry: ESTIMATED, as the levels are.
FAR_M = 0.50
NEAR_M = 0.06

# s. A tag a camera saw this recently is IN VIEW, for the radar (2026-11-10).
# A held tag is found in some pictures and missed in others, so a second
# bridges the misses, as the camera tiles' afterimage does (D-052).
IN_VIEW_S = 1.0

# The low-pass filter's cutoff, Hz: muffled far off, open close to. 30 kHz
# is past any file's Nyquist frequency, where the filter changes nothing
# (measured, object_player.py). Muffled at 800 Hz with a gentle slope, not
# lower or steeper: measured 2026-11-06, a 4-pole filter at 500 Hz took the
# seed satellite's 1-1.3 kHz beeps to -72 dBFS at the faint level, silence
# 28 dB under the static, where this keeps it at -44.6 (-42.4 unfiltered)
# with its upper harmonics gone. Every seed sound's levels: docs/sound.md s9.
MUFFLED_HZ = 800.0
CLEAR_HZ = 30000.0

# How far to the sides a sound is panned: 1 is all the way into one
# speaker, 0 is no panning. ESTIMATED: short of all the way, so no sound
# leaves one speaker silent.
PAN_WIDTH = 0.8
# The tcp nearer the base's axis than this has no bearing to face along:
# the last one is kept.
MIN_HEADING_RADIUS_M = 0.03

BEACON = 'beacon'           # loops, faint to sort of loud
CARD = 'card'               # once from the start, in full
NO_TAG = -1

SETTINGS_FILE = 'object_sounds'
MUTED = 'muted'


@dataclass(frozen=True)
class ObjectSound:
    """One object's sound: its tag, its file, and whether it is heard before a scan."""

    tag: int
    path: Path
    near: bool = True


@dataclass(frozen=True)
class Level:
    """How one object's sound should play now."""

    volume: float
    clarity: float          # 0 muffled under static, 1 as recorded
    mode: str = BEACON
    # Which scan this card is: a new number starts the sound over.
    scan: int = 0
    pan: float = 0.0        # -1 left speaker, 0 both, 1 right

    @property
    def cutoff_hz(self) -> float:
        return cutoff_hz(self.clarity)


@dataclass(frozen=True)
class Mix:
    """Everything the player should be doing: each tag's level, and the static."""

    sounds: dict = field(default_factory=dict)      # tag -> Level
    static: float = 0.0


def cutoff_hz(clarity: float) -> float:
    """The filter's cutoff for a clarity: evenly in octaves from muffled to clear."""
    clarity = min(max(clarity, 0.0), 1.0)
    return MUFFLED_HZ * (CLEAR_HZ / MUFFLED_HZ) ** clarity


def music_under(level, duck, loudest, near=NEAR_VOLUME) -> float:
    """The music's gain under the loudest object sound playing (2026-11-10).

    Its own `level` with none playing, down to `duck` as that one reaches
    `near`, so an object is heard over the music before the arm is beside
    it. A card's sound and the voice duck it all the way (sound/node.py).
    """
    share = min(max(loudest / near, 0.0), 1.0) if near > 0 else 0.0
    return level - (level - duck) * share


def heading(arm, last=None):
    """The way the arm faces over the table, rad from base_link's +x: the tcp's bearing.

    `last` when the tcp is too near the base's axis to say, or unknown.
    """
    if arm is None or math.hypot(arm[0], arm[1]) < MIN_HEADING_RADIUS_M:
        return last
    return math.atan2(arm[1], arm[0])


def relative_bearing(position, facing):
    """Where `position` is from the arm's base, rad from `facing`, -pi to pi; + is to its left."""
    if position is None or facing is None:
        return None
    turn = math.atan2(position[1], position[0]) - facing
    return math.atan2(math.sin(turn), math.cos(turn))


def pan_for(position, facing, width=PAN_WIDTH) -> float:
    """-1 the left speaker to 1 the right: a thing on the arm's left is heard on the left."""
    bearing = relative_bearing(position, facing)
    return 0.0 if bearing is None else -width * math.sin(bearing)


def pan_gain(pan: float) -> float:
    """What keeps a panned sound as loud as a centred one.

    The player's panner puts (1 - p) / 2 of a mono sound in the left and
    (1 + p) / 2 in the right (audiopanorama's psychoacoustic method,
    measured 2026-11-06), so its power is (1 + p^2) / 2 of the mono's. This
    brings it back to the mono's, whatever the pan, and never raises a peak
    over the mono's own.
    """
    return math.sqrt(2.0 / (1.0 + pan * pan))


def closeness(distance, far_m=FAR_M, near_m=NEAR_M) -> float:
    """0 at far_m or further (or unknown), 1 at near_m or nearer, straight between."""
    if distance is None:
        return 0.0
    if far_m <= near_m:
        return 1.0 if distance <= near_m else 0.0
    return min(max((far_m - distance) / (far_m - near_m), 0.0), 1.0)


class ObjectSoundRules:
    """The rules above, as state. Pure: times and positions are passed in."""

    def __init__(self, faint=FAINT_VOLUME, near=NEAR_VOLUME, full=FULL_VOLUME,
                 full_under_voice=FULL_UNDER_VOICE, static=STATIC_VOLUME,
                 voice_duck=VOICE_DUCK, far_m=FAR_M, near_m=NEAR_M, pan_width=PAN_WIDTH):
        self.faint, self.near, self.full = faint, near, full
        self.full_under_voice = full_under_voice
        self.static, self.voice_duck = static, voice_duck
        self.far_m, self.near_m = far_m, near_m
        self.pan_width = pan_width
        self.facing = None          # the arm's heading, rad, as last known
        self.seen = {}              # tag -> when a camera first saw it
        self.last_seen = {}         # tag -> when a camera last saw it
        self.scanned = set()        # a card opened, since the mission began
        self.silenced = set()       # scanned, card closed: quiet until scanned again
        self.card = None            # the tag whose card is open, or None
        self.scans = 0              # +1 at every card shown: its sound starts over
        self.muted = False

    # --- what happened -----------------------------------------------------

    def saw(self, tags, now: float) -> list:
        """A camera saw these tags. Returns the ones heard for the first time."""
        new = [t for t in tags if t != NO_TAG and t not in self.seen]
        for tag in new:
            self.seen[tag] = now
        for tag in tags:
            if tag != NO_TAG:
                self.last_seen[tag] = now
        return new

    def in_view(self, tag, now: float, within=IN_VIEW_S) -> bool:
        """Whether a camera has seen `tag` in the last `within` seconds."""
        last = self.last_seen.get(tag)
        return last is not None and now - last <= within

    def show_card(self, tag) -> None:
        """A scan opened `tag`'s card, or another scan replaced it.

        The card it replaced was left, so that object goes quiet as a
        closed one does.
        """
        if self.card is not None and self.card != tag:
            self.silenced.add(self.card)
        self.card = tag
        self.scans += 1
        if tag != NO_TAG:
            self.seen.setdefault(tag, 0.0)
            self.scanned.add(tag)

    def close_card(self) -> None:
        if self.card is not None:
            self.silenced.add(self.card)
        self.card = None

    def forget(self) -> None:
        """A mission opened or closed: nothing heard yet, nothing silenced."""
        self.seen.clear()
        self.last_seen.clear()
        self.silenced.clear()
        self.scanned.clear()

    # --- what to play ------------------------------------------------------

    def mix(self, sounds: dict, positions: dict, arm=None, speaking=False, rough=()) -> Mix:
        """The Mix for now.

        `sounds`: tag -> ObjectSound, every object that has one.
        `positions`: tag -> (x, y, z), where each is, base_link.
        `arm`: the tcp's (x, y, z) in base_link, or None if not known.
        `speaking`: the voice is reading something.
        `rough`: the tags whose place in `positions` is only a fixed
        camera's (D-073): it pans their sound, and gives them no distance.
        """
        self.facing = heading(arm, self.facing)
        if self.muted:
            return Mix()
        if self.card is not None:
            sound = sounds.get(self.card)
            if sound is None:
                return Mix()
            volume = self.full_under_voice if speaking else self.full
            return Mix({self.card: Level(volume, 1.0, CARD, self.scans)})
        heard = [tag for tag, sound in sounds.items()
                 if sound.near and tag in self.seen and tag not in self.silenced]
        if not heard:
            return Mix()
        # A rough place may be half a metre out (D-070): near enough for a
        # direction, not to say the tool is beside the thing.
        distances = {tag: None if tag in rough else _distance(arm, positions.get(tag))
                     for tag in heard}
        placed = [tag for tag in heard if distances[tag] is not None]
        nearest = min(placed, key=lambda tag: (distances[tag], tag)) if placed else None
        near = closeness(distances.get(nearest), self.far_m, self.near_m)
        duck = self.voice_duck if speaking else 1.0
        levels = {}
        for tag in heard:
            pan = pan_for(positions.get(tag), self.facing, self.pan_width)
            if tag == nearest:
                levels[tag] = Level(duck * (self.faint + (self.near - self.faint) * near), near,
                                    pan=pan)
            else:
                levels[tag] = Level(duck * self.faint, 0.0, pan=pan)
        return Mix(levels, duck * self.static * (1.0 - near))

    def heard(self, sounds: dict, positions: dict, mix) -> list:
        """Every object seen since the mission began, as the radar draws it, by tag."""
        out = []
        for tag in sorted(self.seen):
            level = mix.sounds.get(tag)
            out.append(Heard(tag=tag, position=positions.get(tag),
                             scanned=tag in self.scanned, has_sound=tag in sounds,
                             volume=level.volume if level else 0.0,
                             clarity=level.clarity if level else 0.0,
                             pan=level.pan if level else 0.0))
        return out


@dataclass(frozen=True)
class Heard:
    """One seen object, for the radar and the sound finder (D-064)."""

    tag: int
    position: tuple = None      # (x, y, z) base_link, or None if never placed
    scanned: bool = False
    has_sound: bool = False
    volume: float = 0.0
    clarity: float = 0.0
    pan: float = 0.0


def _distance(a, b):
    if a is None or b is None:
        return None
    return math.dist(a, b)


# --- which objects have a sound ----------------------------------------------

def read_sounds(root) -> dict:
    """tag -> ObjectSound for every object in `root`/objects with a playable sound.

    Read only, file by file, never through objects/store.py's ObjectStore:
    that tidies the folder as it opens, under a teacher's save in progress.
    A folder that will not parse costs that object, as in the store.
    """
    from arm_station.objects import model
    from arm_station.objects.store import OBJECT_FILE, OBJECTS_DIR
    from arm_station.sound import library
    found = {}
    folder = Path(root) / OBJECTS_DIR
    try:
        entries = sorted(folder.iterdir())
    except OSError:
        return found
    for entry in entries:
        if not entry.is_dir() or not entry.name.startswith('tag_'):
            continue
        try:
            obj = model.from_dict(json.loads((entry / OBJECT_FILE).read_text(encoding='utf-8')))
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        if not obj.sound:
            continue
        path = entry / obj.sound
        if library.playable(path, root):
            found[obj.tag] = ObjectSound(obj.tag, path, obj.sound_near)
    return found


# --- Options' mute switch ----------------------------------------------------------

def settings_file(config_home=None) -> Path:
    base = config_home or os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / SETTINGS_FILE


def read_muted(config_home=None) -> bool:
    """Whether Options has muted the objects' sounds. No file: not muted."""
    try:
        return settings_file(config_home).read_text(encoding='utf-8').split()[:1] == [MUTED]
    except OSError:
        return False


def save_muted(muted: bool, config_home=None) -> Path:
    path = settings_file(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text((MUTED if muted else 'on') + '\n', encoding='utf-8')
    os.replace(temp, path)
    return path
