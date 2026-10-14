#!/usr/bin/env python3
"""
Watch the gripper's jaws WHILE they move, under three ways of commanding them.

    ~/.venvs/mycobot/bin/python scripts/mycobot_gripper_track.py --host 192.168.50.2 --out track.csv

Through the relay (scripts/jetson_relay.py), which takes ONE client: close
the station first. pymycobot 4.0.7's MyCobot280Socket, as the bridge uses.

WHY (2026-10-13, docs/gripper-handoff.md). After the station's own path was
cut to ~0.1 s, the operator still saw a delay. In the station's own session
that evening every release's last command reached the arm within ~0.1 s,
so what is left is the jaws: whether they keep up with a STREAM of small
steps (the station sends one every ~0.1 s while a control is held) or
slow and restart at each one. Every jaw number before this was replayed
from a model; this reads get_gripper_value between the sends.

The three ways, each closing then opening, each watched to a standstill:

    stream   the station's: a step every STEP_S, rising at RATE units/s
    lead     the same stream, aimed LEAD units ahead
             (both send the true end the moment the control is released)
    end      the far end at once; at "release" the position just read

WHAT IT MOVES: the gripper's jaws and nothing else. The only calls are
set_gripper_value, get_gripper_value and is_gripper_moving (all type 4).
test_mycobot_gripper_track.py holds that.
"""
import argparse
import csv
import sys
import time

TYPE = 4
SPEED = 50                # what the bridge sends
STEP_S = 0.1              # the station's send gap, as measured 2026-10-13
RATE = 82.0               # units/s: speed_share 0.8 x 0.8 rad/s over 0.785 rad
LEAD = 15                 # units ahead of the stream, for 'lead'
KICK = 10                 # the FIRST send only, this far ahead, for 'kick'
WAYS = ('stream', 'lead', 'end')
HOLD_S = 0.9              # how long the "control" is held in each trial
POLL_S = 0.03             # reads between sends
# A read issued ~3 ms after a send went unanswered (0.5 s lost) on the arm,
# 2026-10-13: wait this long after a send before the next read.
AFTER_SEND_S = 0.02
SETTLE_S = 1.5            # watched after release, until standing still


def signed(v):
    """get_gripper_value's one byte, signed (docs/gripper-handoff.md)."""
    if isinstance(v, int) and not isinstance(v, bool) and v > 127:
        return v - 256
    return v


class Trial:
    """One close or open, recorded as (t, kind, value) rows."""

    def __init__(self, arm, out, label, sleep, now):
        self.arm, self.out, self.label = arm, out, label
        self.sleep, self.now = sleep, now
        self.t0 = now()

    def row(self, kind, value):
        self.out.append((round(self.now() - self.t0, 4), self.label, kind, value))

    def send(self, value):
        value = max(0, min(100, int(round(value))))
        self.arm.set_gripper_value(value, SPEED, TYPE)
        self.row('send', value)
        self.sleep(AFTER_SEND_S)

    def read(self):
        v = signed(self.arm.get_gripper_value(TYPE))
        self.row('read', v)
        return v

    def watch(self, until):
        while self.now() - self.t0 < until:
            self.read()
            self.sleep(POLL_S)


def stream(arm, out, label, start, end, lead, sleep, now, kick=0):
    """The station's way, optionally aimed ahead, for HOLD_S, then release."""
    tr = Trial(arm, out, label, sleep, now)
    sign = 1 if end > start else -1
    cmd = float(start)
    next_send = 0.0
    first = True
    while now() - tr.t0 < HOLD_S:
        if now() - tr.t0 >= next_send:
            cmd = start + sign * RATE * (now() - tr.t0)
            cmd = min(cmd, end) if sign > 0 else max(cmd, end)
            aim = cmd + sign * (lead + (kick if first else 0))
            first = False
            aim = min(aim, end) if sign > 0 else max(aim, end)
            tr.send(aim)
            next_send += STEP_S
        tr.read()
        sleep(POLL_S)
    tr.row('release', int(round(cmd)))
    tr.send(cmd)            # the true end, at once, as the bridge now does
    tr.watch(HOLD_S + SETTLE_S)
    return int(round(cmd))


def end_then_stop(arm, out, label, start, end, sleep, now):
    """The far end at once; at release, wherever the jaws were last read."""
    tr = Trial(arm, out, label, sleep, now)
    tr.send(end)
    last = start
    while now() - tr.t0 < HOLD_S:
        v = tr.read()
        if isinstance(v, int) and v != -1:
            last = v
        sleep(POLL_S)
    tr.row('release', last)
    tr.send(last)
    tr.watch(HOLD_S + SETTLE_S)
    return last


def run(arm, sleep=time.sleep, now=time.monotonic, say=print):
    """All three ways, close then open each. Returns the rows."""
    out = []
    say('to 100 first (open), and a read')
    arm.set_gripper_value(100, SPEED, TYPE)
    sleep(2.0)
    pos = signed(arm.get_gripper_value(TYPE))
    say('  reads %r' % pos)
    for name in WAYS:
        for label, start, goal in ((name + ' close', 100, 0),
                                   (name + ' open', None, 100)):
            if start is None:
                start = signed(arm.get_gripper_value(TYPE))
                start = start if isinstance(start, int) else 0
            say('%s: from %s for %.1f s' % (label, start, HOLD_S))
            if name == 'end':
                end_then_stop(arm, out, label, start, goal, sleep, now)
            else:
                stream(arm, out, label, start, goal,
                       LEAD if name == 'lead' else 0, sleep, now,
                       kick=KICK if name == 'kick' else 0)
        say('  reset to 100')
        arm.set_gripper_value(100, SPEED, TYPE)
        sleep(2.0)
    return out


def summarize(rows, say=print):
    """Per trial: how far the jaws trailed, and how long they ran on."""
    trials = {}
    for t, label, kind, v in rows:
        trials.setdefault(label, []).append((t, kind, v))
    say('%-12s %8s %8s %10s %10s %8s' % ('trial', 'release', 'jaws@rel',
                                        'lag@rel', 'run-on s', 'final'))
    for label, rs in trials.items():
        rel = next((r for r in rs if r[1] == 'release'), None)
        reads = [(t, v) for t, k, v in rs if k == 'read' and isinstance(v, int) and v != -1]
        if rel is None or not reads:
            continue
        before = [v for t, v in reads if t <= rel[0]]
        at = before[-1] if before else None
        final = reads[-1][1]
        moved = [t for (t, v), (_, v0) in zip(reads[1:], reads) if v != v0]
        runon = (moved[-1] - rel[0]) if moved and moved[-1] > rel[0] else 0.0
        say('%-12s %8s %8s %10s %10.2f %8s' % (
            label, rel[2], at, (rel[2] - at) if at is not None else '-',
            runon, final))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('--host', required=True)
    p.add_argument('--port', type=int, default=9000)
    p.add_argument('--out', default='track.csv')
    p.add_argument('--speed', type=int, default=SPEED)
    p.add_argument('--lead', type=int, default=LEAD)
    p.add_argument('--kick', type=int, default=KICK)
    p.add_argument('--ways', default=','.join(WAYS),
                   help='any of stream, lead, kick, end')
    a = p.parse_args(argv)
    ways = tuple(w for w in a.ways.split(',') if w in ('stream', 'lead', 'kick', 'end'))
    globals().update(SPEED=max(1, min(100, a.speed)), LEAD=a.lead,
                     KICK=a.kick, WAYS=ways or WAYS)
    try:
        from pymycobot import MyCobot280Socket
    except ImportError:
        sys.exit('pymycobot is missing: run with ~/.venvs/mycobot/bin/python')
    arm = MyCobot280Socket(a.host, a.port)
    time.sleep(0.5)
    rows = run(arm)
    with open(a.out, 'w', newline='') as f:
        csv.writer(f).writerows([('t', 'trial', 'kind', 'value')] + rows)
    summarize(rows)
    print('wrote %s' % a.out)


if __name__ == '__main__':
    main()
