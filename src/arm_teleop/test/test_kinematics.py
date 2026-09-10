"""
Guards build_chain() against the URDF->KDL joint-convention trap.

KDL evaluates a segment as Joint.pose(q) * frame, i.e. rotate then
translate. URDF means translate then rotate. Building the chain the
obvious-looking way - joint origin left at (0,0,0), URDF <origin> handed
to the segment - produces a chain that is perfectly self-consistent (its
own FK and IK agree, nothing raises) but describes a DIFFERENT ROBOT,
with its link lengths shifted by one joint. Nothing catches that except
comparing against an independent forward-kinematics implementation.

So the reference here is written from scratch with numpy and deliberately
does not touch KDL.
"""
from arm_teleop.cartesian_teleop import build_chain
import numpy as np
import PyKDL as kdl
import pytest
from urdf_parser_py.urdf import URDF


def _revolute(name, parent, child, xyz, axis, rpy='0 0 0'):
    return f"""
  <link name="{child}"/>
  <joint name="{name}" type="revolute">
    <parent link="{parent}"/><child link="{child}"/>
    <origin xyz="{xyz}" rpy="{rpy}"/><axis xyz="{axis}"/>
    <limit lower="-3.14" upper="3.14" effort="20" velocity="2"/>
  </joint>"""


# Mirrors arm_description/urdf/arm.urdf.xacro exactly: a straight +Z stack
# with alternating Z (pan/roll/yaw) and Y (lift/elbow/pitch) axes.
ARM_URDF = f"""<?xml version="1.0"?>
<robot name="test_arm">
  <link name="base_link"/>
  {_revolute('joint1', 'base_link', 'link1', '0 0 0.05', '0 0 1')}
  {_revolute('joint2', 'link1', 'link2', '0 0 0.10', '0 1 0')}
  {_revolute('joint3', 'link2', 'link3', '0 0 0.25', '0 1 0')}
  {_revolute('joint4', 'link3', 'link4', '0 0 0.22', '0 0 1')}
  {_revolute('joint5', 'link4', 'link5', '0 0 0.06', '0 1 0')}
  {_revolute('joint6', 'link5', 'link6', '0 0 0.06', '0 0 1')}
  <link name="ee_mount"/>
  <joint name="ee_mount_joint" type="fixed">
    <parent link="link6"/><child link="ee_mount"/>
    <origin xyz="0 0 0.05" rpy="0 0 0"/>
  </joint>
</robot>
"""

# Rotated <origin> rpy and off-axis <axis> vectors. The real arm has neither,
# but build_chain() has to handle them, and they exercise the other half of
# the bug: the joint axis must be rotated into the parent frame.
SKEWED_URDF = f"""<?xml version="1.0"?>
<robot name="skewed">
  <link name="base_link"/>
  {_revolute('a', 'base_link', 'l1', '0.1 0 0.2', '0 0 1', rpy='0.4 -0.7 0.2')}
  {_revolute('b', 'l1', 'l2', '0 0.15 0.05', '0.577 0.577 0.577', rpy='1.1 0 0.3')}
  {_revolute('c', 'l2', 'l3', '0.07 0 0.12', '0 1 0', rpy='-0.5 0.9 -1.2')}
  <link name="ee_mount"/>
  <joint name="tip" type="fixed">
    <parent link="l3"/><child link="ee_mount"/>
    <origin xyz="0 0.02 0.05" rpy="0.3 0.2 0.1"/>
  </joint>
</robot>
"""


def rpy_matrix(r, p, y):
    """URDF fixed-axis roll-pitch-yaw, i.e. Rz(y) @ Ry(p) @ Rx(r)."""
    cr, sr, cp, sp, cy, sy = (np.cos(r), np.sin(r), np.cos(p),
                              np.sin(p), np.cos(y), np.sin(y))
    return (np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
            @ np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
            @ np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]]))


def axis_matrix(axis, angle):
    """Rodrigues rotation of `angle` about the unit vector `axis`."""
    a = np.asarray(axis, dtype=float)
    a = a / np.linalg.norm(a)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(angle) * K + (1.0 - np.cos(angle)) * (K @ K)


def reference_fk(robot, base_link, tip_link, q):
    """Textbook URDF FK: prod( <origin> @ Rot(axis, q) ). Deliberately no KDL."""
    link_to_joint = {j.child: j for j in robot.joints}
    ordered, link = [], tip_link
    while link != base_link:
        j = link_to_joint[link]
        ordered.append(j)
        link = j.parent
    ordered.reverse()

    R, p, k = np.eye(3), np.zeros(3), 0
    for j in ordered:
        xyz = np.array(j.origin.xyz if j.origin and j.origin.xyz else [0, 0, 0],
                       dtype=float)
        rpy = j.origin.rpy if j.origin and j.origin.rpy else [0, 0, 0]
        p = p + R @ xyz              # <origin> places the joint...
        R = R @ rpy_matrix(*rpy)
        if j.type in ('revolute', 'continuous'):
            R = R @ axis_matrix(j.axis, q[k])   # ...and only then it turns
            k += 1
    return R, p


def kdl_fk(chain, q):
    ja = kdl.JntArray(len(q))
    for i, v in enumerate(q):
        ja[i] = v
    frame = kdl.Frame()
    kdl.ChainFkSolverPos_recursive(chain).JntToCart(ja, frame)
    R = np.array([[frame.M[r, c] for c in range(3)] for r in range(3)])
    return R, np.array([frame.p[i] for i in range(3)])


def build(urdf_xml):
    robot = URDF.from_xml_string(urdf_xml)
    chain, names, limits, _ = build_chain(robot, 'base_link', 'ee_mount')
    return robot, chain, names, limits


@pytest.fixture(scope='module')
def arm():
    return build(ARM_URDF)


@pytest.fixture(scope='module')
def skewed():
    return build(SKEWED_URDF)


def test_joint_names_and_limits_follow_the_chain(arm):
    _, chain, names, limits = arm
    assert names == [f'joint{i}' for i in range(1, 7)]
    assert chain.getNrOfJoints() == 6
    assert limits == [(-3.14, 3.14)] * 6


@pytest.mark.parametrize('fixture_name', ['arm', 'skewed'])
def test_fk_matches_independent_reference(fixture_name, request):
    """
    FK must agree with a from-scratch URDF implementation everywhere.

    This is the test that would have caught the original bug: the buggy
    chain was off by 0.22 m on average here, while agreeing with itself.
    """
    robot, chain, names, _ = request.getfixturevalue(fixture_name)
    rng = np.random.default_rng(0)
    worst_p = worst_R = 0.0
    for q in rng.uniform(-2.5, 2.5, (500, len(names))):
        R_ref, p_ref = reference_fk(robot, 'base_link', 'ee_mount', q)
        R_kdl, p_kdl = kdl_fk(chain, q)
        worst_p = max(worst_p, np.linalg.norm(p_kdl - p_ref))
        worst_R = max(worst_R, np.linalg.norm(R_kdl - R_ref))
    assert worst_p < 1e-9, f'position drifts up to {worst_p:.4f} m from URDF'
    assert worst_R < 1e-9, f'orientation drifts up to {worst_R:.2e} from URDF'


def test_pitch_joint_rotates_about_its_own_origin(arm):
    """
    The sharp tripwire: swing joint2 90 degrees and nothing else.

    joint2 sits 0.15 m up the stack, leaving 0.64 m of arm above it, so the
    tip lands at (0.64, 0, 0.15). Build the chain rotate-then-translate and
    joint2 effectively acts 0.10 m lower down, putting the tip at
    (0.74, 0, 0.05) instead - a different robot, silently.
    """
    _, chain, _, _ = arm
    q = [0.0] * 6
    q[1] = np.pi / 2
    _, p = kdl_fk(chain, q)
    np.testing.assert_allclose(p, [0.64, 0.0, 0.15], atol=1e-9)


def test_zero_pose_is_the_full_stacked_length(arm):
    """At zero every joint is co-axial, so the tip is the sum of the offsets."""
    _, chain, _, _ = arm
    _, p = kdl_fk(chain, [0.0] * 6)
    np.testing.assert_allclose(p, [0.0, 0.0, 0.79], atol=1e-9)


def test_ik_lands_on_a_pose_fk_reproduces(arm):
    """IK must solve to joint angles whose FK is the pose that was asked for."""
    _, chain, _, _ = arm
    ik = kdl.ChainIkSolverPos_LMA(chain, np.array([1., 1., 1., .01, .01, .01]))
    seed = [0.0, 0.1, 1.85, 0.0, 0.85, 0.0]      # the arm's home pose
    _, p_goal = kdl_fk(chain, [0.1, 0.2, 1.75, 0.1, 0.9, 0.1])
    ja = kdl.JntArray(6)
    for i, v in enumerate(seed):
        ja[i] = v
    out = kdl.JntArray(6)
    assert ik.CartToJnt(ja, kdl.Frame(kdl.Vector(*p_goal)), out) >= 0
    _, p_solved = kdl_fk(chain, [out[i] for i in range(6)])
    assert np.linalg.norm(p_solved - p_goal) < 1e-3


# ---- the joint5 wall, and the relaxation ladder that gets past it ----------
#
# Symptom these guard: jogging stops dead in some poses and not others, with
# nothing in the way. Cause: a translate command holds EE orientation fixed,
# EE pitch here is exactly joint2+joint3+joint5, so reaching anywhere drags
# joint5 to its stop. See ORIENTATION_RELAXATION in cartesian_teleop.py.

HOME = [0.0, 0.1, 1.85, 0.0, 0.85, 0.0]
ARM_LIMITS = [(-3.14, 3.14), (-1.57, 1.57), (-2.5, 2.5),
              (-3.14, 3.14), (-1.57, 1.57), (-3.14, 3.14)]


def test_ee_pitch_is_the_sum_of_the_three_pitch_joints(arm):
    """
    joint2, joint3 and joint5 all turn about y, so EE pitch is their sum.

    This identity is the whole reason jogging walls up: holding orientation
    fixed pins joint5 = EE_pitch - (joint2 + joint3), and reaching anywhere
    moves joint2 + joint3, so joint5 gets spent. If a future URDF breaks the
    identity (a non-planar wrist, say), the reasoning in cartesian_teleop's
    ORIENTATION_RELAXATION comment no longer describes the arm.
    """
    _, chain, _, _ = arm
    rng = np.random.default_rng(4)
    for q2, q3, q5 in rng.uniform(-1.4, 1.4, (50, 3)):
        R, _ = kdl_fk(chain, [0.0, q2, q3, 0.0, q5, 0.0])
        # Pure y-rotation: recover the angle from the matrix, unwrapped.
        assert abs(np.arctan2(R[0, 2], R[0, 0]) - np.arctan2(
            np.sin(q2 + q3 + q5), np.cos(q2 + q3 + q5))) < 1e-9


def _jog(chain, weights, axes, ticks=1500, relax=()):
    """
    Replay cartesian_teleop's tick loop offline and report EE displacement.

    Deliberately mirrors _tick rather than importing it: the node needs a
    live rclpy context, and what is under test is the kinematic outcome.
    """
    solvers = [kdl.ChainIkSolverPos_LMA(chain, np.array([1., 1., 1., w, w, w]))
               for w in (weights,) + relax]
    lo = np.array([a for a, _ in ARM_LIMITS])
    hi = np.array([b for _, b in ARM_LIMITS])
    dt, q = 1.0 / 50.0, np.array(HOME, dtype=float)

    def fk(qq):
        f = kdl.Frame()
        kdl.ChainFkSolverPos_recursive(chain).JntToCart(
            _jnt(qq), f)
        return f

    target = fk(q)
    start = np.array([fk(q).p[i] for i in range(3)])
    axis = int(np.argmax(np.abs(axes)))
    for _ in range(ticks):
        got = None
        for rung, solver in enumerate(solvers):
            for attempt in range(8):
                cand = kdl.Frame(target)
                cand.p = cand.p + kdl.Vector(
                    *[axes[i] * 0.10 * dt * 0.5 ** attempt for i in range(3)])
                out = kdl.JntArray(6)
                if solver.CartToJnt(_jnt(q), cand, out) < 0:
                    continue
                qn = np.array([out[i] for i in range(6)])
                if np.abs(np.maximum(lo - qn, 0) + np.minimum(hi - qn, 0)).max() > 2e-3:
                    continue
                qn = np.clip(qn, lo, hi)
                if np.abs(qn - q).max() > 0.04:
                    continue
                if rung and kdl.Rotation(
                        fk(qn).M.Inverse() * cand.M).GetRot().Norm() > 0.35:
                    continue
                got = (qn, cand if rung == 0 else kdl.Frame(fk(qn).M, cand.p))
                break
            if got:
                break
        if got is None:
            break
        q, target = got
    end = np.array([fk(q).p[i] for i in range(3)])
    return (end - start)[axis] * np.sign(axes[axis]), np.linalg.norm(
        np.delete(end - start, axis))


def _jnt(q):
    a = kdl.JntArray(len(q))
    for i, v in enumerate(q):
        a[i] = float(v)
    return a


def test_holding_orientation_exactly_walls_up_on_joint5(arm):
    """Exact-orientation jogging stops well short of the arm's reach."""
    _, chain, _, _ = arm
    up, _ = _jog(chain, 0.01, [0.0, 0.0, 1.0])
    assert up < 0.25, f'+z reached {up:.3f} m; the joint5 wall should stop it near 0.20'


def test_relaxation_ladder_gets_past_the_wall_without_leaving_the_line(arm):
    """
    The fix: give up wrist angle at the wall, keep tracking the commanded line.

    Measured 0.198 m -> 0.512 m on +z. The off-axis assertion is the half that
    matters most - sliding along the limit instead would buy similar reach
    while drifting hundreds of mm off the commanded direction.
    """
    _, chain, _, _ = arm
    relax = (1e-3, 1e-4, 1e-6, 1e-9)
    up, drift = _jog(chain, 0.01, [0.0, 0.0, 1.0], relax=relax)
    assert up > 0.45, f'+z only reached {up:.3f} m; the ladder is not engaging'
    assert drift < 0.005, f'EE drifted {drift * 1000:.0f} mm off the commanded line'
