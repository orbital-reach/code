#!/usr/bin/env python3
"""
Decode a scripts/mycobot_bus_probe.py capture into servo-bus packets.

    python3 scripts/mycobot_bus_decode.py bus.txt [--packets]
    python3 scripts/mycobot_bus_decode.py tap.log --loads       # per servo
    python3 scripts/mycobot_bus_decode.py tap.log --status 2    # every poll

The received stream mixes the board's own replies (fe fe ... fa) with a
copy of the servo bus, which is Feetech's protocol: ff ff id len instr
params... checksum, checksum = ~(id + len + instr + params) & 0xff. This
splits the stream into both kinds by checksum and prints a summary of
packet types; --packets prints them in time order. servo_timeline() is the
part the analyses use: per servo, every command, every goal the board
wrote, and every position it polled.

--loads and --status read the rest of each status reply: load, voltage,
temperature, status bits, current (STATUS below). Added on 2026-10-13 to
find what a normal drive looks like on those fields, the first step towards
noticing that the arm has hit something - the bridge never reads while it
drives, so these polls are the only live record of the servos there is.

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


def received(rows):
    """Return the R lines of a capture as one list of (ms, byte)."""
    rx = []
    for kind, ms, data in rows:
        if kind == 'R':
            rx += [(ms, x) for x in data]
    return rx


def main(argv=None):
    """Print what the bus carried."""
    p = argparse.ArgumentParser()
    p.add_argument('path')
    p.add_argument('--packets', action='store_true')
    p.add_argument('--limit', type=int, default=400)
    p.add_argument('--loads', action='store_true',
                   help='per servo, the spread of every status field')
    p.add_argument('--status', type=int, metavar='SERVO',
                   help='every status reply from one servo, decoded')
    a = p.parse_args(argv)
    rows = load(a.path)
    rx = received(rows)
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
    if a.loads:
        print_loads(a.path)
    if a.status is not None:
        print_status(a.path, a.status, a.limit)


STEP_DEG = 360.0 / 4096.0

# THE STATUS REPLY. Before each command the board sync-reads 15 bytes from
# register 0x38 of servos 1-6 (ff ff fe 0a 82 38 0f 01 02 03 04 05 06 ..),
# and each servo answers ff ff id 11 err <15 bytes> checksum. The offsets
# are Feetech's STS layout; what was checked, against the real arm's
# 2026-10-01 captures (test_mycobot_bus_decode.py), is marked, and the
# 2026-10-13 normal drive (docs/mycobot-hardware.md section 14) is cited:
#
#   0-1    present position, counts      CHECKED: servos 1, 2, 3, 6 convert
#                                        to the board's own get_angles
#                                        reply in the same capture
#   2-3    present speed, steps/s        bit 15 means minus
#   4-5    load                          bit 10 means minus. At rest it is
#                                        0 on every servo inside its dead
#                                        zone - joints 2 and 3, which hold
#                                        the arm up, too - and 22 on the one
#                                        servo 9 counts from its target. So
#                                        it reads as the motor's drive, not
#                                        as force. Driving, it correlates
#                                        -0.96 to -0.99 with the gap (bytes
#                                        11-12 minus 0-1), 4-7 per count: it
#                                        says nothing the gap does not
#   6      voltage, 0.1 V                CHECKED: 12.2 12.3 12.2 7.6, what
#                                        get_servo_voltages() read 2026-09-30
#   7      temperature, deg C            29-42 at rest; under load servos 1
#                                        and 3 SEND single-poll spikes of up
#                                        to +70 (their checksum covers them)
#   8      asynchronous-write flag       not used
#   9      status bits                   0 in every capture, the drive too;
#                                        names are get_servo_status()'s order
#   10     moving flag                   servo_timeline has used it since
#                                        2026-10-07
#   11-12  goal position, counts         the board's last goal: equal in
#                                        73-89% of driving polls, within 3
#                                        counts at p95
#   13-14  current, as it behaves        bit 15 means minus. Rises with load,
#                                        a little more when the servo is
#                                        still than moving; always 0 on 6
#
# The err byte in front is the servo's own error report, kept beside them.
STATUS_BITS = ('voltage', 'sensor', 'temperature', 'current', 'angle',
               'overload')

# The servos whose status replies arrive intact on the Jetson's copy.
READABLE = (1, 2, 3, 6)

Status = collections.namedtuple(
    'Status',
    'error position speed load volts temp_c flags moving target current')


def signed(value, bit):
    """Read a Feetech sign-and-magnitude field: that bit set means minus."""
    mask = 1 << bit
    return -(value & ~mask) if value & mask else value


def is_status(b):
    """Return True for a packet shaped like a reply to the 15-byte poll."""
    return b[3] == 0x11 and len(b) == 21


def decode_status(b):
    """One whole status reply packet, ff ff to checksum, as a Status."""
    d = b[5:20]
    return Status(error=b[4],
                  position=d[0] | d[1] << 8,
                  speed=signed(d[2] | d[3] << 8, 15),
                  load=signed(d[4] | d[5] << 8, 10),
                  volts=d[6] / 10.0,
                  temp_c=d[7],
                  flags=d[9],
                  moving=d[10],
                  target=d[11] | d[12] << 8,
                  current=signed(d[13] | d[14] << 8, 15))


def flag_names(flags):
    """'overload,current' for the STATUS_BITS set in a status byte."""
    names = [n for i, n in enumerate(STATUS_BITS) if flags & (1 << i)]
    rest = flags & ~((1 << len(STATUS_BITS)) - 1)
    return ','.join(names + (['0x%02x' % rest] if rest else [])) or '-'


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
    rx = received(rows)
    out = []
    for kind, ms, data in rows:
        if kind == 'S' and len(data) == 18 and data[3] == 0x22:
            hi, lo = data[4 + 2 * (servo - 1)], data[5 + 2 * (servo - 1)]
            v = (hi << 8) | lo
            out.append((ms, 'cmd', ((v - 0x10000 if v & 0x8000 else v) / 100.0,
                                    data[16])))
    for ms, kind, f in servo_packets(rx, servo):
        if kind == 'status':
            f = (f.position, f.speed, f.moving)
        out.append((ms, kind, f))
    out.sort(key=lambda r: r[0])
    return out


def servo_packets(rx, servo):
    """
    One servo's part of the servo bus, in the order it arrived.

    Yields (ms, 'write', (goal counts, speed, acc)) for each 0x83 sync-write
    at address 0x29, and (ms, 'status', Status) for each intact reply to
    the poll. Corrupt packets are skipped, never guessed at.
    """
    for ms, kind, b in split(rx):
        if kind != 'servo':
            continue
        if b[2] == 0xfe and b[4] == 0x83 and b[5] == 0x29:
            per = b[6]
            body = b[7:-1]
            for k in range(0, len(body) - per, per + 1):
                if body[k] == servo:
                    f = body[k + 1:k + 1 + per]
                    yield ms, 'write', (f[1] | f[2] << 8, f[5] | f[6] << 8,
                                        f[0])
        elif b[2] == servo and is_status(b):
            yield ms, 'status', decode_status(b)


def servo_status(path, servo):
    """
    Every intact status reply from one servo, beside the board's last goal.

    Returns rows (ms, Status, goal): goal is the counts of the latest 0x83
    sync-write to this servo before the reply, None before the first one.
    goal - position is the gap the servo is closing, in its own counts, so
    no joint's zero or sign is needed to read it.
    """
    goal, out = None, []
    for ms, kind, f in servo_packets(received(load(path)), servo):
        if kind == 'write':
            goal = f[0]
        else:
            out.append((ms, f, goal))
    return out


def percentile(values, q):
    """Return the q-th fraction of a list, nearest rank; None if empty."""
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, int(q * len(s)))]


def print_loads(path):
    """
    Per servo, the spread of each status field over a whole capture.

    Servos 4 and 5 are left out. Their replies arrive corrupt on the
    Jetson's copy of the bus, and the few that pass an 8-bit checksum do so
    by chance: in the 2026-10-13 drive, 18 and 180 of about 6000 polls,
    reading 0-245 C. Temperature is shown as median/max because the servos
    themselves send single-poll spikes of up to +70 C under load (their own
    checksum covers them), so a range would show the spikes and nothing else.
    """
    print('\nservo  polls   |load| p50 p95 max  |current| max  volts       '
          'temp C   flags      |goal-pos| deg p95 max')
    print('                                                             '
          'p50/max')
    for servo in READABLE:
        rows = servo_status(path, servo)
        if not rows:
            continue
        loads = [abs(s.load) for _ms, s, _g in rows]
        gaps = [abs(g - s.position) * STEP_DEG for _ms, s, g in rows
                if g is not None]
        flagged = collections.Counter(
            (s.error, s.flags) for _ms, s, _g in rows if s.error or s.flags)
        volts = [s.volts for _ms, s, _g in rows]
        temps = [s.temp_c for _ms, s, _g in rows]
        print('%5d  %5d  %5d %3d %3d  %13d  %-10s  %-7s  %-9s  %s'
              % (servo, len(rows), percentile(loads, 0.5),
                 percentile(loads, 0.95), max(loads),
                 max(abs(s.current) for _ms, s, _g in rows),
                 '%.1f-%.1f' % (min(volts), max(volts)),
                 '%d/%d' % (percentile(temps, 0.5), max(temps)),
                 '%d polls' % sum(flagged.values()) if flagged else 'none',
                 '%.2f %.2f' % (percentile(gaps, 0.95), max(gaps))
                 if gaps else '(no goal written)'))
        for (err, flags), n in sorted(flagged.items()):
            print('         err 0x%02x flags %s: %d polls'
                  % (err, flag_names(flags), n))
    print('(servos 4 and 5 left out: corrupt on the Jetson. Volts should sit '
          'near 12.2-12.3 on servos 1-3 and 7.0-7.6 on 6, as '
          'get_servo_voltages() read on 2026-09-30; far from that, the '
          'offsets are wrong for this capture)')


def print_status(path, servo, limit):
    """Every status reply from one servo, one line each."""
    print('\n      ms   pos  goal  gap deg  speed   load  curr  volts  temp'
          '  mov  target  err  flags')
    for ms, s, g in servo_status(path, servo)[:limit]:
        print('%8.1f  %4d  %4s  %7s  %5d  %5d  %4d  %5.1f  %4d  %3d  %6d'
              '  %02x  %s'
              % (ms, s.position, '-' if g is None else g,
                 '-' if g is None else '%.2f' % ((g - s.position) * STEP_DEG),
                 s.speed, s.load, s.current, s.volts, s.temp_c, s.moving,
                 s.target, s.error, flag_names(s.flags)))


if __name__ == '__main__':
    main()
