"""
Printed tags: what each one is, finding them in a picture, and where they are.

D-042. A tag is an AprilTag of the 36h11 family, printed from config/tags.yaml
by make_tag_sheet and stuck on something in the enclosure. Its number says
which thing it is; its four corners, with the camera's calibration and the
tag's printed size, say where the thing is and which way it faces. The first
is all scan-to-learn needs, the second is what assisted mode will need.

Nothing here touches ROS, so all of it is testable on plain arrays.
tag_detector is the node that feeds it pictures.

OPENCV, NOT apriltag_ros. OpenCV 4.6 is already on the station host with the
36h11 family in cv2.aruco (checked 2026-10-20), and Python is preferred here.
That OpenCV is the older function API: detectMarkers and
DetectorParameters_create, not the ArucoDetector class of 4.7.
docs/fiducial-tags.md has what would overturn the choice.

THE SIZE IS THE BLACK SQUARE. size_mm is the edge of the black border, not of
the white margin around it and not of the paper it is cut from. It is what
OpenCV's corners mark, so it is what a pose needs, and the sheet draws
exactly that edge.

CORNERS ARE IN PRINTED ORDER: top-left, top-right, bottom-right, bottom-left
of the tag as it came off the printer, however it is turned in the picture.
OpenCV gives them that way, and `locate` relies on it.
"""
from dataclasses import dataclass, replace
import json
import math
import pathlib

from arm_vision import placement as place
import cv2
import numpy as np
import yaml

# What a tag in the catalog is for. Only `test` is printed yet; the rest
# name what scan-to-learn and assisted mode will use (docs/fiducial-tags.md).
ROLES = {
    'test': 'the size test sheet: says which sizes a camera can read',
    'object': 'on something students find and scan',
    'place': 'where something is to be put down',
    'anchor': 'fixed at a measured spot, so a camera can find itself',
}

# SUBPIX, measured 2026-10-20 on a 1600x1200 synthetic picture with three
# tags: 6.9 ms a picture, against 7.1 for no refinement and 20.7 for
# OpenCV's AprilTag refinement. It sharpens the corners a pose is built on
# for nothing.
CORNER_REFINEMENT = cv2.aruco.CORNER_REFINE_SUBPIX


class CatalogError(RuntimeError):
    """tags.yaml is missing, unreadable, or says something impossible."""


@dataclass(frozen=True)
class Tag:
    """One printed tag, as the catalog lists it."""

    id: int  # noqa: A003 - the tag's number, as the message names it
    name: str
    size_mm: float
    role: str
    # What it is on, for assisted mode (placement.py): the thing's box in mm,
    # () if not said, and where on it the tag is.
    box_mm: tuple = ()
    placement: place.Placement = place.Placement()
    # A teacher's 3D model of it (D-052), to draw: its file, the file's
    # units, and its box's centre in mm in the model's own axes.
    model_path: str = ''
    model_units: str = 'mm'
    model_centre_mm: tuple = ()

    @property
    def size_m(self) -> float:
        return self.size_mm / 1000.0


@dataclass(frozen=True)
class Catalog:
    """Every tag that has been printed, and the family they come from."""

    dictionary: str
    tags: tuple

    def get(self, tag_id):
        """Return the Tag with this number, or None if it is not listed."""
        for tag in self.tags:
            if tag.id == tag_id:
                return tag
        return None

    def with_role(self, role):
        return tuple(t for t in self.tags if t.role == role)


def dictionary(name):
    """Return the OpenCV dictionary called `name`, e.g. DICT_APRILTAG_36h11."""
    if not name.startswith('DICT_') or not hasattr(cv2.aruco, name):
        raise CatalogError(f'{name!r} is not an OpenCV tag family')
    return cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, name))


def family_size(name):
    """Return how many tags the family has: their numbers are 0 to this - 1."""
    return dictionary(name).bytesList.shape[0]


def parse_catalog(data, where='tags.yaml'):
    """Return the Catalog `data` (tags.yaml, loaded) describes."""
    problems = []
    if not isinstance(data, dict):
        raise CatalogError(f'{where}: expected a mapping at the top')
    name = data.get('dictionary')
    try:
        count = family_size(name) if isinstance(name, str) else None
    except CatalogError as e:
        problems.append(f'{where}: {e}')
        count = None
    if count is None and not problems:
        problems.append(f'{where}: no dictionary named')

    raw_tags = data.get('tags')
    if not isinstance(raw_tags, list):
        problems.append(f'{where}: tags must be a list')
        raw_tags = []
    tags, seen = [], set()
    for number, raw in enumerate(raw_tags, start=1):
        at = f'{where}: tag {number}'
        if not isinstance(raw, dict):
            problems.append(f'{at} must be a mapping')
            continue
        tag_id = raw.get('id')
        if not isinstance(tag_id, int) or isinstance(tag_id, bool):
            problems.append(f'{at}: id {tag_id!r} must be a whole number')
            continue
        at = f'{where}: tag {tag_id}'
        if count is not None and not 0 <= tag_id < count:
            problems.append(f'{at}: {name} only has 0 to {count - 1}')
        if tag_id in seen:
            problems.append(f'{at} is listed twice')
        seen.add(tag_id)
        size = raw.get('size_mm')
        if (not isinstance(size, (int, float)) or isinstance(size, bool)
                or not size > 0):
            problems.append(f'{at}: size_mm {size!r} must be a positive number')
            size = 0.0
        role = raw.get('role')
        if role not in ROLES:
            problems.append(f'{at}: role {role!r} must be one of {", ".join(ROLES)}')
        label = raw.get('name')
        if not isinstance(label, str) or not label.strip():
            problems.append(f'{at} needs a name')
            label = ''
        box, placed = _on_what(raw, at, problems)
        tags.append(Tag(id=tag_id, name=label, size_mm=float(size), role=role,
                        box_mm=box, placement=placed))
    if problems:
        raise CatalogError('\n'.join(problems))
    return Catalog(dictionary=name, tags=tuple(sorted(tags, key=lambda t: t.id)))


def _on_what(raw, at, problems):
    """(box_mm, Placement) of a tags.yaml entry: its optional box_mm, face, up, offset_mm."""
    box = raw.get('box_mm', [])
    if (not isinstance(box, list) or len(box) not in (0, 3)
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
                       for v in box)):
        problems.append(f'{at}: box_mm {box!r} must be three positive numbers')
        box = []
    offset = raw.get('offset_mm', [0.0, 0.0])
    placed = place.Placement(face=raw.get('face', 'top'), up=raw.get('up', '') or '',
                             offset_mm=tuple(offset) if isinstance(offset, list) else offset)
    problems.extend(f'{at}: {p}' for p in place.problems(placed, box or None))
    return tuple(float(v) for v in box), placed


def load_catalog(path):
    """Read and check tags.yaml at `path`."""
    path = pathlib.Path(path)
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise CatalogError(f'{path}: {e}') from e
    return parse_catalog(data, where=str(path))


# Teachers' objects (D-052): the station's OBJECTS AND TAGS writes one
# folder per object, and its object.json carries the tag's number and its
# real, measured size. Only those two (and the name) are read here; the
# rest is the station's (arm_station/objects/model.py). An object whose tag
# tags.yaml already lists is ignored and reported: tags.yaml is the
# station's own and is not a teacher's to override.
OBJECT_FILE = 'object.json'


def object_files(folder):
    """Return the object.json under each object folder in `folder`, sorted."""
    folder = pathlib.Path(folder)
    if not folder.is_dir():
        return []
    return sorted(p / OBJECT_FILE for p in folder.iterdir()
                  if p.is_dir() and not p.name.startswith('.')
                  and (p / OBJECT_FILE).is_file())


def with_objects(catalog, folder):
    """Return (catalog with the teachers' objects added, problems)."""
    added, problems = [], []
    count = family_size(catalog.dictionary)
    for path in object_files(folder):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            tag_id, size = data['tag'], data['size_mm']
            name = str(data.get('name') or '').strip() or f'object {tag_id}'
        except (OSError, ValueError, KeyError, TypeError) as e:
            problems.append(f'{path}: {e}')
            continue
        if (not isinstance(tag_id, int) or isinstance(tag_id, bool)
                or not 0 <= tag_id < count):
            problems.append(f'{path}: tag {tag_id!r} is not a {catalog.dictionary} number')
        elif not isinstance(size, (int, float)) or isinstance(size, bool) or not size > 0:
            problems.append(f'{path}: size_mm {size!r} must be a positive number')
        elif any(t.id == tag_id for t in added) or (
                catalog.get(tag_id) is not None and catalog.get(tag_id).role != 'object'):
            problems.append(f'{path}: tag {tag_id} is already listed; ignored')
        elif catalog.get(tag_id) is not None:
            # One of this file's own objects (#501, the test cube), described
            # by a teacher too (2026-11-10): the teacher's name, and model if
            # it has one, at the size this file gives, because the paper is
            # already printed and that is its measured size.
            station = catalog.get(tag_id)
            tag = _teachers_tag(tag_id, name, station.size_mm, data, path, problems)
            if not tag.box_mm:
                tag = replace(tag, box_mm=station.box_mm, placement=station.placement)
            added.append(tag)
        else:
            added.append(_teachers_tag(tag_id, name, float(size), data, path, problems))
    replaced = {t.id for t in added}
    kept = tuple(t for t in catalog.tags if t.id not in replaced)
    return (Catalog(dictionary=catalog.dictionary,
                    tags=tuple(sorted(kept + tuple(added), key=lambda t: t.id))),
            problems)


def _teachers_tag(tag_id, name, size, data, path, problems):
    """
    Return the Tag an object.json describes, with its model and placement.

    The station's objects/model.py writes these, and checks them; read
    softly here, so an object with a placement this cannot use is still
    seen and named, only not placed as a box.
    """
    tag = Tag(id=tag_id, name=name, size_mm=size, role='object')
    model_file = data.get('model_file') or ''
    box = data.get('model_size_mm') or []
    if not model_file or not isinstance(box, list) or len(box) != 3:
        return tag
    offset = data.get('tag_offset_mm', [0.0, 0.0])
    placed = place.Placement(face=data.get('tag_face', 'top'), up=data.get('tag_up', '') or '',
                             offset_mm=tuple(offset) if isinstance(offset, list) else offset)
    try:
        box = tuple(float(v) for v in box)
    except (TypeError, ValueError):
        box = ()
    found = place.problems(placed, box or None) if box and min(box) > 0 else ['no model size']
    if found:
        problems.extend(f'{path}: {p}; it is not placed' for p in found)
        return tag
    centre = data.get('model_centre_mm') or []
    units = data.get('model_units', 'mm')
    return Tag(id=tag_id, name=name, size_mm=size, role='object', box_mm=box,
               placement=placed, model_path=str(path.parent / model_file),
               model_units=units if units in place.UNITS_MM else 'mm',
               model_centre_mm=(tuple(float(v) for v in centre)
                                if isinstance(centre, list) and len(centre) == 3 else ()))


# --- drawing a tag -----------------------------------------------------------

def tag_cells(family, tag_id):
    """
    Return the tag as cells, True for black, row 0 at its top.

    36h11 is 8 by 8: a black border one cell wide around 6 by 6 cells of
    pattern. The white margin a tag needs around that is not included.
    """
    d = dictionary(family)
    side = d.markerSize + 2
    return cv2.aruco.drawMarker(d, tag_id, side) == 0


def render(family, tag_id, cell_px, margin_cells=1):
    """Return the tag as a grey picture, with a white margin around it."""
    cells = tag_cells(family, tag_id)
    img = np.where(cells, 0, 255).astype(np.uint8)
    img = np.kron(img, np.ones((cell_px, cell_px), np.uint8))
    pad = margin_cells * cell_px
    return np.pad(img, pad, constant_values=255)


# --- finding tags ------------------------------------------------------------

@dataclass(frozen=True)
class Seen:
    """One tag found in a picture."""

    id: int  # noqa: A003 - the tag's number, as the message names it
    corners: np.ndarray       # (4, 2) pixels, printed order (module docstring)

    @property
    def side_px(self) -> float:
        edges = self.corners - np.roll(self.corners, -1, axis=0)
        return float(np.mean(np.hypot(edges[:, 0], edges[:, 1])))

    @property
    def center(self):
        return tuple(float(v) for v in self.corners.mean(axis=0))


class Finder:
    """Finds one family's tags in grey pictures."""

    def __init__(self, family):
        self.dictionary = dictionary(family)
        self.parameters = cv2.aruco.DetectorParameters_create()
        self.parameters.cornerRefinementMethod = CORNER_REFINEMENT

    def find(self, gray):
        """Return every tag in `gray` (uint8, one channel), by id."""
        corners, ids, _ = cv2.aruco.detectMarkers(
            gray, self.dictionary, parameters=self.parameters)
        if ids is None:
            return []
        seen = [Seen(id=int(i), corners=c.reshape(4, 2).astype(np.float64))
                for i, c in zip(ids.ravel(), corners)]
        return sorted(seen, key=lambda s: s.id)


# --- where a tag is ----------------------------------------------------------

@dataclass(frozen=True)
class Placed:
    """Where a tag is in the camera's optical frame."""

    position: tuple           # metres, (x, y, z)
    orientation: tuple        # quaternion (x, y, z, w), the tag's frame
    reproj_px: float          # RMS corner error of that pose, pixels
    ambiguity: float          # that error over the other pose's (`locate`)


def tag_points(size_m):
    """
    Return the corners in the tag's own frame, in printed order.

    +x to the tag's right, +y to its top, +z out of its face, origin at the
    centre: what SOLVEPNP_IPPE_SQUARE requires, point for point.
    """
    h = size_m / 2.0
    return np.array([[-h, h, 0.0], [h, h, 0.0], [h, -h, 0.0], [-h, -h, 0.0]])


def calibrated(k):
    """Say whether a camera_info's K holds a calibration rather than zeros."""
    return len(k) == 9 and k[0] > 0 and k[4] > 0


# The distortion models a pose can be built on, as camera_info names them.
# The first three are OpenCV's pinhole ones; `equidistant` is a fisheye's,
# cv2.fisheye's four coefficients under camera_calibration's name for them
# (D-070). Anything else needs its own undistortion first.
PINHOLE_MODELS = ('', 'plumb_bob', 'rational_polynomial')
FISHEYE_MODEL = 'equidistant'
DISTORTION_MODELS = PINHOLE_MODELS + (FISHEYE_MODEL,)
# A point further off the lens's axis than this has no place worth solving
# on in a picture without distortion, where it runs away as the tangent
# does: 5.7 is about 80 degrees. cv2.fisheye marks a point it cannot
# undistort with -1000000, which this catches too.
MAX_TAN = 5.7


def ideal_points(points, k, d=(), model=''):
    """
    Return `points` (pixels) as a lens with no distortion and K = I would see them.

    (N, 2): each point's x and y over its z in the camera's optical frame.
    None when `model` is not one of DISTORTION_MODELS, `k` is not a
    calibration, or a point is too far off the axis to have such a place.
    """
    if model not in DISTORTION_MODELS or not calibrated(k):
        return None
    camera = np.array(k, dtype=np.float64).reshape(3, 3)
    pixels = np.asarray(points, dtype=np.float64).reshape(-1, 1, 2)
    if model == FISHEYE_MODEL:
        dist = np.zeros(4)
        given = [float(v) for v in d][:4]
        dist[:len(given)] = given
        ideal = cv2.fisheye.undistortPoints(pixels, camera, dist)
    else:
        dist = np.array(d, dtype=np.float64) if len(d) else np.zeros(5)
        ideal = cv2.undistortPoints(pixels, camera, dist)
    ideal = ideal.reshape(-1, 2)
    if not np.all(np.isfinite(ideal)) or np.max(np.abs(ideal)) > MAX_TAN:
        return None
    return ideal


def locate(corners, size_m, k, d=(), model=''):
    """
    Return where a tag of edge `size_m` is, from its corners in a picture.

    `k` is camera_info's K (9 numbers, row by row), `d` its distortion and
    `model` that distortion's name, one of DISTORTION_MODELS. None when
    there is nothing to solve.

    A FISHEYE IS SOLVED AS THE PINHOLE IT WOULD BE (D-070). An `equidistant`
    picture's corners are first moved to where a lens with the same K and
    no distortion would put them, and the pose is solved there. So
    reproj_px is in that picture's pixels, which are the real picture's at
    its middle and stretched further out.

    THREE CANDIDATES, THE BEST KEPT: OpenCV's two IPPE_SQUARE poses and its
    iterative one, scored by their own corner error. Each covers a failure
    of the others, measured 2026-10-20 on synthetic tags:

    - IPPE_SQUARE ALONE FAILS ON A PERFECT SQUARE. A tag exactly face on
      projects to an exact square, and on those corners OpenCV 4.6's
      IPPE_SQUARE returned no turn at all with a 51 px error, or a pose
      tilted 22 degrees: wrong 94 times in 100, and 42 in 100 with a
      millionth of a pixel of noise; with a thousandth, none. The
      iterative solver: none at all. A real camera's corners are far
      noisier than that, so it is mostly a hazard for drawn pictures - it
      happened in this package's own rehearsal, whose picture was exactly
      square - and asking for the iterative pose as well leaves all of
      `locate` at 0.3 ms a tag.
    - THE ITERATIVE SOLVER GIVES ONE POSE, so it cannot say when there are
      two. TWO POSES FIT A SMALL SQUARE SEEN NEARLY FACE ON, tilted either
      way, and a fraction of a pixel of corner noise picks between them:
      with blur 0.8 and JPEG 85, the tilt came out more than 5 degrees
      wrong in 44 of 91 tags 30 px across, 7 of 104 at 50 px, 3 of 103 at
      72 px and 0 of 89 at 100 px, whichever solver. Only IPPE's second
      pose shows that.

    So `ambiguity` is the best pose's error over that of the best candidate
    turned more than a degree from it: above 0.3 it flagged 51 of those 54
    wrong tilts, and 91 of 333 right ones. The pose is still the better
    one; the flag says not to lean on its tilt. Its position and its turn
    in its own plane hold up better. 0.3 ms a tag.
    """
    if not size_m > 0 or not calibrated(k) or model not in DISTORTION_MODELS:
        return None
    camera = np.array(k, dtype=np.float64).reshape(3, 3)
    points = tag_points(size_m)
    if model == FISHEYE_MODEL:
        ideal = ideal_points(corners, k, d, model)
        if ideal is None:
            return None
        image = (np.column_stack((ideal, np.ones(len(ideal)))) @ camera.T)[:, :2]
        # A copy laid out whole: OpenCV does not take a slice's strides.
        image = np.ascontiguousarray(image).reshape(4, 1, 2)
        dist = np.zeros(5)
    else:
        image = np.asarray(corners, dtype=np.float64).reshape(4, 1, 2)
        dist = np.array(d, dtype=np.float64) if len(d) else np.zeros(5)
    candidates = []
    try:
        count, rvecs, tvecs, _ = cv2.solvePnPGeneric(
            points, image, camera, dist, flags=cv2.SOLVEPNP_IPPE_SQUARE)
        candidates += list(zip(rvecs[:count], tvecs[:count]))
    except cv2.error:
        pass
    ok, rvec, tvec = cv2.solvePnP(points, image, camera, dist,
                                  flags=cv2.SOLVEPNP_ITERATIVE)
    if ok:
        candidates.append((rvec, tvec))
    scored = []
    for rvec, tvec in candidates:
        if (np.all(np.isfinite(rvec)) and np.all(np.isfinite(tvec))
                and np.ravel(tvec)[2] > 0):
            scored.append((rms_error(points, rvec, tvec, camera, dist, image),
                           rvec, tvec))
    if not scored:
        return None
    scored.sort(key=lambda s: s[0])
    error, rvec, tvec = scored[0]
    rot, _ = cv2.Rodrigues(rvec)
    others = [e for e, r, _ in scored[1:]
              if turn_deg(rot, cv2.Rodrigues(r)[0]) > 1.0]
    ambiguity = error / others[0] if others and others[0] > 0 else 0.0
    return Placed(position=tuple(float(v) for v in np.ravel(tvec)),
                  orientation=quaternion(rot), reproj_px=error,
                  ambiguity=ambiguity)


def rms_error(points, rvec, tvec, camera, dist, image):
    """Return how far a pose puts the corners from where they were seen, RMS px."""
    back, _ = cv2.projectPoints(points, rvec, tvec, camera, dist)
    gaps = back.reshape(-1, 2) - image.reshape(-1, 2)
    return float(np.sqrt(np.mean(np.sum(gaps * gaps, axis=1))))


def turn_deg(a, b):
    """Return the angle between two rotation matrices, degrees."""
    cos = (np.trace(np.asarray(a).T @ np.asarray(b)) - 1.0) / 2.0
    return math.degrees(math.acos(min(1.0, max(-1.0, cos))))


def quaternion(rot):
    """Return the (x, y, z, w) quaternion of a 3x3 rotation matrix."""
    m = np.asarray(rot, dtype=np.float64)
    trace = m[0, 0] + m[1, 1] + m[2, 2]
    if trace > 0:
        s = 2.0 * math.sqrt(trace + 1.0)
        q = ((m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s,
             (m[1, 0] - m[0, 1]) / s, s / 4.0)
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = 2.0 * math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2])
        q = (s / 4.0, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s,
             (m[2, 1] - m[1, 2]) / s)
    elif m[1, 1] > m[2, 2]:
        s = 2.0 * math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2])
        q = ((m[0, 1] + m[1, 0]) / s, s / 4.0, (m[1, 2] + m[2, 1]) / s,
             (m[0, 2] - m[2, 0]) / s)
    else:
        s = 2.0 * math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1])
        q = ((m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, s / 4.0,
             (m[1, 0] - m[0, 1]) / s)
    if q[3] < 0:
        q = tuple(-v for v in q)
    return tuple(float(v) for v in q)


# --- showing what was found --------------------------------------------------

def annotate(gray, seen, catalog=None):
    """
    Return a colour copy of `gray` with every tag found outlined.

    Green outline, a red dot on the tag's top-left corner so its "up" shows,
    and its number, with its name when the catalog lists it.
    """
    out = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
    scale = max(1, round(max(gray.shape) / 800))
    for s in seen:
        pts = np.round(s.corners).astype(np.int32)
        cv2.polylines(out, [pts], True, (0, 220, 0), 2 * scale)
        cv2.circle(out, tuple(int(v) for v in pts[0]), 4 * scale, (255, 0, 0), -1)
        tag = catalog.get(s.id) if catalog else None
        text = f'#{s.id} {tag.name}' if tag else f'#{s.id}'
        text += f' {s.side_px:.0f}px'
        x, y = (int(v) for v in pts.min(axis=0))
        cv2.putText(out, text, (x, max(12 * scale, y - 6 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5 * scale, (0, 220, 0), scale)
    return out
