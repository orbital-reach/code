"""
The enclosure's floor is where joint 1's turning part begins (2026-11-30).

The operator: "the actual floor of the enclosure is about at the bottom of
joint 1". Until then the real arm's floor was z 0, the bottom of the base
block, 70 mm lower, and teleop let the arm that far under the real floor.

Two things follow, pinned here against the enclosure (enclosure.yaml, which
every arm and the simulation share since that night) and the real arm's config
in the source tree:

  - link1 stands at the floor for good and only turns, so LinkHull leaves
    it out of the floor test. Counted, it would read 10.4 mm under the
    body bounds in every pose, and the guard, which compares the worst
    corner with the last pose's, would let any other link as far under.
  - Every rest pose in mycobot_teleop.yaml was set with the arm on a table
    at z 0 and lies 89-104 mm under the floor: PARK refuses them.
"""
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import (
    build_chain, BUTTON_PARK, CartesianTeleop, HOME_SET, LinkHull, MODE_PARK,
    PARK_BELOW_FLOOR,
)
import numpy as np
import PyKDL as kdl
import pytest
import rclpy
from rclpy.parameter import Parameter
from test_park import Arm, TICKS
from urdf_parser_py.urdf import URDF
import xacro
import yaml

SRC = pathlib.Path(__file__).resolve().parents[2]
CONFIG = SRC / 'arm_description' / 'config'
ENCLOSURE = yaml.safe_load((CONFIG / 'enclosure.yaml').read_text())
BOUNDS = ENCLOSURE['cartesian_teleop']['ros__parameters']
REAL_ARM = yaml.safe_load(
    (SRC / 'arm_hardware' / 'config' / 'mycobot_teleop.yaml').read_text()
)['cartesian_teleop']['ros__parameters']
# Found by search 2026-11-30, bare arm: inside the walls and under the
# ceiling, with ee_mount 6.6 mm under body_bounds_min z - less than link1's
# 10.4, so a guard counting link1 would name link1, not this.
DIPS = [0.534, -0.88, -0.712, -0.981, -0.676, -0.485]
# The operator's magnet rest pose of 2026-11-20, set on the real arm.
MAGNET_REST = [0.6656685767106373, -1.2438961578963585, -1.0445795573186063,
               0.8681267699419796, 1.6074482410867774, -0.7239625737272478]
HOME = [float(v) for v in REAL_ARM['home_positions']]
# The tools as robot.launch.xml names their rest poses' keys.
TOOLS = {'none': {}, 'flexible_gripper': {}, 'adaptive_gripper': {},
         'lidar': {'lidar_mount': 'rplidar_c1'},
         'magnet': {'magnet_mount': 'adafruit_3872'}}


def description(tool):
    share = pathlib.Path(get_package_share_directory('arm_description'))
    mappings = {'robot_model': 'mycobot_280',
                'end_effector': tool if tool in ('flexible_gripper', 'adaptive_gripper')
                else 'none', **TOOLS[tool]}
    return xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                              mappings=mappings).toxml()


def jnt(q):
    a = kdl.JntArray(len(q))
    for i, v in enumerate(q):
        a[i] = v
    return a


@pytest.fixture(scope='module')
def bare():
    robot = URDF.from_xml_string(description('none'))
    chain = build_chain(robot, 'base_link', 'tcp')[0]
    # The chain is kept beside its solver: a PyKDL solver outlives a chain
    # it was built on with wrong answers, not an error.
    return chain, kdl.ChainFkSolverPos_recursive(chain), LinkHull(robot, 'base_link', 'tcp')


def test_the_floor_is_where_joint_1_begins():
    enc = ENCLOSURE['enclosure']['ros__parameters']
    assert enc['interior_min'][2] == pytest.approx(0.070)
    # The ceiling was measured from the floor, 0.787 m up.
    assert enc['interior_max'][2] - enc['interior_min'][2] == pytest.approx(0.787)
    assert BOUNDS['floor_z'] == pytest.approx(0.070)


def test_link1_alone_is_left_out_of_the_floor(bare):
    _, _, hull = bare
    assert hull.floor_exempt == ['link1']


def test_link1_never_moves_up_or_down(bare):
    """Why it may be left out: joint 1 turns it about the vertical."""
    _, fk, hull = bare
    rng = np.random.default_rng(0)
    owner = np.array([hull.names[o] == 'link1' for o in hull.owner])
    heights = set()
    for _ in range(50):
        q = rng.uniform(-2.5, 2.5, 6)
        heights.add(round(float(hull.points(fk, jnt(q))[owner, 2].min()), 9))
    assert len(heights) == 1, heights


def test_at_home_nothing_is_under_the_floor(bare):
    _, fk, hull = bare
    lo, hi = np.array(BOUNDS['body_bounds_min']), np.array(BOUNDS['body_bounds_max'])
    home = [float(v) for v in REAL_ARM['home_positions']]
    assert hull.violation(fk, jnt(home), lo, hi)[0] == 0.0


@pytest.mark.parametrize('tool', list(TOOLS))
def test_at_home_nothing_is_under_the_floor_with_any_tool(tool):
    """HOME, which the real arm and the screen arm share, with each tool fitted."""
    robot = URDF.from_xml_string(description(tool))
    chain = build_chain(robot, 'base_link', 'tcp')[0]
    fk, hull = kdl.ChainFkSolverPos_recursive(chain), LinkHull(robot, 'base_link', 'tcp')
    lo, hi = np.array(BOUNDS['body_bounds_min']), np.array(BOUNDS['body_bounds_max'])
    home = [float(v) for v in REAL_ARM['home_positions']]
    over, link, _, _ = hull.violation(fk, jnt(home), lo, hi)
    assert over == 0.0, (over, link)
    assert chain.getNrOfJoints() == 6


def test_the_screen_arm_starts_over_the_floor(bare):
    """The mock's first pose (initial_positions.yaml), before any HOME."""
    _, fk, hull = bare
    lo, hi = np.array(BOUNDS['body_bounds_min']), np.array(BOUNDS['body_bounds_max'])
    start = yaml.safe_load((CONFIG / 'mycobot_280' / 'initial_positions.yaml').read_text())
    q = [float(start['initial_positions'][f'joint{i}']) for i in range(1, 7)]
    assert hull.violation(fk, jnt(q), lo, hi)[0] == 0.0, q


def test_a_link_a_little_under_the_floor_is_still_seen(bare):
    _, fk, hull = bare
    lo, hi = np.array(BOUNDS['body_bounds_min']), np.array(BOUNDS['body_bounds_max'])
    over, link, axis, side = hull.violation(fk, jnt(DIPS), lo, hi)
    assert (link, axis, side) == ('ee_mount', 2, -1)
    assert 0.005 < over < 0.008, over


def test_the_lowest_point_is_never_link1(bare):
    _, fk, hull = bare
    home = [float(v) for v in REAL_ARM['home_positions']]
    z, link = hull.lowest(fk, jnt(home))
    assert link != 'link1'
    assert z > BOUNDS['floor_z']


@pytest.fixture
def ros():
    rclpy.init()
    yield
    rclpy.shutdown()


def teleop(tool, floor_z, park=None, store='none'):
    key = 'park_positions' if tool == 'none' else f'park_positions_{tool}'
    park = REAL_ARM[key] if park is None else park
    params = [Parameter('robot_description', Parameter.Type.STRING, description(tool)),
              Parameter('tip_link', Parameter.Type.STRING, 'tcp'),
              Parameter('end_effector', Parameter.Type.STRING, tool),
              Parameter('home_positions', Parameter.Type.DOUBLE_ARRAY, HOME),
              Parameter('park_store', Parameter.Type.STRING, str(store)),
              Parameter(key, Parameter.Type.DOUBLE_ARRAY, [float(v) for v in park]),
              Parameter('floor_z', Parameter.Type.DOUBLE, floor_z)]
    params += [Parameter(name, Parameter.Type.DOUBLE_ARRAY, [float(v) for v in value])
               for name, value in BOUNDS.items() if name != 'floor_z']
    return CartesianTeleop(parameter_overrides=params)


@pytest.mark.parametrize('tool', list(TOOLS))
def test_every_shipped_rest_pose_is_refused_under_the_floor(ros, tool):
    node = teleop(tool, BOUNDS['floor_z'])
    try:
        assert node.park_q == []
        z, _ = node.hull.lowest(node.fk_solver, node._to_jnt(
            REAL_ARM['park_positions' if tool == 'none' else f'park_positions_{tool}']))
        assert z < BOUNDS['floor_z'] - PARK_BELOW_FLOOR - 0.04, z
    finally:
        node.destroy_node()


@pytest.mark.parametrize('tool', list(TOOLS))
def test_on_the_table_they_were_set_on_they_stand(ros, tool):
    node = teleop(tool, 0.0)
    try:
        assert len(node.park_q) == 6
    finally:
        node.destroy_node()


def test_a_rest_pose_just_over_the_floor_is_kept(ros):
    """The operator's magnet rest pose of 2026-11-20, set on the real arm."""
    node = teleop('magnet', BOUNDS['floor_z'])
    try:
        assert node._park_under_floor(MAGNET_REST) is None
        z, link = node.hull.lowest(node.fk_solver, node._to_jnt(MAGNET_REST))
        assert BOUNDS['floor_z'] < z < BOUNDS['floor_z'] + 0.02, (z, link)
    finally:
        node.destroy_node()


# --- SET HOME with the magnet, over the raised floor (2026-11-30) -----------

def test_the_straight_line_from_any_turn_of_home_dips_under_the_magnets_rest(ros):
    """
    Why SET HOME refused everywhere once the floor went up (the operator, 2026-11-30).

    PARK's straight line from the shipped HOME into the magnet's rest pose
    takes the magnet's box 3.0 mm lower than the rest pose's lowest corner,
    mid-way, and turning joint 1 moves nothing up or down, so every home
    turned from it dips the same. With the floor at z 0, the line was held
    to 10 mm over it, and its lowest corner (0.076 m) cleared that by 66 mm;
    over the real floor it is held to the rest pose's own 0.079 m. Until
    that date SET HOME refused each of them (PATH_TOO_LOW).
    """
    node = teleop('magnet', BOUNDS['floor_z'], park=MAGNET_REST)
    try:
        for turn in (-1.5, 0.0, 1.5):
            home = [HOME[0] + turn] + HOME[1:]
            breach = node._park_line_breach(MAGNET_REST, home)
            assert 0.002 < breach < 0.004, (turn, breach)
            assert node._home_unusable(home) is None
    finally:
        node.destroy_node()


def test_set_home_takes_the_shipped_home_with_the_magnets_rest_pose(ros, tmp_path):
    node = teleop('magnet', BOUNDS['floor_z'], park=MAGNET_REST,
                  store=tmp_path / 'rest_poses.yaml')
    try:
        Arm(node).feedback(HOME)
        assert node._set_home_here() == HOME_SET
    finally:
        node.destroy_node()


def test_park_from_it_comes_down_no_lower_than_the_rest_pose(ros):
    """The magnet's box never lower than at rest: 0.079 m, 9 mm over the floor."""
    node = teleop('magnet', BOUNDS['floor_z'], park=MAGNET_REST)
    try:
        live = Arm(node)
        live.feedback(HOME)
        live.press(BUTTON_PARK)
        for _ in range(TICKS):
            if node.mode != MODE_PARK:
                break
            live.run(1)
        assert node.mode != MODE_PARK, f'still parking after {TICKS} ticks'
        assert live.sent[-1] == pytest.approx(MAGNET_REST, abs=1e-9)
        z_rest, _ = node.hull.lowest(node.fk_solver, node._to_jnt(MAGNET_REST))
        assert BOUNDS['floor_z'] < z_rest
        lowest = min(node.hull.lowest(node.fk_solver, node._to_jnt(q))[0]
                     for q in live.sent)
        assert lowest >= z_rest - 1e-6, (lowest, z_rest)
    finally:
        node.destroy_node()
