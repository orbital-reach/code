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

scripts/self_collision_boxes.py writes arm_teleop/config/self_collision_boxes.yaml
with this; teleop only reads that file.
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


def mesh_boxes(vertices, triangles):
    """[(lo, hi), (lo, hi)] in the mesh's frame, holding all of it, rounded outward."""
    tri = np.asarray(vertices, dtype=float)[np.asarray(triangles)]
    axis, cut = _best_cut(tri)
    parts = [tri] if axis is None else [clip(tri, axis, cut, below) for below in (True, False)]
    return [(np.floor(p.reshape(-1, 3).min(axis=0) / GRID) * GRID,
             np.ceil(p.reshape(-1, 3).max(axis=0) / GRID) * GRID) for p in parts]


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
    """Whether each point (n, 3) is inside at least one (lo, hi) box."""
    points = np.asarray(points, dtype=float)
    hit = np.zeros(len(points), dtype=bool)
    for lo, hi in boxes:
        hit |= np.all((points >= np.asarray(lo) - tol) & (points <= np.asarray(hi) + tol), axis=1)
    return hit
