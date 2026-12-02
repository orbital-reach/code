"""
Pin the flexible gripper's description to Elephant's CAD.

The meshes come from Elephant Robotics' own STEP file (see
arm_description/meshes/flexible_gripper/SOURCE.md) and the collision boxes and
joint origins from config/end_effectors/flexible_gripper.yaml. These check
the two agree, against the GENERATED URDF:

  - every box contains its mesh, so the enclosure guard is never looser than
    the real shape;
  - fully open, the jaws are where the STEP draws them;
  - fully closed, the gripping faces meet on the centreline, as in Elephant's
    photos;
  - the team's half digger, which can be fitted in the fins' place
    (`fingers` in the YAML), closes the same way, and its boxes hold it too;

and the three things the rest of the stack relies on: the hardware interface
has exactly one command DOF, the guard can see the jaws wherever they are,
and the shipped home pose survives the gripper.
"""
import math
import pathlib
import struct
import xml.etree.ElementTree as ET

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import (build_chain, joint_origin_and_axis,
                                         LinkHull, surface_name, SWEEP_SAG)
import numpy as np
import PyKDL as kdl
import pytest
from urdf_parser_py.urdf import URDF
import xacro
import yaml

SHARE = pathlib.Path(get_package_share_directory('arm_description'))
GRIPPER_LINKS = ('gripper_base', 'gripper_finger_left', 'gripper_finger_right')
JAWS = (('gripper_joint', 'gripper_finger_left', 'finger_left.stl'),
        ('gripper_mirror_joint', 'gripper_finger_right', 'finger_right.stl'))
# Each set of fingers the gripper can wear: its meshes, (+x jaw, -x jaw), and
# the YAML keys of its collision boxes (scripts/half_digger_from_solidworks.py).
FINGERS = {'fin': (('finger_left.stl', 'finger_right.stl'), 'box'),
           'half_digger': (('half_digger_left.stl', 'half_digger_right.stl'), 'digger_box')}

# In Elephant's STEP, open: fingertips at x = +76.1 / -76.8 mm, 111 mm out from
# the mounting face. Measured off the file, independently of the script.
CAD_OPEN_TIP_X = (0.0761, -0.0768)
CAD_OPEN_TIP_Z = 0.1109

# Mirrors arm_description/config/enclosure.yaml, as test_mycobot_kinematics does.
BODY_MIN = np.array([-0.28, -0.28, 0.02])
BODY_MAX = np.array([0.28, 0.28, 0.43])
EE_MIN = np.array([-0.25, -0.25, 0.05])
EE_MAX = np.array([0.25, 0.25, 0.40])


def _expand(end_effector, **extra):
    return xacro.process_file(str(SHARE / 'urdf' / 'arm.urdf.xacro'),
                              mappings={'robot_model': 'mycobot_280',
                                        'end_effector': end_effector, **extra}).toxml()


def _stl(name):
    """Return a binary STL's triangles, (n, 3, 3) metres."""
    data = (SHARE / 'meshes' / 'flexible_gripper' / name).read_bytes()
    count = struct.unpack('<I', data[80:84])[0]
    rec = np.frombuffer(data[84:84 + 50 * count],
                        dtype=np.dtype([('n', '<f4', 3), ('v', '<f4', 9), ('a', '<u2')]))
    return rec['v'].reshape(-1, 3, 3).astype(float)


@pytest.fixture(scope='module')
def cfg():
    return yaml.safe_load(
        (SHARE / 'config' / 'end_effectors' / 'flexible_gripper.yaml').read_text()
    )['flexible_gripper']


@pytest.fixture(scope='module')
def gripper():
    xml = _expand('flexible_gripper')
    return URDF.from_xml_string(xml), xml


@pytest.fixture(scope='module')
def bare():
    return URDF.from_xml_string(_expand('none'))


def _jnt(q):
    a = kdl.JntArray(len(q))
    for i, v in enumerate(q):
        a[i] = v
    return a


def _fk(chain, q):
    f = kdl.Frame()
    kdl.ChainFkSolverPos_recursive(chain).JntToCart(_jnt(q), f)
    return f


def _joint(robot, name):
    return next(j for j in robot.joints if j.name == name)


def _link(robot, name):
    return next(link for link in robot.links if link.name == name)


def _in_parent(joint, angle, points):
    """Points given in a jaw's frame, placed in gripper_base at a joint angle."""
    origin, _ = joint_origin_and_axis(joint)
    pose = origin * kdl.Frame(kdl.Rotation.Rot(kdl.Vector(*joint.axis), angle))
    out = []
    for p in points.reshape(-1, 3):
        q = pose * kdl.Vector(*p)
        out.append([q[0], q[1], q[2]])
    return np.array(out)


def _box_corners(collision):
    centre = np.array(collision.origin.xyz)
    half = np.array(collision.geometry.size) / 2.0
    return np.array([centre + half * np.array([sx, sy, sz])
                     for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])


def _jaw_corners(robot, joint_name, angle):
    """Corners of a jaw's collision box, in gripper_base's frame, at `angle`."""
    joint = _joint(robot, joint_name)
    (box,) = _link(robot, joint.child).collisions
    return _in_parent(joint, angle, _box_corners(box))


# ---- the model is Elephant's CAD ------------------------------------------

def test_every_gripper_link_has_mass_and_guardable_collision(gripper, cfg):
    """Massless links vanish from the SDF; mesh collisions are skipped by the guard."""
    robot, _ = gripper
    total = 0.0
    for name in GRIPPER_LINKS:
        link = _link(robot, name)
        assert link.inertial is not None and link.inertial.mass > 0.0, name
        assert link.collisions, f'{name} has no collision geometry'
        for c in link.collisions:
            assert hasattr(c.geometry, 'size'), f'{name}: collision must be a box'
        total += link.inertial.mass
    assert total + _link(robot, 'tcp').inertial.mass == pytest.approx(cfg['mass'], abs=1e-6)


def _fitted(cfg):
    """Return the (link, mesh) pairs of the gripper as the YAML has it fitted."""
    left, right = FINGERS[cfg['fingers']][0]
    return (('gripper_base', 'gripper_base.stl'),
            ('gripper_finger_left', left), ('gripper_finger_right', right))


def test_the_visuals_are_the_cad_meshes(gripper, cfg):
    robot, _ = gripper
    for link_name, mesh in _fitted(cfg):
        filenames = [v.geometry.filename for v in _link(robot, link_name).visuals
                     if hasattr(v.geometry, 'filename')]
        assert filenames == [f'package://arm_description/meshes/flexible_gripper/{mesh}']
        tris = _stl(mesh)
        assert len(tris) > 100, f'{mesh} is nearly empty'
        assert np.abs(tris).max() < 0.2, f'{mesh} is not in metres'


def test_every_collision_box_contains_its_mesh(gripper, cfg):
    """
    The guard reads the boxes, so a mesh poking out of its box is unguarded.

    1 mm of slack for tessellation and rounding in the YAML.
    """
    robot, _ = gripper
    for link_name, mesh in _fitted(cfg):
        verts = _stl(mesh).reshape(-1, 3)
        inside = np.zeros(len(verts), dtype=bool)
        for c in _link(robot, link_name).collisions:
            corners = _box_corners(c)
            inside |= np.all((verts >= corners.min(0) - 1e-3)
                             & (verts <= corners.max(0) + 1e-3), axis=1)
        assert inside.all(), f'{np.sum(~inside)} vertices of {mesh} lie outside {link_name} boxes'


def test_fully_open_the_jaws_are_where_the_step_draws_them(gripper):
    robot, _ = gripper
    upper = _joint(robot, 'gripper_joint').limit.upper
    left = _in_parent(_joint(robot, 'gripper_joint'), upper, _stl('finger_left.stl'))
    right = _in_parent(_joint(robot, 'gripper_mirror_joint'), -upper, _stl('finger_right.stl'))
    assert left[:, 0].max() == pytest.approx(CAD_OPEN_TIP_X[0], abs=1.5e-3)
    assert right[:, 0].min() == pytest.approx(CAD_OPEN_TIP_X[1], abs=1.5e-3)
    assert left[:, 2].max() == pytest.approx(CAD_OPEN_TIP_Z, abs=1.5e-3)
    assert right[:, 2].max() == pytest.approx(CAD_OPEN_TIP_Z, abs=1.5e-3)


@pytest.mark.parametrize('fingers', sorted(FINGERS))
def test_fully_closed_the_gripping_faces_meet_on_the_centreline(gripper, fingers):
    """The fins' pads, or the half digger's two open sides, as the pads did."""
    robot, _ = gripper
    left_mesh, right_mesh = FINGERS[fingers][0]
    left = _in_parent(_joint(robot, 'gripper_joint'), 0.0, _stl(left_mesh))
    right = _in_parent(_joint(robot, 'gripper_mirror_joint'), 0.0, _stl(right_mesh))
    assert left[:, 0].min() == pytest.approx(0.0, abs=1e-3)
    assert right[:, 0].max() == pytest.approx(0.0, abs=1e-3)


@pytest.mark.parametrize('fingers', sorted(FINGERS))
def test_each_fingers_yaml_boxes_contain_their_meshes(cfg, fingers):
    """
    Both sets, fitted or not: switching `fingers` must not leave a jaw unguarded.

    The URDF test above sees only the fitted set's boxes; this reads the
    other's from the YAML. Each box holds its bracket too, which is drawn
    under either set.
    """
    meshes, key = FINGERS[fingers]
    for jaw, mesh in zip(('left', 'right'), meshes):
        lo = np.array(cfg[jaw][key + '_min'])
        hi = np.array(cfg[jaw][key + '_max'])
        verts = _stl(mesh).reshape(-1, 3)
        assert np.all(verts >= lo - 1e-3) and np.all(verts <= hi + 1e-3), (jaw, mesh)
        assert np.all(np.array(cfg[jaw]['bracket_min']) >= lo) \
            and np.all(np.array(cfg[jaw]['bracket_max']) <= hi), (jaw, 'bracket')


def test_the_half_diggers_are_two_copies_of_one_part():
    """
    "Print this file twice": the -x jaw's half is the +x jaw's turned round.

    Turned half a turn about z, the +x jaw's mesh is the -x jaw's, about
    each one's own middle. The middles differ only by where the two jaws'
    own CAD differs (pivots and brackets, about a millimetre); across, both
    sit on their fins' middles, which are on the same side of y 0.
    """
    left, right = (_stl(m).reshape(-1, 3) for m in FINGERS['half_digger'][0])
    assert len(left) == len(right)

    def middle(v):
        return (v.min(0) + v.max(0)) / 2.0

    turned = left * np.array([-1.0, -1.0, 1.0])
    assert np.abs((turned - middle(turned)) - (right - middle(right))).max() < 1e-5
    gap = middle(right) - middle(left) * np.array([-1.0, 1.0, 1.0])
    assert np.abs(gap).max() < 1.5e-3, gap


@pytest.mark.parametrize('fingers', sorted(FINGERS))
def test_the_jaws_clear_the_housing_throughout_the_stroke(gripper, cfg, fingers):
    """A jaw swinging through its own housing would be a modelling error."""
    robot, _ = gripper
    top = cfg['housing_box_max'][2]
    upper = _joint(robot, 'gripper_joint').limit.upper
    for (joint_name, _, _), mesh in zip(JAWS, FINGERS[fingers][0]):
        sign = 1.0 if joint_name == 'gripper_joint' else -1.0
        for angle in np.linspace(0.0, upper, 9):
            pts = _in_parent(_joint(robot, joint_name), sign * angle, _stl(mesh))
            over_body = np.abs(pts[:, 0]) < cfg['housing_box_max'][0] - 2e-3
            # Past the first few degrees the fin has swung wholly outside the
            # housing's outline, and there is nothing left over it to check.
            # Closed there must be, or this test checks nothing at all.
            if angle == 0.0:
                assert over_body.any(), f'{mesh} is nowhere over the housing when closed'
            if over_body.any():
                assert pts[over_body, 2].min() > top - 2e-3, \
                    f'{mesh} dips into the housing at {angle:.2f}'


def test_tcp_sits_between_the_closed_pads_on_the_mount(gripper, cfg):
    robot, _ = gripper
    q = [0.3, -0.4, 0.5, 0.2, -0.6, 0.7]
    link6 = _fk(build_chain(robot, 'base_link', 'link6')[0], q)
    tcp = _fk(build_chain(robot, 'base_link', 'tcp')[0], q)
    rel = link6.Inverse() * tcp
    # The mount turns the gripper about the flange axis (mount_yaw, as fitted).
    c, s = math.cos(cfg['mount_yaw']), math.sin(cfg['mount_yaw'])
    tx, ty, tz = cfg['tcp']
    want = np.array([c * tx - s * ty, s * tx + c * ty, tz + cfg['mount_offset']])
    assert [rel.p[i] for i in range(3)] == pytest.approx(want.tolist(), abs=1e-9)
    assert (rel.M.UnitZ() - kdl.Vector(0, 0, 1)).Norm() < 1e-9
    closed = _in_parent(_joint(robot, 'gripper_joint'), 0.0, _stl(_fitted(cfg)[1][1]))
    assert closed[:, 2].min() < cfg['tcp'][2] < closed[:, 2].max()
    assert cfg['tcp'][0] == 0.0


def test_the_housing_is_drawn_as_fitted_and_the_tcp_turned_back(gripper):
    """
    The housing 225 deg round on link6; the tcp's axes 45 deg, as before.

    The operator, 2026-10-20: the gripper is fitted half a turn from the
    +45 deg it was drawn at, "so the camera can see over the hump". The
    tcp's axes stay where they were, because HEAD's Move controls take up
    from its -y and the operator kept the stick as it was (tcp_yaw).
    """
    robot, _ = gripper
    q = [0.3, -0.4, 0.5, 0.2, -0.6, 0.7]

    def turn(tip):
        rel = (_fk(build_chain(robot, 'base_link', 'link6')[0], q).Inverse()
               * _fk(build_chain(robot, 'base_link', tip)[0], q))
        assert (rel.M.UnitZ() - kdl.Vector(0, 0, 1)).Norm() < 1e-9
        return math.degrees(math.atan2(rel.M[1, 0], rel.M[0, 0]))

    assert turn('gripper_base') == pytest.approx(-135.0, abs=0.01)
    assert turn('tcp') == pytest.approx(45.0, abs=0.01)


def test_the_second_jaw_is_a_mimic_not_a_second_command(gripper):
    """One command DOF, like pymycobot's single 0-100 gripper value."""
    robot, xml = gripper
    mirror = _joint(robot, 'gripper_mirror_joint')
    assert mirror.mimic is not None
    assert (mirror.mimic.joint, mirror.mimic.multiplier) == ('gripper_joint', -1.0)

    block = ET.fromstring(xml).find('ros2_control')
    joints = {j.get('name'): j for j in block.findall('joint')}
    assert [c.get('name') for c in joints['gripper_joint'].findall('command_interface')] \
        == ['position']
    assert joints['gripper_mirror_joint'].findall('command_interface') == []


def test_the_gripper_starts_open_but_not_on_its_limit(gripper, cfg):
    """A gripper that starts exactly on a limit can freeze there in Gazebo."""
    robot, xml = gripper
    block = ET.fromstring(xml).find('ros2_control')
    joint = next(j for j in block.findall('joint') if j.get('name') == 'gripper_joint')
    initial = float(joint.find("state_interface[@name='position']/param").text)
    upper = _joint(robot, 'gripper_joint').limit.upper
    assert initial == pytest.approx(upper - cfg['start_margin'])
    assert initial < upper


def test_a_misspelt_end_effector_aborts_rather_than_building_something():
    with pytest.raises(Exception, match='end_effector_must_be'):
        _expand('flexible_griper')


def test_the_bare_arm_is_untouched_by_the_gripper(gripper, bare):
    """end_effector:=none must give exactly the arm that existed before."""
    robot, _ = gripper
    q = [0.3, -0.4, 0.5, 0.2, -0.6, 0.7]
    with_gripper = _fk(build_chain(robot, 'base_link', 'ee_mount')[0], q)
    without = _fk(build_chain(bare, 'base_link', 'ee_mount')[0], q)
    assert (with_gripper.p - without.p).Norm() < 1e-12
    tcp = _fk(build_chain(bare, 'base_link', 'tcp')[0], q)
    assert (tcp.p - without.p).Norm() < 1e-12
    assert not any(link.name.startswith('gripper') for link in bare.links)


# ---- the guard can see it ------------------------------------------------

def test_the_guard_checks_every_gripper_link(gripper):
    robot, _ = gripper
    hull = LinkHull(robot, 'base_link', 'tcp')
    assert hull.names == ['link1', 'link2', 'link3', 'link4', 'link5', 'link6',
                          'ee_mount', *GRIPPER_LINKS]
    assert not hull.skipped


def test_the_guard_covers_the_jaws_whole_stroke(gripper):
    """
    The jaws are checked across their range, not at one angle.

    Sampled at a few angles, so the true swept envelope can bulge past the
    samples - by at most SWEEP_SAG. Measured against a dense sweep, in
    every axis direction.
    """
    robot, _ = gripper
    hull = LinkHull(robot, 'base_link', 'tcp')
    joint = _joint(robot, 'gripper_joint')
    dense = np.vstack([_jaw_corners(robot, 'gripper_joint', a)
                       for a in np.linspace(joint.limit.lower, joint.limit.upper, 2001)])
    sampled = hull.corners[hull.owner == hull.names.index('gripper_finger_left')]
    for d in np.vstack([np.eye(3), -np.eye(3)]):
        gap = (dense @ d).max() - (sampled @ d).max()
        assert gap <= SWEEP_SAG, f'envelope along {d} missed by {gap * 1e3:.2f} mm'


def test_fingertips_in_the_floor_are_caught_even_with_the_tip_at_ee_mount(gripper, bare, cfg):
    """
    The reason LinkHull now looks off the chain.

    Tool pointing straight down with ee_mount 70 mm up: every ARM link is
    inside its bounds, so the old guard - and the bare arm's hull - call it
    fine. The closed fingertips reach past ee_mount into the floor.
    """
    robot, _ = gripper
    chain = build_chain(bare, 'base_link', 'ee_mount')[0]
    target = kdl.Frame(kdl.Rotation.RPY(math.pi, 0.0, 0.0), kdl.Vector(0.20, -0.06, 0.07))
    solver = kdl.ChainIkSolverPos_LMA(chain)
    out = kdl.JntArray(6)
    assert solver.CartToJnt(_jnt([0.0, 0.11, -2.02, 1.0, -0.1, -0.1]), target, out) >= 0
    q = [out[i] for i in range(6)]
    assert (_fk(chain, q).p - target.p).Norm() < 1e-5

    bare_hull = LinkHull(bare, 'base_link', 'ee_mount')
    fk = kdl.ChainFkSolverPos_recursive(chain)
    assert bare_hull.violation(fk, _jnt(q), BODY_MIN, BODY_MAX)[0] == 0.0, \
        'the arm itself is out of bounds - this no longer isolates the gripper'

    gripper_chain = build_chain(robot, 'base_link', 'ee_mount')[0]
    hull = LinkHull(robot, 'base_link', 'ee_mount')
    metres, link, axis, side = hull.violation(
        kdl.ChainFkSolverPos_recursive(gripper_chain), _jnt(q), BODY_MIN, BODY_MAX)
    assert metres > 0.01
    assert link in GRIPPER_LINKS and surface_name(axis, side) == 'the floor'


# ---- the shipped home pose survives the gripper ---------------------------

def _home(names):
    positions = yaml.safe_load(
        (SHARE / 'config' / 'mycobot_280' / 'initial_positions.yaml').read_text()
    )['initial_positions']
    return [positions[n] for n in names]


def test_home_is_inside_the_enclosure_with_the_gripper_on(gripper):
    """The home pose must pass HOME's own check, jaws swept, or HOME never ends."""
    robot, _ = gripper
    chain, names, limits, _ = build_chain(robot, 'base_link', 'tcp')
    q = _home(names)
    hull = LinkHull(robot, 'base_link', 'tcp')
    fk = kdl.ChainFkSolverPos_recursive(chain)
    assert hull.violation(fk, _jnt(q), BODY_MIN, BODY_MAX)[0] == 0.0
    p = _fk(chain, q).p
    p = np.array([p[0], p[1], p[2]])
    assert np.all(p >= EE_MIN) and np.all(p <= EE_MAX), f'tcp starts outside ee_bounds: {p}'
    for name, v, (lo, hi) in zip(names, q, limits):
        assert min(v - lo, hi - v) > 0.5, f'{name} starts {v} - too near a stop'


# ---- PARK with the gripper fitted (docs/gripper-handoff.md) ----------------

REAL_ARM = yaml.safe_load(
    (pathlib.Path(__file__).resolve().parents[2] / 'arm_hardware' / 'config'
     / 'mycobot_teleop.yaml').read_text())['cartesian_teleop']['ros__parameters']
TABLE_CLEARANCE = 0.010   # the gripper never closer to the table than this


def _gripper_lowest(robot, q):
    """Lowest gripper corner, z in base_link, the jaws swept as the guard sweeps them."""
    hull = LinkHull(robot, 'base_link', 'tcp')
    # The chain MUST outlive the solver: PyKDL's solver keeps a reference
    # Python does not count, and built from a temporary it reads freed memory
    # (here: rc -4 and a zero frame at exactly HOME, plausible numbers nearby).
    chain = build_chain(robot, 'base_link', 'tcp')[0]
    fk = kdl.ChainFkSolverPos_recursive(chain)
    mine = np.isin(hull.owner, [hull.names.index(n) for n in GRIPPER_LINKS])
    f = kdl.Frame()
    lowest = np.inf
    for k, seg in enumerate(hull._fk_segments):
        assert fk.JntToCart(_jnt(q), f, seg) >= 0
        rows = mine & (hull._corner_fk == k)
        if not rows.any():
            continue
        rot = np.array([[f.M[i, j] for j in range(3)] for i in range(3)])
        pts = hull.corners[rows] @ rot.T + np.array([f.p[0], f.p[1], f.p[2]])
        lowest = min(lowest, pts[:, 2].min())
    return lowest


def test_the_gripper_park_keeps_the_gripper_off_the_table_all_the_way(gripper):
    """
    HOME, then PARK's straight joint line: the gripper never nears the table.

    The table is z 0, the underside of the arm's base. 121 points along the
    line, the jaws swept across their whole stroke.
    """
    robot, _ = gripper
    home = REAL_ARM['home_positions']
    park = REAL_ARM['park_positions_flexible_gripper']
    lows = [_gripper_lowest(robot, [h + s * (p - h) for h, p in zip(home, park)])
            for s in np.linspace(0.0, 1.0, 121)]
    assert min(lows) >= TABLE_CLEARANCE, \
        f'the gripper comes within {min(lows) * 1000:.1f} mm of the table'


def test_the_bare_park_would_put_the_gripper_into_the_table(gripper):
    """Why the gripper needs a park of its own: the negative case, held."""
    robot, _ = gripper
    assert _gripper_lowest(robot, REAL_ARM['park_positions']) < -0.030


def test_the_gripper_park_is_inside_the_joint_limits(gripper):
    robot, _ = gripper
    _, names, limits, _ = build_chain(robot, 'base_link', 'tcp')
    for name, v, (lo, hi) in zip(names, REAL_ARM['park_positions_flexible_gripper'], limits):
        assert lo < v < hi, f'{name} at {v:.4f} outside [{lo:.4f}, {hi:.4f}]'
