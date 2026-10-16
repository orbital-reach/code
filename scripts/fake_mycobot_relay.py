#!/usr/bin/env python3
"""
A stand-in for the myCobot and its relay, on loopback, so that anything that
drives the arm can be rehearsed with no arm attached.

    python3 scripts/fake_mycobot_relay.py --port 9100 > fake_relay.log &
    MYCOBOT_HOST=127.0.0.1 MYCOBOT_PORT=9100 ROS_DOMAIN_ID=77 \\
        ros2 launch arm_hardware joint_control.launch.xml rviz:=false

It answers on a TCP port the way scripts/jetson_relay.py does in front of the
real board: one client at a time, one reply per request, and every reply
format below copied from the arm's own answers in the relay logs of
2026-10-02. Its stdout is in the relay's log format, so
scripts/mycobot_relay_log.py decodes a rehearsal exactly as it decodes a run
on the arm.

WHY IT EXISTS. On 2026-10-02 a new option for mycobot_joint_check.py (start
from an offset pose) was ready to run, and the permission system declined to
let an assistant move the arm. Rehearsing here first means the first time new
code meets the arm is not also the first time it runs at all.

WHAT IT SIMULATES, each from a measurement:

  speed      a moving joint travels at max(26, 1.5 x speed) deg/s - 25-27 at
             speeds 5-15, 30 at 20, 37 at 25, 43-47 at 30, measured on joint1
             by scripts/mycobot_speed.py on 2026-10-01
  stopping   a moving joint stops as soon as it is within DEADBAND_DEG of its
             target, and a new target inside that band does not start it.
             So it stops short, a re-send changes nothing, and aiming past
             wakes it - all three measured on 2026-10-02 (the band per joint
             is the largest shortfall seen in that day's runs)
  encoders   360/4096 deg steps
  reads      a get_angles within READ_STALL_WINDOW_S of a send_angles is
             answered 0.5 s late; otherwise after REPLY_S

THE GRIPPER. get_gripper_value (0x65), set_gripper_value (0x67),
set_gripper_state (0x66) and is_gripper_moving (0x69) are answered in the
framing pymycobot 4.0.7 parses (2026-10-12). Since 2026-10-13 the jaws move
as this arm's flexible gripper was MEASURED to, reading the jaws while
they moved (scripts/mycobot_gripper_track.py, 2026-10-13 22:27): every
command takes effect GRIPPER_START_S late, from rest or mid-stroke alike -
a moving gripper runs on toward its old goal that long - and the jaws then
cross 0-100 in GRIPPER_STROKE_S, at speed 50 and 100 alike;
get_gripper_value answers where they are, as the arm's one signed byte, and
is_gripper_moving whether they are moving. Not modelled: the real stops (1
for 0, 98 for 100), and the 0.55 s start seen twice in eight. --no-gripper
answers none of them, as a board with nothing fitted might.

THE SERVO BUS (2026-10-13, D-036): --bus-port serves the stream the real
relay passes on at 9001, and --bus-replay fills it from a recording - the
R lines of a jetson_relay.py --tap log, between --bus-from and --bus-to
seconds, at their recorded pace. It is the RECORDING, not this fake arm:
its positions are the real arm's at the time, so a HARD contact's hold pose
comes from there. That proves the path from bus to /arm/contact, teleop
and station; it says nothing about where this fake arm stands.

WHAT IT DOES NOT: gravity, so no sag and none of the ~1 deg play joint4
showed while joints 2 and 3 moved; servo-bus chatter and the vendor
parser's framing bugs, which test_jetson_relay_framing.py covers; and any
opcode not listed in REPLIES or handled below. Those get no answer after the
relay's 0.5 s wait, as the relay would give if the board said nothing, and
are named on stderr. A rehearsal passing here proves the code's logic and
its use of the protocol, not anything about the arm.
"""
import argparse
import datetime
import socket
import sys
import threading
import time

STEP_DEG = 360.0 / 4096.0
DEADBAND_DEG = [0.87, 0.47, 0.44, 0.53, 0.70, 0.74]
REPLY_S = 0.008
# After answering a gripper command the board ignores what comes next for a
# moment. ESTIMATED from 2026-10-13: requests 3, 5 and 7 ms after the reply
# went unanswered, none at 20 ms or later; 10 ms is between.
GRIPPER_BUSY_S = 0.01
# And a GRIPPER command that follows an ARM command's reply too closely.
# ESTIMATED from 2026-10-16 (a station session's relay log): one 3 ms after
# went unanswered, one at 5 ms and four at 20 ms or more were answered; 4 ms
# is between. Other requests after an arm command are answered as before.
ARM_BUSY_S = 0.004
READ_STALL_WINDOW_S = 0.15
READ_STALL_S = 0.5
# The flexible gripper, MEASURED 2026-10-13 22:27 by reading the jaws while
# they moved: no motion for 0.13-0.2 s after a command, then a ramp to ~170
# units/s; ~0.23 s to a visible 3 units; a stop sent mid-stroke obeyed ~0.25
# s late. A full stroke, command to standstill, 1.06-1.20 s (the moving
# flag, earlier that day). Modelled as a pure delay then a constant speed:
# 0.2 + 0.9 = 1.1 s. NOT the 0.04 s first written here: that was the moving
# FLAG, which rises at once while the jaws have not yet moved.
GRIPPER_START_S = 0.2
GRIPPER_STROKE_S = 0.9
UNANSWERED_WAIT_S = 0.5
START_POSE = [-3.77, 1.31, -9.31, 8.61, 2.02, 0.70]
# get_joint_min_angle / get_joint_max_angle, in the board's 0.1 deg units,
# exactly as this arm answered them on 2026-10-02.
LIMITS_TENTHS = [(-1680, 1680), (-1400, 1400), (-1500, 1500),
                 (-1500, 1500), (-1550, 1600), (-1800, 1800)]
# Fixed answers, as recorded. Keyed by opcode.
REPLIES = {
    0x07: bytes([0xfe, 0xfe, 0x04, 0x07, 0x00, 0x00, 0xfa]),   # no error
}


def s16(hi, lo):
    """Signed big-endian 16-bit."""
    v = (hi << 8) | lo
    return v - 0x10000 if v & 0x8000 else v


def u16(v):
    """Two bytes, big-endian, two's complement."""
    v = int(round(v)) & 0xffff
    return [v >> 8, v & 0xff]


def stamp():
    """The relay log's timestamp format."""
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S,%f')[:-3]


def log_bytes(what, data):
    print('%s - INFO - %s: %s' % (stamp(), what, [hex(b) for b in data]),
          flush=True)


class Arm:
    """Six joints that move, stop short, and report quantized angles."""

    def __init__(self, pose):
        self.pos = list(pose)
        self.target = list(pose)
        self.moving = [False] * 6
        self.degps = 30.0
        self.fresh_mode = 0
        # pymycobot's 0-100; None is "nothing fitted": no gripper replies.
        self.gripper = 100.0
        self.gripper_target = 100.0
        # Commands not yet in effect: [(time it takes effect, value)].
        self.gripper_pending = []
        # Servo 7's acceleration register (41), which Elephant's firmware sets
        # to 20 with every gripper command (MEASURED 2026-10-13). Recorded and
        # answered; it does not change how this fake's jaws move.
        self.gripper_acc = 20
        self.gripper_busy_until = 0.0       # see GRIPPER_BUSY_S
        self.arm_busy_until = 0.0           # see ARM_BUSY_S
        self.gripper_t = time.monotonic()   # when the jaws were last advanced
        self.last_t = time.monotonic()
        self.last_command_t = 0.0
        self.lock = threading.Lock()

    def advance(self):
        now = time.monotonic()
        dt, self.last_t = now - self.last_t, now
        for j in range(6):
            if not self.moving[j]:
                continue
            err = self.target[j] - self.pos[j]
            sign = 1.0 if err > 0 else -1.0
            left = abs(err) - self.degps * dt
            if left <= DEADBAND_DEG[j]:
                self.pos[j] = self.target[j] - sign * min(abs(err),
                                                          DEADBAND_DEG[j])
                self.moving[j] = False
            else:
                self.pos[j] = self.target[j] - sign * left

    def command(self, angles, speed):
        self.advance()
        self.degps = max(26.0, 1.5 * speed)
        self.last_command_t = time.monotonic()
        for j, a in enumerate(angles):
            self.target[j] = a
            if abs(a - self.pos[j]) > DEADBAND_DEG[j]:
                self.moving[j] = True
            elif self.moving[j]:
                self.moving[j] = False

    def angles(self):
        self.advance()
        return [round(p / STEP_DEG) * STEP_DEG for p in self.pos]

    def grip_move(self, until):
        if until > self.gripper_t and self.gripper != self.gripper_target:
            step = 100.0 / GRIPPER_STROKE_S * (until - self.gripper_t)
            err = self.gripper_target - self.gripper
            if abs(err) <= step:
                self.gripper = self.gripper_target
            else:
                self.gripper += step if err > 0 else -step
        self.gripper_t = max(self.gripper_t, until)

    def grip_advance(self):
        now = time.monotonic()
        while self.gripper_pending and self.gripper_pending[0][0] <= now:
            t, value = self.gripper_pending.pop(0)
            self.grip_move(t)
            self.gripper_target = value
        self.grip_move(now)

    def grip_command(self, value):
        self.grip_advance()
        self.gripper_pending.append(
            (time.monotonic() + GRIPPER_START_S, float(max(0, min(100, value)))))

    def grip_value(self):
        """What get_gripper_value answers: one byte, signed on the arm."""
        self.grip_advance()
        return int(round(self.gripper)) & 0xff

    def grip_moving(self):
        """The arm's flag rises at once, before the jaws move."""
        self.grip_advance()
        return 1 if self.gripper_pending or self.gripper != self.gripper_target else 0


def answer(arm, frame):
    """The reply to one request frame, as bytes, or None for no reply."""
    op = frame[3]
    if op == 0x20:                                      # get_angles
        data = []
        for a in arm.angles():
            data += u16(a * 100)
        return bytes([0xfe, 0xfe, 0x0e, 0x20] + data + [0xfa])
    if op == 0x22 and len(frame) >= 18:                 # send_angles
        angles = [s16(frame[4 + 2 * i], frame[5 + 2 * i]) / 100.0
                  for i in range(6)]
        arm.command(angles, frame[16])
        return bytes([0xfe, 0xfe, 0x03, 0x22, 0x01, 0xfa])
    if op == 0x16 and len(frame) >= 6:                  # set_fresh_mode
        arm.fresh_mode = frame[4]
        # The same ack whichever mode was asked for - so for mode 1 it is
        # byte for byte the command, the frame the vendor relay discarded.
        return bytes([0xfe, 0xfe, 0x03, 0x16, 0x01, 0xfa])
    if op == 0x17:                                      # get_fresh_mode
        return bytes([0xfe, 0xfe, 0x03, 0x17, arm.fresh_mode, 0xfa])
    if op in (0x65, 0x66, 0x67, 0x69) and arm.gripper is None:
        return None                                     # nothing fitted
    if op == 0x65:                                      # get_gripper_value
        return bytes([0xfe, 0xfe, 0x03, 0x65, arm.grip_value(), 0xfa])
    if op == 0x67 and len(frame) >= 7:                  # set_gripper_value
        arm.grip_command(frame[4])
        arm.gripper_acc = 20                            # as the firmware does
        return bytes([0xfe, 0xfe, 0x03, 0x67, 0x01, 0xfa])
    # set_servo_data / get_servo_data, servo 7 register 41 only, in the
    # arm's own reply framing (relay log, 2026-10-13: fe fe 03 52 01 fa).
    if op == 0x52 and len(frame) >= 8 and frame[4] == 7 and frame[5] == 41:
        arm.gripper_acc = frame[6]
        return bytes([0xfe, 0xfe, 0x03, 0x52, 0x01, 0xfa])
    if op == 0x53 and len(frame) >= 7 and frame[4] == 7 and frame[5] == 41:
        return bytes([0xfe, 0xfe, 0x03, 0x53, arm.gripper_acc, 0xfa])
    if op == 0x66 and len(frame) >= 7:                  # set_gripper_state
        if frame[4] in (0, 1):
            arm.grip_command(100 if frame[4] == 0 else 0)
        return None                                     # pymycobot waits for none
    if op == 0x69:                                      # is_gripper_moving
        return bytes([0xfe, 0xfe, 0x03, 0x69, arm.grip_moving(), 0xfa])
    if op in (0x4a, 0x4b) and len(frame) >= 6 and 1 <= frame[4] <= 6:
        lo, hi = LIMITS_TENTHS[frame[4] - 1]
        return bytes([0xfe, 0xfe, 0x05, op, frame[4]]
                     + u16(lo if op == 0x4a else hi) + [0xfa])
    return REPLIES.get(op)


def frames(chunk):
    """Split a received chunk into fe fe-framed requests."""
    out, i = [], 0
    while i + 3 < len(chunk):
        if chunk[i] == 0xfe and chunk[i + 1] == 0xfe:
            end = i + 3 + chunk[i + 2]
            out.append(bytes(chunk[i:end]))
            i = end
        else:
            i += 1
    return out


def serve(conn, arm):
    """One client, until it hangs up."""
    with conn:
        while True:
            chunk = conn.recv(1024)
            if not chunk:
                return
            requests = frames(chunk)
            if not requests:
                continue
            # The relay writes the whole chunk to the board and waits for the
            # reply to the FIRST command in it; later replies are dropped by
            # its next write's reset_input_buffer. Mirror that.
            reply = None
            for k, req in enumerate(requests):
                log_bytes('get command', req)
                stall = (req[3] == 0x20 and time.monotonic()
                         - arm.last_command_t < READ_STALL_WINDOW_S)
                busy = (time.monotonic() < arm.gripper_busy_until
                        or (req[3] == 0x67
                            and time.monotonic() < arm.arm_busy_until))
                with arm.lock:
                    r = None if busy else answer(arm, req)
                if k == 0:
                    reply = r
                    wait = READ_STALL_S if stall else REPLY_S
                if busy:
                    print('fake relay: opcode 0x%02x arrived inside '
                          'GRIPPER_BUSY_S of a gripper reply, or ARM_BUSY_S '
                          'of an arm command reply; none given'
                          % req[3], file=sys.stderr, flush=True)
                elif r is None:
                    print('fake relay: opcode 0x%02x has no recorded answer; '
                          'none given' % req[3], file=sys.stderr, flush=True)
            time.sleep(wait if reply is not None else UNANSWERED_WAIT_S)
            if reply is not None:
                log_bytes('return datas', reply)
                conn.sendall(reply)
                if reply[3] == 0x67:
                    arm.gripper_busy_until = time.monotonic() + GRIPPER_BUSY_S
                elif reply[3] == 0x22:
                    arm.arm_busy_until = time.monotonic() + ARM_BUSY_S


def replay_chunks(path, start_s, stop_s):
    """(seconds from the first R line, bytes) between start_s and stop_s."""
    out, first = [], None
    with open(path) as f:
        for line in f:
            parts = line.split()
            if len(parts) != 3 or parts[0] != 'R':
                continue
            ms = float(parts[1])
            first = ms if first is None else first
            t = (ms - first) / 1000.0
            if start_s <= t <= stop_s:
                out.append((t, bytes.fromhex(parts[2])))
    return out


def start_bus(port, path, start_s, stop_s, delay_s=0.0):
    """Serve the servo bus on loopback: each client gets the replay once."""
    chunks = replay_chunks(path, start_s, stop_s) if path else []
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', port))
    srv.listen(1)
    print('fake relay: servo bus on 127.0.0.1:%d, %d chunks to replay'
          % (port, len(chunks)), flush=True)

    def feed(conn):
        print('fake relay: bus client; replaying in %.1f s' % delay_s,
              flush=True)
        time.sleep(delay_s)
        began = time.monotonic()
        try:
            for t, data in chunks:
                wait = (t - chunks[0][0]) - (time.monotonic() - began)
                if wait > 0:
                    time.sleep(wait)
                conn.sendall(data)
            print('fake relay: bus replay done', flush=True)
            while True:                    # stay open, as a quiet bus does
                time.sleep(1.0)
                conn.sendall(b'')
        except OSError:
            pass
        finally:
            conn.close()

    def accept():
        while True:
            conn, _peer = srv.accept()
            threading.Thread(target=feed, args=(conn,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('--port', type=int, default=9100)
    p.add_argument('--pose', type=float, nargs=6, default=START_POSE)
    p.add_argument('--no-gripper', action='store_true',
                   help='answer no gripper command, as with nothing fitted')
    p.add_argument('--bus-port', type=int, default=0,
                   help='serve a servo-bus stream here, as the real relay '
                        'does at 9001; 0: none (the default)')
    p.add_argument('--bus-replay', metavar='TAP_LOG',
                   help='what to stream: the R lines of a --tap recording')
    p.add_argument('--bus-from', type=float, default=0.0,
                   help='seconds into the recording to start (default 0)')
    p.add_argument('--bus-to', type=float, default=float('inf'),
                   help='seconds into the recording to stop')
    p.add_argument('--bus-delay', type=float, default=0.0,
                   help='seconds to wait after a bus client connects before '
                        'replaying, so the rest of a stack can come up')
    a = p.parse_args()
    if a.bus_port:
        start_bus(a.bus_port, a.bus_replay, a.bus_from, a.bus_to,
                  a.bus_delay)
    if a.port == 9000:
        print('fake relay: port 9000 is the real relay\'s; using it anyway '
              'on loopback', file=sys.stderr)
    arm = Arm(a.pose)
    if a.no_gripper:
        arm.gripper = None
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', a.port))
    srv.listen(1)
    print('fake relay: 127.0.0.1:%d, pose %s' % (a.port, a.pose), flush=True)
    try:
        while True:
            conn, peer = srv.accept()
            print('fake relay: client %s:%d' % peer, flush=True)
            serve(conn, arm)
            print('fake relay: client gone; pose %s' % ' '.join(
                '%.2f' % d for d in arm.angles()), flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        srv.close()


if __name__ == '__main__':
    main()
