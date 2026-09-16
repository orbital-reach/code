#!/usr/bin/env python3
"""
Rebuild the flexible gripper's meshes from Elephant Robotics' STEP file.

The STEP (Elephant's Downloads page, "Accessory 3D Models - myCobot Series,
Flexible gripper") is a SIMPLIFIED export: housing, both fins and the linkage
are fused into ONE solid, frozen in the OPEN pose. A URDF needs the jaws as
separate links in a known pose, so this script splits the solid and works out
the closed pose. Every judgement call it makes is named below and repeated in
src/arm_description/meshes/flexible_gripper/SOURCE.md.

Needs OpenCascade's Python bindings, which nothing else in this workspace
uses. One-off setup, in a throwaway venv:

    python3 -m venv /tmp/cadvenv            # pip may be missing on Ubuntu:
    curl -sSL https://bootstrap.pypa.io/get-pip.py | /tmp/cadvenv/bin/python
    /tmp/cadvenv/bin/pip install cadquery-ocp numpy
    /tmp/cadvenv/bin/python scripts/flexible_gripper_from_step.py GRIPPER.STEP

It writes the three STLs and prints the numbers that belong in
config/end_effectors/flexible_gripper.yaml. test_flexible_gripper checks the
YAML against the meshes, so a mismatch fails loudly rather than drifting.
"""
import argparse
import pathlib
import struct

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS

# ---- the STEP's own frame, millimetres -------------------------------------
# x across the jaws, y from the mounting face toward the tips, z through the
# 27.7 mm thickness with the rectangular boss on +z. All MEASURED off the
# solid, not assumed.

# Centre of the 7-hole LEGO pin pattern on the flat bottom face (y = -32.3).
# That face is the one that meets the arm: Elephant's installation photo shows
# the pins in exactly that hexagon, with the four corner screws.
MOUNT_CENTRE = np.array([0.0, -32.3, 13.85])

# The housing outline, seen along z: a rectangle with a semicircular top.
# Anything outside it is jaw or linkage.
HOUSING_HALF_WIDTH = 28.8
HOUSING_TOP = 29.7
DOME_CENTRE_Y = 1.0
DOME_RADIUS = 28.8

# Tilt from +y, in the open pose, of each fin's two long faces. The GRIPPING
# face is the 45 deg one - it is the nearer of the two to the centreline -
# and the photos show it vertical, on the centreline, when closed.
GRIP_FACE_TILT = 45.0
BACK_FACE_TILT = 23.61

# ESTIMATED from Elephant's closed-gripper photo: the white bracket plate under
# each fin is about a third of the fin's base width, and it rests on the
# housing top. The STEP fuses it with the linkage, so it is modelled as a box.
BRACKET_HEIGHT = 8.0


def _static(cls, name):
    """OCP renamed static methods (Face_s -> Face) between releases."""
    return getattr(cls, name + '_s', None) or getattr(cls, name)


def load_triangles(path, deflection=0.05):
    """Tessellate every face of the STEP; (n, 3, 3) mm, outward winding."""
    reader = STEPControl_Reader()
    reader.ReadFile(str(path))
    reader.TransferRoots()
    shape = reader.OneShape()
    BRepMesh_IncrementalMesh(shape, deflection, False, 0.25, True)
    as_face = _static(TopoDS, 'Face')
    triangulation = _static(BRep_Tool, 'Triangulation')
    tris = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face = as_face(explorer.Current())
        explorer.Next()
        loc = TopLoc_Location()
        tri = triangulation(face, loc)
        if tri is None:
            continue
        trsf = loc.Transformation()
        nodes = np.array([[p.X(), p.Y(), p.Z()] for p in
                          (tri.Node(k).Transformed(trsf)
                           for k in range(1, tri.NbNodes() + 1))])
        flip = face.Orientation() == TopAbs_REVERSED
        for k in range(1, tri.NbTriangles() + 1):
            t = tri.Triangle(k)
            a, b, c = t.Value(1), t.Value(2), t.Value(3)
            if flip:
                b, c = c, b
            tris.append(nodes[[a - 1, b - 1, c - 1]])
    return np.array(tris)


def largest_piece(tris):
    """Drop the solid's internal void shells: keep the biggest connected piece."""
    _, vid = np.unique(np.round(tris.reshape(-1, 3), 3), axis=0, return_inverse=True)
    vid = vid.reshape(-1, 3)
    parent = np.arange(vid.max() + 1)

    def find(a):
        root = a
        while parent[root] != root:
            root = parent[root]
        while parent[a] != root:
            parent[a], a = root, parent[a]
        return root

    for a, b, c in vid:
        ra = find(a)
        parent[find(b)] = ra
        parent[find(c)] = ra
    roots = np.array([find(v[0]) for v in vid])
    values, counts = np.unique(roots, return_counts=True)
    return tris[roots == values[np.argmax(counts)]]


def normals(tris):
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    area = np.linalg.norm(n, axis=1)
    return n / (area[:, None] + 1e-12), area / 2


def in_housing(x, y):
    return (np.abs(x) <= HOUSING_HALF_WIDTH) & (
        (y <= DOME_CENTRE_Y) | (x ** 2 + (y - DOME_CENTRE_Y) ** 2 <= DOME_RADIUS ** 2 + 1.0))


def long_face(tris, tilt_deg, side):
    """Return (point, direction, triangle indices) of a fin's big z-parallel face."""
    n, area = normals(tris)
    centres = tris.mean(1)
    tilt = np.radians(tilt_deg) * side
    direction = np.array([np.sin(tilt), np.cos(tilt)])
    normal = np.array([-direction[1], direction[0]])
    sel = (np.abs(n[:, 2]) < 0.05) & (np.abs(n[:, :2] @ normal) > 0.995) & (area > 1e-4)
    offsets = centres[sel, :2] @ normal
    rounded = np.round(offsets).astype(int)
    busiest = np.bincount(rounded - rounded.min(), weights=area[sel]).argmax() + rounded.min()
    idx = np.where(sel)[0][np.abs(offsets - busiest) < 1.0]
    point = np.average(centres[idx, :2], axis=0, weights=area[idx])
    return point, direction, idx


def jaw(tris, side):
    """Split one jaw's fin out of the fused solid and find its closed pose."""
    grip_pt, grip_dir, grip_idx = long_face(tris, GRIP_FACE_TILT, side)
    back_pt, back_dir, back_idx = long_face(tris, BACK_FACE_TILT, side)
    tip = tris[grip_idx].reshape(-1, 3)[:, :2]
    tip = tip[np.argmax(tip[:, 1])]
    grip_low = tris[grip_idx].reshape(-1, 3)[:, 1].min()
    back_low = tris[back_idx].reshape(-1, 3)[:, 1].min()
    corners = np.array([tip,
                        grip_pt + grip_dir * (grip_low - grip_pt[1]) / grip_dir[1],
                        back_pt + back_dir * (back_low - back_pt[1]) / back_dir[1]])

    # The fin is the triangle between those faces. What lies outside it is the
    # linkage, which does not move rigidly with the fin, so it is left out.
    centres = tris.mean(1)[:, :2]
    signed = []
    for a, b in ((corners[0], corners[1]), (corners[1], corners[2]), (corners[2], corners[0])):
        edge = b - a
        signed.append((centres - a) @ (np.array([-edge[1], edge[0]]) / np.linalg.norm(edge)))
    signed = np.array(signed)
    fin = tris[np.all(signed >= -2.0, axis=0) | np.all(signed <= 2.0, axis=0)]

    # Closing is modelled as ONE rotation (the real drive is a four-bar, which
    # a URDF joint cannot express). The rotation must stand the gripping face
    # up on the centreline x = 0; every pivot on one line does that, and the
    # one used is where the fin base lands BRACKET_HEIGHT above the housing.
    theta = np.arctan2(grip_dir[0], grip_dir[1])
    c, s = np.cos(theta), np.sin(theta)
    rot = np.array([[c, -s], [s, c]])
    left_normal = np.array([-grip_dir[1], grip_dir[0]])
    verts = fin.reshape(-1, 3)[:, :2]
    best = None
    for px in np.linspace(-400.0, 400.0, 16001):
        py = grip_pt[1] + (-px - left_normal[0] * (px - grip_pt[0])) / left_normal[1]
        pivot = np.array([px, py])
        err = abs(((verts - pivot) @ rot.T + pivot)[:, 1].min() - (HOUSING_TOP + BRACKET_HEIGHT))
        if best is None or err < best[0]:
            best = (err, pivot)
    pivot = best[1]
    closed = fin.copy()
    closed[:, :, :2] = (fin[:, :, :2] - pivot) @ rot.T + pivot
    return pivot, abs(theta), closed


def to_gripper_base(p):
    """STEP mm -> gripper_base m: x = x, y = -z, z = y, origin at the pin pattern."""
    p = np.asarray(p, float) - MOUNT_CENTRE
    return np.stack([p[..., 0], -p[..., 2], p[..., 1]], -1) / 1000.0


def write_stl(path, tris):
    n, _ = normals(tris)
    with open(path, 'wb') as f:
        f.write(b'myCobot flexible gripper - from Elephant Robotics STEP'.ljust(80, b' '))
        f.write(struct.pack('<I', len(tris)))
        for tri, nn in zip(tris, n):
            f.write(struct.pack('<12fH', *nn, *tri[0], *tri[1], *tri[2], 0))


def fmt(v):
    return '[' + ', '.join(f'{x:.5f}' for x in v) + ']'


def main():
    here = pathlib.Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    parser.add_argument('step')
    parser.add_argument('--out', default=here / 'src/arm_description/meshes/flexible_gripper')
    args = parser.parse_args()
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    tris = largest_piece(load_triangles(args.step))
    centres = tris.mean(1)
    housing = in_housing(centres[:, 0], centres[:, 1])

    base = to_gripper_base(tris[housing])
    write_stl(out / 'gripper_base.stl', base)
    v = base.reshape(-1, 3)
    boss = tris[housing].reshape(-1, 3)[:, 2] > 27.9
    print('# gripper_base frame, metres')
    print(f'  housing_box_min: {fmt(v[~boss].min(0))}')
    print(f'  housing_box_max: {fmt(v[~boss].max(0))}')
    print(f'  boss_box_min: {fmt(v[boss].min(0))}')
    print(f'  boss_box_max: {fmt(v[boss].max(0))}')

    fins = {}
    for side, key in ((+1, 'left'), (-1, 'right')):
        region = (~housing) & (np.sign(centres[:, 0]) == side)
        pivot, theta, closed = jaw(tris[region], side)
        origin = to_gripper_base([pivot[0], pivot[1], MOUNT_CENTRE[2]])
        local = to_gripper_base(closed) - origin
        write_stl(out / f'finger_{key}.stl', local)
        fv = local.reshape(-1, 3)
        lo, hi = fv.min(0), fv.max(0)
        bracket_lo = np.array([lo[0], lo[1], lo[2] - BRACKET_HEIGHT / 1000.0])
        bracket_hi = np.array([hi[0], hi[1], lo[2]])
        inner = lo[0] if side > 0 else hi[0] - 0.006
        pad_lo = np.array([inner, lo[1] + 0.002, lo[2] + 0.005])
        pad_hi = np.array([inner + 0.006, hi[1] - 0.002, hi[2]])
        fins[key] = to_gripper_base(closed).reshape(-1, 3)
        print(f'  {key}:  # open tilt {np.degrees(theta):.2f} deg')
        print(f'    pivot: {fmt(origin)}')
        print(f'    box_min: {fmt(bracket_lo)}')
        print(f'    box_max: {fmt(hi)}')
        print(f'    bracket_min: {fmt(bracket_lo)}')
        print(f'    bracket_max: {fmt(bracket_hi)}')
        print(f'    pad_min: {fmt(pad_lo)}')
        print(f'    pad_max: {fmt(pad_hi)}')
    both = np.vstack(list(fins.values()))
    print(f'  # closed: fin base z {both[:, 2].min():.5f}, tips z {both[:, 2].max():.5f}, '
          f'fin thickness y {both[:, 1].min():.5f}..{both[:, 1].max():.5f}')


if __name__ == '__main__':
    main()
