"""An object's 3D model, from a CAD program: its size, for assisted mode (D-052).

The operator, 2026-10-29: a teacher may "upload a cad file or something
similar generated from a cad program, so that the software knows the
dimensions of the object that it has scanned", for assisted mode to find
and pick up tagged things. STL and OBJ, because every CAD program exports
one or the other and both are a list of points; STEP and the CAD programs'
own files need a geometry kernel this station does not have.

Read here: the model's bounding box, in the file's own units, which the
teacher names (STL has none; most CAD programs write millimetres). Kept with
the object: the file itself, its units, its size and its box's centre in
mm, and where on the box the tag is (arm_vision/placement.py: the face, which
way the tag's top points, and how far off the face's centre), which is how
a tag's pose becomes the object's. arm_vision's tag_objects reads them, to
put the object on /objects for assisted mode (D-053).
"""

from pathlib import Path
import struct

EXTENSIONS = ('.stl', '.obj')
UNITS_MM = {'mm': 1.0, 'cm': 10.0, 'm': 1000.0, 'in': 25.4}
UNIT_NAMES = {'mm': 'millimetres', 'cm': 'centimetres', 'm': 'metres', 'in': 'inches'}
# The face of the model's bounding box the tag is stuck on, facing out. In
# the model's own axes, as the CAD program drew them; arm_vision/placement.py
# has them as vectors, and a test holds the two together.
FACES = {'top': '+Z', 'bottom': '-Z', 'front': '-Y', 'back': '+Y', 'left': '-X', 'right': '+X'}
# A model this big or small, in mm, is a units mistake, not an object that
# fits in the enclosure.
SIZE_RANGE_MM = (1.0, 600.0)


class ShapeError(ValueError):
    pass


def bounds(path):
    """(min xyz, max xyz) of the model at `path`, in the file's own units."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in EXTENSIONS:
        raise ShapeError(f'{path.name} is not an STL or OBJ file: export one from '
                         'the CAD program')
    try:
        data = path.read_bytes()
    except OSError as error:
        raise ShapeError(f'cannot read {path.name}: {error}') from error
    points = _stl_points(data) if suffix == '.stl' else _obj_points(data)
    if not points:
        raise ShapeError(f'{path.name} has no points in it')
    lows = tuple(min(p[i] for p in points) for i in range(3))
    highs = tuple(max(p[i] for p in points) for i in range(3))
    return lows, highs


def size_mm(path, units='mm'):
    """The model's (x, y, z) extent in millimetres."""
    if units not in UNITS_MM:
        raise ShapeError(f'unknown units {units!r}')
    lows, highs = bounds(path)
    return tuple(round((hi - lo) * UNITS_MM[units], 3) for lo, hi in zip(lows, highs))


def centre_mm(path, units='mm'):
    """The centre of the model's box, (x, y, z) in mm in its own axes."""
    if units not in UNITS_MM:
        raise ShapeError(f'unknown units {units!r}')
    lows, highs = bounds(path)
    return tuple(round((lo + hi) / 2.0 * UNITS_MM[units], 3) for lo, hi in zip(lows, highs))


def triangles(path, units='mm'):
    """The model's triangles, ((x, y, z) * 3, ...) in mm in its own axes, for drawing it.

    An STL is triangles already; an OBJ's faces are fanned into them, its
    negative indices counting back from the last point, as the format says.
    """
    if units not in UNITS_MM:
        raise ShapeError(f'unknown units {units!r}')
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in EXTENSIONS:
        raise ShapeError(f'{path.name} is not an STL or OBJ file: export one from '
                         'the CAD program')
    try:
        data = path.read_bytes()
    except OSError as error:
        raise ShapeError(f'cannot read {path.name}: {error}') from error
    scale = UNITS_MM[units]
    if suffix == '.stl':
        points = _stl_points(data)
        corners = [points[i:i + 3] for i in range(0, len(points) - 2, 3)]
    else:
        corners = _obj_triangles(data)
    return [tuple(tuple(v * scale for v in point) for point in tri) for tri in corners]


def _obj_triangles(data):
    points, out = [], []
    for line in data.decode('utf-8', 'replace').splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0] == 'v':
            points.append(tuple(_number(v) for v in parts[1:4]))
        elif len(parts) >= 4 and parts[0] == 'f':
            corners = []
            for item in parts[1:]:
                try:
                    index = int(item.split('/')[0])
                except ValueError as error:
                    raise ShapeError(f'{item!r} is not a corner of a face') from error
                index = index - 1 if index > 0 else len(points) + index
                if not 0 <= index < len(points):
                    raise ShapeError(f'a face names point {item!r}, which is not there')
                corners.append(points[index])
            out.extend((corners[0], corners[k], corners[k + 1])
                       for k in range(1, len(corners) - 1))
    return out


def check_size(size) -> str:
    """'' if `size` (mm) is believable, else what to say about it."""
    largest = max(size)
    if largest < SIZE_RANGE_MM[0] or largest > SIZE_RANGE_MM[1]:
        return (f'the model comes out {largest:g} mm across; check its units '
                f'(most CAD programs save millimetres)')
    return ''


def _stl_points(data):
    # Binary STL: an 80-byte header, a count, and 50 bytes per triangle. An
    # ASCII one starts "solid", but so do some binary ones, so the length
    # decides first.
    if len(data) >= 84:
        count = struct.unpack_from('<I', data, 80)[0]
        if 84 + 50 * count == len(data):
            points = []
            for n in range(count):
                values = struct.unpack_from('<12f', data, 84 + 50 * n)
                points.extend((values[3:6], values[6:9], values[9:12]))
            return points
    try:
        text = data.decode('ascii')
    except UnicodeDecodeError as error:
        raise ShapeError('not a readable STL file') from error
    points = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[0] == 'vertex':
            points.append(tuple(_number(v) for v in parts[1:]))
    return points


def _obj_points(data):
    points = []
    for line in data.decode('utf-8', 'replace').splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0] == 'v':
            points.append(tuple(_number(v) for v in parts[1:4]))
    return points


def _number(text):
    try:
        return float(text)
    except ValueError as error:
        raise ShapeError(f'{text!r} is not a number') from error
