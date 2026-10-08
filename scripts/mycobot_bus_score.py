#!/usr/bin/env python3
"""
Score how smoothly each servo moved, from a servo-bus capture.

    python3 scripts/mycobot_bus_score.py bus.txt              # a bus probe run
    python3 scripts/mycobot_bus_score.py sweep.txt --joint 2  # a --tune sweep
    python3 scripts/mycobot_bus_score.py tap.log --bands      # a station run

Reads what scripts/mycobot_bus_probe.py and scripts/jetson_relay.py --tap
record, through scripts/mycobot_bus_decode.py: the goal sent for every
joint, and every servo position the board polled - joints 1, 2, 3 and 6;
4 and 5 arrive corrupt.

WHY A NEW SCORE (2026-10-08). The earlier one counted the polls where a
joint "stood still" while its command moved. A servo reports whole encoder
steps of 0.088 deg, polled about every 40 ms, so a PERFECTLY smooth joint
at 1.5 deg/s moves 0.68 of a step per poll and shows no change on about a
third of its polls; at 0.5 deg/s, three in four. A still-poll share mixes
the servo with that rounding, and says least where it was used most:
below 2 deg/s. So every number here is either immune to it or printed
beside what a perfect servo would score, in brackets:

  delay    ms from the command's first move to the joint's first two
           steps. The numbers after it cover the rest of the leg, from
           SETTLE_MS after that: the start - a lurch to catch the lead's
           jump - is its own event.
  rough    RMS distance, deg, of the joint from a straight line fitted to
           it while its command moved - a probe leg's command is a straight
           line. Rounding alone scores about 0.025; a 0.4 deg staircase
           about 0.1 or more.
  still    the longest time, ms, the joint's count did not change while
           its command moved; perfect is one step's worth of time.
  slip90   the 90th percentile of one poll's movement, deg; perfect is the
           commanded speed times the poll interval, rounded up to a step.
  zero%    the old still-poll share, beside a perfect servo's.
  short    deg between the final goal and where get_angles found the joint
           after the hold, positive when it stopped short of the goal.

--bands scores a whole station run instead, poll by poll, grouped by how
fast each joint was commanded (<2, 2-5, >5 deg/s, from the goals over the
surrounding 0.4 s), the way docs/mycobot-teleop-investigation.md's third
drive was scored - with the perfect servo's zero% beside the measured one,
and rough taken from a 0.48 s moving average over each stretch of 1.5 s or
more in which the command kept moving.
"""
import argparse
import math
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mycobot_bus_decode import STEP_DEG, servo_timeline  # noqa: E402,I100

READABLE = (1, 2, 3, 6)
SETTLE_MS = 200.0
MIN_POLL_GAP_MS = 15.0
SMOOTH_MS = 480.0
STRETCH_MS = 1500.0
BAND_WINDOW_MS = 400.0
BANDS = ((0.05, 2.0, '<2'), (2.0, 5.0, '2-5'), (5.0, 1e9, '>5'))


def markers(path):
    """(ms, text) for every '#' line, timed by the last S/R line before it."""
    out, last = [], 0.0
    with open(path) as f:
        for line in f:
            parts = line.split()
            if len(parts) == 3 and parts[0] in ('S', 'R'):
                try:
                    last = float(parts[1])
                except ValueError:
                    pass
            elif line.startswith('#'):
                out.append((last, line[1:].strip()))
    return out


def series(path, servo):
    """
    Commands [(ms, deg)] and polls [(ms, deg)] for one servo.

    A poll within MIN_POLL_GAP_MS of the one before is dropped: the board
    sometimes reads the servos twice per command, a few ms apart, and the
    second would count as a poll where nothing moved.
    """
    rows = servo_timeline(path, servo)
    cmds = [(ms, f[0]) for ms, k, f in rows if k == 'cmd']
    polls = []
    for ms, k, f in rows:
        if k != 'status':
            continue
        if polls and ms - polls[-1][0] < MIN_POLL_GAP_MS:
            continue
        polls.append((ms, f[0] * STEP_DEG))
    return cmds, polls


def moving_span(cmds, t0, t1):
    """First and last time the command changed inside [t0, t1], or None."""
    inside = [c for c in cmds if t0 <= c[0] <= t1]
    times = [b[0] for a, b in zip(inside, inside[1:])
             if abs(b[1] - a[1]) > 1e-6]
    if len(times) < 3:
        return None
    return times[0], times[-1]


def fit_line(points):
    """Least-squares (slope per ms, intercept) through [(ms, value)]."""
    n = len(points)
    mt = sum(t for t, _ in points) / n
    mv = sum(v for _, v in points) / n
    var = sum((t - mt) ** 2 for t, _ in points)
    slope = sum((t - mt) * (v - mv) for t, v in points) / var if var else 0.0
    return slope, mv - slope * mt


def rough_line(polls):
    """RMS deg of the polls from their own least-squares line."""
    if len(polls) < 4:
        return float('nan')
    k, c = fit_line(polls)
    return math.sqrt(sum((p - (k * t + c)) ** 2 for t, p in polls)
                     / len(polls))


def rough_avg(polls):
    """RMS deg from a centred SMOOTH_MS moving average; edges dropped."""
    half = SMOOTH_MS / 2.0
    res = []
    for ms, p in polls:
        if ms - half < polls[0][0] or ms + half > polls[-1][0]:
            continue
        win = [q for t, q in polls if abs(t - ms) <= half]
        res.append(p - sum(win) / len(win))
    return res


def longest_still(polls):
    """Longest ms between count changes."""
    best, since = 0.0, polls[0][0]
    for (t0, a), (t1, b) in zip(polls, polls[1:]):
        if abs(b - a) > STEP_DEG / 2:
            best = max(best, t1 - since)
            since = t1
    return max(best, polls[-1][0] - since)


def pctl(xs, q):
    """Nearest-rank percentile."""
    xs = sorted(xs)
    return xs[int(round(q * (len(xs) - 1)))] if xs else float('nan')


def score_span(polls, speed):
    """
    Score polls taken while a command moved in a straight line.

    The start is scored apart from the rest: 'delay' is how long the joint
    took to move two steps, and every other number covers only the polls
    from SETTLE_MS after that. A probe leg's first write jumps the goal by
    the stiction lead, and the joint's lurch to catch it is a start-up
    event, not the roughness of steady motion.
    """
    t_first, p_first = polls[0]
    delay = None
    for t, p in polls:
        if abs(p - p_first) >= 2 * STEP_DEG - 1e-9:
            delay = t - t_first
            break
    if delay is None:
        delay = polls[-1][0] - t_first
    steady = [q for q in polls if q[0] >= t_first + delay + SETTLE_MS]
    if len(steady) >= 4:
        polls = steady
    steps = [abs(b[1] - a[1]) for a, b in zip(polls, polls[1:])]
    dts = [b[0] - a[0] for a, b in zip(polls, polls[1:])]
    dt = statistics.median(dts) if dts else float('nan')
    per_poll = speed * dt / 1000.0 / STEP_DEG
    return {
        'delay': delay,
        'steady_n': len(polls),
        'rough': rough_line(polls),
        'still': longest_still(polls),
        'still_ideal': STEP_DEG / speed * 1000.0 if speed > 0 else 0.0,
        'slip90': pctl(steps, 0.9),
        'slip_ideal': math.ceil(per_poll - 1e-9) * STEP_DEG,
        'zero': sum(1 for s in steps if s < STEP_DEG / 2) / max(len(steps), 1),
        'zero_ideal': max(0.0, 1.0 - per_poll),
    }


def legs(path, joint):
    """
    Probe legs: [(tag, t_start, t_hold, t_end, [joints], {joint: rest})].

    Two marker shapes: the stream mode's '# leg 1: joint1 0.50 -> 4.50, ...'
    names its joints; a --tune sweep's '# leg P=40 1.5 +1' does not, and
    is the --joint given. A leg ends at the next leg, config, hunting or
    end-of-run marker. Rest is where get_angles found each joint once the
    hold was over: the stream mode's '# rest leg' line, or the last of a
    sweep's '# held' angles.
    """
    marks = markers(path)
    out = []
    for i, (ms, text) in enumerate(marks):
        if not text.startswith('leg '):
            continue
        words = text.split()
        if len(words) > 2 and words[2].startswith('joint'):
            js = [int(w[5:]) for w in words if w.startswith('joint')]
            tag = 'leg %s' % words[1].rstrip(':')
        else:
            js = [joint]
            tag = ' '.join(words[1:4])
        hold = end = None
        rest = {}
        for ms2, t2 in marks[i + 1:]:
            if hold is None and t2.startswith('hold'):
                hold = ms2
            if t2.startswith('rest leg ') and t2.split()[3] != 'None':
                rest = {k + 1: float(v)
                        for k, v in enumerate(t2.split()[3:9])}
            if t2.startswith('held ') and len(t2.split()) > 2:
                rest = {js[0]: float(t2.split()[-1])}
            if t2.startswith(('leg ', 'config ', 'HUNTING',
                              'refresh mode put back')):
                end = ms2
                break
        out.append((tag, ms, hold, end, js, rest))
    return out


def score_legs(path, joint):
    """Print one line per leg and moving joint."""
    cache = {s: series(path, s) for s in READABLE}
    print('%-16s %-6s %6s %6s %6s %13s %13s %11s %7s'
          % ('leg', 'joint', 'deg/s', 'delay', 'rough', 'still ms',
             'slip90', 'zero%', 'short'))
    for tag, t0, hold, end, js, rest in legs(path, joint):
        if hold is None:
            continue
        end = end if end is not None else 1e12
        for j in js:
            if j not in READABLE:
                print('%-16s joint%d  (not readable on this bus)' % (tag, j))
                continue
            cmds, polls = cache[j]
            span = moving_span(cmds, t0, hold + 100.0)
            if span is None:
                continue
            a, b = span
            inside = [c for c in cmds if a <= c[0] <= b]
            # The first write carries the lead's jump and the last drops it,
            # so the speed is fitted to the writes between.
            core = inside[1:-1] if len(inside) > 4 else inside
            speed = abs(fit_line(core)[0]) * 1e3
            moving = [p for p in polls if a <= p[0] <= b]
            if len(moving) < 4:
                continue
            s = score_span(moving, speed)
            short = float('nan')
            goal = [c for c in cmds if c[0] <= end]
            if j in rest and goal:
                direction = 1.0 if inside[-1][1] > inside[0][1] else -1.0
                short = direction * (goal[-1][1] - rest[j])
            print('%-16s joint%d %6.2f %6.0f %6.3f %6.0f (%4.0f) '
                  '%5.2f (%4.2f) '
                  '%3.0f (%3.0f) %+6.2f'
                  % (tag, j, speed, s['delay'], s['rough'], s['still'],
                     s['still_ideal'],
                     s['slip90'], s['slip_ideal'], 100 * s['zero'],
                     100 * s['zero_ideal'], short))


def commanded_speed(cmds, t0, t1, ci):
    """Return deg/s over the commands around [t0, t1], and the index."""
    lo_t, hi_t = t0 - BAND_WINDOW_MS / 2, t1 + BAND_WINDOW_MS / 2
    while ci < len(cmds) and cmds[ci][0] < lo_t:
        ci += 1
    win = []
    k = ci
    while k < len(cmds) and cmds[k][0] <= hi_t:
        win.append(cmds[k])
        k += 1
    if len(win) < 2:
        return None, ci
    return abs(win[-1][1] - win[0][1]) / max(
        win[-1][0] - win[0][0], 1) * 1e3, ci


def score_bands(path):
    """Whole run, poll by poll, by commanded speed."""
    print('%-7s %-5s %6s %11s %9s %13s'
          % ('joint', 'band', 'polls', 'zero%', 'slip90', 'rough (n)'))
    for j in READABLE:
        cmds, polls = series(path, j)
        if len(cmds) < 10 or len(polls) < 10:
            continue
        per = {b[2]: {'steps': [], 'ideal': [], 'res': [], 'n': 0}
               for b in BANDS}
        ci = 0
        stretch, stretch_band = [], None

        def close(stretch, band):
            if band and stretch and \
                    stretch[-1][0] - stretch[0][0] >= STRETCH_MS:
                per[band]['res'] += rough_avg(stretch)

        for (t0, p0), (t1, p1) in zip(polls, polls[1:]):
            speed, ci = commanded_speed(cmds, t0, t1, ci)
            band = None
            if speed is not None:
                for lo, hi, name in BANDS:
                    if lo <= speed < hi:
                        band = name
            if band != stretch_band:
                close(stretch, stretch_band)
                stretch, stretch_band = [], band
            if band is None:
                continue
            stretch.append((t1, p1))
            b = per[band]
            b['steps'].append(abs(p1 - p0))
            b['ideal'].append(speed * (t1 - t0) / 1e3 / STEP_DEG)
            b['n'] += 1
        close(stretch, stretch_band)
        for _, _, name in BANDS:
            b = per[name]
            if b['n'] < 10:
                continue
            zero = sum(1 for s in b['steps'] if s < STEP_DEG / 2) / b['n']
            ideal = statistics.mean(max(0.0, 1 - x) for x in b['ideal'])
            res = b['res']
            rough = math.sqrt(sum(r * r for r in res) / len(res)) \
                if res else float('nan')
            print('joint%d  %-5s %6d %4.0f (%3.0f) %9.2f %7.3f (%d)'
                  % (j, name, b['n'], 100 * zero, 100 * ideal,
                     pctl(b['steps'], 0.9), rough, len(res)))


def main():
    """Score a capture."""
    p = argparse.ArgumentParser()
    p.add_argument('path')
    p.add_argument('--joint', type=int, default=1,
                   help='the joint a --tune capture swept')
    p.add_argument('--bands', action='store_true')
    a = p.parse_args()
    if a.bands:
        score_bands(a.path)
    else:
        score_legs(a.path, a.joint)


if __name__ == '__main__':
    main()
