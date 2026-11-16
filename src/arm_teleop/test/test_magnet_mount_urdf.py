"""
Hold up the magnet setup's description: the electromagnet on the flange (D-037).

The magnet is a box of its listed size from config/magnet_mounts/
adafruit_3872.yaml, with its own tcp at the middle of its face. What the rest
of the stack relies on, checked against the GENERATED URDF:

  - the tcp is at the magnet's face, so Cartesian jogging moves and turns
    about what it holds, and it is turned on link6 as every other tool's is;
  - the body guard sees the magnet, so teleop cannot drive it into the table;
  - PARK's pose for this setup keeps it 10 mm off the table all the way
    down, and the reason given for borrowing the lidar's pose - the magnet's
    box lies inside the lidar's - is held too, so a bracket that makes the
    magnet longer fails here before PARK can press it into the table;
  - a magnet beside a gripper or a lidar is refused, not drawn.
"""
import pathlib
import subprocess

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import build_chain, LinkHull
import numpy as np
import PyKDL as kdl
import pytest
from urdf_parser_py.urdf import URDF
import xacro
import yaml

SHARE = pathlib.Path(get_package_share_directory('arm_description'))
SRC = pathlib.Path(__file__).resolve().parents[2]
MAGNET = yaml.safe_load((SHARE / 'config' / 'magnet_mounts' / 'adafruit_3872.yaml')
                        .read_text())['adafruit_3872']
LIDAR = yaml.safe_load((SHARE / 'config' / 'lidar_mounts' / 'rplidar_c1.yaml')
                       .read_text())['rplidar_c1']
REAL_ARM = yaml.safe_load(
    (SRC / 'arm_hardware' / 'config' / 'mycobot_teleop.yaml').read_text()
)['cartesian_teleop']['ros__parameters']
TABLE_CLEARANCE = 0.010   # as for the gripper and the lidar
XACRO = str(SHARE / 'urdf' / 'arm.urdf.xacro')


def _expand(end_effector='none', **extra):
    return xacro.process_file(XACRO, mappings={'robot_model': 'mycobot_280',
                                               'end_effector': end_effector,
                                               **extra}).toxml()


@pytest.fixture(scope='module')
def magnet():
    return URDF.from_xml_string(_expand(magnet_mount='adafruit_3872',
                                        camera_mount='none'))


def _jnt(q):
    a = kdl.JntArray(len(q))
    for i, v in enumerate(q):
        a[i] = v
    return a


def _in_link6(robot, child):
    """Return (xyz, rpy) of `child` in link6, walking the fixed joints."""
    joints = {j.child: j for j in robot.joints}
    f = kdl.Frame()
    link = child
    while link != 'link6':
        j = joints[link]
        o = j.origin
        f = kdl.Frame(kdl.Rotation.RPY(*o.rpy), kdl.Vector(*o.xyz)) * f
        link = j.parent
    return [f.p[0], f.p[1], f.p[2]], list(f.M.GetRPY())


def _xacro_refuses(*args):
    p = subprocess.run(['xacro', XACRO, 'robot_model:=mycobot_280', *args],
                       capture_output=True, text=True)
    return p.returncode != 0, p.stderr


# --- the description ---------------------------------------------------------

def test_the_magnet_setup_has_a_body_and_a_tcp_and_no_gripper(magnet):
    names = {link.name for link in magnet.links}
    assert {'magnet_body', 'tcp'} <= names
    assert not {n for n in names if n.startswith('gripper')}
    assert 'lidar_body' not in names


def test_the_body_is_the_listed_size_with_its_back_on_the_flange(magnet):
    body = next(link for link in magnet.links if link.name == 'magnet_body')
    assert list(body.collision.geometry.size) == pytest.approx(MAGNET['body'])
    xyz, rpy = _in_link6(magnet, 'magnet_body')
    back = MAGNET['flange_offset'] + MAGNET['mount_thickness']
    assert xyz == pytest.approx([0.0, 0.0, back + MAGNET['body'][2] / 2])
    assert rpy == pytest.approx([0.0, 0.0, 0.0])


def test_the_tcp_is_the_middle_of_the_face_turned_as_a_grippers(magnet):
    xyz, rpy = _in_link6(magnet, 'tcp')
    face = MAGNET['flange_offset'] + MAGNET['mount_thickness'] + MAGNET['body'][2]
    assert xyz == pytest.approx([0.0, 0.0, face])
    assert rpy == pytest.approx([0.0, 0.0, np.pi / 4])


TOOLS = {'flexible_gripper': {'end_effector': 'flexible_gripper'},
         'adaptive_gripper': {'end_effector': 'adaptive_gripper'},
         'lidar': {'lidar_mount': 'rplidar_c1'},
         'magnet': {'magnet_mount': 'adafruit_3872'},
         'none': {}}


@pytest.mark.parametrize('camera_mount', ['none', 'arducam_wrist'])
@pytest.mark.parametrize('tool', sorted(TOOLS))
def test_every_tool_turns_its_tcp_the_same(tool, camera_mount):
    """
    Every TOOL's tcp has the flexible gripper's turn on link6.

    HEAD's stick and the ARM VIEW's green and blue arrows go along the tcp's
    sides, so a tool turned differently moves the arm another way for the
    same push. Until 2026-11-16 the lidar's, the magnet's and the bare
    flange's sat 45 deg round from the grippers'. With the twin's bracket
    (arducam_wrist) as well, which turns what sits on it.
    """
    def turn(**mapping):
        robot = URDF.from_xml_string(_expand(camera_mount=camera_mount, **mapping))
        joints = {j.child: j for j in robot.joints}
        m = kdl.Rotation()
        link = 'tcp'
        while link != 'link6':
            j = joints[link]
            m = kdl.Rotation.RPY(*j.origin.rpy) * m
            link = j.parent
        return np.array([[m[i, k] for k in range(3)] for i in range(3)])

    gripper = turn(end_effector='flexible_gripper')
    # The case has to be one where 0 deg would fail: the gripper's turn is
    # not link6's own.
    assert not np.allclose(gripper, np.eye(3), atol=1e-6)
    assert np.allclose(turn(**TOOLS[tool]), gripper, atol=1e-6)


def test_the_body_guard_sees_the_magnet(magnet):
    hull = LinkHull(magnet, 'base_link', 'tcp')
    assert 'magnet_body' in hull.names
    assert hull.skipped == []


def test_a_magnet_beside_a_gripper_is_refused():
    refused, err = _xacro_refuses('end_effector:=flexible_gripper',
                                  'magnet_mount:=adafruit_3872')
    assert refused and 'a_magnet_mount_needs_end_effector_none' in err


def test_a_magnet_beside_a_lidar_is_refused():
    refused, err = _xacro_refuses('end_effector:=none', 'lidar_mount:=rplidar_c1',
                                  'magnet_mount:=adafruit_3872')
    assert refused and 'a_magnet_mount_and_a_lidar_mount_cannot_share_the_flange' in err


def test_an_unknown_magnet_mount_is_refused():
    refused, err = _xacro_refuses('end_effector:=none', 'magnet_mount:=a_bigger_one')
    assert refused and 'magnet_mount_must_be_adafruit_3872_or_none' in err


@pytest.mark.parametrize('setup', [{'end_effector': 'none'},
                                   {'end_effector': 'flexible_gripper'},
                                   {'end_effector': 'none',
                                    'lidar_mount': 'rplidar_c1'}])
def test_no_magnet_by_default_and_one_tcp_in_every_setup(setup):
    robot = URDF.from_xml_string(_expand(**setup))
    names = [link.name for link in robot.links]
    assert 'magnet_body' not in names
    assert names.count('tcp') == 1


# --- PARK with the magnet on -------------------------------------------------

def _lowest(robot, link, q):
    """Lowest corner of `link`'s box, z in base_link (the table is z 0)."""
    hull = LinkHull(robot, 'base_link', 'tcp')
    # The chain must outlive the solver (test_flexible_gripper.py has why).
    chain = build_chain(robot, 'base_link', 'tcp')[0]
    fk = kdl.ChainFkSolverPos_recursive(chain)
    mine = hull.owner == hull.names.index(link)
    f = kdl.Frame()
    lowest = np.inf
    for k, seg in enumerate(hull._fk_segments):
        rows = mine & (hull._corner_fk == k)
        if not rows.any():
            continue
        assert fk.JntToCart(_jnt(q), f, seg) >= 0
        rot = np.array([[f.M[i, j] for j in range(3)] for i in range(3)])
        pts = hull.corners[rows] @ rot.T + np.array([f.p[0], f.p[1], f.p[2]])
        lowest = min(lowest, pts[:, 2].min())
    return lowest


def _line(park, n=121):
    home = REAL_ARM['home_positions']
    return [[h + s * (p - h) for h, p in zip(home, park)]
            for s in np.linspace(0.0, 1.0, n)]


def test_the_magnet_park_keeps_the_magnet_off_the_table_all_the_way(magnet):
    lows = [_lowest(magnet, 'magnet_body', q)
            for q in _line(REAL_ARM['park_positions_magnet'])]
    assert min(lows) >= TABLE_CLEARANCE, \
        f'the magnet comes within {min(lows) * 1000:.1f} mm of the table'


def test_the_bare_park_would_put_the_magnet_into_the_table(magnet):
    """Why the magnet needs a park of its own: the bare one lays the wrist down."""
    assert _lowest(magnet, 'magnet_body', REAL_ARM['park_positions']) < 0.0


def test_the_magnets_box_lies_inside_the_lidars_column():
    """
    Part of the reason mycobot_teleop.yaml gives for borrowing the lidar's park.

    Inside the lidar's footprint however either box is turned (its corners
    inside the circle the lidar's sides touch), and no further out than the
    lidar's lid. Since the lidar's standoff (2026-11-02) the magnet sits
    under it, not inside its box, and its own clearance test above is what
    holds the park.
    """
    magnet_corner = float(np.hypot(*(b / 2 for b in MAGNET['body'][:2])))
    assert magnet_corner <= min(LIDAR['body'][:2]) / 2
    magnet_top = MAGNET['flange_offset'] + MAGNET['mount_thickness'] + MAGNET['body'][2]
    lidar_top = LIDAR['flange_offset'] + LIDAR['standoff'] + LIDAR['body'][2]
    assert magnet_top <= lidar_top, 'a bracket this long needs its own PARK pose'


def test_the_magnet_park_is_inside_the_joint_limits(magnet):
    _, names, limits, _ = build_chain(magnet, 'base_link', 'tcp')
    for name, v, (lo, hi) in zip(names, REAL_ARM['park_positions_magnet'], limits):
        assert lo < v < hi, f'{name} at {v:.4f} outside [{lo:.4f}, {hi:.4f}]'
