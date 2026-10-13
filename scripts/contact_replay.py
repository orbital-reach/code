#!/usr/bin/env python3
"""
Replay a servo-bus recording through the arm's contact detector.

    python3 scripts/contact_replay.py ~/arm_captures/2026-10-13_hits_tap.log
    python3 scripts/contact_replay.py tap.log --hard 1=20:-,3=-:-

Reads what scripts/jetson_relay.py --tap and scripts/mycobot_bus_probe.py
record, feeds each received chunk to arm_hardware.contact_detector in the
order and at the time it arrived - which is what the bridge does live - and
prints every change of level. Nothing here talks to the arm.

--contact and --hard replace a level's limits: SERVO=CURRENT:GAP_DEG for
each servo watched, a dash leaving that test out. A servo not named is not
watched at that level. Times are seconds from the first status reply.
"""
import argparse
import os
import sys

# The source tree, not install/: arm_hardware installs as a copy, and a
# replay of yesterday's detector is worse than none.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                os.pardir, 'src', 'arm_hardware'))
import arm_hardware.contact_detector as cd  # noqa: E402,I100
assert '/src/arm_hardware/' in cd.__file__, cd.__file__


def parse_limits(text):
    """'1=5:2.0,6=-:2.2' -> {1: (5.0, 2.0), 6: (None, 2.2)}."""
    out = {}
    for item in text.split(','):
        servo, _, pair = item.partition('=')
        cur, _, gap = pair.partition(':')
        out[int(servo)] = (None if cur in ('', '-') else float(cur),
                           None if gap in ('', '-') else float(gap))
    return out


def chunks(path):
    """(ms, bytes) for every R line of a capture, in file order."""
    with open(path) as f:
        for line in f:
            parts = line.split()
            if len(parts) == 3 and parts[0] == 'R':
                yield float(parts[1]), bytes.fromhex(parts[2])


def replay(path, contact=None, hard=None):
    """Return (changes, first status ms) for one recording."""
    det = cd.ContactDetector(contact=contact, hard=hard)
    changes = []
    first = None
    for ms, data in chunks(path):
        changes += det.feed(ms, data)
        if first is None and det.last_ms:
            first = min(det.last_ms.values())
    return changes, first


def main():
    """Print each recording's changes of level."""
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('paths', nargs='+')
    p.add_argument('--contact', type=parse_limits)
    p.add_argument('--hard', type=parse_limits)
    a = p.parse_args()
    for path in a.paths:
        changes, first = replay(path, a.contact, a.hard)
        print('%s: %d change%s' % (os.path.basename(path), len(changes),
                                   '' if len(changes) == 1 else 's'))
        for c in changes:
            gap = '-' if c.gap_deg is None else '%.2f' % c.gap_deg
            print('  %8.2f s  %-7s servo %d  %-11s current %3d  gap %s deg'
                  % ((c.ms - first) / 1000.0, c.level, c.servo,
                     c.why or '-', c.current, gap))


if __name__ == '__main__':
    main()
