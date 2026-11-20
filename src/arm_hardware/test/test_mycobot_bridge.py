"""
Hold up the command path before it is ever pointed at a servo.

This node can move the arm, so the guards here are the difference between a
bug and a damaged robot. Three of them exist because D-020 named traps in the
chosen plugin that have no symptom until the arm is live:

  - its command message is RAGGED, twelve names against seven positions once a
    gripper is fitted, so pairing by index silently drives the wrong joints
  - it has no on_activate, so the first command can come from the URDF's home
    pose rather than from wherever the arm is standing
  - a wrong-length state message throws inside controller_manager's read

The slew limiter is the one to read first. It is the only thing standing
between a controller that asks for a 76-degree jump and an arm that tries to
take it in one command.
"""
import importlib
import math
import os
import pathlib
import signal
import socket
import subprocess
import sys
import threading
import time
import types

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1]
SOURCE = PKG / 'arm_hardware' / 'mycobot_bridge.py'

JOINTS = ['joint%d' % i for i in range(1, 7)]
# Firmware limits in degrees, as this arm reports them. J5 is asymmetric.
MIN_DEG = [-168.0, -140.0, -150.0, -150.0, -155.0, -180.0]
MAX_DEG = [168.0, 140.0, 150.0, 150.0, 160.0, 180.0]
# The pose the arm was actually standing in after recovery, 2026-10-01.
POSE_DEG = [0.87, -0.17, -0.70, -0.26, 0.43, -0.43]


@pytest.fixture
def mod():
    """Import the node module. rclpy and sensor_msgs are real and installed."""
    sys.path.insert(0, str(PKG))
    return importlib.reload(
        importlib.import_module('arm_hardware.mycobot_bridge'))


class FakeArm:
    """Records every command. Reads come back from a fixed pose."""

    def __init__(self, pose=None):
        """Start at the given pose, recording nothing yet."""
        self.pose = list(pose if pose is not None else POSE_DEG)
        self.commanded = []
        self.fresh = []

    def get_angles(self):
        """Return the pose this fake was built with."""
        return list(self.pose)

    def send_angles(self, pose, speed):
        """Record the command without moving anything."""
        self.commanded.append((list(pose), speed))

    def get_fresh_mode(self):
        """Report the factory default."""
        return 0

    def set_fresh_mode(self, value):
        """Record the change."""
        self.fresh.append(value)


def _bare(mod, arm=None, max_step=0.84, limits=None, resend=False,
          divergence=1e9, lead=None):
    """
    Build a bridge object with only the fields the command path uses.

    divergence defaults to effectively unlimited so each test exercises the
    one guard it names; the divergence guard has its own tests below. The
    first version of this helper returned a single value for EVERY parameter
    lookup, which made the limit 0.0, refused every command, and failed eight
    tests that were about something else.

    The stiction lead is OFF unless a test asks for it, so every test written
    before it existed still tests the bridge it was written for.
    """
    node = object.__new__(mod.MycobotBridge)
    node.arm = arm if arm is not None else FakeArm()
    node.joint_names = list(JOINTS)
    node.limits = limits if limits is not None else [
        (MIN_DEG[i] + mod.LIMIT_MARGIN, MAX_DEG[i] - mod.LIMIT_MARGIN)
        for i in range(6)]
    node.signs = [1.0] * 6
    node.offsets = [0.0] * 6
    node.target_deg = list(POSE_DEG)
    node.sent_deg = list(POSE_DEG)
    node.measured_deg = list(POSE_DEG)
    node.refused = 0
    node.last_refusal_log = None
    node.skipped_reads = 0
    node.last_write_time = None
    node.last_read_time = None
    node.max_step = max_step
    node.speed = mod.MEASURED_SPEED
    node.have_command = False
    node.writes = 0
    node.clamped = 0
    node.get_logger = lambda: types.SimpleNamespace(
        info=lambda m: None, warning=lambda m: None, error=lambda m: None)
    params = {'resend_held_target': resend,
              'max_command_divergence_deg': divergence,
              'settle': mod.SETTLE_S}
    node.get_parameter = lambda name: types.SimpleNamespace(
        value=params[name])
    node.trace = None
    node.published = []
    node.measured = []
    node.pub = types.SimpleNamespace(publish=node.published.append)
    node.measured_pub = types.SimpleNamespace(publish=node.measured.append)
    node.sent_published = 0
    node.get_clock = lambda: types.SimpleNamespace(
        now=lambda: types.SimpleNamespace(
            to_msg=lambda: mod.JointState().header.stamp))
    node.lead = list(lead) if lead is not None else [0.0] * 6
    node.reset_lead(POSE_DEG)
    return node


def _msg(names, positions):
    """Build a JointState-shaped object, ragged ones included."""
    return types.SimpleNamespace(name=list(names), position=list(positions))


# --------------------------------------------------- D-020 trap 1: ragged

def test_a_ragged_command_message_does_not_drive_the_wrong_joints(mod):
    """
    THE trap. Twelve names against seven positions, and zip is silently wrong.

    Once a gripper is fitted the plugin's command message carries every joint
    name in the ros2_control system but only as many positions as it has
    command interfaces. Pairing by index then hands joint4 the number meant
    for something else, with no error, and the arm moves. Matching by name is
    immune, and so is the reordering case below.
    """
    names = JOINTS + ['grip%d' % i for i in range(6)]
    positions = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]
    got = mod.match_by_name(_msg(names, positions), JOINTS)
    assert got == {'joint1': 0.1, 'joint2': 0.2, 'joint3': 0.3,
                   'joint4': 0.4, 'joint5': 0.5, 'joint6': 0.6}


def test_reordered_names_still_match_correctly(mod):
    """Nothing promises the plugin orders its names the way the URDF does."""
    names = ['joint6', 'joint1', 'joint4']
    got = mod.match_by_name(_msg(names, [6.0, 1.0, 4.0]), JOINTS)
    assert got == {'joint6': 6.0, 'joint1': 1.0, 'joint4': 4.0}


def test_joints_we_do_not_drive_are_ignored(mod):
    """A gripper's mimic joints are not ours to command."""
    got = mod.match_by_name(
        _msg(['gripper_base', 'joint2'], [9.0, 2.0]), JOINTS)
    assert got == {'joint2': 2.0}


@pytest.mark.parametrize('bad', [float('nan'), float('inf'),
                                 float('-inf'), None, 'x'])
def test_an_unusable_position_is_dropped_not_commanded(mod, bad):
    """
    The NaN case is the realistic one, and it is D-020's second trap.

    The plugin has no on_activate, so its command interface holds NaN until
    something writes to it. Seeding initial_value in the URDF is the primary
    fix; dropping NaN here is the belt to that braces, because a NaN reaching
    send_angles is an arm commanded to nowhere.
    """
    got = mod.match_by_name(_msg(['joint1', 'joint2'], [bad, 2.0]), JOINTS)
    assert got == {'joint2': 2.0}


def test_an_empty_message_is_not_a_command(mod):
    """A message with nothing in it must not latch anything."""
    assert mod.match_by_name(_msg([], []), JOINTS) == {}


# ------------------------------------------------------- the slew limiter

def test_slew_never_steps_further_than_allowed(mod):
    """The whole safety property, stated directly."""
    assert mod.slew(0.0, 100.0, 1.0) == 1.0
    assert mod.slew(0.0, -100.0, 1.0) == -1.0


def test_slew_arrives_exactly_rather_than_overshooting(mod):
    """A limiter that overshoots its target would oscillate around it."""
    assert mod.slew(0.0, 0.3, 1.0) == 0.3
    assert mod.slew(5.0, 5.0, 1.0) == 5.0


def test_a_jump_leaves_as_one_step_when_allowed_through(mod):
    """
    The reason the slew limiter exists, with the real numbers.

    arm.ros2_control.xacro seeds the position COMMAND interface with the
    URDF's home pose, which it must or the plugin streams NaN for the whole
    activation window. But the model's home is not where the arm is standing:
    initial_positions.yaml has joint3 at -1.33 rad, -76 degrees, and the arm
    was standing at -0.70. So the first controller command is a 76-degree
    jump, and without this limiter the bridge would hand it to send_angles
    whole.
    """
    arm = FakeArm()
    node = _bare(mod, arm, max_step=0.84, divergence=1e9)
    node.on_command(_msg(['joint3'], [math.radians(-76.2)]))
    node.on_write()
    assert len(arm.commanded) == 1
    first = arm.commanded[0][0]
    travelled = abs(first[2] - POSE_DEG[2])
    assert travelled == pytest.approx(0.84, abs=1e-6), \
        'a 76 degree jump must leave as one 0.84 degree step'


def test_it_keeps_stepping_until_it_arrives(mod):
    """A ramp that stalls short of the target is not a ramp."""
    arm = FakeArm()
    node = _bare(mod, arm, max_step=1.0)
    node.on_command(_msg(['joint1'], [math.radians(POSE_DEG[0] + 5.0)]))
    for _ in range(20):
        node.on_write()
    assert arm.commanded[-1][0][0] == pytest.approx(POSE_DEG[0] + 5.0)
    assert len(arm.commanded) >= 5, 'it should have taken several steps'


def test_the_step_is_derived_from_the_measured_rate(mod):
    """
    The ceiling is a measurement, not a preference.

    Only speed 20 has ever been measured on this arm, at about 21 deg/s. A
    slew ceiling above that means the commanded pose outruns the real one,
    and then nothing the controller does stops the arm promptly.
    """
    assert mod.MEASURED_DEGPS == pytest.approx(21.0)
    assert mod.MEASURED_SPEED == 20
    assert mod.DEFAULT_WRITE_HZ + mod.DEFAULT_READ_HZ < mod.RELAY_CEILING_HZ


def test_the_real_startup_lunge_is_refused_outright(mod):
    """
    WHAT ACTUALLY HAPPENED on 2026-10-01, and why the limiter was not enough.

    The plugin's STATE interface carries initial_value from the URDF, which
    mock hardware needs and a real arm does not. For the 2.5 s the bridge
    takes to connect, the plugin reports the URDF home as though it were
    measured. arm_trajectory_controller activated inside that window, latched
    the home pose as its hold target and published it, and the bridge drove
    the arm 75 degrees to get there. Slew limited into a gentle ramp, which
    is why nothing broke, but nobody asked for it.

    initial_value on a STATE interface is a lie with a lifetime, and a
    controller believes it and acts on it. Seeding the COMMAND interface,
    which is what D-020's trap names, prevents NaN and does nothing
    whatsoever about this.
    """
    arm = FakeArm()
    node = _bare(mod, arm, divergence=mod.MAX_COMMAND_DIVERGENCE_DEG)
    node.on_command(_msg(['joint3'], [math.radians(-76.2)]))
    for _ in range(50):
        node.on_write()
    assert arm.commanded == [], 'the arm must not travel to a stale target'
    assert node.refused == 1
    assert node.have_command is False


def test_a_normal_setpoint_beside_the_measured_pose_is_accepted(mod):
    """
    A guard that refuses everything is not a guard, it is a brake.

    The trajectory controller interpolates at 100 Hz, so a legitimate
    setpoint always sits beside the current state. If this test ever fails
    the guard has become too tight to control the arm through.
    """
    arm = FakeArm()
    node = _bare(mod, arm, divergence=mod.MAX_COMMAND_DIVERGENCE_DEG)
    node.on_command(_msg(['joint1'], [math.radians(POSE_DEG[0] + 2.0)]))
    for _ in range(20):
        node.on_write()
    assert node.refused == 0
    assert arm.commanded, 'a plausible command must still reach the arm'
    assert arm.commanded[-1][0][0] == pytest.approx(POSE_DEG[0] + 2.0)


def test_the_refusal_is_throttled_not_logged_every_tick(mod):
    """
    A controller holding a stale target republishes it at 100 Hz.

    Logging each refusal would bury every other message in the launch output.
    Logging it ONCE was the first version, and it let the one message that
    explained the problem scroll away under everything else - so it repeats,
    every few seconds, until the cause is fixed.
    """
    said = []
    node = _bare(mod, divergence=mod.MAX_COMMAND_DIVERGENCE_DEG)
    node.get_logger = lambda: types.SimpleNamespace(
        info=lambda m: None, warning=lambda m: None, error=said.append)
    for _ in range(25):
        node.on_command(_msg(['joint3'], [math.radians(-76.2)]))
    assert node.refused == 25
    assert len(said) == 1, 'it should say it once'
    assert 'initial_value' in said[0], 'and name the cause'


def test_the_guard_does_not_latch_once_a_command_has_been_accepted(mod):
    """
    THE regression this guard caused, pinned so it cannot come back.

    The first version refused any divergent command, forever. On the first
    real teleop session that froze the arm a second in: cartesian_teleop
    commanded faster than the arm could follow, the gap crossed 15 degrees,
    and every command after was refused. With closed_loop false nothing ever
    pulled the target back, so no key could clear it.

    cartesian_teleop's own _yield_if_diverged documents that exact design as
    a bug it had already fixed. Once a command has been accepted the
    controller provably has real state, so divergence only means lag - which
    the slew limiter bounds - and refusing it is a latch.
    """
    arm = FakeArm()
    node = _bare(mod, arm, divergence=mod.MAX_COMMAND_DIVERGENCE_DEG)
    # A plausible first command: accepted, which proves real state.
    node.on_command(_msg(['joint1'], [math.radians(POSE_DEG[0] + 2.0)]))
    assert node.have_command is True
    # Now teleop runs ahead, as it did with the old velocity limit.
    node.on_command(_msg(['joint1'], [math.radians(POSE_DEG[0] + 40.0)]))
    for _ in range(10):
        node.on_write()
    assert node.refused == 0, 'a runtime divergence must not be refused'
    assert arm.commanded, 'the arm must keep following, slew limited'
    stepped = arm.commanded[-1][0][0] - POSE_DEG[0]
    assert stepped <= 10 * node.max_step + 2.0 + 1e-6, \
        'and still no faster than the limiter allows'


def test_the_guard_is_still_armed_before_any_command(mod):
    """
    Disarming at runtime must not disarm it at startup.

    The startup case is what the guard exists for: before the first accepted
    command, divergence means the controller is acting on the URDF's
    initial_value. Refusing there is correct - the arm has not moved, and the
    cause is unambiguous.
    """
    node = _bare(mod, divergence=mod.MAX_COMMAND_DIVERGENCE_DEG)
    assert node.have_command is False
    assert node.diverges({'joint3': math.radians(-76.2)}) is True


def test_divergence_is_measured_from_what_the_arm_reports(mod):
    """
    Against MEASURED, not against the last target.

    Measuring from the target would make the guard self-consistent and
    useless: a controller walking the target away from reality would never
    trip it, which is precisely the failure it exists for.
    """
    node = _bare(mod, divergence=10.0)
    node.measured_deg = [0.0] * 6
    node.target_deg = [50.0] * 6
    node.sent_deg = [50.0] * 6
    assert node.diverges({'joint1': math.radians(45.0)}) is True
    assert node.diverges({'joint1': math.radians(5.0)}) is False


# --------------------------------------------------------- limits and holds

def test_a_command_past_the_firmware_limit_is_clamped(mod):
    """
    Clamped against the FIRMWARE's limits, not the URDF's.

    The URDF was looser than the firmware on four of six joints until
    2026-09-30, and the firmware is the thing that actually stops the joint.
    Since 2026-11-20, with enforce_command_limits off, this is the one
    joint-space layer beneath teleop on the real arm.
    """
    node = _bare(mod)
    node.on_command(_msg(['joint2'], [math.radians(999.0)]))
    assert node.target_deg[1] == pytest.approx(MAX_DEG[1] - mod.LIMIT_MARGIN)
    assert node.clamped == 1


def test_clamping_the_negative_side_too(mod):
    """A guard on one side only is the classic sign-dependent bug."""
    node = _bare(mod)
    node.on_command(_msg(['joint5'], [math.radians(-999.0)]))
    assert node.target_deg[4] == pytest.approx(MIN_DEG[4] + mod.LIMIT_MARGIN)


def test_nothing_is_commanded_before_a_command_arrives(mod):
    """
    Activation with no command must not produce motion.

    The bridge seeds its target from the ARM, not from the URDF, so until a
    controller says otherwise its idea of where the arm should be is where the
    arm is. Combined with this guard, bringing the stack up cannot move
    anything by itself.
    """
    arm = FakeArm()
    node = _bare(mod, arm)
    for _ in range(10):
        node.on_write()
    assert arm.commanded == []


def test_a_target_already_held_is_not_resent(mod):
    """
    The relay takes one client and sustained 55 Hz; repeats are not free.

    The servos hold position on their own, so re-sending a reached target
    spends budget the read path needs.
    """
    arm = FakeArm()
    node = _bare(mod, arm)
    node.on_command(_msg(['joint1'], [math.radians(POSE_DEG[0])]))
    for _ in range(10):
        node.on_write()
    assert arm.commanded == []


def test_every_command_carries_the_measured_speed(mod):
    """The slew ceiling is derived from this speed, so it must be this speed."""
    arm = FakeArm()
    node = _bare(mod, arm)
    node.on_command(_msg(['joint1'], [math.radians(POSE_DEG[0] + 10.0)]))
    for _ in range(30):
        node.on_write()
    assert {speed for _, speed in arm.commanded} == {mod.MEASURED_SPEED}


def test_a_failed_send_does_not_advance_what_we_think_was_sent(mod):
    """
    If the socket drops mid-command, the arm did not get there.

    Advancing sent_deg on a failed write would make the next step measure
    from a position the arm never reached, so the ramp would skip ahead by
    exactly the amount that was lost.
    """
    class Broken(FakeArm):
        """An arm whose socket has gone away."""

        def send_angles(self, pose, speed):
            """Fail the way a closed socket fails."""
            raise OSError(104, 'Connection reset by peer')

    node = _bare(mod, Broken())
    before = list(node.sent_deg)
    node.on_command(_msg(['joint1'], [math.radians(POSE_DEG[0] + 10.0)]))
    node.on_write()
    assert node.sent_deg == before
    assert node.writes == 0


# ------------------------------------------- reads while the arm is driven

class _Reads(FakeArm):
    """Counts reads, so a test can see which ones were skipped."""

    def __init__(self):
        """Start with no reads taken."""
        super().__init__()
        self.reads_taken = 0

    def get_angles(self):
        """Count, then answer."""
        self.reads_taken += 1
        return super().get_angles()


def _readable(mod, clock):
    """Build a bridge whose on_read can run, on a controllable clock."""
    node = _bare(mod, _Reads())
    node.report = lambda: None
    node.bad_reads = node.consecutive_bad = node.reads = 0
    node.complained = False
    node.get_clock = lambda: types.SimpleNamespace(
        now=lambda: types.SimpleNamespace(
            to_msg=lambda: mod.JointState().header.stamp))
    # The clock is installed by each test's monkeypatch, never here: assigning
    # mod.time.monotonic directly would replace time.monotonic for the whole
    # process, and only a monkeypatch puts it back.
    return node


def test_no_reads_at_all_while_the_arm_is_being_driven(mod, monkeypatch):
    """
    THE fix for "still super laggy and still kinda freezes". Zero, not fewer.

    Measured on 2026-10-01 with scripts/mycobot_stream_timing.py: streaming
    send_angles alone ran at 25.3 commands a second through the relay with
    the worst command back in 30.7 ms, while a read every fifth tick produced
    ~558 ms stalls. Any read while the arm moves is roughly a coin-flip on a
    half-second freeze. The previous version cut reads to 2 Hz while driving,
    which is two such coin-flips a second - and that is what the operator felt.
    """
    clock = [1000.0]
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    node = _readable(mod, clock)
    for _ in range(30):                        # 2 s of driving at 15 Hz
        clock[0] += 1.0 / 15
        node.last_write_time = clock[0]
        node.on_read()
    assert node.arm.reads_taken == 0, \
        'not one read may go out while commanding; got %d' \
        % node.arm.reads_taken


def test_reads_wait_out_the_settle_window(mod, monkeypatch):
    """
    The last move has to finish before the first read is risked.

    Unstalled 8 degree moves landed within 1.5 deg in 0.38 to 0.61 s, so a
    read issued sooner can catch the arm still moving and stall.
    """
    clock = [1000.0]
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    node = _readable(mod, clock)
    node.last_write_time = clock[0]
    clock[0] += mod.SETTLE_S * 0.9
    node.on_read()
    assert node.arm.reads_taken == 0, 'too early: inside the settle window'
    clock[0] += mod.SETTLE_S * 0.2
    node.on_read()
    assert node.arm.reads_taken == 1, 'settled: the read should go out'


def test_reads_return_to_full_rate_when_the_arm_is_idle(mod, monkeypatch):
    """
    Once settled, every tick reads, or RViz would hold a stale pose for good.

    And each of those reads is published on the measured topic as well as
    the state topic, so the truth is always available somewhere.
    """
    clock = [1000.0]
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    node = _readable(mod, clock)
    node.last_write_time = clock[0] - 10.0     # long idle
    for _ in range(10):
        clock[0] += 1.0 / 15
        node.on_read()
    assert node.arm.reads_taken == 10
    assert node.skipped_reads == 0
    assert len(node.measured) == 10


def test_the_sent_pose_keeps_state_moving_while_driving(mod):
    """
    The model in RViz must not freeze while the operator drives.

    With no reads, the only pose this node has is the one it commanded. Each
    write publishes it, so state moves at the write rate rather than sitting
    still until the arm stops - which is exactly how the lag looked from the
    operator's chair.
    """
    node = _bare(mod)
    node.on_command(_msg(['joint1'], [math.radians(POSE_DEG[0] + 5.0)]))
    for _ in range(10):
        node.on_write()
    assert node.published, 'each write must publish state'
    assert len(node.published) == node.writes
    last = node.published[-1]
    assert list(last.name) == JOINTS
    assert last.position[0] == pytest.approx(
        math.radians(node.sent_deg[0]), abs=1e-9), \
        'state must be what was SENT, exactly'


def test_the_measured_topic_never_carries_a_sent_pose(mod):
    """
    The truth has to survive somewhere, unmixed.

    Publishing the commanded pose as state is the right call for a smooth
    RViz and the wrong one for knowing where the arm is. The measured topic is
    how both stay possible: it only ever gets what was READ.
    """
    node = _bare(mod)
    node.on_command(_msg(['joint1'], [math.radians(POSE_DEG[0] + 5.0)]))
    for _ in range(10):
        node.on_write()
    assert node.published
    assert node.measured == [], 'a sent pose leaked onto the measured topic'


def test_a_write_marks_the_arm_as_driven(mod):
    """The throttle is keyed off writes that actually went out."""
    node = _bare(mod)
    node.on_command(_msg(['joint1'], [math.radians(POSE_DEG[0] + 5.0)]))
    assert node.last_write_time is None
    node.on_write()
    assert node.last_write_time is not None


# ------------------------------------------------------------- the mapping

def test_the_command_mapping_inverts_the_state_mapping(mod):
    """
    A sign correction has to hold in both directions or it is worse than none.

    The state path applies sign and offset going out; the command path must
    undo them coming in. If only one side is corrected, the arm reads right
    and moves wrong - which is the most confusing failure available.
    """
    node = _bare(mod)
    node.signs = [1.0, -1.0, 1.0, 1.0, 1.0, 1.0]
    node.offsets = [0.0, 10.0, 0.0, 0.0, 0.0, 0.0]
    # to_radians is what the state path publishes for a raw -30 deg reading.
    published = mod.to_radians([-30.0] * 6, node.signs, node.offsets)
    node.on_command(_msg(['joint2'], [published[1]]))
    assert node.target_deg[1] == pytest.approx(-30.0), \
        'commanding back what was published must ask for the same place'


def test_degrees_and_radians_round_trip(mod):
    """The one conversion everything else is built on."""
    assert mod.to_degrees([math.pi, 0.0]) == pytest.approx([180.0, 0.0])


# -------------------------------------------------------------- provenance

def test_it_says_it_can_move_the_arm(mod):
    """
    The read-only sibling promises it cannot; this one must promise it can.

    Someone choosing between two nodes at a bench with a live robot should
    not have to read the code to find out which is which.
    """
    source = SOURCE.read_text()
    assert 'CAN move the arm' in source
    assert 'CANNOT RUN AT THE SAME TIME' in source


def test_the_read_only_sibling_is_still_read_only(mod):
    """
    Importing from it must not have given it a command path.

    This node imports helpers out of mycobot_state_bridge rather than
    duplicating them. That is fine, but the guarantee the other node makes is
    load-bearing, so it is re-checked from here too.
    """
    state = (PKG / 'arm_hardware' / 'mycobot_state_bridge.py').read_text()
    for call in ('send_angles(', 'send_angle(', 'set_fresh_mode(',
                 'release_all_servos(', 'focus_servo('):
        assert call not in state, \
            '%s appeared in the read-only node' % call


# ------------------------------------------------ startup against a flaky board

class FlakyArm(FakeArm):
    """
    Answers get_angles only every other call, returning -1 in between.

    Not an imagined failure: on 2026-10-01 raw frames sent straight to the
    relay got either a clean 17-byte reply or nothing at all, about one in two
    with the arm idle, and pymycobot turns "nothing" into -1. This shape of
    failure is what crashed the operator's launches. The relay's parser was
    losing those replies (fixed in scripts/jetson_relay.py), but a read can
    still fail, so this stays the fake to survive.
    """

    def __init__(self):
        """Start on a miss, so the very first read fails."""
        super().__init__()
        self.calls = 0

    def get_angles(self):
        """Miss, answer, miss, answer..."""
        self.calls += 1
        return -1 if self.calls % 2 == 1 else list(self.pose)


class LimitArm(FakeArm):
    """Answers limit reads from a script: one value per call, per getter."""

    def __init__(self, mins=None, maxs=None):
        """Scripts are lists of replies; the last one repeats."""
        super().__init__()
        self.mins = mins or {}
        self.maxs = maxs or {}

    @staticmethod
    def _next(script, j, default):
        replies = script.get(j)
        if not replies:
            return default
        return replies.pop(0) if len(replies) > 1 else replies[0]

    def get_joint_min_angle(self, j):
        """Reply from the min script, or the real table."""
        return self._next(self.mins, j, MIN_DEG[j - 1])

    def get_joint_max_angle(self, j):
        """Reply from the max script, or the real table."""
        return self._next(self.maxs, j, MAX_DEG[j - 1])


def test_startup_seeds_from_the_read_that_proved_the_arm_answers(
        mod, monkeypatch):
    """
    THE crash from 2026-10-01, pinned.

    Startup used to prove the arm answers, read the limits, then read the
    pose ONE more time with no check - and with about half of all reads
    coming back empty through the vendor relay, that last read came back None
    and list(None) killed the
    node on both of the operator's launches. verify_readable now returns the
    pose it read, so there is no second read to lose.
    """
    monkeypatch.setattr(mod.time, 'sleep', lambda s: None)
    node = _bare(mod, FlakyArm())
    pose = node.verify_readable()
    assert pose == pytest.approx(POSE_DEG), 'it must return the pose it read'
    assert node.arm.calls == 2, 'one miss, then the answer it returns'


def test_startup_still_refuses_an_arm_that_never_answers(mod, monkeypatch):
    """A relay held by something else answers nothing, and must still fail."""
    class Dead(FakeArm):
        """Never answers."""

        def get_angles(self):
            """Return the failure code, always."""
            return -1

    monkeypatch.setattr(mod.time, 'sleep', lambda s: None)
    node = _bare(mod, Dead())
    with pytest.raises(SystemExit) as exc:
        node.verify_readable()
    msg = str(exc.value)
    assert 'ALREADY CONNECTED' in msg
    assert "losing the board's replies" in msg, \
        'both known causes must be named'


def test_minus_one_is_never_accepted_as_a_joint_limit(mod):
    """
    The failure code pymycobot returns looks exactly like data.

    One failed read of joint1's minimum used to become a limit of +4 degrees
    (-1 plus the 5 degree margin), and the bridge would then silently refuse
    to move joint1 below +4 - indistinguishable from "not responding".
    """
    node = _bare(mod, LimitArm(mins={1: [-1]}))
    limits = node.read_limits()
    lo, hi = limits[0]
    assert lo == pytest.approx(MIN_DEG[0] + mod.LIMIT_MARGIN), \
        'a -1 must fall back to the measured table, not become a limit'
    assert lo < 0, 'joint1 must still be allowed below zero'


def test_an_implausible_limit_falls_back_to_the_table(mod):
    """Garbage that is not -1 must be caught just the same."""
    node = _bare(mod, LimitArm(maxs={2: [0.0]}, mins={5: [None]}))
    limits = node.read_limits()
    assert limits[1][1] == pytest.approx(MAX_DEG[1] - mod.LIMIT_MARGIN)
    assert limits[4][0] == pytest.approx(MIN_DEG[4] + mod.LIMIT_MARGIN)


def test_a_limit_read_is_retried_before_falling_back(mod):
    """Two misses then a real answer: the real answer is used."""
    node = _bare(mod, LimitArm(mins={3: [-1, -1, -149.0]}))
    limits = node.read_limits()
    assert limits[2][0] == pytest.approx(-149.0 + mod.LIMIT_MARGIN), \
        'the third try returned a believable value; it should be used'


def test_good_limit_reads_are_used_as_read(mod):
    """A correct read must win over the table, so a real change is seen."""
    node = _bare(mod, LimitArm(maxs={6: [175.0]}))
    limits = node.read_limits()
    assert limits[5][1] == pytest.approx(175.0 - mod.LIMIT_MARGIN)


def test_falling_back_is_said_out_loud(mod):
    """A silent fallback would hide a reconfigured arm."""
    said = []
    node = _bare(mod, LimitArm(mins={1: [-1]}))
    node.get_logger = lambda: types.SimpleNamespace(
        info=lambda m: None, warning=said.append, error=said.append)
    node.read_limits()
    assert any('joint1 min' in m for m in said)


def test_the_known_table_matches_the_firmware_measurement(mod):
    """The fallback table is the measured firmware, not a guess."""
    assert mod.KNOWN_LIMITS_DEG == list(zip(MIN_DEG, MAX_DEG))


# ------------------------------------------------------------------ stopping

def test_a_stop_request_survives_pymycobots_bare_except(mod):
    """
    The reason a bridge ignored SIGTERM on 2026-10-01, pinned.

    pymycobot's socket read wraps recv() in a bare except:, and with half the
    reads going unanswered that is where a signal usually landed. The handler
    this replaced raised KeyboardInterrupt; pymycobot caught it as a failed
    read, the node carried on, and it held the single-client relay through
    nine relaunches.
    """
    caught = []
    try:
        mod._request_stop(signal.SIGTERM, None)
    except BaseException as exc:
        caught.append(exc)
    assert not caught, 'pymycobot would have swallowed this and carried on'
    assert mod.STOP.is_set(), 'the request must outlive whatever it landed in'


def test_a_stop_during_startup_does_not_wait_for_the_reads(mod):
    """Eight reads against a board that never answers is a long wait."""
    class Dead(FakeArm):
        """Never answers, and counts how often it was asked."""

        calls = 0

        def get_angles(self):
            """Return the failure code, always."""
            Dead.calls += 1
            return -1

    node = _bare(mod, Dead())
    mod.STOP.set()
    with pytest.raises(SystemExit) as exc:
        node.verify_readable()
    assert Dead.calls == 0, 'a stop that came in first must be honoured first'
    assert 'before anything was commanded' in str(exc.value)


def test_limit_reads_honour_a_stop_too(mod):
    """Twelve limits at three tries each is the other long startup loop."""
    node = _bare(mod, LimitArm())
    mod.STOP.set()
    with pytest.raises(SystemExit):
        node.read_limits()


def _connecting(mod, monkeypatch, socket_cls, host='192.0.2.1', port=9000):
    """
    Build a bare bridge whose connect() makes socket_cls, not pymycobot's.

    The default host is from RFC 5737's unroutable block, as arm_teleop's
    tests use, so a bug here cannot reach anything real.
    """
    node = _bare(mod)
    params = {'host': host, 'port': port}
    node.get_parameter = lambda name: types.SimpleNamespace(
        value=params[name])
    monkeypatch.setattr(mod, 'import_pymycobot',
                        lambda name, log=None: socket_cls)
    monkeypatch.setattr(mod.time, 'sleep', lambda s: None)
    return node


def test_the_connect_is_bounded_and_the_default_is_put_back(
        mod, monkeypatch):
    """The timeout must be in force inside the constructor, and only there."""
    seen = []

    class Recording:
        """Records the default timeout its socket would have been given."""

        def __init__(self, host, port):
            """Note the timeout and connect to nothing."""
            seen.append(socket.getdefaulttimeout())

    before = socket.getdefaulttimeout()
    _connecting(mod, monkeypatch, Recording).connect()
    assert seen == [mod.CONNECT_TIMEOUT_S]
    assert socket.getdefaulttimeout() == before, \
        'the default is process-wide; leaving it set changes every socket'


def test_a_relay_that_cannot_take_the_connection_is_a_message_not_a_hang(
        mod, monkeypatch):
    """
    The 2026-10-01 hang, reproduced on loopback with no arm.

    A listening socket with the vendor relay's backlog and nobody accepting,
    which is what a relay busy with another client looks like from outside.
    It queues a couple of connections and the next one hangs - as seven
    launches did, inside pymycobot's connect, until they were killed. The
    stand-in is pymycobot's connect_socket verbatim, so this proves that the
    default timeout reaches a socket made inside a library's constructor,
    not just that the message is right.
    """
    server = socket.socket()
    server.bind(('127.0.0.1', 0))
    server.listen(1)                    # Server_280.py's backlog
    port = server.getsockname()[1]
    queued = []
    try:
        for _ in range(8):
            filler = socket.socket()
            filler.settimeout(0.3)
            try:
                filler.connect(('127.0.0.1', port))
            except OSError:
                filler.close()
                break
            queued.append(filler)
        else:
            pytest.skip('the queue never filled, so there is no hang to test')

        class LikePymycobot:
            """MyCobot280Socket's constructor, as far as its connect."""

            def __init__(self, ip, netport):
                """Connect exactly as pymycobot's connect_socket does."""
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.connect((ip, netport))
                self.sock = sock

        monkeypatch.setattr(mod, 'CONNECT_TIMEOUT_S', 0.5)
        node = _connecting(mod, monkeypatch, LikePymycobot, '127.0.0.1', port)
        started = time.monotonic()
        with pytest.raises(SystemExit) as exc:
            node.connect()
        assert time.monotonic() - started < 3.0, 'bounded means bounded'
        assert 'did not take the connection' in str(exc.value)
    finally:
        for filler in queued:
            filler.close()
        server.close()


# A bridge process whose fake arm waits inside a bare except: on every read,
# as pymycobot's recv() does. Run by the test below; the topics are renamed
# and the domain isolated there, so it cannot meet anything real.
SIGNAL_DRIVER = """
import sys
import time

sys.path.insert(0, sys.argv[1])
import arm_hardware.mycobot_bridge as bridge


class MidReadArm:
    def get_angles(self):
        try:
            time.sleep(0.3)
        except:
            pass
        return [0.0] * 6

    def get_joint_min_angle(self, joint):
        return bridge.KNOWN_LIMITS_DEG[joint - 1][0]

    def get_joint_max_angle(self, joint):
        return bridge.KNOWN_LIMITS_DEG[joint - 1][1]

    mode = 0

    def get_fresh_mode(self):
        return self.mode

    def set_fresh_mode(self, value):
        self.mode = value
        print('FRESH %d' % value, flush=True)

    def send_angles(self, pose, speed):
        pass


bridge.MycobotBridge.connect = lambda self: MidReadArm()
sys.exit(bridge.main(sys.argv[2:]))
"""


@pytest.mark.parametrize('signame', ['SIGTERM', 'SIGINT'])
def test_a_signal_stops_a_bridge_that_is_waiting_on_a_read(signame):
    """
    End to end, with a real signal and real rclpy: the failure as it happened.

    The fake arm's reads each wait 0.3 s inside a bare except:, so the read
    timer keeps the bridge inside one nearly all the time, as the real board
    did on 2026-10-01. Before the fix SIGTERM was ignored outright, and SIGINT
    got out only with a traceback and exit code 1. Both must now leave
    cleanly and put refresh mode back.
    """
    env = {k: v for k, v in os.environ.items()
           if not k.startswith('MYCOBOT_')}
    # This starts a real node, so never on the live graph: see the comment
    # above ROS_DOMAIN_ID in src/arm_teleop/test/conftest.py. The Fast DDS
    # profile is dropped too, as arm_station's isolated_env() does - see
    # "A Fast DDS profile in your shell" in docs/station-gui-testing.md.
    env.update(ROS_DOMAIN_ID='97', ROS_AUTOMATIC_DISCOVERY_RANGE='LOCALHOST')
    env.pop('FASTRTPS_DEFAULT_PROFILES_FILE', None)
    topics = ['-p', 'joint_states_topic:=/bridge_signal_test/state',
              '-p', 'joint_commands_topic:=/bridge_signal_test/commands',
              '-p', 'measured_topic:=/bridge_signal_test/measured']
    proc = subprocess.Popen(
        [sys.executable, '-c', SIGNAL_DRIVER, str(PKG), 'bridge_signal_test',
         '--ros-args'] + topics,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    lines = []
    started = threading.Event()

    def pump():
        for line in proc.stdout:
            lines.append(line)
            if line.startswith('FRESH 1'):
                started.set()

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    try:
        assert started.wait(30), 'startup never finished:\n' + ''.join(lines)
        time.sleep(0.6)                 # well into the read loop
        proc.send_signal(getattr(signal, signame))
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pytest.fail('%s was ignored for 5 s - the 2026-10-01 bug'
                        % signame)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        reader.join(5)
    out = ''.join(lines)
    assert proc.returncode == 0, out
    assert 'FRESH 0' in out.split('FRESH 1', 1)[1], \
        'refresh mode must be put back on the way out:\n' + out


# -------------------------------------------------------------- refresh mode

class ModeArm(FakeArm):
    """Holds a refresh mode that set_fresh_mode may or may not change."""

    def __init__(self, mode=0, takes=True, misses=0):
        """Start in mode; the first `misses` reads go unanswered (-1)."""
        super().__init__()
        self.mode = mode
        self.takes = takes
        self.misses = misses

    def get_fresh_mode(self):
        """Answer -1 while misses remain, then the mode held."""
        if self.misses:
            self.misses -= 1
            return -1
        return self.mode

    def set_fresh_mode(self, value):
        """Record the request; change the mode only if this arm takes it."""
        self.fresh.append(value)
        if self.takes:
            self.mode = value


def test_refresh_mode_is_set_and_read_back(mod):
    """The normal case: one set, proved by one read, old mode returned."""
    node = _bare(mod, ModeArm(mode=0))
    assert node.take_refresh_mode() == 0
    assert node.arm.fresh == [1]
    assert node.arm.mode == 1


def test_a_refresh_mode_that_never_takes_refuses_and_restores(mod):
    """
    Queue mode means lag and catch-up motion, so it is a refusal.

    Three tries, then the mode found at startup goes back and nothing runs.
    """
    node = _bare(mod, ModeArm(mode=0, takes=False))
    with pytest.raises(SystemExit) as exc:
        node.take_refresh_mode()
    assert 'Refresh mode did not take' in str(exc.value)
    assert node.arm.fresh == [1, 1, 1, 0], 'three tries, then the old mode'


def test_an_unreadable_startup_mode_restores_the_factory_one(mod):
    """
    Never put pymycobot's -1 back as a mode.

    The old code stored whatever get_fresh_mode() returned and sent it back
    on exit, so one unanswered read would have sent set_fresh_mode(-1).
    """
    said = []
    node = _bare(mod, ModeArm(mode=0, misses=mod.FRESH_TRIES))
    node.get_logger = lambda: types.SimpleNamespace(
        info=lambda m: None, warning=said.append, error=said.append)
    assert node.take_refresh_mode() == mod.FACTORY_FRESH_MODE
    assert any('could not read refresh mode' in m for m in said)
    assert -1 not in node.arm.fresh


def test_an_unanswered_mode_read_is_retried_not_believed(mod):
    """Two misses then a real answer: the real answer is used."""
    node = _bare(mod, ModeArm(mode=1, misses=2))
    assert node.read_fresh_mode() == 1


# ------------------------------------------------------- the stiction lead

LEAD1 = [1.2, 0.0, 0.0, 0.0, 0.0, 0.0]


def _drive(mod, node, degrees_from_pose, writes):
    """Command joint1 to POSE + degrees, then run `writes` write ticks."""
    node.on_command(_msg(['joint1'],
                         [math.radians(POSE_DEG[0] + degrees_from_pose)]))
    for _ in range(writes):
        node.on_write()


def _lead_now(arm, node):
    """How far the last command led the path, on joint1."""
    return arm.commanded[-1][0][0] - node.sent_deg[0]


def test_a_moving_joint_is_aimed_ahead_by_its_lead(mod):
    """The servo trails its goal by ~1.2 deg, so the goal leads by that."""
    arm = FakeArm()
    node = _bare(mod, arm, max_step=0.3, lead=LEAD1)
    _drive(mod, node, 6.0, 8)
    assert _lead_now(arm, node) == pytest.approx(1.2)
    assert arm.commanded[-1][0][1:] == pytest.approx(POSE_DEG[1:])


def test_the_lead_slides_in_never_jumps(mod):
    """
    A goal that jumps by a degree is a lurch for a servo in its dead zone.

    The first version stepped the whole lead in, out and across at once, and
    in the operator's driving that was a ~1 deg jump every 0.55 s.
    """
    arm = FakeArm()
    node = _bare(mod, arm, max_step=0.3, lead=LEAD1)
    _drive(mod, node, 6.0, 30)
    _drive(mod, node, 0.0, 60)
    sent = [POSE_DEG[0]] + [c[0][0] for c in arm.commanded]
    assert max(abs(b - a) for a, b in zip(sent, sent[1:])) \
        <= 0.3 + mod.LEAD_RAMP_DEG + 1e-9


def test_the_path_not_the_lead_is_published_as_state(mod):
    """Publish as state where the arm should be, never the led goal."""
    arm = FakeArm()
    node = _bare(mod, arm, max_step=0.3, lead=LEAD1)
    _drive(mod, node, 3.0, 3)
    assert node.published[-1].position[0] == pytest.approx(
        math.radians(node.sent_deg[0]))
    assert arm.commanded[-1][0][0] > node.sent_deg[0]


def test_once_still_the_lead_goes_and_the_exact_target_is_sent(mod):
    """The arm must end where it was told, not a lead past it."""
    arm = FakeArm()
    node = _bare(mod, arm, max_step=0.3, lead=LEAD1)
    _drive(mod, node, 3.0, 10 + mod.LEAD_WINDOW_WRITES + 10)
    assert arm.commanded[-1][0][0] == pytest.approx(POSE_DEG[0] + 3.0)
    sent = len(arm.commanded)
    for _ in range(20):
        node.on_write()
    assert len(arm.commanded) == sent, 'a held target is not re-sent'


def test_a_brief_pause_keeps_the_lead(mod):
    """A dip in teleop's speed must not take the lead off and put it back."""
    arm = FakeArm()
    node = _bare(mod, arm, max_step=0.3, lead=LEAD1)
    _drive(mod, node, 2.4, 8)
    for _ in range(mod.LEAD_WINDOW_WRITES // 2):
        node.on_write()
    _drive(mod, node, 3.0, 1)
    assert _lead_now(arm, node) == pytest.approx(1.2)


def test_a_slow_joint_does_not_chatter(mod):
    """
    0.25 deg/s sat on the first version's threshold and toggled it.

    That is how slow joints move in multi-joint teleop: a staircase, since
    the IK's tolerance lets a slow joint sit still and then step. Held for
    nine writes and stepped 0.1 deg, 0.25 deg/s on average, the first
    version dropped the lead and took it back every step. Here it must not.
    """
    arm = FakeArm()
    node = _bare(mod, arm, max_step=0.3, lead=LEAD1)
    dirs, at = [], 0.0
    for k in range(300):
        at += 0.1 if k % 10 == 9 else 0.0
        _drive(mod, node, at, 1)
        dirs.append(node.lead_dir[0])
    changes = sum(1 for a, b in zip(dirs, dirs[1:]) if a != b)
    assert changes <= 1, 'the lead switched %d times' % changes


def test_a_small_back_step_does_not_flip_the_lead(mod):
    """IK scatter steps slow joints back a little; that is not a reversal."""
    arm = FakeArm()
    node = _bare(mod, arm, max_step=0.3, lead=LEAD1)
    _drive(mod, node, 3.0, 12)
    _drive(mod, node, 3.0 - 0.1, 3)
    assert node.lead_dir[0] == 1


def test_a_real_reversal_flips_the_lead(mod):
    """Coming back steadily points the lead back, by a slide."""
    arm = FakeArm()
    node = _bare(mod, arm, max_step=0.3, lead=LEAD1)
    _drive(mod, node, 6.0, 25)
    _drive(mod, node, -6.0, 20)
    assert node.lead_dir[0] == -1
    assert _lead_now(arm, node) == pytest.approx(-1.2)


def test_the_lead_never_aims_past_the_command_limits(mod):
    """A lead is not a way past the firmware stops."""
    limits = [(POSE_DEG[0] - 5.0, POSE_DEG[0] + 1.0)] + [
        (MIN_DEG[i] + mod.LIMIT_MARGIN, MAX_DEG[i] - mod.LIMIT_MARGIN)
        for i in range(1, 6)]
    arm = FakeArm()
    node = _bare(mod, arm, max_step=0.3, limits=limits, lead=LEAD1)
    _drive(mod, node, 0.9, 12)
    assert max(c[0][0] for c in arm.commanded) <= POSE_DEG[0] + 1.0 + 1e-9


# ------------------------------------------------------------- the gripper

class GripperArm(FakeArm):
    """A FakeArm with a gripper on pymycobot's 0-100 scale."""

    def __init__(self, value=100, answers=True, send_takes=0.0, clock=None,
                 reads=None):
        """
        Start at `value`; answers=False is a board with nothing fitted.

        reads, if given, is what every read answers instead of the value:
        this arm's flexible gripper answered 251 on 2026-10-12.
        """
        super().__init__()
        self.value = value
        self.reads = reads
        self.read_types = []
        self.answers = answers
        self.gripper_sent = []
        self.servo_writes = []
        self.servo_write_takes = 0.0
        self.send_takes = send_takes
        # What set_gripper_value answers: 1, or pymycobot's -1 for none.
        self.send_reply = 1
        self.clock = clock

    def get_gripper_value(self, gripper_type=None):
        """Return the value, or pymycobot's -1 when nothing answers."""
        self.read_types.append(gripper_type)
        if not self.answers:
            return -1
        return self.reads if self.reads is not None else self.value

    def set_servo_data(self, servo, register, value):
        """Record (servo, register, value); optionally take time doing it."""
        self.servo_writes.append((servo, register, value))
        if self.clock is not None:
            self.clock[0] += self.servo_write_takes
        return 1

    def set_gripper_value(self, value, speed, gripper_type):
        """Record (value, speed, type); optionally take time doing it."""
        self.gripper_sent.append((value, speed, gripper_type))
        if self.clock is not None:
            self.clock[0] += self.send_takes
        if self.send_reply == -1:
            return -1
        self.value = value
        return self.send_reply


def _gripped(mod, arm, ee='flexible_gripper', open_value=100):
    """Build a bare bridge with setup_gripper run, as __init__ runs it."""
    node = _bare(mod, arm)
    params = {'resend_held_target': False, 'max_command_divergence_deg': 1e9,
              'settle': mod.SETTLE_S, 'end_effector': ee,
              'gripper_speed': mod.GRIPPER_SPEED,
              'gripper_send_gap': mod.GRIPPER_SEND_GAP_S,
              'gripper_acceleration': mod.GRIPPER_ACCELERATION,
              'gripper_open_value': open_value}
    node.get_parameter = lambda name: types.SimpleNamespace(value=params[name])
    errors = []
    node.get_logger = lambda: types.SimpleNamespace(
        info=lambda m: None, warning=errors.append, error=errors.append)
    node.errors = errors
    node.setup_gripper()
    return node


def _command(node, gripper_rad, names=None):
    """Send a plugin command: the arm where it is, the gripper at rad."""
    names = names or JOINTS + ['gripper_joint', 'gripper_mirror_joint']
    positions = [math.radians(d) for d in POSE_DEG] + [gripper_rad]
    node.on_command(_msg(names, positions))


def test_the_bridge_knows_the_grippers_range_from_its_description(mod):
    """closed/open are the URDF limits, held against the gripper's own YAML."""
    import yaml
    desc = PKG.parent / 'arm_description'
    fg = yaml.safe_load((desc / 'config' / 'end_effectors'
                         / 'flexible_gripper.yaml').read_text())['flexible_gripper']
    g = mod.GRIPPERS['flexible_gripper']
    assert g['open'] == pytest.approx(fg['open_angle'], abs=1e-4)
    assert g['closed'] == 0.0
    macro = (desc / 'urdf' / 'end_effectors'
             / 'flexible_gripper_macro.xacro').read_text()
    assert '<limit lower="0.0" upper="${fg_open_angle}"' in macro
    assert '<mimic joint="gripper_joint" multiplier="-1.0"' in macro
    assert g['followers'] == ((mod.GRIPPER_MIRROR_JOINT, -1.0),)
    assert g['type'] == 4


def test_the_bridge_knows_the_adaptive_grippers_range_and_linkage(mod):
    """
    The adaptive gripper's limits and followers, held against its own YAML.

    D-063. closed and open are gripper_joint's URDF limits; the followers
    are the five <mimic> joints the macro builds from the YAML's links, each
    with its multiplier. Type 1 is pymycobot 4.0.7's "Adaptive gripper".
    """
    import yaml
    desc = PKG.parent / 'arm_description'
    ag = yaml.safe_load((desc / 'config' / 'end_effectors'
                         / 'adaptive_gripper.yaml').read_text())['adaptive_gripper']
    g = mod.GRIPPERS['adaptive_gripper']
    assert (g['closed'], g['open']) == (ag['closed'], ag['open'])
    want = {link['joint']: link['multiplier'] for link in ag['links'].values()
            if link['joint'] != 'gripper_joint'}
    assert dict(g['followers']) == want
    assert len(g['followers']) == len(want) == 5
    assert g['type'] == 1 and g['servo'] == 7


def test_the_gripper_starts_where_the_arm_says_and_activation_sends_nothing(mod):
    """
    The controller holds the state it sees at activation and commands it.

    Seeded from a READ, that hold is what was already there, so nothing is
    sent: the gripper's version of the arm's 75-degree startup lunge.
    """
    arm = GripperArm(value=30)
    node = _gripped(mod, arm)
    assert node.gripper_live and node.gripper_sent == 30
    _command(node, node.gripper_radians(30))
    node.on_write()
    assert arm.gripper_sent == []


def test_a_gripper_command_is_sent_as_type_4(mod, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    arm = GripperArm(value=100)
    node = _gripped(mod, arm)
    _command(node, 0.0)                         # closed
    node.on_write()
    assert arm.gripper_sent == [(0, mod.GRIPPER_SPEED, 4)]


def test_a_streamed_command_is_thinned_and_ends_on_the_newest(mod, monkeypatch):
    """gripper_teleop streams at 50 Hz; the relay cannot take that as well."""
    clock = [100.0]
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    arm = GripperArm(value=100)
    node = _gripped(mod, arm)
    for i in range(50):                         # one second, open to closed
        _command(node, node.gripper_radians(100 - 2 * (i + 1)))
        node.on_write()
        clock[0] += 0.02
    for _ in range(20):                         # let the last one out
        node.on_write()
        clock[0] += 0.02
    sends = [v for v, _, _ in arm.gripper_sent]
    assert len(sends) <= 1.0 / mod.GRIPPER_SEND_GAP_S + 2, sends
    assert sends[-1] == 0


def test_a_stream_that_stops_sends_its_last_target_at_once(mod, monkeypatch):
    """
    Released mid-stroke, the jaws must stop where the control left them NOW.

    At 5 Hz the last target waited up to 0.2 s for its slot, and the jaws ran
    on ~0.36 s after a 0.3 s tap (rehearsed 2026-10-13, gripper_lag_probe).
    """
    clock = [100.0]
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    arm = GripperArm(value=100)
    node = _gripped(mod, arm)
    for v in (96, 92, 88):                      # streaming, 40 ms ticks
        _command(node, node.gripper_radians(v))
        node.on_write()
        clock[0] += 0.04
    assert [s for s, _, _ in arm.gripper_sent] == [96, 88]
    _command(node, node.gripper_radians(85))    # the last point; then let go
    node.on_write()
    assert [s for s, _, _ in arm.gripper_sent] == [96, 88], 'inside the gap'
    clock[0] += 0.04 * 0.25                     # the next tick, still inside it
    node.on_write()
    assert [s for s, _, _ in arm.gripper_sent] == [96, 88, 85]


def test_the_send_gap_can_be_changed_on_a_running_bridge(mod, monkeypatch):
    """Read on every send, for an A/B on the arm without a restart."""
    clock = [100.0]
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    arm = GripperArm(value=100)
    node = _gripped(mod, arm)
    gap = [mod.GRIPPER_SEND_GAP_S]
    old = node.get_parameter
    node.get_parameter = lambda name: (
        types.SimpleNamespace(value=gap[0]) if name == 'gripper_send_gap'
        else old(name))
    gap[0] = 0.2
    for i in range(10):                         # 0.4 s of streaming
        _command(node, node.gripper_radians(98 - 4 * i))
        node.on_write()
        clock[0] += 0.04
    assert len(arm.gripper_sent) == 2, arm.gripper_sent


def test_a_change_inside_the_deadband_is_not_sent(mod):
    arm = GripperArm(value=50)
    node = _gripped(mod, arm)
    _command(node, node.gripper_radians(51))
    node.on_write()
    assert arm.gripper_sent == []


def test_the_ends_are_always_reached(mod):
    """Fully closed is fully closed, even one step from it."""
    arm = GripperArm(value=1)
    node = _gripped(mod, arm)
    _command(node, 0.0)
    node.on_write()
    assert arm.gripper_sent == [(0, mod.GRIPPER_SPEED, 4)]


def test_the_ragged_plugin_message_gives_the_gripper_its_own_number(mod):
    """Eight names, seven positions: gripper_joint is the 7th command."""
    arm = GripperArm(value=100)
    node = _gripped(mod, arm)
    names = JOINTS + ['gripper_joint', 'gripper_mirror_joint']
    positions = [math.radians(d) for d in POSE_DEG] + [0.0]
    assert len(positions) == len(names) - 1
    node.on_command(_msg(names, positions))
    assert node.gripper_target == 0
    assert node.target_deg == pytest.approx(POSE_DEG)


def test_every_state_carries_the_gripper_so_its_length_never_changes(mod):
    """D-020: a state message of the wrong length throws inside controller_manager."""
    arm = GripperArm(value=100)
    node = _gripped(mod, arm)
    msg = node.joint_state(POSE_DEG)
    assert msg.name == JOINTS + ['gripper_joint', 'gripper_mirror_joint']
    assert len(msg.position) == len(msg.name)
    assert msg.position[6] == pytest.approx(mod.GRIPPERS['flexible_gripper']['open'])
    assert msg.position[7] == pytest.approx(-msg.position[6])


ADAPTIVE_FOLLOWERS = ['gripper_left_rocker_joint', 'gripper_left_finger_joint',
                      'gripper_right_crank_joint', 'gripper_right_rocker_joint',
                      'gripper_right_finger_joint']


def test_the_adaptive_grippers_state_carries_its_five_followers(mod):
    """Every follower at its multiplier, and never the flexible gripper's jaw."""
    arm = GripperArm(value=0)
    node = _gripped(mod, arm, ee='adaptive_gripper')
    msg = node.joint_state(POSE_DEG)
    assert msg.name == JOINTS + ['gripper_joint'] + ADAPTIVE_FOLLOWERS
    assert len(msg.position) == len(msg.name)
    grip = msg.position[6]
    assert grip == pytest.approx(mod.GRIPPERS['adaptive_gripper']['closed'])
    assert msg.position[7:] == pytest.approx([m * grip for m in (1, -1, -1, -1, 1)])


def test_an_adaptive_gripper_is_read_and_sent_as_type_1(mod, monkeypatch):
    """Read at the start as type 1; 0 closed and 100 open, linear, as Elephant's slider."""
    clock = [100.0]
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    arm = GripperArm(value=100)
    node = _gripped(mod, arm, ee='adaptive_gripper')
    assert node.gripper_live and arm.read_types[0] == 1
    names = JOINTS + ['gripper_joint'] + ADAPTIVE_FOLLOWERS
    g = mod.GRIPPERS['adaptive_gripper']
    _command(node, g['closed'], names)
    node.on_write()
    assert arm.gripper_sent == [(0, mod.GRIPPER_SPEED, 1)]
    assert node.gripper_value((g['closed'] + g['open']) / 2) == 50
    assert node.gripper_value(g['open']) == 100


def test_without_a_gripper_the_bridge_is_the_six_joint_bridge(mod):
    arm = GripperArm()
    node = _gripped(mod, arm, ee='none')
    assert node.gripper is None and node.errors == []
    assert node.joint_state(POSE_DEG).name == JOINTS
    _command(node, 0.0)
    node.on_write()
    assert arm.gripper_sent == []


def test_an_unknown_end_effector_is_not_driven_and_says_so(mod):
    arm = GripperArm()
    node = _gripped(mod, arm, ee='parallel_gripper')
    assert node.gripper is None
    assert any('not a gripper this bridge can drive' in e for e in node.errors)


def test_a_gripper_that_does_not_answer_is_never_commanded(mod):
    """Each unanswered call blocks ~0.9 s, and this node is single threaded."""
    arm = GripperArm(answers=False)
    node = _gripped(mod, arm)
    assert not node.gripper_live
    assert any('will NOT be commanded' in e for e in node.errors)
    _command(node, 0.0)
    node.on_write()
    assert arm.gripper_sent == []
    assert len(node.joint_state(POSE_DEG).name) == 8


def test_an_unanswered_send_switches_the_gripper_off(mod, monkeypatch):
    """No answer to pymycobot's three tries, ~0.9 s, is -1: not there."""
    clock = [100.0]
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    arm = GripperArm(value=100, send_takes=0.9, clock=clock)
    arm.send_reply = -1
    node = _gripped(mod, arm)
    _command(node, 0.0)
    node.on_write()
    assert len(arm.gripper_sent) == 1 and not node.gripper_live
    assert any('went unanswered' in e for e in node.errors)
    clock[0] += 1.0
    _command(node, node.gripper_radians(100))
    node.on_write()
    assert len(arm.gripper_sent) == 1


def test_a_send_answered_on_a_retry_leaves_the_gripper_on(mod, monkeypatch):
    """
    Slow is not unanswered.

    MEASURED 2026-10-16: the board dropped a gripper command's first try
    and answered pymycobot's second; the call took 0.53 s and returned 1.
    Judged by its time, that switched the gripper off for the run, and the
    operator's gripper "randomly stopped responding", twice in one morning.
    """
    clock = [100.0]
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    arm = GripperArm(value=100, send_takes=0.53, clock=clock)
    node = _gripped(mod, arm)
    _command(node, 0.0)
    node.on_write()
    assert node.gripper_live and node.gripper_retried == 1
    assert any('still commanded' in e for e in node.errors)
    arm.send_takes = 0.005
    clock[0] += 1.0
    _command(node, node.gripper_radians(100))
    node.on_write()
    assert [v for v, _, _ in arm.gripper_sent] == [0, 100]
    assert node.gripper_retried == 1


def test_the_open_end_can_be_flipped_if_the_arm_runs_the_other_way(mod):
    arm = GripperArm(value=0)
    node = _gripped(mod, arm, open_value=0)
    assert node.gripper_value(mod.GRIPPERS['flexible_gripper']['open']) == 0
    assert node.gripper_value(0.0) == 100
    assert node.gripper_radians(0) == pytest.approx(
        mod.GRIPPERS['flexible_gripper']['open'])


def test_a_read_past_closed_is_a_signed_position(mod):
    """
    This arm's flexible gripper answered 251 on 2026-10-12 and 255 on -13.

    Taken at first for "not a position", so it was shown OPEN while it sat
    closed. One signed byte: held shut by hand on 2026-10-13 it read 250 for
    -6. Below zero is closed, so it starts closed and nothing is sent.
    """
    for raw in (251, 255, 250):
        arm = GripperArm(reads=raw)
        node = _gripped(mod, arm)
        assert node.gripper_live and node.gripper_reading_on
        assert node.gripper_sent == node.gripper_shown == 0, raw
        _command(node, node.gripper_radians(node.gripper_sent))
        node.on_write()
        assert arm.gripper_sent == []
    _command(node, node.gripper_radians(100))
    node.on_write()
    assert arm.gripper_sent == [(100, mod.GRIPPER_SPEED, 4)]


def test_gripper_reading_decodes_one_signed_byte(mod):
    """-1 is pymycobot's no-answer; 255 is the board's -1, i.e. closed."""
    r = mod.gripper_reading
    assert [r(v) for v in (0, 1, 98, 100, 101, 127)] == [0, 1, 98, 100, 100, 100]
    assert [r(v) for v in (128, 250, 251, 255)] == [0, 0, 0, 0]
    assert [r(v) for v in (-1, None, True, 'x')] == [None] * 4


def _gripped_readable(mod, arm, clock, monkeypatch):
    """Build a gripped bridge whose on_read runs, on a controllable clock."""
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    node = _gripped(mod, arm)
    node.report = lambda: None
    node.bad_reads = node.consecutive_bad = node.reads = 0
    node.complained = False
    arm.read_types.clear()
    return node


def _shown(node):
    """Return the gripper position /joint_states carries, on the 0-100 scale."""
    msg = node.joint_state(POSE_DEG)
    return node.gripper_value(msg.position[msg.name.index('gripper_joint')])


def test_settled_jaws_are_read_and_shown(mod, monkeypatch):
    """
    Commanded closed, the jaws stopped at 3: RViz must show 3, not 0.

    THE fix for "the RViz model does not match the physical gripper"
    (2026-10-13): every position used to be the last one sent.
    """
    clock = [1000.0]
    arm = GripperArm(value=100)
    node = _gripped_readable(mod, arm, clock, monkeypatch)
    _command(node, 0.0)
    node.on_write()
    assert _shown(node) == 0
    arm.value = 3                               # where the jaws really stop
    clock[0] += mod.GRIPPER_SETTLE_S * 0.9
    node.on_read()
    assert arm.read_types == [], 'read while the jaws still move'
    assert _shown(node) == 0
    clock[0] += mod.GRIPPER_SETTLE_S * 0.2
    node.on_read()
    assert arm.read_types == [4]
    assert _shown(node) == 3
    assert node.gripper_sent == 0, 'a read is not a send'


def test_settled_jaws_are_read_at_most_every_gripper_read_s(mod, monkeypatch):
    clock = [1000.0]
    arm = GripperArm(value=40)
    node = _gripped_readable(mod, arm, clock, monkeypatch)
    for _ in range(15):                         # 1 s of reads at 15 Hz
        clock[0] += 1.0 / 15
        node.on_read()
    assert len(arm.read_types) == int(1.0 / mod.GRIPPER_READ_S), arm.read_types


def test_no_gripper_read_while_the_arm_is_driven(mod, monkeypatch):
    """A read while the arm moves risks a ~0.5 s stall (SETTLE_S)."""
    clock = [1000.0]
    arm = GripperArm(value=40)
    node = _gripped_readable(mod, arm, clock, monkeypatch)
    for _ in range(30):
        clock[0] += 1.0 / 15
        node.last_write_time = clock[0]
        node.on_read()
    assert arm.read_types == []


def test_an_unanswered_gripper_read_stops_the_reading_not_the_gripper(mod, monkeypatch):
    clock = [1000.0]
    arm = GripperArm(value=40)
    node = _gripped_readable(mod, arm, clock, monkeypatch)
    arm.answers = False
    node.on_read()
    assert arm.read_types == [4]
    assert not node.gripper_reading_on and node.gripper_live
    assert any('not read again this run' in e for e in node.errors)
    clock[0] += 5.0
    node.on_read()
    assert arm.read_types == [4], 'one stall is enough'
    assert _shown(node) == 40


def _acc_node(mod, monkeypatch, acc=None, ee='flexible_gripper'):
    """Build a gripped bridge on a controllable clock, its acceleration set."""
    clock = [1000.0]
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    arm = GripperArm(value=100, clock=clock)
    node = _gripped(mod, arm, ee=ee)
    if acc is not None:
        old = node.get_parameter
        node.get_parameter = lambda name: (
            types.SimpleNamespace(value=acc) if name == 'gripper_acceleration'
            else old(name))
    return node, arm, clock


def test_the_acceleration_follows_each_command_not_before_its_gap(mod, monkeypatch):
    """
    Elephant's firmware writes 20 with every gripper command; 100 after it.

    MEASURED 2026-10-13: written 20 ms after the command it held for the
    move; a request 3 ms after a command's reply once went unanswered.
    """
    node, arm, clock = _acc_node(mod, monkeypatch)
    _command(node, 0.0)
    node.on_write()
    assert arm.gripper_sent and arm.servo_writes == []
    clock[0] += mod.GRIPPER_QUIET_S * 0.5
    node.on_write()
    assert arm.servo_writes == [], 'inside the gap'
    clock[0] += mod.GRIPPER_QUIET_S
    node.on_write()
    assert arm.servo_writes == [(7, 41, mod.GRIPPER_ACCELERATION)]
    clock[0] += 0.5
    node.on_write()
    assert len(arm.servo_writes) == 1, 'once per command'


def test_acceleration_writes_touch_the_gripper_servo_register_41_only(mod, monkeypatch):
    node, arm, clock = _acc_node(mod, monkeypatch)
    for v in (80, 60, 40, 20, 0):
        _command(node, node.gripper_radians(v))
        node.on_write()
        clock[0] += 0.1
        node.on_write()
    assert len(arm.servo_writes) == len(arm.gripper_sent) == 5
    assert {(s, r) for s, r, _ in arm.servo_writes} == {(7, 41)}


def test_left_at_its_default_the_acceleration_is_each_grippers_own(mod, monkeypatch):
    """
    Left at -1, its default, the acceleration is each gripper's own.

    100 on the flexible gripper, MEASURED; none on the adaptive gripper,
    whose servo has not been seen with it (D-063).
    """
    node, arm, clock = _acc_node(mod, monkeypatch, acc=-1)
    _command(node, 0.0)
    node.on_write()
    clock[0] += 0.1
    node.on_write()
    assert arm.servo_writes == [(7, 41, 100)]

    node, arm, clock = _acc_node(mod, monkeypatch, acc=-1, ee='adaptive_gripper')
    names = JOINTS + ['gripper_joint'] + ADAPTIVE_FOLLOWERS
    _command(node, mod.GRIPPERS['adaptive_gripper']['closed'], names)
    node.on_write()
    clock[0] += 0.1
    node.on_write()
    assert arm.gripper_sent and arm.servo_writes == []


def test_the_acceleration_parameter_defaults_to_each_grippers_own(mod):
    src = SOURCE.read_text()
    assert "self.declare_parameter('gripper_acceleration', -1)" in src


def test_acceleration_0_leaves_the_firmwares_20(mod, monkeypatch):
    node, arm, clock = _acc_node(mod, monkeypatch, acc=0)
    _command(node, 0.0)
    node.on_write()
    clock[0] += 0.1
    node.on_write()
    assert arm.gripper_sent and arm.servo_writes == []


def test_an_unanswered_acceleration_write_stops_them_not_the_gripper(mod, monkeypatch):
    node, arm, clock = _acc_node(mod, monkeypatch)
    arm.servo_write_takes = 0.9
    _command(node, 0.0)
    node.on_write()
    clock[0] += 0.1
    node.on_write()
    assert len(arm.servo_writes) == 1 and not node.gripper_acc_on
    assert any('not written again this run' in e for e in node.errors)
    _command(node, node.gripper_radians(100))
    clock[0] += 0.1
    node.on_write()
    clock[0] += 0.1
    node.on_write()
    assert len(arm.gripper_sent) == 2, 'the gripper carries on'
    assert len(arm.servo_writes) == 1


def test_no_read_goes_out_just_after_a_gripper_command(mod, monkeypatch):
    """
    The board drops a request 3-7 ms after a gripper command's reply.

    MEASURED 2026-10-13: twice in 136 commands the arm's own read landed
    there, and each held the bridge ~0.5 s.
    """
    clock = [1000.0]
    arm = GripperArm(value=100)
    node = _gripped_readable(mod, arm, clock, monkeypatch)
    reads = []
    arm.get_angles = lambda: reads.append(clock[0]) or list(POSE_DEG)
    _command(node, 0.0)
    node.on_write()
    assert arm.gripper_sent
    clock[0] += mod.GRIPPER_QUIET_S * 0.4
    node.on_read()
    assert reads == [] and node.gripper_quiet_skips == 1
    clock[0] += mod.GRIPPER_QUIET_S
    node.on_read()
    assert len(reads) == 1


def test_in_one_tick_the_arm_goes_before_the_gripper(mod, monkeypatch):
    """So the arm's command is never the request that follows the gripper's."""
    clock = [1000.0]
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    arm = GripperArm(value=100)
    node = _gripped(mod, arm)
    order = []
    send_angles, set_gripper = arm.send_angles, arm.set_gripper_value
    arm.send_angles = lambda *a: order.append('arm') or send_angles(*a)
    arm.set_gripper_value = lambda *a: order.append('gripper') or set_gripper(*a)
    moved = list(POSE_DEG)
    moved[0] += 0.5
    names = JOINTS + ['gripper_joint', 'gripper_mirror_joint']
    node.on_command(_msg(names, [math.radians(d) for d in moved] + [0.0]))
    node.on_write()
    assert order == ['arm', 'gripper']


def test_the_gripper_command_waits_out_the_quiet_after_the_arms(mod, monkeypatch):
    """
    The board dropped a gripper command 3 ms after an arm command's reply.

    MEASURED 2026-10-16 (the station's relay log): the one unanswered
    request in that run. The wait is only on a tick that commands both.
    """
    clock = [1000.0]
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock[0])
    slept = []

    def sleep(s):
        slept.append(s)
        clock[0] += s
    monkeypatch.setattr(mod.time, 'sleep', sleep)
    arm = GripperArm(value=100)
    node = _gripped(mod, arm)
    stamps = []
    send_angles, set_gripper = arm.send_angles, arm.set_gripper_value
    arm.send_angles = lambda *a: (stamps.append(('arm', clock[0]))
                                  or send_angles(*a))
    arm.set_gripper_value = lambda *a: (stamps.append(('gripper', clock[0]))
                                        or set_gripper(*a))
    names = JOINTS + ['gripper_joint', 'gripper_mirror_joint']
    moved = list(POSE_DEG)
    moved[0] += 0.5
    node.on_command(_msg(names, [math.radians(d) for d in moved] + [0.0]))
    node.on_write()
    assert [k for k, _ in stamps] == ['arm', 'gripper']
    assert stamps[1][1] - node.last_write_time >= mod.GRIPPER_QUIET_S - 1e-9
    assert slept == [pytest.approx(mod.GRIPPER_QUIET_S)]
    # A tick with no arm command, the last a second ago: at once.
    slept.clear()
    arm = GripperArm(value=100)
    node = _gripped(mod, arm)
    arm.send_angles = lambda *a: pytest.fail('the arm is where it is told')
    node.last_write_time = clock[0] - 1.0
    _command(node, 0.0)
    node.on_write()
    assert len(arm.gripper_sent) == 1 and slept == []


def test_both_reads_are_tried_at_startup_and_nothing_else(mod):
    """The typed read decides; the untyped one is only logged as a clue."""
    arm = GripperArm(value=40)
    node = _gripped(mod, arm)
    assert arm.read_types == [4, None]
    assert node.gripper_sent == 40
    assert arm.gripper_sent == [] and arm.commanded == []
