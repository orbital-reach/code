#!/usr/bin/env python3
r"""
Send the arm's board single frames over raw serial and record every byte back.

    ssh er@192.168.0.184 '/usr/bin/python3 - --reads 200' \
        < scripts/mycobot_raw_serial.py

Runs ON THE JETSON, piped in over SSH, and writes nothing there - the same
rule as scripts/jetson_relay.py. The relay must be stopped first, because it
holds /dev/ttyTHS1.

WHY THIS EXISTS. Through the vendor relay, get_angles and set_fresh_mode(1)
go unanswered about half the time while limits, get_fresh_mode and
set_fresh_mode(0) are answered every time
(docs/mycobot-teleop-investigation.md, 2026-10-01). The relay's read()
discards any frame equal to the command it just sent, because the serial
line echoes - so either the board is not answering, or the relay is throwing
answers away. This takes the relay and pymycobot both out of the path and
prints what the board actually sends, with times, so the board settles it.

NOTHING HERE MOVES THE ARM. frame() refuses every opcode except four:
get_angles, get_fresh_mode and get_joint_min_angle, which only read, and
set_fresh_mode, which the bridge itself sets and restores on every launch.
The mode is read first, put back afterwards, and read again to prove it.
"""
import argparse
import sys
import time

import serial

GET_ANGLES = 0x20
SET_FRESH = 0x16
GET_FRESH = 0x17
GET_MIN = 0x4a
READ_ONLY_PLUS_FRESH = {GET_ANGLES: 'get_angles', GET_FRESH: 'get_fresh_mode',
                        GET_MIN: 'get_joint_min_angle',
                        SET_FRESH: 'set_fresh_mode'}


def frame(opcode, *data):
    """Build fe fe len opcode data... fa, for an allowed opcode only."""
    if opcode not in READ_ONLY_PLUS_FRESH:
        sys.exit('refusing opcode 0x%02x: not on this script\'s list'
                 % opcode)
    return bytes([0xfe, 0xfe, len(data) + 2, opcode] + list(data) + [0xfa])


def split_frames(buf):
    """Return (frames, junk): whole fe fe frames in order, and stray bytes."""
    frames, junk, i = [], 0, 0
    while i < len(buf):
        if buf[i:i + 2] == b'\xfe\xfe' and i + 2 < len(buf):
            total = 3 + buf[i + 2]
            candidate = buf[i:i + total]
            if len(candidate) == total and candidate[-1] == 0xfa:
                frames.append(bytes(candidate))
                i += total
                continue
        junk += 1
        i += 1
    return frames, junk


class Port:
    """The serial port, with one call that sends a frame and listens."""

    def __init__(self, device, baud):
        """Open non-blocking, and drop whatever was already waiting."""
        self.s = serial.Serial(device, baud, timeout=0)
        time.sleep(0.2)
        self.s.reset_input_buffer()

    def xfer(self, cmd, quiet_ms=40.0, cap_ms=600.0):
        """
        Send cmd; return [(ms, frame)] and a count of stray bytes.

        Listens until quiet_ms pass with no new byte after at least one frame
        that is NOT a copy of cmd, or until cap_ms. The cap is longer than the
        relay's 0.5 s wait on purpose: a reply the relay would have called
        missing, but which arrives late, shows up here with its time.
        """
        self.s.reset_input_buffer()
        t0 = time.monotonic()
        self.s.write(cmd)
        buf, stamps, last = bytearray(), [], None
        while True:
            now = time.monotonic()
            elapsed = (now - t0) * 1000.0
            if elapsed > cap_ms:
                break
            got = self.s.read(256)
            if got:
                for _ in got:
                    stamps.append(elapsed)
                buf += got
                last = now
            else:
                frames, _ = split_frames(bytes(buf))
                answered = any(f != cmd for f in frames)
                if answered and last is not None \
                        and (now - last) * 1000.0 > quiet_ms:
                    break
                time.sleep(0.0005)
        frames, junk = split_frames(bytes(buf))
        self.last_raw = (bytes(buf), stamps)
        # when each frame finished arriving, from the byte timestamps
        out, pos = [], 0
        data = bytes(buf)
        for f in frames:
            at = data.find(f, pos)
            end = at + len(f) - 1
            out.append((stamps[end] if end < len(stamps) else -1.0, f))
            pos = at + len(f)
        return out, junk


def hexs(b):
    """Bytes as the relay log prints them, minus the quotes."""
    return ' '.join('%02x' % x for x in b)


def classify(cmd, frames, junk):
    """One word for what came back, and the time of the real answer."""
    echoes = [ms for ms, f in frames if f == cmd]
    answers = [(ms, f) for ms, f in frames
               if f != cmd and len(f) > 3 and f[3] == cmd[3]]
    others = [f for ms, f in frames if f != cmd and (len(f) <= 3
                                                    or f[3] != cmd[3])]
    if answers:
        kind = 'echo+answer' if echoes else 'answer, no echo'
        when = answers[0][0]
    elif echoes:
        # Neutral on purpose. If the line echoes, one copy is the echo and
        # nothing answered; if it does not, one copy IS the answer - which
        # happens when an acknowledgement is byte for byte the command. The
        # get_angles captures show which kind of line this is.
        kind = 'one copy of cmd' if len(echoes) == 1 \
            else '%d copies of cmd' % len(echoes)
        # Two copies: the second can only be an answer, so time it.
        when = echoes[-1] if len(echoes) > 1 else None
    else:
        kind = 'nothing'
        when = None
    if others:
        kind += ' +%d other' % len(others)
    if junk:
        kind += ' +%d stray bytes' % junk
    return kind, when


def dump(raw, stamps):
    """Every byte that came back, 16 to a line, with when the line began."""
    for i in range(0, len(raw), 16):
        print('      %6.1fms  %s' % (stamps[i], hexs(raw[i:i + 16])))


def run(port, label, cmd, n, show, dumps=0):
    """Send cmd n times; print the first few raw, then a tally."""
    print('\n=== %s x%d   sent: %s' % (label, n, hexs(cmd)))
    tally, times = {}, []
    for k in range(n):
        frames, junk = port.xfer(cmd)
        kind, when = classify(cmd, frames, junk)
        tally[kind] = tally.get(kind, 0) + 1
        if when is not None:
            times.append(when)
        if k < show:
            print('  #%d  %-28s %s' % (
                k + 1, kind, ' | '.join('%.1fms: %s' % (ms, hexs(f))
                                        for ms, f in frames) or '-'))
        if k < dumps:
            dump(*port.last_raw)
        time.sleep(0.02)
    for kind, count in sorted(tally.items(), key=lambda kv: -kv[1]):
        print('  %-30s %4d of %d' % (kind, count, n))
    if times:
        times.sort()

        def pct(q):
            return times[int(round(q * (len(times) - 1)))]

        print('  answer arrived: min %.1f  p50 %.1f  p90 %.1f  max %.1f ms'
              % (times[0], pct(0.5), pct(0.9), times[-1]))
    return tally


def fresh_mode(port):
    """Read refresh mode from the board's own answer, or None."""
    frames, _ = port.xfer(frame(GET_FRESH))
    for _, f in frames:
        if len(f) == 6 and f[3] == GET_FRESH:
            return f[4]
    return None


def main():
    """Controls first, then get_angles, then set_fresh_mode both ways."""
    p = argparse.ArgumentParser()
    p.add_argument('--device', default='/dev/ttyTHS1')
    p.add_argument('--baud', type=int, default=1000000)
    p.add_argument('--reads', type=int, default=200)
    p.add_argument('--fresh-cycles', type=int, default=5)
    p.add_argument('--show', type=int, default=6,
                   help='print this many raw captures per test')
    p.add_argument('--dump', type=int, default=0,
                   help='hex-dump every byte of this many get_angles captures')
    a = p.parse_args()

    port = Port(a.device, a.baud)
    original = fresh_mode(port)
    print('refresh mode at start: %r' % original)
    if original not in (0, 1):
        sys.exit('could not read refresh mode; stopping before any change')

    run(port, 'get_fresh_mode (control)', frame(GET_FRESH), 20, a.show)
    run(port, 'get_joint_min_angle(1) (control)', frame(GET_MIN, 1), 20,
        a.show)
    run(port, 'get_angles', frame(GET_ANGLES), a.reads, a.show, a.dump)

    if a.fresh_cycles <= 0:
        print('\nrefresh mode not touched; board reports %r'
              % fresh_mode(port))
        return
    try:
        for mode in (1, 0):
            run(port, 'set_fresh_mode(%d)' % mode, frame(SET_FRESH, mode),
                a.fresh_cycles, a.show)
            print('  -> board reports refresh mode %r' % fresh_mode(port))
    finally:
        port.xfer(frame(SET_FRESH, original))
        final = fresh_mode(port)
        print('\nrefresh mode put back to %r; board now reports %r%s'
              % (original, final,
                 '' if final == original else '   *** NOT RESTORED ***'))


if __name__ == '__main__':
    main()
