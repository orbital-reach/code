#!/usr/bin/env python3
"""
Show the operator three ways to make the same small move, so they can judge.

    ~/.venvs/mycobot/bin/python scripts/mycobot_smoothness.py

Judder can't be measured here: measuring it means reading the arm while it
moves, and that is what freezes the link (docs/mycobot-teleop-investigation.md).
So this is an experiment for human eyes. Joint 1 goes the same 10 degrees and
back three ways, each announced, and the operator says which looks smooth:

  A  30 small steps at speed 20 - exactly what teleop sends now
  B  ONE command to the same target, at a gentle speed
  C  30 small steps again, but at a slower speed

If B is smooth and A is not, the servos are fine and the judder comes from
re-planning a fresh little move on every step. If C is smoother than A,
matching the speed to the motion fixes it without changing the architecture.

Every command is a bounded "go to this angle", so nothing here can run away
toward a limit - unlike the firmware's jog commands, which keep moving until
told to stop. Runs through the relay; teleop must be stopped first, since the
relay takes one client.
"""
import argparse
import os
import time

from pymycobot import MyCobot280Socket

J = 0          # joint 1: vertical axis, gravity neutral, easiest to watch


def announce(label, what, seconds):
    """Say what is about to happen, then count down."""
    print('\n=== %s: %s ===' % (label, what))
    for n in range(seconds, 0, -1):
        print('   in %d...' % n, flush=True)
        time.sleep(1.0)
    print('   *** NOW ***', flush=True)


def stream(mc, start, span, speed, seconds, hz=25.0):
    """Ramp joint 1 across span degrees in small steps, like the bridge."""
    period = 1.0 / hz
    t0 = time.monotonic()
    nxt = t0
    while True:
        frac = min(1.0, (time.monotonic() - t0) / seconds)
        pose = list(start)
        pose[J] = start[J] + span * frac
        mc.send_angles(pose, speed)
        if frac >= 1.0:
            return
        nxt += period
        delay = nxt - time.monotonic()
        if delay > 0:
            time.sleep(delay)


def back(mc, start):
    """Return to the start, slowly, and let it settle."""
    time.sleep(1.5)
    mc.send_angles(start, 15)
    time.sleep(2.5)


def main():
    """Run A, B and C with a pause and an announcement before each."""
    p = argparse.ArgumentParser()
    p.add_argument('--host', default=os.environ.get('MYCOBOT_HOST',
                                                    '192.168.0.184'))
    p.add_argument('--span', type=float, default=10.0)
    p.add_argument('--seconds', type=float, default=1.2)
    p.add_argument('--slow-speed', type=int, default=10,
                   help='speed for B and C; speed 20 runs ~21 deg/s, and this '
                        'move asks for ~8 deg/s')
    a = p.parse_args()
    if abs(a.span) > 15:
        raise SystemExit('refusing more than 15 degrees; this is a demo')

    mc = MyCobot280Socket(a.host, 9000)
    old_fresh = mc.get_fresh_mode()
    mc.set_fresh_mode(1)        # refresh mode, as the bridge uses
    start = mc.get_angles()
    print('start %s, fresh_mode was %r (set to 1 for the test)'
          % (start, old_fresh))
    try:
        announce('A', '30 small steps at speed 20 - what teleop does now', 6)
        stream(mc, start, a.span, 20, a.seconds)
        back(mc, start)

        announce('B', 'ONE command, speed %d' % a.slow_speed, 4)
        target = list(start)
        target[J] += a.span
        mc.send_angles(target, a.slow_speed)
        time.sleep(a.seconds + 1.0)
        back(mc, start)

        announce('C', '30 small steps at speed %d' % a.slow_speed, 4)
        stream(mc, start, a.span, a.slow_speed, a.seconds)
        back(mc, start)
    finally:
        mc.set_fresh_mode(old_fresh)
        print('\nfresh_mode put back to %r. Which looked smoothest - A, B or C?'
              % old_fresh)


if __name__ == '__main__':
    main()
