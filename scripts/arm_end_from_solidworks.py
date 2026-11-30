#!/usr/bin/env python3
"""
Rebuild the printed arm-end assembly's meshes from the operator's SolidWorks files.

The operator's CAD (2026-11-28) is native SolidWorks - .SLDASM and .SLDPRT,
no STL or STEP export - and nothing on Linux opens it. It does not need to:
SolidWorks keeps, inside every file, the triangles it draws the parts with
and, in an assembly, where each part sits. This script reads those and writes
the STLs in src/arm_description/meshes/arm_end/, each in the frame of the link
that carries it. Every judgement call is named below and repeated in that
folder's SOURCE.md.

    python3 scripts/arm_end_from_solidworks.py "additional cad/arm end assem"
    python3 scripts/arm_end_from_solidworks.py DIR --report    # numbers only

--report prints, in link6's frame, every number the description's YAMLs take
from this CAD, beside what the YAMLs say. Without it the meshes are written
too, placed by what the YAMLs say: run --report, fix the YAMLs, then write.
test_arm_end_meshes.py holds the written meshes and the YAMLs together.

THE FILE FORMAT (SolidWorks 2015 and later, read 2026-11-28; undocumented,
so each step is checked against something independent - see SOURCE.md):

- A file is a run of chunks, each `14 00 06 00 08 00`, five little-endian
  u32s (two unknown, compressed size, size, name length), the name with each
  byte's two nibbles swapped, and the data, raw deflate unless the two sizes
  are equal.
- A part's triangles are in `Contents/DisplayLists`; an assembly keeps every
  component's in `FaceTessellations/000-000-0NN`, indexed by
  `FaceTessellations/Directory`. Per face: `(4, 8, 2, K)` and K triangle-strip
  lengths, then `(12, 100, 2, N)` and N float32 points (metres, the part's own
  frame), then `(12, 100, 2, N)` and N unit normals.
- Where each component sits: `swXmlContents/COMPINSTANCETREE`, an XML tree
  whose swTransform is 16 numbers: the rotation, read TRANSPOSED from rows
  0:3, 4:7 and 8:11, and the translation at 12:15. A sub-assembly's parts are
  in its own frame, placed by its own swTransform in its parent.
"""
import argparse
import pathlib
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib

import numpy as np
import yaml

REPO = pathlib.Path(__file__).resolve().parent.parent
DESC = REPO / 'src' / 'arm_description'
OUT = DESC / 'meshes' / 'arm_end'

LIDAR_ASSEMBLY = 'assem_arm-end_lidar_v1.SLDASM'   # the plate, with the lidar on
MAGNET_ASSEMBLY = 'assem_magnet_v1.SLDASM'         # the magnet's stack, on its own

# ---- from the arm_end's frame to link6's ------------------------------------
# arm_end_v1 is the operator's stand-in for the arm's end, "to mimic the
# mounting holes": a disc 37.8 mm across and 12.7 mm long. Its outer face is
# the flange face, which is 1.7 mm out along link6 +z (MEASURED, every tool
# YAML's flange_offset). Its axis is link6's z.
FLANGE_OFFSET = 0.0017
# The turn about that axis is not in the CAD. Taken from the camera, which
# the operator gave as the anchor ("everything is in relatively the same
# position ... with respect to the camera"): its lens sits at 225 deg about
# the arm_end's z from +x, and at arducam_flange.yaml's 225 deg from link6's
# +y, so link6 is the arm_end turned 90 deg. Checked independently by the
# lidar: so turned, the C1's cable connector points opposite the lid arrow
# that rplidar_c1.yaml's mount_yaw (CHECKED by hand, 2026-11-02) puts at
# +45 deg.
ARM_END_TO_LINK6_YAW = np.pi / 2

# ---- judgement calls ---------------------------------------------------------
# In the CAD the C1 floats 2.04 mm above the top of its printed mount (20.67
# mm off the flange face), which cannot be. The operator measured the
# lidar's base at 20.66 mm (rplidar_c1.yaml, 2026-11-02): it rests on the
# mount. So the C1 is drawn moved down onto it.
LIDAR_REST_ON_MOUNT = True

# Vertex clustering for the two vendor models, whose component-level detail
# (every resistor on the camera board, every rib in the C1) is ~130,000
# triangles that RViz redraws every frame. Points within this grid merge.
DETAIL_GRID = {'camera': 0.0004, 'RPLIDAR_C1': 0.0004, 'lego-pin_v1': 0.0003}

# Which parts go in which file. Each file is in its carrier's frame.
PLATE_PARTS = ('camera-mount_v4', 'camera-mount-bottom_v1', 'cable-reinforce-top_v1',
               'cable-reinforce-bottom_v1', 'lego-pin_v1', 'spacer-6mm_v1')
ADAPTER_PARTS = ('intermediate-mnt_v1', 'spacer-6mm_v1')


# ---- reading SolidWorks --------------------------------------------------------
def streams(path):
    """{name: [data, ...]} for every chunk in a SolidWorks file."""
    d = path.read_bytes()
    out = {}
    for m in re.finditer(re.escape(b'\x14\x00\x06\x00\x08\x00'), d):
        p = m.start() + 6
        if p + 20 > len(d):
            continue
        _, _, csz, usz, nlen = struct.unpack_from('<5I', d, p)
        if nlen > 300 or csz > len(d):
            continue
        name = bytes(((b << 4) | (b >> 4)) & 0xff for b in d[p + 20:p + 20 + nlen])
        body = d[p + 20 + nlen:p + 20 + nlen + csz]
        try:
            data = zlib.decompress(body, -15) if csz != usz else body
        except zlib.error:
            continue
        out.setdefault(name.decode('latin1'), []).append(data)
    return out


STRIP_TAG = struct.pack('<3I', 12, 100, 2)


def strip_lengths(d, o, n):
    """Return the (4, 8, 2, K) strip-length list that ends at o and sums to n."""
    for k in range(1, 4000):
        s = o - 4 * k - 16
        if s < 0:
            break
        if struct.unpack_from('<4I', d, s) == (4, 8, 2, k):
            lengths = struct.unpack_from(f'<{k}I', d, s + 16)
            if sum(lengths) == n:
                return lengths
    raise ValueError(f'no strip lengths for the {n} points at {o:#x}')


def triangles(d):
    """Every face's triangles in a tessellation blob, wound to its normals."""
    tris = []
    i = 0
    tags = [m.start() for m in re.finditer(re.escape(STRIP_TAG), d)]
    while i < len(tags):
        o = tags[i]
        n = struct.unpack_from('<I', d, o + 12)[0]
        o2 = o + 16 + n * 12
        if not (0 < n < 10 ** 7 and o2 + 16 <= len(d)
                and struct.unpack_from('<4I', d, o2) == (12, 100, 2, n)):
            i += 1
            continue
        pts = np.frombuffer(d, '<f4', n * 3, o + 16).reshape(n, 3).astype(float)
        nrm = np.frombuffer(d, '<f4', n * 3, o2 + 16).reshape(n, 3).astype(float)
        start = 0
        for length in strip_lengths(d, o, n):
            for k in range(length - 2):
                t = [start + k, start + k + 1, start + k + 2]
                if k % 2:
                    t[1], t[2] = t[2], t[1]
                a, b, c = pts[t]
                face = np.cross(b - a, c - a)
                if np.linalg.norm(face) < 1e-14:
                    continue                        # a strip's joining triangle
                if np.dot(face, nrm[t].sum(0)) < 0:
                    t[1], t[2] = t[2], t[1]
                tris.append(pts[t])
            start += length
        while i < len(tags) and tags[i] < o2 + 16 + n * 12:
            i += 1
    return np.array(tris).reshape(-1, 3, 3)


def placements(s):
    """{(assembly, 'part-N'): 4x4} from the component tree."""
    ns = '{http://www.solidworks.com/sw2003/schema}'
    root = ET.fromstring(s['swXmlContents/COMPINSTANCETREE'][0])
    out = {}
    for model in root.iter(ns + 'swModel'):
        for ref in model.findall(ns + 'swReference'):
            t = [float(x) for x in ref.get('swTransform').split()]
            m = np.eye(4)
            m[:3, :3] = np.array([t[0:3], t[4:7], t[8:11]]).T
            m[:3, 3] = t[12:15]
            out[(model.get('swName'), f"{ref.get('swName')}-{ref.get('swReferenceNumber')}")] = m
    return out


def components(path):
    """[(part name, sub-assembly or '', triangles in the part's frame, 4x4 into the assembly)]."""
    s = streams(path)
    where = placements(s)
    directory = s['FaceTessellations/Directory'][0]
    blobs = [v[0] for k, v in s.items() if k.startswith('FaceTessellations/000-')]
    entries = []
    for m in re.finditer(re.escape(b'\xff\xfe\xff'), directory):
        o = m.start()
        n = directory[o + 3]
        name = directory[o + 4:o + 4 + 2 * n].decode('utf-16le', 'replace')
        if '@' in name:
            entries.append((name, o + 4 + 2 * n))
    # A part used twice is meshed once: its repeat names the first one's id.
    starts = {}
    for _, e in entries:
        raw = directory[e:e + 28]
        mesh_id = raw[12:20] if any(raw[12:20]) else raw[20:28]
        for b, blob in enumerate(blobs):
            p = blob.find(mesh_id)
            if p >= 0:
                starts[mesh_id] = (b, p - 4)
                break
    out = []
    for name, e in entries:
        raw = directory[e:e + 28]
        mesh_id = raw[12:20] if any(raw[12:20]) else raw[20:28]
        b, p = starts[mesh_id]
        after = [q for (c, q) in starts.values() if c == b and q > p]
        tris = triangles(blobs[b][p:min(after) if after else None])
        m = np.eye(4)
        hops = name.split('/')
        for hop in hops:
            part, parent = hop.split('@')
            m = m @ where[(parent, part)]
        sub = hops[0].split('@')[0].rsplit('-', 1)[0] if len(hops) > 1 else ''
        out.append((part.rsplit('-', 1)[0], sub, tris, m))
    return out


# ---- geometry ------------------------------------------------------------------
def moved(tris, m):
    return (tris.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]).reshape(-1, 3, 3)


def rpy(r, p, y):
    """Return URDF's fixed-axis roll-pitch-yaw as a 3x3."""
    cr, sr, cp, sp, cy, sy = np.cos(r), np.sin(r), np.cos(p), np.sin(p), np.cos(y), np.sin(y)
    rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
    ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
    rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
    return rz @ ry @ rx


def frame(xyz, r=(0.0, 0.0, 0.0)):
    m = np.eye(4)
    m[:3, :3] = rpy(*r)
    m[:3, 3] = xyz
    return m


def simplify(tris, grid):
    """Vertex clustering: merge points within `grid`, drop what collapses."""
    v = tris.reshape(-1, 3)
    keys, inverse = np.unique(np.round(v / grid).astype(np.int64), axis=0,
                              return_inverse=True)
    inverse = inverse.reshape(-1)
    sums = np.zeros((len(keys), 3))
    np.add.at(sums, inverse, v)
    centres = sums / np.bincount(inverse)[:, None]
    idx = inverse.reshape(-1, 3)
    keep = (idx[:, 0] != idx[:, 1]) & (idx[:, 1] != idx[:, 2]) & (idx[:, 0] != idx[:, 2])
    idx = idx[keep]
    idx = idx[np.unique(np.sort(idx, axis=1), axis=0, return_index=True)[1]]
    return centres[idx]


def write_stl(path, tris):
    tris = tris.astype('<f4')
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    n /= np.linalg.norm(n, axis=1)[:, None] + 1e-30
    rec = np.zeros(len(tris), dtype=[('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')])
    rec['n'], rec['v'] = n, tris
    with open(path, 'wb') as f:
        f.write(b'arm_end_from_solidworks.py'.ljust(80, b' '))
        f.write(struct.pack('<I', len(tris)))
        f.write(rec.tobytes())


# ---- the assembly in link6's frame -------------------------------------------
def link6_parts(cad):
    """{(group, part name): [triangles in link6's frame, one per instance]}.

    group is 'plate' for the plate and what is always on it, 'lidar' for the
    lidar's sub-assembly, 'magnet' for the magnet's.
    """
    top = components(cad / LIDAR_ASSEMBLY)
    mag = components(cad / MAGNET_ASSEMBLY)
    arm_end = [(t, m) for (p, _, t, m) in top if p == 'arm_end_v1']
    assert len(arm_end) == 1, len(arm_end)
    t, m = arm_end[0]
    face = m @ frame([0, 0, t.reshape(-1, 3)[:, 2].max()])
    to_link6 = frame([0, 0, FLANGE_OFFSET], (0, 0, ARM_END_TO_LINK6_YAW)) @ np.linalg.inv(face)
    # The magnet's stack was saved on its own: placed by the part it shares
    # with the lidar's, the intermediate mount the pins hold.
    shared = 'intermediate-mnt_v1'
    (m_top,) = [m for (p, _, _, m) in top if p == shared]
    (m_mag,) = [m for (p, _, _, m) in mag if p == shared]
    mag_to_top = m_top @ np.linalg.inv(m_mag)
    out = {}
    for p, sub, t, m in top:
        if p != 'arm_end_v1':
            group = 'lidar' if sub == 'assem_lidar_v1' else 'plate'
            out.setdefault((group, p), []).append(moved(t, to_link6 @ m))
    for p, _, t, m in mag:
        out.setdefault(('magnet', p), []).append(moved(t, to_link6 @ mag_to_top @ m))
    return out


def bounds(arrays):
    v = np.concatenate([a.reshape(-1, 3) for a in arrays])
    return v.min(0), v.max(0)


def cad_numbers(parts):
    """Every number the YAMLs take from the CAD, in link6's frame (metres)."""
    face = FLANGE_OFFSET
    lo, hi = bounds(parts[('plate', 'camera')])
    cam = np.concatenate([a.reshape(-1, 3) for a in parts[('plate', 'camera')]])
    lens = cam[cam[:, 2] > hi[2] - 0.004]
    axis = (lens[:, :2].min(0) + lens[:, :2].max(0)) / 2
    radius = float(np.hypot(*axis))
    angle = float(np.arctan2(-axis[0], axis[1]) % (2 * np.pi))
    pin_lo, pin_hi = bounds(parts[('plate', 'lego-pin_v1')])
    adapter_lo, _ = bounds(parts[('lidar', 'intermediate-mnt_v1')])
    mount_lo, mount_hi = bounds(parts[('lidar', 'lidar-mount_v3')])
    c1_lo, c1_hi = bounds(parts[('lidar', 'RPLIDAR_C1')])
    plate_lo, plate_hi = bounds(parts[('plate', 'camera-mount_v4')])
    mag_lo, mag_hi = bounds(parts[('magnet', 'magnet_v2')])
    mmount_lo, mmount_hi = bounds(parts[('magnet', 'magnet-mnt_v1')])
    fl = np.concatenate([a.reshape(-1, 3) for a in parts[('plate', 'flashlight_v1')]])
    return {
        'camera radius': radius, 'camera angle': angle,
        'camera lens_out': hi[2] - face,
        'plate top (off the face)': plate_hi[2] - face,
        "tool seat, the pins' collar (off the face)": adapter_lo[2] - face,
        'lidar mount top (off the face)': mount_hi[2] - face,
        'C1 bottom as drawn (off the face)': c1_lo[2] - face,
        'C1 height': c1_hi[2] - c1_lo[2],
        'magnet back (off the face)': mag_lo[2] - face,
        'magnet mount top (off the face)': mmount_hi[2] - face,
        'magnet length': mag_hi[2] - mag_lo[2],
        'magnet face (off the face)': mag_hi[2] - face,
        'flashlight axis radius': float(np.hypot(*((fl[:, :2].min(0) + fl[:, :2].max(0)) / 2))),
        'pins reach (off the face)': pin_hi[2] - face,
    }


# ---- the description's own frames -----------------------------------------------
def load(rel, key):
    return yaml.safe_load((DESC / 'config' / rel).read_text())[key]


def camera_link_in_link6():
    cf = load('camera_mounts/arducam_flange.yaml', 'arducam_flange')
    a = cf['angle']
    return frame([-cf['radius'] * np.sin(a), cf['radius'] * np.cos(a),
                  cf['flange_offset'] + cf['lens_out']],
                 (cf['image_roll'], -np.pi / 2, a - np.pi / 2))


def lidar_body_in_link6():
    lc = load('lidar_mounts/rplidar_c1.yaml', 'rplidar_c1')
    return frame([0, 0, lc['flange_offset'] + lc['standoff'] + lc['body'][2] / 2],
                 (0, 0, lc['mount_yaw']))


def magnet_body_in_link6():
    mg = load('magnet_mounts/adafruit_3872.yaml', 'adafruit_3872')
    return frame([0, 0, mg['flange_offset'] + mg['mount_thickness'] + mg['body'][2] / 2])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('cad', type=pathlib.Path, help='the folder holding the .SLDASM files')
    ap.add_argument('--report', action='store_true', help='print the numbers, write nothing')
    args = ap.parse_args()
    parts = link6_parts(args.cad)
    for (where, p), arrays in sorted(parts.items()):
        lo, hi = bounds(arrays)
        print(f'{where:6s} {p:26s} x{len(arrays)}  '
              f'mm {np.round(lo * 1000, 1)} .. {np.round(hi * 1000, 1)}')
    print()
    for k, v in cad_numbers(parts).items():
        print(f'  {k:44s} {v:.5f}' + ('' if 'angle' in k else f'   ({v * 1000:.2f} mm)'))
    if args.report:
        return 0

    def gather(where, names):
        out = []
        for (w, p), arrays in parts.items():
            if w == where and p in names:
                for a in arrays:
                    out.append(simplify(a, DETAIL_GRID[p]) if p in DETAIL_GRID else a)
        return np.concatenate(out)

    c1 = gather('lidar', ('RPLIDAR_C1',))
    if LIDAR_REST_ON_MOUNT:
        mount_top = bounds(parts[('lidar', 'lidar-mount_v3')])[1][2]
        c1 = c1 - np.array([0, 0, c1.reshape(-1, 3)[:, 2].min() - mount_top])
    lidar_body = np.linalg.inv(lidar_body_in_link6())
    magnet_body = np.linalg.inv(magnet_body_in_link6())
    files = {
        # On wrist_camera_mount_base, which is link6's frame.
        'plate.stl': gather('plate', PLATE_PARTS),
        'flashlight.stl': gather('plate', ('flashlight_v1',)),
        'camera.stl': moved(gather('plate', ('camera',)), np.linalg.inv(camera_link_in_link6())),
        'lidar_mount.stl': moved(gather('lidar', ADAPTER_PARTS + ('lidar-mount_v3',)), lidar_body),
        'rplidar_c1.stl': moved(c1, lidar_body),
        'magnet_mount.stl': moved(gather('magnet', ADAPTER_PARTS + ('magnet-mnt_v1',)),
                                  magnet_body),
        'magnet.stl': moved(gather('magnet', ('magnet_v2',)), magnet_body),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    for name, tris in files.items():
        write_stl(OUT / name, tris)
        lo, hi = tris.reshape(-1, 3).min(0), tris.reshape(-1, 3).max(0)
        print(f'wrote {name:18s} {len(tris):6d} triangles, '
              f'mm {np.round(lo * 1000, 1)} .. {np.round(hi * 1000, 1)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
