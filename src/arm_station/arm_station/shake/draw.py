"""The arm's shake, drawn (D-065). No ROS: a picture from numbers.

The user, 2026-11-06: a teammate's vibration sensor on the arm, "so we can
generate a cool view that shows the vibration as it moves (cause you know
theres jitter on our arm lol)". The sensor is a Phidgets 1104 on the
flashlight's ESP32 (docs/flashlight.md s11), which sums its readings into
10 ms windows: each window's lowest, highest and mean, in mV at the pin.

**THE TRACE**: the last TRACE_S seconds, now at the right, like a
seismograph: each column a line from the highest reading to the lowest
among its windows, around the sensor's resting level (the middle). Taller
is a harder shake. Coloured by what the meter read then: green while
steady, amber shaking, red a big shake.

**THE METER**: on the right, how hard it is shaking now: the highest
reading less the lowest over the last NOW_S, the SWING. With a white mark
at the biggest swing in the trace, and one word at the top: STEADY,
SHAKING or BIG SHAKE.

**Why the swing over 0.3 s, not each window's own spread.** The arm's
commands go at 25 Hz (mycobot_bridge's default write rate), so a jitter
at that pace takes 40 ms a wobble, and a 10 ms window holds a quarter of
one: its spread misses most of it, and a slower sway moves the windows'
level with hardly any spread at all. Over 0.3 s, anything faster than
about three wobbles a second shows whole.

The sensor's reading says THAT it shakes, not how far the arm moves: it is
a piezo with no units (the 1104's own guide). And its resting level is not
zero, so the middle is worked out from the recent means.

Pixels are RGB (the camera contract's rgb8), colours from radar/draw.py.
"""

import cv2
import numpy as np

from arm_station.radar.draw import (BACKGROUND, DIM_TEXT, FONT, RING, SCANNED, TEXT,
                                    UNKNOWN)

WIDTH, HEIGHT = 480, 360
WINDOW_S = 0.01                  # the board's window (firmware/flashlight)
TRACE_S = 10.0                   # how much the trace shows
NOW_S = 0.3                      # the meter's look back
CENTRE_S = 2.0                   # the resting level: the means' median over this

# How a swing reads. STEADY_MV is above every swing of the sensor left
# alone on the bench, 2026-11-07: at most 130 mV, median 104, in 209 spans
# of 0.3 s (63 s; docs/flashlight.md s11). BIG_MV and TRACE_HALF_MV are
# ESTIMATED, to be set once the sensor is on the arm: taps on the bench
# reached the reading's whole range.
STEADY_MV = 150.0
BIG_MV = 600.0
TRACE_HALF_MV = 600.0            # half the trace's height
METER_FULL_MV = 2 * TRACE_HALF_MV

# Under this, the sensor is not there: it rested at 1590 mV on the bench,
# and with it unplugged the 15k pulls the pin to GND (not tried).
NO_SENSOR_MV = 500.0

BIG = (255, 92, 80)
STEADY_TEXT, SHAKING_TEXT, BIG_TEXT = 'STEADY', 'SHAKING', 'BIG SHAKE'
TITLE_TEXT = 'ARM SHAKE'
NO_SENSOR_TEXT = 'No sensor plugged in'
WAITING_TEXT = 'Waiting for the sensor'

MARGIN = 14
TOP = 48
BOTTOM_GAP = 30
METER_W = 26
METER_GAP = 18


def words(swing: float):
    """Return the word for a swing in mV, and its colour."""
    if swing < STEADY_MV:
        return STEADY_TEXT, SCANNED
    if swing < BIG_MV:
        return SHAKING_TEXT, UNKNOWN
    return BIG_TEXT, BIG


def colour(swing: float):
    """Return the colour for a swing in mV."""
    return words(swing)[1]


def _last(values, seconds, window_s):
    n = max(1, int(round(seconds / window_s)))
    return np.asarray(values[-n:], dtype=float)


def swings(low, high, window_s=WINDOW_S) -> np.ndarray:
    """
    Return the swing at each window: the highest less the lowest over NOW_S to it.

    The first windows, with less than NOW_S before them, take what there is.
    """
    low = np.asarray(low, dtype=float)
    high = np.asarray(high, dtype=float)
    if len(low) == 0:
        return np.zeros(0)
    span = max(1, int(round(NOW_S / window_s)))
    pad_hi = np.concatenate([np.full(span - 1, -np.inf), high])
    pad_lo = np.concatenate([np.full(span - 1, np.inf), low])
    top = np.lib.stride_tricks.sliding_window_view(pad_hi, span).max(axis=1)
    bottom = np.lib.stride_tricks.sliding_window_view(pad_lo, span).min(axis=1)
    return top - bottom


def shake_now(low, high, window_s=WINDOW_S) -> float:
    """Return the swing now, mV; 0 with nothing."""
    if len(low) == 0:
        return 0.0
    return float(np.max(_last(high, NOW_S, window_s)) - np.min(_last(low, NOW_S, window_s)))


def centre(mean, window_s=WINDOW_S) -> float:
    """Return the sensor's resting level: the median of the last CENTRE_S of means."""
    return float(np.median(_last(mean, CENTRE_S, window_s)))


def sensor_missing(mean, window_s=WINDOW_S) -> bool:
    """Return whether the resting level is too near ground for a sensor."""
    return len(mean) > 0 and centre(mean, window_s) < NO_SENSOR_MV


def columns(low, high, width, window_s=WINDOW_S, trace_s=TRACE_S):
    """
    Return each pixel column's lowest and highest reading, and biggest swing.

    Return (lo, hi, swing), each `width` long, newest at the right; NaN
    where no window falls. The windows are oldest first, and the newest
    sits in the last column.
    """
    lo = np.full(width, np.nan)
    hi = np.full(width, np.nan)
    swing = np.full(width, np.nan)
    count = len(low)
    if count == 0:
        return lo, hi, swing
    per_column = (trace_s / window_s) / width
    age = np.arange(count - 1, -1, -1)                 # windows back from the newest
    col = width - 1 - np.floor(age / per_column).astype(int)
    keep = col >= 0
    col = col[keep]
    low_ = np.asarray(low, dtype=float)[keep]
    high_ = np.asarray(high, dtype=float)[keep]
    swing_ = swings(low, high, window_s)[keep]
    lo_fill = np.full(width, np.inf)
    hi_fill = np.full(width, -np.inf)
    swing_fill = np.full(width, -np.inf)
    np.minimum.at(lo_fill, col, low_)
    np.maximum.at(hi_fill, col, high_)
    np.maximum.at(swing_fill, col, swing_)
    seen = np.isfinite(lo_fill)
    lo[seen], hi[seen], swing[seen] = lo_fill[seen], hi_fill[seen], swing_fill[seen]
    return lo, hi, swing


def _text(img, text, xy, colour_, scale=0.45, thick=1, right=False, centre_=False):
    (w, _h), _ = cv2.getTextSize(text, FONT, scale, thick)
    x, y = xy
    if right:
        x -= w
    elif centre_:
        x -= w / 2.0
    cv2.putText(img, text, (int(round(x)), int(round(y))), FONT, scale, colour_, thick,
                cv2.LINE_AA)


def picture(low, high, mean, window_s=WINDOW_S, width=WIDTH, height=HEIGHT):
    """Draw the trace, the meter and the word, from the windows (oldest first)."""
    img = np.empty((height, width, 3), np.uint8)
    img[:] = BACKGROUND
    meter_x0 = width - MARGIN - METER_W
    x0, x1 = MARGIN, meter_x0 - METER_GAP
    y0, y1 = TOP, height - BOTTOM_GAP
    mid = (y0 + y1) / 2.0
    half = (y1 - y0) / 2.0

    _text(img, TITLE_TEXT, (MARGIN, 30), TEXT, scale=0.62, thick=2)
    missing = sensor_missing(mean, window_s)
    now = shake_now(low, high, window_s)
    if len(low) and not missing:
        word, shade = words(now)
        _text(img, word, (width - MARGIN, 30), shade, scale=0.62, thick=2, right=True)

    # One line a second back, and the resting level.
    for k in range(int(TRACE_S) + 1):
        x = x1 - k * (x1 - x0) / TRACE_S
        cv2.line(img, (int(round(x)), y0), (int(round(x)), y1), RING, 1)
    cv2.line(img, (x0, int(mid)), (x1, int(mid)), RING, 1)
    _text(img, f'{int(TRACE_S)} s ago', (x0, height - 10), DIM_TEXT, scale=0.4)
    _text(img, 'now', (x1, height - 10), DIM_TEXT, scale=0.4, right=True)

    # The meter's frame, and marks where the words change.
    cv2.rectangle(img, (meter_x0, y0), (meter_x0 + METER_W, y1), RING, 1)
    for mark in (STEADY_MV, BIG_MV):
        y = y1 - min(1.0, mark / METER_FULL_MV) * (y1 - y0)
        cv2.line(img, (meter_x0 - 5, int(y)), (meter_x0, int(y)), DIM_TEXT, 1)

    if len(low) == 0:
        _text(img, WAITING_TEXT, ((x0 + x1) / 2.0, mid - 12), DIM_TEXT, scale=0.55,
              centre_=True)
        return img
    if missing:
        _text(img, NO_SENSOR_TEXT, ((x0 + x1) / 2.0, mid - 12), UNKNOWN, scale=0.55,
              centre_=True)
        return img

    rest = centre(mean, window_s)
    lo, hi, swing = columns(low, high, x1 - x0, window_s)
    for i in np.flatnonzero(np.isfinite(lo)):
        top = mid - np.clip((hi[i] - rest) / TRACE_HALF_MV, -1.0, 1.0) * half
        bottom = mid - np.clip((lo[i] - rest) / TRACE_HALF_MV, -1.0, 1.0) * half
        x = x0 + int(i)
        cv2.line(img, (x, int(round(top))), (x, int(round(bottom))), colour(swing[i]), 1)

    fill = min(1.0, now / METER_FULL_MV)
    if fill > 0:
        cv2.rectangle(img, (meter_x0 + 2, int(round(y1 - fill * (y1 - y0)))),
                      (meter_x0 + METER_W - 2, y1 - 1), colour(now), -1)
    biggest = float(np.nanmax(swing))
    y = y1 - min(1.0, biggest / METER_FULL_MV) * (y1 - y0)
    cv2.line(img, (meter_x0 - 2, int(round(y))), (meter_x0 + METER_W + 2, int(round(y))),
             TEXT, 2)
    return img
