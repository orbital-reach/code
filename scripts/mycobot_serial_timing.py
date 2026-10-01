#!/usr/bin/env python3
r"""
Time get_angles over the arm's own serial port, idle and while moving.

    ssh er@192.168.0.184 '/usr/bin/python3 - --joint 1 --degrees 10' \
        < scripts/mycobot_serial_timing.py

Runs ON THE JETSON, piped in over SSH, and writes nothing there - the same
rule as scripts/jetson_relay.py. The relay must be stopped first, because it
holds /dev/ttyTHS1.

WHY THIS EXISTS. Every measurement of "reads collapse while the arm moves"
before 2026-10-01 went through the vendor relay, and the relay waits up to
0.5 s for a reply after every command while pymycobot's socket client
re-sends on a 0.3 s timeout. So nobody knew whether slow reads during motion
were the arm's board or that protocol. Talking to the serial port directly
takes both out of the path: what is left is the board.

It moves ONE joint by a small amount and back, at the one measured speed. Use
a gravity-neutral joint (1, or 6) unless there is a reason not to.
"""
import argparse
import statistics
import sys
import time

from pymycobot import MyCobot280


def timed(fn, *args):
    """Call fn, return (result, milliseconds)."""
    t = time.monotonic()
    r = fn(*args)
    return r, (time.monotonic() - t) * 1000.0


def summary(label, ms):
    """One line of distribution, robust to the outliers that matter here."""
    if not ms:
        print('%-22s no samples' % label)
        return
    s = sorted(ms)
    print('%-22s n=%3d  min %6.1f  p50 %6.1f  p90 %6.1f  max %6.1f  ms   '
          '(%.1f Hz)' % (label, len(s), s[0], statistics.median(s),
                         s[int(0.9 * (len(s) - 1))], s[-1],
                         1000.0 / statistics.mean(s)))


def poll(mc, seconds, joint):
    """Read as fast as possible for a while; return times and the joint trail."""
    ms, trail, bad = [], [], 0
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        r, t = timed(mc.get_angles)
        if isinstance(r, list) and len(r) == 6:
            ms.append(t)
            trail.append((time.monotonic(), r[joint - 1]))
        else:
            bad += 1
            ms.append(t)
    return ms, trail, bad


def main():
    """Idle reads, one small move with reads during it, then back."""
    p = argparse.ArgumentParser()
    p.add_argument('--device', default='/dev/ttyTHS1')
    p.add_argument('--joint', type=int, default=1)
    p.add_argument('--degrees', type=float, default=10.0)
    p.add_argument('--speed', type=int, default=20)
    p.add_argument('--countdown', type=int, default=8)
    a = p.parse_args()
    if abs(a.degrees) > 15:
        sys.exit('refusing more than 15 degrees; this is a timing probe')

    mc = MyCobot280(a.device, 1000000)
    time.sleep(0.5)
    fresh = mc.get_fresh_mode()
    start = mc.get_angles()
    print('fresh_mode %r   start %s' % (fresh, start))
    if not isinstance(start, list) or len(start) != 6:
        sys.exit('could not read a pose')

    ms, _, bad = poll(mc, 2.0, a.joint)
    summary('IDLE get_angles', ms)
    print('   unusable replies while idle: %d' % bad)

    target = list(start)
    target[a.joint - 1] += a.degrees
    print('\n*** WATCH THE ARM *** joint%d %+.0f deg at speed %d'
          % (a.joint, a.degrees, a.speed))
    for n in range(a.countdown, 0, -1):
        print('   moving in %d...' % n, flush=True)
        time.sleep(1.0)

    r, t = timed(mc.send_angles, target, a.speed)
    print('send_angles over serial: %.1f ms -> %r' % (t, r))
    ms, trail, bad = poll(mc, 2.5, a.joint)
    summary('MOVING get_angles', ms)
    print('   unusable replies while moving: %d' % bad)
    if trail:
        t0 = trail[0][0]
        print('   joint%d trail (s, deg):' % a.joint)
        step = max(1, len(trail) // 12)
        for when, deg in trail[::step]:
            print('     %5.2f  %8.2f' % (when - t0, deg))

    time.sleep(0.5)
    r, t = timed(mc.send_angles, start, a.speed)
    print('\nreturning: send_angles %.1f ms -> %r' % (t, r))
    ms, _, bad = poll(mc, 2.5, a.joint)
    summary('RETURN get_angles', ms)
    time.sleep(0.5)
    print('end pose %s' % mc.get_angles())


if __name__ == '__main__':
    main()
