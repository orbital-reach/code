"""
SET HOME (D-044): /arm_teleop/set_home makes where the arm is now HOME's pose.

For what is fitted, checked, saved in park_store beside the rest poses and in
force at once, as SET REST POSE is (test_set_park.py). The checks: the joint
limits; every link inside the walls, since HOME is guarded and could never
reach a home outside them; and PARK's line from the new home into the rest
pose in force, which runs without the guard, as SET REST POSE checks it.

Run against the real arm's HOME and park poses from arm_hardware's config in
the source tree, as test_park.py is.
"""
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import (
    BUTTON_GO_HOME, BUTTON_PARK, GOAL_REACHED, HOME_MOVING, HOME_NO_POSITION,
    HOME_NO_STORE, HOME_NOT_SAVED, HOME_OUTSIDE_LIMITS, HOME_OUTSIDE_WALLS,
    HOME_PATH_TOO_LOW, HOME_RESULTS, HOME_SET, load_park_pose, MODE_HOME,
    MODE_PARK, PARK_LINE_TOLERANCE, PARK_PATH_TOO_LOW, save_park_pose,
)
import pytest
import rclpy
from std_msgs.msg import Empty
from test_park import Arm, HOME, PARK, REAL_ARM, START, TICKS
from test_set_park import description, make
import yaml

# HOME turned about the base. Turning joint1 moves nothing up or down, so
# PARK's line from here stays as clear as from HOME, and the arm stays
# inside the walls: measured 2026-10-20, 0 mm outside, 0 mm too low.
HERE = [HOME[0] + 0.3] + HOME[1:]
# Found by search 2026-10-20: within the limits and inside the walls, but
# PARK's straight line from it into the bare rest pose dips 26 mm too low.
TOO_LOW = [1.482, -2.184, 0.949, 1.135, -0.791, 0.094]


@pytest.fixture(scope='module')
def urdf():
    return description(end_effector='none')


@pytest.fixture(scope='module')
def bounds():
    """
    Return the sim's enclosure, the floor at the table (z 0) these were found on.

    TOO_LOW and the shipped rest pose were found there; the real floor is
    70 mm higher (enclosure.yaml), and TOO_LOW is 37 mm under it. The same
    box, lowered by its floor_z onto the table.
    """
    share = pathlib.Path(get_package_share_directory('arm_description'))
    found = yaml.safe_load((share / 'config' / 'enclosure.yaml').read_text())[
        'cartesian_teleop']['ros__parameters']
    floor = found['floor_z']
    return {name: [v - floor if axis == 2 else v for axis, v in enumerate(value)]
            for name, value in found.items() if name != 'floor_z'}


@pytest.fixture
def ros():
    rclpy.init()
    yield
    rclpy.shutdown()


@pytest.fixture
def store(tmp_path):
    return tmp_path / 'config' / 'arm_station' / 'rest_poses.yaml'


@pytest.fixture
def arm(ros, urdf, bounds, store):
    node = make(urdf, bounds, store, home_positions=HOME, park_positions=PARK)
    live = Arm(node)
    live.answers = []
    node.home_result_pub.publish = lambda msg: live.answers.append(msg.data)
    yield live
    node.destroy_node()


def run_while(live, mode):
    for _ in range(TICKS):
        if live.node.mode != mode:
            return
        live.run(1)
    raise AssertionError(f'still in {mode} after {TICKS} ticks')


# --- SET -------------------------------------------------------------------

def test_set_takes_where_the_arm_is_saves_it_and_answers_set(arm, store):
    arm.feedback(HERE)
    arm.node._on_set_home(Empty())
    assert arm.answers == [HOME_SET]
    assert arm.node.home_q == pytest.approx(HERE)
    assert load_park_pose(store, 'home_positions') == pytest.approx(HERE)


def test_the_rest_poses_in_the_store_are_kept(arm, store):
    save_park_pose(store, 'park_positions_lidar', [0.1] * 6)
    arm.feedback(HERE)
    assert arm.node._set_home_here() == HOME_SET
    assert load_park_pose(store, 'park_positions_lidar') == [0.1] * 6


def set_here_from_start(arm):
    """
    SET HOME at HERE, with the command left at START.

    Open loop, the first reading seeds the command and later ones do not
    move it, so HOME and PARK have the way from START to go.
    """
    arm.feedback(START)
    arm.feedback(HERE)
    assert arm.node._set_home_here() == HOME_SET


def test_home_then_goes_to_the_new_home(arm):
    set_here_from_start(arm)
    arm.press(BUTTON_GO_HOME)
    run_while(arm, MODE_HOME)
    assert arm.sent[-1] == pytest.approx(HERE, abs=1e-9)


def test_park_comes_down_from_the_new_home(arm):
    set_here_from_start(arm)
    arm.press(BUTTON_PARK)
    run_while(arm, MODE_PARK)
    assert any(max(abs(a - b) for a, b in zip(q, HERE)) <= GOAL_REACHED
               for q in arm.sent)
    assert arm.sent[-1] == pytest.approx(PARK, abs=1e-9)


def test_from_rest_home_reaches_the_new_home(arm, urdf, bounds, store):
    """TURN ARM ON's move: a new stack wakes at rest and the station presses HOME."""
    arm.feedback(HERE)
    assert arm.node._set_home_here() == HOME_SET
    node = make(urdf, bounds, store, home_positions=HOME, park_positions=PARK)
    try:
        assert node.home_q == pytest.approx(HERE)
        woken = Arm(node)
        woken.feedback(PARK)
        woken.press(BUTTON_GO_HOME)
        run_while(woken, MODE_HOME)
        assert woken.sent[-1] == pytest.approx(HERE, abs=1e-9)
    finally:
        node.destroy_node()


def test_set_rest_pose_then_checks_from_the_new_home(ros, urdf, bounds, store):
    """The shipped rest pose passes from HOME, and not from TOO_LOW."""
    node = make(urdf, bounds, store, home_positions=HOME)
    try:
        live = Arm(node)
        live.feedback(TOO_LOW)
        assert node._set_home_here() == HOME_SET
        live.feedback(PARK)
        assert node._set_park_here() == PARK_PATH_TOO_LOW
        assert node._park_line_breach(PARK, HOME) <= PARK_LINE_TOLERANCE
    finally:
        node.destroy_node()


def test_the_home_is_saved_under_the_fitted_tools_key(ros, bounds, store):
    lidar = description(end_effector='none', lidar_mount='rplidar_c1')
    lidar_park = [float(v) for v in REAL_ARM['park_positions_lidar']]
    node = make(lidar, bounds, store, end_effector='lidar', home_positions=HOME,
                park_positions=PARK, park_positions_lidar=lidar_park)
    try:
        Arm(node).feedback(HERE)
        assert node._set_home_here() == HOME_SET
        assert load_park_pose(store, 'home_positions_lidar') == pytest.approx(HERE)
        assert load_park_pose(store, 'home_positions') is None
    finally:
        node.destroy_node()


# --- refusals, each changing nothing ----------------------------------------

def refused(arm, store, code):
    assert arm.node._set_home_here() == code
    assert arm.node.home_q == pytest.approx(HOME)
    assert not store.exists()


def test_without_a_store_nothing_is_set(ros, urdf, bounds):
    node = make(urdf, bounds, home_positions=HOME, park_positions=PARK)
    try:
        Arm(node).feedback(HERE)
        assert node._set_home_here() == HOME_NO_STORE
        assert node.home_q == pytest.approx(HOME)
    finally:
        node.destroy_node()


def test_none_is_no_store_as_the_launch_file_passes_it(ros, urdf, bounds):
    node = make(urdf, bounds, 'none', home_positions=HOME, park_positions=PARK)
    try:
        Arm(node).feedback(HERE)
        assert node._set_home_here() == HOME_NO_STORE
    finally:
        node.destroy_node()


def test_a_read_only_store_sets_nothing(ros, urdf, bounds, store):
    """The station's screen arm, as for SET REST POSE (test_set_park.py)."""
    node = make(urdf, bounds, store, read_only=True, home_positions=HOME,
                park_positions=PARK)
    try:
        Arm(node).feedback(HERE)
        assert node._set_home_here() == HOME_NO_STORE
        assert node.home_q == pytest.approx(HOME)
        assert not store.exists()
    finally:
        node.destroy_node()


def test_no_position_yet_is_refused(arm, store):
    refused(arm, store, HOME_NO_POSITION)


def test_an_old_position_is_refused(arm, store):
    arm.feedback(HERE)
    arm.node._feedback_is_stale = lambda: True
    refused(arm, store, HOME_NO_POSITION)


@pytest.mark.parametrize('mode', [MODE_HOME, MODE_PARK])
def test_it_is_refused_while_going_home_or_to_rest(arm, store, mode):
    arm.feedback(HERE)
    arm.node._set_mode(mode)
    refused(arm, store, HOME_MOVING)


def test_a_joint_at_its_limit_is_refused(arm, store):
    lo, _hi = arm.node.limits[1]
    arm.feedback([HERE[0], lo - 0.01] + HERE[2:])
    refused(arm, store, HOME_OUTSIDE_LIMITS)


def test_a_home_outside_the_walls_is_refused(arm, store):
    """
    The rest pose itself: link5 4.4 cm under the floor bound (s13).

    5.4 cm until 2026-11-10, when the body margin went from 2 cm to 1.
    """
    assert arm.node._body_violation(PARK)[0] > 0.04
    arm.feedback(PARK)
    refused(arm, store, HOME_OUTSIDE_WALLS)


def test_a_home_whose_way_down_to_rest_dips_too_low_is_refused(arm, store):
    assert arm.node._body_violation(TOO_LOW)[0] == 0.0
    arm.feedback(TOO_LOW)
    refused(arm, store, HOME_PATH_TOO_LOW)


def test_with_no_rest_pose_only_the_walls_and_limits_count(ros, urdf, bounds, store):
    node = make(urdf, bounds, store, home_positions=HOME)
    try:
        Arm(node).feedback(TOO_LOW)
        assert node._set_home_here() == HOME_SET
    finally:
        node.destroy_node()


def test_a_store_that_cannot_be_written_changes_nothing(ros, urdf, bounds, tmp_path):
    blocker = tmp_path / 'a_file'
    blocker.write_text('')
    node = make(urdf, bounds, blocker / 'rest_poses.yaml', home_positions=HOME,
                park_positions=PARK)
    try:
        Arm(node).feedback(HERE)
        assert node._set_home_here() == HOME_NOT_SAVED
        assert node.home_q == pytest.approx(HOME)
    finally:
        node.destroy_node()


# --- every shipped pose passes the same check --------------------------------

@pytest.mark.parametrize('mappings, end_effector, key', [
    ({'end_effector': 'none'}, None, 'park_positions'),
    ({'end_effector': 'flexible_gripper'}, 'flexible_gripper',
     'park_positions_flexible_gripper'),
    ({'end_effector': 'none', 'lidar_mount': 'rplidar_c1'}, 'lidar',
     'park_positions_lidar'),
    ({'end_effector': 'none', 'magnet_mount': 'adafruit_3872'}, 'magnet',
     'park_positions_magnet'),
])
def test_the_shipped_home_would_be_accepted_with_every_tool(ros, bounds, mappings,
                                                            end_effector, key):
    """The check must not refuse the home the arm already goes to."""
    park = {key: [float(v) for v in REAL_ARM[key]]}
    node = make(description(**mappings), bounds, end_effector=end_effector,
                home_positions=HOME, **park)
    try:
        assert node.park_q == pytest.approx(park[key])
        assert node._home_unusable(HOME) is None
    finally:
        node.destroy_node()


# --- at start ------------------------------------------------------------------

def test_a_saved_home_wins_at_start(ros, urdf, bounds, store):
    save_park_pose(store, 'home_positions', HERE)
    node = make(urdf, bounds, store, home_positions=HOME, park_positions=PARK)
    try:
        assert node.home_q == pytest.approx(HERE)
    finally:
        node.destroy_node()


def test_a_read_only_store_still_gives_its_home(ros, urdf, bounds, store):
    save_park_pose(store, 'home_positions', HERE)
    node = make(urdf, bounds, store, read_only=True, home_positions=HOME,
                park_positions=PARK)
    try:
        assert node.home_q == pytest.approx(HERE)
    finally:
        node.destroy_node()


def test_another_tools_saved_home_is_not_used(ros, urdf, bounds, store):
    save_park_pose(store, 'home_positions_lidar', HERE)
    node = make(urdf, bounds, store, home_positions=HOME, park_positions=PARK)
    try:
        assert node.home_q == pytest.approx(HOME)
    finally:
        node.destroy_node()


@pytest.mark.parametrize('saved', [[0.1] * 5, [0.0, 99.0, 0.0, 0.0, 0.0, 0.0],
                                   PARK, TOO_LOW])
def test_a_saved_home_it_cannot_use_is_ignored_not_fatal(ros, urdf, bounds, store, saved):
    save_park_pose(store, 'home_positions', saved)
    node = make(urdf, bounds, store, home_positions=HOME, park_positions=PARK)
    try:
        assert node.home_q == pytest.approx(HOME)
    finally:
        node.destroy_node()


def test_every_answer_is_one_word():
    assert all(code.isupper() and ' ' not in code for code in HOME_RESULTS)
    assert len(set(HOME_RESULTS)) == len(HOME_RESULTS)
