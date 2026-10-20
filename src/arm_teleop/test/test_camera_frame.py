"""
HEAD's Move controls follow the wrist camera's picture.

Asked for on 2026-09-30: spinning the head rolled the camera image while the
Move directions stayed put, so "right" on the stick stopped being right on
the screen. The claims held up here:

- the move frame's left and up are the camera image's left and up, checked
  against an INDEPENDENT forward-kinematics solve out to the optical frame,
  not against the rotation the node computed for itself;
- they roll when joint6 spins, which the heading-only frame never does;
- the gravity lock still means true world up, and so does Stay upright,
  which since 2026-10-15 is the ground-parallel heading lock;
- under a heading lock there is no tilt, and the turn is about world
  vertical (2026-10-15);
- with no camera in the description, a pretend one fixed to the gripper
  stands in (2026-10-13): upright at HOME, so nothing changes there, and
  rolling with the gripper's spin everywhere else.
"""
import math
import pathlib
import random

from ament_index_python.packages import get_package_share_directory
from arm_teleop import control_frame as cf
from arm_teleop.cartesian_teleop import (build_chain, CartesianTeleop,
                                         fixed_rotation, MODE_HEAD)
import PyKDL as kdl
import pytest
import rclpy
from rclpy.parameter import Parameter
from sensor_msgs.msg import JointState
from urdf_parser_py.urdf import URDF
import xacro

SHARE = pathlib.Path(get_package_share_directory('arm_description'))
HOME = [0.0, 0.11, -2.02, 1.00, -0.10, -0.10]
CAMERA = 'wrist_optical_frame'


def _xml(**mappings):
    return xacro.process_file(str(SHARE / 'urdf' / 'arm.urdf.xacro'),
                              mappings=mappings).toxml()


@pytest.fixture(scope='module', params=['adaptive_gripper', 'none'])
def urdf(request):
    """
    Expand the arm with each end effector.

    The camera is rolled 180 deg from tcp with the gripper and 0 deg without
    it, so a sign slip shows up in exactly one of the two.
    """
    return _xml(end_effector=request.param, camera_mount='arducam_wrist')


def _vec(v):
    return [v[0], v[1], v[2]]


def _camera_rotation(robot, q):
    """base_link -> optical frame, solved on its own chain."""
    chain = build_chain(robot, 'base_link', CAMERA)[0]
    solver = kdl.ChainFkSolverPos_recursive(chain)
    joints = kdl.JntArray(chain.getNrOfJoints())
    for i, v in enumerate(q):
        joints[i] = v
    frame = kdl.Frame()
    solver.JntToCart(joints, frame)
    return frame.M


@pytest.fixture
def node(urdf):
    rclpy.init()
    made = CartesianTeleop(parameter_overrides=[
        Parameter('robot_description', Parameter.Type.STRING, urdf),
        Parameter('tip_link', Parameter.Type.STRING, 'tcp'),
    ])
    msg = JointState()
    msg.name = list(made.joint_names)
    msg.position = list(HOME)
    made._on_joint_states(msg)
    made._set_mode(MODE_HEAD)
    yield made
    made.destroy_node()
    rclpy.shutdown()


# --- the pure function ----------------------------------------------------

def test_the_optical_convention_maps_to_forward_left_up():
    """REP-103 optical: +z looks, +x is image right, +y is image down."""
    basis = cf.camera_basis(kdl.Frame(), kdl.Rotation())
    assert _vec(basis.UnitX()) == pytest.approx([0, 0, 1])     # forward
    assert _vec(basis.UnitY()) == pytest.approx([-1, 0, 0])    # left
    assert _vec(basis.UnitZ()) == pytest.approx([0, -1, 0])    # up = -down


def test_the_camera_frame_is_right_handed():
    rng = random.Random(3)
    for _ in range(50):
        tip = kdl.Frame(kdl.Rotation.RPY(*(rng.uniform(-3, 3) for _ in range(3))))
        cam = kdl.Rotation.RPY(*(rng.uniform(-3, 3) for _ in range(3)))
        b = cf.camera_basis(tip, cam)
        assert kdl.dot(b.UnitX() * b.UnitY(), b.UnitZ()) == pytest.approx(1.0)


def test_spinning_the_head_rolls_the_camera_frame_but_not_the_heading_frame():
    spun = kdl.Frame(kdl.Rotation.RotZ(math.pi / 2))
    before = cf.camera_basis(kdl.Frame(), kdl.Rotation())
    after = cf.camera_basis(spun, kdl.Rotation())
    assert kdl.dot(before.UnitY(), after.UnitY()) == pytest.approx(0.0, abs=1e-9)
    heading_before = cf.control_basis(kdl.Frame(), 0.0, False)
    heading_after = cf.control_basis(spun, 0.0, False)
    assert _vec(heading_before.UnitY()) == pytest.approx(_vec(heading_after.UnitY()))


# --- where the camera is --------------------------------------------------

def test_the_camera_is_found_rigidly_on_the_tip(urdf):
    rotation, why = fixed_rotation(URDF.from_xml_string(urdf), 'base_link',
                                   'tcp', CAMERA)
    assert rotation is not None, why


def test_no_camera_link_says_so():
    robot = URDF.from_xml_string(_xml(end_effector='none', camera_mount='none'))
    rotation, why = fixed_rotation(robot, 'base_link', 'tcp', CAMERA)
    assert rotation is None and CAMERA in why


def test_a_link_a_joint_moves_separately_is_refused(urdf):
    rotation, why = fixed_rotation(URDF.from_xml_string(urdf), 'base_link',
                                   'tcp', 'link3')
    assert rotation is None and 'rigidly' in why


# --- the node -------------------------------------------------------------

def _check_against_the_camera(node, robot):
    node._update_control_frame()
    cam = _camera_rotation(robot, node.q_cmd)
    # left in the picture is -x, up in the picture is -y, forward is +z.
    assert _vec(node.move_basis.UnitY()) == pytest.approx(_vec(-cam.UnitX()), abs=1e-6)
    assert _vec(node.move_basis.UnitZ()) == pytest.approx(_vec(-cam.UnitY()), abs=1e-6)
    assert _vec(node.move_basis.UnitX()) == pytest.approx(_vec(cam.UnitZ()), abs=1e-6)


def test_move_directions_are_the_cameras_at_home(node, urdf):
    _check_against_the_camera(node, URDF.from_xml_string(urdf))


def test_move_directions_follow_the_camera_when_the_head_spins(node, urdf):
    robot = URDF.from_xml_string(urdf)
    node._update_control_frame()
    left_before = node.move_basis.UnitY()
    node.q_cmd = node.q_cmd[:5] + [node.q_cmd[5] + math.pi / 2]
    _check_against_the_camera(node, robot)
    assert kdl.dot(left_before, node.move_basis.UnitY()) == pytest.approx(0.0, abs=1e-6)


def test_a_push_left_moves_the_target_left_in_the_picture(node, urdf):
    node._update_control_frame()
    cam = _camera_rotation(URDF.from_xml_string(urdf), node.q_cmd)
    axes = [0.0] * 9
    axes[1] = 1.0                       # linear_y: left
    moved = node._candidate_target_head(axes).p - node.target.p
    assert kdl.dot(moved, -cam.UnitX()) > 0.99 * moved.Norm() > 0


def test_the_gravity_lock_still_means_world_up(node):
    node._set_gravity_lock(True)
    node._update_control_frame()
    assert _vec(node.move_basis.UnitZ()) == pytest.approx([0, 0, 1])


def test_the_triad_shows_the_move_frame(node):
    sent = []
    node.tf_broadcaster.sendTransform = sent.append
    node._update_control_frame()
    q = sent[-1].transform.rotation
    assert list(node.move_basis.GetQuaternion()) == pytest.approx([q.x, q.y, q.z, q.w])


# --- no camera: a pretend one on the gripper (user request, 2026-10-13) ---

def test_the_pretend_camera_looks_along_the_heading_with_minus_y_up():
    rng = random.Random(7)
    for _ in range(50):
        tip = kdl.Frame(kdl.Rotation.RPY(*(rng.uniform(-3, 3) for _ in range(3))))
        basis = cf.camera_basis(tip, cf.gripper_camera())
        assert _vec(basis.UnitX()) == pytest.approx(_vec(tip.M.UnitZ()), abs=1e-9)
        assert _vec(basis.UnitZ()) == pytest.approx(_vec(-tip.M.UnitY()), abs=1e-9)


@pytest.fixture(params=['flexible_gripper', 'adaptive_gripper', 'none'])
def no_camera(request):
    rclpy.init()
    xml = _xml(end_effector=request.param, camera_mount='none')
    made = CartesianTeleop(parameter_overrides=[
        Parameter('robot_description', Parameter.Type.STRING, xml),
        Parameter('tip_link', Parameter.Type.STRING, 'tcp'),
        Parameter('home_positions', Parameter.Type.DOUBLE_ARRAY, HOME),
    ])
    msg = JointState()
    msg.name = list(made.joint_names)
    msg.position = list(HOME)
    made._on_joint_states(msg)
    made._set_mode(MODE_HEAD)
    yield made
    made.destroy_node()
    rclpy.shutdown()


def test_with_no_camera_the_gripper_stands_in(no_camera):
    assert no_camera.camera_is_pretend
    assert 'gripper' in no_camera._control_frame_label().split()


def _link_rotation(robot, link, q):
    """base_link -> `link`, solved on its own chain."""
    chain = build_chain(robot, 'base_link', link)[0]
    solver = kdl.ChainFkSolverPos_recursive(chain)
    joints = kdl.JntArray(chain.getNrOfJoints())
    for i, v in enumerate(q[:chain.getNrOfJoints()]):
        joints[i] = v
    frame = kdl.Frame()
    solver.JntToCart(joints, frame)
    return frame.M


@pytest.mark.parametrize('spin', [0.0, 0.7, -2.1])
def test_up_is_square_to_the_flexible_grippers_top(spin):
    """
    Point up out of the face away from the housing's boss, at any spin.

    Square to the top of the gripper (user, 2026-10-13), which was then the
    boss face. On 2026-10-20 the gripper turned out to be fitted half a turn
    from how it was drawn, and the operator chose for the stick to move the
    real arm as it did: the opposite face of the housing as now drawn.

    Checked against the URDF itself: which side the boss is on comes from
    gripper_base's collision boxes, and the face's direction from a separate
    FK solve out to gripper_base, never from the node's own tcp.
    """
    xml = _xml(end_effector='flexible_gripper', camera_mount='none')
    robot = URDF.from_xml_string(xml)
    boss = min(robot.link_map['gripper_base'].collisions,
               key=lambda c: c.geometry.size[0] * c.geometry.size[1] * c.geometry.size[2])
    side = 1.0 if boss.origin.xyz[1] > 0 else -1.0
    rclpy.init()
    made = CartesianTeleop(parameter_overrides=[
        Parameter('robot_description', Parameter.Type.STRING, xml),
        Parameter('tip_link', Parameter.Type.STRING, 'tcp')])
    try:
        msg = JointState()
        msg.name = list(made.joint_names)
        msg.position = HOME[:5] + [HOME[5] + spin]
        made._on_joint_states(msg)
        made._set_mode(MODE_HEAD)
        made._update_control_frame()
        top = _link_rotation(robot, 'gripper_base', made.q_cmd).UnitY() * -side
        assert _vec(made.move_basis.UnitZ()) == pytest.approx(_vec(top), abs=1e-9)
    finally:
        made.destroy_node()
        rclpy.shutdown()


def test_with_no_camera_the_controls_roll_with_the_gripper(no_camera):
    """
    Roll left and up with the gripper's spin: the asked-for change.

    Forward stays the heading.
    """
    no_camera._update_control_frame()
    left_before = no_camera.move_basis.UnitY()
    heading_left_before = no_camera.basis.UnitY()
    no_camera.q_cmd = no_camera.q_cmd[:5] + [no_camera.q_cmd[5] + math.pi / 2]
    no_camera._update_control_frame()
    assert kdl.dot(left_before, no_camera.move_basis.UnitY()) == pytest.approx(0.0, abs=1e-6)
    assert _vec(no_camera.move_basis.UnitX()) == pytest.approx(
        _vec(cf.heading(no_camera._fk(no_camera.q_cmd))), abs=1e-9)
    # The heading frame itself still does not roll: heading locks use it.
    assert _parallel(no_camera.basis.UnitY(), heading_left_before) == pytest.approx(1.0, abs=1e-6)


def test_with_no_camera_a_push_left_goes_the_triads_left(no_camera):
    no_camera.q_cmd = no_camera.q_cmd[:5] + [no_camera.q_cmd[5] + 0.8]
    no_camera._reseed_target()
    rotation, _ = _triad(no_camera)
    triad = kdl.Rotation.Quaternion(*rotation)
    axes = [0.0] * 9
    axes[1] = 1.0                       # linear_y: left
    moved = no_camera._candidate_target_head(axes).p - no_camera.target.p
    assert kdl.dot(moved, triad.UnitY()) > 0.99 * moved.Norm() > 0


# --- the triad shows each mode's own directions ---------------------------
#
# The station's arm view shows the triad as "which way the controls go", so
# in each mode it must be that mode's directions (user request, 2026-09-30).

def _triad(node):
    sent, markers = [], []
    node.tf_broadcaster.sendTransform = sent.append
    node.frame_marker_pub.publish = markers.append
    node.frame_label = None            # force the markers out this tick
    node._update_control_frame()
    q = sent[-1].transform.rotation
    return [q.x, q.y, q.z, q.w], markers[-1].markers


def test_in_cartesian_the_triad_is_the_world_directions(node):
    from arm_teleop.cartesian_teleop import MODE_CARTESIAN
    node._set_mode(MODE_CARTESIAN)
    rotation, markers = _triad(node)
    assert rotation == pytest.approx([0, 0, 0, 1])      # base_link's own axes
    assert [m.type for m in markers[:3]] == [markers[0].ARROW] * 3


def test_in_cartesian_the_arrows_are_where_the_controls_go(node):
    """Left on the stick is +y in CARTESIAN - so is the triad's left arrow."""
    from arm_teleop.cartesian_teleop import MODE_CARTESIAN
    node._set_mode(MODE_CARTESIAN)
    rotation, _ = _triad(node)
    triad = kdl.Rotation.Quaternion(*rotation)
    axes = [0.0] * 9
    axes[1] = 1.0
    moved = node._candidate_target(axes).p - node.target.p
    assert kdl.dot(moved, triad.UnitY()) > 0.99 * moved.Norm() > 0


def test_in_head_the_triad_is_the_camera_directions(node):
    rotation, markers = _triad(node)
    assert rotation == pytest.approx(list(node.move_basis.GetQuaternion()))
    assert any(m.type == m.ARROW for m in markers)


@pytest.mark.parametrize('mode', ['JOINT_EDIT', 'HOME'])
def test_with_no_move_controls_the_triad_is_cleared(node, mode):
    node._set_mode(mode)
    _, markers = _triad(node)
    assert [m.action for m in markers] == [markers[0].DELETEALL]


def test_the_triad_comes_back_after_one_joint(node):
    from arm_teleop.cartesian_teleop import MODE_JOINT_EDIT
    sent = []
    node.frame_marker_pub.publish = sent.append
    node._set_mode(MODE_JOINT_EDIT)
    node._update_control_frame()
    node._set_mode(MODE_HEAD)
    node._update_control_frame()        # no forced relabel: a real mode change
    assert sent[-2].markers[0].action == sent[-2].markers[0].DELETEALL
    assert any(m.type == m.ARROW for m in sent[-1].markers)


# --- tilt and turn follow the camera, except under a heading lock ---------

def _turn_axis(node, axis_index, value=0.5):
    from arm_teleop.cartesian_teleop import NUM_AXES
    axes = [0.0] * NUM_AXES
    axes[axis_index] = value
    delta = node._candidate_target_head(axes).M * node.target.M.Inverse()
    angle, axis = delta.GetRotAngle()
    assert angle > 0
    return axis


def _parallel(a, b):
    return abs(kdl.dot(a, b)) / (a.Norm() * b.Norm())


@pytest.mark.parametrize('spin', [0.0, math.pi / 2])
def test_tilt_and_turn_are_about_the_camera_frame(node, spin):
    from arm_teleop.cartesian_teleop import AXIS_HEAD_TILT, AXIS_HEAD_YAW
    node.q_cmd = node.q_cmd[:5] + [node.q_cmd[5] + spin]
    node._reseed_target()
    node._update_control_frame()
    assert _parallel(_turn_axis(node, AXIS_HEAD_TILT),
                     node.move_basis.UnitY()) == pytest.approx(1.0, abs=1e-6)
    assert _parallel(_turn_axis(node, AXIS_HEAD_YAW),
                     node.move_basis.UnitZ()) == pytest.approx(1.0, abs=1e-6)


def _point_down(node):
    """Put the head on the ground-facing lock, as taking it would."""
    from arm_teleop.cartesian_teleop import HEADING_LOCK_DOWN
    node.q_cmd = cf.aim_joints_for_lock(
        lambda q: cf.elevation(cf.heading(node._fk(q))), node.q_cmd,
        node.limits, cf.LOCK_DOWN, node.lock_aim_ladder)
    node._reseed_target()
    node.heading_lock = HEADING_LOCK_DOWN
    node.lock_goal = None


def test_under_a_heading_lock_turn_is_about_world_vertical(node, monkeypatch):
    """
    Under a lock the turn is about world vertical (2026-10-15).

    It was about the heading frame's up, which for a head facing the ground
    is HORIZONTAL - so under Point down the turn tipped the head off the lock
    and the lock slewed it back every tick. Tested there, where the two
    differ. The lock's own slew is stubbed out to see the turn.
    """
    from arm_teleop.cartesian_teleop import AXIS_HEAD_YAW
    _point_down(node)
    monkeypatch.setattr(cf, 'slew_toward_lock', lambda rot, *a: rot)
    node._update_control_frame()
    assert abs(node.basis.UnitZ()[2]) < 0.2, \
        'the heading frame up should be near horizontal here, or this proves nothing'
    axis = _turn_axis(node, AXIS_HEAD_YAW)
    assert _parallel(axis, kdl.Vector(0, 0, 1)) == pytest.approx(1.0, abs=1e-6)


def test_under_a_heading_lock_tilt_does_nothing(node, monkeypatch):
    from arm_teleop.cartesian_teleop import AXIS_HEAD_TILT, NUM_AXES
    _point_down(node)
    monkeypatch.setattr(cf, 'slew_toward_lock', lambda rot, *a: rot)
    node._update_control_frame()
    axes = [0.0] * NUM_AXES
    axes[AXIS_HEAD_TILT] = 1.0
    delta = node._candidate_target_head(axes).M * node.target.M.Inverse()
    assert delta.GetRotAngle()[0] == pytest.approx(0.0, abs=1e-12)


def test_stay_upright_moves_by_gravity_with_the_gripper_spun(node):
    """
    Stay upright (the ground-parallel lock) levels the moves (2026-10-15).

    Up is world up even with the gripper spun, where the camera's picture
    has rolled; the triad, which draws move_basis, shows the same.
    """
    from arm_teleop.cartesian_teleop import HEADING_LOCK_HORIZONTAL
    node.q_cmd = node.q_cmd[:5] + [node.q_cmd[5] + math.pi / 2]
    node._reseed_target()
    node._update_control_frame()
    assert _vec(node.move_basis.UnitZ()) != pytest.approx([0, 0, 1], abs=0.1), \
        'the spun camera frame should differ here, or this test proves nothing'
    node.heading_lock = HEADING_LOCK_HORIZONTAL
    node.lock_goal = None
    node._update_control_frame()
    assert _vec(node.move_basis.UnitZ()) == pytest.approx([0, 0, 1])
