#!/usr/bin/env python3
r"""
Move one joint a little and record every byte the arm's serial port carries.

    ssh er@192.168.0.184 '/usr/bin/python3 - --joint 1 --deg 4 --mode stream' \
        < scripts/mycobot_bus_probe.py > bus.txt
    python3 scripts/mycobot_bus_decode.py bus.txt

Runs ON THE JETSON, piped in over SSH, and writes nothing there - the same
rule as scripts/jetson_relay.py. The relay must be stopped first: this opens
/dev/ttyTHS1 itself.

WHY. /dev/ttyTHS1 carries a copy of the servo bus as well as the board's
replies (docs/mycobot-teleop-investigation.md, "the board answers every
read"). The relay throws those bytes away. If the board talks to the servos
while the arm moves, they are the only record of what each servo was told
and where it was, taken without the get_angles reads that stall during
motion.

THIS MOVES THE ARM. One joint, by at most MAX_DEG, from wherever it stands,
and back. --mode single sends one send_angles out and one back. --mode stream
sends what the bridge sends while a key is held: a step every 1/--rate s at
--degps. --lead aims a streamed goal that far ahead of the path, as
mycobot_bridge's LEAD_DEG does. Refresh mode is set to 1 as the bridge does,
read back, and the original put back at the end.

--goto 2=-20,3=-50,4=-20 instead streams every joint in a straight line to
those angles (unnamed joints stay put), all arriving together, the furthest
at --degps. It refuses a goal within GOTO_MARGIN of a firmware stop, a joint
travelling over GOTO_MAX_DEG, or a speed over GOTO_MAX_DEGPS. Used on
2026-10-07 to take the arm out of its upright pose, where teleop cannot be
smooth, and back. Run it only with the control stack down: a running
cartesian_teleop would still hold the old pose and drive back to it.

Output, one line each: "S <ms> <hex>" for a frame sent, "R <ms> <hex>" for a
chunk received, "#" for commentary. Times are ms since the start.
"""
import argparse
import sys
import time

import serial

GET_ANGLES = 0x20
SEND_ANGLES = 0x22
SET_FRESH = 0x16
GET_FRESH = 0x17
MAX_DEG = 15.0
MAX_SPEED = 40
# --goto: the firmware's own limits read off this arm on 2026-09-30, the
# same table as mycobot_bridge.KNOWN_LIMITS_DEG, kept GOTO_MARGIN inside;
# no joint travels further than GOTO_MAX_DEG, or faster than GOTO_MAX_DEGPS.
KNOWN_LIMITS_DEG = [(-168.0, 168.0), (-140.0, 140.0), (-150.0, 150.0),
                    (-150.0, 150.0), (-155.0, 160.0), (-180.0, 180.0)]
GOTO_MARGIN = 5.0
GOTO_MAX_DEG = 90.0
GOTO_MAX_DEGPS = 10.0


def parse_goto(text, start):
    """'2=-20,3=-50' -> six absolute goals; unnamed joints keep `start`."""
    goal = list(start)
    for item in text.split(','):
        j, _, v = item.partition('=')
        j = int(j)
        if not 1 <= j <= 6:
            raise ValueError('joint %d' % j)
        goal[j - 1] = float(v)
    return goal


def check_goto(start, goal, degps):
    """Return None if the move is allowed, else why not."""
    if not 0.0 < degps <= GOTO_MAX_DEGPS:
        return 'speed must be 0-%g deg/s' % GOTO_MAX_DEGPS
    for i, (a, b) in enumerate(zip(start, goal)):
        lo, hi = KNOWN_LIMITS_DEG[i]
        if not lo + GOTO_MARGIN <= b <= hi - GOTO_MARGIN:
            return 'joint%d goal %.1f is within %g deg of its stop' % (
                i + 1, b, GOTO_MARGIN)
        if abs(b - a) > GOTO_MAX_DEG:
            return 'joint%d would travel %.1f deg, over %g' % (
                i + 1, abs(b - a), GOTO_MAX_DEG)
    return None


def plan_goto(start, goal, degps, rate):
    """
    Poses to send, one per 1/rate s, ending exactly on goal.

    Every joint moves in a straight line and all arrive together, so the
    joint with furthest to go moves at degps and the rest slower - the way a
    slow teleop move looks, not one joint after another.
    """
    far = max(abs(b - a) for a, b in zip(start, goal))
    n = max(1, int(-(-far * rate // degps)))
    poses = [[a + (b - a) * k / n for a, b in zip(start, goal)]
             for k in range(1, n)]
    return poses + [list(goal)]


def frame(opcode, data=()):
    """Build a board frame: fe fe len opcode data... fa."""
    return bytes([0xfe, 0xfe, len(data) + 2, opcode] + list(data) + [0xfa])


def angles_frame(deg, speed):
    """send_angles, as pymycobot builds it: int(deg*100), big-endian s16."""
    data = []
    for d in deg:
        v = int(d * 100) & 0xffff
        data += [v >> 8, v & 0xff]
    return frame(SEND_ANGLES, data + [speed])


def find(buf, opcode):
    """First complete fe fe frame with this opcode in buf, or None."""
    i = buf.find(b'\xfe\xfe')
    while i != -1:
        if i + 3 < len(buf):
            n = buf[i + 2]
            end = i + 3 + n
            if 2 <= n <= 64 and end <= len(buf) and buf[i + 3] == opcode \
                    and buf[end - 1] == 0xfa:
                return bytes(buf[i:end])
        i = buf.find(b'\xfe\xfe', i + 1)
    return None


class Bus:
    """The port, with every byte in and out logged against one clock."""

    def __init__(self, dev, baud):
        """Open non-blocking and start the clock."""
        self.s = serial.Serial(dev, baud, timeout=0)
        time.sleep(0.1)
        self.s.reset_input_buffer()
        self.t0 = time.monotonic()

    def ms(self):
        """Milliseconds since start."""
        return (time.monotonic() - self.t0) * 1000.0

    def send(self, f):
        """Write a frame and log it."""
        print('S %.2f %s' % (self.ms(), f.hex()))
        self.s.write(f)

    def pump(self, until_ms, want=None, buf=None):
        """Log every chunk until until_ms; return a reply to want if seen."""
        got = None
        while self.ms() < until_ms:
            b = self.s.read(4096)
            if b:
                print('R %.2f %s' % (self.ms(), b.hex()))
                if buf is not None and want is not None and got is None:
                    buf += b
                    got = find(buf, want)
            else:
                time.sleep(0.0003)
        return got

    def ask(self, f, opcode, wait_ms=300.0):
        """Send f, pump until its reply arrives or wait_ms passes."""
        self.send(f)
        buf = bytearray()
        end = self.ms() + wait_ms
        while self.ms() < end:
            b = self.s.read(4096)
            if b:
                print('R %.2f %s' % (self.ms(), b.hex()))
                buf += b
                r = find(buf, opcode)
                if r is not None:
                    return r
            else:
                time.sleep(0.0003)
        return None


def s16(hi, lo):
    """Signed 16-bit big-endian."""
    v = (hi << 8) | lo
    return v - 0x10000 if v & 0x8000 else v


def read_angles(bus):
    """Six angles in degrees, or None."""
    r = bus.ask(frame(GET_ANGLES), GET_ANGLES)
    if r is None or len(r) != 17:
        return None
    return [s16(r[4 + 2 * i], r[5 + 2 * i]) / 100.0 for i in range(6)]


def read_fresh(bus):
    """Refresh mode 0 or 1, or None."""
    r = bus.ask(frame(GET_FRESH), GET_FRESH)
    return r[4] if r is not None and len(r) == 6 else None


def main():
    """Read, move out and back, put refresh mode back."""
    p = argparse.ArgumentParser()
    p.add_argument('--device', default='/dev/ttyTHS1')
    p.add_argument('--baud', type=int, default=1000000)
    p.add_argument('--joint', type=int, default=1)
    p.add_argument('--deg', type=float, default=4.0)
    p.add_argument('--speed', type=int, default=20)
    p.add_argument('--mode', choices=('single', 'stream'), default='single')
    p.add_argument('--rate', type=float, default=25.0)
    p.add_argument('--degps', type=float, default=7.0)
    p.add_argument('--hold-ms', type=float, default=1500.0)
    p.add_argument('--fresh', type=int, choices=(0, 1), default=1)
    p.add_argument('--goto', metavar='J=DEG,...',
                   help='instead of a test move, stream to these '
                        'absolute joint angles (others unchanged) at '
                        '--degps, e.g. 2=-20,3=-50,4=-20')
    p.add_argument('--lead', type=float, default=0.0,
                   help='stream mode: aim this many degrees AHEAD of the '
                        'path in the direction of motion, then send the '
                        'true goal once the leg ends (stiction lead)')
    p.add_argument('--legs', type=int, default=2,
                   help='out-and-back legs; 2 = out, back')
    a = p.parse_args()
    if abs(a.lead) > 3.0:
        sys.exit('refusing: |lead| <= 3 deg')
    if not 1 <= a.joint <= 6 or abs(a.deg) > MAX_DEG \
            or not 1 <= a.speed <= MAX_SPEED:
        sys.exit('refusing: joint 1-6, |deg| <= %g, speed 1-%d'
                 % (MAX_DEG, MAX_SPEED))

    bus = Bus(a.device, a.baud)
    start = None
    for _ in range(5):
        start = read_angles(bus)
        if start:
            break
    if not start:
        sys.exit('# no pose read; nothing commanded')
    print('# start pose %s' % ' '.join('%.2f' % d for d in start))
    old = read_fresh(bus)
    print('# refresh mode was %r' % old)
    if old not in (0, 1):
        sys.exit('# could not read refresh mode; nothing commanded')
    bus.ask(frame(SET_FRESH, [a.fresh]), SET_FRESH)
    print('# refresh mode now %r' % read_fresh(bus))
    j = a.joint - 1
    if a.goto:
        goal = parse_goto(a.goto, start)
        why = check_goto(start, goal, a.degps)
        if why:
            bus.ask(frame(SET_FRESH, [old]), SET_FRESH)
            sys.exit('# refusing --goto: %s; nothing commanded' % why)
        print('# goto %s at %.1f deg/s'
              % (' '.join('%.2f' % d for d in goal), a.degps))
    try:
        if a.goto:
            period = 1000.0 / a.rate
            nxt = bus.ms()
            for pose in plan_goto(start, goal, a.degps, a.rate):
                bus.send(angles_frame(pose, a.speed))
                nxt += period
                bus.pump(nxt)
            bus.pump(bus.ms() + a.hold_ms)
            return
        here = list(start)
        for leg in range(a.legs):
            sign = 1.0 if leg % 2 == 0 else -1.0
            goal = start[j] + (a.deg if sign > 0 else 0.0)
            print('# leg %d: joint%d %.2f -> %.2f (%s)'
                  % (leg + 1, a.joint, here[j], goal, a.mode))
            if a.mode == 'single':
                here[j] = goal
                bus.send(angles_frame(here, a.speed))
                bus.pump(bus.ms() + a.hold_ms)
            else:
                period = 1000.0 / a.rate
                step = a.degps / a.rate
                nxt = bus.ms()
                while abs(here[j] - goal) > 1e-6:
                    d = goal - here[j]
                    here[j] += max(-step, min(step, d))
                    aim = list(here)
                    if abs(here[j] - goal) > 1e-6:
                        aim[j] += a.lead * (1.0 if d > 0 else -1.0)
                    bus.send(angles_frame(aim, a.speed))
                    nxt += period
                    bus.pump(nxt)
                bus.pump(bus.ms() + a.hold_ms)
    finally:
        r = None
        for _ in range(3):
            bus.ask(frame(SET_FRESH, [old]), SET_FRESH)
            r = read_fresh(bus)
            if r == old:
                break
        print('# refresh mode put back to %r, reads %r' % (old, r))
        end = read_angles(bus)
        shown = ' '.join('%.2f' % d for d in end) if end else None
        print('# end pose %s' % shown)


if __name__ == '__main__':
    main()
