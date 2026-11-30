"""
Pin the REAL arm's end: wrist_camera:=arducam_flange, its plate and camera.

The operator's CAD and measurements (config/camera_mounts/arducam_flange.yaml,
docs/fiducial-tags.md s9), and the things that must stay true whatever a
hand-eye check later corrects them to:

  - it adds the printed plate, and moves a gripper out onto its pins and
    nothing else (until 2026-11-28 it was the camera alone, a branch);
  - the lens is where the operator's CAD puts it, in the direction the
    twin's camera sits with the flexible gripper on;
  - it looks straight out along the tool axis;
  - its picture is upside down against the sim camera's: the claw is in the
    TOP half, the operator's own check;
  - wrist_optical_frame is REP-103;
  - a misspelling, or the sim bracket fitted beside it, aborts.
"""
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import build_chain
import numpy as np
import PyKDL as kdl
import pytest
from urdf_parser_py.urdf import URDF
import xacro
import yaml

SHARE = pathlib.Path(get_package_share_directory('arm_description'))
CAMERA_LINKS = {'wrist_camera_link', 'wrist_optical_frame'}


@pytest.fixture(scope='module')
def cfg():
    return yaml.safe_load(
        (SHARE / 'config' / 'camera_mounts' / 'arducam_flange.yaml')
        .read_text())['arducam_flange']


def _xml(**extra):
    return xacro.process_file(str(SHARE / 'urdf' / 'arm.urdf.xacro'),
                              mappings={'robot_model': 'mycobot_280', **extra}).toxml()


def _robot(**extra):
    return URDF.from_xml_string(_xml(**extra))


@pytest.fixture(scope='module')
def real():
    return _robot(end_effector='flexible_gripper', camera_mount='none',
                  wrist_camera='arducam_flange')


def _rel(robot, base, tip):
    """(position, rotation) of `tip` in `base`, joints at zero (fixed chain here)."""
    chain, _, _, _ = build_chain(robot, base, tip)
    out = kdl.Frame()
    kdl.ChainFkSolverPos_recursive(chain).JntToCart(kdl.JntArray(chain.getNrOfJoints()), out)
    return (np.array([out.p[i] for i in range(3)]),
            np.array([[out.M[i, j] for j in range(3)] for i in range(3)]))


def _in_link6(robot, link):
    """(position, rotation) of `link` in link6, walking the fixed joints."""
    joints = {j.child: j for j in robot.joints}
    f = kdl.Frame()
    while link != 'link6':
        j = joints[link]
        f = kdl.Frame(kdl.Rotation.RPY(*j.origin.rpy), kdl.Vector(*j.origin.xyz)) * f
        link = j.parent
    return (np.array([f.p[i] for i in range(3)]),
            np.array([[f.M[i, j] for j in range(3)] for i in range(3)]))


def _below_link6(robot):
    """Every link that hangs off link6."""
    joints = {j.child: j for j in robot.joints}
    out = set()
    for link in joints:
        up = link
        while up in joints and joints[up].parent != 'link6':
            up = joints[up].parent
        if up in joints:
            out.add(link)
    return out


@pytest.mark.parametrize('tool', [
    {'end_effector': 'flexible_gripper'},
    {'end_effector': 'adaptive_gripper'},
    {'end_effector': 'none'},
    {'end_effector': 'none', 'lidar_mount': 'rplidar_c1'},
    {'end_effector': 'none', 'magnet_mount': 'adafruit_3872'},
])
def test_it_adds_the_plate_and_moves_only_a_gripper_onto_its_pins(tool, cfg):
    """
    The plate adds its links, and moves a gripper out by tool_seat, nothing else.

    A gripper goes on the LEGO pins' collar (tool_flange); the lidar's and
    the magnet's YAMLs measure their stacks through the plate already, so
    they stay where they were. Until 2026-11-28 the camera moved nothing.
    """
    without = _robot(camera_mount='none', **tool)
    with_plate = _robot(camera_mount='none', wrist_camera='arducam_flange', **tool)
    added = {link.name for link in with_plate.links} - {link.name for link in without.links}
    assert added == CAMERA_LINKS | {'wrist_camera_mount_base', 'tool_flange'}
    gripper = tool['end_effector'] != 'none'
    for link in _below_link6(without):
        p0, R0 = _in_link6(without, link)
        p1, R1 = _in_link6(with_plate, link)
        out = cfg['tool_seat'] if gripper and link != 'ee_mount' else 0.0
        assert p1 - p0 == pytest.approx([0.0, 0.0, out], abs=1e-9), link
        assert np.allclose(R1, R0, atol=1e-9), link


def test_the_lens_is_where_the_cad_puts_it(real, cfg):
    """
    Where the operator's CAD puts it (2026-11-28), and cfg's angle.

    Until then where the operator measured it with a ruler, 38.89 mm from
    the axis and 15.6 mm out from the flange face.
    """
    p, _ = _rel(real, 'link6', 'wrist_camera_link')
    assert np.hypot(p[0], p[1]) == pytest.approx(0.03908, abs=1e-6)
    assert p[2] == pytest.approx(0.0017 + 0.02754, abs=1e-6)
    assert np.arctan2(-p[0], p[1]) % (2 * np.pi) == pytest.approx(cfg['angle'], abs=1e-6)


def test_it_sits_the_way_round_the_twins_camera_does():
    """
    Sit at the angle the twin's camera does, with the flexible gripper on.

    The operator: "camera sits as shown in the sim mount". A change to either
    is seen here. To 0.3 deg: the CAD's lens axis sits 0.18 deg round from
    its board's centre (2026-11-28).
    """
    real_p, _ = _rel(_robot(end_effector='flexible_gripper', camera_mount='none',
                            wrist_camera='arducam_flange'), 'link6', 'wrist_camera_link')
    sim_p, _ = _rel(_robot(end_effector='flexible_gripper', camera_mount='arducam_wrist'),
                    'link6', 'wrist_camera_link')
    angle = lambda p: np.arctan2(-p[0], p[1])                  # noqa: E731
    assert angle(real_p) == pytest.approx(angle(sim_p), abs=0.005)


def test_it_looks_straight_out_along_the_tool_axis(real):
    _, R = _rel(real, 'link6', 'wrist_camera_link')
    assert R[:, 0] == pytest.approx([0.0, 0.0, 1.0], abs=1e-9)


def test_its_picture_is_upside_down_against_the_sim_cameras(real):
    p, R = _rel(real, 'link6', 'wrist_camera_link')
    outward = np.array([p[0], p[1], 0.0]) / np.hypot(p[0], p[1])
    assert R[:, 2] @ outward == pytest.approx(-1.0, abs=1e-9)  # image up: toward the axis
    sim = _robot(end_effector='flexible_gripper', camera_mount='arducam_wrist')
    _, Rs = _rel(sim, 'link6', 'wrist_camera_link')
    assert Rs[:, 2] @ outward > 0.9                            # the sim's: away from it


def test_the_claw_is_in_the_top_half_of_its_picture(real):
    """
    Put the tcp in the top half of the picture, projected with its own lens.

    The operator: "the top of its picture is technically closer to the claw
    than the bottom". The arm camera's calibration, at 1600x1200.
    """
    calib = yaml.safe_load((SHARE / 'config' / 'cameras' / 'calibration'
                            / 'wrist_1600x1200.yaml').read_text())
    K = np.array(calib['camera_matrix']['data']).reshape(3, 3)
    opt_p, opt_R = _rel(real, 'link6', 'wrist_optical_frame')
    tcp, _ = _rel(real, 'link6', 'tcp')
    x, y, z = opt_R.T @ (tcp - opt_p)
    assert z > 0.05                                            # in front of the lens
    u, v = K[0, 0] * x / z + K[0, 2], K[1, 1] * y / z + K[1, 2]
    assert 0 <= u <= 1600 and 0 <= v < 600, (u, v)


def test_the_optical_frame_is_rep_103(real):
    _, link = _rel(real, 'link6', 'wrist_camera_link')
    _, opt = _rel(real, 'link6', 'wrist_optical_frame')
    assert np.allclose(opt[:, 2], link[:, 0], atol=1e-12)     # optical z = forward
    assert np.allclose(opt[:, 0], -link[:, 1], atol=1e-12)    # optical x = right
    assert np.allclose(opt[:, 1], -link[:, 2], atol=1e-12)    # optical y = down


@pytest.mark.parametrize('bad, words', [
    ({'wrist_camera': 'arducam_flang'}, 'wrist_camera_must_be_arducam_flange_or_none'),
    ({'wrist_camera': 'arducam_flange', 'camera_mount': 'arducam_wrist'},
     'wrist_camera_and_camera_mount_are_both_the_wrist_camera'),
])
def test_a_wrong_combination_aborts_with_its_reason(bad, words):
    with pytest.raises(Exception) as e:
        _xml(end_effector='flexible_gripper', **{'camera_mount': 'none', **bad})
    assert words in str(e.value)


def test_its_comments_hold_no_double_dash():
    """XML forbids it, and xacro does not say (CLAUDE.md)."""
    import re
    for name in ('urdf/camera_mounts/arducam_flange_macro.xacro', 'urdf/arm.urdf.xacro'):
        text = (SHARE / name).read_text()
        assert not [c for c in re.findall(r'<!--(.*?)-->', text, re.S) if '--' in c], name
