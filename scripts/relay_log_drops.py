#!/usr/bin/env python3
"""
List the requests the board left unanswered, and what came just before each.

    python3 scripts/relay_log_drops.py /tmp/arm_station_relay.log

Reads a saved relay log only; it talks to nothing. For every request it
finds the reply before it - which opcode, how many ms earlier - and whether
the request itself was answered (`return datas: []` is not). It prints each
unanswered one, then a table of every (reply before, request) pair, answered
over total, by the gap. A dropped request costs the bridge ~0.5 s with the
whole arm held, and pymycobot sends it again (up to three tries).

WHAT IT FOUND FIRST, 2026-10-16 (docs/gripper-handoff.md): one unanswered
request in ~7300 in a station session, a gripper command (0x67) sent 3 ms
after an ARM command's (0x22) reply. Lesson 54 of
docs/mycobot-teleop-investigation.md had the mirror image: requests just
after a gripper command's reply. Times are on the relay's clock, which on the
Jetson is wrong (it said 2024), so only differences mean anything.
"""
import argparse
import re
from collections import defaultdict
from datetime import datetime

LINE = re.compile(r'^(\S+ \S+) - INFO - (get command|return datas): \[(.*)\]')
NAMES = {0x20: 'get_angles', 0x22: 'send_angles', 0x52: 'set_servo_data',
         0x65: 'get_gripper', 0x66: 'set_gripper_state', 0x67: 'set_gripper',
         0x69: 'gripper_moving'}
BINS = [(0, 4), (4, 6), (6, 10), (10, 20), (20, None)]


def name(op):
    """Name an opcode, or give it in hex."""
    return NAMES.get(op, '0x%02x' % op)


def parse(lines):
    """(seconds, 'get command' or 'return datas', [bytes]) per frame line."""
    rows = []
    for line in lines:
        m = LINE.match(line)
        if not m:
            continue
        t = datetime.strptime(m.group(1), '%Y-%m-%d %H:%M:%S,%f').timestamp()
        body = [int(x.strip().strip("'"), 16)
                for x in m.group(3).split(',') if x.strip()]
        rows.append((t, m.group(2), body))
    return rows


def pairs(rows):
    """Map (op replied before, op requested) to [(gap ms, answered)]; and the drops."""
    seen = defaultdict(list)
    drops = []
    prev = None
    for i, (t, kind, body) in enumerate(rows):
        if kind == 'return datas':
            if len(body) >= 4:
                prev = (t, body[3])
            continue
        if len(body) < 4 or prev is None:
            continue
        op = body[3]
        nxt = rows[i + 1] if i + 1 < len(rows) else None
        answered = (nxt is not None and nxt[1] == 'return datas'
                    and len(nxt[2]) >= 4 and nxt[2][3] == op)
        gap = (t - prev[0]) * 1000.0
        seen[(prev[1], op)].append((gap, answered))
        if not answered:
            drops.append((t, prev[1], op, gap))
    return seen, drops


def main(argv=None):
    """Print the drops and the table."""
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('log')
    a = p.parse_args(argv)
    with open(a.log, errors='replace') as f:
        seen, drops = pairs(parse(f))
    print('unanswered requests: %d of %d'
          % (len(drops), sum(len(v) for v in seen.values())))
    for t, before, op, gap in drops:
        print('  %s  %s, %.0f ms after the reply to %s'
              % (datetime.fromtimestamp(t).strftime('%H:%M:%S.%f')[:-3],
                 name(op), gap, name(before)))
    print()
    print('%-17s %-17s %6s  answered/total by ms after that reply'
          % ('reply before', 'request', 'n'))
    for (before, op), got in sorted(seen.items(), key=lambda kv: -len(kv[1])):
        cells = []
        for lo, hi in BINS:
            sub = [ok for g, ok in got if g >= lo and (hi is None or g < hi)]
            if sub:
                label = '%d+' % lo if hi is None else '%d-%d' % (lo, hi)
                cells.append('%s:%d/%d' % (label, sum(sub), len(sub)))
        print('%-17s %-17s %6d  %s' % (name(before), name(op), len(got),
                                       '  '.join(cells)))


if __name__ == '__main__':
    main()
