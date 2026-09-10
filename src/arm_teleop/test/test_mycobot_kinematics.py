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
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import build_chain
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

LIM_165 = 2.87979      # J1-J5, vendor spec
LIM_179 = 3.12414      # J6
# ee_mount at the all-zero pose, from walking the kinematics.yaml chain by hand.
ZERO_POSE_TOOL = np.array([0.1206, -0.0646, 0.4111])


@pytest.fixture(scope='module')
def description():
    share = pathlib.Path(get_package_share_directory('arm_description'))
    doc = xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                             mappings={'robot_model': 'mycobot_280'})
    robot = URDF.from_xml_string(doc.toxml())
    chain, names, limits, _ = build_chain(robot, 'base_link', 'ee_mount')
    return robot, chain, names, limits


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
    assert len(robot.links) == 8, [link.name for link in robot.links]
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


def test_joint_limits_are_the_vendor_spec(description):
    """
    +/-165 deg for J1-J5 and +/-179 for J6.

    Upstream's joint_limits.yaml claims +/-179.9 for all six, which is wrong
    and would let teleop drive the servos into their stops.
    """
    _, _, names, limits = description
    assert names == [f'joint{i}' for i in range(1, 7)]
    for name, (lo, hi) in zip(names[:5], limits[:5]):
        assert (lo, hi) == pytest.approx((-LIM_165, LIM_165), abs=1e-5), name
    assert limits[5] == pytest.approx((-LIM_179, LIM_179), abs=1e-5)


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
