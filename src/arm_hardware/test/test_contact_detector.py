"""
The contact detector, and the servo-bus reader under it.

contact_detector decides from the servos' own replies whether the arm is
pushing on something (docs/mycobot-hardware.md section 14). These pin what
it was built on: that the reader finds exactly the packets the offline
decoder finds, however the bytes are chunked; that one reading never
decides anything; and, where the 2026-10-13 recordings are on this machine,
that it stays quiet through the normal drive and speaks at the desk hit.
"""
import importlib
import pathlib
import sys

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1]
WS = PKG.parents[1]
CAPTURES = WS / 'src' / 'arm_teleop' / 'test' / 'test_jetson_relay_framing.py'
DECODE = WS / 'scripts' / 'mycobot_bus_decode.py'
RECORDINGS = pathlib.Path.home() / 'arm_captures'


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope='module')
def bus():
    """Import arm_hardware.servo_bus from the source tree."""
    sys.path.insert(0, str(PKG))
    m = importlib.import_module('arm_hardware.servo_bus')
    assert str(PKG) in m.__file__
    return m


@pytest.fixture(scope='module')
def cd(bus):
    """Import arm_hardware.contact_detector from the source tree."""
    m = importlib.import_module('arm_hardware.contact_detector')
    assert str(PKG) in m.__file__
    return m


@pytest.fixture(scope='module')
def real():
    """Load the arm's 2026-10-01 bytes from the relay's framing test."""
    return _load('relay_framing_captures', CAPTURES)


def _packet(servo, instr_or_err, params):
    """Build a Feetech packet with its length and checksum filled in."""
    body = [servo, len(params) + 2, instr_or_err] + list(params)
    return bytes([0xff, 0xff] + body + [(~sum(body)) & 0xff])


def status(servo, position=2048, current=0):
    """Build a quiet status reply, with a position and a current."""
    c = abs(current) | (0x8000 if current < 0 else 0)
    return _packet(servo, 0x00, [position & 0xff, position >> 8, 0, 0, 0, 0,
                                 120, 30, 0, 0, 0, position & 0xff,
                                 position >> 8, c & 0xff, c >> 8])


def goals(**by_servo):
    """Build the board's sync write of goals, named s1=2048, s3=1000."""
    params = [0x29, 7]
    for name, goal in by_servo.items():
        params += [int(name[1:]), 50, goal & 0xff, goal >> 8, 0, 0, 0x54, 1]
    return _packet(0xfe, 0x83, params)


def test_reader_finds_what_the_offline_decoder_finds(bus, real):
    """Same packets as mycobot_bus_decode.split(), however it is chunked."""
    decode = _load('mycobot_bus_decode', DECODE)
    for capture in (real.CAPTURE_1, real.CAPTURE_2, real.CAPTURE_3):
        want = [b for _ms, kind, b in
                decode.split([(0.0, x) for x in capture]) if kind == 'servo']
        assert len(want) >= 5
        whole = bus.PacketReader().feed(capture)
        assert whole == want
        r = bus.PacketReader()
        one_by_one = []
        for i in range(len(capture)):
            one_by_one += r.feed(capture[i:i + 1])
        assert one_by_one == want


def test_board_frames_are_skipped_whole(bus):
    """A good servo packet inside a fe fe ... fa frame is not taken."""
    inner = status(1)
    frame = bytes([0xfe, 0xfe, len(inner) + 2, 0x20]) + inner + b'\xfa'
    assert bus.PacketReader().feed(frame) == []
    assert bus.PacketReader().feed(inner) == [inner]


def test_write_goals_reads_every_servo(bus):
    """The board's sync write gives each servo's goal, speed and acc."""
    assert bus.write_goals(goals(s1=2100, s6=1500)) == {
        1: (2100, 0x154, 50), 6: (1500, 0x154, 50)}
    assert bus.write_goals(status(1)) == {}


def _feed(det, *packets, ms=0.0, step=40.0):
    """Feed packets one per chunk, step ms apart; return the changes."""
    out = []
    for i, p in enumerate(packets):
        out += det.feed(ms + i * step, p)
    return out


def test_three_readings_over_make_contact(cd):
    """Two over is nothing; the third is CONTACT, on that servo."""
    det = cd.ContactDetector()
    assert _feed(det, status(1, current=9), status(1, current=9)) == []
    changes = _feed(det, status(1, current=9), ms=80.0)
    assert [(c.level, c.servo, c.why, c.current) for c in changes] == \
        [(cd.CONTACT, 1, 'current', 9)]


def test_one_glitch_decides_nothing(cd):
    """Servo 2 sent lone 128-131s on 2026-10-13: never three in a row."""
    det = cd.ContactDetector()
    quiet = [status(2, current=3)] * 4
    assert _feed(det, *(quiet + [status(2, current=130)] + quiet)) == []


def test_hard_follows_contact_and_clears_to_none(cd):
    """CONTACT, then HARD, then NONE once every servo is quiet a while."""
    det = cd.ContactDetector()
    loud = [status(1, current=9)] * 3 + [status(1, current=30)] * 3
    quiet = [status(1, current=1)] * cd.CLEAR_POLLS
    changes = _feed(det, *(loud + quiet))
    assert [(c.level, c.servo) for c in changes] == \
        [(cd.CONTACT, 1), (cd.HARD, 1), (cd.NONE, 1)]


def test_every_servo_must_be_quiet_to_clear(cd):
    """A servo still pushing holds the level, whoever else is quiet."""
    det = cd.ContactDetector()
    _feed(det, *[status(1, current=9)] * 3)
    still = []
    for _ in range(cd.CLEAR_POLLS * 2):
        still += [status(1, current=9), status(3, current=1)]
    assert _feed(det, *still) == []
    assert det.level == cd.CONTACT


def test_the_gap_counts_against_the_boards_goal(cd):
    """Goal minus position, in the servo's counts: no zero or sign needed."""
    det = cd.ContactDetector()
    far = 2048 + 40                     # 3.5 deg past servo 3's limit of 3.0
    changes = _feed(det, goals(s3=far), status(3), status(3), status(3))
    assert [(c.level, c.servo, c.why) for c in changes] == \
        [(cd.CONTACT, 3, 'gap')]
    assert changes[0].gap_deg == pytest.approx(40 * 360.0 / 4096.0)


def test_servo_6_current_is_not_watched(cd):
    """Servo 6 reports no current, so only its gap can count."""
    det = cd.ContactDetector()
    assert _feed(det, *[status(6, current=500)] * 5) == []


def test_readings_far_apart_do_not_make_a_streak(cd):
    """Two over, a long pause, one over: not three in a row."""
    det = cd.ContactDetector()
    _feed(det, status(1, current=9), status(1, current=9))
    later = cd.MAX_POLL_GAP_MS + 100.0
    assert _feed(det, status(1, current=9), ms=later) == []


def _replay(cd, path):
    det = cd.ContactDetector()
    changes, first = [], None
    with open(path) as f:
        for line in f:
            parts = line.split()
            if len(parts) == 3 and parts[0] == 'R':
                changes += det.feed(float(parts[1]),
                                    bytes.fromhex(parts[2]))
                if first is None and det.last_ms:
                    first = min(det.last_ms.values())
    return [(round((c.ms - first) / 1000.0, 2), c.level, c.servo)
            for c in changes], dict(det.readings)


def _recording(name):
    path = RECORDINGS / ('2026-10-13_' + name)
    if not path.exists():
        pytest.skip('%s is not on this machine (the OptiPlex keeps it)' % path)
    return path


def test_the_normal_drive_raises_nothing(cd):
    """
    Eight minutes of the operator's own driving: no change at all.

    Every reading was seen: the counts are what mycobot_bus_decode.py
    --loads finds in the same file, parsing it whole.
    """
    changes, seen = _replay(cd, _recording('normal_drive_tap.log'))
    assert seen == {1: 6279, 2: 6262, 3: 6031, 6: 6117}
    assert changes == []


def test_the_free_and_soft_probe_runs_raise_nothing(cd):
    """Run A moved free; run B's soft object gave way (section 14)."""
    for name in ('contact_A_dry.txt', 'contact_B_soft.txt'):
        changes, seen = _replay(cd, _recording(name))
        assert seen[1] > 90, (name, seen)
        assert changes == [], name


def test_the_desk_hit_is_contact_on_servo_1(cd):
    """The desk hit: CONTACT at 70.17 s, 0.55 s after joint 1 stopped."""
    changes, seen = _replay(cd, _recording('hits_tap.log'))
    assert seen == {1: 1951, 2: 1276, 3: 1859, 6: 1945}
    assert changes[0] == (70.17, cd.CONTACT, 1)
    assert changes[-1][1] == cd.NONE


def test_counts_convert_to_the_angles_the_board_reported(bus, cd, real):
    """
    The hold pose's arithmetic, on the arm's own bytes of 2026-10-01.

    Each readable servo's position, converted, is the angle in the board's
    get_angles reply that followed it in the same capture, to half a step.
    """
    import struct
    centideg = struct.unpack('>6h', real.REPLY[4:16])
    det = cd.ContactDetector()
    det.feed(0.0, real.CAPTURE_1)
    measured = det.measured_degrees()
    assert sorted(measured) == list(bus.READABLE)
    for servo, angle in measured.items():
        assert angle == pytest.approx(centideg[servo - 1] / 100.0,
                                      abs=bus.STEP_DEG / 2), servo
