"""
SCAN, the lidar's automatic scan (D-054).

It stands the arm up, then turns joint 5 in steps and holds still at each.
What matters, in order: it only ever happens with the lidar on the flange;
every pose it commands stays inside the body guard; it HOLDS at each stop
long enough for the cloud builder (whose rule is 0.5 s still); and it stops
the moment it is told to. Run against the shipped enclosure and the lidar
setup's own description, as test_park.py runs against the real arm's poses.
"""
import math
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import (
    BODY_TOLERANCE, BUTTON_HALT, BUTTON_LIDAR_SCAN, CartesianTeleop,
    MODE_CARTESIAN, MODE_SCAN, NUM_AXES, SCAN_BEND, SCAN_BEND_JOINTS,
    SCAN_END, SCAN_FROM, SCAN_HOLD_S, SCAN_INTO_ITSELF, SCAN_JOINT,
    SCAN_MOVING, SCAN_NO_LIDAR, SCAN_OUTSIDE_WALLS, SCAN_SETTLE_S,
    SCAN_STARTED, SCAN_STEP, SCAN_STOPPED, SCAN_TO, SCAN_TWIST_JOINT,
    SCAN_TWIST_STEP, TICK_RATE_HZ,
)
import pytest
import rclpy
from rclpy.parameter import Parameter
from sensor_msgs.msg import JointState, Joy
import xacro
import yaml

NUM_BUTTONS = 23
# Somewhere inside the guard and away from the scan's pose, so the way up has
# work to do. Joint 1 and joint 6 off zero, so keeping them is visible.
START = [0.3, -0.2, -0.9, -0.5, 0.2, 0.4]
# The operator's HOME with the lidar (rest_poses.yaml on the station,
# 2026-12-04): with the wrist camera's plate on, joint 6 there touches the
# plate or the flashlight somewhere in the sweep (docs/lidar.md s22).
LIDAR_HOME = [0.0628, 0.0981, -1.2716, 0.3252, 0.0183, -0.6948]
TICKS = 20000
HOLD_TICKS = int(SCAN_HOLD_S * TICK_RATE_HZ)


def description(lidar, plate=False):
    """Return the arm, with the lidar or not; `plate` adds the station's camera plate."""
    share = pathlib.Path(get_package_share_directory('arm_description'))
    mappings = {'robot_model': 'mycobot_280', 'end_effector': 'none',
                'camera_mount': 'none'}
    if lidar:
        mappings['lidar_mount'] = 'rplidar_c1'
    if plate:
        mappings['wrist_camera'] = 'arducam_flange'
    return xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                              mappings=mappings).toxml()


@pytest.fixture(scope='module')
def bounds():
    share = pathlib.Path(get_package_share_directory('arm_description'))
    return yaml.safe_load((share / 'config' / 'enclosure.yaml').read_text())[
        'cartesian_teleop']['ros__parameters']


class Arm:
    """A live CartesianTeleop with a perfect plant, recording every tick."""

    def __init__(self, node):
        self.node = node
        self.sent = []
        self.progress = []
        self.results = []     # every scan_result word
        self.ticks = []       # per tick: the pose sent, or None
        node.traj_pub.publish = lambda msg: self.sent.append(
            list(msg.points[0].positions))
        node.scan_progress_pub.publish = lambda msg: self.progress.append(msg.data)
        node.scan_result_pub.publish = lambda msg: self.results.append(msg.data)

    def joy(self, buttons=()):
        msg = Joy()
        msg.header.stamp = self.node.get_clock().now().to_msg()
        msg.axes = [0.0] * NUM_AXES
        msg.buttons = [0] * NUM_BUTTONS
        for index in buttons:
            msg.buttons[index] = 1
        self.node._on_joy(msg)

    def press(self, *buttons):
        self.joy(buttons)
        self.joy()

    def feedback(self, q):
        msg = JointState()
        msg.name = list(self.node.joint_names)
        msg.position = [float(v) for v in q]
        self.node._on_joint_states(msg)

    def run(self, ticks=1, plant=None):
        for _ in range(ticks):
            before = len(self.sent)
            self.joy()
            self.feedback(plant(self.node.q_cmd) if plant else self.node.q_cmd)
            self.node._tick()
            self.ticks.append(self.sent[-1] if len(self.sent) > before else None)

    def run_while_scanning(self, plant=None):
        for _ in range(TICKS):
            if self.node.mode != MODE_SCAN:
                return
            self.run(1, plant)
        raise AssertionError(f'still scanning after {TICKS} ticks')


def make(urdf, bounds, end_effector, **overrides):
    params = [Parameter('robot_description', Parameter.Type.STRING, urdf),
              Parameter('end_effector', Parameter.Type.STRING, end_effector)]
    merged = dict(bounds)
    merged.update(overrides)
    params += [Parameter(name, Parameter.Type.DOUBLE_ARRAY,
                         [float(v) for v in value])
               for name, value in merged.items() if name != 'floor_z']
    return CartesianTeleop(parameter_overrides=params)


@pytest.fixture
def ros():
    rclpy.init()
    yield
    rclpy.shutdown()


def _arm(urdf, bounds, end_effector='lidar', start=START, **overrides):
    node = make(urdf, bounds, end_effector, **overrides)
    live = Arm(node)
    live.feedback(start)
    live.run(1)
    live.sent.clear()
    live.ticks.clear()
    return live


@pytest.fixture(scope='module')
def lidar_urdf():
    return description(lidar=True)


@pytest.fixture
def arm(ros, lidar_urdf, bounds):
    live = _arm(lidar_urdf, bounds)
    yield live
    live.node.destroy_node()


def _index(arm, name):
    return arm.node.joint_names.index(name)


def _held_stops(arm):
    """(pose, ticks held) for every run of ticks that sent nothing, after a send."""
    out, last, quiet = [], None, 0
    for sent in arm.ticks:
        if sent is None:
            quiet += 1
            continue
        if last is not None and quiet:
            out.append((last, quiet))
        last, quiet = sent, 0
    if last is not None and quiet:
        out.append((last, quiet))
    return out


def test_a_scan_stands_up_sweeps_joint_5_and_ends_with_the_head_forward(arm):
    arm.press(BUTTON_LIDAR_SCAN)
    assert arm.node.mode == MODE_SCAN
    arm.run_while_scanning()
    assert arm.node.mode == MODE_CARTESIAN
    k = _index(arm, SCAN_JOINT)
    end = arm.sent[-1]
    assert end[k] == pytest.approx(SCAN_END, abs=1e-9)
    for name, value in zip(SCAN_BEND_JOINTS, SCAN_BEND):
        assert end[_index(arm, name)] == pytest.approx(value, abs=1e-9)
    # Joint 1 is never touched, and joint 6 not where the scan is clear as
    # it is, as it is on this arm, without the wrist camera's plate.
    for name in ('joint1', 'joint6'):
        i = _index(arm, name)
        assert {round(q[i], 12) for q in arm.sent} == {round(START[i], 12)}


def test_it_holds_still_at_every_stop_long_enough_to_scan(arm):
    arm.press(BUTTON_LIDAR_SCAN)
    arm.run_while_scanning()
    k = _index(arm, SCAN_JOINT)
    held = [(q[k], ticks) for q, ticks in _held_stops(arm) if ticks > 5]
    count = int(round((SCAN_TO - SCAN_FROM) / SCAN_STEP)) + 1
    assert len(held) == count, len(held)
    expected = [SCAN_FROM + i * SCAN_STEP for i in range(count)]
    assert [a for a, _ in held] == pytest.approx(expected, abs=1e-9)
    # A perfect plant settles at once, so each hold is exactly the hold.
    assert {ticks for _, ticks in held} == {HOLD_TICKS}, held
    # 0.5 s is cloud_builder's still_s: a hold shorter keeps no scan at all.
    assert SCAN_HOLD_S > 0.5


def test_every_command_stays_inside_the_body_guard(arm):
    assert arm.node._body_violation(START)[0] == 0.0
    arm.press(BUTTON_LIDAR_SCAN)
    arm.run_while_scanning()
    assert len(arm.sent) > 100
    worst = max(arm.node._body_violation(q)[0] for q in arm.sent)
    assert worst == 0.0, worst


def test_progress_runs_from_nothing_to_all_of_it(arm):
    arm.press(BUTTON_LIDAR_SCAN)
    arm.run_while_scanning()
    assert arm.progress[0] == 0.0
    assert arm.progress[-1] == pytest.approx(1.0)
    assert arm.progress == sorted(arm.progress)


def test_a_second_press_stops_it_where_it_is(arm):
    arm.press(BUTTON_LIDAR_SCAN)
    arm.run(400)
    assert arm.node.mode == MODE_SCAN
    arm.press(BUTTON_LIDAR_SCAN)
    assert arm.node.mode == MODE_CARTESIAN
    sent = len(arm.sent)
    arm.run(200)
    assert len(arm.sent) == sent, 'it kept moving after it was stopped'


def test_tab_stops_it_for_joint_edit(arm):
    from arm_teleop.cartesian_teleop import BUTTON_JOINT_EDIT, MODE_JOINT_EDIT
    arm.press(BUTTON_LIDAR_SCAN)
    arm.run(400)
    arm.press(BUTTON_JOINT_EDIT)
    assert arm.node.mode == MODE_JOINT_EDIT
    sent = len(arm.sent)
    arm.run(200)
    assert len(arm.sent) == sent, 'the scan went on in joint edit'


def test_halt_pauses_it_and_releasing_carries_on(arm):
    arm.press(BUTTON_LIDAR_SCAN)
    arm.run(400)
    arm.press(BUTTON_HALT)
    sent = len(arm.sent)
    arm.run(300)
    assert len(arm.sent) == sent, 'it moved while halted'
    assert arm.node.mode == MODE_SCAN
    arm.press(BUTTON_HALT)
    arm.run_while_scanning()
    assert arm.sent[-1][_index(arm, SCAN_JOINT)] == pytest.approx(SCAN_END)


def test_a_slow_arm_is_waited_for_before_the_hold_starts(arm):
    """A real servo trails its command; the hold counts from when it arrives."""
    lag = 2 * math.radians(1.0)
    k = _index(arm, SCAN_JOINT)

    def trailing(q):
        q = list(q)
        if arm.node.scan_phase is not None and arm.node.scan_index > 0:
            q[k] -= lag       # always short of the command: never settles
        return q

    arm.press(BUTTON_LIDAR_SCAN)
    for _ in range(TICKS):
        if arm.node.scan_index >= 3 or arm.node.mode != MODE_SCAN:
            break
        arm.run(1, trailing)
    held = [ticks for _, ticks in _held_stops(arm) if ticks > 5]
    # From the second stop on, the arm never settles, so each wait is the
    # settle limit and then the hold.
    assert held[1] >= int(SCAN_SETTLE_S * TICK_RATE_HZ) + HOLD_TICKS - 2, held


def test_without_the_lidar_there_is_no_scan(ros, bounds):
    live = _arm(description(lidar=False), bounds, end_effector='none')
    try:
        live.press(BUTTON_LIDAR_SCAN)
        assert live.node.mode == MODE_CARTESIAN
        assert live.results == [SCAN_NO_LIDAR]
        live.run(100)
        assert live.sent == []
    finally:
        live.node.destroy_node()


def test_a_scan_that_would_leave_the_enclosure_refuses_before_moving(
        ros, lidar_urdf, bounds):
    """A ceiling the stops do not fit under: refused, not stopped halfway."""
    low = list(bounds['body_bounds_max'])
    low[2] = 0.38
    live = _arm(lidar_urdf, bounds, body_bounds_max=low)
    try:
        assert live.node._body_violation(START)[0] == 0.0
        live.press(BUTTON_LIDAR_SCAN)
        # Its joint 6 is searched for over a few ticks first: no angle fits.
        live.run_while_scanning()
        assert live.node.mode == MODE_CARTESIAN
        assert live.results == [SCAN_OUTSIDE_WALLS]
        live.run(100)
        assert live.sent == []
    finally:
        live.node.destroy_node()


def test_a_scan_that_starts_says_so(arm):
    arm.press(BUTTON_LIDAR_SCAN)
    arm.run_while_scanning()
    assert arm.results == [SCAN_STARTED]


def test_a_scan_the_guard_ends_partway_says_it_stopped(arm):
    """The walk's own guard, refusing a step once the sweep is under way."""
    arm.press(BUTTON_LIDAR_SCAN)
    for _ in range(TICKS):
        if arm.node.scan_phase == SCAN_MOVING and arm.node.scan_index > 2:
            break
        arm.run(1)
    assert arm.node.mode == MODE_SCAN
    arm.node.scan_valid = lambda q: False
    arm.run(1)
    assert arm.node.mode == MODE_CARTESIAN
    assert arm.results == [SCAN_STARTED, SCAN_STOPPED]


@pytest.fixture(scope='module')
def plated_urdf():
    return description(lidar=True, plate=True)


@pytest.fixture
def plated(ros, plated_urdf, bounds):
    live = _arm(plated_urdf, bounds, start=LIDAR_HOME)
    yield live
    live.node.destroy_node()


def _touches(node, stops):
    """Return the first pose a SCAN with `stops` may not pass, as (word, why), or None."""
    for pose in node._scan_checks(stops):
        unusable = node._scan_pose_unusable(pose)
        if unusable:
            return unusable
    return None


def test_with_the_cameras_plate_joint_6_turns_for_the_scan_and_back(plated):
    """
    2026-12-04: every press of SCAN was refused on the station's arm.

    With joint 6 as the operator's HOME has it, the sweep puts link3 or
    link4 into the plate's or the flashlight's box. Now the scan turns
    joint 6 to the nearest angle where it is clear, sweeps, and turns it
    back.
    """
    node = plated.node
    t = _index(plated, SCAN_TWIST_JOINT)
    k = _index(plated, SCAN_JOINT)
    word, why = _touches(node, node._scan_stops(LIDAR_HOME))
    assert word == SCAN_INTO_ITSELF, why
    plated.press(BUTTON_LIDAR_SCAN)
    plated.run_while_scanning()
    assert plated.results == [SCAN_STARTED]
    assert node.mode == MODE_CARTESIAN
    held = [q for q, ticks in _held_stops(plated) if ticks > 5]
    count = int(round((SCAN_TO - SCAN_FROM) / SCAN_STEP)) + 1
    assert len(held) == count, len(held)
    twists = {round(q[t], 9) for q in held}
    assert len(twists) == 1, twists
    twist = twists.pop()
    steps = (twist - LIDAR_HOME[t]) / SCAN_TWIST_STEP
    assert abs(steps) >= 1 and steps == pytest.approx(round(steps), abs=1e-6), steps
    # The nearest that clears: every angle nearer, either way, touches.
    for nearer in range(1, int(round(abs(steps)))):
        for sign in (1, -1):
            angle = LIDAR_HOME[t] + sign * nearer * SCAN_TWIST_STEP
            assert _touches(node, node._scan_stops(LIDAR_HOME, angle)), angle
    # Ends with the head forward and joint 6 where it began.
    assert plated.sent[-1][k] == pytest.approx(SCAN_END, abs=1e-9)
    assert plated.sent[-1][t] == pytest.approx(LIDAR_HOME[t], abs=1e-9)


def test_with_the_cameras_plate_every_command_stays_out_of_the_arm_and_the_walls(plated):
    plated.press(BUTTON_LIDAR_SCAN)
    plated.run_while_scanning()
    assert plated.results == [SCAN_STARTED]
    assert len(plated.sent) > 100
    walls = max(plated.node._guard(q)[0][0] for q in plated.sent)
    itself = max(plated.node._guard(q)[1][0] for q in plated.sent)
    assert walls <= BODY_TOLERANCE, walls
    assert itself <= BODY_TOLERANCE, itself


def test_with_the_cameras_plate_a_second_scan_starts_from_where_the_first_ended(plated):
    plated.press(BUTTON_LIDAR_SCAN)
    plated.run_while_scanning()
    plated.press(BUTTON_LIDAR_SCAN)
    plated.run_while_scanning()
    assert plated.results == [SCAN_STARTED, SCAN_STARTED]
