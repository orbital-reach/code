#!/usr/bin/env python3
"""
Measure a joint's speed at several speed settings without polling during motion.

    ~/.venvs/mycobot/bin/python scripts/mycobot_speed.py --speeds 20 25 30
    ~/.venvs/mycobot/bin/python scripts/mycobot_speed.py --joints 1 2 3 4 5 6 \
        --speeds 20

Runs on the STATION, through the relay, like the bridge (MYCOBOT_HOST, or
--host). Moves each joint in --joints in turn - 1 by default - by --degrees
and back, again and again, at each speed in turn, every other joint held where
it stood at the start. Refresh mode is set to 1 for the run, as the bridge
sets it, and the original is put back at the end.

EACH DIRECTION IS FITTED ON ITS OWN. Joints 2, 3 and 4 lift against gravity
one way and are helped by it the other, so one slope over both directions
would average the case that matters (lifting) with the one that does not.
Which sign lifts depends on the pose: leaned forward, as at the ready pose
2=-20,3=-50,4=-20, plus lifts all three (docs/mycobot-teleop-investigation.md,
2026-10-02 "leaned forward"). Joints 2-5 were added on 2026-10-07; until then
only 1 and 6, which gravity does not load, were allowed. Every leg stays
STOP_MARGIN inside the firmware's stops.

WHY NOT POLL. Every earlier speed figure timed a move by reading the arm while
it moved, and a read during motion stalls about half a second, about half the
time (docs/mycobot-teleop-investigation.md). The speed table built that way on
2026-09-30 came out non-monotonic and was discarded. So each leg here gets
exactly ONE position read, at a chosen moment T after its command:

  - a read the board answers promptly (under FRESH_MS) is a fresh sample of
    where the joint was at T;
  - a read that stalls is thrown away. The stall is all it tells us.

Speed is then the slope of distance against time across legs. It is a
least-squares fit, with nothing differentiated, and the dead time before the
joint starts to move drops out as the intercept. A read after each leg has
finished, when the arm is still, gives the real end position.

Speed 20 belongs in every run as the control. On 2026-09-30 its ramp fit gave
21.1-22.6 deg/s on joint 1, and a method that does not reproduce that has
measured itself, not the arm.
"""
import argparse
import os
import sys
import time

# The firmware's own limits, read off this arm on 2026-09-30 - the same table
# as mycobot_bridge.KNOWN_LIMITS_DEG. No leg ends within STOP_MARGIN of one.
KNOWN_LIMITS_DEG = [(-168.0, 168.0), (-140.0, 140.0), (-150.0, 150.0),
                    (-150.0, 150.0), (-155.0, 160.0), (-180.0, 180.0)]
STOP_MARGIN = 15.0
MAX_DEGREES = 25.0
MAX_SPEED = 30            # Elephant's own code tops out here; see the docstring
FRESH_MS = 120.0          # idle reads take 10-20 ms; a stall takes 500+
LEG_S = 2.0               # every leg is given this long before the next one
SAMPLE_BAND = (0.1, 0.9)  # fit only samples between 10% and 90% of the travel


def timed_read(mc):
    """Return (pose or None, request start, ms) for one get_angles."""
    t = time.monotonic()
    r = mc.get_angles()
    ms = (time.monotonic() - t) * 1000.0
    pose = r if isinstance(r, list) and len(r) == 6 else None
    return pose, t, ms


def fit(points):
    """Least-squares (slope, intercept) of ys on xs, or None under two xs."""
    if len({round(x, 3) for x, _ in points}) < 2:
        return None
    n = float(len(points))
    mx = sum(x for x, _ in points) / n
    my = sum(y for _, y in points) / n
    sxx = sum((x - mx) ** 2 for x, _ in points)
    sxy = sum((x - mx) * (y - my) for x, y in points)
    slope = sxy / sxx
    return slope, my - slope * mx


def too_near_a_stop(home, joint, degrees):
    """Why moving `joint` (1-6) by `degrees` from `home` is refused, or None."""
    lo, hi = KNOWN_LIMITS_DEG[joint - 1]
    end = home[joint - 1] + degrees
    if lo + STOP_MARGIN <= end <= hi - STOP_MARGIN:
        return None
    return ('joint%d at %.1f: %+.0f deg would come within %.0f deg of a stop'
            % (joint, home[joint - 1], degrees, STOP_MARGIN))


def samples(rows):
    """(time, distance) points from fresh reads 10-90% of the way through."""
    points = []
    for r in rows:
        if not r['fresh'] or r['end'] is None:
            continue
        travel = r['end'] - r['start']
        done = (r['mid'] - r['start']) / travel if travel else 0.0
        if SAMPLE_BAND[0] < done < SAMPLE_BAND[1]:
            points.append((r['t'], abs(r['mid'] - r['start'])))
    return points


def leg(mc, home, joint, target_deg, speed, at_s):
    """
    Command one leg; read once at at_s, and again once it has finished.

    Returns a dict describing the leg. Nothing else is sent until LEG_S has
    passed, so the read during the leg is the only traffic while it moves.
    """
    start, _, _ = timed_read(mc)
    if start is None:
        return {'error': 'could not read the start pose'}
    pose = list(home)
    pose[joint] = target_deg
    t0 = time.monotonic()
    mc.send_angles(pose, speed)
    delay = at_s - (time.monotonic() - t0)
    if delay > 0:
        time.sleep(delay)
    mid, t_req, ms = timed_read(mc)
    rest = LEG_S - (time.monotonic() - t0)
    if rest > 0:
        time.sleep(rest)
    end, _, _ = timed_read(mc)
    return {
        'sign': '+' if target_deg > start[joint] else '-',
        'start': start[joint], 'end': end[joint] if end else None,
        'mid': mid[joint] if mid else None, 'ms': ms,
        'fresh': mid is not None and ms < FRESH_MS,
        't': (t_req - t0) + ms / 2000.0,       # middle of the read window
    }


def main():
    """Run every speed, both directions, every sample time; fit and print."""
    p = argparse.ArgumentParser()
    p.add_argument('--host', default=os.environ.get('MYCOBOT_HOST',
                                                    '192.168.0.184'))
    p.add_argument('--port', type=int, default=9000)
    p.add_argument('--joints', type=int, nargs='+', default=[1],
                   choices=range(1, 7), metavar='1-6')
    p.add_argument('--degrees', type=float, default=20.0,
                   help='the outward leg; negative goes the other way')
    p.add_argument('--speeds', type=int, nargs='+', default=[20, 25, 30])
    p.add_argument('--at', type=float, nargs='+', default=[0.25, 0.4, 0.55],
                   help='seconds after the command to take the one read')
    p.add_argument('--reps', type=int, default=2)
    p.add_argument('--countdown', type=int, default=5)
    p.add_argument('--samples', action='store_true',
                   help='print every fitted sample and its residual')
    a = p.parse_args()
    if not 0 < abs(a.degrees) <= MAX_DEGREES:
        sys.exit('--degrees must be non-zero and at most %.0f' % MAX_DEGREES)
    if any(not 1 <= s <= MAX_SPEED for s in a.speeds):
        sys.exit('speeds must be 1..%d; this is a measurement, not a '
                 'stress test' % MAX_SPEED)
    if any(not 0.05 <= t < LEG_S - 0.5 for t in a.at):
        sys.exit('--at times must be between 0.05 and %.1f s' % (LEG_S - 0.5))

    from pymycobot import MyCobot280Socket
    mc = MyCobot280Socket(a.host, a.port)
    time.sleep(0.5)
    home, _, _ = timed_read(mc)
    if home is None:
        sys.exit('could not read the arm; is the relay up, and free?')
    for joint in a.joints:
        why = too_near_a_stop(home, joint, a.degrees)
        if why:
            sys.exit(why + '; nothing moved')
    err = mc.get_error_information()
    old_fresh = mc.get_fresh_mode()
    restore = old_fresh if old_fresh in (0, 1) else 0
    print('start %s   error code %r   refresh mode %r' % (home, err, old_fresh))
    if err not in (0, None):
        sys.exit('the arm reports error %r; not moving it' % err)
    legs = len(a.speeds) * len(a.at) * a.reps * 2
    print('\n*** WATCH THE ARM *** joint%s %s, %d legs of %+.0f deg each, '
          'about %.0f s, starting in %d s'
          % ('s' if len(a.joints) > 1 else '',
             ' '.join(str(j) for j in a.joints), legs, a.degrees,
             len(a.joints) * (legs + 1) * (LEG_S + 0.1), a.countdown))
    time.sleep(a.countdown)

    results = {}
    try:
        if restore != 1:
            mc.set_fresh_mode(1)
        for joint in a.joints:
            j = joint - 1
            out = home[j] + a.degrees
            print('joint%d: %.1f <-> %.1f' % (joint, home[j], out))
            for speed in a.speeds:
                rows = []
                for _ in range(a.reps):
                    for at_s in a.at:
                        for target in (out, home[j]):
                            r = leg(mc, home, j, target, speed, at_s)
                            if 'error' in r:
                                sys.exit(r['error'])
                            rows.append(r)
                results[joint, speed] = rows
            # Every joint starts from the pose the run started from, not from
            # wherever the last one's final leg stopped short.
            mc.send_angles(home, 20)
            time.sleep(LEG_S)
            err = mc.get_error_information()
            if err not in (0, None):
                sys.exit('the arm reports error %r after joint%d; stopping'
                         % (err, joint))
    finally:
        mc.send_angles(home, 20)
        time.sleep(LEG_S)
        if restore != 1:
            mc.set_fresh_mode(restore)
        print('\nback at %s; refresh mode put back to %r, the arm reports %r; '
              'error code %r' % (timed_read(mc)[0], restore,
                                 mc.get_fresh_mode(),
                                 mc.get_error_information()))

    print('\njoint  dir  speed  legs  fresh  stalled  travel deg     fit deg/s'
          '  rad/s   dead s   samples used')
    for (joint, speed), every in results.items():
        for sign in ('+', '-', 'both'):
            rows = [r for r in every if sign in ('both', r['sign'])]
            fresh = [r for r in rows if r['fresh']]
            travels = [abs(r['end'] - r['start']) for r in rows
                       if r['end'] is not None]
            points = samples(rows)
            line = fit(points)
            tag = 'joint%d %s speed %d' % (joint, sign, speed)
            if a.samples:
                print('  %s samples (s, deg): %s' % (tag, '  '.join(
                    '%.3f %.1f' % pt for pt in sorted(points))))
                if line is not None:
                    res = [y - (line[0] * x + line[1]) for x, y in points]
                    print('  %s residuals (deg): %s' % (tag, ' '.join(
                        '%+.2f' % r for _, r in sorted(zip(
                            [x for x, _ in points], res)))))
            if line is None:
                rate = 'too few'
                detail = ''
            else:
                slope, icept = line
                rate = '%9.1f  %5.3f' % (slope, slope * 3.14159265 / 180.0)
                detail = '  %6.3f   %d' % (-icept / slope if slope else 0.0,
                                           len(points))
            print('%5d  %4s  %5d  %4d  %5d  %7d  %5.2f-%5.2f  %s%s'
                  % (joint, sign, speed, len(rows), len(fresh),
                     len(rows) - len(fresh), min(travels or [0.0]),
                     max(travels or [0.0]), rate, detail))
    print('\nfresh read ms: %s' % ' '.join(
        '%.0f' % r['ms'] for rows in results.values() for r in rows
        if r['fresh']))
    print('stalled read ms: %s' % ' '.join(
        '%.0f' % r['ms'] for rows in results.values() for r in rows
        if not r['fresh']))


if __name__ == '__main__':
    main()
