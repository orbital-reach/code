"""
Where a fixed camera is, roughly: the place its name says (D-070).

docs/fiducial-tags.md s13. The corner cameras and the overhead one hang on
loose mounts nobody has measured, and a mount may slide. So a fixed camera
is not given a place in the robot's description, as the arm camera is. It
has a NOMINAL place, from config/camera_places.yaml: a ceiling corner of
the enclosure, or the middle of its ceiling, aimed at a spot near the arm,
with how far off that position and that aim may each be.

`reach_error` turns the two into how far off something seen through the
camera may be. It is wide on purpose (the operator, 2026-11-12: "really
rough"): a thing seen from a nominal place is somewhere near where it is
put, no more, and tag_objects keeps such a thing off /objects.

A camera finding its exact place from printed anchor tags at measured
spots was started the same day and set aside at the operator's word; this
is the part that needs nothing printed or measured.

Nothing here touches ROS; tag_objects is the node.
"""
from dataclasses import dataclass
import math
import pathlib

import numpy as np
import yaml

NOMINAL = 'nominal'


class PlacesError(RuntimeError):
    """camera_places.yaml or enclosure.yaml is missing, unreadable, or impossible."""


@dataclass(frozen=True)
class Place:
    """A camera's optical frame in base_link, and how far off it may be."""

    rotation: np.ndarray      # columns: the picture's right, its down, out of the lens
    position: np.ndarray      # metres
    error_m: float            # how far off the position may be, each way
    error_deg: float          # how far off the way it points may be
    source: str = NOMINAL     # where the place came from: only NOMINAL yet

    @property
    def pose(self):
        return self.rotation, self.position


def reach_error(place, distance_m):
    """
    Return how far off something `distance_m` from the lens may be, from the place alone.

    The position's error, and the aim's swung out to that distance. The two
    are added: nothing says they pull opposite ways.
    """
    return place.error_m + distance_m * math.tan(math.radians(min(place.error_deg, 89.0)))


def looking(position, aims_at, picture_top=(0.0, 0.0, 1.0)):
    """
    Return the optical frame of a camera at `position` aimed at `aims_at`.

    Its columns are the picture's right, its down and the way the lens
    looks. `picture_top` is the direction that is up in the picture: the
    ceiling for a camera held level, and for one that looks straight down,
    whichever wall is at the top of its picture.
    """
    position = np.asarray(position, dtype=np.float64)
    out = np.asarray(aims_at, dtype=np.float64) - position
    if np.linalg.norm(out) < 1e-9:
        raise PlacesError('a camera cannot aim at the spot it is at')
    out = out / np.linalg.norm(out)
    top = np.asarray(picture_top, dtype=np.float64)
    up = top - np.dot(top, out) * out
    if np.linalg.norm(up) < 1e-6:
        raise PlacesError('a camera aimed along its picture_top has no way up: '
                          'give picture_top the wall at the top of its picture')
    down = -up / np.linalg.norm(up)
    right = np.cross(down, out)
    return np.column_stack((right, down, out))


def enclosure_box(path):
    """Return (interior_min, interior_max) of arm_description's enclosure.yaml, metres."""
    path = pathlib.Path(path)
    try:
        data = yaml.safe_load(path.read_text())
        params = data['enclosure']['ros__parameters']
        low = [float(v) for v in params['interior_min']]
        high = [float(v) for v in params['interior_max']]
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError) as e:
        raise PlacesError(f'{path}: {e!r}') from e
    if len(low) != 3 or len(high) != 3 or not all(b > a for a, b in zip(low, high)):
        raise PlacesError(f'{path}: interior_min and interior_max must be three numbers '
                          'each, the second above the first')
    return np.array(low), np.array(high)


def _numbers(value, count):
    return (isinstance(value, list) and len(value) == count
            and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                    and math.isfinite(v) for v in value))


def parse_places(data, box, where='camera_places.yaml'):
    """
    Return camera id -> its nominal Place, from camera_places.yaml, loaded.

    `box` is the enclosure's (interior_min, interior_max). A camera's
    `corner` says where across it the camera hangs, at the ceiling: x and y
    each -1, 0 or 1, the back wall, the middle or the front wall, and the
    right wall, the middle or the left wall. Every problem is reported at
    once.
    """
    if not isinstance(data, dict):
        raise PlacesError(f'{where}: expected a mapping at the top')
    low, high = box
    cameras = data.get('cameras')
    problems = []
    if not isinstance(cameras, dict) or not cameras:
        problems.append(f'{where}: cameras must be a mapping of camera ids')
        cameras = {}
    places = {}
    for camera, raw in cameras.items():
        at = f'{where}: {camera}'
        if not isinstance(raw, dict):
            problems.append(f'{at} must be a mapping')
            continue
        corner = raw.get('corner')
        if not _numbers(corner, 2) or not all(v in (-1, 0, 1) for v in corner):
            problems.append(f'{at}: corner {corner!r} must be two of -1, 0 and 1')
            continue
        aims = raw.get('aims_at_m')
        if not _numbers(aims, 3):
            problems.append(f'{at}: aims_at_m {aims!r} must be three numbers, metres')
            continue
        top = raw.get('picture_top', [0.0, 0.0, 1.0])
        if not _numbers(top, 3) or not any(top):
            problems.append(f'{at}: picture_top {top!r} must be a direction, three numbers')
            continue
        error_m, error_deg = raw.get('error_m'), raw.get('error_deg')
        if not _numbers([error_m, error_deg], 2) or not error_m > 0 or not error_deg > 0:
            problems.append(f'{at}: error_m and error_deg must be positive numbers')
            continue
        share = (np.array(corner, dtype=np.float64) + 1.0) / 2.0
        position = np.array([low[0] + share[0] * (high[0] - low[0]),
                             low[1] + share[1] * (high[1] - low[1]), high[2]])
        try:
            rotation = looking(position, aims, top)
        except PlacesError as e:
            problems.append(f'{at}: {e}')
            continue
        places[camera] = Place(rotation, position, float(error_m), float(error_deg))
    if problems:
        raise PlacesError('\n'.join(problems))
    return places


def load_places(path, enclosure_path):
    """Read and check camera_places.yaml at `path`, against the enclosure at `enclosure_path`."""
    path = pathlib.Path(path)
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise PlacesError(f'{path}: {e}') from e
    return parse_places(data, enclosure_box(enclosure_path), where=str(path))


def corner_words(place, box):
    """Return where a nominal place is, in words: 'the front-left ceiling corner'."""
    low, high = box
    words = []
    for axis, (near, far) in enumerate((('back', 'front'), ('right', 'left'))):
        middle = (low[axis] + high[axis]) / 2.0
        if abs(place.position[axis] - middle) > 1e-6:
            words.append(far if place.position[axis] > middle else near)
    if len(words) == 2:
        return f'the {words[0]}-{words[1]} ceiling corner'
    if words:
        return f'the middle of the {words[0]} wall, at the ceiling'
    return 'the middle of the ceiling'


def inside(position, box, above_floor=0.0):
    """
    Return `position` moved to the nearest spot inside the enclosure.

    A thing cannot be outside the walls or above the ceiling, nor lower
    than standing on the floor, its centre `above_floor` over it; a rough
    place can put it there. Moving it to the nearest spot inside never
    takes it further from where it really is.
    """
    low, high = box
    low = np.array([low[0], low[1], min(low[2] + above_floor, high[2])])
    return np.minimum(np.maximum(np.asarray(position, dtype=np.float64), low), high)
