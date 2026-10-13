"""
mycobot_bus_decode.py reads every field of a servo's status reply.

The board polls all six servos before each command, and each reply carries
more than the position the analyses have used so far: load, voltage,
temperature, status bits, current. Those are what would show the arm pushing
against something (docs/mycobot-hardware.md, "the servo status reply"), so
the offsets are checked here against bytes the real arm sent: the three
2026-10-01 get_angles captures that test_jetson_relay_framing.py replays,
each holding one poll of every servo and then the board's own reply.
"""
import importlib.util
import pathlib
import struct

import pytest

HERE = pathlib.Path(__file__).resolve()
SCRIPT = HERE.parents[3] / 'scripts' / 'mycobot_bus_decode.py'
CAPTURES = HERE.parent / 'test_jetson_relay_framing.py'

# The servos whose replies arrive intact on the Jetson's copy of the bus.
READABLE = (1, 2, 3, 6)

# Which way each servo counts against the board's joint angle, read off
# these captures: the counts minus 2048, times STEP_DEG, times this, is the
# angle in the board's own reply.
COUNT_SIGN = {1: -1, 2: -1, 3: 1, 6: -1}

# get_servo_voltages() on 2026-09-30 (docs/mycobot-hardware.md, "The arm
# answers, and it is healthy"): [12.2, 12.3, 12.2, 7.3, 7.0, 7.6].
VOLTS = {1: 12.2, 2: 12.3, 3: 12.2, 6: 7.6}


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope='module')
def dec():
    """Import the script as a module."""
    return _load('mycobot_bus_decode', SCRIPT)


@pytest.fixture(scope='module')
def real():
    """Load the 2026-10-01 captures and reply from the relay's framing test."""
    return _load('relay_framing_captures', CAPTURES)


def _capture(tmp_path, *chunks):
    """Write a capture file in the S/R format, one R line per chunk."""
    path = tmp_path / 'bus.txt'
    path.write_text(''.join('R %.1f %s\n' % (10.0 * i, c.hex())
                            for i, c in enumerate(chunks)))
    return str(path)


def _packet(servo, instr_or_err, params):
    """Build a Feetech packet with its length and checksum filled in."""
    body = [servo, len(params) + 2, instr_or_err] + list(params)
    return bytes([0xff, 0xff] + body + [(~sum(body)) & 0xff])


def _status(dec, path, servo):
    rows = dec.servo_status(path, servo)
    assert len(rows) == 1, rows
    return rows[0][1]


def test_positions_are_the_angles_the_board_reported(dec, real, tmp_path):
    """Present position, converted, is the get_angles reply that followed."""
    path = _capture(tmp_path, real.CAPTURE_1)
    centideg = struct.unpack('>6h', real.REPLY[4:16])
    for servo in READABLE:
        s = _status(dec, path, servo)
        angle = (s.position - 2048) * dec.STEP_DEG * COUNT_SIGN[servo]
        assert angle == pytest.approx(centideg[servo - 1] / 100.0,
                                      abs=dec.STEP_DEG / 2), servo


def test_voltages_are_what_get_servo_voltages_read(dec, real, tmp_path):
    """Byte 6 is the voltage in tenths: the offsets line up."""
    path = _capture(tmp_path, real.CAPTURE_1)
    assert {s: _status(dec, path, s).volts for s in READABLE} == VOLTS


def test_load_at_rest_is_drive_not_gravity(dec, real, tmp_path):
    """
    Only the servo outside its dead zone reports load, in all three captures.

    Joints 2 and 3 hold the arm up and read 0; joint1, whose axis gravity
    cannot turn, reads 22 while 9 counts from its target. So load is the
    motor's drive, which follows the position gap, and not a force reading.
    """
    for capture in (real.CAPTURE_1, real.CAPTURE_2, real.CAPTURE_3):
        path = _capture(tmp_path, capture)
        loads = {}
        for servo in READABLE:
            s = _status(dec, path, servo)
            loads[servo] = s.load
            if servo != 1:
                assert abs(s.target - s.position) <= 1, (servo, s)
        assert loads == {1: -22, 2: 0, 3: 0, 6: 0}
        s1 = _status(dec, path, 1)
        assert s1.target - s1.position == 9


def test_nothing_is_flagged_and_nothing_moves_at_rest(dec, real, tmp_path):
    """Status bits, error byte, speed and moving flag are all quiet."""
    path = _capture(tmp_path, real.CAPTURE_1)
    for servo in READABLE:
        s = _status(dec, path, servo)
        assert (s.error, s.flags, s.speed, s.moving) == (0, 0, 0, 0), servo
        assert 20 <= s.temp_c <= 60, servo


def test_corrupt_servos_4_and_5_are_skipped(dec, real, tmp_path):
    """Their packets fail the checksum on the Jetson, so nothing is decoded."""
    for capture in (real.CAPTURE_1, real.CAPTURE_2, real.CAPTURE_3):
        path = _capture(tmp_path, capture)
        assert dec.servo_status(path, 4) == []
        assert dec.servo_status(path, 5) == []


def test_servo_timeline_keeps_its_three_fields(dec, real, tmp_path):
    """mycobot_bus_score.py reads (position, speed, moving) by index."""
    path = _capture(tmp_path, real.CAPTURE_1)
    rows = [r for r in dec.servo_timeline(path, 2) if r[1] == 'status']
    assert rows == [(rows[0][0], 'status', (2502, 0, 0))]


def test_sign_bits(dec, tmp_path):
    """Speed and current carry their sign in bit 15, load in bit 10."""
    data = [0x00, 0x08,             # position 2048
            0x64, 0x80,             # speed -100
            0x2c, 0x05,             # load -300
            0x78, 0x30, 0x00,       # 12.0 V, 48 C, async flag
            0x24, 0x01,             # status: temperature, overload; moving
            0x10, 0x08,             # target 2064
            0x05, 0x80]             # current -5
    path = _capture(tmp_path, _packet(3, 0x00, data))
    s = _status(dec, path, 3)
    assert (s.speed, s.load, s.current) == (-100, -300, -5)
    assert (s.volts, s.temp_c, s.moving, s.target) == (12.0, 48, 1, 2064)
    assert dec.flag_names(s.flags) == 'temperature,overload'


def test_a_bad_checksum_is_not_decoded(dec, tmp_path):
    """A status packet one bit off is skipped, not guessed at."""
    good = _packet(3, 0x00, [0x00, 0x08] + [0] * 13)
    bad = good[:-1] + bytes([good[-1] ^ 1])
    assert dec.servo_status(_capture(tmp_path, bad), 3) == []
    assert len(dec.servo_status(_capture(tmp_path, good), 3)) == 1


def test_each_reply_carries_the_last_goal_written(dec, tmp_path):
    """The gap is goal minus position in counts: no zero or sign needed."""
    def write(goal):
        # Sync-write at 0x29: acc, goal, time, speed per servo, 7 bytes.
        entry = [1, 50, goal & 0xff, goal >> 8, 0, 0, 0x54, 0x01]
        return _packet(0xfe, 0x83, [0x29, 7] + entry)

    def reply(position):
        return _packet(1, 0x00, [position & 0xff, position >> 8] + [0] * 13)

    path = _capture(tmp_path, reply(2000), write(2010), reply(2003),
                    write(2020), reply(2008))
    rows = dec.servo_status(path, 1)
    assert [(s.position, g) for _ms, s, g in rows] == \
        [(2000, None), (2003, 2010), (2008, 2020)]
    timeline = dec.servo_timeline(path, 1)
    assert [f for _ms, k, f in timeline if k == 'write'] == \
        [(2010, 0x154, 50), (2020, 0x154, 50)]


def test_loads_leaves_out_servos_4_and_5(dec, tmp_path, capsys):
    """
    An intact-looking reply from 4 or 5 is chance, so --loads omits it.

    In the 2026-10-13 drive 18 and 180 of their ~6000 polls passed the 8-bit
    checksum, reading 0-245 C. Here one does, and still gets no row.
    """
    quiet = [0x00, 0x08, 0, 0, 0, 0, 0x78, 30] + [0] * 7
    path = _capture(tmp_path, _packet(4, 0x00, quiet), _packet(1, 0x00, quiet))
    assert len(dec.servo_status(path, 4)) == 1
    dec.main([path, '--loads'])
    lines = [ln.split() for ln in capsys.readouterr().out.splitlines()]
    assert [int(w[0]) for w in lines
            if w and w[0].isdigit() and len(w) > 5] == [1]


def test_loads_and_status_print_from_a_real_capture(dec, real, tmp_path,
                                                    capsys):
    """--loads gives a line per readable servo; --status one per poll."""
    path = _capture(tmp_path, real.CAPTURE_1)
    dec.main([path, '--loads', '--status', '1'])
    out = capsys.readouterr().out
    lines = [ln.split() for ln in out.splitlines()]
    rows = {int(w[0]): w for w in lines if w and w[0].isdigit()
            and len(w) > 5 and w[1] == '1'}
    assert sorted(rows) == list(READABLE)
    assert rows[1][2:5] == ['22', '22', '22']
    assert rows[6][6] == '7.6-7.6'
    assert '(no goal written)' in out
    poll = [w for w in lines if len(w) > 10 and w[1] == '1976']
    assert len(poll) == 1 and poll[0][5] == '-22'
