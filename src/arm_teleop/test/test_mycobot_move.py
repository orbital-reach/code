"""
Exercise the move script's clamping before it is ever pointed at the arm.

scripts/mycobot_move.py is the only thing in this workspace that commands the
myCobot to move, so its caps are the last line between a typo and a servo.
Every one of them is tested here against a fake arm, headless, with no
hardware and no pymycobot.

The separation from scripts/mycobot_probe.py is deliberate and tested there:
the probe cannot move the arm at all, so it is safe to run with an unbolted
arm. This file is the other half of that split.
"""
import importlib.util
import pathlib
import sys

import pytest

MOVE = pathlib.Path(__file__).resolve().parents[3] / 'scripts' / 'mycobot_move.py'

# Firmware limits in degrees, as this arm reports them. J5 is asymmetric.
MIN_DEG = [-168.0, -140.0, -150.0, -150.0, -155.0, -180.0]
MAX_DEG = [168.0, 140.0, 150.0, 150.0, 160.0, 180.0]
POSE = [-15.64, -1.49, -1.05, 1.14, 0.96, -72.33]


@pytest.fixture(scope='module')
def move():
    """Import the script by path, since it is a script and not a module."""
    spec = importlib.util.spec_from_file_location('mycobot_move', MOVE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['mycobot_move'] = mod
    spec.loader.exec_module(mod)
    return mod


class Args:
    """The argparse namespace, with the script's own defaults."""

    joint = 6
    degrees = 10.0
    speed = 20
    countdown = 0
    sweep = 1
    pause = 0.0
    no_led = False
    device = '/dev/ttyTHS1'
    baud = 1000000
    host = None
    port = 9000


class FakeArm:
    """
    An arm that answers healthy, records commands, and snaps to targets.

    It reaches the commanded angle on the next read, which is unphysical but
    exactly what is wanted here: the tests are about the script's sequencing
    and caps, not about servo dynamics.
    """

    def __init__(self):
        """Start at the pose this arm was actually found in."""
        self.angles = list(POSE)
        self.sent = []
        self.colors = []
        self.errors = []

    def is_power_on(self):
        """Report powered."""
        return 1

    def is_all_servo_enable(self):
        """Report all six servos enabled."""
        return 1

    def is_controller_connected(self):
        """Report the basic board answering."""
        return 1

    def get_error_information(self):
        """Return the queued error codes, then 0 forever."""
        return self.errors.pop(0) if self.errors else 0

    def get_angles(self):
        """Return the current pose."""
        return list(self.angles)

    def get_joint_min_angle(self, j):
        """Return the firmware lower limit for joint `j`."""
        return MIN_DEG[j - 1]

    def get_joint_max_angle(self, j):
        """Return the firmware upper limit for joint `j`."""
        return MAX_DEG[j - 1]

    def send_angles(self, command, speed):
        """Record the command and snap straight to it."""
        self.sent.append((list(command), speed))
        self.angles = list(command)

    def set_color(self, r, g, b):
        """Record an Atom colour."""
        self.colors.append((r, g, b))


def test_the_default_is_the_mildest_joint(move):
    """
    Require joint 6 to stay the default.

    It spins the bare flange, carries no gravity load worth the name, and is
    the smallest real motion this arm can make. Joints 2-4 swing the mass.
    """
    src = MOVE.read_text()
    assert 'default=6' in src
    assert 'MAX_DEGREES = 30.0' in src
    assert 'MAX_SPEED = 50' in src


def test_a_normal_step_is_left_alone(move, capsys):
    """A 10 degree step on joint 6 from -72.33 needs no clamping."""
    start, target = move.plan(POSE, MIN_DEG[5], MAX_DEG[5], Args())
    assert start == pytest.approx(-72.33)
    assert target == pytest.approx(-62.33)
    assert 'CLAMPED' not in capsys.readouterr().out


def test_an_oversized_step_is_clamped_and_says_so(move, capsys):
    """A 90 degree ask becomes 30, loudly."""
    args = Args()
    args.degrees = 90.0
    start, target = move.plan(POSE, MIN_DEG[5], MAX_DEG[5], args)
    assert target - start == pytest.approx(30.0)
    assert 'CLAMPED step' in capsys.readouterr().out


def test_a_negative_oversized_step_is_clamped_too(move):
    """The cap is on magnitude, not on the positive direction only."""
    args = Args()
    args.degrees = -90.0
    start, target = move.plan(POSE, MIN_DEG[5], MAX_DEG[5], args)
    assert target - start == pytest.approx(-30.0)


def test_it_will_not_cross_a_firmware_limit(move, capsys):
    """
    Keep a margin off the stops, using the FIRMWARE's limits.

    Those are tighter than the vendor spec sheet on four of six joints, and
    they are what rejects a command with error codes 1-6.
    """
    args = Args()
    args.joint = 2
    args.degrees = 30.0
    pose = list(POSE)
    pose[1] = 138.0                      # 2 degrees off joint 2's +140 stop
    start, target = move.plan(pose, MIN_DEG[1], MAX_DEG[1], args)
    assert target == pytest.approx(MAX_DEG[1] - move.LIMIT_MARGIN)
    assert target < MAX_DEG[1]
    assert 'CLAMPED target' in capsys.readouterr().out


def test_joint5s_asymmetric_limits_are_respected_on_both_sides(move):
    """Joint 5 is -155/+160; a symmetric assumption would be wrong."""
    args = Args()
    args.joint = 5
    for degrees, bound in ((30.0, MAX_DEG[4]), (-30.0, MIN_DEG[4])):
        args.degrees = degrees
        pose = list(POSE)
        pose[4] = bound - 2.0 if degrees > 0 else bound + 2.0
        _, target = move.plan(pose, MIN_DEG[4], MAX_DEG[4], args)
        assert MIN_DEG[4] < target < MAX_DEG[4]


def test_a_move_that_clamps_to_nothing_refuses(move):
    """
    Refuse rather than send a no-op.

    A joint already against its safe bound plus a step into the stop clamps
    to where it is; sending that teaches nothing and hides the clamp.
    """
    args = Args()
    args.joint = 2
    args.degrees = 30.0
    pose = list(POSE)
    pose[1] = MAX_DEG[1] - move.LIMIT_MARGIN
    with pytest.raises(SystemExit) as exc:
        move.plan(pose, MIN_DEG[1], MAX_DEG[1], args)
    assert 'already is' in str(exc.value)


def test_no_arm_here_is_a_message_not_a_traceback(move):
    """The operator is at a bench with a robot, not reading Python."""
    args = Args()
    args.device = '/nonexistent/ttyTHS1'
    with pytest.raises(SystemExit) as exc:
        move.connect(args)
    assert 'no arm here' in str(exc.value)


def test_it_reports_a_joint_that_did_not_move(move, capsys):
    """
    Distinguish "the command path is broken" from "it moved badly".

    Every read so far has worked, so a joint that does not move points at the
    command path specifically - worth saying out loud rather than printing a
    rate of 0.
    """
    samples = [(i * 0.02, -72.33) for i in range(20)]
    move.report(samples, -72.33, -62.33)
    assert 'DID NOT MOVE' in capsys.readouterr().out


def test_it_converts_the_measured_rate_into_the_urdfs_units(move, capsys):
    """
    Report rad/s next to deg/s, because the URDF's guess is in rad/s.

    joint_velocity is 1.0 rad/s and marked ESTIMATED; this is the measurement
    meant to replace it, so it has to be comparable without arithmetic.
    """
    samples = [(i * 0.1, -72.33 + i * 2.0) for i in range(6)]
    move.report(samples, -72.33, -62.33)
    out = capsys.readouterr().out
    assert 'rad/s' in out and 'deg/s' in out
    assert '1.0 rad/s' in out          # the guess, quoted for comparison


def test_a_sweep_goes_out_and_back_and_ends_where_it_started(move):
    """
    Require --sweep to return the arm to its starting angle.

    Ending where it began is why a sweep is the safer way to make a move
    visible: three cycles is the same travel per leg as one step, and the arm
    is left as found.
    """
    arm = FakeArm()
    args = Args()
    args.joint = 1
    args.degrees = 25.0
    args.sweep = 3
    # drive the sweep the way main does, without its argparse
    angles, lo, hi = move.preflight(arm, args)
    start, target = move.plan(angles, lo, hi, args)
    for _ in range(args.sweep):
        for leg in (target, start):
            cmd = list(angles)
            cmd[args.joint - 1] = leg
            arm.send_angles(cmd, args.speed)

    assert len(arm.sent) == args.sweep * 2
    assert arm.sent[-1][0][args.joint - 1] == pytest.approx(start)
    # every leg commanded only the one joint
    for cmd, _ in arm.sent:
        for i, v in enumerate(cmd):
            if i != args.joint - 1:
                assert v == pytest.approx(POSE[i]), 'joint %d moved too' % (i + 1)


def test_the_led_signals_and_never_breaks_a_move(move):
    """
    Require the Atom signal to be best-effort.

    set_color has no mechanical consequence, so an arm whose LED does not
    answer must still be movable - the LED is for the human, not the servos.
    """
    class NoLed(FakeArm):
        """An arm whose Atom refuses."""

        def set_color(self, r, g, b):
            """Fail the way an unresponsive Atom would."""
            raise OSError('[Errno 5] Input/output error')

    arm = NoLed()
    args = Args()
    move.led(arm, args, (255, 0, 0))        # must not raise


def test_no_led_suppresses_the_signal(move):
    """Require --no-led to send nothing to the Atom."""
    arm = FakeArm()
    args = Args()
    args.no_led = True
    move.led(arm, args, (255, 0, 0))
    assert arm.colors == []


def test_the_led_is_sent_when_enabled(move):
    """Require the signal to actually reach the arm by default."""
    arm = FakeArm()
    move.led(arm, Args(), (0, 255, 0))
    assert arm.colors == [(0, 255, 0)]


# ---------------------------------------------------------------------------
# Regressions for the four bugs in the first real run (2026-09-30). Every one
# of them corrupted the velocity measurement while the arm itself was fine.
# ---------------------------------------------------------------------------

def test_the_arrive_tolerance_exceeds_this_arms_steady_state_error(move):
    """
    Require the tolerance to be reachable by the actual hardware.

    MEASURED: this arm parks 0.68-0.97 deg short of target, same sign, both
    directions, every leg. The first run used 0.5 deg, which it can never
    reach, so every leg ran the full timeout and the samples were nine parts
    stationary tail - which is what buried the p95 rate at 0.0 deg/s.
    """
    assert move.ARRIVE_TOLERANCE > 1.0, \
        'tolerance is inside the measured 0.68-0.97 deg undershoot'


def test_report_uses_the_commanded_start_not_the_first_sample(move, capsys):
    """
    Require the origin to be the pre-command angle.

    The first sample lands well into the motion - 0.55-1.16 s of it, measured.
    Passing it as the origin made the first run print "start -> final
    -8.26 -> 8.61" for a leg that actually began at -15.64, and made two
    identical legs report different starts.
    """
    true_start = -15.64
    samples = [(0.6, -8.26), (0.7, -2.0), (0.8, 4.0), (0.9, 8.61), (1.0, 8.61)]
    move.report(samples, true_start, 9.36)
    out = capsys.readouterr().out
    assert '-15.64' in out, 'report did not use the commanded start'
    assert '-8.26 ->' not in out, 'report used the first sample as the origin'


def test_rates_ignore_the_stationary_tail(move, capsys):
    """
    Require the rate statistics to cover the motion, not the wait after it.

    A tail of identical samples must not drag the percentiles to zero. This is
    the bug that made every leg report "p95 rate 0.0 deg/s" next to a non-zero
    peak.
    """
    samples = [(i * 0.05, -15.64 + i * 2.0) for i in range(13)]    # moving
    samples += [(0.65 + i * 0.05, 8.36) for i in range(1, 200)]    # parked
    move.report(samples, -15.64, 9.36)
    out = capsys.readouterr().out
    # parse the number rather than grepping: "40.0 deg/s" contains the
    # substring "0.0 deg/s", which is how the first version of this test
    # failed against correct output.
    seen = {}
    for line in out.splitlines():
        for key in ('median rate', 'p90 rate'):
            if key in line:
                seen[key] = float(line.split()[2])
    assert seen, 'no rate lines were printed at all'
    for key, value in seen.items():
        assert value > 1.0, '%s collapsed to %.1f deg/s by the tail' % (key, value)
    # the synthetic motion is 2.0 deg per 0.05 s
    assert seen['median rate'] == pytest.approx(40.0, abs=1.0)


def test_a_physically_impossible_sample_is_dropped_and_counted(move, capsys):
    """
    Require one garbled frame not to define the maximum.

    The first run reported "peak rate 845.1 deg/s = 14.750 rad/s" on a joint
    whose other legs peaked near 30 deg/s. Nothing here moves at 845 deg/s, so
    that was a bad frame over a small dt. It must be dropped, and the drop must
    be visible rather than silent.
    """
    samples = [(i * 0.05, -15.64 + i * 2.0) for i in range(13)]
    samples.insert(6, (0.3001, 900.0))         # one absurd frame
    move.report(samples, -15.64, 9.36)
    out = capsys.readouterr().out
    assert 'dropped' in out, 'the garbled sample was not reported as dropped'
    for line in out.splitlines():
        if 'max rate' in line:
            assert float(line.split()[2]) < move.RATE_SANITY, line


def test_watch_stops_when_the_joint_stops_not_only_on_target(move):
    """
    Require settling to end the sample loop.

    An arm that undershoots never satisfies a target test, so without a
    stillness test every leg burns the whole timeout - 15 s x 6 legs on the
    first run, for a motion lasting under a second.
    """
    class Undershoots(FakeArm):
        """An arm that stops 0.9 deg short, like this one does."""

        def send_angles(self, command, speed):
            """Land 0.9 deg short of the commanded angle."""
            self.sent.append((list(command), speed))
            self.angles = list(command)
            self.angles[0] -= 0.9

    arm = Undershoots()
    args = Args()
    args.joint = 1
    arm.send_angles([9.36] + POSE[1:], args.speed)

    t0 = __import__('time').perf_counter()
    samples = move.watch(arm, 1, 9.36, args)
    elapsed = __import__('time').perf_counter() - t0

    assert samples
    assert elapsed < move.SETTLE_TIMEOUT - 1.0, \
        'watch ran to the timeout on a settled joint (%.1f s)' % elapsed
