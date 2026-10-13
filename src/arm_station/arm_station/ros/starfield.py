"""The ARM VIEW's starfield: the arm floating in space. User request 2026-10-13.

station_arm.rviz draws it on a black background in place of the grid; the
developers' view_arm.rviz keeps its grid and never subscribes. The GUI's bridge
publishes it, once and latched, because it belongs to the station's view and
to nothing else: no node to start, and it is gone when the GUI is.

The stars sit on a shell around the arm, all the way round, not only below
it. The default view looks down at 45 degrees and so only ever sees the lower
half, but a floor-only field seen from the side ends in a hard horizon line,
which reads as a carpet rather than as space. A shell a few metres out also
gives a little parallax as the view orbits, which is what sells the depth.

Seeded, so it is the same sky on every start and in every test.
"""

import math
import random

from geometry_msgs.msg import Point
from std_msgs.msg import ColorRGBA
from visualization_msgs.msg import Marker, MarkerArray

STARFIELD_TOPIC = '/station/starfield'
FRAME = 'base_link'
SEED = 20261013

# Metres from base_link. Far enough that the enclosure (half a metre or so)
# and the orbit camera (under a metre out) are both well inside.
SHELL_MIN = 4.0
SHELL_MAX = 6.0

# (name, how many, POINTS width in metres, grey range). A POINTS marker has one
# size for all its points, so the size classes are separate markers. At 5 m
# on a ~900 px tall view, 0.01 m is about 2 px.
CLASSES = (
    ('faint', 2600, 0.011, (0.40, 0.70)),
    ('star', 700, 0.016, (0.65, 0.95)),
    ('bright', 90, 0.026, (0.95, 1.00)),
)

# A faint band of extra stars across the sky, the way the Milky Way is: its
# pole, and how far either side of the band its stars spread (radians). The
# pole is square to the default view's line of sight, so the band crosses
# behind the arm diagonally.
BAND_STARS = 1800
BAND_POLE = (0.146, -0.854, 0.5)
BAND_SPREAD = 0.12

# Real stars are not all the same white. A few lean blue, a few warm.
TINTS = ((1.0, 1.0, 1.0),) * 6 + ((0.80, 0.87, 1.0), (1.0, 0.92, 0.78))


def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v)


def _random_direction(rng):
    # Normal components then normalised: uniform over the sphere, with no
    # crowding at the poles the way a random latitude and longitude gives.
    while True:
        v = (rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1))
        if sum(c * c for c in v) > 1e-9:
            return _unit(v)


def _band_direction(rng, pole):
    # A random direction in the band's plane, tipped towards its pole by a
    # small normal amount.
    while True:
        d = _random_direction(rng)
        along = sum(a * b for a, b in zip(d, pole))
        flat = tuple(a - along * b for a, b in zip(d, pole))
        if sum(c * c for c in flat) > 1e-6:
            break
    flat = _unit(flat)
    tilt = rng.gauss(0, BAND_SPREAD)
    return _unit(tuple(math.cos(tilt) * f + math.sin(tilt) * p
                       for f, p in zip(flat, pole)))


def _star(rng, direction, grey):
    r = rng.uniform(SHELL_MIN, SHELL_MAX)
    tint = rng.choice(TINTS)
    return (tuple(r * c for c in direction), tuple(grey * t for t in tint))


def stars(seed=SEED):
    """{class name: [(xyz, rgb), ...]}. Plain tuples, so it can be tested."""
    rng = random.Random(seed)
    sky = {}
    for name, count, _, (lo, hi) in CLASSES:
        sky[name] = [_star(rng, _random_direction(rng), rng.uniform(lo, hi))
                     for _ in range(count)]
    pole = _unit(BAND_POLE)
    lo, hi = CLASSES[0][3]
    sky['faint'] += [_star(rng, _band_direction(rng, pole), rng.uniform(lo, hi))
                     for _ in range(BAND_STARS)]
    return sky


def starfield_markers(seed=SEED):
    """The sky as one POINTS marker per size class."""
    sky = stars(seed)
    array = MarkerArray()
    for marker_id, (name, _, size, _) in enumerate(CLASSES):
        m = Marker()
        m.header.frame_id = FRAME
        m.ns = 'starfield'
        m.id = marker_id
        m.type = Marker.POINTS
        m.action = Marker.ADD
        m.pose.orientation.w = 1.0
        m.scale.x = m.scale.y = size
        m.color.a = 1.0
        for (x, y, z), (r, g, b) in sky[name]:
            m.points.append(Point(x=x, y=y, z=z))
            m.colors.append(ColorRGBA(r=r, g=g, b=b, a=1.0))
        array.markers.append(m)
    return array
