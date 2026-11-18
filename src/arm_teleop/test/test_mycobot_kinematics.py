"""
Pin the myCobot 280 description down to the facts it was built from.

test_kinematics.py guards build_chain() against the URDF->KDL convention trap
using synthetic URDFs. This file does the complementary job: it processes the
REAL description that arm_description ships and asserts the specific numbers
the rest of the project reasons about - the tool position, the joint limits,
which joints are parallel, and that the home pose is not the singular one the
upstream package ships.

Every expected value here was derived independently of KDL (by walking the
chain in numpy) before the description was written, not read back out of it.
"""
import importlib.util
import math
import pathlib
import random
import re

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import (build_chain, chain_joints,
                                         joint_origin_and_axis, LinkHull,
                                         plan_joint_path, step_toward,
                                         surface_name)
from arm_teleop.joint_edit_markers import ring_orientation, turn_about_axis
import numpy as np
import PyKDL as kdl
import pytest
from urdf_parser_py.urdf import URDF
import xacro
import yaml

# Reuse the from-scratch numpy FK rather than copying it: its whole value is
# being an implementation that never touches KDL, and two drifting copies
# would quietly lose that.
_spec = importlib.util.spec_from_file_location(
    '_test_kinematics', pathlib.Path(__file__).parent / 'test_kinematics.py')
_tk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_tk)
reference_fk, kdl_fk = _tk.reference_fk, _tk.kdl_fk

# Per-joint position limits, the tighter of the arm's own firmware (read with
# get_joint_min_angle / get_joint_max_angle, 2026-09-30) and the vendor spec
# sheet. J2/J3/J4/J5 are firmware-limited and J5 is ASYMMETRIC; the spec sheet's
# symmetric +/-165 for J1-J5 was up to 25 deg too generous. See
# docs/mycobot-hardware.md section 6 and the lim_table comment in
# mycobot_280_macro.xacro.
JOINT_LIMITS = {
    'joint1': (-2.87979,  2.87979),   # 165 deg, spec (firmware allows 168)
    'joint2': (-2.44346,  2.44346),   # 140 deg, firmware
    'joint3': (-2.61799,  2.61799),   # 150 deg, firmware
    'joint4': (-2.61799,  2.61799),   # 150 deg, firmware
    'joint5': (-2.70526,  2.79252),   # -155/+160 deg, firmware, asymmetric
    # joint6: -45 +/- 90 deg since 2026-11-18, a soft limit for the wrist
    # camera (mycobot_280_macro.xacro); the spec sheet's +/-179 was before.
    'joint6': (-2.35619,  0.78539),
}
# ee_mount at the all-zero pose, from walking the kinematics.yaml chain by hand.
ZERO_POSE_TOOL = np.array([0.1206, -0.0646, 0.4111])


@pytest.fixture(scope='module')
def description():
    share = pathlib.Path(get_package_share_directory('arm_description'))
    # The BARE arm. This file pins down the arm itself; the gripper has its
    # own, test_flexible_gripper.py, which also checks that fitting it leaves
    # everything here unchanged.
    doc = xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                             mappings={'robot_model': 'mycobot_280',
                                       'end_effector': 'none'})
    robot = URDF.from_xml_string(doc.toxml())
    chain, names, limits, _ = build_chain(robot, 'base_link', 'ee_mount')
    return robot, chain, names, limits


def test_chain_joints_agrees_with_build_chain(description):
    """
    Check the rings and the kinematics agree on joint names and order.

    joint_edit_markers places a ring per joint from chain_joints(), while
    the solver indexes q from build_chain(). They share a walk today, and
    this is what stops them being split apart later: if the orders ever
    diverged, the rings would still drag and the arm would still move - it
    would just move a joint other than the one under the cursor, with
    nothing raising anywhere.
    """
    robot, _, names, _ = description
    assert [j.name for j in chain_joints(robot, 'base_link', 'ee_mount')
            if j.type != 'fixed'] == names


def _axes_in_base(chain, q):
    """Angular part of the geometric Jacobian - column i is joint i's axis."""
    ja = kdl.JntArray(len(q))
    for i, v in enumerate(q):
        ja[i] = v
    jac = kdl.Jacobian(len(q))
    kdl.ChainJntToJacSolver(chain).JntToJac(ja, jac)
    return np.array([[jac[3 + r, c] for c in range(len(q))] for r in range(3)])


def _condition_number(chain, q):
    ja = kdl.JntArray(len(q))
    for i, v in enumerate(q):
        ja[i] = v
    jac = kdl.Jacobian(len(q))
    kdl.ChainJntToJacSolver(chain).JntToJac(ja, jac)
    J = np.array([[jac[r, c] for c in range(len(q))] for r in range(6)])
    s = np.linalg.svd(J, compute_uv=False)
    return s[0] / max(s[-1], 1e-15)


def test_every_link_has_mass(description):
    """
    Massless links are silently deleted by sdformat, and so are their joints.

    The upstream mycobot_280_description has no <inertial> on any link, so an
    unguarded import of it produces an arm that disintegrates the moment it
    reaches Gazebo. This is the test that stops that regressing back in.
    """
    robot, _, _, _ = description
    # base_link, link1-6, ee_mount, and tcp - the tool point every
    # end_effector variant provides.
    assert len(robot.links) == 9, [link.name for link in robot.links]
    for link in robot.links:
        assert link.inertial is not None, f'{link.name} has no <inertial>'
        assert link.inertial.mass > 0.0, f'{link.name} has zero mass'
    total = sum(link.inertial.mass for link in robot.links)
    assert 0.6 < total < 1.2, (
        f'modelled mass {total:.3f} kg is nowhere near the ~0.85 kg this arm '
        f'weighs - upstream ships UR5 masses totalling 19.2 kg')


def test_fk_matches_independent_reference(description):
    """FK must agree with a from-scratch URDF implementation everywhere."""
    robot, chain, names, _ = description
    rng = np.random.default_rng(0)
    worst_p = worst_R = 0.0
    for q in rng.uniform(-2.5, 2.5, (500, len(names))):
        R_ref, p_ref = reference_fk(robot, 'base_link', 'ee_mount', q)
        R_kdl, p_kdl = kdl_fk(chain, q)
        worst_p = max(worst_p, np.linalg.norm(p_kdl - p_ref))
        worst_R = max(worst_R, np.linalg.norm(R_kdl - R_ref))
    assert worst_p < 1e-9, f'position drifts up to {worst_p:.4f} m from URDF'
    assert worst_R < 1e-9, f'orientation drifts up to {worst_R:.2e} from URDF'


def test_zero_pose_tool_position(description):
    """The one number that says the kinematics were transcribed correctly."""
    _, chain, _, _ = description
    _, p = kdl_fk(chain, [0.0] * 6)
    np.testing.assert_allclose(p, ZERO_POSE_TOOL, atol=1e-4)


def test_joint_limits_match_the_firmware(description):
    """
    Per-joint, and J5 is asymmetric. See JOINT_LIMITS above.

    This test used to assert a symmetric +/-165 for J1-J5 "from the vendor spec
    sheet". Reading the arm's own firmware on 2026-09-30 showed the spec sheet
    was wrong about four of the six: J2 is +/-140, J3 and J4 are +/-150, and J5
    is -155/+160. A URDF looser than the firmware does not gain travel, it just
    lets teleop issue commands the firmware rejects with error codes 1-6.

    Upstream's joint_limits.yaml claims +/-179.9 for all six, which is wronger
    still and would drive the servos into their stops.
    """
    _, _, names, limits = description
    assert names == [f'joint{i}' for i in range(1, 7)]
    for name, (lo, hi) in zip(names, limits):
        assert (lo, hi) == pytest.approx(JOINT_LIMITS[name], abs=1e-5), name


def test_no_joint_limit_is_looser_than_the_firmware(description):
    """
    The invariant behind JOINT_LIMITS, stated independently of its values.

    A URDF limit wider than the firmware's on either side is the failure this
    whole table exists to prevent, so assert it directly rather than trusting
    that the numbers above were transcribed correctly.
    """
    firmware_deg = {          # measured 2026-09-30, degrees
        'joint1': (-168.0, 168.0),
        'joint2': (-140.0, 140.0),
        'joint3': (-150.0, 150.0),
        'joint4': (-150.0, 150.0),
        'joint5': (-155.0, 160.0),
        'joint6': (-180.0, 180.0),
    }
    _, _, names, limits = description
    for name, (lo, hi) in zip(names, limits):
        f_lo, f_hi = (np.deg2rad(v) for v in firmware_deg[name])
        assert lo >= f_lo - 1e-6, f'{name} lower {lo} is below firmware {f_lo}'
        assert hi <= f_hi + 1e-6, f'{name} upper {hi} is above firmware {f_hi}'


def test_the_parallel_triple_is_joints_2_3_4(description):
    """
    Which joints share an axis decides where Cartesian jogging walls up.

    On the test arm it was joint2/3/5, and holding EE orientation while
    translating pinned joint5 against its stop - see ORIENTATION_RELAXATION in
    cartesian_teleop. On this arm the triple is joint2/3/4, so joint4 is the
    joint to watch. Anything that reasons about the wall must name joint4.
    """
    _, chain, _, _ = description
    axes = _axes_in_base(chain, [0.0] * 6)
    a2, a3, a4, a5 = (axes[:, i] for i in (1, 2, 3, 4))
    assert abs(np.dot(a2, a3)) > 0.999999, 'joint2 and joint3 are not parallel'
    assert abs(np.dot(a2, a4)) > 0.999999, 'joint2 and joint4 are not parallel'
    assert abs(np.dot(a2, a5)) < 0.01, 'joint5 is parallel to the pitch triple'


def test_rotation_about_the_triple_is_the_sum_of_the_three(description):
    """
    Rotations about parallel axes add - which is exactly why the wall exists.

    Holding EE orientation fixed while translating pins
    joint4 = EE_rotation - (joint2 + joint3), and reaching anywhere changes
    joint2 + joint3. Kept well inside +/-pi so the axis-angle does not wrap.
    """
    _, chain, _, _ = description
    R0, _ = kdl_fk(chain, [0.0] * 6)
    rng = np.random.default_rng(5)
    worst = 0.0
    for _ in range(200):
        q = np.zeros(6)
        q[1], q[2], q[3] = rng.uniform(-0.5, 0.5, 3)
        R, _ = kdl_fk(chain, q)
        rel = R0.T @ R
        angle = np.arccos(np.clip((np.trace(rel) - 1) / 2, -1.0, 1.0))
        worst = max(worst, abs(angle - abs(q[1] + q[2] + q[3])))
    assert worst < 1e-9, f'not additive: off by {worst:.2e} rad'


def test_the_all_zero_pose_is_singular(description):
    """
    joint1 and joint5 are parallel at zero, so the Jacobian loses rank.

    This is why config/mycobot_280/initial_positions.yaml is not all zeros,
    unlike the upstream package's. Guards against someone "tidying" it back.
    """
    _, chain, _, _ = description
    assert _condition_number(chain, [0.0] * 6) > 1e6


def test_home_pose_is_usable(description):
    """The shipped home pose must be non-singular and clear of every stop."""
    _, chain, names, limits = description
    share = pathlib.Path(get_package_share_directory('arm_description'))
    positions = yaml.safe_load(
        (share / 'config' / 'mycobot_280' / 'initial_positions.yaml').read_text()
    )['initial_positions']
    q = [positions[n] for n in names]

    assert any(v != 0.0 for v in q), 'home pose is the singular all-zero pose'
    cond = _condition_number(chain, q)
    assert cond < 40.0, f'home pose conditioning is {cond:.1f}'
    for name, v, (lo, hi) in zip(names, q, limits):
        assert min(v - lo, hi - v) > 0.5, f'{name} starts {v} - too near a stop'


# ---- body-in-enclosure guard ----------------------------------------------
#
# These mirror arm_description/config/enclosure.yaml's body_bounds (interior less
# body_margin). Written out rather than read from arm_gazebo so this package's
# tests do not depend on that one; arm_gazebo's test_enclosure_consistency
# keeps the YAML itself honest.
BODY_MIN = np.array([-0.28, -0.28, 0.02])
BODY_MAX = np.array([0.28, 0.28, 0.43])
EE_MIN = np.array([-0.25, -0.25, 0.05])     # ee_bounds, likewise
EE_MAX = np.array([0.25, 0.25, 0.40])
# The shipped home, read rather than copied so the two cannot drift.
HOME = [yaml.safe_load(
    (pathlib.Path(get_package_share_directory('arm_description'))
     / 'config' / 'mycobot_280' / 'initial_positions.yaml').read_text()
)['initial_positions'][f'joint{i}'] for i in range(1, 7)]
# What home was before the gripper moved it. The planner test below was built
# around a tangle whose straight line back to THIS pose crosses the ceiling;
# it tests the planner, not the shipped home, so it keeps its own goal.
READY_BEFORE_GRIPPER = [0.0, 0.11, -2.02, 1.0, -0.1, -0.1]


def _jnt(q):
    a = kdl.JntArray(len(q))
    for i, v in enumerate(q):
        a[i] = v
    return a


@pytest.fixture(scope='module')
def body(description):
    robot, chain, _, limits = description
    fk = kdl.ChainFkSolverPos_recursive(chain)
    hull = LinkHull(robot, 'base_link', 'ee_mount')

    def violation(q):
        return hull.violation(fk, _jnt(q), BODY_MIN, BODY_MAX)
    return hull, fk, violation, limits


def test_every_link_has_collision_geometry_the_guard_can_read(body):
    """A link the guard silently skips is a link that can hit the floor."""
    hull, _, _, _ = body
    assert hull.names == ['link1', 'link2', 'link3', 'link4', 'link5',
                          'link6', 'ee_mount']
    assert not hull.skipped


def test_home_is_inside_the_enclosure(body):
    """The home pose has to pass its own guard, or HOME could never end."""
    _, _, violation, _ = body
    assert violation(HOME)[0] == 0.0


def test_a_link_in_the_floor_is_caught_with_the_ee_inside_its_box(body):
    """
    The reason the body guard exists.

    In this pose the EE is inside ee_bounds - so the old EE-only guard, and
    the Cartesian target clamp, both call it fine - while link5 is below
    the floor. In Gazebo that is a collision with the ground plane, and the
    contact shoves the arm's weak joints around: "the arm moves on its own".
    """
    _, fk, violation, _ = body
    q = [0.0, -1.39, -2.62, 0.6, -0.1, -0.1]
    ee = kdl.Frame()
    fk.JntToCart(_jnt(q), ee)
    p = np.array([ee.p[0], ee.p[1], ee.p[2]])
    assert np.all(p >= EE_MIN) and np.all(p <= EE_MAX), 'EE left its box'

    metres, link, axis, side = violation(q)
    assert metres > 0.01
    assert (link, surface_name(axis, side)) == ('link5', 'the floor')


def test_home_plans_round_the_ceiling_from_a_flipped_elbow(body):
    """
    A real tangle whose straight line home goes through the ceiling.

    joint3 on the wrong side of vertical has to swing back through
    straight-up, and the straight joint-space line there would put ee_mount
    46 mm past the ceiling bound. Reachable by joint edit alone (joint4 to
    -2.8, joint3 to 1.2, joint4 to 0.0), which is how the live check gets
    there. Checks the motion the node will EXECUTE - step_toward at the
    real velocity ceiling, every tick - not just the waypoints.
    """
    _, _, violation, limits = body
    start = [0.0, 0.11, 1.2, 0.0, -0.1, -0.1]
    assert violation(start)[0] == 0.0

    def valid(q):
        return violation(q)[0] <= 1e-6

    goal = READY_BEFORE_GRIPPER
    straight = [[s + (h - s) * k / 200 for s, h in zip(start, goal)]
                for k in range(201)]
    assert not all(valid(q) for q in straight), \
        'the straight line is clear - this no longer tests the planner'

    gen = plan_joint_path(start, goal, limits, valid, random.Random(0))
    try:
        while True:
            next(gen)
    except StopIteration as done:
        path = done.value
    assert path is not None, 'no way home found'

    q, max_step = list(start), [1.0 / 50.0] * 6
    for waypoint in path:
        while q != [float(v) for v in waypoint]:
            q = step_toward(q, list(waypoint), max_step)
            assert valid(q), f'executed path leaves the enclosure at {q}'
    assert q == goal


def test_every_ring_turns_about_its_own_joint(description):
    """
    Each RViz drag ring must spin about the joint it drives, on every joint.

    RViz composes the marker pose (the joint origin, rotation included) with
    the control orientation, so the two have to be checked TOGETHER - the
    quaternion alone was tested and correct, and the joint2, joint5 and
    joint6 rings still came out 90 deg off, because their origins rotate the
    axis and it was being rotated twice. A drag on them read as zero. This
    composes them exactly as RViz does, on the real description, and then
    reads a drag about the ring RViz would draw back through the same
    arithmetic the marker node uses.
    """
    robot = description[0]
    for j in chain_joints(robot, 'base_link', 'ee_mount'):
        if j.type == 'fixed':
            continue
        frame, axis = joint_origin_and_axis(j)
        control = kdl.Rotation.Quaternion(*ring_orientation(frame, axis))
        drawn = frame.M * (control * kdl.Vector(1, 0, 0))
        want = kdl.Vector(axis[0], axis[1], axis[2])
        want.Normalize()
        assert (drawn - want).Norm() < 1e-9, f'{j.name} ring is off its axis'

        for angle in (0.4, -0.7):
            dragged = kdl.Frame(kdl.Rotation.Rot(drawn, angle) * frame.M,
                                frame.p)
            got = turn_about_axis(frame, dragged, axis)
            assert abs(got - angle) < 1e-9, f'{j.name}: dragged {angle}, read {got}'


# ---- HOME on the real arm: the ready pose (2026-10-11) ----------------------
#
# On hardware the startup pose is wherever the arm powered on - the parked pose
# after a power cycle - so the real arm's launch loads arm_hardware's
# mycobot_teleop.yaml, which makes HOME the ready pose. Read from the source
# tree, so these test the file a build will install.
SRC = pathlib.Path(__file__).resolve().parents[2]
MYCOBOT_TELEOP = SRC / 'arm_hardware' / 'config' / 'mycobot_teleop.yaml'
READY_DEG = [0.0, -20.0, -50.0, -20.0, 0.0, 0.0]


def _real_arm_home():
    return yaml.safe_load(MYCOBOT_TELEOP.read_text())[
        'cartesian_teleop']['ros__parameters']['home_positions']


def test_real_arm_home_is_the_ready_pose(description):
    _, _, names, _ = description
    home = _real_arm_home()
    assert len(home) == len(names) == 6
    assert home == pytest.approx([math.radians(d) for d in READY_DEG], abs=1e-12)


def test_real_arm_home_is_usable(description, body):
    """Clear of every stop, well conditioned, and inside both guards."""
    _, chain, names, limits = description
    _, fk, violation, _ = body
    home = _real_arm_home()
    for name, v, (lo, hi) in zip(names, home, limits):
        assert min(v - lo, hi - v) > 0.5, f'{name} at {v} is too near a stop'
    # Not the mock home's < 40: that bound was set for a different pose. This
    # pose's evidence is a measurement - every direction ran smoothly from it
    # on the real arm (docs/mycobot-hardware.md section 12, Finding 3). On
    # this mixed metre/radian measure it scores 51.4, the mock home 34.7, the
    # parked pose 65.7 and upright ~1.8e15 (2026-10-11), so < 100 catches a
    # typo that lands near a singularity without pretending to rank poses.
    cond = _condition_number(chain, home)
    assert cond < 100.0, f'ready pose conditioning is {cond:.1f}'
    assert violation(home)[0] == 0.0
    frame = kdl.Frame()
    fk.JntToCart(_jnt(home), frame)
    tool = np.array([frame.p.x(), frame.p.y(), frame.p.z()])
    assert np.all(tool >= EE_MIN) and np.all(tool <= EE_MAX), tool


def test_only_the_real_arm_and_its_stand_in_load_that_home():
    """
    Mock and Gazebo keep HOME as their startup pose, unless told otherwise.

    real_arm_poses says they stand in for the real arm, as the station's
    screen arm does (arm_stack.sh mock, 2026-11-02).
    """
    launch = (SRC / 'arm_bringup' / 'launch' / 'robot.launch.xml').read_text()
    assert '<arg name="real_arm_poses" default="false"' in launch
    assert re.search(
        r'<let name="teleop_hardware_config"\s+value="\$\(if \$\(or \$\(var real_arm\) '
        r'\$\(var real_arm_poses\)\) '
        r'\$\(find-pkg-share arm_hardware\)/config/mycobot_teleop\.yaml '
        r'\$\(var enclosure_config\)\)"/>', launch)
    node = launch[launch.index('exec="cartesian_teleop"'):]
    node = node[:node.index('</node>')]
    assert '<param from="$(var teleop_hardware_config)"/>' in node
