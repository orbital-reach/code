#!/usr/bin/env python3
"""
Make small copies of the arm's meshes, for Station Lite's drawn views. D-069.

The station's meshes are 14 MB of Collada and STL, about 97,000 triangles for
the arm alone (docs/station-lite.md s6), drawn by RViz and Gazebo on the
graphics card. Lite draws with Qt's painter and has a budget of a few
thousand triangles for the arm and a scene together, so it carries reduced
copies, made here:

    python3 lite/tools/reduce_meshes.py            # writes lite/data/meshes/
    python3 lite/tools/reduce_meshes.py --check    # says which are out of date

Every mesh the expanded descriptions in lite/data/urdf name is reduced, each
to TARGET triangles or fewer, by clustering its vertices on a grid and
dropping the triangles that collapse; the grid's cell is found by halving.
Each file keeps the mesh in its own frame, as the description names it:
`vertices` (float32, n x 3, metres before the visual's scale), `faces`
(int32, m x 3), and `color` (RGB 0-1) where the mesh brings one: a Collada
file's texture, averaged, or its material's diffuse colour.

**Collada's up axis is not applied.** Six of the arm's seven files say
`Y_UP`; read as written, ignoring that, each lines up with its link's
collision shape, and read as Y-up none does (measured 2026-11-22: link1 is
87 mm tall against a collision box of 88 mm only as written). A node's own
matrix is applied (link4 has one).

Needs numpy and PyQt5 (for the textures), nothing of ROS.
"""

import argparse
from pathlib import Path
import struct
import sys
import xml.etree.ElementTree as ET

import numpy as np

LITE = Path(__file__).resolve().parents[1]
WORKSPACE = LITE.parent
URDF_DIR = LITE / 'data' / 'urdf'
OUT = LITE / 'data' / 'meshes'
PACKAGE = 'package://'
NS = {'c': 'http://www.collada.org/2005/11/COLLADASchema'}

# Triangles a mesh may keep. The arm's links and the base are what a child
# looks at, the gripper's small parts less so.
TARGET = 320
TARGET_SMALL = 120
SMALL_BELOW_M = 0.05      # a mesh whose longest side is under this is small


def mesh_names():
    """Every mesh filename the expanded descriptions name, sorted."""
    names = set()
    for urdf in sorted(URDF_DIR.glob('*.urdf')):
        for mesh in ET.parse(urdf).getroot().iter('mesh'):
            names.add(mesh.get('filename'))
    return sorted(names)


def source_path(uri: str) -> Path:
    if not uri.startswith(PACKAGE):
        raise ValueError(f'{uri}: only package:// meshes are carried')
    package, rest = uri[len(PACKAGE):].split('/', 1)
    return WORKSPACE / 'src' / package / rest


def out_path(uri: str) -> Path:
    package, rest = uri[len(PACKAGE):].split('/', 1)
    return OUT / package / Path(rest).with_suffix('.npz')


# --- reading ------------------------------------------------------------------

def read_stl(path: Path):
    data = path.read_bytes()
    if len(data) >= 84:
        count = struct.unpack('<I', data[80:84])[0]
        if 84 + count * 50 == len(data):
            records = np.frombuffer(data, dtype=np.dtype([
                ('normal', '<f4', 3), ('v', '<f4', (3, 3)), ('attr', '<u2')]),
                count=count, offset=84)
            return records['v'].reshape(-1, 3).astype(float), None
    # ASCII
    numbers = [line.split()[1:4] for line in data.decode('ascii', 'replace').splitlines()
               if line.strip().startswith('vertex')]
    return np.array(numbers, float), None


def _floats(element):
    return np.array(element.text.split(), float)


def read_dae(path: Path):
    root = ET.parse(path).getroot()
    sources = {s.get('id'): s for s in root.iter(f'{{{NS["c"]}}}source')}
    vertices_of = {v.get('id'): v for v in root.iter(f'{{{NS["c"]}}}vertices')}
    corners = []
    for geometry in root.findall('.//c:library_geometries/c:geometry', NS):
        for triangles in geometry.findall('c:mesh/c:triangles', NS):
            inputs = triangles.findall('c:input', NS)
            stride = max(int(i.get('offset')) for i in inputs) + 1
            vertex = [i for i in inputs if i.get('semantic') == 'VERTEX'][0]
            position = [i for i in vertices_of[vertex.get('source')[1:]].findall('c:input', NS)
                        if i.get('semantic') == 'POSITION'][0]
            points = _floats(sources[position.get('source')[1:]].find('c:float_array', NS))
            points = points.reshape(-1, 3)
            indices = np.array(triangles.find('c:p', NS).text.split(), int)
            corners.append(points[indices[int(vertex.get('offset'))::stride]])
        for kind in ('polylist', 'polygons', 'trifans', 'tristrips'):
            if geometry.findall(f'c:mesh/c:{kind}', NS):
                raise ValueError(f'{path.name}: <{kind}> is not read here')
    xyz = np.concatenate(corners)
    matrices = root.findall('.//c:library_visual_scenes//c:node/c:matrix', NS)
    if len(matrices) > 1:
        raise ValueError(f'{path.name}: more than one node matrix')
    if matrices:
        m = _floats(matrices[0]).reshape(4, 4)
        xyz = xyz @ m[:3, :3].T + m[:3, 3]
    unit = root.find('c:asset/c:unit', NS)
    if unit is not None:
        xyz = xyz * float(unit.get('meter', 1.0))
    return xyz, dae_color(root, path)


def dae_color(root, path: Path):
    """A texture's mean colour, or a material's diffuse colour, or None."""
    for image in root.findall('.//c:library_images/c:image', NS):
        name = image.findtext('c:init_from', '', NS).strip()
        texture = path.parent / name
        if name and texture.is_file():
            return texture_mean(texture)
    colour = root.find('.//c:library_effects//c:diffuse/c:color', NS)
    if colour is not None:
        return tuple(float(v) for v in colour.text.split()[:3])
    return None


def texture_mean(path: Path):
    from PyQt5.QtGui import QImage
    image = QImage(str(path)).convertToFormat(QImage.Format_RGB888)
    if image.isNull():
        return None
    width, height, stride = image.width(), image.height(), image.bytesPerLine()
    raw = np.frombuffer(image.constBits().asstring(stride * height), np.uint8)
    pixels = raw.reshape(height, stride)[:, :width * 3].reshape(-1, 3)
    return tuple(round(float(v) / 255.0, 3) for v in pixels.mean(axis=0))


# --- reducing -------------------------------------------------------------------

def weld(corners):
    """Corners (3k x 3) as vertices and faces, equal points made one."""
    rounded = np.round(corners, 7)
    vertices, inverse = np.unique(rounded, axis=0, return_inverse=True)
    return vertices, inverse.reshape(-1, 3)


def cluster(vertices, faces, cell):
    """Vertex clustering on a grid of `cell` metres: one vertex a cell, at its mean."""
    keys = np.floor((vertices - vertices.min(axis=0)) / cell).astype(np.int64)
    _, group = np.unique(keys, axis=0, return_inverse=True)
    group = group.reshape(-1)
    count = np.bincount(group)
    merged = np.stack([np.bincount(group, vertices[:, k]) for k in range(3)], axis=1)
    merged /= count[:, None]
    new = group[faces]
    keep = (new[:, 0] != new[:, 1]) & (new[:, 1] != new[:, 2]) & (new[:, 0] != new[:, 2])
    new = new[keep]
    # A triangle twice, the same corners in any order, is kept once.
    _, first = np.unique(np.sort(new, axis=1), axis=0, return_index=True)
    new = new[np.sort(first)]
    used, compact = np.unique(new, return_inverse=True)
    return merged[used].astype(np.float32), compact.reshape(-1, 3).astype(np.int32)


def reduce(corners, target):
    vertices, faces = weld(corners)
    if len(faces) <= target:
        return vertices.astype(np.float32), faces.astype(np.int32)
    size = float((vertices.max(axis=0) - vertices.min(axis=0)).max())
    lo, hi = size / 2000.0, size / 2.0
    best = None
    for _ in range(40):
        cell = (lo * hi) ** 0.5
        v, f = cluster(vertices, faces, cell)
        if len(f) > target:
            lo = cell
        else:
            hi, best = cell, (v, f)
        if hi / lo < 1.01:
            break
    return best if best is not None else cluster(vertices, faces, hi)


def make(uri: str):
    path = source_path(uri)
    if path.suffix.lower() == '.dae':
        corners, colour = read_dae(path)
    elif path.suffix.lower() == '.stl':
        corners, colour = read_stl(path)
    else:
        raise ValueError(f'{uri}: not a mesh this reads')
    extent = float((corners.max(axis=0) - corners.min(axis=0)).max())
    target = TARGET_SMALL if extent < SMALL_BELOW_M else TARGET
    vertices, faces = reduce(corners, target)
    return {'vertices': vertices, 'faces': faces,
            'color': np.array(colour if colour is not None else (), np.float32),
            'source_triangles': np.int64(len(corners) // 3)}


def same(path: Path, made: dict) -> bool:
    if not path.is_file():
        return False
    with np.load(path) as old:
        return set(old.files) == set(made) and all(
            np.array_equal(old[k], made[k]) for k in made)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--check', action='store_true',
                        help='write nothing; exit 1 if a file is missing or out of date')
    args = parser.parse_args()
    from PyQt5.QtGui import QGuiApplication  # noqa: F401 - QImage wants no app for PNG
    stale, total = [], 0
    for uri in mesh_names():
        made = make(uri)
        path = out_path(uri)
        total += len(made['faces'])
        where = path.relative_to(WORKSPACE)
        if same(path, made):
            print(f'{where}: up to date, {len(made["faces"])} triangles')
        elif args.check:
            stale.append(uri)
            print(f'{where}: OUT OF DATE')
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(path, **made)
            print(f'{where}: written, {int(made["source_triangles"])} -> '
                  f'{len(made["faces"])} triangles, colour {tuple(made["color"])}')
    print(f'{total} triangles in all')
    return 1 if stale else 0


if __name__ == '__main__':
    sys.exit(main())
