"""The radar and the sound finder, drawn (D-064). No ROS: pictures from numbers.

The user's aside to D-062, 2026-11-06: "every object seen by the camera
becomes added to a radar like screen where blips represent each seen
object. maybe the scanned ones are labeled with their actual label while
the unscanned ones are labeled unknown", at their last-seen places; and "if
you are facing directly a noisy object, the sound spike will be in the
middle of this view and as you rotate this view scrolls to follow the
sound. as you get closer, the intensity of the spike grows".

Both are drawn from what the sound node hears (`Heard`, its
/station/sound/heard), so they show what the speakers play, and turn with
the arm the way the sounds pan: **the way the arm faces is up on the radar
and the middle of the finder**. Facing is the tool point's bearing from
the arm's base (sound/object_sounds.heading).

**THE RADAR**: the arm's base in the middle, the enclosure's walls and
rings every 10 cm, the tool point as a cross, and a blip for every object
seen since the mission began: green with its name once scanned, amber
"Unknown" before, with rings round it while its sound plays, wider the
louder. A sweep goes round, for the look of a radar only: nothing is
measured by it. A blip no camera has seen for a second is grey, "(last
seen)" after its label, where it was last seen (in_view, 2026-11-10).
Distances are from the arm's BASE, where a scan's card
says how far the tag is from the camera's lens. A thing farther out than
the radar reaches is drawn hollow at its edge, in its direction, with its
real distance by its name.

**THE SOUND FINDER**: a strip of every direction round the arm, straight
ahead in the middle, its left to the left and behind at both ends. Each
sound playing is a spike at its object's direction, taller the louder
(in decibels, with the levels of 2026-11-10: faint is three fifths of the way
up, near nearly all the way, a card all the way), wide while muffled and narrow once clear, over a line that
hisses with the static.

Pixels are RGB (the camera contract's rgb8). Colours from the station's
theme where it has one (bg_deep, as slice_view's).
"""

from dataclasses import dataclass
import math

import cv2
import numpy as np

WIDTH, HEIGHT = 480, 360

BACKGROUND = (5, 7, 15)          # theme bg_deep, as arm_lidar's slice_view
RING = (40, 54, 76)
RING_TEXT = (110, 128, 156)
WALL = (70, 92, 124)
SWEEP = (60, 200, 120)
TOOL = (90, 210, 255)
BASE = (200, 210, 230)
SCANNED = (96, 240, 140)
UNKNOWN = (255, 190, 70)
CARD = (255, 240, 170)
# Not in view now: at its last-seen place, greyed, labelled so (2026-11-10).
GONE = (128, 136, 152)
LAST_SEEN_TEXT = '(last seen)'
TEXT = (210, 220, 236)
DIM_TEXT = (120, 134, 160)
FONT = cv2.FONT_HERSHEY_SIMPLEX

# The enclosure's walls, base_link (x, y) min and max, m: enclosure.yaml's
# interior, which the node reads and passes in (radar/node.py). These are its
# numbers as of 2026-11-10, the real box as the operator remembers it, for a
# picture drawn without the file. It was +-0.30 until then.
WALLS = ((-0.381, -0.381), (0.381, 0.381))
# The radar reaches this far past the farthest wall.
PAST_WALL_M = 0.02
RING_STEP_M = 0.10
MARGIN = 14
SWEEP_S = 3.0                    # one turn of the sweep, s
BLIP_PX = 7
UNKNOWN_TEXT = 'Unknown'
NOTHING_TEXT = 'Nothing seen yet'
MUTED_TEXT = 'SOUNDS MUTED'
NO_FACING_TEXT = 'Move the arm out to point it'

# The finder: where its line sits, and how high a spike may reach.
FINDER_BASELINE = HEIGHT - 70
FINDER_TOP = 70
FINDER_MARGIN = 20
# A spike's half-width, degrees: muffled to clear.
SPIKE_WIDE_DEG = 30.0
SPIKE_NARROW_DEG = 7.0
# Decibels shown: this far under full is the line.
LOUDNESS_RANGE_DB = 40.0
STATIC_PX = 14.0                 # the line's hiss at the static's loudest


def reach(walls=WALLS) -> float:
    """How far from the base the radar shows, m: just past the farthest wall."""
    return max(abs(v) for corner in walls for v in corner) + PAST_WALL_M


RANGE_M = reach()


@dataclass(frozen=True)
class Seen:
    """One seen object, as draw.py needs it: Heard's fields and its name."""

    tag: int
    name: str
    position: tuple = None      # (x, y[, z]) base_link, None if never placed
    scanned: bool = False
    has_sound: bool = False
    volume: float = 0.0
    clarity: float = 0.0
    in_view: bool = True        # a camera sees it now (HeardObject.in_view)


def loudness(volume: float) -> float:
    """0 to 1, how tall: in decibels under a gain of 1, LOUDNESS_RANGE_DB to 0."""
    if volume <= 0.0:
        return 0.0
    return min(max((20.0 * math.log10(volume) + LOUDNESS_RANGE_DB) / LOUDNESS_RANGE_DB, 0.0), 1.0)


def label(thing: Seen) -> str:
    """Its name once scanned, 'Unknown' before."""
    return thing.name if thing.scanned else UNKNOWN_TEXT


def radar_label(thing: Seen) -> str:
    """label(), and '(last seen)' after it while no camera sees it."""
    return label(thing) if thing.in_view else f'{label(thing)} {LAST_SEEN_TEXT}'


def colour(thing: Seen, card=False):
    if card:
        return CARD
    if not thing.in_view:
        return GONE
    return SCANNED if thing.scanned else UNKNOWN


def relative(position, facing):
    """(ahead, left) metres of `position` from the arm's base, turned so `facing` is ahead."""
    x, y = position[0], position[1]
    c, s = math.cos(facing), math.sin(facing)
    return c * x + s * y, -s * x + c * y


def on_radar(position, range_m=RANGE_M):
    """((x, y) to draw it at, how far it really is or None): past the edge, pinned to it.

    Before 2026-11-10 a thing past the edge was drawn off the picture, and
    the operator's tag 0.65 m out simply was not there.
    """
    x, y = position[0], position[1]
    far = math.hypot(x, y)
    if far <= range_m:
        return (x, y), None
    return (x * range_m / far, y * range_m / far), far


def radar_pixel(position, facing, width=WIDTH, height=HEIGHT, range_m=RANGE_M):
    """Where `position` (base_link) lands on the radar: ahead up, the arm's left to the left."""
    scale = (min(width, height) / 2.0 - MARGIN) / range_m
    ahead, left = relative(position, facing)
    return width / 2.0 - left * scale, height / 2.0 - ahead * scale


def _text(img, words, xy, colour_, scale=0.45, thick=1, centre=False):
    (w, h), _ = cv2.getTextSize(words, FONT, scale, thick)
    x, y = xy
    if centre:
        x -= w / 2.0
    cv2.putText(img, words, (int(round(x)), int(round(y))), FONT, scale, colour_, thick, cv2.LINE_AA)


def _fresh(width, height):
    img = np.empty((height, width, 3), np.uint8)
    img[:] = BACKGROUND
    return img


def radar(things, facing, tool=None, now=0.0, card=None, muted=False,
          width=WIDTH, height=HEIGHT, walls=WALLS, range_m=None):
    """The radar picture, (height, width, 3) RGB.

    `things`: Seen. `facing`: rad, or None when not known (then base_link's
    +x is up). `tool`: the tcp (x, y[, z]) or None. `now`: seconds, for the
    sweep and the sound rings. `card`: the tag whose card is open. `walls`:
    as WALLS; the reach follows them unless `range_m` is given.
    """
    if range_m is None:
        range_m = reach(walls)
    img = _fresh(width, height)
    up = facing if facing is not None else 0.0
    cx, cy = width / 2.0, height / 2.0
    scale = (min(width, height) / 2.0 - MARGIN) / range_m
    k = 1
    while k * RING_STEP_M <= range_m + 1e-9:
        r = int(round(k * RING_STEP_M * scale))
        cv2.circle(img, (int(cx), int(cy)), r, RING, 1, cv2.LINE_AA)
        # Below the base, clear of AHEAD at the top.
        _text(img, f'{round(k * RING_STEP_M * 100):d} cm', (cx + 4, cy + r - 4), RING_TEXT, 0.35)
        k += 1
    (x0, y0), (x1, y1) = walls
    corners = [radar_pixel(p, up, width, height, range_m) for p in
               ((x1, y1), (x1, y0), (x0, y0), (x0, y1))]
    cv2.polylines(img, [np.array(corners, np.int32).reshape(-1, 1, 2)], True, WALL, 1, cv2.LINE_AA)
    # The sweep: a line and a fading wake behind it, turning clockwise.
    angle = 2.0 * math.pi * ((now / SWEEP_S) % 1.0)
    reach_px = range_m * scale
    for i in range(12):
        a = angle - i * 0.05
        fade = (12 - i) / 12.0
        end = (cx + reach_px * math.sin(a), cy - reach_px * math.cos(a))
        shade = tuple(int(BACKGROUND[j] + (SWEEP[j] - BACKGROUND[j]) * 0.5 * fade ** 2)
                      for j in range(3))
        cv2.line(img, (int(cx), int(cy)), (int(end[0]), int(end[1])), shade, 1, cv2.LINE_AA)
    # Ahead: a tick at the top of the outer ring.
    cv2.line(img, (int(cx), int(cy - reach_px - 2)), (int(cx), int(cy - reach_px + 8)), TEXT, 2)
    if facing is not None:
        _text(img, 'AHEAD', (cx + 6, cy - reach_px + 10), DIM_TEXT, 0.35)
    cv2.circle(img, (int(cx), int(cy)), 6, BASE, -1, cv2.LINE_AA)
    if tool is not None:
        u, v = radar_pixel(tool, up, width, height, range_m)
        cv2.drawMarker(img, (int(u), int(v)), TOOL, cv2.MARKER_CROSS, 14, 2, cv2.LINE_AA)
    unplaced = []
    for thing in things:
        if thing.position is None:
            unplaced.append(thing)
            continue
        at, far = on_radar(thing.position, range_m)
        u, v = radar_pixel(at, up, width, height, range_m)
        shade = colour(thing, card == thing.tag)
        if thing.volume > 0.0:
            # Rings going out from it while its sound plays: wider the louder.
            size = loudness(thing.volume)
            for phase in (0.0, 0.5):
                grow = ((now * 1.2 + phase) % 1.0)
                r = int(BLIP_PX + grow * (8 + 30 * size))
                cv2.circle(img, (int(u), int(v)), r, tuple(int(c * (1 - grow)) for c in shade),
                           1, cv2.LINE_AA)
        # Past the edge: hollow, at the edge, with how far out it really is.
        cv2.circle(img, (int(u), int(v)), BLIP_PX, shade, -1 if far is None else 2,
                   cv2.LINE_AA)
        words = radar_label(thing) if far is None else f'{radar_label(thing)} {far * 100:.0f} cm'
        above = v - BLIP_PX - 5
        _text(img, words, (u, above if above > 14 else v + BLIP_PX + 14), shade, 0.42,
              centre=True)
    _text(img, 'RADAR', (10, 20), TEXT, 0.55, 2)
    scanned = sum(1 for t in things if t.scanned)
    _text(img, f'{len(things)} seen, {scanned} scanned', (width - 150, 20), DIM_TEXT, 0.42)
    if not things:
        _text(img, NOTHING_TEXT, (cx, height - 14), DIM_TEXT, 0.5, centre=True)
    elif unplaced:
        names = ', '.join(label(t) for t in unplaced)
        _text(img, f'Seen, place not known: {names}', (10, height - 12), DIM_TEXT, 0.4)
    if muted:
        _text(img, MUTED_TEXT, (width - 130, 40), UNKNOWN, 0.42)
    return img


def finder_u(bearing, width=WIDTH):
    """Where a direction (rad from ahead, + to the left) lands across the finder."""
    half = width / 2.0 - FINDER_MARGIN
    return width / 2.0 - (bearing / math.pi) * half


def finder_curve(things, facing, width=WIDTH):
    """The finder's line, 0 to 1 high at each pixel across, and each spike's (u, peak, thing).

    Only objects with a sound playing make a spike, at their direction from
    the arm, as wide as their muffling.
    """
    us = np.arange(width, dtype=float)
    half = width / 2.0 - FINDER_MARGIN
    # Each column's direction: + to the left, wrapping at the ends.
    directions = -(us - width / 2.0) / half * math.pi
    curve = np.zeros(width)
    peaks = []
    if facing is None:
        return curve, peaks
    from arm_station.sound import object_sounds
    for thing in things:
        if thing.volume <= 0.0 or thing.position is None:
            continue
        bearing = object_sounds.relative_bearing(thing.position, facing)
        height = loudness(thing.volume)
        sigma = math.radians(SPIKE_WIDE_DEG + (SPIKE_NARROW_DEG - SPIKE_WIDE_DEG) * thing.clarity)
        off = np.arctan2(np.sin(directions - bearing), np.cos(directions - bearing))
        curve = np.maximum(curve, height * np.exp(-0.5 * (off / sigma) ** 2))
        peaks.append((finder_u(bearing, width), height, thing))
    return curve, peaks


def finder(things, facing, static=0.0, now=0.0, card=None, muted=False,
           width=WIDTH, height=HEIGHT):
    """The sound finder's picture, (height, width, 3) RGB. Arguments as radar's."""
    img = _fresh(width, height)
    base, top = FINDER_BASELINE, FINDER_TOP
    for degrees, words in ((180, 'BEHIND'), (90, 'LEFT'), (0, 'AHEAD'), (-90, 'RIGHT'),
                           (-180, 'BEHIND')):
        u = finder_u(math.radians(degrees), width)
        cv2.line(img, (int(u), top - 10), (int(u), base), RING, 1)
        _text(img, words, (u, base + 22), DIM_TEXT if degrees else TEXT, 0.42, centre=True)
    for degrees in (135, 45, -45, -135):
        u = finder_u(math.radians(degrees), width)
        cv2.line(img, (int(u), base - 6), (int(u), base + 4), RING, 1)
    curve, peaks = finder_curve(things, facing, width)
    rng = np.random.default_rng(int(now * 30) & 0xFFFF)
    from arm_station.sound import object_sounds
    hiss = rng.uniform(-1.0, 1.0, width) * STATIC_PX * min(
        static / object_sounds.STATIC_VOLUME, 1.0) if static > 0.0 else np.zeros(width)
    ys = base - curve * (base - top) + hiss * (1.0 - curve)
    points = np.stack([np.arange(width), ys], axis=1).astype(np.int32)
    fill = np.vstack([points, [[width - 1, base], [0, base]]]).astype(np.int32)
    loudest = max(peaks, key=lambda p: p[1])[2] if peaks else None
    shade = colour(loudest, card == loudest.tag) if loudest is not None else RING_TEXT
    cv2.fillPoly(img, [fill.reshape(-1, 1, 2)], tuple(int(c * 0.35) for c in shade))
    cv2.polylines(img, [points.reshape(-1, 1, 2)], False, shade, 2, cv2.LINE_AA)
    for u, peak, thing in peaks:
        y = base - peak * (base - top)
        _text(img, label(thing) if thing.scanned else '?', (u, y - 8),
              colour(thing, card == thing.tag), 0.45, centre=True)
    _text(img, 'SOUND FINDER', (10, 20), TEXT, 0.55, 2)
    if muted:
        _text(img, MUTED_TEXT, (width / 2.0, height / 2.0), UNKNOWN, 0.6, 2, centre=True)
    elif facing is None:
        _text(img, NO_FACING_TEXT, (width / 2.0, height / 2.0), DIM_TEXT, 0.5, centre=True)
    elif not peaks:
        _text(img, 'Listening...', (width / 2.0, top + 20), DIM_TEXT, 0.5, centre=True)
    return img
