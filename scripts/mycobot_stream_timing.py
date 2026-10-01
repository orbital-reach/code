#!/usr/bin/env python3
"""
Measure what the board does under a TELEOP-SHAPED workload, over its own serial.

    ssh er@192.168.0.184 '/usr/bin/python3 -' < scripts/mycobot_stream_timing.py

Runs ON THE JETSON, piped in over SSH, writes nothing there. The relay must be
stopped first: it holds /dev/ttyTHS1. Moves joint 1 only, never more than
10 degrees from where it starts, and returns it.

Part 1 - discrete moves after different idle gaps. A single move on
2026-10-01 blocked its first read for ~600 ms while the move ran, and the move
back did not. The outbound move followed 8 s of idle and the return 0.5 s, so
the gap is the suspect; this varies it.

Part 2 - streams shaped like mycobot_bridge: send_angles at a fixed tick in
small steps, with a read every Nth tick or none at all. The question no
earlier measurement asked: does send_angles ITSELF stall while the arm is
already moving? If it does, commands lag no matter what the bridge does with
its reads.
"""
import argparse
import statistics
import time

from pymycobot import MyCobot280

J = 0                     # joint1, index 0 - vertical axis, gravity neutral
SPEED = 20                # the one measured speed


def ms_stats(xs):
    """Compact distribution string."""
    if not xs:
        return 'none'
    s = sorted(xs)
    return ('n=%d p50 %.1f p90 %.1f max %.1f ms'
            % (len(s), statistics.median(s), s[int(0.9 * (len(s) - 1))], s[-1]))


def read(mc):
    """One timed get_angles: (pose or None, ms)."""
    t = time.monotonic()
    r = mc.get_angles()
    dt = (time.monotonic() - t) * 1000.0
    return (r if isinstance(r, list) and len(r) == 6 else None), dt


def send(mc, pose):
    """One timed send_angles: (ack, ms)."""
    t = time.monotonic()
    r = mc.send_angles(pose, SPEED)
    return r, (time.monotonic() - t) * 1000.0


def discrete(mc, home, gap, delta, origin):
    """Idle for gap seconds, then one move, reading flat out for 1.2 s.

    Motion is judged from ORIGIN, where this move starts, not from home -
    on a return move the arm begins 8 degrees from home, and measuring from
    home would report it moving at the very first read.
    """
    time.sleep(gap)
    target = list(home)
    target[J] += delta
    t0 = time.monotonic()
    ack, sms = send(mc, target)
    first_ms, moved_at, near_at, rows = None, None, None, []
    start_val = None
    while time.monotonic() - t0 < 1.2:
        pose, dt = read(mc)
        now = time.monotonic() - t0
        if pose is None:
            rows.append((now, dt, None))
            continue
        if first_ms is None:
            first_ms = dt
            start_val = pose[J]
        rows.append((now, dt, pose[J]))
        if moved_at is None and abs(pose[J] - origin) > 0.3:
            moved_at = now
        if near_at is None and abs(pose[J] - target[J]) < 1.5:
            near_at = now
    worst = max(r[1] for r in rows) if rows else 0
    print('  gap %4.1fs  move %+5.1f  send %5.1f ms ack %r | first read %6.1f ms '
          '(J1 %s) | worst read %6.1f ms | J1 changed at %s | within 1.5 deg at %s'
          % (gap, delta, sms, ack, first_ms or -1,
             '%.2f' % start_val if start_val is not None else '?', worst,
             '%.2fs' % moved_at if moved_at is not None else 'never',
             '%.2fs' % near_at if near_at is not None else 'never'))
    return target


def stream(mc, home, span, tick_hz, read_every, seconds):
    """Ramp joint1 across span degrees at a fixed tick, like the bridge."""
    period = 1.0 / tick_hz
    sends, reads, poses = [], [], []
    late = []
    t0 = time.monotonic()
    k = 0
    next_tick = t0
    while True:
        now = time.monotonic()
        frac = min(1.0, (now - t0) / seconds)
        target = list(home)
        target[J] = home[J] + span * frac
        _, sms = send(mc, target)
        sends.append(sms)
        if read_every and k % read_every == 0:
            pose, rms = read(mc)
            reads.append(rms)
            if pose:
                poses.append((time.monotonic() - t0, pose[J], target[J]))
        k += 1
        if frac >= 1.0:
            break
        next_tick += period
        sleep = next_tick - time.monotonic()
        if sleep > 0:
            time.sleep(sleep)
        else:
            late.append(-sleep * 1000.0)
    elapsed = time.monotonic() - t0
    time.sleep(1.0)
    end_pose, _ = read(mc)
    print('  tick %d Hz, read every %s: %d sends in %.2f s = %.1f Hz achieved'
          % (tick_hz, read_every or 'never', len(sends), elapsed,
             len(sends) / elapsed))
    print('     send_angles  %s' % ms_stats(sends))
    print('     get_angles   %s' % ms_stats(reads))
    print('     ticks late   %d of %d (worst %.0f ms)'
          % (len(late), len(sends), max(late) if late else 0))
    if poses:
        lag = [tgt - got for _, got, tgt in poses]
        print('     J1 behind its command while streaming: mean %.2f max %.2f deg'
              % (statistics.mean(lag), max(lag, key=abs)))
    if end_pose:
        print('     settled at %.2f, commanded %.2f'
              % (end_pose[J], home[J] + span))
    return end_pose


def part1(mc, home):
    """Discrete moves after different idle gaps."""
    print('\nPART 1 - discrete 8 degree moves after different idle gaps')
    origin = home[J]
    for gap, delta in ((8.0, 8), (0.3, 0), (1.0, 8), (3.0, 0),
                       (0.3, 8), (8.0, 0)):
        target = discrete(mc, home, gap, delta, origin)
        origin = target[J]
    # leave it at home for part 2
    send(mc, home)
    time.sleep(1.5)


def main():
    """Run both parts and leave joint1 where it started."""
    p = argparse.ArgumentParser()
    p.add_argument('--host', help='go through the relay instead of serial; '
                   'this is the path mycobot_bridge actually uses')
    p.add_argument('--port', type=int, default=9000)
    p.add_argument('--skip-discrete', action='store_true')
    a = p.parse_args()
    if a.host:
        from pymycobot import MyCobot280Socket
        mc = MyCobot280Socket(a.host, a.port)
        print('THROUGH THE RELAY at %s:%d' % (a.host, a.port))
    else:
        mc = MyCobot280('/dev/ttyTHS1', 1000000)
        print('DIRECT SERIAL')
    time.sleep(0.5)
    old_fresh = mc.get_fresh_mode()
    print('fresh_mode %r' % old_fresh)
    # The bridge streams in refresh mode 1, and this script's first runs on
    # 2026-10-01 printed fresh_mode 1 - a mode leaked by an earlier bridge.
    # In mode 0 the board queues every command, which would measure something
    # else entirely, so the mode is set here and put back afterwards. -1 means
    # the read failed; the factory 0 is restored then.
    restore = old_fresh if old_fresh in (0, 1) else 0
    if old_fresh != 1:
        mc.set_fresh_mode(1)
        print('fresh_mode set to 1 for the test; %r goes back at the end'
              % restore)
    try:
        home, _ = read(mc)
        print('start %s' % home)
        print('\n*** WATCH THE ARM *** joint1 only, within 10 degrees, in 8 s')
        time.sleep(8)

        if a.skip_discrete:
            print('\nPART 1 skipped')
        else:
            part1(mc, home)

        print('\nPART 2 - bridge-shaped streams, '
              'joint1 +10 deg over 1.2 s and back')
        for tick, every in ((25, 0), (25, 5), (25, 1)):
            stream(mc, home, 10.0, tick, every, 1.2)
            send(mc, home)
            time.sleep(1.5)

        send(mc, home)
        time.sleep(1.5)
        print('\nend %s' % read(mc)[0])
    finally:
        if restore != 1:
            mc.set_fresh_mode(restore)
        print('fresh_mode put back to %r; the arm reports %r'
              % (restore, mc.get_fresh_mode()))


if __name__ == '__main__':
    main()
