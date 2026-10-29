"""Printed tags in a camera's pictures, as the camera tiles show them (D-052).

arm_vision's tag_detector publishes, per camera, every tag it finds in a
picture (contracts section 5). The bridge turns each message into a
`TagView` here, so nothing in ui/ imports a message type, and `ScanJudge`
decides which tags in it are ready to scan.

**READY MEANS SEEN `READY_SIGHTINGS` TIMES IN ROUGHLY ONE SPOT.** The
operator, 2026-10-29: "if the object has been detected in roughly one spot
for a couple of times, it becomes clickable". Yellow until then, green
after. Roughly one spot is moving slower than `STILL_FRACTION` of its own
size per `STEADY_S`, sighting to sighting (or under `JITTER_FRACTION`
between two, for a hand's tremor): a camera swept past a tag does not light
it, and a hand drifting slowly does not turn it yellow again. No size
limit: a tag whose number decoded is the right number at any size (the
first rule wanted 70 px, and from 3 ft the cube's tag is about 45); size
only matters for the distance, which the tile shows beside the name.

**A TAG STAYS ON SCREEN FOR `HOLD_S` AFTER IT WAS LAST SEEN**, where it was
last seen, drawn dashed, and keeps its green: an afterimage (D-052,
2026-10-29). Held in the operator's hand 20-34 cm from the overhead camera,
70-127 px across, the cube's tag was found in only 29-86% of pictures, five
seconds at a time (the detector's log), so a rule that forgot it after one
or two misses dropped the lock all the time. Gone longer than `HOLD_S`, it
is forgotten.

**NAMES COME FROM arm_vision's tags.yaml**, the one place a tag is written
down. A station without arm_vision installed still draws every outline,
labelled by number.
"""

import math
import pathlib
from dataclasses import dataclass

import yaml

# Topic suffix beside the camera's own, contracts section 5.
TAGS_SUFFIX = 'tags'

READY_SIGHTINGS = 3
STEADY_S = 0.5
STILL_FRACTION = 0.25
JITTER_FRACTION = 0.1
HOLD_S = 1.0
# A tile stops drawing outlines this long after the detector's last word:
# a stopped detector must not leave boxes over a moving picture.
TAGS_STALE_S = 1.0


@dataclass(frozen=True)
class SeenTag:
    """One tag in one picture: its number, corners, size and distance."""

    id: int
    corners: tuple          # four (x, y) picture pixels, in printed order
    side_px: float
    distance_m: float = None  # None when the camera is not calibrated

    @property
    def center(self) -> tuple:
        xs, ys = zip(*self.corners)
        return sum(xs) / 4.0, sum(ys) / 4.0


@dataclass(frozen=True)
class TagView:
    """Everything one detector message said: the picture size and its tags."""

    width: int
    height: int
    tags: tuple = ()


@dataclass(frozen=True)
class Scan:
    """A student scanned a tag: which, by which camera, and how far away."""

    camera_id: str
    camera_label: str
    tag_id: int
    name: str                 # the label the tile drew
    distance_m: float = None  # None when the camera is not calibrated


def tags_topic(camera) -> str:
    return f'{camera.namespace}/{TAGS_SUFFIX}'


def view_from_msg(msg) -> TagView:
    """Translate an arm_interfaces/TagDetections at the bridge's boundary."""
    seen = []
    for d in msg.tags:
        distance = None
        if d.has_pose:
            p = d.pose.position
            distance = math.sqrt(p.x * p.x + p.y * p.y + p.z * p.z)
        seen.append(SeenTag(id=int(d.id),
                            corners=tuple(zip(map(float, d.corners_x),
                                              map(float, d.corners_y))),
                            side_px=float(d.side_px), distance_m=distance))
    return TagView(width=int(msg.width), height=int(msg.height), tags=tuple(seen))


@dataclass(frozen=True)
class Judgement:
    """What to draw for one camera: tags seen now and held ones, and which are green."""

    view: TagView
    ready: frozenset = frozenset()
    held: frozenset = frozenset()   # not in this picture: drawn where last seen


class ScanJudge:
    """Which tags in one camera's view are ready to scan. Pure: the clock is passed in."""

    def __init__(self, sightings=READY_SIGHTINGS, steady_s=STEADY_S,
                 still_fraction=STILL_FRACTION, hold_s=HOLD_S):
        self.sightings = sightings
        self.steady_s = steady_s
        self.still_fraction = still_fraction
        self.hold_s = hold_s
        # tag id -> (the tag as last seen, when, sightings in its still run)
        self._runs = {}

    def update(self, view: TagView, now: float) -> Judgement:
        """Take one view; return what to draw, held tags included."""
        seen = set()
        for tag in view.tags:
            seen.add(tag.id)
            last, last_at, count = self._runs.get(tag.id, (None, now, 0))
            if last is None or now - last_at > self.hold_s or self._fast(last, last_at, tag, now):
                count = 0
            self._runs[tag.id] = (tag, now, count + 1)
        for tag_id in [t for t, run in self._runs.items() if now - run[1] > self.hold_s]:
            del self._runs[tag_id]
        ready = frozenset(tag_id for tag_id, (_, _, count) in self._runs.items()
                          if count >= self.sightings)
        held = [run[0] for tag_id, run in self._runs.items() if tag_id not in seen]
        shown = TagView(view.width, view.height, tuple(view.tags) + tuple(held))
        return Judgement(view=shown, ready=ready,
                         held=frozenset(t.id for t in held))

    def _fast(self, last, last_at, tag, now) -> bool:
        """Faster than STILL_FRACTION of its size per STEADY_S, since its last sighting.

        A step under JITTER_FRACTION of its size is still whatever the time:
        a hand's tremor flips a few pixels each way between pictures.
        """
        (x0, y0), (x1, y1) = last.center, tag.center
        side = max(tag.side_px, 1.0)
        allowed = max(JITTER_FRACTION * side,
                      self.still_fraction * side * (now - last_at) / self.steady_s)
        return math.hypot(x1 - x0, y1 - y0) > allowed

    def reset(self) -> None:
        self._runs.clear()


def tag_catalog_path():
    """arm_vision's tags.yaml, or None where arm_vision is not installed."""
    try:
        from ament_index_python.packages import (get_package_share_directory,
                                                 PackageNotFoundError)
    except ImportError:
        return None
    try:
        share = get_package_share_directory('arm_vision')
    except PackageNotFoundError:
        return None
    return pathlib.Path(share) / 'config' / 'tags.yaml'


def load_names(path=None) -> dict:
    """Tag number -> name, from tags.yaml. {} if it cannot be read.

    Soft, like the station's other optional lists: a catalog that will not
    load costs the labels, never the cameras window.
    """
    path = path or tag_catalog_path()
    if path is None:
        return {}
    try:
        data = yaml.safe_load(pathlib.Path(path).read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}
    names = {}
    for entry in data.get('tags') or ():
        if isinstance(entry, dict) and 'id' in entry:
            names[int(entry['id'])] = str(entry.get('name') or '').strip()
    return names


def distance_text(metres: float) -> str:
    """'23 cm' from the lens, as the tile and the card both say it."""
    return f'{100 * metres:.0f} cm'


def label(tag_id: int, names: dict) -> str:
    """What the tile writes beside an outline: the name, or the number."""
    name = names.get(tag_id)
    return name.capitalize() if name else f'Tag {tag_id}'
