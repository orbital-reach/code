#!/usr/bin/env python3
"""
Why does every joint stop short of its command, and by how much per joint?

    ~/.venvs/mycobot/bin/python scripts/mycobot_shortfall.py \\
        --joints 2 3 4 5 1 6 --joint-degrees 20 20 20 20 30 30 --rate 5

Runs on the station, through the relay. Rehearse it first, with no arm, against
scripts/fake_mycobot_relay.py: add --host 127.0.0.1 --port <the fake's port>.
For each joint, both directions:

  S  a SLOW stream of small steps to start+SIZE at --rate deg/s, 25 Hz, the
     way the bridge commands the arm - then the shortfall once still
  R  the same target re-sent - does a repeat close the gap?
  W  aim past the target by growing amounts (--probe) until the joint wakes
     and moves. The servo's deadband - the smallest error it acts on - lies
     between the largest error that did NOT wake it and the one that did,
     and that bracket is what is reported: the probe steps set its width,
     and both ends are encoder readings, good to one count (0.09 deg) - the
     fake relay's 0.53 band on joint4 came back as 0.57-0.82
  B  a slow stream back to the start, and the shortfall there

Slow streams, not single commands: the servo moves at least ~25 deg/s
whatever speed it is given (docs/mycobot-teleop-investigation.md), so a
single big command cannot be slow. Reads happen only once the joint has
been still for STILL_S. Refresh mode is set to 1, as the bridge sets it,
and put back. Never within 15 deg of a stop; at most 30 deg per move.

First version, 2026-10-02, 6 deg single commands on joints 1, 6 and 2:
joints 1 and 6 stopped 0.64-0.82 short, a re-send changed nothing, and
aiming past by the shortfall landed within 0.12. Joint 2 stopped 0.2 short
and a 0.2 aim-past did not wake it.
"""
import argparse
import os
import sys
import time

LIMITS = [(-168, 168), (-140, 140), (-150, 150), (-150, 150), (-155, 160),
          (-180, 180)]
STILL_S = 1.8
SPEED = 20
HZ = 25.0
MOVED = 0.05          # deg - more than this between reads is "it moved"


def read(mc):
    for _ in range(3):
        r = mc.get_angles()
        if isinstance(r, list) and len(r) == 6:
            return r
        time.sleep(0.2)
    sys.exit('could not read the arm')


def settle_read(mc):
    time.sleep(STILL_S)
    return read(mc)


def stream(mc, start, target, j, rate):
    """Ramp joint j from start to target at rate deg/s, 25 Hz small steps."""
    span = target[j] - start[j]
    n = max(1, int(abs(span) / rate * HZ))
    t0 = time.monotonic()
    for k in range(1, n + 1):
        p = list(start)
        p[j] = start[j] + span * k / n
        mc.send_angles(p, SPEED)
        delay = t0 + k / HZ - time.monotonic()
        if delay > 0:
            time.sleep(delay)
    return settle_read(mc)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--host', default=os.environ.get('MYCOBOT_HOST', '192.168.0.184'))
    p.add_argument('--port', type=int, default=int(os.environ.get('MYCOBOT_PORT', 9000)),
                   help='scripts/fake_mycobot_relay.py serves a rehearsal on any port')
    p.add_argument('--joints', type=int, nargs='+', default=[1, 6, 2])
    p.add_argument('--joint-degrees', type=float, nargs='+', default=None)
    p.add_argument('--degrees', type=float, default=6.0)
    p.add_argument('--rate', type=float, default=5.0)
    p.add_argument('--probe', type=float, nargs='+', default=[0.25, 0.5, 0.75, 1.0])
    a = p.parse_args()
    sizes = a.joint_degrees or [a.degrees] * len(a.joints)
    if len(sizes) != len(a.joints) or not all(0 < s <= 30 for s in sizes) \
            or not all(1 <= j <= 6 for j in a.joints):
        sys.exit('joints 1-6, one size each, sizes in (0, 30]')
    if not 0.5 <= a.rate <= 15 or max(a.probe) > 1.5:
        sys.exit('--rate 0.5..15 deg/s; probe steps at most 1.5 deg')
    from pymycobot import MyCobot280Socket
    mc = MyCobot280Socket(a.host, a.port)
    time.sleep(0.5)
    old = mc.get_fresh_mode()
    restore = old if old in (0, 1) else 0
    err = mc.get_error_information()
    home = read(mc)
    print('start %s  refresh mode %r  error %r' % (home, old, err), flush=True)
    if err not in (0, None):
        sys.exit('arm reports an error; not moving it')
    mc.set_fresh_mode(1)
    rows = []
    try:
        for jn, size in zip(a.joints, sizes):
            j = jn - 1
            for sign in (1, -1):
                start = read(mc)
                target = list(start)
                target[j] = start[j] + sign * size
                lo, hi = LIMITS[j]
                if not lo + 15 <= target[j] <= hi - 15:
                    print('joint%d %+g would near a stop; skipped' % (jn, sign * size))
                    continue
                print('joint%d %+g at %g deg/s ...' % (jn, sign * size, a.rate), flush=True)
                arm = stream(mc, start, target, j, a.rate)
                s = sign * (target[j] - arm[j])          # + means short
                arm = (mc.send_angles(target, SPEED), settle_read(mc))[1]
                r = sign * (target[j] - arm[j])
                # The error each probe presents is the gap still open (r)
                # plus how far past the target it aims; the re-send was the
                # first probe, at r itself.
                wake, residual, prev, quiet = None, r, arm[j], r
                for o in a.probe:
                    aim = list(target)
                    aim[j] = target[j] + sign * o
                    mc.send_angles(aim, SPEED)
                    arm = settle_read(mc)
                    if abs(arm[j] - prev) > MOVED:
                        wake, residual = r + o, sign * (target[j] - arm[j])
                        break
                    prev, quiet = arm[j], r + o
                back = stream(mc, read(mc), start, j, a.rate)
                b = -sign * (start[j] - back[j])
                band = ('%.2f-%.2f' % (quiet, wake) if wake is not None
                        else 'over %.2f' % quiet)
                if abs(r - s) > MOVED:          # the re-send itself woke it
                    band = 'under %.2f' % s
                if s <= 0:
                    # It went PAST the target - gravity, on 2026-10-02 - so
                    # aiming further past measures nothing about the band.
                    band = 'overshot'
                rows.append((jn, sign * size, s, r, band, residual, b))
                print('   short %+.2f | resend %+.2f | deadband %s | after waking '
                      '%+.2f | back short %+.2f' % (s, r, band, residual, b),
                      flush=True)
    finally:
        mc.send_angles(home, SPEED)
        time.sleep(STILL_S)
        mc.set_fresh_mode(restore)
        print('back at %s; refresh mode %r -> arm reports %r; error %r'
              % (read(mc), restore, mc.get_fresh_mode(), mc.get_error_information()))
    print('\n"short" is how far the arm stopped short of the target, + = short.')
    print('"deadband" brackets the smallest error the joint acts on: it did not move')
    print('for the first value and did for the second. Each end is good to one')
    print('encoder count, 0.09 deg.')
    print('joint  move   short  resend  deadband    after-wake  back-short')
    for jn, mv, s, r, band, res, b in rows:
        print('  %d   %+5.1f  %+5.2f  %+5.2f   %-10s  %+6.2f      %+6.2f'
              % (jn, mv, s, r, band, res, b))


if __name__ == '__main__':
    main()
