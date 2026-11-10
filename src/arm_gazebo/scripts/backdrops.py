#!/usr/bin/env python3
"""Whole landscapes round the arm, for block code's backgrounds (D-050).

"set the background to [moon]" puts up a sky, a ground and SCENERY: hills,
rocks, craters, trees, a planet in the sky, or the inside of a spaceship's
bay. All of it is decoration in the sense of sim_scenes.py: drawn, never
touched, so the rules and the arm pass through it. The scenery stands only
OUTSIDE the walls (OUTSIDE_M), out to a few metres, so it never sits in the
arm's way or under a thing a program adds; only flat floor marks (the bay's
plates, the grid) come inside.

Everything is made here from boxes, cylinders and spheres, with a fixed
random seed per backdrop, so the same background looks the same every time.
`grid()` is the floor grid and axes of "show the floor grid".

No ROS and no Gazebo: test_sim_scenes.py builds every backdrop.
"""

from dataclasses import dataclass
import math

import numpy as np

import sim_scenes as ss

# m. Scenery stays at least this far out along x or y: the enclosure's
# walls are at 0.381 since 2026-11-10 (arm_description's enclosure.yaml),
# 0.30 before, when this was 0.36; the same 6 cm past them.
OUTSIDE_M = 0.44
# m. Flat marks on the floor may come inside; nothing taller.
FLAT_M = 0.003
SCENERY_NAME = 'scenery'
GRID_NAME = 'grid'


@dataclass(frozen=True)
class Backdrop:
    name: str
    label: str
    sky: tuple | None         # (rgba, stars, seed), as a scene file's sky
    ground: tuple | None
    scenery: tuple            # Parts, in the world frame
    walls: bool               # the enclosure's walls shown


# --- pieces --------------------------------------------------------------------

def _jitter(rng, rgba, amount=0.06):
    r, g, b, a = rgba
    d = rng.uniform(-amount, amount)
    return (min(1, max(0, r + d)), min(1, max(0, g + d)), min(1, max(0, b + d)), a)


def _outside(x, y, margin=0.0):
    return max(abs(x), abs(y)) >= OUTSIDE_M + margin


def _places(rng, count, near, far, margin=0.0):
    """Points in a ring round the arm, all outside the walls."""
    out = []
    while len(out) < count:
        r = math.sqrt(rng.uniform(near ** 2, far ** 2))
        a = rng.uniform(0, 2 * math.pi)
        x, y = r * math.cos(a), r * math.sin(a)
        if _outside(x, y, margin):
            out.append((x, y))
    return out


def _sphere(x, y, z, radius, rgba, glow=False):
    return ss.Part('sphere', (2 * radius,) * 3, (x, y, z), rgba=tuple(rgba), glow=glow)


def _box(x, y, z, size, rgba, yaw=0.0, glow=False, rpy=None):
    return ss.Part('box', tuple(size), (x, y, z), rpy=rpy or (0.0, 0.0, yaw),
                   rgba=tuple(rgba), glow=glow)


def _cylinder(x, y, z, radius, length, rgba, rpy=(0.0, 0.0, 0.0), glow=False):
    return ss.Part('cylinder', (2 * radius, 2 * radius, length), (x, y, z), rpy=rpy,
                   rgba=tuple(rgba), glow=glow)


def _rock(rng, x, y, size, rgba):
    """Two or three lumps, sunk a little into the ground."""
    parts = []
    for _ in range(int(rng.integers(2, 4))):
        r = size * rng.uniform(0.5, 1.0)
        parts.append(_sphere(x + rng.uniform(-0.6, 0.6) * size,
                             y + rng.uniform(-0.6, 0.6) * size,
                             r * rng.uniform(0.1, 0.5), r, _jitter(rng, rgba)))
    return parts


def _dome(x, y, radius, rgba, sink=0.65):
    """A hill: a big sphere mostly underground."""
    return _sphere(x, y, -sink * radius, radius, rgba)


def _crater(x, y, radius, rim, floor):
    """A dark floor in a ring of rim lumps."""
    parts = [_cylinder(x, y, ss.GROUND_TOP + 0.0006, radius, 0.0012, floor)]
    n = min(28, max(10, int(2 * math.pi * radius / 0.05)))
    w = max(0.008, radius * 0.16)
    for i in range(n):
        a = 2 * math.pi * i / n
        parts.append(_sphere(x + radius * math.cos(a), y + radius * math.sin(a),
                             -0.35 * w, w, rim))
    return parts


def _tree(rng, x, y, height):
    trunk = (0.36, 0.24, 0.14, 1.0)
    green = (0.18, 0.45, 0.2, 1.0)
    parts = [_cylinder(x, y, height * 0.3, height * 0.07, height * 0.6, trunk)]
    for i in range(3):
        r = height * rng.uniform(0.22, 0.32)
        parts.append(_sphere(x + rng.uniform(-0.08, 0.08) * height,
                             y + rng.uniform(-0.08, 0.08) * height,
                             height * (0.62 + 0.14 * i), r, _jitter(rng, green, 0.05)))
    return parts


def _station(x, y, z):
    """A small space station far off: a hub, a ring of modules, panels."""
    white, blue = (0.85, 0.86, 0.9, 1), (0.2, 0.35, 0.8, 1)
    parts = [_cylinder(x, y, z, 0.07, 0.4, white, rpy=(0, math.pi / 2, 0)),
             _sphere(x, y, z, 0.1, white)]
    for side in (-1, 1):
        parts.append(_box(x, y + side * 0.32, z, (0.16, 0.45, 0.01), blue, glow=True))
        parts.append(_cylinder(x, y + side * 0.12, z, 0.012, 0.24, white,
                               rpy=(math.pi / 2, 0, 0)))
    return parts


# --- the backdrops -------------------------------------------------------------------

def _space():
    rng = np.random.default_rng(11)
    parts = []
    # A ringed planet, glowing, far over the back left.
    px, py, pz = -2.9, 2.2, 1.5
    parts.append(_sphere(px, py, pz, 0.45, (0.85, 0.55, 0.3, 1), glow=True))
    parts.append(_cylinder(px, py, pz, 0.8, 0.008, (0.9, 0.78, 0.55, 1),
                           rpy=(0.35, 0.2, 0), glow=True))
    parts.append(_sphere(2.2, -2.6, 1.9, 0.12, (0.75, 0.75, 0.8, 1), glow=True))
    parts += _station(2.4, 2.6, 1.1)
    del rng
    return Backdrop('space', 'space', ((0.0, 0.0, 0.01, 1.0), 120, 4),
                    ((0.0, 0.0, 0.015, 1.0), 220, 3), tuple(parts), walls=False)


def _moon():
    rng = np.random.default_rng(12)
    grey = (0.42, 0.42, 0.43, 1.0)
    parts = []
    for x, y in _places(rng, 9, 0.6, 2.2, margin=0.25):
        parts += _crater(x, y, rng.uniform(0.08, 0.3), (0.55, 0.55, 0.56, 1),
                         (0.3, 0.3, 0.31, 1))
    for x, y in _places(rng, 30, 0.45, 2.4):
        parts += _rock(rng, x, y, rng.uniform(0.01, 0.04), (0.5, 0.5, 0.5, 1))
    for x, y in _places(rng, 5, 2.4, 3.2):
        parts.append(_dome(x, y, rng.uniform(0.5, 0.9), _jitter(rng, grey)))
    # The Earth, low in the black sky.
    ex, ey, ez = -2.8, 2.3, 1.4
    parts.append(_sphere(ex, ey, ez, 0.24, (0.15, 0.35, 0.85, 1), glow=True))
    for dx, dy, dz, r, c in ((0.12, -0.12, 0.1, 0.1, (0.2, 0.6, 0.25, 1)),
                             (0.05, -0.18, -0.08, 0.09, (0.95, 0.95, 0.97, 1)),
                             (0.15, -0.05, -0.05, 0.08, (0.2, 0.6, 0.25, 1))):
        parts.append(_sphere(ex + dx, ey + dy, ez + dz, r, c, glow=True))
    return Backdrop('moon', 'the Moon', ((0.0, 0.0, 0.01, 1.0), 160, 5),
                    (grey, 0, 1), tuple(parts), walls=False)


def _mars():
    rng = np.random.default_rng(13)
    red = (0.62, 0.3, 0.16, 1.0)
    parts = []
    for x, y in _places(rng, 7, 1.4, 2.6):
        parts.append(_dome(x, y, rng.uniform(0.5, 1.0), _jitter(rng, (0.7, 0.36, 0.2, 1))))
    for x, y in _places(rng, 3, 0.7, 1.8, margin=0.2):
        parts += _crater(x, y, rng.uniform(0.1, 0.22), (0.6, 0.3, 0.17, 1),
                         (0.45, 0.21, 0.12, 1))
    for x, y in _places(rng, 50, 0.42, 2.4):
        parts += _rock(rng, x, y, rng.uniform(0.01, 0.05), red)
    return Backdrop('mars', 'Mars', ((0.86, 0.64, 0.45, 1.0), 0, 1),
                    ((0.66, 0.33, 0.17, 1.0), 0, 1), tuple(parts), walls=False)


def _earth():
    rng = np.random.default_rng(14)
    parts = []
    for x, y in _places(rng, 6, 1.8, 2.8):
        parts.append(_dome(x, y, rng.uniform(0.5, 0.9), _jitter(rng, (0.3, 0.48, 0.24, 1))))
    for x, y in _places(rng, 18, 0.55, 2.3, margin=0.1):
        parts += _tree(rng, x, y, rng.uniform(0.18, 0.4))
    for x, y in _places(rng, 25, 0.42, 2.2):
        parts += _rock(rng, x, y, rng.uniform(0.01, 0.04), (0.55, 0.55, 0.53, 1))
    return Backdrop('earth', 'Earth', ((0.55, 0.76, 0.97, 1.0), 0, 1),
                    ((0.36, 0.5, 0.27, 1.0), 0, 1), tuple(parts), walls=False)


def _bay():
    """Inside a spaceship's loading bay: a room round the enclosure."""
    rng = np.random.default_rng(15)
    half, height, thick = 0.95, 0.75, 0.03
    panel, seam = (0.78, 0.8, 0.83, 1), (0.45, 0.47, 0.5, 1)
    yellow, black = (0.95, 0.75, 0.1, 1), (0.1, 0.1, 0.1, 1)
    parts = []
    # The floor's plates, flat, every 0.3 m.
    for i in range(-3, 4):
        v = 0.3 * i
        parts.append(_box(v, 0, ss.GROUND_TOP + 0.0004, (0.006, 2 * half, 0.0008), seam))
        parts.append(_box(0, v, ss.GROUND_TOP + 0.0004, (2 * half, 0.006, 0.0008), seam))
    # A yellow and black line round the work area.
    for i in range(16):
        c = yellow if i % 2 == 0 else black
        t = -0.36 + 0.72 * (i + 0.5) / 16
        for x, y, along_x in ((t, 0.37, True), (t, -0.37, True), (0.37, t, False),
                              (-0.37, t, False)):
            size = (0.045, 0.02, 0.0008) if along_x else (0.02, 0.045, 0.0008)
            parts.append(_box(x, y, ss.GROUND_TOP + 0.0008, size, c))
    # Walls, with seams; a ceiling with light strips.
    for x, y, size in ((half, 0, (thick, 2 * half, height)), (-half, 0, (thick, 2 * half, height)),
                       (0, half, (2 * half, thick, height)), (0, -half, (2 * half, thick, height))):
        parts.append(_box(x, y, height / 2, size, panel))
    for i in range(-2, 3):
        v = 0.38 * i
        for x, y, size in ((half - 0.02, v, (0.005, 0.01, height)),
                           (-half + 0.02, v, (0.005, 0.01, height)),
                           (v, half - 0.02, (0.01, 0.005, height)),
                           (v, -half + 0.02, (0.01, 0.005, height))):
            parts.append(_box(x, y, height / 2, size, seam))
    parts.append(_box(0, 0, height, (2 * half, 2 * half, thick), (0.6, 0.62, 0.66, 1)))
    for i in range(-2, 3):
        parts.append(_box(0.4 * i, 0, height - 0.02, (0.06, 1.2, 0.01), (1, 1, 0.95, 1),
                          glow=True))
    # The bay door, on the far wall, striped at its foot.
    parts.append(_box(-half + 0.03, 0, 0.3, (0.02, 0.8, 0.6), (0.35, 0.37, 0.4, 1)))
    for i in range(8):
        parts.append(_box(-half + 0.045, -0.35 + 0.1 * i, 0.04, (0.005, 0.05, 0.06),
                          yellow if i % 2 == 0 else black, yaw=0.0))
    # Crates and barrels by the walls, pipes along them, consoles that glow.
    crate = (0.62, 0.42, 0.22, 1)
    for x, y in ((0.75, 0.75), (0.75, 0.6), (0.6, 0.78), (-0.75, -0.72), (-0.6, -0.78)):
        s = rng.uniform(0.1, 0.14)
        parts.append(_box(x, y, s / 2, (s, s, s), _jitter(rng, crate), yaw=rng.uniform(0, 0.4)))
    parts.append(_box(0.75, 0.75, 0.18, (0.1, 0.1, 0.1), _jitter(rng, crate), yaw=0.2))
    for x, y in ((0.78, -0.7), (0.7, -0.8), (-0.8, 0.7)):
        parts.append(_cylinder(x, y, 0.07, 0.045, 0.14, (0.25, 0.45, 0.7, 1)))
    for z in (0.5, 0.56):
        parts.append(_cylinder(half - 0.06, 0, z, 0.012, 1.7, (0.55, 0.57, 0.6, 1),
                               rpy=(math.pi / 2, 0, 0)))
    for x in (-0.3, 0.3):
        parts.append(_box(x, half - 0.08, 0.15, (0.22, 0.1, 0.3), (0.3, 0.32, 0.36, 1)))
        parts.append(_box(x, half - 0.135, 0.24, (0.16, 0.005, 0.08), (0.2, 0.7, 1, 1),
                          glow=True))
    return Backdrop('bay', 'a spaceship bay', None, ((0.5, 0.52, 0.55, 1.0), 0, 1),
                    tuple(parts), walls=True)


def _plain():
    return Backdrop('plain', 'plain', None, None, (), walls=True)


# The order the "set the background" menu offers them.
MAKERS = {'plain': _plain, 'space': _space, 'moon': _moon, 'mars': _mars,
          'earth': _earth, 'bay': _bay}


def backdrop(name: str) -> Backdrop:
    return MAKERS[name]()


# Seven-segment digits, for the grid's numbers: which segments each lights.
# a top, b top right, c bottom right, d bottom, e bottom left, f top left,
# g middle.
SEGMENTS = {'0': 'abcdef', '1': 'bc', '2': 'abged', '3': 'abgcd', '4': 'fgbc',
            '5': 'afgcd', '6': 'afgedc', '7': 'abc', '8': 'abcdefg', '9': 'abcdfg',
            '-': 'g'}
DIGIT_H = 0.026         # m, a digit's height on the floor
DIGIT_W = 0.014
DIGIT_T = 0.004         # a segment's width: 2.5 mm was too faint to read (2026-10-29)
DIGIT_GAP = 0.005       # between two characters
# m. Where the numbers stand: just outside the grid's edge, inside OUTSIDE_M.
LABEL_AT = 0.33


def _text(text, x, y, z, up, rgba):
    """Flat seven-segment characters centred on (x, y), read with `up` (a
    unit vector on the floor) pointing up the characters."""
    ux, uy = up
    rx, ry = uy, -ux                    # to the reader's right
    yaw = math.atan2(ry, rx)
    width = len(text) * DIGIT_W + (len(text) - 1) * DIGIT_GAP
    w, h, s = DIGIT_W, DIGIT_H, DIGIT_T
    where = {'a': (0, h / 2, True), 'd': (0, -h / 2, True), 'g': (0, 0, True),
             'f': (-w / 2, h / 4, False), 'b': (w / 2, h / 4, False),
             'e': (-w / 2, -h / 4, False), 'c': (w / 2, -h / 4, False)}
    parts = []
    for n, ch in enumerate(text):
        cu = -width / 2 + w / 2 + n * (w + DIGIT_GAP)
        for seg in SEGMENTS[ch]:
            su, sv, flat = where[seg]
            u, v = cu + su, sv
            size = (w, s, 0.0008) if flat else (s, h / 2, 0.0008)
            parts.append(_box(x + u * rx + v * ux, y + u * ry + v * uy, z,
                              size, rgba, yaw=yaw, glow=True))
    return parts


def grid() -> tuple:
    """The floor grid and axes, flat over the work area, glowing.

    A line at every square (ss.GRID_SQUARE_M, 5 cm), all alike so they can
    be counted; x (forward) red and y (left) green through the base; the
    squares numbered along all four edges, -6 to 6, each row upright to
    someone outside its edge, so every corner camera reads two; and a small
    x/y/z marker in the back right corner. The colours are RViz's and the
    stage's. Block code's moves and places count these squares (D-050).
    """
    line = (0.8, 0.85, 0.95, 1)
    square = ss.GRID_SQUARE_M
    n = int(round(0.3 / square))
    edge = n * square
    z = ss.GROUND_TOP + 0.0012
    parts = []
    for i in range(-n, n + 1):
        v = square * i
        parts.append(_box(v, 0, z, (0.002, 2 * edge, 0.0008), line, glow=True))
        parts.append(_box(0, v, z, (2 * edge, 0.002, 0.0008), line, glow=True))
    red, green, blue = (1, 0.3, 0.4, 1), (0.25, 0.85, 0.4, 1), (0.3, 0.6, 1, 1)
    parts.append(_box(0, 0, z + 0.0005, (2 * edge, 0.005, 0.001), red, glow=True))
    parts.append(_box(0, 0, z + 0.0005, (0.005, 2 * edge, 0.001), green, glow=True))
    # The numbers: x along the two edges the x lines end on, y along the
    # others. Deeper than the axes, as glowing pale strokes washed out on the
    # twin's light grey floor.
    number_x, number_y = (0.85, 0.1, 0.15, 1), (0.05, 0.55, 0.2, 1)
    for i in range(-n, n + 1):
        label, v = str(i), square * i
        for side in (1, -1):
            parts += _text(label, v, side * LABEL_AT, z, (0.0, -side), number_x)
            parts += _text(label, side * LABEL_AT, v, z, (-side, 0.0), number_y)
    cx, cy = -0.26, -0.26
    parts.append(_box(cx + 0.03, cy, 0.004, (0.06, 0.006, 0.006), red, glow=True))
    parts.append(_box(cx, cy + 0.03, 0.004, (0.006, 0.06, 0.006), green, glow=True))
    parts.append(_box(cx, cy, 0.03, (0.006, 0.006, 0.06), blue, glow=True))
    return tuple(parts)
