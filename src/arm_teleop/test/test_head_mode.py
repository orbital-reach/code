"""
HEAD mode, driven through the real node against the real description.

Unlike test_kinematics.py's offline _jog harness, which deliberately
reimplements the tick loop to check a kinematic claim, these stand up an
actual CartesianTeleop, feed it actual Joy and JointState messages and read
the JointTrajectory it publishes. The mode is mostly DISPATCH and state -
which basis a key is rotated into, which controls a lock switches off, when
the target is re-seeded - and a reimplementation would check the
reimplementation rather than the node.

The plant is modelled as perfect: every tick the measured state is the last
commanded state. That is what open-loop seeding already assumes, and it
keeps these tests about the control law rather than about tracking lag.
"""
import math
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop import control_frame as cf
from arm_teleop.cartesian_teleop import (
    AXIS_HEAD_NOD, AXIS_HEAD_SPIN, AXIS_HEAD_SWING, AXIS_HEAD_TILT,
    AXIS_HEAD_TURN, AXIS_HEAD_YAW, AXIS_JOINT_JOG, BODY_SKIN, build_chain,
    BUTTON_ENCLOSURE, BUTTON_GO_HOME, BUTTON_GRAVITY_LOCK, BUTTON_HEAD_MODE,
    BUTTON_JOINT_EDIT, BUTTON_JOINT_NEXT, BUTTON_LOCK_DOWN, BUTTON_LOCK_FREE,
    BUTTON_LOCK_HORIZONTAL, CartesianTeleop, JOINT_LIMIT_MARGIN,
    LOCK_HOLD_TOL, MODE_CARTESIAN, MODE_HEAD, MODE_HOME, MODE_JOINT_EDIT,
    NUM_AXES,
)
import numpy as np
import PyKDL as kdl
import pytest
import rclpy
from rclpy.parameter import Parameter
from rclpy.qos import DurabilityPolicy
from sensor_msgs.msg import JointState, Joy
from urdf_parser_py.urdf import URDF
import xacro
import yaml

# The jog scale every arrival budget below was sized against. Recorded rather
# than imported, because it is history: it is what the numbers in those tests
# MEANT when they were written.
ORIGINAL_JOG_SCALE = 0.5


def arrive(fixture, ticks):
    """
    Scale a tick budget that has to ARRIVE somewhere.

    These budgets - into a joint stop, onto the floor, out to the edge of
    reach - were sized when the URDF's joint velocity limit was a 1.0 rad/s
    estimate. On 2026-10-01 it became the measured 0.37, and every jog scale
    in cartesian_teleop fell by the same factor, so motion that took N ticks
    now takes N / 0.37. Derived from the live node rather than hardcoded, so
    the next change to the limit adjusts these too instead of quietly making
    them short again.

    ONLY for budgets whose assertion depends on how far the arm got. A test
    that computes its expectation FROM the tick count - the 1:1 swing test -
    keeps the raw count, or it would check a scaled motion against an
    unscaled prediction.

    And it applies to PASSING tests, which is the part that is easy to miss.
    test_running_out_of_reach_is_not_the_wall stayed green at the new speed
    by never reaching its reach limit at all: it asserts the arm stayed short
    of the wall, which a slower arm satisfies trivially. A test can stop
    testing its claim without failing.
    """
    return int(math.ceil(
        ticks * ORIGINAL_JOG_SCALE / fixture.node.joint_jog_scale))


NUM_BUTTONS = 14

# The pose the bare myCobot started in until the flexible gripper moved home
# (see initial_positions.yaml), and the heading it puts the tool on: 52 deg
# below horizontal, pointing forward and down. Kept as this file's seed
# because every measurement below was taken from it, and it is still a valid
# pose for the bare arm these tests run. Every "forward is not base +x" claim
# here needs that heading to be tilted, so it is asserted rather than assumed.
HOME = [0.0, 0.11, -2.02, 1.00, -0.10, -0.10]
HOME_HEADING = (0.6107, -0.0998, -0.7856)


@pytest.fixture(scope='module')
def urdf():
    share = pathlib.Path(get_package_share_directory('arm_description'))
    # The bare arm, tip at ee_mount - HEAD mode's mechanics, measured on the
    # arm they were designed on. The gripper changes the tip, not the mode.
    doc = xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                             mappings={'robot_model': 'mycobot_280',
                                       'end_effector': 'none'})
    return doc.toxml()


class Arm:
    """A live CartesianTeleop with a perfect plant bolted to it."""

    def __init__(self, node):
        self.node = node
        self.sent = []
        node.traj_pub.publish = self.sent.append

    def joy(self, axes=None, buttons=()):
        msg = Joy()
        msg.header.stamp = self.node.get_clock().now().to_msg()
        msg.axes = [0.0] * NUM_AXES
        for index, value in (axes or {}).items():
            msg.axes[index] = value
        msg.buttons = [0] * NUM_BUTTONS
        for index in buttons:
            msg.buttons[index] = 1
        self.node._on_joy(msg)

    def press(self, *buttons):
        """One rising edge per button, then back to nothing held."""
        self.joy(buttons=buttons)
        self.joy()

    def feedback(self, q):
        msg = JointState()
        msg.name = list(self.node.joint_names)
        msg.position = [float(v) for v in q]
        self.node._on_joint_states(msg)

    def run(self, ticks=1, axes=None):
        """
        Hold `axes` (an index -> value dict) for `ticks` ticks of the loop.

        Joy is re-sent every tick because the node drops input older than
        JOY_STALE_TIMEOUT, and joint state because it holds outright
        without fresh feedback. Both guards run ahead of every mode, so a
        test that skipped them would be testing the guards.
        """
        for _ in range(ticks):
            self.joy(axes=axes)
            self.feedback(self.node.q_cmd)
            self.node._tick()

    def settle(self, limit=2000):
        """
        Tick until the heading lock stops slewing, and say how long it took.

        Sized by the outcome rather than by a tick count because the slew
        rate is not a constant anyone can predict: the ladder bisects the
        commanded step down to whatever the per-joint velocity ceiling
        actually allows at this pose, so a lock covers its ground at
        roughly half the nominal angular_scale here and a quarter of it
        elsewhere. Asserting a tick count would be asserting the arm's
        Jacobian.
        """
        for tick in range(limit):
            if not self.node._lock_is_pending():
                return tick
            self.run(1)
        raise AssertionError(
            f'heading lock still slewing after {limit} ticks '
            f'(elevation {self.elevation_deg():.2f} deg)')

    # -- readings ---------------------------------------------------------

    def tool(self):
        return self.node._fk(self.node.q_cmd)

    def position(self):
        p = self.tool().p
        return np.array([p[0], p[1], p[2]])

    def heading(self):
        h = cf.heading(self.tool())
        return np.array([h[0], h[1], h[2]])

    def elevation_deg(self):
        return math.degrees(cf.elevation(cf.heading(self.tool())))


@pytest.fixture
def arm(urdf):
    rclpy.init()
    node = CartesianTeleop(parameter_overrides=[
        Parameter('robot_description', Parameter.Type.STRING, urdf),
    ])
    live = Arm(node)
    live.feedback(HOME)          # seeds q_cmd and the target pose
    yield live
    node.destroy_node()
    rclpy.shutdown()


def direction(before, after):
    """Return a displacement's unit vector, or None if nothing moved."""
    delta = after - before
    length = np.linalg.norm(delta)
    return None if length < 1e-9 else delta / length


# ---- the premise --------------------------------------------------------

def test_the_home_pose_actually_looks_down_and_forward(arm):
    """
    Everything below distinguishes two directions 52 deg apart.

    If home were level, "forward is the heading" and "forward is base +x"
    would agree and the interesting tests would pass for the wrong reason.
    """
    assert arm.heading() == pytest.approx(np.array(HOME_HEADING), abs=1e-3)
    assert arm.elevation_deg() == pytest.approx(-51.8, abs=0.2)


def test_jogging_a_joint_into_its_stop_ends_just_short_of_it(arm, urdf):
    """
    A joint commanded exactly onto its URDF limit froze there in Gazebo.

    joint6, driven to its +3.12414 stop in JOINT_EDIT, would not come back
    off it - not with s, not with HOME. So the node narrows every limit by
    JOINT_LIMIT_MARGIN, and jogging into a stop has to end that far short.
    """
    _, _, urdf_limits, _ = build_chain(URDF.from_xml_string(urdf), 'base_link', 'ee_mount')
    arm.press(BUTTON_JOINT_EDIT)
    for _ in range(5):
        arm.press(BUTTON_JOINT_NEXT)
    assert arm.node.joint_names[arm.node.selected] == 'joint6'
    arm.run(arrive(arm, 500), {0: 1.0})
    hi = urdf_limits[5][1]
    assert arm.node.q_cmd[5] == pytest.approx(hi - JOINT_LIMIT_MARGIN, abs=1e-9)
    assert max(m.points[0].positions[5] for m in arm.sent) < hi - JOINT_LIMIT_MARGIN / 2


# ---- translation in the control frame -----------------------------------

def test_forward_moves_along_the_heading_not_along_base_x(arm):
    """The whole point of the mode, stated as the one test that shows it."""
    arm.press(BUTTON_HEAD_MODE)
    assert arm.node.mode == MODE_HEAD

    heading, start = arm.heading(), arm.position()
    arm.run(30, {0: 1.0})
    went = direction(start, arm.position())

    assert went is not None, 'forward did not move the arm at all'
    assert float(np.dot(went, heading)) > 0.999
    # ... which is emphatically not base +x, 52 deg away.
    assert float(np.dot(went, [1.0, 0.0, 0.0])) < 0.65
    assert went[2] < -0.7, 'forward should lose height at this pose'


def test_left_and_up_use_the_frames_own_axes(arm):
    """
    Move along the move frame's own left and up.

    Since 2026-10-13 that is the pretend camera on the gripper whenever the
    description has no camera, as here (test_camera_frame.py), not the
    heading frame.
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.node._update_control_frame()
    basis = arm.node.move_basis
    left = np.array([basis.UnitY()[i] for i in range(3)])
    up = np.array([basis.UnitZ()[i] for i in range(3)])

    start = arm.position()
    arm.run(20, {1: 1.0})
    assert float(np.dot(direction(start, arm.position()), left)) > 0.999

    start = arm.position()
    arm.run(20, {2: 1.0})
    assert float(np.dot(direction(start, arm.position()), up)) > 0.999


def test_gravity_lock_keeps_forward_level(arm):
    """
    With the frame levelled, forward is horizontal however the head tilts.

    The head is still looking 52 deg down here - the gravity lock changes
    how the keys are READ, not where the tool points. Getting those two
    confused is the single likeliest way to misread this mode.
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.press(BUTTON_GRAVITY_LOCK)
    assert arm.node.levelled

    before_elevation = arm.elevation_deg()
    start = arm.position()
    arm.run(30, {0: 1.0})
    went = direction(start, arm.position())

    assert abs(went[2]) < 1e-3, 'levelled forward changed height'
    assert cf.azimuth(kdl.Vector(*went)) == pytest.approx(
        cf.azimuth(kdl.Vector(*arm.heading())), abs=1e-3)
    # The tool did not re-aim itself; only the lens changed.
    assert arm.elevation_deg() == pytest.approx(before_elevation, abs=0.2)


def test_up_is_world_up_once_the_frame_is_levelled(arm):
    arm.press(BUTTON_HEAD_MODE)
    arm.press(BUTTON_GRAVITY_LOCK)
    start = arm.position()
    arm.run(20, {2: 1.0})
    went = direction(start, arm.position())
    assert went == pytest.approx(np.array([0.0, 0.0, 1.0]), abs=1e-3)


# ---- aiming the head ----------------------------------------------------

def test_the_gripper_spin_does_not_move_the_end_effector(arm):
    """
    Measured on the chain: the last joint spins about the heading, 0.0 mm.

    This is the "rotate, not roll" control. It is wired straight onto that
    joint rather than asked of IK precisely because the arm can do it for
    free, and this is the assertion that says so.
    """
    arm.press(BUTTON_HEAD_MODE)
    before_q = list(arm.node.q_cmd)
    start, heading = arm.position(), arm.heading()

    arm.run(25, {AXIS_HEAD_SPIN: 1.0})

    assert np.linalg.norm(arm.position() - start) < 1e-9
    assert arm.heading() == pytest.approx(heading, abs=1e-9)
    # It did something: the last joint, and only the last joint, turned.
    moved = [i for i, (a, b) in enumerate(zip(before_q, arm.node.q_cmd))
             if abs(a - b) > 1e-9]
    assert moved == [5]


def test_turning_the_head_swings_it_without_tipping_it(arm):
    """The base swivel is a pure azimuth turn - measured, and relied on."""
    arm.press(BUTTON_HEAD_MODE)
    before = arm.elevation_deg()
    azimuth_before = cf.azimuth(kdl.Vector(*arm.heading()))

    arm.run(25, {AXIS_HEAD_TURN: 1.0})

    assert arm.elevation_deg() == pytest.approx(before, abs=1e-6)
    assert cf.azimuth(kdl.Vector(*arm.heading())) > azimuth_before


def test_nodding_the_head_tips_it(arm):
    """The wrist pitch is the nod: its axis is horizontal at every pose."""
    arm.press(BUTTON_HEAD_MODE)
    before = arm.elevation_deg()
    arm.run(25, {AXIS_HEAD_NOD: 1.0})
    assert arm.elevation_deg() > before + 5.0


def test_swinging_the_head_turns_it_one_for_one(arm):
    """
    The swing turns the head by exactly the angle it is jogged.

    The wrist yaw's axis is always perpendicular to the heading, so the
    ratio is 1:1 at every pose - whatever plane the swing lands in.
    """
    arm.press(BUTTON_HEAD_MODE)
    before = arm.heading()
    ticks = 25
    arm.run(ticks, {AXIS_HEAD_SWING: 1.0})

    turned = math.acos(float(np.clip(np.dot(before, arm.heading()), -1, 1)))
    jogged = arm.node.head_jog_scale * arm.node.dt * ticks
    assert turned == pytest.approx(jogged, rel=1e-6)


def test_aiming_carries_the_gripper_round_with_it(arm):
    """
    Aiming must NOT hold the EE orientation - that is the requirement.

    Run through IK with orientation held, the solver would counter-rotate
    the wrist to preserve the very attitude the aim was trying to change,
    and the head would appear not to turn at all. These are direct joint
    jogs for exactly that reason.
    """
    arm.press(BUTTON_HEAD_MODE)
    before = arm.tool().M
    arm.run(arrive(arm, 25), {AXIS_HEAD_TURN: 1.0})
    slip = kdl.Rotation(before.Inverse() * arm.tool().M).GetRot().Norm()
    assert slip > 0.1, 'the head turned but the gripper did not follow'


def test_aiming_reseeds_the_target_so_the_next_jog_does_not_snap_back(arm):
    """
    The target is a POSE and the head just moved out from under it.

    Without the re-seed the first translation key after an aim would drive
    the EE back toward the pose it was aiming at before the head turned.
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.run(25, {AXIS_HEAD_TURN: 1.0})

    aimed = arm.position()
    heading = arm.heading()
    arm.run(10, {0: 1.0})
    went = direction(aimed, arm.position())
    assert float(np.dot(went, heading)) > 0.999


# ---- the heading locks --------------------------------------------------

def test_the_ground_facing_lock_drives_the_head_down_and_holds_it(arm):
    arm.press(BUTTON_HEAD_MODE)
    arm.press(BUTTON_LOCK_DOWN)

    arm.settle()                       # no keys held - the lock slews alone
    assert arm.elevation_deg() == pytest.approx(-90.0, abs=0.5)

    # And it stays there while the arm is driven around.
    arm.run(20, {0: 1.0})
    assert arm.elevation_deg() == pytest.approx(-90.0, abs=0.5)


def test_the_ground_parallel_lock_levels_the_head(arm):
    """
    Engaged from somewhere it can be reached, the level lock arrives.

    The head is nodded most of the way up first - with the aim control,
    which is a direct joint jog and so cannot fail - and the lock then has
    a short slew to finish. That is also the realistic operator flow:
    aim roughly, then ask for the preset.
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.run(arrive(arm, 170), {AXIS_HEAD_NOD: 1.0})
    assert arm.elevation_deg() > -15.0, 'the nod did not get near level'

    arm.press(BUTTON_LOCK_HORIZONTAL)
    arm.settle()
    assert arm.elevation_deg() == pytest.approx(0.0, abs=0.5)


def test_a_lock_is_acquired_by_moving_the_aim_joints_not_by_ik(arm):
    """
    The acquisition is a joint move, and a SHORT one.

    Asking IK to rotate the tool while holding the EE position exactly is
    what the first version did, and on this arm it does not work: holding
    position pins joint4 against its +2.88 stop and the ground-parallel
    lock stalls about 14 deg short of level, forever. Driving the two aim
    joints has no IK to fail.

    The travel is asserted as well as the arrival, because "reaches the
    lock" is easy to satisfy badly. Ordering the search on accuracy before
    travel picks whichever grid cell landed a hair closer and swings the
    arm 2.23 rad to gain a fraction of a degree; ordering it the other way
    round gets there in 0.90.
    """
    arm.press(BUTTON_HEAD_MODE)
    before = list(arm.node.q_cmd)
    arm.press(BUTTON_LOCK_HORIZONTAL)

    assert arm.node.lock_goal is not None, 'no acquisition was planned'
    for _ in range(2000):
        if arm.node.lock_goal is None:
            break
        arm.run(1)
    else:
        raise AssertionError('the acquisition never finished')

    # Measured HERE, the moment the acquisition ends. After this the IK
    # maintenance slew trims the last fraction of a degree, and that pass
    # legitimately touches other joints - so reading the travel after
    # settle() would be reading the wrong thing.
    moved = [round(a - b, 3) for a, b in zip(arm.node.q_cmd, before)]
    nod = arm.node.head_aim[AXIS_HEAD_NOD]
    swing = arm.node.head_aim[AXIS_HEAD_SWING]
    assert max(abs(v) for v in moved) < 1.2, f'acquisition swung too far: {moved}'
    assert all(abs(v) < 1e-9 for i, v in enumerate(moved)
               if i not in (nod, swing)), moved

    arm.settle()
    assert arm.elevation_deg() == pytest.approx(0.0, abs=0.6)


def test_a_lock_that_no_aim_can_reach_is_refused_rather_than_taken(arm):
    """A lock nobody can reach must not latch as if taken."""
    arm.press(BUTTON_HEAD_MODE)
    # An elevation no heading can have - asin never exceeds 90 deg - so
    # every rung of the ladder must fail and the solver return None rather
    # than handing back its best effort.
    goal = cf.aim_joints_for_lock(
        lambda q: cf.elevation(cf.heading(arm.node._fk(q))),
        arm.node.q_cmd, arm.node.limits, math.radians(200.0),
        arm.node.lock_aim_ladder)
    assert goal is None


def test_a_settled_lock_stops_publishing(arm):
    """
    A pinned lock is not a standing command.

    The slew keeps the tick alive while it has work to do; once it arrives,
    the mode has to fall back to publishing nothing, or it would stream
    duplicate points at a trajectory controller that is already holding.
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.press(BUTTON_LOCK_DOWN)
    arm.settle()

    before = len(arm.sent)
    arm.run(20)
    assert len(arm.sent) == before


def test_the_swivel_is_direct_joint_control_not_a_yaw(arm):
    """
    , and . jog the wrist yaw itself, and must NOT duplicate j and l.

    This control has now been wrong twice. Refusing it under a lock made it
    look absent; routing it into the IK yaw instead kept elevation but made
    it do exactly what j and l already do, which is not a swivel at all.
    It is a direct joint jog like the turn, and the end effector is allowed
    to move when you use it.
    """
    arm.press(BUTTON_HEAD_MODE)
    swing_joint = arm.node.head_aim[AXIS_HEAD_SWING]

    before = list(arm.node.q_cmd)
    arm.run(25, {AXIS_HEAD_SWING: 1.0})
    moved = [i for i, (a, b) in enumerate(zip(before, arm.node.q_cmd))
             if abs(a - b) > 1e-9]
    assert moved == [swing_joint], (
        f'the swivel should turn only the wrist yaw, it moved {moved}')

    # The IK yaw is a different thing: it holds EE position and turns the
    # tool. If the two ever coincide again, this catches it.
    before = arm.position()
    arm.run(25, {AXIS_HEAD_YAW: 1.0})
    assert np.linalg.norm(arm.position() - before) < 1e-3, \
        'the IK yaw should hold EE position'

    before = arm.position()
    arm.run(25, {AXIS_HEAD_SWING: 1.0})
    assert np.linalg.norm(arm.position() - before) > 1e-3, \
        'the swivel should be allowed to move the end effector'


@pytest.mark.parametrize('button, lock, want', [
    (BUTTON_LOCK_DOWN, 'ground-facing', -90.0),
    (BUTTON_LOCK_HORIZONTAL, 'ground-parallel', 0.0),
])
@pytest.mark.parametrize('axis', [AXIS_HEAD_NOD, AXIS_HEAD_SWING, AXIS_HEAD_TILT])
def test_aiming_the_head_under_a_lock_does_nothing(arm, button, lock, want, axis):
    """
    A lock holds until Free aim (user, 2026-10-15).

    Nod and swing used to RELEASE it, as the operator asking to point the
    head elsewhere, and the tilt fought it. On the gamepad the nod is the Aim
    stick's up and down, so a lock almost never lasted: the station's log
    that day has one taken and released 4 s later. Now all three do nothing
    under a lock - not a move, not a published point.
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.press(button)
    arm.settle()
    before, sent = list(arm.node.q_cmd), len(arm.sent)

    arm.run(40, {axis: 1.0})
    assert arm.node.heading_lock == lock
    assert arm.elevation_deg() == pytest.approx(want, abs=0.5)
    assert arm.node.q_cmd == before
    assert len(arm.sent) == sent, 'a point went out for a control that does nothing'


def test_under_point_down_the_turn_spins_the_head_where_it_is(arm):
    """
    Tilt-and-turn's turn is about world vertical under a lock.

    It turned about the heading frame's up, which is horizontal when the
    head faces down, so under Point down it tipped the head and the lock
    slewed it back: a wobble, and no turn. About world vertical it spins
    the gripper on the spot, and no rotation about that axis can change
    an elevation.
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.press(BUTTON_LOCK_DOWN)
    arm.settle()
    start, side = arm.position(), arm.tool().M.UnitX()

    ticks = 80
    arm.run(ticks, {AXIS_HEAD_YAW: 1.0})
    turned = math.acos(max(-1.0, min(1.0, kdl.dot(side, arm.tool().M.UnitX()))))
    asked = arm.node.angular_scale * arm.node.dt * ticks
    assert turned > 0.5 * asked, (turned, asked)
    assert arm.elevation_deg() == pytest.approx(-90.0, abs=0.5)
    assert np.linalg.norm(arm.position() - start) < 1e-3


def test_stay_upright_goes_straight_up_with_the_gripper_spun(arm):
    """
    Stay upright levels the moves as well as the head (user, 2026-10-15).

    Up means up and left stays level "while parallel to the ground", even
    with the gripper spun, where the camera's picture would have rolled the
    controls with it. Spun through the Spin control, as an operator would.
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.press(BUTTON_LOCK_HORIZONTAL)
    arm.settle()
    spin = arm.node.head_aim[AXIS_HEAD_SPIN]
    start_spin = arm.node.q_cmd[spin]
    for _ in range(arrive(arm, 400)):
        if abs(arm.node.q_cmd[spin] - start_spin) > 1.2:
            break
        # Minus: joint6 starts near 0 and has only 45 deg the other way
        # since its -135 .. +45 limit (2026-11-18).
        arm.run(1, {AXIS_HEAD_SPIN: -1.0})
    else:
        raise AssertionError('the gripper did not spin')

    start = arm.position()
    arm.run(20, {2: 1.0})
    assert direction(start, arm.position()) == pytest.approx(
        np.array([0.0, 0.0, 1.0]), abs=1e-3)
    start = arm.position()
    arm.run(20, {1: 1.0})
    assert abs(direction(start, arm.position())[2]) < 1e-3
    assert arm.node.heading_lock == 'ground-parallel'
    assert arm.elevation_deg() == pytest.approx(0.0, abs=0.5)


@pytest.mark.parametrize('button, want', [
    (BUTTON_LOCK_DOWN, -90.0), (BUTTON_LOCK_HORIZONTAL, 0.0)])
@pytest.mark.parametrize('axis, sign', [(1, 1.0), (2, -1.0), (0, 1.0)])
def test_a_locked_head_stops_at_the_edge_of_reach_instead_of_tipping(
        arm, button, want, axis, sign):
    """
    Out of arm, the lock still holds the head within LOCK_HOLD_TOL.

    Two things used to tip it there. The relaxed IK rungs trade wrist angle
    for reach, up to 20 deg a tick. And with a joint on its stop, _solve
    clamps the overshoot and the exact rung accepts the bent answer: Stay
    upright driven down crept 0.03 deg a tick to 15.7 deg (2026-10-15, this
    case). Every direction here runs out of arm, on walls that never bind.

    Let go there, it must stop sending: the trim back onto the lock cannot
    get anywhere at the edge, and it sent a point every idle tick.
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.press(button)
    arm.settle()
    worst, still, last = 0.0, 0, arm.position()
    # Measured: 230 to 1260 raw ticks. Since joint6's -135 .. +45 limit
    # (2026-11-18) Downward run sideways takes longer: joint6 reaches its
    # stop at +45, then the hand curves round to the edge (passes at 3000).
    for _ in range(arrive(arm, 3000)):
        arm.run(1, {axis: sign})
        worst = max(worst, abs(arm.elevation_deg() - want))
        still = still + 1 if np.linalg.norm(arm.position() - last) < 1e-6 else 0
        last = arm.position()
        if still > 20:
            break
    else:
        raise AssertionError('never reached the edge of reach')
    assert worst <= math.degrees(LOCK_HOLD_TOL) + 1e-6, worst
    assert arm.node.heading_lock != 'none'

    sent = len(arm.sent)
    arm.run(100)
    assert len(arm.sent) - sent <= 1


@pytest.mark.parametrize('leave', [
    (lambda arm: arm.press(BUTTON_GO_HOME), MODE_HOME),
    (lambda arm: arm.press(BUTTON_JOINT_EDIT), MODE_JOINT_EDIT),
    (lambda arm: arm.press(BUTTON_HEAD_MODE), MODE_CARTESIAN),
], ids=['home', 'one_joint', 'fly_the_hand'])
def test_leaving_point_the_head_lets_go_of_the_lock(arm, leave):
    """
    The user's choice, 2026-10-15: leaving lights Free aim.

    Every other mode moves the head on purpose, so a lock kept through one
    would be lit over a head that is not where it says - and coming back,
    the arm would tip the head by itself.
    """
    press, mode = leave
    arm.press(BUTTON_HEAD_MODE)
    arm.press(BUTTON_LOCK_DOWN)
    arm.settle()
    press(arm)
    assert arm.node.mode == mode
    assert arm.node.heading_lock == 'none'


# ---- taking a lock on the station's own arm (2026-10-15) -----------------

# The screen arm's start pose, as the mock stack reported it on 2026-10-15
# ("home pose = the pose the arm started in"); the real arm's HOME is read
# from mycobot_teleop.yaml below.
SCREEN_ARM_START = [0.0, 0.43, -1.33, -0.08, -0.08, 0.1]


@pytest.fixture(params=['screen_arm', 'real_arm'])
def station(request):
    """
    Stand up the station's arm: flexible gripper, tcp, shipped enclosure.

    Started where Stay upright is first pressed: the screen arm's start pose,
    or the real arm's HOME. Levelling the head on the wrist alone swings the
    gripper into a wall from both - the ceiling from the first, the +x wall
    from the second - so these are what the whole-arm plan is for.
    """
    share = pathlib.Path(get_package_share_directory('arm_description'))
    xml = xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'), mappings={
        'robot_model': 'mycobot_280', 'end_effector': 'flexible_gripper',
        'camera_mount': 'none'}).toxml()
    bounds = yaml.safe_load((share / 'config' / 'enclosure.yaml').read_text())[
        'cartesian_teleop']['ros__parameters']
    if request.param == 'real_arm':
        hardware = pathlib.Path(get_package_share_directory('arm_hardware'))
        home = yaml.safe_load(
            (hardware / 'config' / 'mycobot_teleop.yaml').read_text())[
            'cartesian_teleop']['ros__parameters']['home_positions']
    else:
        home = SCREEN_ARM_START
    rclpy.init()
    node = CartesianTeleop(parameter_overrides=[
        Parameter('robot_description', Parameter.Type.STRING, xml),
        Parameter('tip_link', Parameter.Type.STRING, 'tcp'),
        Parameter('home_positions', Parameter.Type.DOUBLE_ARRAY,
                  [float(v) for v in home]),
        *[Parameter(name, Parameter.Type.DOUBLE_ARRAY, [float(v) for v in value])
          for name, value in bounds.items() if name != 'floor_z'],
    ])
    live = Arm(node)
    live.feedback(home)
    live.press(BUTTON_HEAD_MODE)
    yield live
    node.destroy_node()
    rclpy.shutdown()


def take(arm, button):
    """Press a lock and wait until the arm has taken it, or let it go."""
    arm.press(button)
    for _ in range(arrive(arm, 3000)):
        if arm.node.lock_goal is None:
            break
        arm.run(1)
    else:
        raise AssertionError('the lock was never taken')
    # Not settle(): the trim onto the lock may stop a hair short, 0.01 deg
    # once here, where joint4's ceiling will not let it finish, and the idle
    # trim then stops rather than send a point every tick.
    arm.run(50)


@pytest.mark.parametrize('order', [
    [(BUTTON_LOCK_HORIZONTAL, 'ground-parallel', 0.0),
     (BUTTON_LOCK_DOWN, 'ground-facing', -90.0),
     (BUTTON_LOCK_HORIZONTAL, 'ground-parallel', 0.0)],
    [(BUTTON_LOCK_DOWN, 'ground-facing', -90.0),
     (BUTTON_LOCK_HORIZONTAL, 'ground-parallel', 0.0),
     (BUTTON_LOCK_DOWN, 'ground-facing', -90.0)],
], ids=['upright_first', 'down_first'])
def test_the_station_arm_takes_each_lock_from_home_and_switches(station, order):
    """
    The three-way switch, pressed round from where it starts.

    Stay upright was refused from both homes until 2026-10-15: the wrist
    walk met the wall partway, stopped, and let go. And no point sent on
    the way may be outside the box: the plan checks the whole path first.
    """
    for button, lock, want in order:
        take(station, button)
        assert station.node.heading_lock == lock
        assert station.elevation_deg() == pytest.approx(want, abs=0.5)
    worst = max(station.node._body_violation(list(m.points[0].positions))[0]
                for m in station.sent)
    assert worst <= BODY_SKIN, f'{worst * 1000:.2f} mm outside the box on the way'


def test_a_lock_with_no_clear_way_moves_nothing(station, monkeypatch):
    """Refused before moving, not partway: Free aim, and the arm still."""
    monkeypatch.setattr(station.node, '_lock_path_blocked',
                        lambda goal: 'a wall in the way')
    before, sent = list(station.node.q_cmd), len(station.sent)
    station.press(BUTTON_LOCK_HORIZONTAL)
    station.run(20)
    assert station.node.heading_lock == 'none'
    assert station.node.q_cmd == before
    assert len(station.sent) == sent


def test_a_lock_asked_for_outside_point_the_head_is_refused(arm):
    """Not remembered for later: it would be lit over a head that is not."""
    assert arm.node.mode == MODE_CARTESIAN
    arm.press(BUTTON_LOCK_DOWN)
    assert arm.node.heading_lock == 'none'
    arm.press(BUTTON_HEAD_MODE)
    arm.run(20)
    assert arm.node.heading_lock == 'none'
    assert arm.elevation_deg() == pytest.approx(-51.8, abs=0.2)


def test_turn_and_spin_still_work_while_the_heading_is_locked(arm):
    """Neither touches elevation, so neither has to be switched off."""
    arm.press(BUTTON_HEAD_MODE)
    arm.press(BUTTON_LOCK_DOWN)
    arm.settle()

    turn_before = arm.node.q_cmd[0]
    spin_before = arm.node.q_cmd[5]
    arm.run(20, {AXIS_HEAD_TURN: 1.0})
    arm.run(20, {AXIS_HEAD_SPIN: 1.0})

    assert arm.node.q_cmd[0] > turn_before
    assert arm.node.q_cmd[5] > spin_before
    assert arm.elevation_deg() == pytest.approx(-90.0, abs=0.5)


def test_releasing_the_lock_gives_the_aim_controls_back(arm):
    arm.press(BUTTON_HEAD_MODE)
    arm.press(BUTTON_LOCK_DOWN)
    arm.settle()
    arm.press(BUTTON_LOCK_FREE)

    before = arm.elevation_deg()
    arm.run(arrive(arm, 25), {AXIS_HEAD_NOD: 1.0})
    assert arm.elevation_deg() > before + 5.0


def test_tilt_turns_about_the_frames_left_axis(arm):
    """
    Tilting must raise the head: rotation about the control frame's left axis.

    Runs until the head has risen 5 degrees, capped, rather than for a fixed
    number of ticks - the pattern the lock and HOME tests already use, which
    adapts to speed on its own and fails loudly instead of vacuously.

    It used a fixed 25 ticks, and that was fragile in a way nobody could see:
    measured at HEAD on 2026-10-01 it reached +5.27 degrees against a 5.0
    threshold, passing by 0.27. When the joint velocity limit became the
    measured 0.37 rad/s and every jog scale fell by the same factor, scaling
    this budget by that factor should have restored 5.27 exactly - and it gave
    3.61. TILT DOES NOT SCALE WITH THE OTHERS, and that is only partly
    explained: LMA runs at KDL's default absolute eps of 1e-5 with orientation
    weighted 0.01, so the weighted per-tick tilt error fell from 1e-4 to
    3.7e-5 and now sits much nearer the solver's stopping floor. But the
    solver re-solves from an exact Cartesian target every tick, which predicts
    a constant lag rather than the proportional loss measured. Recorded as
    open rather than smoothed over.

    PARTLY ANSWERED 2026-10-07: the eps is part of it. With the exact rung
    rebuilt at eps 1e-10 and nothing else changed, the same 25 ticks from
    HOME reach 47% of the commanded tilt instead of 32%. The solver stops
    anywhere inside its tolerance, which makes joint4's step a staircase
    (docs/mycobot-teleop-investigation.md, entry "a staircase"). The rest of
    the shortfall, 53% at the tight eps, is still unexplained. Since
    2026-10-08 the exact rung runs at 1e-10 by default (cartesian_teleop's
    ik_eps), so the eps above describes the behaviour before that.
    """
    arm.press(BUTTON_HEAD_MODE)
    before = arm.elevation_deg()
    for _ in range(arrive(arm, 400)):
        arm.run(1, {AXIS_HEAD_TILT: -1.0})
        if arm.elevation_deg() > before + 5.0:
            break
    assert arm.elevation_deg() > before + 5.0, \
        'tilt never raised the head 5 degrees within the cap'


def test_yaw_turns_about_the_frames_up_axis(arm):
    """
    Yaw swings the heading in azimuth and leaves its elevation alone.

    This is the IK-driven counterpart to the turn control: same visible
    effect on the heading, but it holds the EE position while doing it
    instead of swinging the whole arm round the base.
    """
    arm.press(BUTTON_HEAD_MODE)
    elevation = arm.elevation_deg()
    azimuth = cf.azimuth(kdl.Vector(*arm.heading()))
    start = arm.position()

    arm.run(25, {AXIS_HEAD_YAW: 1.0})

    assert cf.azimuth(kdl.Vector(*arm.heading())) > azimuth + 0.05
    assert arm.elevation_deg() == pytest.approx(elevation, abs=1.0)
    assert np.linalg.norm(arm.position() - start) < 1e-3


# ---- CARTESIAN is untouched ---------------------------------------------

def test_cartesian_still_translates_along_the_base_axes(arm):
    """The regression that matters: the old mode did not change."""
    assert arm.node.mode == MODE_CARTESIAN
    start = arm.position()
    arm.run(30, {0: 1.0})
    went = direction(start, arm.position())
    assert went == pytest.approx(np.array([1.0, 0.0, 0.0]), abs=1e-4)


def test_an_aim_key_in_cartesian_mode_publishes_nothing(arm):
    """
    Appending axes must not make CARTESIAN publish on keys it ignores.

    The emptiness test there used to be a bare any(axes), which was the
    same thing back when the contract had exactly six. With nine, an arrow
    key would have driven a zero-delta solve through the whole ladder and
    published a duplicate point at a controller that was already holding.
    """
    before = len(arm.sent)
    arm.run(20, {AXIS_HEAD_TURN: 1.0, AXIS_HEAD_NOD: 1.0})
    assert len(arm.sent) == before


def test_the_mode_button_toggles_back_and_forth(arm):
    arm.press(BUTTON_HEAD_MODE)
    assert arm.node.mode == MODE_HEAD
    arm.press(BUTTON_HEAD_MODE)
    assert arm.node.mode == MODE_CARTESIAN


def test_returning_to_cartesian_reseeds_the_target(arm):
    """
    A pose target goes stale the moment a joint moves underneath it.

    HEAD's aim controls move joints without IK, so the hazard _set_mode
    was written for applies to the HEAD -> CARTESIAN handover too.
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.run(25, {AXIS_HEAD_TURN: 1.0})
    arm.press(BUTTON_HEAD_MODE)

    reached = arm.tool()
    assert arm.node.target.p == reached.p
    start = arm.position()
    arm.run(10, {0: 1.0})
    assert direction(start, arm.position()) == pytest.approx(
        np.array([1.0, 0.0, 0.0]), abs=1e-4)


# ---- going somewhere and coming back ------------------------------------

def test_home_comes_back_to_head_mode_when_it_started_there(arm):
    """
    JOINT_EDIT and HOME are round trips, not one-way doors.

    Both used to hard-code a return to CARTESIAN however you got there, so
    pressing h in HEAD mode silently changed what every translation key
    meant - the arm came home and then drove along base axes. Reported as
    "the home function does not work well in head mode".
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.run(40, {AXIS_HEAD_TURN: 1.0})       # get away from home first
    arm.press(BUTTON_GO_HOME)
    assert arm.node.mode == MODE_HOME

    for _ in range(4000):
        if arm.node.mode != MODE_HOME:
            break
        arm.run(1)
    assert arm.node.mode == MODE_HEAD, 'HOME dumped the operator in CARTESIAN'


def test_joint_edit_comes_back_to_head_mode_when_it_started_there(arm):
    arm.press(BUTTON_HEAD_MODE)
    arm.press(BUTTON_JOINT_EDIT)
    assert arm.node.mode == MODE_JOINT_EDIT
    arm.press(BUTTON_JOINT_EDIT)
    assert arm.node.mode == MODE_HEAD


def test_joint_edit_still_comes_back_to_cartesian_from_cartesian(arm):
    """
    The old round trip is unchanged.

    base_mode only remembers where you were; it never prefers HEAD.
    """
    assert arm.node.mode == MODE_CARTESIAN
    arm.press(BUTTON_JOINT_EDIT)
    arm.press(BUTTON_JOINT_EDIT)
    assert arm.node.mode == MODE_CARTESIAN


# ---- the enclosure toggle -----------------------------------------------

def test_the_enclosure_toggle_frees_the_arm_and_puts_the_guard_back(arm):
    """
    Pressing b releases both boxes at once, for full reach.

    Freeing only the EE box would still hold every link off the floor and
    inside the wall planes, so half a release is not the thing that was
    asked for. The guard has to come back on the second press, though - the
    dangerous direction is only one of them.
    """
    node = arm.node
    # A box far too small for the arm, so both guards certainly bite.
    node.ee_min = node.body_min = np.array([-0.05, -0.05, 0.10])
    node.ee_max = node.body_max = np.array([0.05, 0.05, 0.20])
    node._reseed_target()

    assert node.enclosure_on
    assert node._clamp_target_position(kdl.Vector(5.0, 0.0, 0.15))[0] < 1.0

    arm.press(BUTTON_ENCLOSURE)
    assert not node.enclosure_on
    assert node._clamp_target_position(
        kdl.Vector(5.0, 0.0, 0.15))[0] == pytest.approx(5.0)
    assert node._body_ok([2.0] * node.n, node.q_cmd) == (True, None)
    assert 'ENCLOSURE OFF' in node._control_frame_label()

    arm.press(BUTTON_ENCLOSURE)
    assert node.enclosure_on
    assert 'ENCLOSURE OFF' not in node._control_frame_label()


# ---- the vertical-heading frame stability --------------------------------

def test_every_direction_works_with_the_head_facing_the_ground(arm):
    """
    Translating in the plane perpendicular to a vertical heading.

    This is the pick-and-place motion - gripper pointing down, driven around
    above the table - and it was broken twice over by the same root cause in
    two different guises. Near vertical the control frame's up was built by
    projecting world up, which divides out an almost-zero horizontal
    component of the heading; the direction that came back was set by the
    0.04 deg of scatter in each solve, so left and up rotated every tick and
    holding a key walked the tool round a tiny circle. Net travel over 30
    ticks was 2.4 mm out of a commanded 60.

    Then the first fix chose its sign from the projected vector's own z
    component, which goes as sin(t)cos(t) in the tilt away from vertical and
    is therefore zero-plus-noise at the pole: the frame inverted on
    alternate ticks instead, for a net 0.01 mm.

    So this asserts the two things that actually matter and were each
    violated once: real distance covered, and the direction covered being
    the one that was asked for.

    Since 2026-10-13 the moves follow the pretend camera on the gripper
    (test_camera_frame.py), which comes from a rotation and is never
    singular; the direction asked for is that move frame's.
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.press(BUTTON_LOCK_DOWN)
    arm.settle()
    assert arm.elevation_deg() == pytest.approx(-90.0, abs=1.0)

    settled = list(arm.node.q_cmd)
    for axis, sign in ((0, 1.0), (0, -1.0), (1, 1.0),
                       (1, -1.0), (2, 1.0), (2, -1.0)):
        arm.node.q_cmd = list(settled)
        arm.node._reseed_target()
        arm.node._update_control_frame()
        basis = arm.node.move_basis
        column = (basis.UnitX(), basis.UnitY(), basis.UnitZ())[axis]
        want = np.array([column[i] for i in range(3)]) * sign

        start = arm.position()
        arm.run(arrive(arm, 30), {axis: sign})
        went = arm.position() - start
        travelled = np.linalg.norm(went)

        assert travelled > 0.015, (
            f'axis {axis} sign {sign:+.0f} moved only {travelled * 1000:.1f} mm '
            'of a commanded 60 - the control frame is spinning again')
        assert float(np.dot(went / travelled, want)) > 0.99, (
            f'axis {axis} sign {sign:+.0f} moved {travelled * 1000:.1f} mm but '
            'not along the axis that was asked for')


def test_the_frame_does_not_flip_or_spin_at_a_vertical_heading(arm):
    """The basis must be steady tick to tick when the head points down."""
    arm.press(BUTTON_HEAD_MODE)
    arm.press(BUTTON_LOCK_DOWN)
    arm.settle()

    seen = []
    for _ in range(12):
        arm.run(1, {1: 1.0})
        seen.append(np.array([arm.node.basis.UnitY()[i] for i in range(3)]))
    for later in seen[1:]:
        assert float(np.dot(seen[0], later)) > 0.99, (
            'the frame flipped or spun between ticks: '
            f'{seen[0]} then {later}')


# ---- the enclosure skin --------------------------------------------------

def test_a_rotation_at_a_wall_is_not_refused_over_microns(arm):
    """
    Turning and nodding must still work with a link resting on a bound.

    The "never further out" rule compares to within a micron, and a pure
    rotation sweeps a link's worst corner along an arc - which leaves a flat
    wall by microns immediately. So roughly half of all aim directions were
    refused on a violation far too small to see, and the message said
    "would go 0 mm through the +y wall": the guard firing AND announcing
    that nothing was in the way.

    Measured before the fix, after driving the EE out to its y bound: the
    turn published on 20 ticks out of 300 and the nod on 3 out of 300.
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.run(300, {1: 1.0})          # drive out to the +y bound

    working = 0
    for axis in (AXIS_HEAD_TURN, AXIS_HEAD_NOD, AXIS_HEAD_SWING):
        for sign in (1.0, -1.0):
            before = list(arm.node.q_cmd)
            arm.run(60, {axis: sign})
            if max(abs(a - b) for a, b in
                   zip(before, arm.node.q_cmd)) > 1e-6:
                working += 1
    assert working >= 4, (
        f'only {working} of 6 aim directions move with a link on a bound')


def test_the_skin_does_not_let_the_arm_creep_out(arm):
    """
    A tolerance that lets rotation work must not become a leak.

    Below the skin the arm moves freely; above it the "never further out"
    rule applies again, so the excursion is bounded however long a key is
    leaned on.
    """
    arm.press(BUTTON_HEAD_MODE)
    arm.run(600, {1: 1.0})               # long past where it stops advancing
    over = arm.node._body_violation(arm.node.q_cmd)[0]
    assert over <= BODY_SKIN + 1e-4, (
        f'arm crept {over * 1000:.2f} mm outside body_bounds')


def test_a_real_violation_is_reported_with_a_readable_number(arm):
    """Never "0 mm" again - anything that rounds to 0.00 is inside the skin."""
    node = arm.node
    node.body_min = np.array([-0.05, -0.05, 0.10])
    node.body_max = np.array([0.05, 0.05, 0.20])
    ok, why = node._body_ok(node.q_cmd, node.q_cmd)
    if not ok:
        number = why.split(' mm')[0].split()[-1]
        assert float(number) > 0.0, f'reported a zero-sized violation: {why!r}'


# ---- /arm_teleop/blocked -------------------------------------------------

@pytest.fixture
def enclosed(urdf):
    """
    Stand the arm up inside the SHIPPED enclosure, keeping every blocked publish.

    The `arm` fixture runs on the node's never-binding +/-10 m defaults,
    which is right for the control law and useless for a wall. These are
    the bounds robot.launch.xml loads, read from the file rather than
    copied, so a change to the enclosure cannot leave these tests passing
    against walls that no longer exist.
    """
    share = pathlib.Path(get_package_share_directory('arm_description'))
    bounds = yaml.safe_load((share / 'config' / 'enclosure.yaml').read_text())[
        'cartesian_teleop']['ros__parameters']
    rclpy.init()
    node = CartesianTeleop(parameter_overrides=[
        Parameter('robot_description', Parameter.Type.STRING, urdf),
        *[Parameter(name, Parameter.Type.DOUBLE_ARRAY, [float(v) for v in value])
          for name, value in bounds.items() if name != 'floor_z'],
    ])
    live = Arm(node)
    live.blocked_sent = []
    node.blocked_pub.publish = lambda msg: live.blocked_sent.append(msg.data)
    live.feedback(HOME)
    yield live
    node.destroy_node()
    rclpy.shutdown()


def test_blocked_is_latched_state_and_starts_false(enclosed):
    """A station started after the arm must still learn the answer."""
    node = enclosed.node
    assert node.blocked is False
    assert (node.blocked_pub.qos_profile.durability
            == DurabilityPolicy.TRANSIENT_LOCAL)


def test_leaning_into_the_floor_blocks_until_the_arm_backs_off(enclosed):
    """
    The case a child actually hits, and the one no rejection ever reports.

    Leaning on a key clamps the target ONTO the wall and IK then solves it
    cleanly, so the only trace the wall stopped anything is the clamp. Once
    blocked it stays blocked with the key released - the arm is still
    sitting where the wall stopped it - and one publish covers the whole
    lean, not one per tick.
    """
    enclosed.run(arrive(enclosed, 250), {2: -1.0})
    # On the tool's floor bound, or a few mm over it where a link's own bound
    # holds first: 24.3 mm over a 20 mm floor, probed 2026-11-10, when the
    # margins went from 5 and 2 cm to 2 and 1 (it was exactly the bound).
    floor = enclosed.node.ee_min[2]
    assert floor - 1e-3 <= enclosed.position()[2] <= floor + 0.006
    assert enclosed.blocked_sent == [True]

    enclosed.run(10)
    assert enclosed.blocked_sent == [True]

    enclosed.run(3, {2: 1.0})
    assert enclosed.blocked_sent == [True, False]


def test_a_link_on_the_body_bound_blocks_even_with_the_tool_clear(enclosed):
    """
    The body guard counts, not just the EE box.

    The body box is raised here so a link reaches it with the tool still
    35 mm above its own floor - the EE clamp cannot be what fired. Every
    attempt the ladder makes is then refused by the body guard, and that
    has to read as the wall, not as the arm giving up for its own reasons.
    """
    node = enclosed.node
    node.body_min = np.array([node.body_min[0], node.body_min[1], 0.10])
    for _ in range(arrive(enclosed, 200)):
        enclosed.run(1, {2: -1.0})
        if node.blocked:
            break
    assert enclosed.blocked_sent == [True]
    assert not node.blocked_by_self
    assert enclosed.position()[2] > node.ee_min[2] + 0.02


def test_the_ladder_tells_a_hold_by_the_arms_own_parts_from_the_walls(enclosed):
    """
    /arm_teleop/blocked_by_self says which test held the arm (2026-12-04).

    The station told every hold as ARM AT THE INVISIBLE WALL, and the
    operator, watching the real arm nowhere near a wall, said so: teleop's
    log had the self check holding link4 off the wrist plate's flashlight.
    The guard's reads are made up here, so each case is exact: every move
    the ladder tries is refused, first by the self check, then by a wall.
    """
    node = enclosed.node
    sent = []
    node.blocked_self_pub.publish = lambda msg: sent.append(msg.data)
    assert (node.blocked_self_pub.qos_profile.durability
            == DurabilityPolicy.TRANSIENT_LOCAL)
    start = list(node.q_cmd)
    clear = ((0.0, None, None, None), (0.0, None, None))
    reads = {'move': ((0.0, None, None, None),
                      (0.01, 'link4', 'wrist_camera_mount_base:flashlight'))}
    node._guard = lambda q: clear if np.allclose(q, start) else reads['move']

    enclosed.run(3, {0: 1.0})
    assert node.q_cmd == start
    assert node.blocked and node.blocked_by_self

    reads['move'] = ((0.01, 'link4', 0, 1), (0.0, None, None))
    enclosed.run(3, {0: 1.0})
    assert node.q_cmd == start
    assert node.blocked and not node.blocked_by_self
    assert enclosed.blocked_sent == [True]
    assert sent == [True, False]


@pytest.fixture
def roomy(urdf):
    """
    Stand the `enclosed` arm up with every wall moved out past its reach.

    For the one test that needs the arm to run out of ARM before it meets a
    wall: inside the shipped box it never does, from HOME, in any direction
    tried. Measured on 2026-10-07 with an unlimited tick budget, +y and the
    +x+y diagonal both reach the wall, the corner at 0.353 m included.
    """
    rclpy.init()
    node = CartesianTeleop(parameter_overrides=[
        Parameter('robot_description', Parameter.Type.STRING, urdf),
        Parameter('ee_bounds_min', Parameter.Type.DOUBLE_ARRAY, [-0.5, -0.5, 0.05]),
        Parameter('ee_bounds_max', Parameter.Type.DOUBLE_ARRAY, [0.5, 0.5, 0.6]),
        Parameter('body_bounds_min', Parameter.Type.DOUBLE_ARRAY, [-0.53, -0.53, 0.02]),
        Parameter('body_bounds_max', Parameter.Type.DOUBLE_ARRAY, [0.53, 0.53, 0.63]),
    ])
    live = Arm(node)
    live.blocked_sent = []
    node.blocked_pub.publish = lambda msg: live.blocked_sent.append(msg.data)
    live.feedback(HOME)
    yield live
    node.destroy_node()
    rclpy.shutdown()


def test_running_out_of_reach_is_not_the_wall(roomy):
    """
    The arm's own limits must not be blamed on the enclosure.

    Pushed along +y from HOME the myCobot runs out of arm. The ladder slows
    it to a crawl there, and a child would see it stop, but telling them it
    hit the invisible wall would be telling them something false.

    This used to run in the shipped enclosure and claim the arm ran out of
    reach 30 mm short of its wall. It never did: the old ladder only crawled
    slowly enough that the tick budget ended first, and given longer it
    reached the wall and fired blocked like any other move. When the ladder
    learned to rescale a too-fast step instead of halving it, the arm got
    there within the budget (2026-10-07). So the walls are moved out of
    reach here, and the budget is long enough for the arm to stop: it
    stops at y = 0.288 m, past the shipped wall, within 900 of these ticks.
    Every tick after that is a full failed ladder, ~80 ms, so keep the
    second run short.
    """
    roomy.run(arrive(roomy, 1000), {1: 1.0})
    stopped_at = roomy.position()[1]
    roomy.run(arrive(roomy, 25), {1: 1.0})
    assert roomy.position()[1] == pytest.approx(stopped_at, abs=0.002)
    assert stopped_at < roomy.node.ee_max[1] - 0.05
    assert roomy.blocked_sent == []


def test_switching_the_enclosure_off_clears_blocked(enclosed):
    """With nothing guarding, nothing can be refusing."""
    enclosed.run(arrive(enclosed, 250), {2: -1.0})
    assert enclosed.node.blocked
    enclosed.press(BUTTON_ENCLOSURE)
    assert enclosed.blocked_sent == [True, False]


def test_a_joint_edit_the_guard_refuses_is_blocked_too(enclosed):
    """
    JOINT_EDIT jogs joints directly, but the same walls stop it.

    Taken to the floor, backed a few millimetres off, then jogging joint 2
    meets the walls again. It jogged +1 until 2026-11-10, when the shipped
    box grew to +-0.381 m (enclosure.yaml) and +1 met nothing in 800 ticks
    (probed); -1 was blocked within 100.
    """
    enclosed.run(arrive(enclosed, 250), {2: -1.0})
    enclosed.run(3, {2: 1.0})
    assert enclosed.blocked_sent == [True, False]

    enclosed.press(BUTTON_JOINT_EDIT)
    enclosed.press(BUTTON_JOINT_NEXT)
    enclosed.press(BUTTON_JOINT_NEXT)
    assert enclosed.node.selected == 2
    enclosed.run(200, {AXIS_JOINT_JOG: -1.0})
    assert enclosed.blocked_sent == [True, False, True]
