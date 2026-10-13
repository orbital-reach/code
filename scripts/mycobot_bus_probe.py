#!/usr/bin/env python3
r"""
Move one joint a little and record every byte the arm's serial port carries.

    ssh er@192.168.50.2 '/usr/bin/python3 - --joint 1 --deg 4 --mode stream \
        --pose 3,-20,-50,-20,5,102' < scripts/mycobot_bus_probe.py > bus.txt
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

--joint 1,2,3 streams several joints at once, each out by --deg and back,
each at its own --degps and --lead if those are lists ("7,1.5,1.5"; one
value is used for all). Added on 2026-10-08 to ask whether a joint behaves
worse when others move with it, at the same speed, than alone. --dither A
adds +-A deg to each moving joint's goal, flipping every --dither-writes
writes, a classic remedy for stick-slip: keep the joint out of static
friction.

--goto 2=-20,3=-50,4=-20 instead streams every joint in a straight line to
those angles (unnamed joints stay put), all arriving together, the furthest
at --degps. It refuses a goal within GOTO_MARGIN of a firmware stop, a joint
travelling over GOTO_MAX_DEG, or a speed over GOTO_MAX_DEGPS. Used on
2026-10-07 to take the arm out of its upright pose, where teleop cannot be
smooth, and back. Run it only with the control stack down: a running
cartesian_teleop would still hold the old pose and drive back to it.

--read SERVO:ADDR:BYTES asks the BOARD for one servo register (repeat for
more), as pymycobot's get_servo_data does; BYTES 2 for a two-byte one, such
as 69, current. --rest-reads K reads them K times at rest, before anything
is commanded; with --legs 0 the run ends there, having commanded nothing and
left refresh mode alone. --read-every N reads one of them after every N
writes of a streamed leg, timing it: added on 2026-10-13 to ask whether the
board answers a register read while the arm moves, or stalls the link as it
does for get_angles (docs/mycobot-hardware.md section 14, joint 2). Each read
prints "# read <servo>:<addr> <ms taken> <value or None>".

Output, one line each: "S <ms> <hex>" for a frame sent, "R <ms> <hex>" for a
chunk received, "#" for commentary. Times are ms since the start.
"""
import argparse
import signal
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
# --pose: how far, deg, any joint may stand from the reference pose before
# a run refuses to start.
#
# WHY A REFERENCE AT ALL (2026-10-08). Every run used to start from the
# pose it MEASURED, and command every joint there - including the ones it
# was not testing. A joint carrying gravity rests a little below its goal,
# so each run re-commanded it a little lower, and the next run read that
# and went lower again. From the ready pose, about 90 runs ratcheted joint2
# from -20 to -78 deg and joint4 from -21 to -52, until the operator saw
# the arm nearly touching the table. The earlier sweeps ran near upright,
# where joint2 carries almost nothing, so it never showed. Now every run
# commands the same fixed pose, and a drifted arm is refused, not followed.
POSE_TOLERANCE_DEG = 3.0
# --dither: the largest +- offset allowed, deg. Below the ~1.2 deg the
# servos need before they move at all, so on its own it cannot start a move.
MAX_DITHER_DEG = 1.0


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


# --tune: a joint's servo tuning, swept. Names -> servo registers (the layout
# scripts/mycobot_servo_params.py reads), caps well inside its WRITABLE, and
# the values the sweep insists on finding before it writes anything - what
# the arm runs now, which the sweep also puts back: the factory table, except
# joint1 P 40 D 64 and joint2 D 64, set on 2026-10-08 for the operator to
# drive (docs/mycobot-hardware.md section 1, rows 13 and 14). D 100 on joints
# 1 and 3 (rows 16 and 17) was driven twice that day and undone both times. When those rows
# are undone or kept differently, this must follow, or the sweep refuses -
# which is the point: it only writes over values it can name.
#
# D's cap: 50, then 64 on 2026-10-08 for joints 2 and 3's factory D 8, then
# 100 the same day, because D 64 - the top of that range - was the best on
# joints 1 and 2. 100 is also mycobot_servo_params.py's WRITABLE limit.
SET_SERVO_DATA = 0x52
GET_SERVO_DATA = 0x53
TUNE_REGS = {'P': (21,), 'D': (22,), 'I': (23,), 'F': (24,), 'DZ': (26, 27)}
TUNE_CAPS = {'P': (1, 50), 'D': (0, 100), 'I': (0, 3), 'F': (0, 30),
             'DZ': (1, 10)}
TUNE_EXPECTED = {
    1: {21: 40, 22: 64, 23: 0, 24: 0, 26: 3, 27: 3},
    2: {21: 32, 22: 64, 23: 0, 24: 0, 26: 3, 27: 3},
    3: {21: 32, 22: 8, 23: 0, 24: 0, 26: 3, 27: 3},
    6: {21: 25, 22: 25, 23: 0, 24: 0, 26: 3, 27: 3},
}
# Hunting, while the joint is told to hold still: this many reversals of at
# least HUNT_DEG between 10 Hz polls.
HUNT_REVERSALS = 3
HUNT_DEG = 0.15


def parse_tune(text):
    """'base;P=25;P=25,D=8' -> [(label, {register: value})], within the caps."""
    configs = []
    for part in text.split(';'):
        part = part.strip()
        cfg = {}
        if part and part != 'base':
            for item in part.split(','):
                name, _, v = item.partition('=')
                name = name.strip().upper()
                if name not in TUNE_REGS:
                    raise ValueError('unknown setting %r' % name)
                v = int(v)
                lo, hi = TUNE_CAPS[name]
                if not lo <= v <= hi:
                    raise ValueError('%s=%d is outside %d-%d' % (name, v, lo, hi))
                for reg in TUNE_REGS[name]:
                    cfg[reg] = v
        configs.append((part or 'base', cfg))
    return configs


def hunts(angles):
    """Report whether a held joint's polled angles reverse like hunting."""
    moves = [b - a for a, b in zip(angles, angles[1:]) if abs(b - a) >= HUNT_DEG]
    flips = sum(1 for a, b in zip(moves, moves[1:]) if (a > 0) != (b > 0))
    return flips >= HUNT_REVERSALS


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


def get_servo(bus, joint, reg):
    """One servo register, or None. The reply's data bytes, big-endian."""
    r = bus.ask(frame(GET_SERVO_DATA, [joint, reg]), GET_SERVO_DATA)
    if r is None or len(r) < 5:
        return None
    data = r[4:-1]
    if not 1 <= len(data) <= 2:
        return None
    return data[0] if len(data) == 1 else (data[0] << 8) | data[1]


def set_servo(bus, joint, regs):
    """Write each register that differs, then prove every one by reading."""
    for reg, v in sorted(regs.items()):
        for _ in range(3):
            if get_servo(bus, joint, reg) == v:
                break
            bus.send(frame(SET_SERVO_DATA, [joint, reg, v]))
            bus.pump(bus.ms() + 80.0)
    got = {reg: get_servo(bus, joint, reg) for reg in regs}
    return got == regs, got


def hold_watch(bus, j, ms):
    """Poll joint j's angle at ~10 Hz for ms; return the angles seen."""
    out, end = [], bus.ms() + ms
    while bus.ms() < end:
        nxt = bus.ms() + 100.0
        pose = read_angles(bus)
        if pose:
            out.append(pose[j])
        bus.pump(nxt)
    return out


def per_joint(text, n):
    """'7' or '7,1.5,1.5' -> n floats; one value is used for every joint."""
    vals = [float(x) for x in text.split(',')]
    if len(vals) == 1:
        vals = vals * n
    if len(vals) != n:
        raise ValueError('%d values for %d joints' % (len(vals), n))
    return vals


def parse_read(text):
    """
    '2:69:1' -> (2, 69, 1): servo 1-6, address 0-127, 1 or 2 bytes.

    'angles' -> ('angles',): a get_angles, the read known to stall while the
    arm moves (mycobot_bridge's SETTLE_S) - the control for the others.
    BYTES 2 is sent as pymycobot sends it, but this board ignores it: it
    reads one byte, the low one (2026-10-13), so read each byte instead.
    """
    if text == 'angles':
        return ('angles',)
    servo, addr, nbytes = (int(x) for x in text.split(':'))
    if not (1 <= servo <= 6 and 0 <= addr <= 127 and nbytes in (1, 2)):
        raise ValueError('--read %s' % text)
    return servo, addr, nbytes


def timed_read(bus, read, wait_ms=700.0):
    """
    Ask the board for one register; print and return (ms taken, value).

    Waits longer than pymycobot's 0.5 s, so a stall shows as its real
    length rather than as the library giving up. A two-byte value is big
    endian, as get_servo() reads it, and carries its sign in bit 15.
    """
    if read == ('angles',):
        started = bus.ms()
        r = bus.ask(frame(GET_ANGLES), GET_ANGLES, wait_ms)
        took = bus.ms() - started
        ok = r is not None and len(r) == 17
        print('# read angles %.1f %s' % (took, 'ok' if ok else None))
        return took, (1 if ok else None)
    servo, addr, nbytes = read
    data = [servo, addr] + ([1] if nbytes == 2 else [])
    started = bus.ms()
    r = bus.ask(frame(GET_SERVO_DATA, data), GET_SERVO_DATA, wait_ms)
    took = bus.ms() - started
    value = None
    if r is not None and len(r) >= 5:
        body = r[4:-1]
        if len(body) == 1:
            value = body[0]
        elif len(body) == 2:
            value = (body[0] << 8) | body[1]
            value = -(value & 0x7fff) if value & 0x8000 else value
    print('# read %d:%d %.1f %s' % (servo, addr, took, value))
    return took, value


def rest_reads(bus, reads, count):
    """Read each register `count` times with nothing moving; summarise."""
    for read in reads:
        times, values = [], []
        for _ in range(count):
            took, value = timed_read(bus, read)
            times.append(took)
            if value is not None:
                values.append(value)
        times.sort()
        print('# rest %s - %d of %d answered; ms p50 %.1f p95 %.1f max %.1f;'
              ' values %s..%s'
              % (':'.join(str(x) for x in read[:2]), len(values), count,
                 times[len(times) // 2],
                 times[int(0.95 * len(times))], times[-1],
                 min(values) if values else '-',
                 max(values) if values else '-'))


def stream_leg(bus, a, here, goals, joints, degps, leads):
    """
    Stream every joint in `joints` from `here` to `goals`; return the pose.

    One send_angles every 1/--rate s, each joint stepping at its own speed,
    so a slow joint is still moving after a fast one has arrived. While a
    joint moves its goal is aimed its lead ahead, plus the dither, which
    flips sign every --dither-writes writes; the write that reaches the goal
    carries neither, as the bridge's final write does not.
    """
    here = list(here)
    period = 1000.0 / a.rate
    nxt = bus.ms()
    k = 0
    while any(abs(here[j] - goals[j]) > 1e-6 for j in joints):
        aim = list(here)
        flip = 1.0 if (k // a.dither_writes) % 2 == 0 else -1.0
        for j, v, lead in zip(joints, degps, leads):
            d = goals[j] - here[j]
            step = v / a.rate
            here[j] += max(-step, min(step, d))
            aim[j] = here[j]
            if abs(here[j] - goals[j]) > 1e-6:
                aim[j] += lead * (1.0 if d > 0 else -1.0) + a.dither * flip
        bus.send(angles_frame(aim, a.speed))
        k += 1
        if a.read_every and a.reads and k % a.read_every == 0:
            timed_read(bus, a.reads[(k // a.read_every) % len(a.reads)])
        nxt += period
        bus.pump(nxt)
    return here


def tune_sweep(bus, a, j, lead, ref):
    """
    Run every --tune setting on joint j+1; restore what was found, always.

    Each setting is whole: a register it does not name goes back to the
    value found at the start, so nothing leaks from one setting into the
    next. Each one streams the joint out --deg and back at every --speeds
    value, aimed `lead` deg ahead as the bridge aims it, holding --hold-ms
    after each leg while polling for hunting. Every leg starts from `ref`,
    the --pose, never from a fresh reading - see POSE_TOLERANCE_DEG.
    """
    configs = parse_tune(a.tune)
    expected = TUNE_EXPECTED.get(j + 1)
    if expected is None:
        print('# refusing --tune: joints %s only; nothing written'
              % sorted(TUNE_EXPECTED))
        return
    found = {reg: get_servo(bus, j + 1, reg) for reg in expected}
    print('# servo settings found: %s' % found)
    if found != expected:
        print('# refusing --tune: joint%d must read %s first; nothing '
              'written' % (j + 1, expected))
        return
    speeds = [float(x) for x in a.speeds.split(',')]
    try:
        for label, cfg in configs:
            want = dict(found)
            want.update(cfg)
            ok, got = set_servo(bus, j + 1, want)
            flag = '' if ok else ' NOT SET'
            print('# config %s %s t=%.1f%s' % (label, want, bus.ms(), flag))
            if not ok:
                continue
            origin = list(ref)
            hunting = False
            for degps in speeds:
                for sign in (1.0, -1.0):
                    here = list(origin)
                    if sign < 0:
                        here[j] = origin[j] + a.deg
                    goal = origin[j] + (a.deg if sign > 0 else 0.0)
                    print('# leg %s %.1f %+d t=%.1f'
                          % (label, degps, int(sign), bus.ms()))
                    period, step = 1000.0 / a.rate, degps / a.rate
                    nxt = bus.ms()
                    while abs(here[j] - goal) > 1e-6:
                        d = goal - here[j]
                        here[j] += max(-step, min(step, d))
                        aim = list(here)
                        if abs(here[j] - goal) > 1e-6:
                            aim[j] += lead * (1.0 if d > 0 else -1.0)
                        bus.send(angles_frame(aim, a.speed))
                        nxt += period
                        bus.pump(nxt)
                    print('# hold %s t=%.1f' % (label, bus.ms()))
                    held = hold_watch(bus, j, a.hold_ms)
                    print('# held %s %s' % (label, ' '.join(
                        '%.2f' % x for x in held)))
                    if hunts(held):
                        hunting = True
                        print('# HUNTING %s - putting the found values back'
                              % label)
                        set_servo(bus, j + 1, found)
                        break
                if hunting:
                    break
    finally:
        # Runs on a hang-up too: main() turns SIGHUP and SIGTERM into an
        # exception for exactly this. The print may meet a closed pipe once
        # the ssh session is gone; the write above it must not depend on it.
        ok, got = set_servo(bus, j + 1, found)
        try:
            print('# servo settings put back to %s, read back %s%s'
                  % (found, got, '' if ok else '   *** NOT RESTORED ***'))
            sys.stdout.flush()
        except (BrokenPipeError, OSError):
            pass


def main():
    """Read, move out and back, put refresh mode back."""
    p = argparse.ArgumentParser()
    p.add_argument('--device', default='/dev/ttyTHS1')
    p.add_argument('--baud', type=int, default=1000000)
    p.add_argument('--joint', default='1',
                   help='one joint, or several to stream at once: 1,2,3')
    p.add_argument('--deg', type=float, default=4.0)
    p.add_argument('--speed', type=int, default=20)
    p.add_argument('--mode', choices=('single', 'stream'), default='single')
    p.add_argument('--rate', type=float, default=25.0)
    p.add_argument('--degps', default='7',
                   help='stream speed, deg/s; one per --joint, or one for all')
    p.add_argument('--hold-ms', type=float, default=1500.0)
    p.add_argument('--fresh', type=int, choices=(0, 1), default=1)
    p.add_argument('--tune', metavar='SETTINGS',
                   help='sweep the servo tuning of one --joint: '
                        '"base;D=16;P=40,D=25" - see tune_sweep(). Uses '
                        '--deg, --speeds, --lead, --hold-ms')
    p.add_argument('--speeds', default='1.5,7',
                   help='--tune stream speeds, deg/s')
    p.add_argument('--goto', metavar='J=DEG,...',
                   help='instead of a test move, stream to these '
                        'absolute joint angles (others unchanged) at '
                        '--degps, e.g. 2=-20,3=-50,4=-20')
    p.add_argument('--lead', default='0',
                   help='stream mode: aim this many degrees AHEAD of the '
                        'path in the direction of motion, then send the '
                        'true goal once the leg ends (stiction lead); one '
                        'per --joint, or one for all')
    p.add_argument('--dither', type=float, default=0.0,
                   help='stream mode: add +-this many degrees to the '
                        'goal of every moving joint, flipping sign every '
                        '--dither-writes writes')
    p.add_argument('--dither-writes', type=int, default=1)
    p.add_argument('--pose', metavar='DEG,...',
                   help='six angles every test run commands as its base, '
                        'instead of the pose it measures; required except '
                        'with --goto. The run refuses if the arm stands more '
                        'than POSE_TOLERANCE_DEG from it. Write --pose=-1,... '
                        'when the first angle is negative')
    p.add_argument('--read', action='append', default=[],
                   metavar='SERVO:ADDR:BYTES',
                   help='a register to ask the board for, e.g. 2:69:2; '
                        'repeat for more')
    p.add_argument('--rest-reads', type=int, default=0,
                   help='read each --read this many times before moving')
    p.add_argument('--read-every', type=int, default=0,
                   help='in stream legs, one --read after every N writes')
    p.add_argument('--legs', type=int, default=2,
                   help='out-and-back legs; 2 = out, back')
    a = p.parse_args()
    try:
        a.reads = [parse_read(x) for x in a.read]
    except ValueError as exc:
        sys.exit('refusing: %s' % exc)
    if a.read_every < 0 or a.rest_reads < 0 or a.legs < 0:
        sys.exit('refusing: --read-every, --rest-reads and --legs are counts')
    if a.tune:
        try:
            parse_tune(a.tune)
        except ValueError as exc:
            sys.exit('refusing --tune: %s' % exc)
    try:
        joints = [int(x) - 1 for x in a.joint.split(',')]
        degps = per_joint(a.degps, len(joints))
        leads = per_joint(a.lead, len(joints))
        ref = None
        if a.pose:
            if len(a.pose.split(',')) != 6:
                raise ValueError('--pose takes six angles')
            ref = per_joint(a.pose, 6)
    except ValueError as exc:
        sys.exit('refusing: %s' % exc)
    if any(abs(v) > 3.0 for v in leads):
        sys.exit('refusing: |lead| <= 3 deg')
    if not 0.0 <= a.dither <= MAX_DITHER_DEG or a.dither_writes < 1:
        sys.exit('refusing: dither 0-%g deg, every 1 or more writes'
                 % MAX_DITHER_DEG)
    if any(not 0.0 < v <= GOTO_MAX_DEGPS for v in degps):
        sys.exit('refusing: speeds 0-%g deg/s' % GOTO_MAX_DEGPS)
    if any(not 0 <= j <= 5 for j in joints) \
            or len(set(joints)) != len(joints) or abs(a.deg) > MAX_DEG \
            or not 1 <= a.speed <= MAX_SPEED:
        sys.exit('refusing: joints 1-6 once each, |deg| <= %g, speed 1-%d'
                 % (MAX_DEG, MAX_SPEED))
    if (a.tune or a.goto) and len(joints) * len(set(degps)) != 1:
        sys.exit('refusing: --tune and --goto take one --joint and one '
                 '--degps')

    if a.tune:
        # A dropped ssh session sends SIGHUP, which would kill this without
        # running tune_sweep's finally - leaving a swept value on the servo.
        def _stop(signum, frame_):
            raise KeyboardInterrupt('signal %d' % signum)
        signal.signal(signal.SIGHUP, _stop)
        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    bus = Bus(a.device, a.baud)
    start = None
    for _ in range(5):
        start = read_angles(bus)
        if start:
            break
    if not start:
        sys.exit('# no pose read; nothing commanded')
    print('# start pose %s' % ' '.join('%.2f' % d for d in start))
    if a.rest_reads and a.reads:
        rest_reads(bus, a.reads, a.rest_reads)
    if a.legs == 0:
        print('# --legs 0: nothing commanded, refresh mode untouched')
        return
    if not a.goto:
        if ref is None:
            sys.exit('# refusing: test runs need --pose (the reference every '
                     'joint is commanded at); nothing commanded')
        off = max(abs(m - r) for m, r in zip(start, ref))
        if off > POSE_TOLERANCE_DEG:
            sys.exit('# refusing: the arm stands %.1f deg from --pose (over '
                     '%g) - has it drifted or been moved? nothing commanded'
                     % (off, POSE_TOLERANCE_DEG))
        print('# reference pose %s' % ' '.join('%.2f' % d for d in ref))
        start = list(ref)
    old = read_fresh(bus)
    print('# refresh mode was %r' % old)
    if old not in (0, 1):
        sys.exit('# could not read refresh mode; nothing commanded')
    bus.ask(frame(SET_FRESH, [a.fresh]), SET_FRESH)
    print('# refresh mode now %r' % read_fresh(bus))
    j = joints[0]
    if a.goto:
        goal = parse_goto(a.goto, start)
        why = check_goto(start, goal, degps[0])
        if why:
            bus.ask(frame(SET_FRESH, [old]), SET_FRESH)
            sys.exit('# refusing --goto: %s; nothing commanded' % why)
        print('# goto %s at %.1f deg/s'
              % (' '.join('%.2f' % d for d in goal), degps[0]))
    try:
        if a.tune:
            tune_sweep(bus, a, j, leads[0], start)
            return
        if a.goto:
            period = 1000.0 / a.rate
            nxt = bus.ms()
            for pose in plan_goto(start, goal, degps[0], a.rate):
                bus.send(angles_frame(pose, a.speed))
                nxt += period
                bus.pump(nxt)
            bus.pump(bus.ms() + a.hold_ms)
            return
        here = list(start)
        for leg in range(a.legs):
            goals = list(here)
            for j in joints:
                goals[j] = start[j] + (a.deg if leg % 2 == 0 else 0.0)
            print('# leg %d: %s (%s) t=%.1f' % (leg + 1, ', '.join(
                'joint%d %.2f -> %.2f' % (j + 1, here[j], goals[j])
                for j in joints), a.mode, bus.ms()))
            if a.mode == 'single':
                here = goals
                bus.send(angles_frame(here, a.speed))
            else:
                here = stream_leg(bus, a, here, goals, joints, degps, leads)
            print('# hold leg %d t=%.1f' % (leg + 1, bus.ms()))
            bus.pump(bus.ms() + a.hold_ms)
            # One read, once the joints have been still for --hold-ms: a read
            # right after a command can stall ~0.5 s, one at rest does not.
            rest = read_angles(bus)
            print('# rest leg %d %s' % (leg + 1, ' '.join(
                '%.2f' % d for d in rest) if rest else None))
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
