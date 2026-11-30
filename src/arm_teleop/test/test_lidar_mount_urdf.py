"""
Hold up the lidar setup's description: the RPLIDAR C1 on the flange (D-031).

The lidar is a box of its listed size with lidar_link in its scan plane,
over a box for the printed stack that holds it, from
config/lidar_mounts/rplidar_c1.yaml. What the rest of the stack relies
on, checked against the GENERATED URDF:

  - lidar_link is where arm_lidar's stopgap puts it, so a cloud built
    either way lands in the same place;
  - the mount is the operator's of 2026-11-02: 20.66 mm off the flange
    face, its arrow where they said it points from the wrist camera;
  - the body guard sees the lidar, so teleop cannot drive it into the table;
  - PARK's pose for this setup keeps it off the table all the way down,
    which the bare pose does not (the negative case is held too);
  - a lidar beside a gripper is refused, not drawn.
"""
import math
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
LIDAR = yaml.safe_load((SHARE / 'config' / 'lidar_mounts' / 'rplidar_c1.yaml')
                       .read_text())['rplidar_c1']
STOPGAP = yaml.safe_load((SRC / 'arm_lidar' / 'config' / 'mounts.yaml')
                         .read_text())['mounts']['c1_flange_temp']
REAL_ARM = yaml.safe_load(
    (SRC / 'arm_hardware' / 'config' / 'mycobot_teleop.yaml').read_text()
)['cartesian_teleop']['ros__parameters']
TABLE_CLEARANCE = 0.010   # as for the gripper: never closer to the table


def _expand(end_effector='none', **extra):
    return xacro.process_file(str(SHARE / 'urdf' / 'arm.urdf.xacro'),
                              mappings={'robot_model': 'mycobot_280',
                                        'end_effector': end_effector,
                                        **extra}).toxml()


@pytest.fixture(scope='module')
def lidar():
    return URDF.from_xml_string(_expand(lidar_mount='rplidar_c1'))


def _jnt(q):
    a = kdl.JntArray(len(q))
    for i, v in enumerate(q):
        a[i] = v
    return a


def _frame_in_link6(robot, child):
    """Return `child`'s kdl.Frame in link6, walking the fixed joints."""
    joints = {j.child: j for j in robot.joints}
    f = kdl.Frame()
    link = child
    while link != 'link6':
        j = joints[link]
        o = j.origin
        f = kdl.Frame(kdl.Rotation.RPY(*o.rpy), kdl.Vector(*o.xyz)) * f
        link = j.parent
    return f


def _in_link6(robot, child):
    """Return (xyz, rpy) of `child` in link6, walking the fixed joints."""
    f = _frame_in_link6(robot, child)
    return [f.p[0], f.p[1], f.p[2]], list(f.M.GetRPY())


def _xyz(v):
    return [v[0], v[1], v[2]]


# --- the description ---------------------------------------------------------

def test_the_lidar_setup_has_a_body_and_a_scan_frame_and_no_gripper(lidar):
    names = {link.name for link in lidar.links}
    assert {'lidar_body', 'lidar_link', 'tcp'} <= names
    assert not {n for n in names if n.startswith('gripper')}


def test_the_body_is_the_listed_size_the_standoff_out_from_the_flange_face(lidar):
    body = next(link for link in lidar.links if link.name == 'lidar_body')
    assert list(body.collisions[0].geometry.size) == LIDAR['body']
    (x, y, z), _ = _in_link6(lidar, 'lidar_body')
    assert (x, y) == pytest.approx((0.0, 0.0))
    assert z - LIDAR['body'][2] / 2 == pytest.approx(LIDAR['flange_offset']
                                                     + LIDAR['standoff'])


def test_it_is_drawn_from_the_cad_and_boxed_down_to_the_pins(lidar):
    """
    Drawn from the operator's CAD, and its stack boxed as well as its body.

    The C1 and its printed mount are meshes (2026-11-28;
    test_arm_end_meshes.py holds where they sit). The guard drops meshes, so
    the stack under the C1 is a box from the pins' collar to the C1's base,
    the body's box is all of the C1, its listed size, and its cable
    connector, out of its back past that, a third.
    """
    body = next(link for link in lidar.links if link.name == 'lidar_body')
    meshes = sorted(v.geometry.filename.rsplit('/', 1)[-1] for v in body.visuals)
    assert meshes == ['lidar_mount.stl', 'rplidar_c1.stl']
    whole, stack, connector = body.collisions
    assert list(connector.geometry.size) == pytest.approx(LIDAR['connector']['size'])
    assert connector.origin.xyz[0] < -LIDAR['body'][0] / 2   # behind its back
    assert list(whole.geometry.size) == LIDAR['body']
    assert list(stack.geometry.size) == pytest.approx(LIDAR['stack']['size'])
    height = LIDAR['body'][2]
    top = stack.origin.xyz[2] + LIDAR['stack']['size'][2] / 2
    bottom = stack.origin.xyz[2] - LIDAR['stack']['size'][2] / 2
    # The C1's base, and the collar, measured from the flange face.
    assert top == pytest.approx(-height / 2, abs=1e-4)
    assert bottom + height / 2 + LIDAR['standoff'] == pytest.approx(
        LIDAR['stack']['bottom'])


def test_lidar_link_is_where_the_stopgap_put_it(lidar):
    # The same lidar, described twice until the stopgap goes: they must agree.
    (x, y, z), (roll, pitch, yaw) = _in_link6(lidar, 'lidar_link')
    assert (x, y) == pytest.approx((STOPGAP['x'], STOPGAP['y']))
    assert z == pytest.approx(STOPGAP['flange_offset'] + STOPGAP['standoff']
                              + STOPGAP['scan_height'])
    assert yaw == pytest.approx(STOPGAP['yaw'], abs=1e-4)
    assert (roll, pitch) == pytest.approx((0.0, 0.0), abs=1e-9)


def test_the_mount_is_the_operators_of_2026_11_02():
    assert LIDAR['standoff'] == pytest.approx(0.02066)
    assert LIDAR['mount_yaw'] == pytest.approx(math.pi / 4, abs=1e-4)


def test_the_arrow_points_where_the_operator_said_from_the_camera():
    """
    The arrow points where the operator said, seen from the wrist camera.

    "if i am lookng in the direction the camera is looking, the front arrow
    of the lidar points to the right (90 degrees clockwise from up)", with up
    "from lidar center to camera center" (2026-11-02). To 0.3 deg: the
    CAD's lens axis sits 0.18 deg round from its board's centre, which is
    where the arrow's 45 deg was read against (2026-11-28).
    """
    robot = URDF.from_xml_string(_expand(lidar_mount='rplidar_c1',
                                         wrist_camera='arducam_flange'))
    camera = _frame_in_link6(robot, 'wrist_camera_link')
    lidar = _frame_in_link6(robot, 'lidar_link')
    look = np.array(_xyz(camera.M.UnitX()))
    up = np.array([camera.p[0] - lidar.p[0], camera.p[1] - lidar.p[1], 0.0])
    up /= np.linalg.norm(up)
    assert _xyz(lidar.M.UnitX()) == pytest.approx(list(np.cross(look, up)), abs=0.005)
    # So in the camera's picture (REP-103: +x right, +y down) the arrow points
    # left as it comes off the sensor, and right once the tile flips it.
    optical = _frame_in_link6(robot, 'wrist_optical_frame')
    in_picture = optical.M.Inverse() * lidar.M.UnitX()
    assert _xyz(in_picture) == pytest.approx([-1.0, 0.0, 0.0], abs=0.005)


def test_the_body_guard_sees_the_lidar(lidar):
    hull = LinkHull(lidar, 'base_link', 'tcp')
    assert 'lidar_body' in hull.names
    assert hull.skipped == []


def test_a_lidar_beside_a_gripper_is_refused():
    # Not a setup the station offers (the operator, 2026-10-12).
    path = str(SHARE / 'urdf' / 'arm.urdf.xacro')
    p = subprocess.run(['xacro', path, 'robot_model:=mycobot_280',
                        'end_effector:=flexible_gripper', 'lidar_mount:=rplidar_c1'],
                       capture_output=True, text=True)
    assert p.returncode != 0
    assert 'a_lidar_mount_needs_end_effector_none' in p.stderr


def test_an_unknown_lidar_mount_is_refused():
    path = str(SHARE / 'urdf' / 'arm.urdf.xacro')
    p = subprocess.run(['xacro', path, 'robot_model:=mycobot_280',
                        'lidar_mount:=lidar_on_a_stick'], capture_output=True, text=True)
    assert p.returncode != 0
    assert 'lidar_mount_must_be_rplidar_c1_or_none' in p.stderr


def test_no_lidar_by_default():
    robot = URDF.from_xml_string(_expand('flexible_gripper'))
    assert 'lidar_body' not in {link.name for link in robot.links}


# --- PARK with the lidar on -----------------------------------------------

def _lidar_lowest(robot, q):
    """Lowest lidar corner, z in base_link (the table is z 0)."""
    hull = LinkHull(robot, 'base_link', 'tcp')
    # The chain must outlive the solver (test_flexible_gripper.py has why).
    chain = build_chain(robot, 'base_link', 'tcp')[0]
    fk = kdl.ChainFkSolverPos_recursive(chain)
    mine = hull.owner == hull.names.index('lidar_body')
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
    return [[h + s * (p - h) for h, p in zip(home, park)] for s in np.linspace(0.0, 1.0, n)]


def test_the_lidar_park_keeps_the_lidar_off_the_table_all_the_way(lidar):
    lows = [_lidar_lowest(lidar, q) for q in _line(REAL_ARM['park_positions_lidar'])]
    assert min(lows) >= TABLE_CLEARANCE, \
        f'the lidar comes within {min(lows) * 1000:.1f} mm of the table'


def test_the_bare_park_would_put_the_lidar_into_the_table(lidar):
    """
    Why the lidar needs a park of its own: the bare one lays it in the table.

    The gripper's did too, 2.8 mm, with the lidar taped on the face. On the
    standoff since 2026-11-02 the gripper's leaves it 17.6 mm up at rest, so
    that case is no longer held.
    """
    assert _lidar_lowest(lidar, REAL_ARM['park_positions']) < -0.030


def test_the_lidar_park_stays_near_the_proven_shoulder_and_elbow():
    """Near the bare park's joints 1-3, which held across two power cuts."""
    # The lidar's park was those exactly until 2026-10-13, when the operator
    # set the arm's own resting pose, up to 3.5 deg off them. Near them still
    # is near what is known to rest when the power goes.
    import math
    park, proven = REAL_ARM['park_positions_lidar'], REAL_ARM['park_positions']
    for joint, (mine, theirs) in enumerate(zip(park[:3], proven[:3]), start=1):
        assert abs(math.degrees(mine - theirs)) <= 5.0, f'joint{joint}'


def test_the_lidar_park_is_inside_the_joint_limits(lidar):
    _, names, limits, _ = build_chain(lidar, 'base_link', 'tcp')
    for name, v, (lo, hi) in zip(names, REAL_ARM['park_positions_lidar'], limits):
        assert lo < v < hi, f'{name} at {v:.4f} outside [{lo:.4f}, {hi:.4f}]'
