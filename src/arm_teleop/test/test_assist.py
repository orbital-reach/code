"""
Assisted mode in cartesian_teleop (D-053, assist.py, docs/assisted-mode.md).

The pieces on their own (the leg's stepping, the waypoint bookkeeping, the
jaws' turn), then a live CartesianTeleop on the station's own description
(flexible gripper, the real arm camera, tcp, the enclosure on) with
Block Tower Training's things where the twin reports them, and a perfect
plant: the plan in, button 3, the stick forward, the confirm.
"""
import dataclasses
import math
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_interfaces.msg import AssistPlan, AssistWaypoint, SceneObject, SceneObjects
from arm_teleop import assist
from arm_teleop.cartesian_teleop import (
    ASSIST_CLOSE_ENOUGH, ASSIST_LOOK_WAIT_S, AXIS_ASSIST, AXIS_ASSIST_SIDE, AXIS_ASSIST_UP,
    BODY_SKIN, BUTTON_ASSIST_CONFIRM, BUTTON_ASSIST_LOOK, BUTTON_ASSIST_NEXT,
    BUTTON_ASSIST_PREV, BUTTON_ASSIST_TOGGLE, CartesianTeleop, MODE_ASSIST, MODE_HEAD,
    NUM_AXES,
)
import numpy as np
import pytest
import rclpy
from rclpy.parameter import Parameter
from sensor_msgs.msg import JointState, Joy
from std_msgs.msg import String
import xacro
import yaml

SHARE = pathlib.Path(get_package_share_directory('arm_description'))
# Every button the /joy contract has: 22 was written before the lidar's
# scan (22) and LOOK AROUND (23) were appended.
NUM_BUTTONS = yaml.safe_load((pathlib.Path(get_package_share_directory('arm_teleop'))
                              / 'config' / 'joy_contract.yaml').read_text())['num_buttons']
# The screen arm's start pose (initial_positions.yaml).
START = [yaml.safe_load((SHARE / 'config' / 'mycobot_280' / 'initial_positions.yaml')
                        .read_text())['initial_positions'][f'joint{i}'] for i in range(1, 7)]
TICKS = 3000

# Block Tower Training as the twin reported it on 2026-10-29 (docs/assisted-mode.md s1),
# on the table at base_link's 0 (`bounds`, below). Since 2026-11-30 the floor
# is 70 mm up and the scene moved (block_stacking.yaml): RAISED_SCENE, at the end.
SCENE = [
    ('red_block', 'object', 'box', (0.190, 0.060, 0.050), (0.03, 0.03, 0.03)),
    ('green_block', 'object', 'box', (0.150, 0.130, 0.050), (0.03, 0.03, 0.03)),
    ('blue_block', 'object', 'box', (0.080, 0.180, 0.050), (0.03, 0.03, 0.03)),
    ('pad', 'place', 'cylinder', (0.170, -0.110, 0.018), (0.07, 0.07, 0.035)),
    ('pedestal_red', 'place', 'cylinder', (0.190, 0.060, 0.018), (0.044, 0.044, 0.035)),
]


# --- the pieces -------------------------------------------------------------

def test_a_step_along_a_leg_keeps_every_joint_within_its_ceiling():
    leg = assist.Leg(path=[np.zeros(2), np.array([0.1, 0.0]), np.array([0.1, 0.3])], waypoint_id=1)
    ceilings = [0.01, 0.02]
    seen = [leg.at(0.0)]
    while not leg.arrived:
        seen.append(assist.advance(leg, +1.0, ceilings))
    steps = np.abs(np.diff(np.array(seen), axis=0))
    assert (steps <= np.array(ceilings) + 1e-12).all()
    assert seen[-1] == pytest.approx([0.1, 0.3])
    assert len(seen) - 1 == 10 + 15                    # 0.1/0.01 then 0.3/0.02
    while leg.s > 0:
        assist.advance(leg, -1.0, ceilings)
    assert leg.at(leg.s) == pytest.approx([0.0, 0.0]) and leg.progress == 0.0


def test_forward_stops_at_the_waypoint_and_back_at_the_start():
    leg = assist.Leg(path=[np.zeros(1), np.ones(1)], waypoint_id=1)
    for _ in range(50):
        assist.advance(leg, +1.0, [0.3])
    assert leg.arrived and leg.at(leg.s) == pytest.approx([1.0])
    for _ in range(50):
        assist.advance(leg, -1.0, [0.3])
    assert leg.s == 0.0


def plan_of(*actions):
    return [assist.Waypoint(i + 1, obj, act) for i, (obj, act) in enumerate(actions)]


def test_the_current_waypoint_follows_its_id_through_a_reorder():
    seq = assist.Sequencer()
    seq.set_plan(plan_of(('a', 'move_to'), ('b', 'pick_up'), ('c', 'put_down')))
    assert seq.target == 0
    seq.step(+1)
    assert seq.current.object == 'b'
    seq.set_plan([seq.plan[2], seq.plan[1], seq.plan[0]])
    assert seq.current.object == 'b' and seq.target == 1


def test_a_confirm_moves_on_and_says_what_the_jaws_do():
    seq = assist.Sequencer()
    seq.set_plan(plan_of(('a', 'move_to'), ('b', 'pick_up'), ('c', 'put_down')))
    assert seq.confirm() is None and seq.current.object == 'b'
    assert seq.confirm() == assist.GRIP_CLOSE and seq.held == 'b'
    assert seq.confirm() == assist.GRIP_OPEN and seq.held == ''
    assert seq.done and seq.current is None
    assert seq.statuses() == [assist.STATUS_REACHED] * 3


def test_previous_and_next_stop_at_the_ends():
    seq = assist.Sequencer()
    seq.set_plan(plan_of(('a', 'move_to'), ('b', 'move_to')))
    assert not seq.step(-1) and seq.target == 0
    assert seq.step(+1) and not seq.step(+1) and seq.target == 1


def test_a_removed_waypoint_takes_its_status_with_it():
    seq = assist.Sequencer()
    seq.set_plan(plan_of(('a', 'move_to'), ('b', 'move_to')))
    seq.confirm()
    seq.unreachable[2] = 'far'
    seq.set_plan(seq.plan[1:])
    assert seq.reached == set() and seq.unreachable == {2: 'far'}


def test_pointing_down_is_tcp_z_to_the_floor_and_the_jaws_turn_to_a_face():
    rot = assist.down_rotation(0.3)
    assert [rot.UnitZ()[i] for i in range(3)] == pytest.approx([0.0, 0.0, -1.0])
    assert math.atan2(rot.UnitX()[1], rot.UnitX()[0]) == pytest.approx(0.3)
    assert np.linalg.det(np.array([[rot[i, j] for j in range(3)] for i in range(3)])) \
        == pytest.approx(1.0)
    box = assist.Thing('b', 'object', 0, 0, 0, 0.1, 0.03, 0.03, 0.03)
    assert assist.choose_theta(1.6, box) == pytest.approx(0.1 + math.pi / 2)
    can = assist.Thing('c', 'object', 0, 0, 0, 0.1, 0.03, 0.03, 0.03, 'cylinder')
    assert assist.choose_theta(1.6, can) == 1.6


# --- a live node --------------------------------------------------------------

@pytest.fixture(scope='module')
def urdf():
    return xacro.process_file(str(SHARE / 'urdf' / 'arm.urdf.xacro'), mappings={
        'robot_model': 'mycobot_280', 'end_effector': 'flexible_gripper',
        'camera_mount': 'none', 'wrist_camera': 'arducam_flange'}).toxml()


@pytest.fixture(scope='module')
def shipped_bounds():
    return yaml.safe_load((SHARE / 'config' / 'enclosure.yaml').read_text())[
        'cartesian_teleop']['ros__parameters']


@pytest.fixture(scope='module')
def bounds(shipped_bounds):
    """
    Return the enclosure lowered by its floor_z onto the table, at base_link's 0.

    Where this file's scenes and numbers were worked out. The floor is 70 mm
    up since 2026-11-30 (enclosure.yaml); the raised floor's own test is at
    the end of the file.
    """
    floor = shipped_bounds['floor_z']
    return {name: [v - floor if axis == 2 else v for axis, v in enumerate(value)]
            for name, value in shipped_bounds.items() if name != 'floor_z'}


@pytest.fixture
def ros():
    rclpy.init()
    yield
    rclpy.shutdown()


class Arm:
    """A live CartesianTeleop with a perfect plant, recording what it sends."""

    def __init__(self, node):
        self.node = node
        self.sent, self.states, self.grips = [], [], []
        node.traj_pub.publish = lambda msg: self.sent.append(list(msg.points[0].positions))
        node.assist_state_pub.publish = self.states.append
        node.gripper_command_pub.publish = lambda msg: self.grips.append(msg.data)

    def joy(self, buttons=(), along=0.0, side=0.0, up=0.0):
        msg = Joy()
        msg.header.stamp = self.node.get_clock().now().to_msg()
        msg.axes = [0.0] * NUM_AXES
        msg.axes[AXIS_ASSIST] = along
        msg.axes[AXIS_ASSIST_SIDE] = side
        msg.axes[AXIS_ASSIST_UP] = up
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

    def run(self, ticks=1, along=0.0, side=0.0, up=0.0):
        for _ in range(ticks):
            self.joy(along=along, side=side, up=up)
            self.feedback(self.node.q_cmd)
            self.node._tick()

    def until(self, done, along=0.0, ticks=TICKS):
        for _ in range(ticks):
            if done():
                return
            self.run(1, along)
        raise AssertionError(f'not done after {ticks} ticks: {self.node.assist_message}')

    @property
    def state(self):
        return self.states[-1]

    def tcp(self):
        return self.node._fk(self.node.q_cmd)


def scene(things=SCENE):
    msg = SceneObjects()
    msg.header.frame_id = 'base_link'
    for name, kind, shape, (x, y, z), (sx, sy, sz) in things:
        o = SceneObject(name=name, kind=kind, shape=shape, tag_id=-1, source='sim')
        o.pose.position.x, o.pose.position.y, o.pose.position.z = x, y, z
        o.pose.orientation.w = 1.0
        o.size.x, o.size.y, o.size.z = sx, sy, sz
        msg.objects.append(o)
    return msg


def plan(*steps):
    msg = AssistPlan()
    msg.waypoints = [AssistWaypoint(id=i + 1, object=o, action=a)
                     for i, (o, a) in enumerate(steps)]
    return msg


@pytest.fixture
def arm(ros, urdf, bounds):
    params = [Parameter('robot_description', Parameter.Type.STRING, urdf),
              Parameter('tip_link', Parameter.Type.STRING, 'tcp'),
              Parameter('default_mode', Parameter.Type.STRING, 'HEAD')]
    params += [Parameter(n, Parameter.Type.DOUBLE_ARRAY, [float(v) for v in value])
               for n, value in bounds.items() if n != 'floor_z']
    node = CartesianTeleop(parameter_overrides=params)
    live = Arm(node)
    live.feedback(START)
    node._on_objects(scene())
    yield live
    node.destroy_node()


def go(arm, *steps):
    """Send the plan, press assisted, and wait for the leg to be planned."""
    arm.node._on_assist_plan(plan(*steps))
    arm.press(BUTTON_ASSIST_TOGGLE)
    assert arm.node.mode == MODE_ASSIST
    arm.until(lambda: arm.node.assist_planning is None)


def travel(arm):
    arm.until(lambda: arm.node.assist_leg is not None and arm.node.assist_leg.arrived, along=1.0)


def pointing_down(frame, tol_deg=3.0):
    return assist.pointing_error(frame) <= math.radians(tol_deg)


def test_move_to_hovers_over_the_block_pointing_down(arm):
    go(arm, ('red_block', 'move_to'))
    assert arm.state.phase == assist.PHASE_TRAVELLING, arm.state.message
    sent_before = len(arm.sent)
    travel(arm)
    tcp = arm.tcp()
    assert (tcp.p[0], tcp.p[1]) == pytest.approx((0.19, 0.06), abs=0.002)
    assert tcp.p[2] == pytest.approx(0.065 + assist.HOVER_CLEAR, abs=0.002)
    assert pointing_down(tcp)
    assert arm.state.phase == assist.PHASE_ARRIVED and arm.state.progress == pytest.approx(1.0)
    q = np.array(arm.sent[sent_before - 1:] if sent_before else arm.sent)
    assert (np.abs(np.diff(q, axis=0)) <= np.array(arm.node.max_step) + 1e-9).all()


def test_nothing_moves_without_the_stick_and_forward_stops_at_the_waypoint(arm):
    go(arm, ('red_block', 'move_to'))
    before = len(arm.sent)
    arm.run(100)
    assert len(arm.sent) == before
    travel(arm)
    at = len(arm.sent)
    arm.run(50, along=1.0)
    assert len(arm.sent) == at


def test_back_on_the_stick_goes_back_along_the_leg(arm):
    """Before the arm gets to the step; once there, back is along the head (s17)."""
    go(arm, ('red_block', 'move_to'))
    start = list(arm.node.q_cmd)
    arm.until(lambda: arm.node.assist_leg.progress >= 0.5, along=1.0)
    assert not arm.node.assist_leg.arrived
    arm.until(lambda: arm.node.assist_leg.s == 0.0, along=-1.0)
    assert arm.node.q_cmd == pytest.approx(start, abs=1e-9)


def test_the_confirm_is_needed_and_moves_on(arm):
    go(arm, ('red_block', 'move_to'), ('green_block', 'move_to'))
    arm.press(BUTTON_ASSIST_CONFIRM)              # not there yet: nothing
    assert arm.node.assist.target == 0
    travel(arm)
    arm.press(BUTTON_ASSIST_CONFIRM)
    assert arm.node.assist.target == 1
    assert list(arm.state.status) == [assist.STATUS_REACHED, assist.STATUS_CURRENT]
    arm.until(lambda: arm.node.assist_planning is None)
    travel(arm)
    tcp = arm.tcp()
    assert (tcp.p[0], tcp.p[1]) == pytest.approx((0.15, 0.13), abs=0.002)


def test_pick_up_and_put_down_close_and_open_the_jaws(arm):
    go(arm, ('red_block', 'pick_up'), ('pad', 'put_down'))
    travel(arm)
    tcp = arm.tcp()
    assert (tcp.p[0], tcp.p[1]) == pytest.approx((0.19, 0.06), abs=0.002)
    # Inside the block, at least MIN_GRIP_DEPTH under its top: the guard
    # stops the jaws before its centre (assist.MIN_GRIP_DEPTH).
    assert 0.035 <= tcp.p[2] <= 0.065 - assist.MIN_GRIP_DEPTH and pointing_down(tcp)
    arm.press(BUTTON_ASSIST_CONFIRM)
    assert arm.grips == [assist.GRIP_CLOSE] and arm.node.assist.held == 'red_block'
    arm.until(lambda: arm.node.assist_planning is None)
    assert arm.state.phase == assist.PHASE_TRAVELLING, arm.state.message
    travel(arm)
    tcp = arm.tcp()
    assert (tcp.p[0], tcp.p[1]) == pytest.approx((0.17, -0.11), abs=0.002)
    final = 0.035 + assist.PUT_GAP + 0.015
    assert final - 0.002 <= tcp.p[2] <= final + assist.MAX_DROP
    arm.press(BUTTON_ASSIST_CONFIRM)
    assert arm.grips == [assist.GRIP_CLOSE, assist.GRIP_OPEN] and arm.node.assist.held == ''
    assert arm.state.phase == assist.PHASE_DONE


def test_every_pose_on_a_leg_is_inside_the_walls(arm):
    go(arm, ('red_block', 'pick_up'))
    start_over = arm.node._body_violation(arm.node.q_cmd)[0]
    for q in arm.node.assist_leg.path:
        assert arm.node._body_violation(list(q))[0] <= max(1e-3, start_over + 1e-6)


def test_pause_gives_the_arm_back_and_resume_plans_from_where_it_is(arm):
    go(arm, ('red_block', 'move_to'))
    arm.run(60, along=1.0)
    arm.press(BUTTON_ASSIST_TOGGLE)
    assert arm.node.mode == MODE_HEAD and arm.state.paused
    moved = list(arm.node.q_cmd)
    moved[0] += 0.1
    arm.node.q_cmd = moved
    arm.press(BUTTON_ASSIST_TOGGLE)
    assert arm.node.mode == MODE_ASSIST and not arm.state.paused
    arm.until(lambda: arm.node.assist_planning is None)
    assert list(arm.node.assist_leg.path[0]) == pytest.approx(moved)
    travel(arm)
    assert (arm.tcp().p[0], arm.tcp().p[1]) == pytest.approx((0.19, 0.06), abs=0.002)


def test_next_and_previous_change_the_target_at_any_time(arm):
    arm.node._on_assist_plan(plan(('red_block', 'move_to'), ('blue_block', 'move_to')))
    arm.press(BUTTON_ASSIST_NEXT)                     # not in assisted mode yet
    assert arm.node.assist.target == 1
    arm.press(BUTTON_ASSIST_TOGGLE)
    arm.until(lambda: arm.node.assist_planning is None)
    assert arm.node.assist_leg.waypoint_id == 2
    arm.press(BUTTON_ASSIST_PREV)
    arm.until(lambda: arm.node.assist_planning is None)
    assert arm.node.assist_leg.waypoint_id == 1


def test_a_thing_out_of_reach_is_marked_and_says_why(arm):
    far = SCENE + [('far_block', 'object', 'box', (0.24, 0.24, 0.05), (0.03, 0.03, 0.03))]
    arm.node._on_objects(scene(far))
    arm.node._on_assist_plan(plan(('red_block', 'move_to'), ('far_block', 'move_to'),
                                  ('ghost', 'move_to')))
    status, reasons = list(arm.state.status), list(arm.state.reasons)
    assert status[0] == assist.STATUS_CURRENT and reasons[0] == ''
    assert status[2] == assist.STATUS_UNREACHABLE and 'not where anything can see' in reasons[2]


def test_pick_up_is_refused_for_a_place_and_put_down_with_nothing_held(arm):
    go(arm, ('pad', 'pick_up'))
    assert arm.state.phase == assist.PHASE_BLOCKED
    assert 'not something to pick up' in arm.state.message
    arm.press(BUTTON_ASSIST_TOGGLE)
    go(arm, ('pad', 'put_down'))
    assert arm.state.phase == assist.PHASE_BLOCKED and 'nothing in the jaws' in arm.state.message


def test_clearing_the_plan_stays_in_assisted_mode_with_nothing_to_do(arm):
    """Picked from the station's mode list, it is left from there (2026-10-30)."""
    go(arm, ('red_block', 'move_to'))
    arm.node._on_assist_plan(plan())
    assert arm.node.mode == MODE_ASSIST and arm.state.phase == assist.PHASE_IDLE
    assert arm.node.assist_leg is None
    arm.run(50, along=1.0)
    assert arm.state.phase == assist.PHASE_IDLE         # nothing to go along
    arm.press(BUTTON_ASSIST_TOGGLE)
    assert arm.node.mode == MODE_HEAD
    arm.press(BUTTON_ASSIST_TOGGLE)
    assert arm.node.mode == MODE_HEAD                   # the button still wants a plan


def test_the_mode_list_goes_into_assisted_mode_before_there_are_waypoints(arm):
    arm.node._on_set_mode(String(data='ASSIST'))
    assert arm.node.mode == MODE_ASSIST and arm.state.phase == assist.PHASE_IDLE
    arm.node._on_assist_plan(plan(('red_block', 'move_to')))
    arm.until(lambda: arm.node.assist_planning is None)
    assert arm.state.phase == assist.PHASE_TRAVELLING, arm.state.message
    arm.node._on_set_mode(String(data='HEAD'))
    assert arm.node.mode == MODE_HEAD and arm.state.paused    # the list is kept


def test_halt_stops_a_leg(arm):
    go(arm, ('red_block', 'move_to'))
    arm.run(20, along=1.0)
    arm.node._set_halted(True)
    before = len(arm.sent)
    arm.run(50, along=1.0)
    assert len(arm.sent) == before


def test_the_leg_points_down_from_the_top_of_its_rise_on(arm):
    go(arm, ('red_block', 'pick_up'))
    leg = arm.node.assist_leg
    rot_err = [assist.pointing_error(arm.node._fk(list(q))) for q in leg.path]
    first_down = next(i for i, e in enumerate(rot_err) if e <= math.radians(3))
    assert all(e <= math.radians(3.5) for e in rot_err[first_down:])


# Found by search 2026-10-29: from here the way to above the pad takes the
# tcp down to 0.0687 m, 1 cm under the tallest top plus half the travel
# clearance, when the walls are all the planner keeps to; 0.0977 m with the
# rule. Six decimals on purpose: rounded to three, the same start never
# dipped (0.0978 m either way) and this test caught nothing.
DIPPING_START = [2.697556, 0.284078, 2.408529, -1.476591, -1.549184, 2.213324]


@pytest.mark.parametrize('start, target, xy', [
    (START, 'green_block', (0.15, 0.13)),
    (DIPPING_START, 'pad', (0.17, -0.11)),
])
def test_the_way_there_stays_over_the_things(arm, start, target, xy):
    """The joint-space piece keeps the tcp over the tallest top, not only inside the walls."""
    if start == DIPPING_START:
        # Found before joint 6's limit (2026-11-18) and the plate (2026-11-28):
        # joint 6 at 126.8 deg, 82 past its stop, and link4 26 mm into the
        # plate's strain relief by the self check's boxes, a pose the real arm
        # cannot be in. This test is about the height the way travels at, so
        # the self check is off for it (docs/arm-end.md s7).
        arm.node.self_collision = False
    arm.node.q_cmd = list(start)
    go(arm, (target, 'move_to'))
    leg = arm.node.assist_leg
    assert leg is not None, arm.state.message
    tallest = max(z + sz / 2 for _, _, _, (_, _, z), (_, _, sz) in SCENE)
    for a, b in zip(leg.path[:-1], leg.path[1:]):
        for f in np.linspace(0.0, 1.0, 20):
            p = arm.node._fk(list(a + (b - a) * f)).p
            if math.hypot(p[0] - xy[0], p[1] - xy[1]) < 0.003:
                return                           # above the waypoint: the descent
            assert p[2] >= tallest + assist.TRAVEL_CLEAR / 2 - 2e-3, p[2]
    raise AssertionError('never got above the waypoint')


def test_a_thing_the_jaws_cannot_get_far_enough_round_is_refused(arm):
    """
    A 40 mm block on the table: the floor bound keeps the jaws from getting round it.

    60 mm until 2026-11-10, when the tool's floor went from 5 cm to 2: then
    a 60 mm one was picked up, and 25 to 50 mm were refused this way (probed).
    """
    tall = SCENE + [('tall_block', 'object', 'box', (0.19, -0.02, 0.02), (0.03, 0.03, 0.04))]
    arm.node._on_objects(scene(tall))
    go(arm, ('tall_block', 'pick_up'))
    assert arm.state.phase == assist.PHASE_BLOCKED
    assert 'cannot get low enough round tall_block' in arm.state.message


def test_the_guard_still_holds_each_step_of_a_planned_leg(arm):
    """
    Walls that move after the plan (here the floor) stop the arm mid-leg.

    Raised just under the arm in a pick up's final drop, where every step
    goes lower: the "not further outside than now" rule refuses the next.
    """
    go(arm, ('red_block', 'pick_up'))
    arm.until(lambda: arm.tcp().p[2] < 0.11, along=1.0)
    corners = arm.node.hull.points(arm.node.fk_solver, arm.node._to_jnt(arm.node.q_cmd))
    lowest = min(p[2] for p in corners)
    arm.node.body_min = np.array([arm.node.body_min[0], arm.node.body_min[1], lowest + 0.001])
    over_at_raise = arm.node._body_violation(arm.node.q_cmd)[0]
    arm.run(200, along=1.0)
    assert arm.node.blocked and not arm.node.assist_leg.arrived
    # Never further outside than when the floor came up, beyond the guard's skin.
    assert arm.node._body_violation(arm.node.q_cmd)[0] <= max(BODY_SKIN, over_at_raise) + 1e-6


# --- a leg follows its target (the operator: closer is more accurate) ---------

def moved_scene(name, dx):
    return [(n, k, s, (x + dx, y, z) if n == name else (x, y, z), size)
            for n, k, s, (x, y, z), size in SCENE]


def test_a_target_that_moves_is_planned_to_again_from_where_the_arm_is(arm):
    go(arm, ('red_block', 'move_to'))
    arm.run(100, along=1.0)
    here = list(arm.node.q_cmd)
    arm.node._on_objects(scene(moved_scene('red_block', 0.012)))
    arm.until(lambda: arm.node.assist_planning is None)
    assert list(arm.node.assist_leg.path[0]) == pytest.approx(here)
    travel(arm)
    assert (arm.tcp().p[0], arm.tcp().p[1]) == pytest.approx((0.202, 0.06), abs=0.002)


def test_a_leg_follows_until_the_arm_is_close_enough(arm):
    """Planned again 3.5 cm out; not 2.5 cm out (ASSIST_CLOSE_ENOUGH, 2026-11-10)."""
    go(arm, ('red_block', 'move_to'))
    stop = arm.node._fk(list(arm.node.assist_leg.path[-1])).p

    def out():
        return (stop - arm.tcp().p).Norm()
    arm.until(lambda: out() <= 0.035, along=1.0)
    assert out() > 0.03
    arm.node._on_objects(scene(moved_scene('red_block', -0.008)))
    assert arm.node.assist_planning is not None             # followed
    arm.until(lambda: arm.node.assist_planning is None)
    leg = arm.node.assist_leg
    stop = arm.node._fk(list(leg.path[-1])).p
    arm.until(lambda: out() <= 0.025, along=1.0)
    arm.node._assist_replanned = None                       # not held back by the 0.5 s
    arm.node._on_objects(scene(moved_scene('red_block', 0.0)))
    assert arm.node.assist_leg is leg and arm.node.assist_planning is None
    travel(arm)
    assert arm.state.phase == assist.PHASE_ARRIVED


def test_a_small_shift_does_not_replan_and_follows_are_spaced(arm):
    go(arm, ('red_block', 'move_to'))
    leg = arm.node.assist_leg
    arm.node._on_objects(scene(moved_scene('red_block', 0.003)))      # jitter
    assert arm.node.assist_leg is leg and arm.node.assist_planning is None
    arm.node._on_objects(scene(moved_scene('red_block', 0.010)))      # follows
    arm.until(lambda: arm.node.assist_planning is None)
    second = arm.node.assist_leg
    arm.node._on_objects(scene(moved_scene('red_block', 0.020)))      # too soon
    assert arm.node.assist_leg is second and arm.node.assist_planning is None


# --- heights that fit the arm's reach (Block Tower Training, stage 4) ---------

def test_the_heights_above_go_from_the_best_down_to_the_least_room():
    tower = {'red': assist.Thing('red', 'object', 0.17, -0.11, 0.05, 0.0, 0.03, 0.03, 0.03)}
    held = assist.Thing('blue', 'object', 0.0, 0.0, 0.2, 0.0, 0.03, 0.03, 0.03)
    best, low, final = assist.descent_heights(tower['red'], assist.PUT_DOWN, held, grip=0.005)
    assert final == pytest.approx(0.065 + assist.PUT_GAP + 0.015 + 0.005)
    heights = assist.over_heights(tower, best, low, held, 0.005, ceiling=0.40)
    assert heights[0] == pytest.approx(best) and heights[-1] == pytest.approx(low)
    assert all(a - b == pytest.approx(assist.HEIGHT_STEP) for a, b in zip(heights, heights[1:-1]))
    assert assist.over_heights(tower, best, low, held, 0.005, ceiling=low - 0.01) == []


def test_the_third_block_of_a_tower_can_be_put_down(arm):
    """
    Put the third block on a two-block tower.

    Red and green already stacked on the pad, blue in the jaws: the full
    clearance over the tower (0.185 m) is out of reach pointing down, and the
    leg takes the highest it can (2026-10-29: refused before, with a fixed
    clearance).
    """
    tower = [t for t in SCENE if t[0] not in ('red_block', 'green_block', 'blue_block')] + [
        ('red_block', 'object', 'box', (0.17, -0.11, 0.05), (0.03, 0.03, 0.03)),
        ('green_block', 'object', 'box', (0.17, -0.11, 0.08), (0.03, 0.03, 0.03)),
        ('blue_block', 'object', 'box', (0.10, 0.10, 0.15), (0.03, 0.03, 0.03))]
    arm.node._on_objects(scene(tower))
    arm.node.assist.held, arm.node.assist_grip = 'blue_block', 0.005
    go(arm, ('green_block', 'put_down'))
    assert arm.state.phase == assist.PHASE_TRAVELLING, arm.state.message
    zs = [arm.node._fk(list(q)).p[2] for q in arm.node.assist_leg.path]
    assert max(zs[len(zs) // 2:]) < 0.185                # not the full clearance
    travel(arm)
    final = 0.095 + assist.PUT_GAP + 0.015 + 0.005
    assert final - 0.002 <= arm.tcp().p[2] <= final + assist.MAX_DROP


def test_the_grip_is_noted_at_a_pick_up_and_forgotten_at_the_put_down(arm):
    go(arm, ('red_block', 'pick_up'), ('pad', 'put_down'))
    travel(arm)
    z = arm.tcp().p[2]
    arm.press(BUTTON_ASSIST_CONFIRM)
    assert arm.node.assist_grip == pytest.approx(z - 0.05)
    arm.until(lambda: arm.node.assist_planning is None)
    travel(arm)
    arm.press(BUTTON_ASSIST_CONFIRM)
    assert arm.node.assist_grip == 0.0


# --- close enough: a MOVE TO tilted, and a grab by hand (2026-10-30) -------------

# The operator's test cube where the real arm's camera put it, 2026-10-30:
# 0.295 m out, where pointing straight down reaches at no height.
FAR_CUBE = ('tag_501', 'object', 'box', (0.287, -0.070, 0.003), (0.03, 0.03, 0.03))


def matrix(rot):
    return np.array([[rot[i, j] for j in range(3)] for i in range(3)])


def test_a_tilted_tool_leans_out_towards_its_heading():
    for heading in (0.0, 0.7, -2.0):
        for tilt in assist.TILTS:
            rot = assist.tilted_rotation(0.4, heading, tilt)
            assert [rot.UnitZ()[i] for i in range(3)] == pytest.approx(
                [math.cos(heading) * math.sin(tilt), math.sin(heading) * math.sin(tilt),
                 -math.cos(tilt)])
            assert np.linalg.det(matrix(rot)) == pytest.approx(1.0)
    assert np.allclose(matrix(assist.tilted_rotation(0.4, 1.0, 0.0)),
                       matrix(assist.down_rotation(0.4)))


def test_the_approach_point_looks_at_the_top_from_nearer_the_base():
    thing = assist.Thing('c', 'object', 0.3, 0.1, 0.015, 0.0, 0.03, 0.03, 0.03)
    heading, tilt = math.atan2(0.1, 0.3), math.radians(45.0)
    p = assist.approach_point(thing, heading, tilt, 0.06)
    end = p + assist.tilted_rotation(0.0, heading, tilt).UnitZ() * 0.06
    assert [end[i] for i in range(3)] == pytest.approx([0.3, 0.1, 0.03])
    assert math.hypot(p[0], p[1]) < math.hypot(0.3, 0.1)
    order = assist.tilted_approaches()
    assert order[0] == (assist.TILTS[0], assist.STANDOFFS[0])
    assert order.index((assist.TILTS[-1], assist.STANDOFFS[0])) < order.index(
        (assist.TILTS[0], assist.STANDOFFS[1]))             # nearer before less tipped


def test_a_move_to_past_pointing_straight_down_tilts_and_looks_at_it(arm):
    arm.node._on_objects(scene(SCENE + [FAR_CUBE]))
    arm.node._on_assist_plan(plan(('tag_501', 'move_to')))
    assert list(arm.state.reasons) == [''], 'marked unreachable before it is tried'
    go(arm, ('tag_501', 'move_to'))
    assert arm.state.phase == assist.PHASE_TRAVELLING, arm.state.message
    travel(arm)
    tcp = arm.tcp()
    top = np.array([0.287, -0.070, 0.018])
    p = np.array([tcp.p[i] for i in range(3)])
    z = np.array([tcp.M.UnitZ()[i] for i in range(3)])
    d = np.linalg.norm(top - p)
    assert np.linalg.norm(p + z * d - top) < 0.002           # looking at its top
    assert min(abs(d - s) for s in assist.STANDOFFS) < 0.002, d    # in, not left back
    tilt = assist.pointing_error(tcp)
    assert assist.TILTS[0] - math.radians(1.0) <= tilt <= assist.TILTS[-1] + math.radians(1.0)
    assert arm.state.phase == assist.PHASE_ARRIVED


def test_pick_up_still_points_straight_down_or_is_refused(arm):
    # At the twin's blocks' height: on the table it is too low for the jaws
    # inside the enclosure anyway (the tcp's floor is 0.05 m).
    raised = ('tag_501', 'object', 'box', (0.287, -0.070, 0.05), (0.03, 0.03, 0.03))
    arm.node._on_objects(scene(SCENE + [raised]))
    go(arm, ('tag_501', 'pick_up'))
    assert arm.state.phase == assist.PHASE_BLOCKED
    assert 'cannot point straight down' in arm.state.message


def test_a_thing_out_of_every_reach_says_so(arm):
    far = ('tag_9', 'object', 'box', (0.6, 0.0, 0.015), (0.03, 0.03, 0.03))
    arm.node._on_objects(scene(SCENE + [far]))
    arm.node._on_assist_plan(plan(('tag_9', 'move_to')))
    assert "out of the arm's reach" in arm.state.reasons[0]


def test_holding_is_what_objects_says_or_the_box_round_the_tcp():
    a = assist.Thing('a', 'object', 0.2, 0.0, 0.05, 0.5, 0.03, 0.03, 0.03)
    assert assist.holding({'a': a}, (0.2, 0.0, 0.06)) is a
    assert assist.holding({'a': a}, (0.2, 0.0, 0.09)) is None       # above it
    assert assist.holding({'a': a}, (0.2, 0.0, 0.06), reaching='a') is None
    c, s = math.cos(0.5), math.sin(0.5)
    corner = (0.2 + 0.018 * (c - s), 0.018 * (s + c), 0.05)        # in the turned box
    assert assist.holding({'a': a}, corner) is a
    assert assist.holding({'a': a}, (0.218, 0.018, 0.05)) is None   # in it unturned only
    pad = assist.Thing('pad', 'place', 0.2, 0.0, 0.05, 0.0, 0.07, 0.07, 0.035, 'cylinder')
    assert assist.holding({'pad': pad}, (0.2, 0.0, 0.05)) is None   # a place is not held
    flagged = dataclasses.replace(a, x=0.0, held=True)
    assert assist.holding({'a': flagged}, (0.2, 0.0, 0.06)) is flagged


def test_a_block_picked_up_by_hand_is_carried_not_flown_round(arm):
    """A grab nobody confirmed: the twin says held, or the jaws are inside it."""
    go(arm, ('red_block', 'move_to'))
    travel(arm)
    tcp = arm.tcp()
    in_jaws = ('red_block', 'object', 'box', (tcp.p[0], tcp.p[1], tcp.p[2] - 0.01),
               (0.03, 0.03, 0.03))
    rest = [t for t in SCENE if t[0] != 'red_block']
    arm.node._on_objects(scene(rest + [in_jaws]))           # no flag: round the tcp
    assert arm.node._held_thing().name == 'red_block'
    msg = scene(rest + [in_jaws])
    msg.objects[-1].held = True
    arm.node._on_objects(msg)
    assert arm.node.things['red_block'].held
    assert arm.node._held_thing().name == 'red_block'
    assert arm.node._assist_grip() == pytest.approx(0.01)
    # Its own step is done (it is in the jaws); the next is where it goes.
    arm.node._on_assist_plan(plan(('red_block', 'move_to'), ('pad', 'move_to')))
    arm.until(lambda: arm.node.assist_planning is None)
    assert list(arm.state.status) == [assist.STATUS_REACHED, assist.STATUS_CURRENT]
    leg = arm.node.assist_leg
    assert leg is not None, arm.state.message
    # The travel height is the other blocks' tops cleared with the block
    # hanging (0.065 + 0.025 + TRAVEL_CLEAR), not the held block's own top
    # (0.13 + MIN_CLEAR at the least), and the hover the pad's.
    hanging = 0.015 + 0.01
    frames = [arm.node._fk(list(q)).p for q in leg.path]
    over_pad = [p[2] for p in frames if math.hypot(p[0] - 0.17, p[1] + 0.11) < 0.002]
    assert max(over_pad) == pytest.approx(0.065 + hanging + assist.TRAVEL_CLEAR, abs=0.002)
    assert frames[-1][2] == pytest.approx(0.035 + assist.HOVER_CLEAR, abs=0.002)
    # And on the way across the block's bottom stays over the others' tops.
    first_over = next(i for i, p in enumerate(frames)
                      if math.hypot(p[0] - 0.17, p[1] + 0.11) < 0.002)
    across = [leg.at(s / 20.0) for s in range(20 * first_over + 1)]
    lowest = min(arm.node._fk(q).p[2] for q in across)
    assert lowest - hanging >= 0.065 + assist.MIN_CLEAR - 0.002


# --- once there: forward and back, and NEXT (2026-10-30) ---------------------------

def tcp_point(arm):
    p = arm.tcp().p
    return np.array([p[0], p[1], p[2]])


def test_forward_and_back_goes_along_the_tool_once_a_step_is_reached(arm):
    """
    One Forward and back: along the path, then along the head (2026-11-11).

    The operator: "do fully assisted when far away, but when close do
    simple forward/back". Arriving stops it; let go and pushed again, it
    goes straight in along the tool, and back comes straight out, past
    where the leg stopped, not back along the path (assisted-mode.md s17).
    """
    go(arm, ('red_block', 'move_to'))
    travel(arm)
    start, axis = tcp_point(arm), np.array([arm.tcp().M.UnitZ()[i] for i in range(3)])
    sent = len(arm.sent)
    arm.run(1)                                         # let go
    arm.run(30, along=1.0)
    moved = tcp_point(arm) - start
    along = np.dot(moved, axis)
    # The stick's speed, or what the joints' ceiling allows of it: going
    # straight down here the elbow allows about a third (2026-10-30).
    assert 0.3 * 30 * arm.node.linear_scale * arm.node.dt < along \
        <= 30 * arm.node.linear_scale * arm.node.dt + 1e-9
    steps = np.abs(np.diff(np.array(arm.sent[sent - 1:]), axis=0))
    assert (steps <= np.array(arm.node.max_step) + 1e-9).all()
    assert np.linalg.norm(moved - along * axis) < 0.001             # straight in
    assert pointing_down(arm.tcp()) and arm.state.phase == assist.PHASE_ARRIVED
    arm.run(10, along=-1.0)
    assert np.dot(tcp_point(arm) - start, axis) == pytest.approx(along * 20 / 30, rel=0.1)
    arm.run(40, along=-1.0)
    out = tcp_point(arm) - start
    assert np.dot(out, axis) < -0.003                  # out past the stop
    assert np.linalg.norm(out - np.dot(out, axis) * axis) < 0.001
    assert arm.node.assist_leg.arrived and arm.state.phase == assist.PHASE_ARRIVED


def test_forward_stops_at_the_floor_and_move_still_slides(arm):
    go(arm, ('red_block', 'move_to'))
    travel(arm)
    arm.run(1)
    arm.run(300, along=1.0)                            # 0.22 m asked, 0.075 m there
    # Held by the tcp's floor or the body guard, whichever comes first.
    assert arm.tcp().p[2] >= arm.node.ee_min[2] - 1e-6
    assert arm.node.blocked
    # Still held down, with Move: Move goes on alone, and the light stays on.
    low = tcp_point(arm)
    arm.run(10, along=1.0, side=1.0)
    assert np.linalg.norm(tcp_point(arm) - low) > 0.003
    assert arm.tcp().p[2] >= arm.node.ee_min[2] - 1e-6
    assert arm.node.blocked


def test_a_leg_gone_closer_on_no_longer_follows_its_target(arm):
    go(arm, ('red_block', 'move_to'))
    travel(arm)
    arm.run(1)
    arm.run(10, along=1.0)
    leg = arm.node.assist_leg
    arm.node._on_objects(scene(moved_scene('red_block', 0.02)))
    assert arm.node.assist_leg is leg and arm.node.assist_planning is None


def test_forward_and_back_works_while_the_estimate_wobbles(arm):
    """
    Forward and back works while the thing's estimate moves (2026-11-10).

    The operator: "the forward and backward joystick does not
    work in assisted mode". On the real arm tag_501's leg was planned again
    16 times in 41 s, its estimate 5-20 mm off, and a new leg starts
    un-arrived, so Forward and back was ignored. Close in, it holds.
    """
    go(arm, ('red_block', 'move_to'))
    travel(arm)
    leg = arm.node.assist_leg
    start, axis = tcp_point(arm), np.array([arm.tcp().M.UnitZ()[i] for i in range(3)])
    arm.node._on_objects(scene(moved_scene('red_block', 0.008)))
    assert arm.node.assist_leg is leg and arm.node.assist_planning is None
    arm.run(1)
    arm.run(30, along=1.0)
    assert np.dot(tcp_point(arm) - start, axis) > 0.3 * 30 * arm.node.linear_scale * arm.node.dt


# --- Move, Point the head's own, in assisted mode (2026-11-11, s17) -----------

def test_move_slides_the_head_in_the_cameras_picture_once_there(arm):
    """
    Move at a step lines the jaws up, and the leg then stays where it is.

    The operator: the claw arrived "not aligned well enough so the gripper
    cannot move straight down to pick up the object", so "the other
    joystick always does what the "move" joystick does in point the head".
    """
    go(arm, ('red_block', 'move_to'))
    travel(arm)
    leg = arm.node.assist_leg
    stop = arm.tcp().p
    per_tick = arm.node.linear_scale * arm.node.dt
    for side, up, column in ((1.0, 0.0, 1), (0.0, -1.0, 2)):
        start = tcp_point(arm)
        arm.run(20, side=side, up=up)
        moved = tcp_point(arm) - start
        want = np.array([arm.node.move_basis[i, column] for i in range(3)]) * (side or up)
        assert 0.3 * 20 * per_tick < np.dot(moved, want) <= 20 * per_tick + 1e-9
        assert np.linalg.norm(moved - np.dot(moved, want) * want) < 0.001
        assert pointing_down(arm.tcp())
    assert arm.state.phase == assist.PHASE_ARRIVED
    # Slid well out of the close-enough sphere, a better estimate of the
    # block is not followed: the leg would pull the jaws back to its stop.
    for _ in range(200):
        if (arm.tcp().p - stop).Norm() > ASSIST_CLOSE_ENOUGH + 0.005:
            break
        arm.run(1, side=1.0)
    assert (arm.tcp().p - stop).Norm() > ASSIST_CLOSE_ENOUGH + 0.005
    arm.node._assist_replanned = None
    arm.node._on_objects(scene(moved_scene('red_block', 0.01)))
    assert arm.node.assist_leg is leg and arm.node.assist_planning is None


def test_arriving_stops_forward_until_the_stick_is_let_go(arm):
    go(arm, ('red_block', 'move_to'))
    travel(arm)
    at = len(arm.sent)
    arm.run(20, along=1.0)                             # still held from the way there
    assert len(arm.sent) == at
    arm.run(10, side=1.0)                              # Move is not held up
    assert len(arm.sent) == at + 10
    arm.run(1)
    arm.run(5, along=1.0)
    assert len(arm.sent) == at + 15


def test_move_before_arriving_leaves_the_leg_and_forward_plans_again(arm):
    go(arm, ('red_block', 'move_to'))
    arm.until(lambda: arm.node.assist_leg.progress >= 0.7, along=1.0)
    leg = arm.node.assist_leg
    assert not leg.arrived
    arm.run(20, side=1.0)
    assert arm.node.assist_leg is leg and 'moved by hand' in arm.state.message
    sent = len(arm.sent)
    arm.run(20, along=-1.0)                            # back: nothing, not a jump to the leg
    assert len(arm.sent) == sent and arm.node.assist_planning is None
    here = list(arm.node.q_cmd)
    arm.run(1, along=1.0)
    assert arm.node.assist_planning is not None
    arm.until(lambda: arm.node.assist_planning is None)
    assert list(arm.node.assist_leg.path[0]) == pytest.approx(here)
    travel(arm)
    assert (arm.tcp().p[0], arm.tcp().p[1]) == pytest.approx((0.19, 0.06), abs=0.002)


def test_a_blocked_step_is_planned_again_only_once_the_arm_has_moved(arm):
    go(arm, ('pad', 'pick_up'))
    assert arm.state.phase == assist.PHASE_BLOCKED
    arm.run(5, along=1.0)
    assert arm.node.assist_planning is None and arm.state.phase == assist.PHASE_BLOCKED
    before = tcp_point(arm)
    arm.run(10, side=1.0)                              # Move works with no leg at all
    assert np.linalg.norm(tcp_point(arm) - before) > 0.002
    arm.run(1, along=1.0)
    assert arm.node.assist_planning is not None
    arm.until(lambda: arm.node.assist_planning is None)
    assert arm.state.phase == assist.PHASE_BLOCKED
    arm.run(5, along=1.0)
    assert arm.node.assist_planning is None


def test_next_at_a_step_reached_marks_it_done(arm):
    go(arm, ('red_block', 'move_to'), ('pad', 'move_to'))
    arm.press(BUTTON_ASSIST_NEXT)                      # not there: only the target moves
    arm.until(lambda: arm.node.assist_planning is None)
    assert list(arm.state.status) == [assist.STATUS_PENDING, assist.STATUS_CURRENT]
    arm.press(BUTTON_ASSIST_PREV)
    arm.until(lambda: arm.node.assist_planning is None)
    travel(arm)
    arm.press(BUTTON_ASSIST_NEXT)
    arm.until(lambda: arm.node.assist_planning is None)
    assert list(arm.state.status) == [assist.STATUS_REACHED, assist.STATUS_CURRENT]
    assert arm.node.assist_leg.waypoint_id == 2 and arm.grips == []


# --- looking for a thing only a fixed camera has seen (D-075) ------------------

LOST = ('lost_block', 'object', 'box', (0.22, -0.08, 0.015), (0.03, 0.03, 0.03))


def roughly(arm, *things):
    """/objects/vicinity: the scene, and `things`, which only a fixed camera has placed."""
    arm.node._on_vicinity(scene(SCENE + list(things)))


def look_done(arm):
    """Pass the wait at the spot the arm is looking from, as if ASSIST_LOOK_WAIT_S went by."""
    arm.node.assist_look.arrived_at -= ASSIST_LOOK_WAIT_S
    arm.run(1)


def test_the_spots_start_at_the_rough_place_and_ring_out_inside_the_walls():
    low, high = (-0.361, -0.361), (0.361, 0.361)
    assert assist.look_spots((0.2, 0.1), 0, low, high) == [(0.2, 0.1)]
    assert assist.look_spots((0.375, 0.1), 0, low, high) == [(0.361, 0.1)]   # by a wall
    ring = assist.look_spots((0.0, 0.2), 1)
    assert len(ring) == 6 and len(assist.look_spots((0.0, 0.2), 2)) == 12
    for x, y in ring:
        assert math.hypot(x, y - 0.2) == pytest.approx(assist.LOOK_RING_M)
    assert ring[0] == pytest.approx((0.0, 0.1))         # first, the side towards the base
    near_wall = assist.look_spots((0.3, 0.0), 1, low, high)
    assert len(near_wall) == 5 and all(x <= 0.361 for x, _ in near_wall)
    assert assist.rings_left((0.0, 0.0), 4, low, high)
    assert not assist.rings_left((0.0, 0.0), 5, low, high)


def test_a_roughly_placed_step_is_not_marked_unreachable(arm):
    arm.node._on_assist_plan(plan(('lost_block', 'move_to')))
    assert list(arm.state.status) == [assist.STATUS_UNREACHABLE]      # nothing has seen it
    roughly(arm, LOST)
    assert list(arm.state.status) == [assist.STATUS_CURRENT]          # a fixed camera has


def test_a_step_to_a_roughly_placed_thing_looks_from_above_it_first(arm):
    """The operator, 2026-11-18: the arm camera goes to look; a rough place is never gone to."""
    roughly(arm, LOST)
    go(arm, ('lost_block', 'move_to'))
    assert arm.state.phase == assist.PHASE_LOOKING
    assert list(arm.state.status) == [assist.STATUS_CURRENT]
    travel(arm)
    tcp = arm.tcp()
    assert (tcp.p[0], tcp.p[1]) == pytest.approx((0.22, -0.08), abs=0.002)
    # From as high as it can point straight down there, well above a GO TO's
    # hover (0.09 m; measured 2026-11-18, 0.12 m, and 0.095 m with a look's
    # height taken as a GO TO's).
    assert tcp.p[2] > 0.03 + assist.HOVER_CLEAR + 0.02 and pointing_down(tcp)
    assert arm.state.phase == assist.PHASE_LOOKING
    assert arm.state.message == 'looking for lost_block'
    # Nothing to confirm, and NEXT does not take a look for the step.
    arm.press(BUTTON_ASSIST_CONFIRM)
    arm.press(BUTTON_ASSIST_NEXT)
    assert arm.node.assist.reached == set() and arm.grips == []


def test_found_by_the_arm_camera_it_goes_to_it_from_there(arm):
    roughly(arm, LOST)
    go(arm, ('lost_block', 'move_to'))
    travel(arm)
    # The arm camera places it, 2 cm from where the fixed camera had it.
    found = ('lost_block', 'object', 'box', (0.24, -0.07, 0.015), (0.03, 0.03, 0.03))
    arm.node._on_objects(scene(SCENE + [found]))
    assert arm.node.assist_look is None
    arm.until(lambda: arm.node.assist_planning is None)
    assert arm.state.phase == assist.PHASE_TRAVELLING, arm.state.message
    travel(arm)
    tcp = arm.tcp()
    assert (tcp.p[0], tcp.p[1]) == pytest.approx((0.24, -0.07), abs=0.002)
    assert tcp.p[2] == pytest.approx(0.03 + assist.HOVER_CLEAR, abs=0.002)
    assert arm.state.phase == assist.PHASE_ARRIVED


def test_not_seen_it_waits_asks_and_look_around_goes_a_ring_further_out(arm):
    """The operator, 2026-11-18: LOOK AROUND or FLY IT YOURSELF, and again if need be."""
    roughly(arm, LOST)
    go(arm, ('lost_block', 'move_to'))
    travel(arm)
    before = len(arm.sent)
    look_done(arm)
    assert arm.state.phase == assist.PHASE_NOT_FOUND
    assert 'LOOK AROUND' in arm.state.message and 'FLY IT YOURSELF' in arm.state.message
    arm.run(50, along=1.0)
    assert len(arm.sent) == before                   # it stays for the answer
    arm.press(BUTTON_ASSIST_LOOK)
    look = arm.node.assist_look
    assert look.ring == 1 and len(look.spots) == 6
    looked = []
    for _ in range(len(look.spots) + 1):
        arm.until(lambda: arm.node.assist_planning is None)
        if arm.state.phase == assist.PHASE_NOT_FOUND:
            break
        travel(arm)
        tcp = arm.tcp()
        looked.append(math.hypot(tcp.p[0] - look.spot[0], tcp.p[1] - look.spot[1]))
        look_done(arm)
    # Each spot of the ring, over it or, past pointing straight down, looking
    # at it from nearer the base (measured 2026-11-18: 3 cm at the furthest).
    assert len(looked) == 6 and max(looked) < 0.05, looked
    assert arm.state.phase == assist.PHASE_NOT_FOUND
    arm.press(BUTTON_ASSIST_LOOK)
    assert arm.node.assist_look.ring == 2


def test_fly_it_yourself_gives_the_arm_back_and_going_on_looks_again(arm):
    roughly(arm, LOST)
    go(arm, ('lost_block', 'move_to'))
    travel(arm)
    look_done(arm)
    arm.press(BUTTON_ASSIST_TOGGLE)                  # FLY IT YOURSELF
    assert arm.node.mode == MODE_HEAD and arm.node.assist_look is None and arm.state.paused
    arm.press(BUTTON_ASSIST_TOGGLE)
    arm.until(lambda: arm.node.assist_planning is None)
    assert arm.node.assist_look.ring == 0 and arm.state.phase == assist.PHASE_LOOKING


def test_a_spot_the_arm_cannot_look_from_is_passed_over(arm):
    """In the far corner, 0.5 m out: no look from there, and no refusal of the step."""
    roughly(arm, ('far_block', 'object', 'box', (0.355, 0.355, 0.015), (0.03, 0.03, 0.03)))
    go(arm, ('far_block', 'move_to'))
    before = len(arm.sent)
    arm.until(lambda: arm.node.assist_planning is None)
    assert arm.state.phase == assist.PHASE_NOT_FOUND and len(arm.sent) == before
    assert list(arm.state.status) == [assist.STATUS_CURRENT]


def test_look_around_does_nothing_unless_it_was_asked(arm):
    roughly(arm, LOST)
    go(arm, ('lost_block', 'move_to'))
    arm.press(BUTTON_ASSIST_LOOK)
    assert arm.node.assist_look.ring == 0 and arm.state.phase == assist.PHASE_LOOKING


# --- the raised floor (2026-11-30) ------------------------------------------------
#
# The enclosure's floor is 70 mm up, where joint 1 begins, and Block Tower
# Training moved for it (arm_gazebo's block_stacking.yaml): pedestals 0.17 m
# out at 10, 40 and 70 deg, the pad 0.17 m out at -50 deg and 10 mm tall.
# Centres as the twin reports them, over the floor read from enclosure.yaml.

def raised_scene(floor):
    cube = (0.03, 0.03, 0.03)
    stand = (0.044, 0.044, 0.035)
    places = {'red': (0.167, 0.030), 'green': (0.130, 0.109), 'blue': (0.058, 0.160)}
    out = [('pad', 'place', 'cylinder', (0.109, -0.130, floor + 0.005), (0.07, 0.07, 0.010))]
    for colour, (x, y) in places.items():
        out.append((f'pedestal_{colour}', 'place', 'cylinder', (x, y, floor + 0.0175), stand))
        out.append((f'{colour}_block', 'object', 'box', (x, y, floor + 0.050), cube))
    return out


@pytest.fixture
def raised_arm(ros, urdf, shipped_bounds):
    params = [Parameter('robot_description', Parameter.Type.STRING, urdf),
              Parameter('tip_link', Parameter.Type.STRING, 'tcp'),
              Parameter('default_mode', Parameter.Type.STRING, 'HEAD')]
    params += [Parameter(n, Parameter.Type.DOUBLE_ARRAY, [float(v) for v in value])
               for n, value in shipped_bounds.items() if n != 'floor_z']
    node = CartesianTeleop(parameter_overrides=params)
    live = Arm(node)
    live.feedback(START)
    node._on_objects(scene(raised_scene(shipped_bounds['floor_z'])))
    yield live
    node.destroy_node()


def test_block_tower_training_on_the_raised_floor_is_flown_whole(raised_arm, shipped_bounds):
    """
    The mission's own six MOVE TOs, the student grabbing and letting go by hand.

    Its plan (block_tower/mission.json): over each block, then over where it
    goes. Each step is reached, pointing down or tilted (a MOVE TO goes to
    tilted where straight down is out of reach, assist.py), with the blocks
    where the twin would report them: in the jaws once grabbed, on the tower
    once let go. PICK UP and PUT DOWN are not the mission's: a PUT DOWN onto
    the 10 mm pad was refused wherever the pad was probed (2026-11-30), the
    flexible gripper's jaws reaching below the block it holds (inferred).
    """
    arm, floor = raised_arm, shipped_bounds['floor_z']
    cube = (0.03, 0.03, 0.03)
    things = {t[0]: t for t in raised_scene(floor)}
    steps = [('red_block', 'grab'), ('pad', 'drop'), ('green_block', 'grab'),
             ('red_block', 'drop'), ('blue_block', 'grab'), ('green_block', 'drop')]
    go(arm, *[(name, 'move_to') for name, _ in steps])
    top, pad_xy, held = floor + 0.010, things['pad'][3][:2], None
    for i, (name, what) in enumerate(steps):
        assert arm.state.phase == assist.PHASE_TRAVELLING, (i, name, arm.state.message)
        travel(arm)
        tcp = arm.tcp()
        assert tcp.p[2] > top, (i, name, tcp.p[2])
        if what == 'grab':
            held = name
            things[name] = (name, 'object', 'box', (tcp.p[0], tcp.p[1], tcp.p[2] - 0.01), cube)
        else:
            things[held] = (held, 'object', 'box', (pad_xy[0], pad_xy[1], top + 0.015), cube)
            top, held = top + 0.03, None
        arm.node._on_objects(scene(list(things.values())))
        arm.press(BUTTON_ASSIST_CONFIRM)
        if i < len(steps) - 1:
            arm.until(lambda: arm.node.assist_planning is None)
    assert arm.state.phase == assist.PHASE_DONE
    assert list(arm.state.status) == [assist.STATUS_REACHED] * len(steps)
