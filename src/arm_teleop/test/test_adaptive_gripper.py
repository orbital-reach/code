"""
Pin the adaptive gripper's description to Elephant's own model.

The meshes come from Elephant Robotics' mycobot_ros2 description (see
arm_description/meshes/adaptive_gripper/SOURCE.md), and the collision boxes,
joint origins and mimic multipliers from
config/end_effectors/adaptive_gripper.yaml. These check the two agree,
against the GENERATED URDF:

  - every box contains its mesh, so the enclosure guard is never looser than
    the real shape;
  - closed and open, the pads are as far apart and as far out as Elephant's
    model puts them, and the fingers stay parallel in between - which only
    happens if the joint origins and multipliers are right;
  - the mounting face sits on link6's flange, centred on its axis, and is
    the flexible gripper's own mounting face, hole for hole, so it is fitted
    the way that one is and its tcp sits on link6 exactly as that one's does
    (D-063);

and what the rest of the stack relies on: one command DOF with closed as its
lower limit, followers that never reach limits of their own, a guard that
follows the linkage instead of sweeping each link on its own, a home pose
that survives the gripper, and a PARK pose on the real arm that keeps it off
the table.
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
LINKAGE = ('left_crank', 'left_rocker', 'left_finger',
           'right_crank', 'right_rocker', 'right_finger')
GRIPPER_LINKS = ('gripper_base', *(f'gripper_{k}' for k in LINKAGE))

# Measured off Elephant's DAE files and joint tree at commit d42ff61,
# independently of scripts/adaptive_gripper_from_urdf.py: the gap between the
# pads' inner faces, how far the fingertips reach past the mounting face, and
# how long the flat pad is. Driven joint at -0.74 (closed) and 0.15 (open).
CAD_CLOSED_GAP = 0.00357
CAD_OPEN_GAP = 0.04345
CAD_CLOSED_REACH = 0.1209
CAD_OPEN_REACH = 0.1027
CAD_PAD_LENGTH = 0.02568
# Elephant's <mimic> multipliers, by the joint names used here.
CAD_MULTIPLIERS = {
    'gripper_left_rocker_joint': 1.0,
    'gripper_left_finger_joint': -1.0,
    'gripper_right_crank_joint': -1.0,
    'gripper_right_rocker_joint': -1.0,
    'gripper_right_finger_joint': 1.0,
}

# Mirrors arm_description/config/enclosure.yaml, as test_mycobot_kinematics does.
BODY_MIN = np.array([-0.28, -0.28, 0.02])
BODY_MAX = np.array([0.28, 0.28, 0.43])
EE_MIN = np.array([-0.25, -0.25, 0.05])
EE_MAX = np.array([0.25, 0.25, 0.40])


def _expand(end_effector, **extra):
    return xacro.process_file(str(SHARE / 'urdf' / 'arm.urdf.xacro'),
                              mappings={'robot_model': 'mycobot_280',
                                        'end_effector': end_effector,
                                        **extra}).toxml()


def _stl(name, gripper='adaptive_gripper'):
    """Return a binary STL's triangles, (n, 3, 3) metres."""
    data = (SHARE / 'meshes' / gripper / name).read_bytes()
    count = struct.unpack('<I', data[80:84])[0]
    rec = np.frombuffer(data[84:84 + 50 * count],
                        dtype=np.dtype([('n', '<f4', 3), ('v', '<f4', 9), ('a', '<u2')]))
    return rec['v'].reshape(-1, 3, 3).astype(float)


@pytest.fixture(scope='module')
def cfg():
    return yaml.safe_load(
        (SHARE / 'config' / 'end_effectors' / 'adaptive_gripper.yaml').read_text()
    )['adaptive_gripper']


@pytest.fixture(scope='module')
def gripper():
    xml = _expand('adaptive_gripper')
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


def _mesh(link_name):
    return _stl('base.stl' if link_name == 'gripper_base'
                else link_name.removeprefix('gripper_') + '.stl').reshape(-1, 3)


def _box_corners(collision):
    centre = np.array(collision.origin.xyz)
    half = np.array(collision.geometry.size) / 2.0
    return np.array([centre + half * np.array([sx, sy, sz])
                     for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])


def _frames(robot, q):
    """Every gripper link's pose in gripper_base, gripper_joint at q, mimics applied."""
    by_child = {j.child: j for j in robot.joints}
    out = {'gripper_base': kdl.Frame()}

    def frame(link):
        if link not in out:
            j = by_child[link]
            origin, _ = joint_origin_and_axis(j)
            value = q if j.mimic is None else j.mimic.multiplier * q + (j.mimic.offset or 0.0)
            out[link] = (frame(j.parent) * origin
                         * kdl.Frame(kdl.Rotation.Rot(kdl.Vector(*j.axis), value)))
        return out[link]

    for name in GRIPPER_LINKS:
        frame(name)
    return out


def _place(frame, points):
    rot = np.array([[frame.M[i, k] for k in range(3)] for i in range(3)])
    return points @ rot.T + np.array([frame.p[0], frame.p[1], frame.p[2]])


def _pads(robot, q):
    """(left inner face x, right inner face x, face vertices) in gripper_base at q."""
    frames = _frames(robot, q)
    left = _place(frames['gripper_left_finger'], _mesh('gripper_left_finger'))
    right = _place(frames['gripper_right_finger'], _mesh('gripper_right_finger'))
    lx, rx = left[:, 0].max(), right[:, 0].min()
    faces = np.vstack([left[left[:, 0] > lx - 5e-4], right[right[:, 0] < rx + 5e-4]])
    return lx, rx, faces, np.vstack([left, right])


# ---- the model is Elephant's ---------------------------------------------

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


def test_the_visuals_are_the_vendor_meshes(gripper):
    robot, _ = gripper
    for name in GRIPPER_LINKS:
        mesh = 'base.stl' if name == 'gripper_base' else name.removeprefix('gripper_') + '.stl'
        filenames = [v.geometry.filename for v in _link(robot, name).visuals
                     if hasattr(v.geometry, 'filename')]
        assert filenames == [f'package://arm_description/meshes/adaptive_gripper/{mesh}']
        verts = _mesh(name)
        assert len(verts) > 300, f'{mesh} is nearly empty'
        assert np.abs(verts).max() < 0.2, f'{mesh} is not in metres'


def test_every_collision_box_contains_its_mesh(gripper):
    """The guard reads the boxes, so a mesh poking out of its box is unguarded."""
    robot, _ = gripper
    for name in GRIPPER_LINKS:
        verts = _mesh(name)
        (box,) = _link(robot, name).collisions
        corners = _box_corners(box)
        inside = np.all((verts >= corners.min(0) - 1e-4) & (verts <= corners.max(0) + 1e-4),
                        axis=1)
        assert inside.all(), f'{np.sum(~inside)} vertices of {name} lie outside its box'


def test_closed_and_open_the_pads_are_where_elephants_model_puts_them(gripper, cfg):
    robot, _ = gripper
    limit = _joint(robot, 'gripper_joint').limit
    assert (limit.lower, limit.upper) == (cfg['closed'], cfg['open'])
    for q, gap, reach in ((limit.lower, CAD_CLOSED_GAP, CAD_CLOSED_REACH),
                          (limit.upper, CAD_OPEN_GAP, CAD_OPEN_REACH)):
        lx, rx, faces, fingers = _pads(robot, q)
        assert rx - lx == pytest.approx(gap, abs=1e-4)
        assert fingers[:, 2].max() == pytest.approx(reach, abs=1e-3)
        assert np.ptp(faces[:, 2]) == pytest.approx(CAD_PAD_LENGTH, abs=5e-4)


def test_the_fingers_stay_parallel_through_the_stroke(gripper):
    """A parallel gripper: each finger translates, never tilts."""
    robot, _ = gripper
    limit = _joint(robot, 'gripper_joint').limit
    for q in np.linspace(limit.lower, limit.upper, 9):
        frames = _frames(robot, q)
        for side in ('left', 'right'):
            rot = frames[f'gripper_{side}_finger'].M
            assert (rot.UnitZ() - kdl.Vector(0, 0, 1)).Norm() < 1e-12, f'{side} tilts at {q:.2f}'
            assert (rot.UnitX() - kdl.Vector(1, 0, 0)).Norm() < 1e-12, f'{side} tilts at {q:.2f}'


def test_closed_is_the_lower_limit(gripper):
    """gripper_teleop treats lower as closed and upper as open."""
    robot, _ = gripper
    limit = _joint(robot, 'gripper_joint').limit
    gaps = [np.subtract(*_pads(robot, q)[1::-1]) for q in
            np.linspace(limit.lower, limit.upper, 12)]
    assert all(b > a for a, b in zip(gaps, gaps[1:]))
    assert gaps[0] > 0.0, 'the closed pads pass through each other'


def test_the_mounting_face_sits_on_the_flange_centred_on_its_axis(gripper, cfg):
    robot, _ = gripper
    q = [0.3, -0.4, 0.5, 0.2, -0.6, 0.7]
    link6 = _fk(build_chain(robot, 'base_link', 'link6')[0], q)
    base = _fk(build_chain(robot, 'base_link', 'gripper_base')[0], q)
    rel = link6.Inverse() * base
    assert [rel.p[i] for i in range(3)] == pytest.approx([0.0, 0.0, cfg['mount_offset']],
                                                         abs=1e-12)
    assert (rel.M.UnitZ() - kdl.Vector(0, 0, 1)).Norm() < 1e-12

    verts = _mesh('gripper_base')
    assert verts[:, 2].min() == pytest.approx(0.0, abs=1e-6), 'the face is not at z = 0'
    face = verts[verts[:, 2] < 3e-4]
    assert len(face) > 100
    centre = (face.min(0) + face.max(0)) / 2.0
    assert centre[:2] == pytest.approx([0.0, 0.0], abs=2e-4), \
        'the mounting face is not centred on link6'


def test_the_followers_mimic_gripper_joint_and_never_reach_their_own_limits(gripper):
    robot, _ = gripper
    lead = _joint(robot, 'gripper_joint')
    assert lead.mimic is None
    followers = {j.name: j for j in robot.joints if j.mimic is not None}
    assert set(followers) == set(CAD_MULTIPLIERS)
    for name, j in followers.items():
        assert j.mimic.joint == 'gripper_joint', f'{name} mimics a mimic'
        assert j.mimic.multiplier == CAD_MULTIPLIERS[name]
        ends = sorted(j.mimic.multiplier * v for v in (lead.limit.lower, lead.limit.upper))
        assert j.limit.lower < ends[0] - 0.005 and ends[1] + 0.005 < j.limit.upper, \
            f'{name} reaches its own limit inside the stroke'


def test_one_command_dof_in_ros2_control(gripper):
    """One command DOF, like pymycobot's single 0-100 gripper value."""
    robot, xml = gripper
    block = ET.fromstring(xml).find('ros2_control')
    joints = {j.get('name'): j for j in block.findall('joint')}
    assert [c.get('name') for c in joints['gripper_joint'].findall('command_interface')] \
        == ['position']
    for name in CAD_MULTIPLIERS:
        assert joints[name].findall('command_interface') == [], name


def test_the_gripper_starts_open_but_not_on_its_limit(gripper, cfg):
    """
    A gripper that starts exactly on a limit can freeze there in Gazebo.

    Measured: started ON the upper limit, the jaws ignored the first close
    entirely - the controller reference went to closed while /joint_states
    held the limit - until some other joint moved. So the starting angle must
    sit inside the limit, and every follower with it.
    """
    robot, xml = gripper
    block = ET.fromstring(xml).find('ros2_control')
    upper = _joint(robot, 'gripper_joint').limit.upper
    start = upper - cfg['start_margin']

    def initial(name):
        joint = next(j for j in block.findall('joint') if j.get('name') == name)
        return float(joint.find("state_interface[@name='position']/param").text)

    assert initial('gripper_joint') == pytest.approx(start)
    assert initial('gripper_joint') < upper
    for name, multiplier in CAD_MULTIPLIERS.items():
        assert initial(name) == pytest.approx(multiplier * start), name
        follower = _joint(robot, name)
        assert follower.limit.lower < initial(name) < follower.limit.upper, name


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

    lx, rx, faces, _ = _pads(robot, _joint(robot, 'gripper_joint').limit.lower)
    x, y, z = cfg['tcp']
    assert lx < x < rx
    assert faces[:, 1].min() < y < faces[:, 1].max()
    assert faces[:, 2].min() < z < faces[:, 2].max()


def _pin_holes(verts):
    """Return the LEGO pin holes' centres on a mounting face at z = 0, (n, 2) m, sorted."""
    face = np.unique(np.round(verts[verts[:, 2] < verts[:, 2].min() + 3e-4][:, :2], 5),
                     axis=0)
    lo, hi = face.min(0), face.max(0)
    inner = face[np.all((face > lo + 0.002) & (face < hi - 0.002), axis=1)]
    label = -np.ones(len(inner), dtype=int)
    for i in range(len(inner)):
        if label[i] >= 0:
            continue
        label[i] = i
        stack = [i]
        while stack:
            k = stack.pop()
            near = np.where((label < 0)
                            & (np.linalg.norm(inner - inner[k], axis=1) < 0.0015))[0]
            label[near] = i
            stack.extend(near.tolist())
    holes = [inner[label == k] for k in set(label.tolist())]
    centres = [(h.min(0) + h.max(0)) / 2.0 for h in holes
               if 0.004 < np.ptp(h, axis=0).max() < 0.006]
    return np.array(sorted(centres, key=lambda c: (round(c[1], 3), round(c[0], 3)))), lo, hi


def test_the_mounting_face_is_the_flexible_grippers_hole_for_hole():
    """
    Why mount_yaw is the flexible gripper's (D-063, ESTIMATED until fitted).

    The two grippers' mounting faces, in their own gripper_base frames: the
    same seven LEGO holes in the same places, on a face of the same size. So
    the flange takes this gripper exactly the ways it takes the flexible one.
    """
    mine, lo, hi = _pin_holes(_mesh('gripper_base'))
    theirs, flo, fhi = _pin_holes(_stl('gripper_base.stl', 'flexible_gripper').reshape(-1, 3))
    assert len(mine) == len(theirs) == 7, (len(mine), len(theirs))
    assert np.abs(mine - theirs).max() < 1e-4
    assert np.abs(np.concatenate([lo - flo, hi - fhi])).max() < 2e-4


@pytest.mark.parametrize('camera_mount, wrist_camera', [
    ('none', 'arducam_flange'),      # the real arm: its camera beside the tool
    ('arducam_wrist', 'none'),       # the twin: the wrist bracket under it
])
def test_it_sits_on_link6_as_the_flexible_gripper_does(camera_mount, wrist_camera):
    """
    The housing and the tcp turned on link6 exactly as the flexible gripper's.

    The housing because it is fitted the same way (mount_yaw, above); the
    tcp because HEAD's Move controls take up from its -y, and the stick
    should move the arm the same way whichever gripper is on (tcp_yaw). On
    the twin's bracket as well, which arm.urdf.xacro turns it back on.
    """
    q = [0.3, -0.4, 0.5, 0.2, -0.6, 0.7]

    def turn(robot, tip):
        rel = (_fk(build_chain(robot, 'base_link', 'link6')[0], q).Inverse()
               * _fk(build_chain(robot, 'base_link', tip)[0], q))
        assert (rel.M.UnitZ() - kdl.Vector(0, 0, 1)).Norm() < 1e-9
        return math.degrees(math.atan2(rel.M[1, 0], rel.M[0, 0]))

    mounts = {'camera_mount': camera_mount, 'wrist_camera': wrist_camera}
    mine = URDF.from_xml_string(_expand('adaptive_gripper', **mounts))
    theirs = URDF.from_xml_string(_expand('flexible_gripper', **mounts))
    for tip in ('gripper_base', 'tcp'):
        assert turn(mine, tip) == pytest.approx(turn(theirs, tip), abs=0.01), tip
    assert turn(mine, 'gripper_base') == pytest.approx(-135.0, abs=0.01)
    assert turn(mine, 'tcp') == pytest.approx(45.0, abs=0.01)


def test_a_misspelt_end_effector_aborts_rather_than_building_something():
    with pytest.raises(Exception, match='end_effector_must_be'):
        _expand('adaptive_griper')


# ---- the guard can see it ------------------------------------------------

def test_the_guard_checks_every_gripper_link(gripper):
    robot, _ = gripper
    hull = LinkHull(robot, 'base_link', 'tcp')
    assert hull.names[:7] == ['link1', 'link2', 'link3', 'link4', 'link5', 'link6', 'ee_mount']
    assert sorted(hull.names[7:]) == sorted(GRIPPER_LINKS)
    assert not hull.skipped


def test_the_guard_follows_the_linkage(gripper):
    """
    Each link is checked where the LINKAGE can put it - all of its stroke, nothing else.

    All of it: sampled, so the true envelope can bulge past the samples by at
    most SWEEP_SAG. Nothing else: swept independently, a finger would also be
    checked at every tilt its own joint limits allow, poses a parallel gripper
    never reaches. Measured against a dense sweep, in every axis direction.
    """
    robot, _ = gripper
    hull = LinkHull(robot, 'base_link', 'tcp')
    limit = _joint(robot, 'gripper_joint').limit
    dense = {name: [] for name in GRIPPER_LINKS}
    for q in np.linspace(limit.lower, limit.upper, 2001):
        frames = _frames(robot, q)
        for name in GRIPPER_LINKS:
            (box,) = _link(robot, name).collisions
            dense[name].append(_place(frames[name], _box_corners(box)))
    for name in GRIPPER_LINKS:
        true = np.vstack(dense[name])
        sampled = hull.corners[hull.owner == hull.names.index(name)]
        for d in np.vstack([np.eye(3), -np.eye(3)]):
            missed = (true @ d).max() - (sampled @ d).max()
            assert missed <= SWEEP_SAG, f'{name} along {d}: missed by {missed * 1e3:.2f} mm'
            beyond = (sampled @ d).max() - (true @ d).max()
            assert beyond <= 1e-9, f'{name} along {d}: checked {beyond * 1e3:.2f} mm too far out'


def test_fingertips_in_the_floor_are_caught_even_with_the_tip_at_ee_mount(gripper, bare):
    """Tool straight down, ee_mount 50 mm up: the arm is inside, the closed fingertips are not."""
    robot, _ = gripper
    chain = build_chain(bare, 'base_link', 'ee_mount')[0]
    target = kdl.Frame(kdl.Rotation.RPY(math.pi, 0.0, 0.0), kdl.Vector(0.20, -0.06, 0.05))
    solver = kdl.ChainIkSolverPos_LMA(chain)
    out = kdl.JntArray(6)
    assert solver.CartToJnt(_jnt([0.0, 0.11, -2.02, 1.0, -0.1, -0.1]), target, out) >= 0
    q = [out[i] for i in range(6)]
    assert (_fk(chain, q).p - target.p).Norm() < 1e-5

    fk = kdl.ChainFkSolverPos_recursive(chain)
    assert LinkHull(bare, 'base_link', 'ee_mount').violation(
        fk, _jnt(q), BODY_MIN, BODY_MAX)[0] == 0.0, \
        'the arm itself is out of bounds - this no longer isolates the gripper'

    gripper_chain = build_chain(robot, 'base_link', 'ee_mount')[0]
    metres, link, axis, side = LinkHull(robot, 'base_link', 'ee_mount').violation(
        kdl.ChainFkSolverPos_recursive(gripper_chain), _jnt(q), BODY_MIN, BODY_MAX)
    assert metres > 0.01
    assert link in GRIPPER_LINKS and surface_name(axis, side) == 'the floor'


# ---- the shipped home pose survives the gripper ---------------------------

def test_home_is_inside_the_enclosure_with_the_gripper_on(gripper):
    """The home pose must pass HOME's own check, linkage swept, or HOME never ends."""
    robot, _ = gripper
    chain, names, limits, _ = build_chain(robot, 'base_link', 'tcp')
    positions = yaml.safe_load(
        (SHARE / 'config' / 'mycobot_280' / 'initial_positions.yaml').read_text()
    )['initial_positions']
    q = [positions[n] for n in names]
    hull = LinkHull(robot, 'base_link', 'tcp')
    fk = kdl.ChainFkSolverPos_recursive(chain)
    assert hull.violation(fk, _jnt(q), BODY_MIN, BODY_MAX)[0] == 0.0
    p = _fk(chain, q).p
    p = np.array([p[0], p[1], p[2]])
    assert np.all(p >= EE_MIN) and np.all(p <= EE_MAX), f'tcp starts outside ee_bounds: {p}'
    for name, v, (lo, hi) in zip(names, q, limits):
        assert min(v - lo, hi - v) > 0.5, f'{name} starts {v} - too near a stop'


# ---- PARK with the gripper fitted (D-063, docs/adaptive-gripper.md) ---------

REAL_ARM = yaml.safe_load(
    (pathlib.Path(__file__).resolve().parents[2] / 'arm_hardware' / 'config'
     / 'mycobot_teleop.yaml').read_text())['cartesian_teleop']['ros__parameters']
TABLE_CLEARANCE = 0.010   # the gripper never closer to the table than this


def _gripper_lowest(robot, q):
    """Lowest gripper corner, z in base_link, the linkage swept as the guard sweeps it."""
    hull = LinkHull(robot, 'base_link', 'tcp')
    # The chain MUST outlive the solver (test_flexible_gripper.py says why).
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
    line, the linkage swept across its whole stroke. Measured 2026-11-06:
    17.8 mm at rest, the lowest point of the line.
    """
    robot, _ = gripper
    home = REAL_ARM['home_positions']
    park = REAL_ARM['park_positions_adaptive_gripper']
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
    for name, v, (lo, hi) in zip(names, REAL_ARM['park_positions_adaptive_gripper'], limits):
        assert lo < v < hi, f'{name} at {v:.4f} outside [{lo:.4f}, {hi:.4f}]'
