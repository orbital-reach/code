"""
The myCobot 280's servo bus, as the arm's own serial port carries it.

Before each command the arm's board polls servos 1-6 - a Feetech sync read
of 15 bytes from register 0x38 - and then writes their goals, a sync write
at 0x29. Both reach the Jetson's /dev/ttyTHS1 beside the board's replies,
and scripts/jetson_relay.py can pass them on. This turns those bytes back
into packets and fields. docs/mycobot-hardware.md section 14 has the
layout, what was checked against the real arm, and the recordings.

No ROS in here. scripts/mycobot_bus_decode.py loads this file by path, and
the bridge imports it.
"""
import collections

STEP_DEG = 360.0 / 4096.0

# The servos whose status replies arrive intact on the Jetson's copy of the
# bus. Servos 4 and 5's arrive corrupt; the few that pass the 8-bit
# checksum do so by chance (2026-10-13: 18 and 180 of about 6000 polls).
READABLE = (1, 2, 3, 6)

# Counts to the board's joint degrees: (counts - 2048) * STEP_DEG * sign.
# Checked 2026-10-13 against every send_angles in the normal drive and the
# hits recordings - 4644 and 1029 commands, each joint over 100-220 deg of
# travel - by the goal counts the board then wrote: mean error half a count,
# the rounding, worst 5.6 counts (0.49 deg). Servo 3 counts with the angle,
# the other five against it, as the 2026-10-01 capture first showed.
COUNT_CENTER = 2048
COUNT_SIGN = {1: -1, 2: -1, 3: 1, 4: -1, 5: -1, 6: -1}

# THE STATUS REPLY: ff ff id 11 err <15 bytes from 0x38> checksum. The
# offsets are Feetech's STS layout; what was checked, against the real
# arm's 2026-10-01 captures and the 2026-10-13 recordings, is cited:
#
#   0-1    present position, counts      CHECKED: servos 1, 2, 3, 6 convert
#                                        to the board's own get_angles
#   2-3    present speed, steps/s        bit 15 means minus
#   4-5    load                          bit 10 means minus. The motor's
#                                        drive, not force: it correlates
#                                        -0.96 to -0.99 with the gap
#   6      voltage, 0.1 V                CHECKED against get_servo_voltages
#   7      temperature, deg C            servos 1-3 SEND single-poll spikes
#                                        of up to +70 under load
#   8      asynchronous-write flag       not used
#   9      status bits                   0 in every recording; names are
#                                        pymycobot get_servo_status()'s order
#   10     moving flag
#   11-12  goal position, counts         the board's last goal, within 3
#                                        counts at p95
#   13-14  current, as it behaves        bit 15 means minus. Rises with
#                                        load, more when the servo is
#                                        stopped; always 0 on servo 6.
#                                        Servo 2 sent nine isolated 128-131
#
# The err byte in front is the servo's own error report.
STATUS_BITS = ('voltage', 'sensor', 'temperature', 'current', 'angle',
               'overload')

Status = collections.namedtuple(
    'Status',
    'error position speed load volts temp_c flags moving target current')

SYNC_WRITE = 0x83
GOAL_ADDRESS = 0x29
BROADCAST = 0xfe
# The longest Feetech packet worth waiting for. A stray ff ff in noise
# claims a length; past this it is not a packet, and the bytes move on.
MAX_LENGTH = 64


def signed(value, bit):
    """Read a Feetech sign-and-magnitude field: that bit set means minus."""
    mask = 1 << bit
    return -(value & ~mask) if value & mask else value


def counts_to_degrees(servo, counts):
    """Convert a servo's position in counts to the board's joint angle."""
    return (counts - COUNT_CENTER) * STEP_DEG * COUNT_SIGN[servo]


def checksum_ok(packet):
    """Return True if the last byte is ~(id + length + rest) & 0xff."""
    return (~sum(packet[2:-1])) & 0xff == packet[-1]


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


def write_goals(b):
    """
    {servo: (goal counts, speed, acc)} from the board's sync write of goals.

    Empty for any other packet. Each servo's entry is its id, then `per`
    bytes from address 0x29: acceleration, goal, time, speed.
    """
    if len(b) < 8 or b[2] != BROADCAST or b[4] != SYNC_WRITE \
            or b[5] != GOAL_ADDRESS:
        return {}
    per = b[6]
    body = b[7:-1]
    out = {}
    if per < 7:
        return out
    for k in range(0, len(body) - per, per + 1):
        f = body[k + 1:k + 1 + per]
        out[body[k]] = (f[1] | f[2] << 8, f[5] | f[6] << 8, f[0])
    return out


def flag_names(flags):
    """'overload,current' for the STATUS_BITS set in a status byte."""
    names = [n for i, n in enumerate(STATUS_BITS) if flags & (1 << i)]
    rest = flags & ~((1 << len(STATUS_BITS)) - 1)
    return ','.join(names + (['0x%02x' % rest] if rest else [])) or '-'


class PacketReader:
    """
    Checksummed Feetech packets out of a byte stream that arrives in pieces.

    The relay passes the bus on in whatever chunks the serial port gave it,
    so a packet can straddle two of them; the tail of one feed waits for the
    next. The board's own fe fe frames are skipped whole. Anything else that
    is not a whole packet with a good checksum - the corrupt replies of
    servos 4 and 5 - is stepped over a byte at a time, never guessed at.
    """

    def __init__(self):
        """Start with nothing buffered."""
        self.buf = bytearray()

    def feed(self, data):
        """Add bytes; return every whole, good packet they complete."""
        self.buf += data
        out = []
        i, n = 0, len(self.buf)
        b = self.buf
        while i + 4 <= n:
            if b[i] == 0xfe and b[i + 1] == 0xfe:
                # One of the board's own frames, fe fe len ... fa: skipped
                # whole, as scripts/mycobot_bus_decode.py's split() does, so
                # an ff ff inside one is never read as a servo packet.
                end = i + 3 + b[i + 2]
                if 2 <= b[i + 2] <= MAX_LENGTH:
                    if end > n:
                        break
                    if b[end - 1] == 0xfa:
                        i = end
                        continue
                i += 1
                continue
            if b[i] != 0xff or b[i + 1] != 0xff or b[i + 2] == 0xff:
                i += 1
                continue
            ln = b[i + 3]
            if not 2 <= ln <= MAX_LENGTH:
                i += 1
                continue
            end = i + 4 + ln
            if end > n:
                break
            packet = bytes(b[i:end])
            if checksum_ok(packet):
                out.append(packet)
                i = end
            else:
                i += 1
        del self.buf[:i]
        return out
