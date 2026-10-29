"""Printed tags in a camera's pictures, as the camera tiles show them (D-052).

arm_vision's tag_detector publishes, per camera, every tag it finds in a
picture (contracts section 5). The bridge turns each message into a
`TagView` here, so nothing in ui/ imports a message type, and `ScanJudge`
decides which tags in it are ready to scan.

**READY MEANS BIG ENOUGH AND STILL.** The operator's plan
(docs/fiducial-tags.md s9): yellow while a tag is too far or moving, green
once it can be scanned. Big enough is `SCAN_MIN_PX` across in the picture,
which is where the real overhead camera placed every tag it saw on
2026-10-29 (s9: 70 to 100 px). Still is its centre staying within
`STILL_FRACTION` of its own size for `STEADY_S`, so a camera swept past a
tag does not light it, and a tag that is held is green in half a second.

**A TAG MAY BE MISSED FOR A PICTURE** without starting over: the detector
looks at about nine pictures a second on the overhead camera (8.8 measured,
2026-10-29), and one blurred one should not turn a held tag yellow again.
Gone for longer than `GAP_S`, which two missed pictures in a row are, it is
forgotten.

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

SCAN_MIN_PX = 70.0
STEADY_S = 0.5
STILL_FRACTION = 0.25
GAP_S = 0.3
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


class ScanJudge:
    """Which tags in one camera's view are ready to scan. Pure: the clock is passed in."""

    def __init__(self, min_px=SCAN_MIN_PX, steady_s=STEADY_S,
                 still_fraction=STILL_FRACTION, gap_s=GAP_S):
        self.min_px = min_px
        self.steady_s = steady_s
        self.still_fraction = still_fraction
        self.gap_s = gap_s
        # tag id -> (centre the still run started at, when it started, last seen)
        self._runs = {}

    def update(self, view: TagView, now: float) -> frozenset:
        """Take one view; return the ids in it that are ready."""
        ready = set()
        for tag in view.tags:
            anchor, since, last = self._runs.get(tag.id, (None, now, now))
            cx, cy = tag.center
            if (anchor is None or now - last > self.gap_s
                    or math.hypot(cx - anchor[0], cy - anchor[1])
                    > self.still_fraction * max(tag.side_px, 1.0)):
                anchor, since = (cx, cy), now
            self._runs[tag.id] = (anchor, since, now)
            if tag.side_px >= self.min_px and now - since >= self.steady_s:
                ready.add(tag.id)
        for tag_id in [t for t, run in self._runs.items() if now - run[2] > self.gap_s]:
            del self._runs[tag_id]
        return frozenset(ready)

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


def label(tag_id: int, names: dict) -> str:
    """What the tile writes beside an outline: the name, or the number."""
    name = names.get(tag_id)
    return name.capitalize() if name else f'Tag {tag_id}'
