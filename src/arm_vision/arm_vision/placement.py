"""
Where a printed tag sits on its thing, and so where the thing is (D-053).

The detector says where a TAG is (tags.locate): its centre, and its axes,
+x to its right, +y to its printed top, +z out of its face. Assisted mode
needs the THING: the centre of its box, and its axes, as /objects carries
it. Between the two is where the tag was stuck, which only a person can
say, so a teacher says it in three parts (the station's OBJECTS AND TAGS):

  face    which face of the thing's box: top, bottom, front, back, left or
          right, in its 3D model's own axes (top +Z, back +Y, right +X, as
          the CAD program drew them)
  up      which way the tag's printed top points, along that face: one of
          the four faces beside it. Left blank, the usual way: towards the
          top for a tag on a side, the back for one on top, the front for
          one underneath
  offset  how far the tag's centre is from the face's centre, in mm, right
          and up as someone looking at the tag sees them. Usually 0, 0

**The thing stands upright.** The planner takes a thing as a box standing
on its bottom (the model's -Z) and turned about the vertical only
(arm_teleop/assist.py), and a small square seen nearly face on can tilt
the wrong way and still fit its corners (docs/fiducial-tags.md s4, the
`ambiguity`). So the thing's box is set level, turned as the tag says,
and placed so the tag's measured CENTRE, the part that holds up, stays
where it was seen.

Nothing here touches ROS; tag_objects is the node.
"""
from dataclasses import dataclass
import math

import numpy as np

FACES = {
    'top': (0.0, 0.0, 1.0), 'bottom': (0.0, 0.0, -1.0),
    'front': (0.0, -1.0, 0.0), 'back': (0.0, 1.0, 0.0),
    'left': (-1.0, 0.0, 0.0), 'right': (1.0, 0.0, 0.0),
}
DEFAULT_UP = {'top': 'back', 'bottom': 'front', 'front': 'top', 'back': 'top',
              'left': 'top', 'right': 'top'}
# How many mm a model's unit is (arm_station/objects/shape.py's UNITS_MM,
# which a test holds these to).
UNITS_MM = {'mm': 1.0, 'cm': 10.0, 'm': 1000.0, 'in': 25.4}

# Worst position error, as a share of the distance, for a tag this many
# pixels across: docs/fiducial-tags.md s4, measured on SYNTHETIC pictures
# (no lens), so ESTIMATED for a real camera, and the camera's own place
# (its mount, the arm's joints) is not in it.
ERROR_SHARE = ((30.0, 0.041), (50.0, 0.013), (72.0, 0.008), (100.0, 0.006))


@dataclass(frozen=True)
class Placement:
    """Where the tag is on its thing: face, which way its top points, offset in mm."""

    face: str = 'top'
    up: str = ''                  # '' = DEFAULT_UP[face]
    offset_mm: tuple = (0.0, 0.0)  # (right, up), looking at the tag

    @property
    def up_face(self) -> str:
        return self.up or DEFAULT_UP.get(self.face, '')


def ups(face):
    """Return the faces a tag on `face` can have its top towards, in FACES order."""
    n = FACES.get(face)
    if n is None:
        return ()
    return tuple(k for k, v in FACES.items() if abs(np.dot(n, v)) < 0.5)


def problems(placement, box_mm=None):
    """Every problem with `placement`, in words a teacher can act on."""
    out = []
    if not isinstance(placement.face, str) or placement.face not in FACES:
        out.append(f'its tag face must be one of {", ".join(FACES)}')
        return out
    if placement.up and (not isinstance(placement.up, str)
                         or placement.up not in ups(placement.face)):
        out.append(f'a tag on the {placement.face} can have its top towards the '
                   f'{", ".join(ups(placement.face))}, not the {placement.up}')
    offset = placement.offset_mm
    if (not isinstance(offset, (tuple, list)) or len(offset) != 2
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                       and math.isfinite(v) for v in offset)):
        out.append('its tag offset must be two numbers, mm right and up')
        return out
    if box_mm is not None and len(box_mm) == 3:
        right, up = _axes(placement)[:2]
        for name, along, by in (('right', right, offset[0]), ('up', up, offset[1])):
            half = abs(float(np.dot(along, box_mm))) / 2.0
            if abs(by) > half + 1e-9:
                out.append(f'its tag is {abs(by):g} mm {name if by > 0 else _opposite(name)} '
                           f"of the face's centre, past its edge ({half:g} mm)")
    return out


def _opposite(word):
    return {'right': 'left', 'up': 'down'}[word]


def _axes(placement):
    """Return the tag's right, top and out, as unit vectors in the model's axes."""
    z = np.array(FACES[placement.face])
    y = np.array(FACES[placement.up_face])
    x = np.cross(y, z)
    return x, y, z


def tag_in_box(placement, box_m):
    """(rotation, position): the tag's frame in its box's centre frame, metres."""
    x, y, z = _axes(placement)
    box = np.asarray(box_m, dtype=float)
    right, up = (v / 1000.0 for v in placement.offset_mm)
    position = z * abs(float(np.dot(z, box))) / 2.0 + right * x + up * y
    return np.column_stack((x, y, z)), position


def level(rotation):
    """Return the rotation about the vertical alone nearest `rotation` (a box's axes)."""
    x, y = rotation[:, 0], rotation[:, 1]
    if math.hypot(x[0], x[1]) >= math.hypot(y[0], y[1]):
        yaw = math.atan2(x[1], x[0])
    else:
        yaw = math.atan2(y[1], y[0]) - math.pi / 2.0
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def thing_pose(camera, tag, placement, box_m, upright=True):
    """
    Return (rotation, position) of the thing's box centre in the camera's parent frame.

    `camera` is (rotation, position) of the camera's optical frame in that
    frame (base_link, from TF); `tag` the same of the tag in the optical
    frame (the detector's pose). With `upright`, the box is set level, and
    placed so the tag's centre stays where it was measured.
    """
    rc, pc = (np.asarray(v, dtype=float) for v in camera)
    rt, pt = (np.asarray(v, dtype=float) for v in tag)
    r_tag, p_tag = rc @ rt, rc @ pt + pc
    r_bt, p_bt = tag_in_box(placement, box_m)
    r_box = r_tag @ r_bt.T
    if upright:
        r_box = level(r_box)
    return r_box, p_tag - r_box @ p_bt


def error_share(side_px):
    """Worst position error over distance for a tag `side_px` across (ERROR_SHARE)."""
    points = ERROR_SHARE
    if side_px <= points[0][0]:
        return points[0][1]
    for (a, ea), (b, eb) in zip(points, points[1:]):
        if side_px <= b:
            return ea + (eb - ea) * (side_px - a) / (b - a)
    return points[-1][1]


def rotation_from_quaternion(x, y, z, w):
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
