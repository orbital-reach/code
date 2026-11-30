"""
SET REST POSE (D-035): /arm_teleop/set_park makes where the arm is now PARK's pose.

For what is fitted, checked, saved in park_store and in force at once. The
check: the joint limits, and not deeper under the floor than the arm can lie.
Until 2026-11-30 also that the straight line from HOME takes no part of the
arm lower than both the rest pose and PARK_TABLE_CLEARANCE; PARK plans its way
down instead now when it would. Whether the arm stays put at rest when its
power is cut is the operator's call, and not checked.

Run against the real arm's HOME and park poses from arm_hardware's config in
the source tree, as test_park.py is.
"""
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import (
    BODY_TOLERANCE, BUTTON_PARK, CartesianTeleop, load_park_pose, MODE_HOME,
    MODE_PARK, PARK_LINE_TOLERANCE, PARK_MOVING,
    PARK_NO_POSITION, PARK_NO_STORE, PARK_NOT_SAVED, PARK_OUTSIDE_LIMITS,
    PARK_RESULTS, PARK_SET, save_park_pose,
)
import pytest
import rclpy
from rclpy.parameter import Parameter
from std_msgs.msg import Empty
from test_park import Arm, HOME, PARK, REAL_ARM, START, TICKS
import xacro
import yaml

# Somewhere the operator might have jogged to: the bare park pose turned
# about the base. Turning joint1 moves nothing up or down, so PARK's line
# from HOME stays as clear as the shipped pose's.
HERE = [PARK[0] + 0.3] + PARK[1:]
# Found by search 2026-10-13: at rest its lowest corner is 51 mm up, but the
# straight line from HOME swings 37 mm below that and below 10 mm.
# joint6 turned half a turn (3.084 - pi) on 2026-11-18, for its -135 .. +45
# limit; the two asserts in the test below still hold it to the same job.
TOO_LOW = [1.648, 1.51, 2.497, 0.897, -1.415, -0.0576]


@pytest.fixture(scope='module')
def urdf():
    return description(end_effector='none')


@pytest.fixture(scope='module')
def bounds():
    share = pathlib.Path(get_package_share_directory('arm_description'))
    return yaml.safe_load((share / 'config' / 'enclosure.yaml').read_text())[
        'cartesian_teleop']['ros__parameters']


@pytest.fixture
def ros():
    rclpy.init()
    yield
    rclpy.shutdown()


def make(urdf, bounds, store=None, end_effector=None, read_only=None, **arrays):
    params = [Parameter('robot_description', Parameter.Type.STRING, urdf)]
    if store is not None:
        params.append(Parameter('park_store', Parameter.Type.STRING, str(store)))
    if read_only is not None:
        params.append(Parameter('park_store_read_only', Parameter.Type.BOOL, read_only))
    if end_effector is not None:
        params.append(Parameter('end_effector', Parameter.Type.STRING, end_effector))
    params += [Parameter(name, Parameter.Type.DOUBLE_ARRAY, [float(v) for v in value])
               for name, value in bounds.items() if name != 'floor_z']
    params += [Parameter(name, Parameter.Type.DOUBLE_ARRAY, [float(v) for v in value])
               for name, value in arrays.items()]
    return CartesianTeleop(parameter_overrides=params)


@pytest.fixture
def store(tmp_path):
    return tmp_path / 'config' / 'arm_station' / 'rest_poses.yaml'


@pytest.fixture
def arm(ros, urdf, bounds, store):
    node = make(urdf, bounds, store, home_positions=HOME, park_positions=PARK)
    live = Arm(node)
    live.answers = []
    node.park_result_pub.publish = lambda msg: live.answers.append(msg.data)
    live.parks = []
    node.park_pub.publish = lambda msg: live.parks.append(
        (list(msg.name), list(msg.position)))
    yield live
    node.destroy_node()


def description(**mappings):
    share = pathlib.Path(get_package_share_directory('arm_description'))
    return xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                              mappings={'robot_model': 'mycobot_280', **mappings}).toxml()


# --- the store -------------------------------------------------------------

def test_the_store_is_a_parameter_file_like_the_arms_own(store):
    save_park_pose(store, 'park_positions_lidar', [0.1] * 6)
    data = yaml.safe_load(store.read_text())
    assert data == {'cartesian_teleop': {'ros__parameters': {
        'park_positions_lidar': [0.1] * 6}}}


def test_saving_one_tool_keeps_the_others(store):
    save_park_pose(store, 'park_positions', [0.1] * 6)
    save_park_pose(store, 'park_positions_lidar', [0.2] * 6)
    assert load_park_pose(store, 'park_positions') == [0.1] * 6
    assert load_park_pose(store, 'park_positions_lidar') == [0.2] * 6


@pytest.mark.parametrize('text', ['', ': not yaml: [', 'cartesian_teleop: 3',
                                  'cartesian_teleop:\n  ros__parameters:\n'
                                  '    park_positions: [a, b]\n'])
def test_a_bad_store_is_no_pose_never_an_error(store, text):
    store.parent.mkdir(parents=True)
    store.write_text(text)
    assert load_park_pose(store, 'park_positions') is None


def test_no_store_file_is_no_pose(store):
    assert load_park_pose(store, 'park_positions') is None


# --- SET -------------------------------------------------------------------

def test_set_takes_where_the_arm_is_saves_it_and_answers_set(arm, store):
    arm.feedback(HERE)
    arm.node._on_set_park(Empty())
    assert arm.answers == [PARK_SET]
    assert arm.node.park_q == pytest.approx(HERE)
    assert load_park_pose(store, 'park_positions') == pytest.approx(HERE)


def test_the_new_pose_is_published_by_joint_name(arm):
    arm.feedback(HERE)
    arm.node._on_set_park(Empty())
    names, positions = arm.parks[-1]
    assert names == list(arm.node.joint_names)
    assert positions == pytest.approx(HERE)


def test_park_then_goes_to_the_new_pose(arm):
    arm.feedback(HERE)
    assert arm.node._set_park_here() == PARK_SET
    arm.feedback(START)
    arm.press(BUTTON_PARK)
    arm.run_while_parking()
    assert arm.sent[-1] == pytest.approx(HERE, abs=1e-9)


def test_the_pose_is_saved_under_the_fitted_tools_key(ros, bounds, store):
    lidar = description(end_effector='none', lidar_mount='rplidar_c1')
    lidar_park = [float(v) for v in REAL_ARM['park_positions_lidar']]
    node = make(lidar, bounds, store, end_effector='lidar', home_positions=HOME,
                park_positions=PARK, park_positions_lidar=lidar_park)
    try:
        Arm(node).feedback(lidar_park)
        assert node._set_park_here() == PARK_SET
        assert load_park_pose(store, 'park_positions_lidar') == pytest.approx(lidar_park)
        assert load_park_pose(store, 'park_positions') is None
    finally:
        node.destroy_node()


# --- refusals, each changing nothing ----------------------------------------

def refused(arm, store, code):
    assert arm.node._set_park_here() == code
    assert arm.node.park_q == pytest.approx(PARK)
    assert not store.exists()


def test_without_a_store_nothing_is_set(ros, urdf, bounds):
    node = make(urdf, bounds, home_positions=HOME, park_positions=PARK)
    try:
        Arm(node).feedback(HERE)
        assert node._set_park_here() == PARK_NO_STORE
        assert node.park_q == pytest.approx(PARK)
    finally:
        node.destroy_node()


def test_none_is_no_store_as_the_launch_file_passes_it(ros, urdf, bounds):
    node = make(urdf, bounds, 'none', home_positions=HOME, park_positions=PARK)
    try:
        Arm(node).feedback(HERE)
        assert node._set_park_here() == PARK_NO_STORE
    finally:
        node.destroy_node()


def test_a_read_only_store_sets_nothing(ros, urdf, bounds, store):
    """
    The station's screen arm: a pose set on it never becomes the real one's.

    robot.launch.xml makes the store read only off the real arm (D-035).
    """
    node = make(urdf, bounds, store, read_only=True, home_positions=HOME,
                park_positions=PARK)
    try:
        Arm(node).feedback(HERE)
        assert node._set_park_here() == PARK_NO_STORE
        assert node.park_q == pytest.approx(PARK)
        assert not store.exists()
    finally:
        node.destroy_node()


def test_no_position_yet_is_refused(arm, store):
    refused(arm, store, PARK_NO_POSITION)


def test_an_old_position_is_refused(arm, store):
    arm.feedback(HERE)
    arm.node._feedback_is_stale = lambda: True
    refused(arm, store, PARK_NO_POSITION)


def test_it_is_refused_while_going_home(arm, store):
    arm.feedback(HERE)
    arm.node._set_mode(MODE_HOME)
    refused(arm, store, PARK_MOVING)


def test_a_joint_at_its_limit_is_refused(arm, store):
    lo, _hi = arm.node.limits[1]
    arm.feedback([HERE[0], lo - 0.01] + HERE[2:])
    refused(arm, store, PARK_OUTSIDE_LIMITS)


def test_a_rest_pose_the_line_from_home_dips_into_is_set_and_parked_in(arm, store):
    """Refused as PATH_TOO_LOW until 2026-11-30: PARK plans its way down to it now."""
    arm.feedback(TOO_LOW)
    assert arm.node.hull.lowest(arm.node.fk_solver, arm.node._to_jnt(TOO_LOW))[0] > 0.04
    assert arm.node._park_line_breach(TOO_LOW) > 0.03
    assert arm.node._set_park_here() == PARK_SET
    assert load_park_pose(store, 'park_positions') == pytest.approx(TOO_LOW)
    # From the rest pose itself: HOME first, then the way down.
    arm.press(BUTTON_PARK)
    for _ in range(TICKS):
        if arm.node.mode != MODE_PARK:
            break
        arm.run(1)
    assert arm.node.mode != MODE_PARK, f'still parking after {TICKS} ticks'
    assert any(q == pytest.approx(HOME, abs=1e-9) for q in arm.sent)
    assert arm.sent[-1] == pytest.approx(TOO_LOW, abs=1e-9)
    limit = arm.node._body_violation(TOO_LOW)[0] + BODY_TOLERANCE
    assert max(arm.node._body_violation(q)[0] for q in arm.sent) <= limit


def test_a_store_that_cannot_be_written_changes_nothing(ros, urdf, bounds, tmp_path):
    blocker = tmp_path / 'a_file'
    blocker.write_text('')
    node = make(urdf, bounds, blocker / 'rest_poses.yaml', home_positions=HOME,
                park_positions=PARK)
    try:
        Arm(node).feedback(HERE)
        assert node._set_park_here() == PARK_NOT_SAVED
        assert node.park_q == pytest.approx(PARK)
    finally:
        node.destroy_node()


# --- every shipped pose passes the same check --------------------------------

@pytest.mark.parametrize('mappings, key', [
    ({'end_effector': 'none'}, 'park_positions'),
    ({'end_effector': 'flexible_gripper'}, 'park_positions_flexible_gripper'),
    ({'end_effector': 'none', 'lidar_mount': 'rplidar_c1'}, 'park_positions_lidar'),
])
def test_every_shipped_rest_pose_would_be_accepted(ros, bounds, mappings, key):
    """The check must not refuse a pose the arm already parks in."""
    node = make(description(**mappings), bounds, home_positions=HOME, park_positions=PARK)
    try:
        assert node._park_line_breach([float(v) for v in REAL_ARM[key]]) <= PARK_LINE_TOLERANCE
    finally:
        node.destroy_node()


# --- at start ------------------------------------------------------------------

def test_a_saved_pose_wins_at_start(ros, urdf, bounds, store):
    save_park_pose(store, 'park_positions', HERE)
    node = make(urdf, bounds, store, home_positions=HOME, park_positions=PARK)
    try:
        assert node.park_q == pytest.approx(HERE)
    finally:
        node.destroy_node()


def test_a_read_only_store_still_gives_its_pose(ros, urdf, bounds, store):
    """Its PARK still goes where the real arm's would (2026-11-02)."""
    save_park_pose(store, 'park_positions', HERE)
    node = make(urdf, bounds, store, read_only=True, home_positions=HOME,
                park_positions=PARK)
    try:
        assert node.park_q == pytest.approx(HERE)
    finally:
        node.destroy_node()


@pytest.mark.parametrize('saved', [[0.1] * 5, [0.0, 99.0, 0.0, 0.0, 0.0, 0.0]])
def test_a_saved_pose_it_cannot_use_is_ignored_not_fatal(ros, urdf, bounds, store, saved):
    save_park_pose(store, 'park_positions', saved)
    node = make(urdf, bounds, store, home_positions=HOME, park_positions=PARK)
    try:
        assert node.park_q == pytest.approx(PARK)
    finally:
        node.destroy_node()


def test_every_answer_is_one_word():
    assert all(code.isupper() and ' ' not in code for code in PARK_RESULTS)
    assert len(set(PARK_RESULTS)) == len(PARK_RESULTS)
