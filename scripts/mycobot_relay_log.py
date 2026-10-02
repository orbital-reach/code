#!/usr/bin/env python3
"""
Decode a relay log into what every joint was told and where it ended up.

    python3 scripts/mycobot_relay_log.py relay.log

The relay's console log - what scripts/jetson_relay.py prints over SSH, and
what scripts/fake_mycobot_relay.py prints in a rehearsal - holds every
send_angles (0x22) the arm was sent and every get_angles (0x20) reply it gave,
as hex. That makes it the one record of ALL SIX joints through a run: the
bridge's trace keeps joint1 only, and a test script sees what it asked about.

It splits the commands into moves (a pause of over --gap seconds ends one) and
prints, per move, the commanded joints, each joint's encoder before and after,
and command minus encoder at the end. Times are on the relay's clock, which on
the Jetson is wrong (it has no internet, and said 2024-06-17 on 2026-10-02),
so only differences mean anything.

WHAT IT FOUND FIRST, 2026-10-02: in mycobot_joint_check.py's upright run,
"others" was 0.70-1.05 deg during the joint2 and joint3 moves and the script
could not say which joint. This showed joint4 - never commanded - moving WITH
the commanded joint each time, and resting at only two values, 9.31 leaned
back and 8.26 upright, against a command of 8.61 throughout.
"""
import argparse
import ast
import datetime
import sys

GET_ANGLES = 0x20
SEND_ANGLES = 0x22


def s16(hi, lo):
    """Signed big-endian 16-bit, in the board's 0.01 deg units, as deg."""
    v = (hi << 8) | lo
    return (v - 0x10000 if v & 0x8000 else v) / 100.0


def parse(lines):
    """Return (commands, reads): [(t, six deg, speed)], [(t, six deg)]."""
    cmds, reads = [], []
    for line in lines:
        if ' - INFO - ' not in line:
            continue
        stamp, _, rest = line.partition(' - INFO - ')
        kind, _, data = rest.partition(': ')
        try:
            t = datetime.datetime.strptime(stamp.strip(),
                                           '%Y-%m-%d %H:%M:%S,%f').timestamp()
            b = [int(x, 16) for x in ast.literal_eval(data.strip())]
        except (ValueError, SyntaxError):
            continue
        if len(b) < 5 or b[0] != 0xfe or b[1] != 0xfe:
            continue
        if kind == 'get command' and b[3] == SEND_ANGLES and len(b) >= 18:
            cmds.append((t, [s16(b[4 + 2 * i], b[5 + 2 * i])
                             for i in range(6)], b[16]))
        elif kind == 'return datas' and b[3] == GET_ANGLES and len(b) == 17:
            reads.append((t, [s16(b[4 + 2 * i], b[5 + 2 * i])
                              for i in range(6)]))
    return cmds, reads


def moves(cmds, reads, gap):
    """Group commands into moves; yield one summary dict per move."""
    if not cmds:
        return
    groups, cur = [], [cmds[0]]
    for c in cmds[1:]:
        if c[0] - cur[-1][0] > gap:
            groups.append(cur)
            cur = []
        cur.append(c)
    groups.append(cur)
    for k, g in enumerate(groups):
        first, last = g[0], g[-1]
        nxt = groups[k + 1][0][0] if k + 1 < len(groups) else float('inf')
        before = [r for r in reads if r[0] < first[0]]
        after = [r for r in reads if last[0] < r[0] < nxt]
        if not before or not after:
            continue
        pre, post = before[-1][1], after[-1][1]
        yield {
            't0': first[0], 't1': last[0], 'n': len(g),
            'moved': [i + 1 for i in range(6)
                      if abs(last[1][i] - first[1][i]) > 0.5],
            'cmd_first': first[1], 'cmd_last': last[1],
            'before': pre, 'after': post,
            'change': [q - p for p, q in zip(pre, post)],
            'error': [c - e for c, e in zip(last[1], post)],
        }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('log')
    p.add_argument('--gap', type=float, default=1.0,
                   help='seconds without a command that end a move')
    a = p.parse_args(argv)
    with open(a.log, errors='replace') as f:
        cmds, reads = parse(f)
    print('%d send_angles, %d get_angles replies' % (len(cmds), len(reads)))
    if not cmds:
        return 1
    t0 = min([cmds[0][0]] + [r[0] for r in reads[:1]])
    for m in moves(cmds, reads, a.gap):
        print('\nt=%6.1f-%6.1f s  %3d cmds  commanded joint(s) %s' % (
            m['t0'] - t0, m['t1'] - t0, m['n'], m['moved'] or 'none'))
        for name in ('before', 'after', 'change', 'error'):
            fmt = '%+7.2f' if name in ('change', 'error') else '%7.2f'
            label = {'error': 'cmd - encoder'}.get(name, 'encoder ' + name
                                                   if name != 'change'
                                                   else 'change')
            print('   %-15s %s' % (label, ' '.join(fmt % d for d in m[name])))
    return 0


if __name__ == '__main__':
    sys.exit(main())
