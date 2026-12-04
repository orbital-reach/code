"""
The self check (LinkHull.check_self, 2026-11-30): the arm kept out of itself.

The operator saw the real arm run into the printed plate on its flange
(docs/arm-end.md s7). Until then teleop's guard kept every part of the arm
inside the enclosure and nothing kept one part out of another. These tests
pin the box test's arithmetic against a plain separating-axis test, the
boxes the arm's own links are tested as (two around each mesh,
config/self_collision_boxes.yaml, since the description's collision boxes
are not where the meshes are), the pairs chosen on the real arm's
description (the plate on, as scripts/arm_stack.sh fits it), and the
guard's rule: no deeper than where a move started, each test against its
own start.
"""
import math
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop import mesh_boxes
from arm_teleop.cartesian_teleop import (
    BODY_SKIN, build_chain, CartesianTeleop, collision_names, default_mesh_boxes_file,
    HOME_INTO_ITSELF, JOINT_LIMIT_MARGIN, LinkHull, load_mesh_boxes, MODE_JOINT_EDIT,
    SELF_CYLINDER_STAR,
)
import numpy as np
import PyKDL as kdl
import pytest
import rclpy
from rclpy.parameter import Parameter
from test_park import Arm
from urdf_parser_py.urdf import URDF
import xacro
import yaml

SHARE = pathlib.Path(get_package_share_directory('arm_description'))
SRC = pathlib.Path(__file__).resolve().parents[2]
MESHES = SRC / 'arm_description' / 'meshes' / 'mycobot_280'
ARM_END = SRC / 'arm_description' / 'meshes' / 'arm_end'
BOXES_FILE = SRC / 'arm_teleop' / 'config' / 'self_collision_boxes.yaml'
ARM_LINKS = ['base_link', 'link1', 'link2', 'link3', 'link4', 'link5', 'link6']
# Joints 1-4 near the operator's own homes (rest_poses.yaml on the station,
# 2026-11-30); joints 5 and 6 set by each test.
ARM = [0.0, 0.1, -1.27, 0.33]
STRAIGHT = math.radians(-45.0)    # joint 6 with the camera straight (wrist-camera.md s4b)
FOLDED = math.radians(90.0)       # joint 5 with the wrist bent towards the plate's side


def real_arm(end_effector='adaptive_gripper'):
    """Return the real arm's description, as scripts/arm_stack.sh asks for it."""
    return xacro.process_file(str(SHARE / 'urdf' / 'arm.urdf.xacro'), mappings={
        'robot_model': 'mycobot_280', 'end_effector': end_effector,
        'camera_mount': 'none', 'wrist_camera': 'arducam_flange'}).toxml()


def hull_for(xml, meshes=True, **choose):
    robot = URDF.from_xml_string(xml)
    chain, _, limits, _ = build_chain(robot, 'base_link', 'tcp')
    fk = kdl.ChainFkSolverPos_recursive(chain)
    hull = LinkHull(robot, 'base_link', 'tcp', collision_names(xml),
                    load_mesh_boxes(BOXES_FILE) if meshes else None)
    narrowed = [(lo + JOINT_LIMIT_MARGIN, hi - JOINT_LIMIT_MARGIN) for lo, hi in limits]
    always, ignored = hull.choose_self_pairs(fk, narrowed, **choose)
    return chain, fk, hull, always, ignored


def jnt(q):
    out = kdl.JntArray(len(q))
    for i, v in enumerate(q):
        out[i] = v
    return out


@pytest.fixture(scope='module')
def xml():
    return real_arm()


@pytest.fixture(scope='module')
def arm_hull(xml):
    return hull_for(xml)


# --- the box test's arithmetic ----------------------------------------------

def reference_depth(rot_a, c_a, h_a, rot_b, c_b, h_b):
    """Compute the separating-axis test axis by axis, for comparison."""
    axes = [rot_a[:, i] for i in range(3)] + [rot_b[:, j] for j in range(3)]
    for i in range(3):
        for j in range(3):
            cross = np.cross(rot_a[:, i], rot_b[:, j])
            if np.linalg.norm(cross) > 1e-6:
                axes.append(cross / np.linalg.norm(cross))
    t = c_b - c_a
    return min(sum(h_a[k] * abs(rot_a[:, k] @ axis) for k in range(3))
               + sum(h_b[k] * abs(rot_b[:, k] @ axis) for k in range(3))
               - abs(t @ axis) for axis in axes)


def boxes_on_one_frame(rots, centres, halves):
    """Make a LinkHull holding only these boxes, all on the base frame."""
    hull = LinkHull.__new__(LinkHull)
    hull._box_fk = np.zeros(len(rots), dtype=int)
    hull._box_rot = np.array(rots, dtype=float)
    hull._box_centre = np.array(centres, dtype=float)
    hull._box_half = np.array(halves, dtype=float)
    frames = (np.eye(3)[None], np.zeros((1, 3)))
    return hull, frames


def random_rotation(rng):
    q = rng.normal(size=4)
    w, x, y, z = q / np.linalg.norm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def test_box_depth_is_the_separating_axis_tests_least_overlap():
    rng = np.random.default_rng(3)
    rots, centres, halves = [], [], []
    for _ in range(400):
        rots.append(random_rotation(rng))
        centres.append(rng.uniform(-0.06, 0.06, 3))
        halves.append(rng.uniform(0.005, 0.05, 3))
    pairs = np.array([(k, k + 1) for k in range(0, 400, 2)])
    hull, frames = boxes_on_one_frame(rots, centres, halves)
    got = hull._pair_depths(frames, pairs, 0.0)
    want = [reference_depth(rots[a], centres[a], halves[a], rots[b], centres[b], halves[b])
            for a, b in pairs]
    # The pairs must hold both cases, or this compares only one of them.
    assert sum(w > 0 for w in want) > 20 and sum(w <= 0 for w in want) > 20, want
    np.testing.assert_allclose(got, want, rtol=0, atol=1e-12)


@pytest.mark.parametrize('turn, x, depth', [
    (0.0, 1.5, 0.5),                            # face to face, 0.5 in
    (0.0, 2.5, -0.5),                           # 0.5 apart
    (math.pi / 4, 2.0, 1.0 - (2.0 - math.sqrt(2.0))),   # an edge into a face
])
def test_known_overlaps(turn, x, depth):
    c, s = math.cos(turn), math.sin(turn)
    rots = [np.eye(3), [[c, -s, 0], [s, c, 0], [0, 0, 1]]]
    hull, frames = boxes_on_one_frame(rots, [[0, 0, 0], [x, 0, 0]], [[1, 1, 1]] * 2)
    got = hull._pair_depths(frames, np.array([[0, 1]]), 0.0)
    assert got[0] == pytest.approx(depth, abs=1e-12)


def test_the_margin_grows_every_box_all_round():
    hull, frames = boxes_on_one_frame([np.eye(3)] * 2, [[0, 0, 0], [2.5, 0, 0]],
                                      [[1, 1, 1]] * 2)
    pair = np.array([[0, 1]])
    assert hull._pair_depths(frames, pair, 0.0)[0] == pytest.approx(-0.5)
    assert hull._pair_depths(frames, pair, 0.3)[0] == pytest.approx(0.1)


# --- the boxes around the meshes ---------------------------------------------

def test_each_mesh_is_held_whole_by_its_boxes():
    """Every vertex, and points across every triangle, inside one of its boxes."""
    table = load_mesh_boxes(BOXES_FILE)
    rng = np.random.default_rng(0)
    paths = sorted(MESHES.glob('*.dae'))
    assert len(paths) == 7
    for path in paths:
        boxes = table[f'package://arm_description/meshes/mycobot_280/{path.name}']
        # Two each; link4's joint-5 housing is a star of four (mesh_boxes.STARS).
        assert len(boxes) == (5 if path.name == 'link4.dae' else 2), path.name
        vertices, triangles = mesh_boxes.read_mesh(path)
        tri = vertices[triangles]
        across = np.einsum('nk,nkc->nc', rng.dirichlet([1, 1, 1], size=len(tri)), tri)
        points = np.concatenate((vertices[np.unique(triangles)], across))
        assert mesh_boxes.inside(points, boxes).all(), path.name


def test_the_boxes_file_is_what_the_meshes_give():
    """scripts/self_collision_boxes.py --check, in the suite."""
    table = load_mesh_boxes(BOXES_FILE)
    for path in sorted(MESHES.glob('*.dae')):
        got = mesh_boxes.boxes_for(path)
        want = table[f'package://arm_description/meshes/mycobot_280/{path.name}']
        assert len(got) == len(want), path.name
        np.testing.assert_allclose([np.concatenate(b) for b in got],
                                   [np.concatenate(b) for b in want], rtol=0, atol=1e-9)


def test_the_boxes_are_rounded_outward():
    corners = np.array([[0.00001, 0.0, 0.0], [0.01999, 0.01, 0.01], [0.0, 0.02, 0.0]])
    boxes = mesh_boxes.mesh_boxes(corners, np.array([[0, 1, 2]]))
    assert min(lo[0] for lo, _, _ in boxes) <= 0.00001
    assert max(hi[0] for _, hi, _ in boxes) >= 0.01999
    assert mesh_boxes.inside(corners, boxes, tol=0.0).all()


def disc(r, centre, z, n=3600):
    """Points filling a disc about z and round its rim, at each height in `z`."""
    a = np.linspace(0.0, 2 * math.pi, n, endpoint=False)
    out = [np.c_[centre[0] + f * r * np.cos(a), centre[1] + f * r * np.sin(a), np.full(n, h)]
           for h in z for f in (0.3, 0.7, 1.0)]
    return np.concatenate(out)


@pytest.mark.parametrize('n', [3, 4, 6])
def test_a_star_holds_a_disc_and_stands_past_it_no_more_than_its_formula(n):
    """
    A star of n boxes (mesh_boxes.star_boxes) holds a disc.

    Turned about the disc's axis, they stand past it r (sqrt(1 +
    sin^2(90/n)) - 1) at most, and the grid's rounding.
    """
    r, centre = 0.0192, (0.001, -0.0334)
    pts = disc(r, centre, (-0.0366, -0.03, -0.0208))
    boxes = mesh_boxes.star_boxes(pts, 2, n)
    assert len(boxes) == n
    assert mesh_boxes.inside(pts, boxes).all()
    far = max(math.hypot(*(mesh_boxes.turn(rpy) @ [x, y, lo[2]] - [centre[0], centre[1], 0])[:2])
              for lo, hi, rpy in boxes for x in (lo[0], hi[0]) for y in (lo[1], hi[1]))
    bound = r * math.sqrt(1 + math.sin(math.pi / (2 * n)) ** 2) + 2 * mesh_boxes.GRID
    assert r < far <= bound, (far, bound)


def test_a_square_is_not_taken_for_round_and_a_disc_is_about_its_own_axis():
    square = np.array([[x, y, z] for x in (-0.02, 0.02) for y in (-0.02, 0.02) for z in (0, 0.01)])
    assert mesh_boxes.round_axis(square) is None
    assert mesh_boxes.round_axis(disc(0.02, (0.0, 0.0), (0.0, 0.01))) == 2


def test_only_link4s_joint5_housing_is_boxed_as_a_star():
    """Three turned boxes (the fourth is square to the mesh) on link4, none elsewhere."""
    table = load_mesh_boxes(BOXES_FILE)
    turned = {uri: sum(any(rpy) for _, _, rpy in boxes) for uri, boxes in table.items()}
    assert turned == {uri: (3 if uri.endswith('/link4.dae') else 0) for uri in table}


def test_the_hull_places_link4s_turned_boxes_round_its_mesh(xml, arm_hull):
    """The hull turns each star box by its rpy: link4's mesh, placed by its visual, inside them."""
    hull = arm_hull[2]
    vis = next(v for v in URDF.from_xml_string(xml).link_map['link4'].visuals
               if getattr(v.geometry, 'filename', None))
    v, _ = mesh_boxes.read_mesh(MESHES / 'link4.dae')
    place = kdl.Frame(kdl.Rotation.RPY(*vis.origin.rpy), kdl.Vector(*vis.origin.xyz))
    pts = [place * kdl.Vector(*p) for p in v]
    held = np.zeros(len(pts), dtype=bool)
    boxes = hull._self_local_boxes('link4')
    assert len(boxes) == 5
    for _, origin, half in boxes:
        inv = origin.Inverse()
        local = np.array([list(inv * p) for p in pts])
        held |= np.all(np.abs(local) <= np.asarray(half) + 1e-9, axis=1)
    assert held.all(), int((~held).sum())


def test_the_flashlight_is_a_cylinder_its_star_holds(xml, arm_hull):
    """
    The self check tests it as SELF_CYLINDER_STAR boxes, and the walls as its box.

    Every vertex of flashlight.stl inside one of the star's boxes, which
    reach no more than 0.9 mm past the cylinder where its old 25.4 mm cube
    reached 5.3 mm.
    """
    hull = arm_hull[2]
    assert sum(label == 'wrist_camera_mount_base:flashlight'
               for label in hull.box_labels) == SELF_CYLINDER_STAR
    walls = [h for label, _, h in hull._local_boxes('wrist_camera_mount_base')
             if label.endswith(':flashlight')]
    assert walls == [pytest.approx([0.01271, 0.01271, 0.01271])]
    stars = [(origin, half)
             for label, origin, half in hull._self_local_boxes('wrist_camera_mount_base')
             if label.endswith(':flashlight')]
    v, _ = mesh_boxes.read_mesh(ARM_END / 'flashlight.stl')
    held = np.zeros(len(v), dtype=bool)
    far = 0.0
    for origin, half in stars:
        inv = origin.Inverse()
        local = np.array([list(inv * kdl.Vector(*p)) for p in v])
        held |= np.all(np.abs(local) <= np.asarray(half) + 1e-12, axis=1)
        for sx in (-1, 1):
            for sy in (-1, 1):
                corner = origin * kdl.Vector(sx * half[0], sy * half[1], 0.0)
                far = max(far, math.hypot(corner[0] + 0.025226, corner[1] - 0.025226))
    assert held.all(), v[~held]
    assert far - 0.01271 <= 0.0009, far


@pytest.mark.parametrize('j6', [-60.0, -45.0, -30.0])
def test_turning_the_wrist_past_the_flashlight_is_not_held(arm_hull, j6):
    """
    The operator's holds, 2026-12-04: link4 "into" the flashlight, the meshes 6 mm apart.

    Joint 5 swept with the rest of the arm at ARM. link4's joint-5 housing
    (a disc) and the flashlight (a cylinder) pass no nearer than 5.97 mm
    (docs/arm-end.md s7), and their square boxes overlapped at 32 to 43 of
    these 61 steps, up to 2.31 mm. Every pair of their boxes is read, not
    only the deepest pair, which the plate's can hide. As stars they stay
    apart, and come within 5 mm, so the sweep does pass close by.
    """
    _, fk, hull, _, _ = arm_hull
    labels = hull.box_labels
    pairs = np.array([p for p in hull.self_pairs
                      if {labels[p[0]], labels[p[1]]}
                      == {'link4', 'wrist_camera_mount_base:flashlight'}])
    assert len(pairs) == 5 * SELF_CYLINDER_STAR, len(pairs)
    poses = (jnt(ARM + [math.radians(deg), math.radians(j6)]) for deg in range(-150, 151, 5))
    deepest = max(hull._pair_depths(hull._frames(fk, q), pairs, 0.0).max() for q in poses)
    assert -0.005 < deepest <= 0.0, deepest


def test_the_installed_file_is_the_one_teleop_finds():
    assert default_mesh_boxes_file().name == BOXES_FILE.name
    assert yaml.safe_load(default_mesh_boxes_file().read_text()) == yaml.safe_load(
        BOXES_FILE.read_text())


# --- the pairs on the real arm ----------------------------------------------

def test_the_arms_own_links_are_tested_as_their_meshes_boxes(arm_hull):
    hull = arm_hull[2]
    assert sorted(hull.mesh_box_links) == ARM_LINKS
    assert sum(label == 'link4' for label in hull.box_labels) == 5


def test_the_plates_boxes_are_named_from_the_urdf(arm_hull):
    hull = arm_hull[2]
    for part in ('plate', 'flashlight', 'cable_relief', 'cable_clamp', 'camera'):
        assert f'wrist_camera_mount_base:{part}' in hull.box_labels


def test_the_collision_boxes_overlap_where_the_mesh_boxes_do_not(xml, arm_hull):
    """Joint 2 sits inside the base's collision box in every pose; not its mesh's."""
    assert hull_for(xml, meshes=False)[3] == [('base_link', 'link2')]
    assert arm_hull[3] == []


def labelled_pairs(hull):
    return {frozenset((hull.box_labels[a], hull.box_labels[b])) for a, b in hull.self_pairs}


def test_neighbours_are_not_checked_and_links_against_the_plate_are(arm_hull):
    pairs = labelled_pairs(arm_hull[2])
    # link5 holds joint 6, which the plate turns on: they meet at it always.
    assert not any('link5' in p and 'wrist_camera_mount_base:cable_relief' in p
                   for p in pairs)
    assert frozenset(('link4', 'wrist_camera_mount_base:cable_relief')) in pairs
    assert frozenset(('link3', 'wrist_camera_mount_base:plate')) in pairs
    assert frozenset(('base_link', 'gripper_base')) in pairs


def test_joint6_turns_freely_with_the_wrist_straight(arm_hull):
    """
    The camera turned anywhere in joint 6's range, joint 5 at 0: clear.

    With the description's collision boxes it was not: link4's reaches over
    joint 5's housing, and the strain relief met it 33 deg either side of
    straight (docs/arm-end.md s7).
    """
    _, fk, hull, _, _ = arm_hull
    for deg in range(-135, 46, 5):
        assert hull.check_self(fk, jnt(ARM + [0.0, math.radians(deg)]))[0] == 0.0, deg


def test_folding_the_wrist_brings_the_plate_into_link3(arm_hull):
    """Joint 5 at 90 deg, the camera straight: where the meshes come within 1 mm."""
    _, fk, hull, _, _ = arm_hull
    depth, a, b = hull.check_self(fk, jnt(ARM + [FOLDED, STRAIGHT]))
    assert depth > BODY_SKIN, depth
    assert {a, b} == {'link3', 'wrist_camera_mount_base:plate'}


def test_ignored_pairs_are_not_checked(xml):
    _, fk, hull, _, ignored = hull_for(xml, ignore=['link3 wrist_camera_mount_base'])
    assert ('link3', 'wrist_camera_mount_base:plate') in ignored
    assert not any('link3' in p and any('wrist_camera_mount_base' in n for n in p)
                   for p in labelled_pairs(hull))
    assert 'link3' not in hull.check_self(fk, jnt(ARM + [FOLDED, STRAIGHT]))[1:]


def test_an_ignore_entry_must_be_two_names(xml):
    with pytest.raises(RuntimeError, match='two'):
        hull_for(xml, ignore=['link4'])


# --- the guard ---------------------------------------------------------------

@pytest.fixture
def ros():
    rclpy.init()
    yield
    rclpy.shutdown()


@pytest.fixture(scope='module')
def bounds():
    return yaml.safe_load((SHARE / 'config' / 'enclosure.yaml').read_text())[
        'cartesian_teleop']['ros__parameters']


def teleop(xml, bounds, start, *extra):
    overrides = [Parameter('robot_description', Parameter.Type.STRING, xml)]
    overrides += [Parameter(name, Parameter.Type.DOUBLE_ARRAY, [float(v) for v in value])
                  for name, value in bounds.items() if name != 'floor_z']
    overrides += list(extra)
    arm = Arm(CartesianTeleop(parameter_overrides=overrides))
    arm.feedback(start)
    arm.run(2)
    return arm


def drag(arm, joint, goal, ticks=600):
    """Drag one joint towards `goal` in JOINT_EDIT, as the ARM VIEW's ring does."""
    arm.node._set_mode(MODE_JOINT_EDIT)
    arm.node.jog_goal[joint] = goal
    for _ in range(ticks):
        arm.run(1)
        if joint not in arm.node.jog_goal:
            break
    return arm.node.q_cmd[joint]


def test_folding_the_wrist_stops_where_the_plate_meets_link3(ros, xml, bounds):
    arm = teleop(xml, bounds, ARM + [0.0, STRAIGHT])
    try:
        reached = drag(arm, 4, math.radians(110))
        assert arm.node.blocked
        assert arm.node.blocked_by_self
        assert 0.0 < reached < FOLDED, math.degrees(reached)
        depth = arm.node._guard(arm.node.q_cmd)[1][0]
        assert depth <= BODY_SKIN, depth
        # And back the other way, freely.
        assert drag(arm, 4, 0.0) == pytest.approx(0.0, abs=1e-3)
    finally:
        arm.node.destroy_node()


def test_turning_the_head_into_the_plate_is_told_as_the_arm_itself(ros, xml, bounds):
    """
    The operator's hold, 2026-12-04: the head turned until link4 met the plate.

    HEAD's aim keys jog the wrist with no IK (_tick_head_aim). The station
    told the hold as the invisible wall; it is the self check's, and
    /arm_teleop/blocked_by_self says so, and stops saying so once the head
    is turned back.
    """
    arm = teleop(xml, bounds, ARM + [0.0, STRAIGHT])
    node = arm.node
    try:
        sent = []
        node.blocked_self_pub.publish = lambda msg: sent.append(msg.data)
        for _ in range(800):
            node._tick_head_aim({4: 1.0})
            arm.feedback(node.q_cmd)
            if node.blocked:
                break
        assert node.blocked and node.blocked_by_self
        assert 0.0 < node.q_cmd[4] < FOLDED, math.degrees(node.q_cmd[4])
        assert sent == [True]
        node._tick_head_aim({4: -1.0})
        assert not node.blocked and not node.blocked_by_self
        assert sent == [True, False]
    finally:
        node.destroy_node()


def test_turning_the_camera_is_not_stopped(ros, xml, bounds):
    arm = teleop(xml, bounds, ARM + [0.0, STRAIGHT])
    try:
        goal = math.radians(44.0)
        assert drag(arm, 5, goal) == pytest.approx(goal, abs=1e-3)
        assert not arm.node.blocked
    finally:
        arm.node.destroy_node()


def test_with_the_self_check_off_the_fold_goes_through(ros, xml, bounds):
    arm = teleop(xml, bounds, ARM + [0.0, STRAIGHT],
                 Parameter('self_collision', Parameter.Type.BOOL, False))
    try:
        assert drag(arm, 4, FOLDED) == pytest.approx(FOLDED, abs=1e-3)
        assert len(arm.node.hull.self_pairs) == 0
    finally:
        arm.node.destroy_node()


@pytest.mark.parametrize('where', ['none', '/nonexistent/self_collision_boxes.yaml'])
def test_without_the_file_every_link_is_its_collision_boxes(ros, xml, bounds, where):
    arm = teleop(xml, bounds, ARM + [0.0, STRAIGHT],
                 Parameter('self_collision_boxes', Parameter.Type.STRING, where))
    try:
        assert arm.node.hull.mesh_box_links == []
        assert len(arm.node.hull.self_pairs) > 0
    finally:
        arm.node.destroy_node()


def test_each_test_is_held_to_its_own_start(ros, xml, bounds):
    """
    Two boxes already overlapping do not buy a move through a wall.

    The walls and the self check each read a depth, and a move may take
    neither deeper than it was at the move's start. Read as one number, the
    larger of the two, an arm resting 4 mm into itself could go 4 mm
    through the floor. The depths are made up here, so the case is exact.
    """
    arm = teleop(xml, bounds, ARM + [0.0, STRAIGHT])
    try:
        node = arm.node
        start, move = ARM + [0.0, STRAIGHT], ARM + [0.0, STRAIGHT + 0.01]
        reads = {tuple(start): ((0.0, None, None, None), (0.004, 'link4', 'plate')),
                 tuple(move): ((0.003, 'link3', 2, -1), (0.004, 'link4', 'plate'))}
        node._guard = lambda q: reads[tuple(q)]
        ok, why = node._body_ok(move, start)
        assert not ok and 'link3 would go 3.00 mm into the floor' == why
        # The other way round too.
        reads[tuple(start)] = ((0.004, 'link3', 2, -1), (0.0, None, None))
        reads[tuple(move)] = ((0.004, 'link3', 2, -1), (0.003, 'link4', 'plate'))
        ok, why = node._body_ok(move, start)
        assert not ok and why == 'link4 would go 3.00 mm into plate'
        # And no deeper on either is allowed.
        reads[tuple(move)] = ((0.004, 'link3', 2, -1), (0.0, None, None))
        assert node._body_ok(move, start) == (True, None)
    finally:
        arm.node.destroy_node()


def test_a_home_with_the_arm_in_itself_is_not_set(ros, xml, bounds):
    arm = teleop(xml, bounds, ARM + [0.0, STRAIGHT])
    try:
        code, why = arm.node._home_unusable(ARM + [FOLDED, STRAIGHT])
        assert code == HOME_INTO_ITSELF
        assert why.startswith('link3 is ') and why.endswith(
            'mm into wrist_camera_mount_base:plate'), why
        assert arm.node._home_unusable(ARM + [0.0, STRAIGHT]) is None
    finally:
        arm.node.destroy_node()
