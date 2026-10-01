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
import os
import pathlib
import sys
import types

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

    latency = False
    rate_degps = 21.0
    fresh_mode = None
    reps = 3
    speeds = None
    ramp = None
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


def test_the_test_suite_cannot_see_the_real_arm():
    """
    Prove the conftest guard is live, because its absence is silent.

    Without it, any test that calls connect() without a host inherits
    MYCOBOT_HOST from ~/.config/arm_station/ros.env and opens a socket to the
    robot on the bench. That is not a hypothetical: it happened on 2026-09-30,
    and it was caught only because the connection was refused. A test asserting
    the guard exists is cheaper than discovering it was removed.
    """
    assert os.environ.get('MYCOBOT_HOST') is None, \
        'conftest.py must strip the arm address; see its docstring'
    assert os.environ.get('MYCOBOT_PORT') is None

    # And the same hazard one layer down: ros.env carries ROS_DOMAIN_ID=16 and
    # the station discovers over the whole subnet, so without this these tests
    # join the graph the real control stack and the real arm live on.
    assert os.environ.get('ROS_DOMAIN_ID') == '97', \
        'tests must not run on the station graph'
    assert os.environ.get('ROS_AUTOMATIC_DISCOVERY_RANGE') == 'LOCALHOST'


def test_the_environment_supplies_the_address_like_the_probe_does(
        move, monkeypatch):
    """
    MYCOBOT_HOST works here too, which it did not until 2026-09-30.

    The probe read the environment and this script did not, so the address
    configured once in ros.env served reads and silently not moves. Two
    transports that resolve differently per script is the kind of difference
    nobody remembers at a bench.
    """
    monkeypatch.setenv('MYCOBOT_HOST', '192.0.2.1')       # RFC 5737, unroutable
    monkeypatch.setenv('MYCOBOT_PORT', '9')
    seen = {}

    def record(host, port):
        """Stand in for the socket transport."""
        seen['host'] = host
        seen['port'] = port
        return 'arm'

    fake = types.ModuleType('pymycobot')
    fake.MyCobot280Socket = record
    fake.MyCobot280 = record
    monkeypatch.setitem(sys.modules, 'pymycobot', fake)

    args = Args()
    args.host = None
    args.port = None
    args.device = '/nonexistent/ttyTHS1'      # so serial cannot be the path
    assert move.connect(args) == 'arm'
    assert seen == {'host': '192.0.2.1', 'port': 9}


def test_a_refused_relay_is_a_message_not_a_traceback(move, monkeypatch):
    """
    Say the relay is not running, and say nothing was commanded.

    This matters more here than in the probe: the operator has just asked for
    motion and is watching the arm. "Nothing was commanded" is the fact they
    need, and a ConnectionRefusedError from inside pymycobot does not carry it.
    """
    monkeypatch.setenv('MYCOBOT_HOST', '192.0.2.1')
    monkeypatch.setenv('MYCOBOT_PORT', '9')

    def refuse(*a, **kw):
        """Stand in for a closed port."""
        raise ConnectionRefusedError(111, 'Connection refused')

    fake = types.ModuleType('pymycobot')
    fake.MyCobot280Socket = refuse
    fake.MyCobot280 = refuse
    monkeypatch.setitem(sys.modules, 'pymycobot', fake)

    args = Args()
    args.host = None
    args.port = None
    with pytest.raises(SystemExit) as exc:
        move.connect(args)
    msg = str(exc.value)
    assert 'Nothing is listening' in msg
    assert 'nothing was commanded' in msg.lower(), 'the arm did not move'
    assert 'jetson_relay.py' in msg, 'it should name the fix'
    assert 'Traceback' not in msg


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
    samples = [(i * 0.02, -72.33 + i * 0.4) for i in range(30)]
    move.report(samples, -72.33, -60.33)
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
    samples = [(i * 0.02, -15.64 + i * 0.8) for i in range(30)]
    samples.insert(15, (0.3001, 900.0))        # one absurd frame
    move.report(samples, -15.64, 8.36)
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
    samples, _stats = move.watch(arm, 1, 9.36, args)
    elapsed = __import__('time').perf_counter() - t0

    assert samples
    assert elapsed < move.SETTLE_TIMEOUT - 1.0, \
        'watch ran to the timeout on a settled joint (%.1f s)' % elapsed


# ---------------------------------------------------------------------------
# The third run (2026-09-30) found that reads collapse to 2.6-11 Hz while the
# arm is MOVING, against ~100 Hz stationary. Differentiating a handful of
# sparse points is not a velocity measurement, so the numbers below come from
# timing instead.
# ---------------------------------------------------------------------------

def test_the_fit_recovers_a_known_dead_time_and_rate(move):
    """
    Require the two-parameter fit to be right before it is trusted on the arm.

    If every command takes t = t_dead + theta/omega, then several amplitudes
    separate the fixed overhead from the steady rate using only two timestamps
    per move - no differentiation, so sample density does not matter.
    """
    dead, omega = 0.55, 28.0
    thetas = [5.0, 10.0, 20.0, 30.0, 5.0, 10.0, 20.0, 30.0]
    times = [dead + x / omega for x in thetas]
    a, b = move.fit_line(thetas, times)
    assert a == pytest.approx(dead, abs=1e-6)
    assert 1.0 / b == pytest.approx(omega, abs=1e-6)


def test_the_fit_survives_the_sampling_granularity_it_will_actually_see(move):
    """
    Tolerate the 80-390 ms read spacing measured during motion.

    Settle time can only be resolved to about one read, so the fit has to be
    usable with that much noise on every point.
    """
    import random
    random.seed(7)
    dead, omega = 0.55, 28.0
    thetas = [5.0, 10.0, 20.0, 30.0, 5.0, 10.0, 20.0, 30.0]
    times = [dead + x / omega + random.uniform(-0.08, 0.08) for x in thetas]
    a, b = move.fit_line(thetas, times)
    assert a == pytest.approx(dead, abs=0.15)
    assert 1.0 / b == pytest.approx(omega, rel=0.15)


def test_a_degenerate_fit_does_not_divide_by_zero(move):
    """One amplitude repeated has no slope to find; say so, do not crash."""
    a, b = move.fit_line([10.0, 10.0, 10.0], [0.9, 0.95, 1.0])
    assert b == 0.0
    assert a == pytest.approx(0.95, abs=0.01)


def test_report_refuses_to_differentiate_sparse_samples(move, capsys):
    """
    Require the sparse case to decline rather than invent a number.

    The third run printed "median rate 60.0 deg/s" from two samples and
    "max rate 180.6 deg/s" from sampling jitter. Below MIN_SAMPLES_FOR_RATE
    the differences are not reported at all.
    """
    samples = [(0.6, -14.85), (0.9, -2.0), (1.2, 9.22)]
    move.report(samples, -14.85, 10.15)
    out = capsys.readouterr().out
    assert 'NOT differentiating' in out
    assert '--ramp' in out, 'the sparse case should point at the robust tool'
    assert 'median rate' not in out


def test_report_always_gives_the_timing_lower_bound(move, capsys):
    """
    Require travel-over-time, which needs only the first and last sample.

    It is a lower bound because it includes dead time and the ramp, and it is
    the one velocity figure here that does not depend on sample density.
    """
    samples = [(0.6, -14.85), (0.9, -2.0), (1.2, 9.22)]
    move.report(samples, -14.85, 10.15)
    out = capsys.readouterr().out
    assert 'travel / total' in out
    assert 'LOWER BOUND' in out


def test_report_surfaces_the_read_rate_and_the_retries(move, capsys):
    """
    Require the read rate to be visible per leg.

    ~100 Hz stationary against 2.6-11 Hz moving is the most consequential
    number found so far, and the second run hid it by swallowing failed reads
    with a bare continue.
    """
    samples = [(i * 0.1, -14.85 + i) for i in range(12)]
    move.report(samples, -14.85, 10.15,
                {'attempts': 40, 'raised': 20, 'malformed': 8})
    out = capsys.readouterr().out
    assert 'read rate here' in out
    assert 'read attempts' in out
    assert 'RETRIES' in out, 'failed reads should be called out, not buried'


def test_watch_counts_failures_instead_of_swallowing_them(move):
    """Require watch to report what it retried, not just what succeeded."""
    class Flaky(FakeArm):
        """An arm that raises on every other read."""

        def __init__(self):
            """Start with a call counter."""
            FakeArm.__init__(self)
            self.n = 0

        def get_angles(self):
            """Raise on odd calls, answer on even ones."""
            self.n += 1
            if self.n % 2:
                raise OSError('[Errno 5] Input/output error')
            return list(self.angles)

    arm = Flaky()
    args = Args()
    args.joint = 1
    arm.angles[0] = 9.36
    samples, stats = move.watch(arm, 1, 9.36, args)
    assert stats['raised'] > 0
    assert stats['attempts'] > len(samples)


def test_ramp_returns_its_fit_so_the_speed_table_can_use_it(move):
    """Require ramp() to hand back (dead time, rate), not just print them."""
    import inspect
    src = inspect.getsource(move.ramp)
    assert 'return t_dead, omega' in src
    assert src.count('return None') >= 2, \
        'the two unusable cases must return None, not fall through'


def test_a_read_quantised_ramp_point_is_excluded_from_the_fit(move):
    """
    Require sparse ramp points to be dropped, with the reason stated.

    MEASURED at speed 20: a 5 deg and a 10 deg move BOTH took ~0.60 s, which
    t = t_dead + theta/omega cannot produce - doubling the amplitude cost
    nothing. With reads 200-400 ms apart, a 0.6 s move is "whenever the second
    read landed". Their residuals were +/-0.11-0.14 s against +/-0.03 for the
    20 and 30 deg points.
    """
    import inspect
    src = inspect.getsource(move.ramp)
    assert 'MIN_RAMP_SAMPLES' in src
    assert 'EXCLUDED' in src
    assert move.MIN_RAMP_SAMPLES >= 3


def test_the_fit_is_better_without_the_quantised_points(move):
    """
    Show why the exclusion matters, on the real numbers from the arm.

    This is the actual measurement, kept as a test so the reasoning does not
    have to be taken on trust.
    """
    real = [(4.13, 0.63), (4.03, 0.60), (8.61, 0.59), (9.03, 0.62),
            (19.15, 1.33), (19.12, 1.21), (29.17, 1.74), (29.03, 1.68)]
    th = [x for x, _ in real]
    ts = [t for _, t in real]

    a_all, b_all = move.fit_line(th, ts)
    worst_all = max(abs(t - (a_all + b_all * x)) for x, t in real)

    big = real[4:]
    a_big, b_big = move.fit_line([x for x, _ in big], [t for _, t in big])
    worst_big = max(abs(t - (a_big + b_big * x)) for x, t in big)

    # MEASURED on these points: worst residual 0.143 s over all eight against
    # 0.060 s over the big four, a 2.4x improvement. Asserted at 2.0x so the
    # test states what the data shows rather than a rounder invented figure.
    assert worst_big < worst_all / 2.0, \
        'dropping the quantised points should tighten the fit'
    # the two fits agree on the RATE to 7.5 percent, which is the useful part;
    # they disagree more on dead time (0.324 s vs 0.424 s), which is why the
    # dead time is reported as a range in docs/mycobot-hardware.md
    assert 1.0 / b_big == pytest.approx(1.0 / b_all, rel=0.10)
    assert a_big > a_all, 'dropping the quantised points raises the dead time'
    # and the rate is nowhere near the URDF's guess of 57.3 deg/s
    assert 1.0 / b_all < 30.0


def test_speed_table_caps_every_speed_it_is_given(move):
    """
    Require MAX_SPEED to hold even in the table mode.

    The table exists so nobody extrapolates; it must not become a way to ask
    for speed 100 by the back door.
    """
    import inspect
    src = inspect.getsource(move.speed_table)
    assert 'min(int(s), MAX_SPEED)' in src


# ---------------------------------------------------------------------------
# The speed table (2026-09-30) came out non-monotonic - 17.5, 57.3, 47.2,
# 32.9 deg/s as speed ROSE - which is impossible. The cause was legs
# terminating before the joint arrived, and these guard the fix.
# ---------------------------------------------------------------------------

def test_stillness_alone_does_not_count_as_arrival(move):
    """
    Require the joint to be NEAR its target before stillness ends the wait.

    Reads 100-400 ms apart can return the same value twice running while the
    joint is still moving, which let one 30 deg leg stop 1.40 deg short in
    1.28 s where the same motion took 1.68-1.74 s elsewhere.
    """
    import inspect
    src = inspect.getsource(move.watch)
    assert 'ARRIVE_NEAR' in src
    assert 'still and near' in src, \
        'stillness must be conjoined with being near the target'
    assert move.ARRIVE_NEAR > 1.06, \
        'must exceed the measured 0.8-1.06 deg undershoot or nothing arrives'


def test_a_leg_that_stops_short_is_excluded_from_the_fit(move):
    """Require a short leg to be dropped, not fitted as though it arrived."""
    import inspect
    src = inspect.getsource(move.ramp)
    assert 'MAX_SHORTFALL' in src
    assert 'stopped' in src and 'short' in src
    assert 0.0 < move.MAX_SHORTFALL < 2.0


def test_the_motion_end_comes_from_the_data_not_from_noticing(move):
    """
    Require the timing to use the last moving sample.

    Detection latency is up to one read - 100-400 ms while moving - and
    including it in every leg is a large fraction of a one second motion.
    Deriving the end from the samples removes it entirely.
    """
    import inspect
    src = inspect.getsource(move.ramp)
    assert 't_end' in src
    assert 'reversed(samples)' in src
    assert 'pairs.append((travel, t_end))' in src, \
        'the fit must use the derived end, not the wall clock'


def test_the_threshold_separates_the_real_arrived_and_short_legs(move):
    """
    Check the guard against every leg measured on 2026-09-30.

    Legs that arrived fell 0.77-1.06 deg short whatever the amplitude; legs
    that stopped early fell 1.40-1.49 deg short. The threshold has to split
    those, and it has to be ABSOLUTE to do it - the undershoot is a fixed
    offset, so 9.23/10 = 0.923 is a GOOD 10 deg leg while 28.60/30 = 0.953 is
    a BAD 30 deg one, and no fraction can reject the second while keeping the
    first.
    """
    arrived = [(10, 9.23), (10, 9.04), (10, 8.95), (10, 9.05),
               (20, 19.15), (20, 19.04), (20, 19.12),
               (30, 29.17), (30, 29.04), (30, 29.12)]
    short = [(30, 28.60), (20, 18.51), (20, 18.60), (10, 8.51)]

    for cmd, travel in arrived:
        assert cmd - travel <= move.MAX_SHORTFALL, \
            'a leg that arrived (%d deg, %.2f) would be rejected' % (cmd, travel)
    for cmd, travel in short:
        assert cmd - travel > move.MAX_SHORTFALL, \
            'a leg that stopped short (%d deg, %.2f) would be accepted' % (cmd, travel)

    # and demonstrate that no fractional threshold could have done this
    worst_arrived_frac = min(t / c for c, t in arrived)
    best_short_frac = max(t / c for c, t in short)
    assert worst_arrived_frac < best_short_frac, \
        'a fractional threshold would have worked after all; simplify this'


def test_latency_mode_exists_and_does_not_rest_on_the_idle_read_claim(move):
    """
    Require the dead-time measurement, without its original justification.

    This test used to assert the docstring explained that the arm is IDLE
    until motion starts, so reads run at full rate. That claim was measured
    and FALSIFIED - 1.7-8.6 Hz, median 3.6 - so the test now requires the
    measurement to stand on the three-way split instead: the send timed
    separately, is_moving() polled rather than get_angles(), and the travel
    already done back-corrected out.
    """
    import inspect
    src = inspect.getsource(move.latency)
    assert 'is_moving()' in src
    assert 't_send' in src
    assert 'corrected' in src


def test_fresh_mode_is_opt_in_and_announces_itself(move):
    """
    Require the arm-setting change to be explicit, loud and reversible.

    set_fresh_mode alters configuration ON THE ARM, which is the category the
    user asked to be consulted about. Approved 2026-09-30, but only as an
    opt-in: default None means leave it alone, and the script must print what
    it is changing, from what, and how to undo it.
    """
    src = pathlib.Path(MOVE).read_text()
    assert '.set_fresh_mode(' in src
    assert 'default=None' in src, 'fresh mode must default to leaving it alone'
    assert 'CHANGING A SETTING ON THE ARM' in src
    assert 'Undo with --fresh-mode' in src
    assert 'power' in src and 'cycle' in src, \
        'must flag that persistence across a power cycle is unverified'
    # and it must read the old value first, so the undo is knowable
    assert 'get_fresh_mode()' in src


def test_latency_no_longer_claims_the_arm_is_idle_at_100_hz(move):
    """
    Guard against the falsified claim coming back.

    The docstring asserted that reads run at ~100 Hz before motion starts, so
    dead time would resolve to ~10 ms. MEASURED: 1.7-8.6 Hz, median 3.6, and
    the joint had already travelled 7-13 deg of a 20 deg command by the first
    read. The figure that produced - 556 ms - was "time to my first successful
    read", and it overstated the problem.
    """
    import inspect
    doc = inspect.getdoc(move.latency) or ''
    assert 'FALSIFIED' in doc, 'the falsified claim should stay recorded'
    assert '100 Hz' not in doc.split('FALSIFIED')[0].split('claimed')[-1] \
        or 'was FALSIFIED' in doc


def test_latency_separates_the_send_from_the_arms_response(move):
    """
    Require send_angles() to be timed on its own.

    It sat inside every previous "dead time" figure unannounced. A bridge can
    send without waiting, so time spent blocking in send_angles is ours to fix
    and must not be attributed to the arm.
    """
    import inspect
    src = inspect.getsource(move.latency)
    assert 't_send = time.perf_counter() - t0' in src
    assert 'is_moving()' in src, \
        'detection should poll is_moving (2 ms) not get_angles (9 ms)'
    report = inspect.getsource(move.latency)
    assert 'send_angles() blocks' in report
    assert 'OURS to' in report, 'the report must attribute the send time to us'


def test_latency_back_corrects_for_travel_already_done(move):
    """
    Require the correction that turned 556 ms into ~150 ms.

    At 21 deg/s an 8.5 deg head start is 0.40 s of motion that had already
    happened before the first read landed. Subtracting it tightened the spread
    from 259 ms to 111 ms across twelve reps, which is what a correction
    removing a real confound looks like.
    """
    import inspect
    src = inspect.getsource(move.latency)
    assert 'rate_degps' in src
    assert 'corrected' in src
    assert 'back-correct' in src.lower() or 'back-corrected' in src.lower()


def test_latency_headlines_only_the_reps_that_needed_no_correction(move):
    """
    Require the two populations to be reported apart.

    MEASURED, fresh mode 1, twelve reps: SIX polled at 25-64 Hz and caught
    onset with 0.00 deg travelled (31-78 ms, median 50); the other SIX polled
    at 1.8-3.3 Hz and only saw the joint after 11.4-11.7 deg. A single median
    over both hides a 20x difference in how well each was measured.
    """
    import inspect
    src = inspect.getsource(move.latency)
    assert 'cleans' in src
    assert 'BIMODAL' in src or 'bimodal' in src
    assert 'the measurement' in src, 'the clean reps must be labelled as such'
    assert 'not independent evidence' in src, \
        'the corrected reps must be labelled as weak evidence'


def test_latency_says_so_when_no_rep_caught_onset(move):
    """
    Require the all-confounded case to downgrade itself to an upper bound.

    That is exactly what the previous run was - 0 of 12 clean - and it got
    reported as a firm 556 ms.
    """
    import inspect
    src = inspect.getsource(move.latency)
    assert 'NONE did' in src
    assert 'upper bound' in src


def test_the_clean_and_corrected_populations_from_the_arm_are_consistent(move):
    """
    Check the real numbers agree, which is why 44-50 ms is believable.

    Kept as a test so the reasoning is re-checkable rather than trusted.
    """
    clean = [0.044, 0.050, 0.040, 0.078, 0.070, 0.031]
    corrected = [0.004, 0.005, 0.056, 0.055, 0.009, 0.011]
    assert max(clean) < 0.10, 'clean reps should all be well under 100 ms'
    assert max(corrected) < 0.10, 'corrected reps should agree in magnitude'
    # but the corrected ones are far more scattered relative to their size,
    # which is why they are not the headline
    spread = lambda xs: (max(xs) - min(xs)) / (sum(xs) / len(xs))   # noqa: E731
    assert spread(corrected) > spread(clean), \
        'if the corrected reps were the tighter set, prefer them instead'


def test_a_negative_corrected_dead_time_is_not_reported_as_valid(move):
    """
    Reject the impossible rather than averaging it in.

    MEASURED in fresh mode 0: two reps corrected to -0.358 s, and the run
    printed "min -0.358" inside the summary as though it were data. A negative
    dead time cannot exist.
    """
    import inspect
    src = inspect.getsource(move.latency)
    assert 'overlaps' in src
    assert 'c >= 0.0' in src, 'negative corrections must be filtered out'
    assert 'NEGATIVE' in src, 'and the exclusion must be visible'


def test_overlap_is_diagnosed_not_just_discarded(move):
    """
    Require the impossible value to be explained.

    18.19 deg inside 0.51 s implies >=36 deg/s where the ramp says 21 at this
    speed, so the travel was not all caused by the command being timed - the
    sequential queue let the previous move still be running. That is the
    unbounded-backlog hazard, observed, and it is worth more than a discard.
    """
    import inspect
    src = inspect.getsource(move.latency)
    assert 'COMMAND OVERLAP' in src
    assert 'backlog' in src
    assert 'deg/s implied' in src, 'the report should show the arithmetic'


def test_the_output_has_no_doubled_percent_signs(move):
    """
    Guard a formatting slip that reached the user's terminal.

    The run printed "a 5%% error in --rate-degps" because %% was written
    inside a plain print() rather than a %-format string, so nothing collapsed
    it.
    """
    src = pathlib.Path(MOVE).read_text()
    for line in src.splitlines():
        stripped = line.strip()
        if not stripped.startswith(('print(', "'", '"')):
            continue
        if '%%' in stripped and '% (' not in line and '% ' not in line.split('%%')[-1]:
            raise AssertionError('literal %%%% will reach the terminal: %s' % stripped)


def test_fresh_mode_1_measurably_improved_clean_detection(move):
    """
    Record the control result, with the poll method held constant.

    fresh mode 1: 6 of 12 reps caught onset cleanly.
    fresh mode 0: 1 of 12.

    Fisher exact one-sided p = 0.034. The tool was identical across both runs,
    so refresh mode is the variable - which the previous pair of runs could not
    establish, because the poll method changed at the same time.
    """
    from math import comb

    def fisher(a, b, c, d):
        """One-sided Fisher exact probability."""
        n = a + b + c + d
        tot = 0.0
        for aa in range(0, min(a + b, a + c) + 1):
            bb, cc, dd = a + b - aa, a + c - aa, n - (a + b) - (a + c) + aa
            if bb < 0 or cc < 0 or dd < 0:
                continue
            if aa >= a:
                tot += comb(a + b, aa) * comb(c + d, cc) / comb(n, a + c)
        return tot

    assert fisher(6, 6, 1, 11) < 0.05
