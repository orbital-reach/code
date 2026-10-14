"""
The loopback stand-in for the arm, and the decoder for the relay's log.

scripts/fake_mycobot_relay.py is what an arm script is rehearsed against when
the arm cannot be moved, so it is only worth anything if it answers the way
the arm does. Every frame checked here was copied from the arm's own replies
in the relay logs of 2026-10-02. The motion checks pin down the three
measured behaviours it exists to reproduce: a joint stops short of its
target, a re-send does not move it, and aiming past the target does.

scripts/mycobot_relay_log.py decodes those same logs into all six joints. It
is how joint4 was found moving with joints 2 and 3 on 2026-10-02, so a
decoding error would have pointed at the wrong joint.
"""
import importlib.util
import pathlib

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parents[3] / 'scripts'

GET_ANGLES = bytes([0xfe, 0xfe, 0x02, 0x20, 0xfa])
# A get_angles reply as the arm sent it at the start of the upright run,
# 2026-10-02: -3.77 1.31 -9.22 8.61 2.02 0.70 deg.
REPLY = ['0xfe', '0xfe', '0xe', '0x20', '0xfe', '0x87', '0x0', '0x83', '0xfc',
         '0x66', '0x3', '0x5d', '0x0', '0xca', '0x0', '0x46', '0xfa']
REPLY_DEG = [-3.77, 1.31, -9.22, 8.61, 2.02, 0.70]


def load(name):
    """Import a script from scripts/ as a module; importing it starts nothing."""
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope='module')
def fake():
    """Return the fake relay's module."""
    return load('fake_mycobot_relay')


@pytest.fixture(scope='module')
def decoder():
    """Return the relay log decoder's module."""
    return load('mycobot_relay_log')


def send_angles(deg, speed=20):
    """Build a send_angles frame the way pymycobot does."""
    data = []
    for d in deg:
        v = int(round(d * 100)) & 0xffff
        data += [v >> 8, v & 0xff]
    return bytes([0xfe, 0xfe, 0x0f, 0x22] + data + [speed, 0xfa])


def angles(fake, arm):
    """Ask the fake for its angles, through the reply bytes."""
    r = fake.answer(arm, GET_ANGLES)
    assert r[:4] == bytes([0xfe, 0xfe, 0x0e, 0x20]) and r[-1] == 0xfa
    return [fake.s16(r[4 + 2 * i], r[5 + 2 * i]) / 100.0 for i in range(6)]


def elapse(arm, seconds):
    """Let simulated time pass without sleeping."""
    arm.last_t -= seconds


def test_reply_frames_are_the_arms(fake):
    """Every fixed reply is byte for byte what the arm answered."""
    arm = fake.Arm(REPLY_DEG)
    assert fake.answer(arm, bytes([0xfe, 0xfe, 0x02, 0x07, 0xfa])) == \
        bytes.fromhex('fefe04070000fa')
    assert fake.answer(arm, bytes([0xfe, 0xfe, 0x02, 0x17, 0xfa])) == \
        bytes.fromhex('fefe031700fa')
    # Refresh mode 1's acknowledgement IS the command - the frame the vendor
    # relay's echo filter threw away.
    set1 = bytes.fromhex('fefe031601fa')
    assert fake.answer(arm, set1) == set1
    # ...and the same frame acknowledges mode 0, as the arm did on 2026-10-02
    # when the bridge put the mode back on exit.
    assert fake.answer(arm, bytes.fromhex('fefe031600fa')) == set1
    assert fake.answer(arm, bytes([0xfe, 0xfe, 0x02, 0x17, 0xfa])) == \
        bytes.fromhex('fefe031700fa')
    fake.answer(arm, set1)
    assert fake.answer(arm, bytes([0xfe, 0xfe, 0x02, 0x17, 0xfa])) == \
        bytes.fromhex('fefe031701fa')
    assert fake.answer(arm, send_angles(REPLY_DEG)) == bytes.fromhex('fefe032201fa')
    assert fake.answer(arm, bytes.fromhex('fefe034a01fa')) == \
        bytes.fromhex('fefe054a01f970fa')
    assert fake.answer(arm, bytes.fromhex('fefe034b05fa')) == \
        bytes.fromhex('fefe054b050640fa')


def test_unrecorded_opcodes_get_no_answer(fake):
    """An opcode nobody recorded is not answered with a guess."""
    arm = fake.Arm(REPLY_DEG)
    assert fake.answer(arm, bytes([0xfe, 0xfe, 0x02, 0x12, 0xfa])) is None


def test_angles_are_quantized_to_encoder_steps(fake):
    """Reported angles sit on 360/4096 deg steps, as the encoders do."""
    arm = fake.Arm([0.1, 0.2, 0.3, 0.4, 0.5, 0.6])
    for d in angles(fake, arm):
        steps = d / fake.STEP_DEG
        assert abs(steps - round(steps)) * fake.STEP_DEG < 0.006


@pytest.mark.parametrize('joint', range(6))
def test_a_move_stops_short_by_the_band(fake, joint):
    """Each joint stops its own band short, in the direction of travel."""
    for sign in (1, -1):
        arm = fake.Arm(REPLY_DEG)
        target = list(REPLY_DEG)
        target[joint] += sign * 10.0
        fake.answer(arm, send_angles(target))
        elapse(arm, 2.0)
        got = angles(fake, arm)
        short = sign * (target[joint] - got[joint])
        assert short == pytest.approx(fake.DEADBAND_DEG[joint], abs=fake.STEP_DEG)
        others = [abs(got[i] - REPLY_DEG[i]) for i in range(6) if i != joint]
        assert max(others) < fake.STEP_DEG


def test_resend_does_nothing_and_aiming_past_does(fake):
    """The measured pair: a re-send leaves the gap, aiming past closes it."""
    arm = fake.Arm(REPLY_DEG)
    target = list(REPLY_DEG)
    target[0] += 6.0
    fake.answer(arm, send_angles(target))
    elapse(arm, 1.0)
    first = angles(fake, arm)[0]
    fake.answer(arm, send_angles(target))
    elapse(arm, 1.0)
    assert angles(fake, arm)[0] == first
    past = list(target)
    past[0] += fake.DEADBAND_DEG[0]
    fake.answer(arm, send_angles(past))
    elapse(arm, 1.0)
    assert angles(fake, arm)[0] == pytest.approx(target[0], abs=fake.STEP_DEG)


def test_motion_takes_time_at_the_measured_speed(fake):
    """30 deg/s at speed 20 - part way after a fraction of the move."""
    arm = fake.Arm(REPLY_DEG)
    target = list(REPLY_DEG)
    target[0] += 30.0
    fake.answer(arm, send_angles(target, speed=20))
    elapse(arm, 0.5)
    assert angles(fake, arm)[0] - REPLY_DEG[0] == pytest.approx(15.0, abs=0.2)


def grip_elapse(arm, seconds):
    """Let simulated time pass for the jaws without sleeping."""
    arm.gripper_t -= seconds
    arm.gripper_pending = [(t - seconds, v) for t, v in arm.gripper_pending]


def grip(fake, arm, op, *data):
    """Send one gripper frame and return the reply's data byte, or None."""
    reply = fake.answer(arm, bytes([0xfe, 0xfe, 2 + len(data), op]
                                   + list(data) + [0xfa]))
    return None if reply is None else reply[4]


def test_the_gripper_strokes_at_the_measured_speed(fake):
    """
    Still for GRIPPER_START_S, then across 0-100 in GRIPPER_STROKE_S.

    MEASURED on the arm 2026-10-13, reading the jaws while they moved.
    """
    arm = fake.Arm(REPLY_DEG)
    assert grip(fake, arm, 0x65) == 100
    assert grip(fake, arm, 0x67, 0, 50, 4) == 1
    assert grip(fake, arm, 0x69) == 1, 'the flag rises at once'
    grip_elapse(arm, fake.GRIPPER_START_S * 0.9)
    assert grip(fake, arm, 0x65) == 100, 'but the jaws have not moved'
    grip_elapse(arm, fake.GRIPPER_START_S * 0.1 + fake.GRIPPER_STROKE_S / 2)
    assert grip(fake, arm, 0x65) == pytest.approx(50, abs=2)
    grip_elapse(arm, fake.GRIPPER_STROKE_S)
    assert grip(fake, arm, 0x65) == 0
    assert grip(fake, arm, 0x69) == 0


def test_a_new_goal_mid_stroke_takes_effect_late_too(fake):
    """A stop sent while closing was obeyed ~0.25 s late: they ran on first."""
    arm = fake.Arm(REPLY_DEG)
    grip(fake, arm, 0x67, 0, 50, 4)
    grip_elapse(arm, fake.GRIPPER_START_S + fake.GRIPPER_STROKE_S / 4)
    assert grip(fake, arm, 0x65) == pytest.approx(75, abs=2)
    grip(fake, arm, 0x67, 75, 50, 4)            # "stop here"
    grip_elapse(arm, fake.GRIPPER_START_S)
    ran_on = 75 - fake.GRIPPER_START_S * 100 / fake.GRIPPER_STROKE_S
    assert grip(fake, arm, 0x65) == pytest.approx(ran_on, abs=2)
    grip_elapse(arm, fake.GRIPPER_STROKE_S)
    assert grip(fake, arm, 0x65) == 75


def test_set_gripper_state_strokes_the_same_way(fake):
    arm = fake.Arm(REPLY_DEG)
    assert grip(fake, arm, 0x66, 1, 100, 4) is None
    grip_elapse(arm, fake.GRIPPER_START_S + fake.GRIPPER_STROKE_S + 0.1)
    assert grip(fake, arm, 0x65) == 0


def test_the_gripper_acceleration_is_reset_by_every_command(fake):
    """As on the arm: written 50, the next gripper command put back 20."""
    arm = fake.Arm(REPLY_DEG)
    assert grip(fake, arm, 0x53, 7, 41) == 20
    assert grip(fake, arm, 0x52, 7, 41, 100) == 1
    assert grip(fake, arm, 0x53, 7, 41) == 100
    grip(fake, arm, 0x67, 0, 50, 4)
    assert grip(fake, arm, 0x53, 7, 41) == 20
    assert grip(fake, arm, 0x52, 1, 41, 100) is None, 'servo 7, register 41 only'


def test_a_request_right_after_a_gripper_reply_gets_no_answer(fake):
    """As on the arm: 3-7 ms after a gripper command's reply, nothing."""
    import socket
    import threading
    a, b = socket.socketpair()
    arm = fake.Arm(REPLY_DEG)
    threading.Thread(target=fake.serve, args=(b, arm), daemon=True).start()
    a.settimeout(1.0)
    a.sendall(bytes([0xfe, 0xfe, 0x05, 0x67, 0x00, 0x32, 0x04, 0xfa]))
    assert a.recv(64)[3] == 0x67
    a.sendall(GET_ANGLES)                       # at once: inside the window
    a.settimeout(fake.UNANSWERED_WAIT_S * 0.6)
    with pytest.raises(socket.timeout):
        a.recv(64)
    a.settimeout(2.0)
    import time
    time.sleep(fake.UNANSWERED_WAIT_S)
    a.sendall(GET_ANGLES)                       # later: answered
    assert a.recv(64)[3] == 0x20
    a.close()


def test_decoder_reads_the_arms_own_bytes(decoder):
    """The reply recorded on the arm decodes to the pose it was."""
    log = ['2024-06-17 22:46:32,009 - INFO - return datas: %s' % REPLY]
    cmds, reads = decoder.parse(log)
    assert cmds == []
    assert reads[0][1] == pytest.approx(REPLY_DEG)


def test_decoder_names_the_joint_that_moved_uncommanded(decoder):
    """A move of joint2 during which joint4 shifts is reported as such."""
    def line(t, kind, frame):
        text = '2024-06-17 22:46:%06.3f - INFO - %s: %s' % (
            t, kind, [hex(b) for b in frame])
        return text.replace('.', ',', 1)

    def reply(deg):
        data = []
        for d in deg:
            v = int(round(d * 100)) & 0xffff
            data += [v >> 8, v & 0xff]
        return [0xfe, 0xfe, 0x0e, 0x20] + data + [0xfa]

    after = list(REPLY_DEG)
    after[1] += 19.78
    after[3] += 0.70
    log = [line(10.0, 'return datas', reply(REPLY_DEG))]
    for k in range(1, 4):
        cmd = list(REPLY_DEG)
        cmd[1] += 20.0 * k / 3
        log.append(line(10.0 + 0.04 * k, 'get command', send_angles(cmd)))
    log.append(line(12.0, 'return datas', reply(after)))
    cmds, reads = decoder.parse(log)
    moves = list(decoder.moves(cmds, reads, gap=1.0))
    assert len(moves) == 1
    m = moves[0]
    assert m['moved'] == [2]
    assert m['change'][1] == pytest.approx(19.78)
    assert m['change'][3] == pytest.approx(0.70)
    assert m['error'][3] == pytest.approx(-0.70)
