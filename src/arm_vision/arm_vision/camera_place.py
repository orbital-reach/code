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

**A LEARNED place (D-074, 2026-11-18)**: when the arm camera and a fixed
camera see the same still tag together, the arm camera's place for it is
a SPOT that says where the fixed camera is. PlaceLearner fits the camera's
pose to its spots, from the nominal place and pulled towards it, and
place_error says how far off a thing seen through that fit may be.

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
    source: str = NOMINAL     # where the place came from: NOMINAL, or LEARNED (D-074)
    # A learned place's fit, 6x6: its turn (rad) then its shift (m). None
    # for a nominal place. place_error carries it to the point seen.
    covariance: np.ndarray = None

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


def place_error(place, in_camera):
    """
    Return how far off the place may put a point at `in_camera`, the camera's optical frame.

    A nominal place: reach_error at the point's distance. A learned one:
    its fit's covariance carried to that point, at BOUND_SIGMAS, and never
    under MIN_ERROR_M. Near the spots it was learned from it is far finer
    than its error_m and error_deg added would say: the turn and the shift
    of a fit are not off independently.
    """
    a = np.asarray(in_camera, dtype=np.float64)
    if place.covariance is None:
        return reach_error(place, float(np.linalg.norm(a)))
    j = np.hstack((-_hat(place.rotation @ a), np.eye(3)))
    worst = float(np.linalg.eigvalsh(j @ place.covariance @ j.T).max())
    return max(BOUND_SIGMAS * math.sqrt(max(worst, 0.0)), MIN_ERROR_M)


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


# --- a place learned from the arm camera (D-074) ------------------------------
#
# When the arm camera and a fixed camera see the same still tag together, the
# arm camera says where the tag is in base_link (TF knows where the arm
# camera is), and the fixed camera where it is in its own optical frame. A
# few such SPOTS, spread out, say where the fixed camera is and how it is
# aimed: a weighted least-squares fit of its pose, with the nominal place as
# the starting guess and as a prior, so one spot moves it only as far as
# that spot can say. Positions only: a tag's orientation from across the
# enclosure is far worse than its position.

LEARNED = 'learned'
# error_m and error_deg are read as two standard deviations, in and out:
# the nominal place's are its prior, and a learned place says its own the
# same way. Where no spot says anything, the learned error is the nominal.
BOUND_SIGMAS = 2.0
# A tag's place in a picture is known far better across the line of sight
# than along it, where it comes from the tag's size in the picture.
# ESTIMATED: a quarter (placement.ERROR_SHARE gives no direction).
ACROSS_SHARE = 0.25
# Two spots closer than this in base_link are one place: the same still tag
# seen again carries the same error, and must not count as many. The newer
# replaces the older, at most every SPOT_REFRESH_S.
SAME_SPOT_M = 0.03
SPOT_REFRESH_S = 5.0
MAX_SPOTS = 20
# A spot further off the place learned than this many standard deviations
# is turned away. MOVED_AFTER of them in a row, each at a place of its own,
# and the camera is taken to have moved: it learns again from them.
GATE_SIGMAS = 4.0
MOVED_AFTER = 3
# A learned place never says it is finer than this. ESTIMATED: about what
# tags placed across the enclosure can say.
MIN_ERROR_M = 0.02
MIN_ERROR_DEG = 1.0
FIT_ITERATIONS = 12


@dataclass(frozen=True)
class Spot:
    """One tag seen at once by a fixed camera and by the arm camera."""

    in_camera: np.ndarray     # the tag's centre in the fixed camera's optical frame
    in_base: np.ndarray       # the same tag's centre in base_link, from the arm camera
    along_m: float            # one standard deviation of in_camera along its line of sight
    base_m: float             # one standard deviation of in_base, each way
    at: float = 0.0           # seconds, the node's clock


def _hat(v):
    return np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]])


def _exp(w):
    """Return the rotation of rotation vector `w`."""
    angle = float(np.linalg.norm(w))
    if angle < 1e-12:
        return np.eye(3) + _hat(w)
    k = _hat(np.asarray(w, dtype=np.float64) / angle)
    return np.eye(3) + math.sin(angle) * k + (1.0 - math.cos(angle)) * (k @ k)


def _log(r):
    """Return the rotation vector of rotation `r`, for turns well short of half a turn."""
    v = np.array([r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]]) / 2.0
    s = float(np.linalg.norm(v))
    angle = math.atan2(s, (np.trace(r) - 1.0) / 2.0)
    return v if s < 1e-12 else v * (angle / s)


def spot_covariance(spot, rotation):
    """How far off a spot may say the camera's view of it is, in base_link (3x3, m^2)."""
    out = np.asarray(spot.in_camera, dtype=np.float64)
    u = out / max(float(np.linalg.norm(out)), 1e-9)
    across = ACROSS_SHARE * spot.along_m
    in_camera = across ** 2 * np.eye(3) + (spot.along_m ** 2 - across ** 2) * np.outer(u, u)
    return rotation @ in_camera @ rotation.T + spot.base_m ** 2 * np.eye(3)


def fit(nominal, spots, iterations=FIT_ITERATIONS):
    """
    Return (rotation, position, covariance) of the camera's optical frame from `spots`.

    Gauss-Newton on a turn and a shift of the camera, from the nominal place
    and pulled towards it by its errors. The covariance, 6x6, is of the turn
    (rad, first three) and the shift (m, last three).
    """
    sd_turn = math.radians(nominal.error_deg) / BOUND_SIGMAS
    sd_shift = nominal.error_m / BOUND_SIGMAS
    prior = np.diag([sd_turn ** -2] * 3 + [sd_shift ** -2] * 3)
    r = np.array(nominal.rotation, dtype=np.float64)
    t = np.array(nominal.position, dtype=np.float64)
    h = prior
    for _ in range(iterations):
        h = prior.copy()
        g = np.concatenate((_log(r @ nominal.rotation.T) * sd_turn ** -2,
                            (t - nominal.position) * sd_shift ** -2))
        for s in spots:
            seen = r @ s.in_camera
            j = np.hstack((-_hat(seen), np.eye(3)))
            w = np.linalg.inv(spot_covariance(s, r))
            h += j.T @ w @ j
            g += j.T @ w @ (seen + t - s.in_base)
        step = -np.linalg.solve(h, g)
        r = _exp(step[:3]) @ r
        t = t + step[3:]
        if float(np.linalg.norm(step)) < 1e-10:
            break
    return r, t, np.linalg.inv(h)


def miss(estimate, spot):
    """How many standard deviations `spot` is off `estimate`, (rotation, position, covariance)."""
    r, t, cov = estimate
    seen = r @ spot.in_camera
    j = np.hstack((-_hat(seen), np.eye(3)))
    total = spot_covariance(spot, r) + j @ cov @ j.T
    off = seen + t - spot.in_base
    return math.sqrt(float(off @ np.linalg.solve(total, off)))


class PlaceLearner:
    """A fixed camera's place, from its nominal one and the spots it shares with the arm camera."""

    def __init__(self, nominal):
        self.nominal = nominal
        self.spots = []
        self.turned_away = []
        self.moves = 0
        self._estimate = None
        self.place = nominal

    def estimate(self):
        """(rotation, position, covariance) now: the nominal place's until a spot is taken."""
        if self._estimate is None:
            sd_turn = math.radians(self.nominal.error_deg) / BOUND_SIGMAS
            sd_shift = self.nominal.error_m / BOUND_SIGMAS
            return (self.nominal.rotation, self.nominal.position,
                    np.diag([sd_turn ** 2] * 3 + [sd_shift ** 2] * 3))
        return self._estimate

    def add(self, spot) -> str:
        """
        Take `spot` if it fits; say what came of it.

        'taken' (the place learned again), 'same' (a spot already held, too
        soon to refresh), 'turned away' (too far off the place learned), or
        'moved' (MOVED_AFTER turned away in a row, each at a place of its
        own: learned again from those, from the nominal place).
        """
        near = [s for s in self.spots if _gap(s, spot) <= SAME_SPOT_M]
        if near and all(spot.at - s.at < SPOT_REFRESH_S for s in near):
            return 'same'
        if miss(self.estimate(), spot) > GATE_SIGMAS:
            if all(_gap(s, spot) > SAME_SPOT_M for s in self.turned_away):
                self.turned_away.append(spot)
            if len(self.turned_away) < MOVED_AFTER:
                return 'turned away'
            self.spots, self.turned_away = self.turned_away, []
            self.moves += 1
            self._learn()
            return 'moved'
        self.turned_away = []
        self.spots = [s for s in self.spots if _gap(s, spot) > SAME_SPOT_M] + [spot]
        self.spots = self.spots[-MAX_SPOTS:]
        self._learn()
        return 'taken'

    def forget(self):
        """Back to the nominal place, as at the start."""
        self.spots, self.turned_away, self._estimate = [], [], None
        self.place = self.nominal

    def _learn(self):
        r, t, cov = self._estimate = fit(self.nominal, self.spots)
        sd_turn = math.sqrt(max(float(np.linalg.eigvalsh(cov[:3, :3]).max()), 0.0))
        sd_shift = math.sqrt(max(float(np.linalg.eigvalsh(cov[3:, 3:]).max()), 0.0))
        self.place = Place(r, t,
                           min(max(BOUND_SIGMAS * sd_shift, MIN_ERROR_M), self.nominal.error_m),
                           min(max(math.degrees(BOUND_SIGMAS * sd_turn), MIN_ERROR_DEG),
                               self.nominal.error_deg),
                           LEARNED, cov)


def _gap(a, b):
    return float(np.linalg.norm(np.asarray(a.in_base) - np.asarray(b.in_base)))
