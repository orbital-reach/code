"""
Boxes around each of the arm's drawn meshes, for teleop's self check (2026-11-30).

The myCobot's collision boxes in the description (2026-09-10) are not where
its meshes are: link2's holds none of link2's mesh, and link4's reaches over
joint 5's housing, which the meshes draw as link5's (docs/arm-end.md s7).
The walls guard has used those boxes since, and still does. The self check
(cartesian_teleop.LinkHull.check_self) uses these instead, wherever a link's
mesh has them: two boxes a mesh, square to the mesh's own axes, holding
every triangle of it between them.

The two: the mesh's box, cut by the axis-aligned plane that takes the most
volume off the boxes either side of it, with the triangles clipped at the
plane, so each box is the box of the mesh really on its side. The housings
are nearly boxes, and the cut takes only 4-10% off (2026-11-30), but it is
their rounded corners it takes, and those are what the plate comes near: on
the real arm's description with the wrist bent 45 deg (joint 5) and the
camera straight, link4's box went 11 mm into the flashlight's with one box,
2 mm with two, and the same 2 mm with four, where the meshes are 7 mm apart.
Two boxes a mesh made 190 box pairs to test against 80 for one.

A part of a mesh named in STARS that is round about one of its box's axes
is boxed as a star instead (star_boxes): thin boxes turned about that axis,
which hold a disc and stick out past it at their ends only. link4's joint-5
housing, the part of it the flashlight's end comes near, is a disc 19.2 mm
in radius: its square box stood 7.96 mm past it at the corners, and teleop
held link4 a median 6.8 mm further from the flashlight than the meshes
needed (2026-12-04, docs/arm-end.md s7). Four boxes stand at most 1.36 mm
past it, and its flat faces are exact either way.

scripts/self_collision_boxes.py writes arm_teleop/config/self_collision_boxes.yaml
with this; teleop only reads that file. Each box is (lo, hi, rpy): the
points p of the mesh's frame with R(rpy)^T p between lo and hi.
"""
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET

import numpy as np

# m - boxes are written rounded OUTWARD to this, so rounding never shrinks one.
GRID = 1e-4
# Interior cuts tried along each of the box's three axes, evenly spaced.
CUTS = 24
# Meshes, by file name, whose round parts are boxed as stars, and with how
# many boxes. link4 alone so far, at the operator's "just build the
# colliding one first" (2026-12-04).
STARS = {'link4.dae': 4}
# A part counts as round about an axis when, across that axis, its box is
# square to this share and no point is further from the box's centre line
# than this share past the box's half-width. A disc reads 1.0, a square 1.41.
ROUND_SQUARE = 0.95
ROUND_SLACK = 0.03
NO_TURN = (0.0, 0.0, 0.0)


def read_mesh(path):
    """Return (vertices (n, 3) m, triangles (m, 3) indices) of a .dae or .stl file."""
    path = Path(path)
    if path.suffix.lower() == '.stl':
        corners = _stl_corners(path.read_bytes())
        return corners, np.arange(len(corners)).reshape(-1, 3)
    if path.suffix.lower() == '.dae':
        return _dae(path)
    raise ValueError(f'{path}: not a .dae or .stl mesh')


def _stl_corners(data):
    if data[:5] == b'solid' and b'facet' in data[:400]:
        found = re.findall(rb'vertex\s+(\S+)\s+(\S+)\s+(\S+)', data)
        return np.array(found, dtype=float)
    count = struct.unpack_from('<I', data, 80)[0]
    rows = np.frombuffer(data, dtype=np.dtype([('normal', '<f4', 3), ('v', '<f4', 9),
                                               ('attr', '<u2')]), count=count, offset=84)
    return rows['v'].reshape(-1, 3).astype(float)


def _dae(path):
    root = ET.parse(path).getroot()
    ns = {'c': root.tag.split('}')[0].strip('{')}
    unit = root.find('.//c:asset/c:unit', ns)
    scale = float(unit.get('meter')) if unit is not None else 1.0
    for mat in root.findall('.//c:node/c:matrix', ns):
        m = np.array(mat.text.split(), dtype=float).reshape(4, 4)
        if not np.allclose(m, np.eye(4)):
            raise ValueError(f'{path}: a node transform this reader does not apply')
    verts, tris = [], []
    for geom in root.findall('.//c:library_geometries/c:geometry', ns):
        mesh = geom.find('c:mesh', ns)
        sources = {s.get('id'): s for s in mesh.findall('c:source', ns)}
        vertices = mesh.find('c:vertices', ns)
        position = vertices.find('c:input[@semantic="POSITION"]', ns).get('source')[1:]
        pts = np.array(sources[position].find('c:float_array', ns).text.split(),
                       dtype=float).reshape(-1, 3) * scale
        base = sum(len(v) for v in verts)
        verts.append(pts)
        for prim in mesh:
            tag = prim.tag.split('}')[-1]
            if tag in ('source', 'vertices', 'lines', 'linestrips'):
                continue
            if tag != 'triangles':
                raise ValueError(f'{path}: <{tag}> is not read here, only <triangles>')
            inputs = prim.findall('c:input', ns)
            stride = max(int(i.get('offset')) for i in inputs) + 1
            at = next(int(i.get('offset')) for i in inputs if i.get('semantic') == 'VERTEX')
            p = np.array(prim.find('c:p', ns).text.split(), dtype=int)
            tris.append(p[at::stride].reshape(-1, 3) + base)
    return np.concatenate(verts), np.concatenate(tris)


def boxes_for(path):
    """Return one mesh file's boxes as the boxes file holds them: mesh_boxes, with STARS."""
    path = Path(path)
    return mesh_boxes(*read_mesh(path), star=STARS.get(path.name, 0))


def mesh_boxes(vertices, triangles, star=0):
    """
    [(lo, hi, rpy), ...] in the mesh's frame, holding all of it, rounded outward.

    Two boxes, one each side of the best cut. With `star`, a part that is
    round about one of its box's axes (round_axis) is `star` boxes turned
    about that axis instead (star_boxes).
    """
    tri = np.asarray(vertices, dtype=float)[np.asarray(triangles)]
    axis, cut = _best_cut(tri)
    parts = [tri] if axis is None else [clip(tri, axis, cut, below) for below in (True, False)]
    out = []
    for part in parts:
        pts = part.reshape(-1, 3)
        about = round_axis(pts) if star else None
        if about is None:
            out.append((np.floor(pts.min(axis=0) / GRID) * GRID,
                        np.ceil(pts.max(axis=0) / GRID) * GRID, NO_TURN))
        else:
            out.extend(star_boxes(pts, about, star))
    return out


def round_axis(pts):
    """
    Return the axis (0, 1 or 2) the points' box is round about, or None.

    Round, by ROUND_SQUARE and ROUND_SLACK: square across the axis, and no
    point further from its centre line than a little past its half-width.
    """
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    half = (hi - lo) / 2.0
    best, choice = None, None
    for axis in range(3):
        i, j = [k for k in range(3) if k != axis]
        if min(half[i], half[j]) < ROUND_SQUARE * max(half[i], half[j]):
            continue
        centre = (lo + hi) / 2.0
        reach = np.hypot(pts[:, i] - centre[i], pts[:, j] - centre[j]).max()
        ratio = reach / max(half[i], half[j])
        if ratio <= 1.0 + ROUND_SLACK and (best is None or ratio < best):
            best, choice = ratio, axis
    return choice


def star_boxes(pts, axis, n):
    """
    Return n boxes turned about `axis` through the points' box centre, holding them all.

    Each is as long as the points' widest reach from that centre line (r)
    and r sin(90 deg / n) wide, turned 180 / n deg from the last. A point
    within r of the line lies within 90 / n deg of one box's length, so
    inside it; and a triangle with its corners inside the disc is inside it
    too. The ends stand past the disc by at most r (sqrt(1 + sin^2(90 deg /
    n)) - 1): 1.36 mm at r 19.2 mm and n 4. Rounded outward, in each box's
    own turned frame.
    """
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    centre = (lo + hi) / 2.0
    i, j = [k for k in range(3) if k != axis]
    reach = float(np.hypot(pts[:, i] - centre[i], pts[:, j] - centre[j]).max())
    width = reach * np.sin(np.pi / (2 * n))
    out = []
    for m in range(n):
        angle = m * np.pi / n
        rpy = [0.0, 0.0, 0.0]
        rpy[axis] = float(angle)
        mid = turn(rpy).T @ centre
        size = np.zeros(3)
        size[i], size[j], size[axis] = reach, width, (hi[axis] - lo[axis]) / 2.0
        # Turned about `axis`, the box's own i and j are the turned ones.
        lo_m, hi_m = mid - size, mid + size
        lo_m[axis], hi_m[axis] = lo[axis], hi[axis]
        out.append((np.floor(lo_m / GRID) * GRID, np.ceil(hi_m / GRID) * GRID, tuple(rpy)))
    return out


def turn(rpy):
    """Return the rotation matrix of (roll, pitch, yaw), as a URDF origin's rpy."""
    r, p, y = rpy
    cr, sr, cp, sp, cy, sy = np.cos(r), np.sin(r), np.cos(p), np.sin(p), np.cos(y), np.sin(y)
    return np.array([[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
                     [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
                     [-sp, cp * sr, cp * cr]])


def _best_cut(tri):
    """(axis, cut) of the plane taking the most volume off the triangles' box."""
    pts = tri.reshape(-1, 3)
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    best, choice = 0.0, (None, None)
    for axis in range(3):
        for cut in np.linspace(lo[axis], hi[axis], CUTS + 2)[1:-1]:
            sides = [_side_box(tri, axis, cut, below) for below in (True, False)]
            if None in sides:
                continue
            saved = _volume(lo, hi) - sum(_volume(*s) for s in sides)
            if saved > best:
                best, choice = saved, (axis, float(cut))
    return choice


def _volume(lo, hi):
    return float(np.prod(np.maximum(hi - lo, 0.0)))


def _side_box(tri, axis, cut, below):
    """(lo, hi) of the part of the triangles (k, 3, 3) on one side of a plane, or None."""
    d = tri[:, :, axis] - cut
    if not below:
        d = -d
    inside = d <= 0.0
    pts = [tri[inside]]
    for i, j in ((0, 1), (1, 2), (2, 0)):
        cross = inside[:, i] != inside[:, j]
        if cross.any():
            a, b = tri[cross, i], tri[cross, j]
            da, db = d[cross, i], d[cross, j]
            pts.append(a + (b - a) * (da / (da - db))[:, None])
    pts = np.concatenate(pts)
    if not len(pts):
        return None
    return pts.min(axis=0), pts.max(axis=0)


def clip(tri, axis, cut, below):
    """Return the triangles (k, 3, 3), cut by a plane, that are on its one side."""
    d = tri[:, :, axis] - cut
    if not below:
        d = -d
    inside = d <= 0.0
    count = inside.sum(axis=1)
    out = [tri[count == 3]]
    for lone_in in (True, False):
        pick = count == (1 if lone_in else 2)
        if not pick.any():
            continue
        # Turn each so the vertex alone on its side comes first.
        lone = np.argmax(inside[pick] if lone_in else ~inside[pick], axis=1)
        order = (lone[:, None] + np.arange(3)) % 3
        t = np.take_along_axis(tri[pick], order[:, :, None], axis=1)
        dd = np.take_along_axis(d[pick], order, axis=1)
        p01 = t[:, 0] + (t[:, 1] - t[:, 0]) * (dd[:, 0] / (dd[:, 0] - dd[:, 1]))[:, None]
        p02 = t[:, 0] + (t[:, 2] - t[:, 0]) * (dd[:, 0] / (dd[:, 0] - dd[:, 2]))[:, None]
        if lone_in:
            out.append(np.stack((t[:, 0], p01, p02), axis=1))
        else:
            out.append(np.stack((p01, t[:, 1], t[:, 2]), axis=1))
            out.append(np.stack((p01, t[:, 2], p02), axis=1))
    return np.concatenate(out)


def inside(points, boxes, tol=1e-9):
    """Whether each point (n, 3) is inside at least one (lo, hi, rpy) box."""
    points = np.asarray(points, dtype=float)
    hit = np.zeros(len(points), dtype=bool)
    for lo, hi, rpy in boxes:
        local = points @ turn(rpy)
        hit |= np.all((local >= np.asarray(lo) - tol) & (local <= np.asarray(hi) + tol), axis=1)
    return hit
