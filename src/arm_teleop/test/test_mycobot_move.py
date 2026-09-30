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
    device = '/dev/ttyTHS1'
    baud = 1000000
    host = None
    port = 9000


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
