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


def test_a_servo_gone_unreadable_does_not_hold_a_level(cd):
    """
    Joint 2 answers twice and goes silent; a HARD on joint 1 still clears.

    On 2026-11-11 its frozen quiet count held a HARD for the rest of a
    session, and the rest check's later CONTACT never went out.
    """
    det = cd.ContactDetector()
    rounds = [status(1, current=1), status(3, current=1), status(6)]
    _feed(det, status(2, current=3), status(2, current=3), *(rounds * 30))
    assert 2 in det.unreadable
    raised = _feed(det, *[status(1, current=30)] * 3, ms=5000.0)
    assert [(c.level, c.servo) for c in raised] == [(cd.HARD, 1)]
    cleared = _feed(det, *(rounds * cd.CLEAR_POLLS), ms=5200.0)
    assert [c.level for c in cleared] == [cd.NONE]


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


def test_servo_1_lagging_with_no_current_is_not_contact(cd):
    """
    Servo 1 watches its current only, since 2026-11-11.

    Moving on factory gains it was read 2.02-3.08 deg from its goal at
    current 0-3 (the 2026-11-11 false CONTACTs), and 4.5 deg is past the
    old HARD gap. Neither is anything without current; the current still is.
    """
    lag = round(4.5 / (360.0 / 4096.0))
    det = cd.ContactDetector()
    assert _feed(det, goals(s1=2048 + lag),
                 *[status(1, current=3)] * 10) == []
    changes = _feed(det, *[status(1, current=9)] * 3, ms=500.0)
    assert [(c.level, c.servo, c.why) for c in changes] == \
        [(cd.CONTACT, 1, 'current')]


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


# --- D-066: readings no servo gives, and a servo gone unreadable

def _rounds(det, servos, n, ms=0.0, step=40.0):
    """Feed n polls, each a reply from every servo named; return the changes."""
    out = []
    for i in range(n):
        for s in servos:
            out += det.feed(ms + i * step, status(s))
    return out


@pytest.mark.parametrize('packet', [
    status(1, position=5000), status(1, current=2000)])
def test_a_reading_no_servo_gives_is_left_out(cd, packet):
    """A chance checksum pass is not a reading: not counted, not a streak."""
    det = cd.ContactDetector()
    assert _feed(det, packet, packet, packet, packet) == []
    assert det.readings[1] == 0 and det.garbled[1] == 4


def test_a_gap_no_servo_gives_is_left_out(cd):
    """The live test's 202 deg: further from the goal than any push."""
    det = cd.ContactDetector()
    det.feed(0.0, goals(s1=2048))
    far = 2048 + int(91.0 / (360.0 / 4096.0))
    assert _feed(det, *[status(1, position=far)] * 4) == []
    assert det.garbled[1] == 4 and det.readings[1] == 0


def test_a_servo_that_stops_answering_is_said_once(cd):
    """Twenty-five polls without joint 2: one note, and only one."""
    det = cd.ContactDetector()
    _rounds(det, (1, 2, 3, 6), 5)
    assert det.take_notes() == []
    # Servos 3 and 6 answer after 2 in each poll, so their replies in its
    # last poll already count as one since: 23 more polls is 24.
    _rounds(det, (1, 3, 6), cd.BLIND_POLLS - 2, ms=1000.0)
    assert det.take_notes() == []
    _rounds(det, (1, 3, 6), 1, ms=2000.0)
    notes = det.take_notes()
    assert len(notes) == 1 and notes[0].startswith('joint 2: no reading'), notes
    _rounds(det, (1, 3, 6), 40, ms=3000.0)
    assert det.take_notes() == []
    assert det.unreadable == {2}


def test_a_pause_in_polling_is_not_a_servo_lost(cd):
    """The board polls only when a command goes out: a still arm is no loss."""
    det = cd.ContactDetector()
    _rounds(det, (1, 2, 3, 6), 5)
    _rounds(det, (1, 2, 3, 6), 5, ms=60000.0)
    assert det.take_notes() == [] and det.unreadable == set()


def test_a_lone_reply_does_not_bring_a_servo_back(cd):
    """Back only after BACK_READINGS in a row; one lucky reply is not."""
    det = cd.ContactDetector()
    _rounds(det, (1, 2, 3, 6), 2)
    _rounds(det, (1, 3, 6), cd.BLIND_POLLS + 5, ms=1000.0)
    det.take_notes()
    det.feed(5000.0, status(2))
    _rounds(det, (1, 3, 6), 10, ms=5100.0)
    assert det.take_notes() == [] and 2 in det.unreadable
    _rounds(det, (1, 2, 3, 6), cd.BACK_READINGS, ms=9000.0)
    assert det.take_notes() == [
        'joint 2 can be read again: contact detection sees it moving']
    assert det.unreadable == set()


def _replay_notes(cd, path):
    det = cd.ContactDetector()
    notes = []
    with open(path) as f:
        for line in f:
            parts = line.split()
            if len(parts) == 3 and parts[0] == 'R':
                det.feed(float(parts[1]), bytes.fromhex(parts[2]))
                notes += det.take_notes()
    return notes, det


def test_no_recording_with_joint_2_answering_says_it_was_lost(cd):
    """The drive, the probe runs and the hits: no note about any servo."""
    for name in ('normal_drive_tap.log', 'contact_A_dry.txt',
                 'contact_B_soft.txt', 'hits_tap.log'):
        notes, det = _replay_notes(cd, _recording(name))
        assert notes == [], (name, notes)
        assert sum(det.garbled.values()) == 0, name


def test_the_live_test_says_joint_2_was_lost_and_drops_its_chance_passes(cd):
    """
    The live test of 2026-10-13, which did not fire: joint 2 said lost, once.

    Of its 27 replies that passed the checksum by chance, 16 are left out
    as readings no servo gives; 11 look like readings and are kept.
    """
    notes, det = _replay_notes(cd, _recording('detector_live_tap.log'))
    assert len(notes) == 1 and notes[0].startswith('joint 2: no reading'), \
        notes
    assert det.garbled[2] == 16 and det.readings[2] == 11, \
        (dict(det.garbled), dict(det.readings))


# --- D-066: the rest check

SENT6 = [0.5, -20.0, -50.0, -21.0, 1.0, 3.0]


def _off(joint, by):
    read = list(SENT6)
    read[joint - 1] += by
    return read


def test_rest_within_its_limits_says_nothing(cd):
    """
    The arm's usual sag at rest, read after read: nothing.

    Joint 2 2.43 deg below where it was sent, the deepest of the 97 rests
    with nothing touched on 2026-11-11, and joint 4 2.19, its deepest.
    """
    rest = cd.RestCheck()
    sagging = _off(2, -2.43)
    sagging[3] -= 2.19
    assert [rest.feed(i, sagging, SENT6) for i in range(10)] == [None] * 10


def test_a_press_from_below_is_contact(cd):
    """
    Joint 2 held up 1.14 deg above where it was sent: CONTACT.

    A press on a book, held, 2026-11-11 (run3, 23:38:35). Measured from
    zero it was inside the old limit of 3 deg and went unseen; joint 2
    usually rests 1.85 deg below where it was sent, so it is 2.99 off.
    """
    rest = cd.RestCheck()
    rest.feed(0, _off(2, 1.14), SENT6)
    c = rest.feed(1, _off(2, 1.14), SENT6)
    assert (c.level, c.servo, c.why) == (cd.CONTACT, 2, 'rest')
    assert c.gap_deg == pytest.approx(1.14 - cd.REST_SAG_DEG[2])


def test_one_rest_read_over_decides_nothing(cd):
    """A single read 4 deg off, then back: nothing."""
    rest = cd.RestCheck()
    assert rest.feed(0, _off(2, 4.0), SENT6) is None
    assert rest.feed(1, SENT6, SENT6) is None
    assert rest.feed(2, _off(2, 4.0), SENT6) is None
    assert rest.level == cd.NONE


def test_rest_reads_over_make_contact_on_that_joint(cd):
    """Two reads 4 deg short on joint 3: CONTACT, joint 3, why rest."""
    rest = cd.RestCheck()
    rest.feed(0, _off(3, -4.0), SENT6)
    c = rest.feed(1, _off(3, -4.0), SENT6)
    assert (c.level, c.servo, c.why, c.current) == (cd.CONTACT, 3, 'rest', 0)
    assert c.gap_deg == pytest.approx(4.0 + cd.REST_SAG_DEG[3])


def test_rest_hard_and_its_clearing(cd):
    """Seven deg is HARD; back within limits for two reads is NONE."""
    rest = cd.RestCheck()
    levels = [rest.feed(i, _off(5, 7.0), SENT6) for i in range(2)]
    assert levels[0] is None and levels[1].level == cd.HARD
    assert rest.feed(2, SENT6, SENT6) is None
    assert rest.feed(3, SENT6, SENT6).level == cd.NONE


def test_a_command_lets_a_rest_contact_go_but_not_a_hard(cd):
    """
    Moving again is the bus's to watch; teleop's hold after HARD is a move.

    So moved() lets CONTACT go at once and leaves HARD for the next quiet
    reads at rest.
    """
    rest = cd.RestCheck()
    rest.feed(0, _off(1, 4.0), SENT6)
    rest.feed(1, _off(1, 4.0), SENT6)
    assert rest.moved(2).level == cd.NONE and rest.level == cd.NONE
    rest.feed(3, _off(1, 8.0), SENT6)
    rest.feed(4, _off(1, 8.0), SENT6)
    assert rest.level == cd.HARD
    assert rest.moved(5) is None and rest.level == cd.HARD


def test_rest_reports_its_largest_gap_and_forgets_it(cd):
    """What a live test reads back: the furthest, and which joint."""
    rest = cd.RestCheck()
    rest.feed(0, _off(4, -1.5), SENT6)
    rest.feed(1, _off(2, 1.0), SENT6)
    gap, joint = rest.take_largest()
    assert joint == 2 and gap == pytest.approx(1.0 - cd.REST_SAG_DEG[2])
    assert rest.take_largest() == (0.0, None)
