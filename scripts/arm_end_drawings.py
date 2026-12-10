#!/usr/bin/env python3
"""
Draw the arm's printed end for the manual: assembled, taken apart, and each part.

    python3 scripts/arm_end_drawings.py OUT_DIR
    python3 scripts/arm_end_drawings.py OUT_DIR --only exploded

The pictures come from the operator's own SolidWorks files in
`additional cad/arm end assem/`, read by scripts/arm_end_from_solidworks.py
(docs/arm-end.md s2), so they show the parts as designed, not as printed.
Each part sits where the assembly puts it, in link6's frame: +z is out of
the arm's flange, towards the tool. The arm's own end is SolidWorks'
stand-in disc (`arm_end_v1`), drawn grey.

matplotlib only (Agg), orthographic, one Poly3DCollection per picture so
every triangle is depth-sorted against every other.
"""

import argparse
import pathlib
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
from mpl_toolkits.mplot3d import proj3d  # noqa: E402
from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # noqa: E402
import numpy as np  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import arm_end_from_solidworks as cad  # noqa: E402, I100

CAD_DIR = cad.REPO / 'additional cad' / 'arm end assem'

# What each SolidWorks part is, in the manual's words, and its colour.
NAMES = {
    'arm_end_v1': ("the arm's end", '#9aa0a6'),
    'camera-mount_v4': ('camera plate', '#4f7fd6'),
    'camera-mount-bottom_v1': ('flashlight strap', '#e3a33b'),
    'flashlight_v1': ('flashlight', '#cfcfcf'),
    'cable-reinforce-top_v1': ('cable guard', '#4e9a5d'),
    'cable-reinforce-bottom_v1': ('guard clamp bars (2)', '#9fd3a8'),
    'lego-pin_v1': ('LEGO pins (2)', '#c0392b'),
    'spacer-6mm_v1': ('standoffs (4)', '#8e7cc3'),
    'camera': ('camera', '#2e7d32'),
    'intermediate-mnt_v1': ('tool adapter', '#e67e22'),
    'lidar-mount_v3': ('lidar plate', '#3d9ccf'),
    'RPLIDAR_C1': ('lidar', '#444444'),
    'magnet-mnt_v1': ('magnet plate', '#3d9ccf'),
    'magnet_v2': ('magnet post (magnet at its tip)', '#b0b7bf'),
}
# The plate's long axis, from its middle towards the flashlight's end. The
# camera's end is the other way.
ALONG = np.array([-1.0, 1.0, 0.0]) / np.sqrt(2.0)
# Looking across the plate, the camera's end on the right.
AZIM = -135
LIGHT = np.array([0.35, -0.55, 0.75])
LIGHT = LIGHT / np.linalg.norm(LIGHT)


def load():
    """Return {(group, part): [triangles in mm, one per instance]}, the arm's end included."""
    parts = cad.link6_parts(CAD_DIR)
    top = cad.components(CAD_DIR / cad.LIDAR_ASSEMBLY)
    (t, m), = [(t, m) for (p, _, t, m) in top if p == 'arm_end_v1']
    face = m @ cad.frame([0, 0, t.reshape(-1, 3)[:, 2].max()])
    to_link6 = cad.frame([0, 0, cad.FLANGE_OFFSET],
                         (0, 0, cad.ARM_END_TO_LINK6_YAW)) @ np.linalg.inv(face)
    parts[('arm', 'arm_end_v1')] = [cad.moved(t, to_link6 @ m)]
    out = {}
    for key, arrays in parts.items():
        grid = 0.0007 if key[1] in ('camera', 'RPLIDAR_C1', 'lego-pin_v1') else None
        out[key] = [(cad.simplify(a, grid) if grid else a) * 1000.0 for a in arrays]
    return out


def shade(tris, colour):
    """Return one RGBA per triangle: the part's colour, lit by LIGHT from both sides."""
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    n /= np.linalg.norm(n, axis=1)[:, None] + 1e-12
    k = 0.45 + 0.55 * np.abs(n @ LIGHT)
    rgb = np.array(matplotlib.colors.to_rgb(colour))
    out = np.ones((len(tris), 4))
    out[:, :3] = np.clip(rgb[None, :] * k[:, None], 0, 1)
    return out


def draw(pieces, path, elev=22, azim=-58, labels=(), size=(11, 8), title=None,
         zoom=1.0, square=False):
    """
    Draw [(triangles, colour)] to `path`, with labels in two columns beside it.

    labels: [(text, points, column)] or [(text, points, column, aim)]: a
    line from the label, in the 'left' or 'right' column, to a point of
    `points` (a part's vertices). aim 'edge' (the default) takes the point
    furthest towards the column among the middle of the part's height on the
    page, so the line ends on the part's outline; 'middle' the middle of the
    part on the page; 'bottom' its lowest point there.
    """
    fig = plt.figure(figsize=size, dpi=110)
    side = 0.2 if labels else 0.0
    ax = fig.add_axes([side, 0.0, 1 - 2 * side, 0.95 if title else 1.0],
                      projection='3d', proj_type='ortho')
    tris = np.concatenate([t for t, _ in pieces])
    faces = np.concatenate([shade(t, c) for t, c in pieces])
    ax.add_collection3d(Poly3DCollection(tris, facecolors=faces, edgecolors='none',
                                         linewidths=0))
    v = tris.reshape(-1, 3)
    lo, hi = v.min(0), v.max(0)
    pad = 0.03 * (hi - lo).max()
    lo, hi = lo - pad, hi + pad
    ax.set_xlim(lo[0], hi[0])
    ax.set_ylim(lo[1], hi[1])
    ax.set_zlim(lo[2], hi[2])
    # A box the shape of the parts keeps millimetres equal on every axis.
    ax.set_box_aspect(tuple(hi - lo), zoom=zoom)
    ax.view_init(elev=elev, azim=azim)
    ax.set_axis_off()
    fig.canvas.draw()
    to_fig = fig.transFigure.inverted()
    placed = {'left': [], 'right': []}
    for label in labels:
        text, points, column = label[:3]
        aim = label[3] if len(label) > 3 else 'edge'
        pts = np.asarray(points, dtype=float).reshape(-1, 3)
        xs, ys, _ = proj3d.proj_transform(pts[:, 0], pts[:, 1], pts[:, 2], ax.get_proj())
        if aim == 'middle':
            x2, y2 = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
        elif aim == 'bottom':
            low, high = np.percentile(xs, [35, 65])
            band = (xs >= low) & (xs <= high)
            i = np.argmin(np.where(band, ys, np.inf))
            x2, y2 = xs[i], ys[i]
        else:
            low, high = np.percentile(ys, [35, 65])
            band = (ys >= low) & (ys <= high)
            if column == 'right':
                i = np.argmax(np.where(band, xs, -np.inf))
            else:
                i = np.argmin(np.where(band, xs, np.inf))
            x2, y2 = xs[i], ys[i]
        fx, fy = to_fig.transform(ax.transData.transform((x2, y2)))
        placed[column].append([fy, fx, fy, text])
    for column, items in placed.items():
        items.sort(key=lambda item: item[0])
        for i in range(1, len(items)):
            items[i][2] = max(items[i][2], items[i - 1][2] + 0.05)
        overflow = (items[-1][2] - 0.95) if items else 0
        if overflow > 0:
            for item in items:
                item[2] -= overflow
        for _, fx, ty, text in items:
            tx = 0.02 if column == 'left' else 0.98
            ax.annotate(text, xy=(fx, _), xycoords='figure fraction',
                        xytext=(tx, ty), textcoords='figure fraction',
                        ha='left' if column == 'left' else 'right', va='center',
                        fontsize=12, color='#111111', annotation_clip=False,
                        bbox={'boxstyle': 'round,pad=0.3', 'fc': 'white',
                              'ec': '#888888', 'lw': 0.6},
                        arrowprops={'arrowstyle': '-', 'color': '#333333', 'lw': 0.8,
                                    'shrinkA': 0, 'shrinkB': 0})
    if title:
        fig.suptitle(title, fontsize=13)
    fig.savefig(path, facecolor='white')
    plt.close(fig)
    crop(path, square=square)


def crop(path, margin=16, square=False):
    """Cut the white margins off a picture; with square, centre it on a square."""
    from PIL import Image
    image = Image.open(path).convert('RGB')
    grey = np.asarray(image).min(axis=2)
    rows = np.where(grey.min(axis=1) < 245)[0]
    cols = np.where(grey.min(axis=0) < 245)[0]
    if len(rows) and len(cols):
        box = (max(cols[0] - margin, 0), max(rows[0] - margin, 0),
               min(cols[-1] + margin, image.width), min(rows[-1] + margin, image.height))
        image = image.crop(box)
    if square:
        side = max(image.size)
        canvas = Image.new('RGB', (side, side), 'white')
        canvas.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
        image = canvas
    image.save(path)


def pieces_of(parts, keys, lift=None):
    """Return [(triangles, colour)] for `keys`, each lifted along z by lift[part] mm."""
    out = []
    for key in keys:
        for tris in parts[key]:
            t = tris.copy()
            if lift and key[1] in lift:
                t[:, :, 2] += lift[key[1]]
            out.append((t, NAMES[key[1]][1]))
    return out


def point_on(parts, key, lift=0.0, which=0, where=(0.5, 0.5, 1.0)):
    """Return a point on a part's bounding box for a leader line: `where` is a fraction of it."""
    v = parts[key][which].reshape(-1, 3)
    lo, hi = v.min(0), v.max(0)
    p = lo + (hi - lo) * np.array(where)
    p[2] += lift
    return p


PLATE = [('plate', p) for p in ('camera-mount_v4', 'camera-mount-bottom_v1', 'flashlight_v1',
                                'cable-reinforce-top_v1', 'cable-reinforce-bottom_v1',
                                'lego-pin_v1', 'spacer-6mm_v1', 'camera')]


def moved_pieces(parts, keys, offset=None):
    """Return [(triangles, colour)] for `keys`, each moved by offset[part] (mm, xyz)."""
    out = []
    for key in keys:
        for tris in parts[key]:
            t = tris.copy()
            if offset and key[1] in offset:
                t += np.asarray(offset[key[1]], dtype=float)
            out.append((t, NAMES[key[1]][1]))
    return out


def vertices(parts, key, offset=None):
    """Return the vertices of a part's first instance, moved as the part is."""
    v = parts[key][0].reshape(-1, 3)
    if offset and key[1] in offset:
        v = v + np.asarray(offset[key[1]], dtype=float)
    return v


def key_of(part):
    """Return the (group, part) key of a part on the plate, or of the arm's end."""
    return ('arm', part) if part == 'arm_end_v1' else ('plate', part)


def assembled(parts, out):
    """Draw the plate on the arm's end, everything in place, no tool."""
    keys = [('arm', 'arm_end_v1')] + PLATE
    spots = [('flashlight_v1', 'left', 'edge'), ('camera-mount-bottom_v1', 'left', 'edge'),
             ('camera-mount_v4', 'left', 'middle'), ('lego-pin_v1', 'left', 'middle'),
             ('arm_end_v1', 'left', 'bottom'),
             ('camera', 'right', 'edge'), ('spacer-6mm_v1', 'right', 'edge'),
             ('cable-reinforce-bottom_v1', 'right', 'edge'),
             ('cable-reinforce-top_v1', 'right', 'edge')]
    labels = [(NAMES[p][0], vertices(parts, key_of(p)), c, a) for p, c, a in spots]
    draw(moved_pieces(parts, keys), out / 'arm-end-assembled.png', labels=labels,
         elev=28, azim=AZIM, zoom=1.5)


# Taken apart: the arm's end and the cable guard (which rides on the arm)
# down, the flashlight down and its strap out, the rest up in the order
# it goes on.
EXPLODE = {
    'arm_end_v1': (0, 0, -30), 'cable-reinforce-top_v1': (0, 0, -30),
    'camera-mount_v4': (0, 0, 0),
    'flashlight_v1': (0, 0, -35), 'camera-mount-bottom_v1': tuple(ALONG * 30),
    'lego-pin_v1': (0, 0, 28), 'cable-reinforce-bottom_v1': (0, 0, 22),
    'spacer-6mm_v1': (0, 0, 38), 'camera': (0, 0, 58),
}
# The order of the steps in the manual, and each label's side.
STEPS = [('arm_end_v1', 'left'), ('cable-reinforce-top_v1', 'right'),
         ('camera-mount_v4', 'left'), ('lego-pin_v1', 'left', 'middle'),
         ('cable-reinforce-bottom_v1', 'right'), ('spacer-6mm_v1', 'right'),
         ('camera', 'right'), ('flashlight_v1', 'left'), ('camera-mount-bottom_v1', 'left')]


def exploded(parts, out):
    """Draw the plate taken apart, each part numbered in the order it goes on."""
    keys = [('arm', 'arm_end_v1')] + PLATE
    labels = []
    for n, (part, *how) in enumerate(STEPS):
        text = NAMES[part][0] if n == 0 else '%d  %s' % (n, NAMES[part][0])
        labels.append((text, vertices(parts, key_of(part), EXPLODE), *how))
    draw(moved_pieces(parts, keys, EXPLODE), out / 'arm-end-exploded.png', labels=labels,
         elev=24, azim=AZIM, size=(11, 10), zoom=1.45)


def tool_stack(parts, out, group, tool_parts, file_name, zoom):
    """Draw a tool's stack on the plate's pins, taken apart."""
    offset = {'intermediate-mnt_v1': (0, 0, 20), 'spacer-6mm_v1': (0, 0, 35)}
    offset.update({p: (0, 0, 55 + 20 * i) for i, p in enumerate(tool_parts)})
    keys = [('arm', 'arm_end_v1')] + [k for k in PLATE if k[1] != 'cable-reinforce-top_v1']
    stack = [(group, p) for p in ['intermediate-mnt_v1', 'spacer-6mm_v1'] + tool_parts]
    pieces = moved_pieces(parts, keys) + moved_pieces(parts, stack, offset)
    labels = [('LEGO pins, in the plate', vertices(parts, ('plate', 'lego-pin_v1')), 'left',
               'middle')]
    for n, p in enumerate(['intermediate-mnt_v1', 'spacer-6mm_v1'] + tool_parts, 1):
        labels.append(('%d  %s' % (n, NAMES[p][0]), vertices(parts, (group, p), offset),
                       'right'))
    draw(pieces, out / file_name, labels=labels, elev=24, azim=AZIM, size=(11, 11),
         zoom=zoom)


def each_part(parts, out):
    """Draw one small picture of every printed part, on its own."""
    printed = ['camera-mount_v4', 'camera-mount-bottom_v1', 'cable-reinforce-top_v1',
               'cable-reinforce-bottom_v1', 'intermediate-mnt_v1',
               'lidar-mount_v3', 'magnet-mnt_v1', 'magnet_v2']
    group = {'lidar-mount_v3': 'lidar', 'magnet-mnt_v1': 'magnet', 'magnet_v2': 'magnet',
             'intermediate-mnt_v1': 'lidar'}
    for part in printed:
        key = (group.get(part, 'plate'), part)
        tris = parts[key][0]
        draw([(tris, NAMES[part][1])], out / ('part-%s.png' % part), size=(4, 4),
             elev=28, azim=-50, square=True)


# The plate on the arm's end, assembled, from above and from its two long
# sides: what a photo of the real one would show, for putting a plate back
# the same way round (the manual's Arm End Plate). (file, elev, azim, the
# column the camera's labels go in)
VIEWS = [('arm-end-above.png', 90, AZIM, 'right'),
         ('arm-end-side-1.png', 0, AZIM, 'right'),
         ('arm-end-side-2.png', 0, AZIM + 180, 'left')]


def views(parts, out):
    """Draw the assembled plate from above and from each long side."""
    keys = [('arm', 'arm_end_v1')] + PLATE
    for file_name, elev, azim, camera_side in VIEWS:
        light_side = 'left' if camera_side == 'right' else 'right'
        if elev == 90:
            # The arm's end and the cable guard are under the plate, out of sight.
            spots = [('flashlight_v1', light_side, 'middle'),
                     ('camera-mount-bottom_v1', light_side, 'edge'),
                     ('camera-mount_v4', light_side, 'bottom'),
                     ('lego-pin_v1', camera_side, 'middle'),
                     ('camera', camera_side, 'middle')]
        else:
            # The arm's end is between the flashlight and the cable guard,
            # so no line reaches it without crossing one: the manual's
            # caption names it.
            spots = [('flashlight_v1', light_side, 'bottom'),
                     ('camera-mount_v4', light_side, 'edge'),
                     ('lego-pin_v1', camera_side, 'middle'),
                     ('camera', camera_side, 'middle'),
                     ('cable-reinforce-top_v1', camera_side, 'edge')]
        labels = [(NAMES[p][0], vertices(parts, key_of(p)), c, a) for p, c, a in spots]
        draw(moved_pieces(parts, keys), out / file_name, labels=labels,
             elev=elev, azim=azim, size=(11, 7), zoom=1.4)


def main():
    """Draw every picture, or the one asked for."""
    p = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    p.add_argument('out', type=pathlib.Path)
    p.add_argument('--only', choices=('assembled', 'exploded', 'lidar', 'magnet', 'parts',
                                      'views'))
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    parts = load()
    jobs = {
        'assembled': lambda: assembled(parts, args.out),
        'exploded': lambda: exploded(parts, args.out),
        'lidar': lambda: tool_stack(parts, args.out, 'lidar',
                                    ['lidar-mount_v3', 'RPLIDAR_C1'], 'arm-end-lidar.png',
                                    1.4),
        'magnet': lambda: tool_stack(parts, args.out, 'magnet',
                                     ['magnet-mnt_v1', 'magnet_v2'], 'arm-end-magnet.png',
                                     1.1),
        'parts': lambda: each_part(parts, args.out),
        'views': lambda: views(parts, args.out),
    }
    for name, job in jobs.items():
        if args.only in (None, name):
            job()
            print('drew', name)


if __name__ == '__main__':
    main()
