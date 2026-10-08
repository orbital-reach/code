#!/usr/bin/env python3
"""
Decode a scripts/mycobot_bus_probe.py capture into servo-bus packets.

    python3 scripts/mycobot_bus_decode.py bus.txt [--packets] [--joint 1]

The received stream mixes the board's own replies (fe fe ... fa) with a
copy of the servo bus, which is Feetech's protocol: ff ff id len instr
params... checksum, checksum = ~(id + len + instr + params) & 0xff. This
splits the stream into both kinds by checksum and prints a summary of
packet types; --packets prints them in time order. servo_timeline() is the
part the analyses use: per servo, every command, every goal the board
wrote, and every position it polled.

Reads scripts/jetson_relay.py --tap captures as well, which record a whole
teleop run this way. Servos 4 and 5's status packets arrive corrupt on the
Jetson's copy of the bus, so only servos 1, 2, 3 and 6 have positions.
"""
import argparse
import collections


def load(path):
    """Return [(kind, ms, bytes)] for S and R lines."""
    out = []
    with open(path) as f:
        for line in f:
            parts = line.split()
            if len(parts) == 3 and parts[0] in ('S', 'R'):
                out.append((parts[0], float(parts[1]), bytes.fromhex(parts[2])))
            elif line.startswith('#'):
                out.append(('#', None, line.strip()))
    return out


def split(stream):
    """
    Walk a byte list of (ms, byte); yield (ms, kind, packet).

    kind 'servo' for a checksummed ff ff packet, 'board' for fe fe .. fa,
    'junk' for a run of bytes neither explains.
    """
    i, n = 0, len(stream)
    junk_start, junk = None, []
    while i < n:
        b = [x[1] for x in stream[i:i + 4]]
        took = 0
        if len(b) >= 4 and b[0] == 0xff and b[1] == 0xff and b[2] != 0xff:
            ln = b[3]
            end = i + 4 + ln
            if 2 <= ln <= 64 and end <= n:
                pkt = [x[1] for x in stream[i:end]]
                if (~sum(pkt[2:-1])) & 0xff == pkt[-1]:
                    took = end - i
                    kind = 'servo'
        if not took and len(b) >= 3 and b[0] == 0xfe and b[1] == 0xfe:
            ln = b[2]
            end = i + 3 + ln
            if 2 <= ln <= 64 and end <= n and stream[end - 1][1] == 0xfa:
                took = end - i
                kind = 'board'
        if took:
            if junk:
                yield junk_start, 'junk', bytes(junk)
                junk = []
            yield stream[i + took - 1][0], kind, \
                bytes(x[1] for x in stream[i:i + took])
            i += took
        else:
            if not junk:
                junk_start = stream[i][0]
            junk.append(stream[i][1])
            i += 1
    if junk:
        yield junk_start, 'junk', bytes(junk)


def main():
    """Print what the bus carried."""
    p = argparse.ArgumentParser()
    p.add_argument('path')
    p.add_argument('--packets', action='store_true')
    p.add_argument('--limit', type=int, default=400)
    a = p.parse_args()
    rows = load(a.path)
    rx = []
    for kind, ms, data in rows:
        if kind == 'R':
            rx += [(ms, x) for x in data]
    sent = [(ms, d) for k, ms, d in rows if k == 'S']
    pk = list(split(rx))
    types = collections.Counter()
    for ms, kind, b in pk:
        if kind == 'servo':
            types[('servo', b[2], b[4])] += 1
        elif kind == 'board':
            types[('board', b[3])] += 1
        else:
            types[('junk', len(b))] += 1
    print('sent %d frames; received %d bytes in %d packets'
          % (len(sent), len(rx), len(pk)))
    for k, v in sorted(types.items(), key=lambda kv: -kv[1])[:40]:
        print('  %-22s %d' % (k, v))
    if a.packets:
        events = [(ms, 'S', d) for ms, d in sent] + \
                 [(ms, k, b) for ms, k, b in pk]
        events.sort(key=lambda e: e[0])
        for ms, k, b in events[:a.limit]:
            print('%9.2f %-5s %s' % (ms, k, b.hex(' ')))
        for kind, ms, data in rows:
            if kind == '#':
                print(data)


STEP_DEG = 360.0 / 4096.0


def servo_timeline(path, servo):
    """
    Commands, sync-writes and status packets for one servo, in time order.

    Returns rows (ms, kind, fields): 'cmd' with the commanded degrees for
    this joint, 'write' with (goal counts, speed, acc) from each 0x83
    sync-write at address 0x29, 'status' with (present counts, signed
    present speed, moving flag) from each reply to the 0x82 sync read of
    0x38. Corrupt packets are skipped, never guessed at.
    """
    rows = load(path)
    rx = []
    for kind, ms, data in rows:
        if kind == 'R':
            rx += [(ms, x) for x in data]
    out = []
    for kind, ms, data in rows:
        if kind == 'S' and len(data) == 18 and data[3] == 0x22:
            hi, lo = data[4 + 2 * (servo - 1)], data[5 + 2 * (servo - 1)]
            v = (hi << 8) | lo
            out.append((ms, 'cmd', ((v - 0x10000 if v & 0x8000 else v) / 100.0,
                                    data[16])))
    for ms, kind, b in split(rx):
        if kind != 'servo':
            continue
        if b[2] == 0xfe and b[4] == 0x83 and b[5] == 0x29:
            per = b[6]
            body = b[7:-1]
            for k in range(0, len(body) - per, per + 1):
                if body[k] == servo:
                    f = body[k + 1:k + 1 + per]
                    out.append((ms, 'write', (f[1] | f[2] << 8, f[5] | f[6] << 8,
                                              f[0])))
        elif b[2] == servo and b[3] == 0x11 and len(b) == 21:
            d = b[5:20]
            spd = d[2] | d[3] << 8
            spd = -(spd & 0x7fff) if spd & 0x8000 else spd
            out.append((ms, 'status', (d[0] | d[1] << 8, spd, d[10])))
    out.sort(key=lambda r: r[0])
    return out


if __name__ == '__main__':
    main()
