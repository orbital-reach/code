#!/usr/bin/env python3
"""
Rebuild the adaptive gripper's meshes from Elephant Robotics' own description.

The source is elephantrobotics/mycobot_ros2, mycobot_description/urdf/
adaptive_gripper/ (BSD, per that package's package.xml), pinned to COMMIT. It
ships seven Rhino COLLADA meshes - the housing and, per side, a crank, a
rocker and a finger - and a URDF that articulates them: one driven joint and
five <mimic>s, a gear-coupled pair of parallelograms that keeps each finger
parallel to itself as it opens.

Only the MESHES and the JOINT TREE are taken from it. The rest of that URDF is
unusable (see src/arm_description/meshes/adaptive_gripper/SOURCE.md): no
inertials, effort 1000, velocity 0, whole meshes as collision (which
cartesian_teleop's guard cannot read), mimic limits that contradict the
driven joint's range, and a mount turned 1.579 rad instead of pi/2 and
1.85 mm off the pin pattern.

What this script does, every step MEASURED off the vendor files:
  - resolves each DAE's scene graph (Rhino instances every body through
    library_nodes) and its millimetre unit;
  - finds the 7-hole LEGO pin pattern on the housing's mounting face, and
    moves everything into this repo's gripper_base frame: origin at that
    pattern's centre, +z toward the fingertips, +x across the jaws. The same
    convention as the flexible gripper, so both mount the same way;
  - writes one STL per link, in that link's joint frame, so the URDF needs no
    visual offsets;
  - prints the numbers that belong in config/end_effectors/adaptive_gripper.yaml.

Plain numpy, no CAD kernel:

    python3 scripts/adaptive_gripper_from_urdf.py              # fetches COMMIT
    python3 scripts/adaptive_gripper_from_urdf.py --src DIR    # a local copy

test_adaptive_gripper checks the YAML against the meshes, so a mismatch fails
loudly rather than drifting.
"""
import argparse
import pathlib
import struct
import urllib.request
import xml.etree.ElementTree as ET

import numpy as np

COMMIT = 'd42ff61a78122c79246623391540d75738b03b23'
URL = ('https://raw.githubusercontent.com/elephantrobotics/mycobot_ros2/'
       f'{COMMIT}/mycobot_description/urdf/adaptive_gripper')
VENDOR_URDF = 'mycobot_adaptive_gripper.urdf'

# Elephant's link and joint names -> this repo's. The driven joint keeps the
# name every gripper here uses, so gripper_teleop and gripper_controller need
# nothing new. "left" is -x, as Elephant draws it.
LINKS = {
    'gripper_base': 'gripper_base',
    'gripper_left3': 'gripper_left_crank',
    'gripper_left2': 'gripper_left_rocker',
    'gripper_left1': 'gripper_left_finger',
    'gripper_right3': 'gripper_right_crank',
    'gripper_right2': 'gripper_right_rocker',
    'gripper_right1': 'gripper_right_finger',
}
JOINTS = {
    'gripper_controller': 'gripper_joint',
    'gripper_base_to_gripper_left2': 'gripper_left_rocker_joint',
    'gripper_left3_to_gripper_left1': 'gripper_left_finger_joint',
    'gripper_base_to_gripper_right3': 'gripper_right_crank_joint',
    'gripper_base_to_gripper_right2': 'gripper_right_rocker_joint',
    'gripper_right3_to_gripper_right1': 'gripper_right_finger_joint',
}

# rad, the driven joint's range. The standalone URDF says -0.70 closed; the one
# Elephant mounts on the myCobot 280 (mycobot_280_m5_adaptive_gripper.urdf)
# says -0.74, and so does their driver, which maps this range linearly onto
# pymycobot's 0-100 (mycobot_280/slider_control_adaptive_gripper.py). -0.74.
CLOSED = -0.74
OPEN = 0.15

# Vendor gripper_base axes -> ours: x = x, y = -z, z = y. The vendor mount's
# own rotation (about x, by ~pi/2), without its 0.47 deg error.
R = np.array([[1.0, 0.0, 0.0],
              [0.0, 0.0, -1.0],
              [0.0, 1.0, 0.0]])

PIN_HOLES = 7
PIN_HOLE_SIZE = (0.004, 0.006)     # m, the LEGO holes are 4.6 mm across
FACE_TOLERANCE = 3e-4              # m, vertices this close to a face are on it


def fetch(src, name):
    if src:
        return (pathlib.Path(src) / name).read_bytes()
    with urllib.request.urlopen(f'{URL}/{name}') as response:
        return response.read()


def load_dae(data):
    """Return a DAE's triangles, (n, 3, 3) metres, placed by its scene graph."""
    root = ET.fromstring(data)
    ns = {'c': root.tag.split('}')[0].strip('{')}
    unit = root.find('c:asset/c:unit', ns)
    scale = float(unit.get('meter')) if unit is not None else 1.0

    geometries = {}
    for g in root.iterfind('c:library_geometries/c:geometry', ns):
        mesh = g.find('c:mesh', ns)
        if mesh.findall('c:polylist', ns) or mesh.findall('c:polygons', ns):
            raise RuntimeError(f"{g.get('id')}: only <triangles> are handled")
        sources = {s.get('id'): s for s in mesh.findall('c:source', ns)}
        position = mesh.find("c:vertices/c:input[@semantic='POSITION']", ns)
        array = sources[position.get('source')[1:]].find('c:float_array', ns)
        verts = np.array(array.text.split(), dtype=float).reshape(-1, 3)
        faces = []
        for tri in mesh.findall('c:triangles', ns):
            inputs = tri.findall('c:input', ns)
            stride = 1 + max(int(i.get('offset')) for i in inputs)
            vertex = next(int(i.get('offset')) for i in inputs
                          if i.get('semantic') == 'VERTEX')
            index = np.array(tri.find('c:p', ns).text.split(), dtype=int)
            faces.append(verts[index.reshape(-1, stride)[:, vertex].reshape(-1, 3)])
        geometries[g.get('id')] = np.concatenate(faces)

    library = {n.get('id'): n for n in root.iterfind('c:library_nodes//c:node', ns)}
    out = []

    def walk(node, xf):
        if any(node.findall(f'c:{t}', ns) for t in ('translate', 'rotate', 'scale')):
            raise RuntimeError(f"{node.get('id')}: only <matrix> transforms are handled")
        for m in node.findall('c:matrix', ns):
            xf = xf @ np.array(m.text.split(), dtype=float).reshape(4, 4)
        for inst in node.findall('c:instance_geometry', ns):
            tris = geometries[inst.get('url')[1:]] @ xf[:3, :3].T + xf[:3, 3]
            out.append(tris[:, ::-1] if np.linalg.det(xf[:3, :3]) < 0 else tris)
        for inst in node.findall('c:instance_node', ns):
            walk(library[inst.get('url')[1:]], xf)
        for child in node.findall('c:node', ns):
            walk(child, xf)

    for scene in root.iterfind('c:library_visual_scenes/c:visual_scene', ns):
        for node in scene.findall('c:node', ns):
            walk(node, np.eye(4))
    if not out:
        raise RuntimeError('the scene instances no geometry')
    return np.concatenate(out) * scale


def _vector(element, attr, default):
    text = element.get(attr) if element is not None else None
    return np.array(text.split(), dtype=float) if text else np.array(default, dtype=float)


def load_tree(data):
    """(link -> visual offset, joint -> fields) from the vendor URDF, checked."""
    root = ET.fromstring(data)
    visual = {}
    for link in root.findall('link'):
        origin = link.find('visual/origin')
        if np.any(_vector(origin, 'rpy', [0, 0, 0])):
            raise RuntimeError(f"{link.get('name')}: a rotated visual - the tree changed")
        visual[link.get('name')] = _vector(origin, 'xyz', [0, 0, 0])
    joints = {}
    for j in root.findall('joint'):
        origin, mimic = j.find('origin'), j.find('mimic')
        if np.any(_vector(origin, 'rpy', [0, 0, 0])) or \
                not np.allclose(_vector(j.find('axis'), 'xyz', [1, 0, 0]), [0, 0, 1]):
            raise RuntimeError(f"{j.get('name')}: not a plain z joint - the tree changed")
        joints[j.get('name')] = {
            'parent': j.find('parent').get('link'),
            'child': j.find('child').get('link'),
            'xyz': _vector(origin, 'xyz', [0, 0, 0]),
            'upper': float(j.find('limit').get('upper')),
            'mimic': mimic.get('joint') if mimic is not None else None,
            'multiplier': float(mimic.get('multiplier')) if mimic is not None else 1.0,
        }
    if set(visual) != set(LINKS) or set(joints) != set(JOINTS):
        raise RuntimeError('the vendor URDF no longer has the links and joints named above')
    return visual, joints


def clusters(points, link):
    """Group 2D points into chains no wider than `link` between neighbours."""
    label = -np.ones(len(points), dtype=int)
    count = 0
    for i in range(len(points)):
        if label[i] >= 0:
            continue
        label[i] = count
        stack = [i]
        while stack:
            k = stack.pop()
            near = np.where((label < 0) &
                            (np.linalg.norm(points - points[k], axis=1) < link))[0]
            label[near] = count
            stack.extend(near.tolist())
        count += 1
    return [points[label == k] for k in range(count)]


def pin_pattern_centre(base):
    """The LEGO pin pattern's centre on the mounting face, vendor frame, metres."""
    verts = base.reshape(-1, 3)
    y0 = verts[:, 1].min()
    face = np.unique(np.round(verts[np.abs(verts[:, 1] - y0) < FACE_TOLERANCE][:, [0, 2]], 5),
                     axis=0)
    lo, hi = face.min(0), face.max(0)
    inner = face[np.all((face > lo + 0.002) & (face < hi - 0.002), axis=1)]
    holes = [c for c in clusters(inner, 0.0015)
             if PIN_HOLE_SIZE[0] < np.ptp(c, axis=0).max() < PIN_HOLE_SIZE[1]]
    if len(holes) != PIN_HOLES:
        raise RuntimeError(f'found {len(holes)} pin holes on the mounting face, '
                           f'not {PIN_HOLES}')
    centre = np.mean([(c.min(0) + c.max(0)) / 2.0 for c in holes], axis=0)
    return np.array([centre[0], y0, centre[1]]), (lo + hi) / 2.0


def rotation(axis, angle):
    a = np.asarray(axis, float) / np.linalg.norm(axis)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * k @ k


def write_stl(path, tris):
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    n /= np.linalg.norm(n, axis=1)[:, None] + 1e-12
    with open(path, 'wb') as f:
        f.write(b'myCobot adaptive gripper - from Elephant Robotics mycobot_ros2'.ljust(80, b' '))
        f.write(struct.pack('<I', len(tris)))
        for tri, nn in zip(tris.astype(np.float32), n.astype(np.float32)):
            f.write(struct.pack('<12fH', *nn, *tri[0], *tri[1], *tri[2], 0))


def fmt(v):
    return '[' + ', '.join(f'{x:.5f}' for x in v) + ']'


def main():
    here = pathlib.Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    parser.add_argument('--src', help='a local copy of the vendor adaptive_gripper directory')
    parser.add_argument('--out', default=here / 'src/arm_description/meshes/adaptive_gripper')
    args = parser.parse_args()
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    visual, joints = load_tree(fetch(args.src, VENDOR_URDF))
    leader = next(n for n, j in joints.items() if j['mimic'] is None)
    if JOINTS[leader] != 'gripper_joint' or joints[leader]['upper'] != OPEN:
        raise RuntimeError('the driven joint or its open limit changed upstream')

    # Each vendor link's origin, in the vendor gripper_base frame, at q = 0.
    by_child = {j['child']: (name, j) for name, j in joints.items()}
    origin_v = {}

    def vendor_origin(link):
        if link not in origin_v:
            if link == 'gripper_base':
                origin_v[link] = np.zeros(3)
            else:
                _, j = by_child[link]
                origin_v[link] = vendor_origin(j['parent']) + j['xyz']
        return origin_v[link]

    # Each mesh in the vendor gripper_base frame, assembled at q = 0.
    assembled = {link: load_dae(fetch(args.src, f'{link}.dae')) + visual[link] +
                 vendor_origin(link) for link in LINKS}

    centre, outline = pin_pattern_centre(assembled['gripper_base'])
    print(f'# pin pattern centre, vendor frame (mm): x {centre[0] * 1e3:.2f} '
          f'z {centre[2] * 1e3:.2f}; mounting face outline centre '
          f'x {outline[0] * 1e3:.2f} z {outline[1] * 1e3:.2f}')
    print(f'# mounting face at vendor y {centre[1] * 1e3:.2f} mm: Elephant\'s 34 mm mount '
          f'puts it {(0.034 + centre[1]) * 1e3:.2f} mm past their flange frame')

    # Ours: every link frame keeps gripper_base's orientation, at its pivot.
    pos = {link: (np.zeros(3) if link == 'gripper_base'
                  else R @ (vendor_origin(link) - centre)) for link in LINKS}
    local = {link: (assembled[link] - vendor_origin(link)) @ R.T for link in LINKS}
    local['gripper_base'] = (assembled['gripper_base'] - centre) @ R.T
    axis = R @ np.array([0.0, 0.0, 1.0])

    for link, tris in local.items():
        name = LINKS[link].removeprefix('gripper_')
        write_stl(out / f'{name}.stl', tris)

    def pose(q):
        """Every link's mesh in OUR gripper_base frame, the driven joint at q."""
        frames = {'gripper_base': (np.eye(3), np.zeros(3))}

        def frame(link):
            if link not in frames:
                _, j = by_child[link]
                rot, p = frame(j['parent'])
                offset = pos[link] - (pos[j['parent']] if j['parent'] != 'gripper_base' else 0)
                frames[link] = (rot @ rotation(axis, j['multiplier'] * q), p + rot @ offset)
            return frames[link]
        return {link: local[link] @ frame(link)[0].T + frame(link)[1] for link in LINKS}

    print('adaptive_gripper:')
    print(f'  axis: {fmt(axis)}')
    print(f'  base_box_min: {fmt(local["gripper_base"].reshape(-1, 3).min(0))}')
    print(f'  base_box_max: {fmt(local["gripper_base"].reshape(-1, 3).max(0))}')
    print('  links:')
    for name, j in joints.items():
        child = j['child']
        v = local[child].reshape(-1, 3)
        parent = j['parent']
        offset = pos[child] - (pos[parent] if parent != 'gripper_base' else 0)
        print(f'    {LINKS[child].removeprefix("gripper_")}:')
        print(f'      joint: {JOINTS[name]}')
        print(f'      parent: {LINKS[parent]}')
        print(f'      origin: {fmt(offset)}')
        print(f'      multiplier: {j["multiplier"]:.1f}')
        print(f'      box_min: {fmt(v.min(0))}')
        print(f'      box_max: {fmt(v.max(0))}')

    for label, q in (('closed', CLOSED), ('open', OPEN)):
        p = pose(q)
        left = p['gripper_left1'].reshape(-1, 3)
        right = p['gripper_right1'].reshape(-1, 3)
        lx, rx = left[:, 0].max(), right[:, 0].min()
        faces = np.vstack([left[left[:, 0] > lx - 5e-4], right[right[:, 0] < rx + 5e-4]])
        everything = np.vstack([m.reshape(-1, 3) for m in p.values()])
        print(f'  # {label} (q {q:+.2f}): gap {(rx - lx) * 1e3:.2f} mm, pads z '
              f'{faces[:, 2].min():.5f}..{faces[:, 2].max():.5f} y '
              f'{faces[:, 1].min():.5f}..{faces[:, 1].max():.5f}, whole gripper '
              f'{fmt(everything.min(0))}..{fmt(everything.max(0))}')
        if label == 'closed':
            tcp = [(lx + rx) / 2.0, (faces[:, 1].min() + faces[:, 1].max()) / 2.0,
                   (faces[:, 2].min() + faces[:, 2].max()) / 2.0]
            print(f'  tcp: {fmt(tcp)}')


if __name__ == '__main__':
    main()
