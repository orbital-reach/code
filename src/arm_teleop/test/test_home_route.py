"""
HOME's way home (D-076, home_route): up, across high, and straight down into HOME.

Nothing tells teleop where the things in the enclosure stand, so HOME lifts
the tool straight up first, crosses no lower than the lower of its two
lifted ends, and comes straight down into HOME; it goes straight back
along PARK's line, and straight when close by.

Run against the real arm as the station flies it: the myCobot 280 with the
adaptive gripper (robot.launch.xml's default tool) to its tcp, the shipped
enclosure, and HOME and the gripper's rest pose from arm_hardware's config
in the source tree, as test_park.py is. The starts were found by search on
2026-11-18 and measured with this code the same day.
"""
import math
import pathlib
import random

from ament_index_python.packages import get_package_share_directory
from arm_teleop import home_route as hr
from arm_teleop.cartesian_teleop import (
    BODY_SKIN, BODY_TOLERANCE, build_chain, BUTTON_GO_HOME, CartesianTeleop,
    LIMIT_CLAMP_TOL, LinkHull, MODE_HOME, NUM_AXES, plan_joint_path,
)
import numpy as np
import PyKDL as kdl
import pytest
import rclpy
from rclpy.parameter import Parameter
from sensor_msgs.msg import JointState, Joy
from urdf_parser_py.urdf import URDF
import xacro
import yaml

SRC = pathlib.Path(__file__).resolve().parents[2]
REAL_ARM = yaml.safe_load(
    (SRC / 'arm_hardware' / 'config' / 'mycobot_teleop.yaml').read_text()
)['cartesian_teleop']['ros__parameters']
# The enclosure as it was until 2026-11-30, with its floor at the base's
# bottom (z 0), where the starts below and the gripper's rest pose were
# found. The real floor is 70 mm higher (enclosure_real_floor.yaml), where every one of
# them lies under it, and PARK refuses that rest pose (PARK_BELOW_FLOOR).
# HOME's way home does not depend on the floor's height, so it is tested
# here as it was measured: on the table, with these bounds.
SHIPPED = yaml.safe_load(
    (SRC / 'arm_description' / 'config' / 'enclosure_real_floor.yaml').read_text()
)['cartesian_teleop']['ros__parameters']
BOUNDS = {'ee_bounds_min': [-0.361, -0.361, 0.020],
          'ee_bounds_max': [0.361, 0.361, 0.767],
          'body_bounds_min': [-0.371, -0.371, 0.010],
          'body_bounds_max': [0.371, 0.371, 0.777],
          'floor_z': 0.0}
HOME = [float(v) for v in REAL_ARM['home_positions']]
PARK = [float(v) for v in REAL_ARM['park_positions_adaptive_gripper']]
# The tool 5 cm up behind the arm, 14 deg off straight down. HOME's old
# straight line from here took it 19.6 cm across the floor while under 8 cm.
LOW = [-2.6224, -1.9254, 1.6257, -1.078, -0.1578, -0.2991]
# The tool held out level, 89 deg off straight down, 5.5 cm up: holding
# that, the arm cannot rise, so its lift has to tilt it (4 steps over 3 deg).
TILTED = [-1.7009, 1.4428, 0.1906, 1.5324, 1.1754, -1.0011]
# The tool 4 cm up: between the top of its lift and the top of HOME's
# column, a crossing planned round the walls alone sinks 7.6 cm under the
# floor this one keeps to.
DIPPER = [0.4625, 0.8577, -2.5819, -0.865, -0.307, -0.8297]
NUM_BUTTONS = 24


class RealArm:
    """The real arm's kinematics and guard, as callables for home_route."""

    def __init__(self):
        share = pathlib.Path(get_package_share_directory('arm_description'))
        doc = xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                                 mappings={'robot_model': 'mycobot_280',
                                           'end_effector': 'adaptive_gripper'})
        self.urdf = doc.toxml()
        robot = URDF.from_xml_string(self.urdf)
        # Kept as attributes for as long as the solvers: a PyKDL solver
        # outlives a chain it was built on with wrong answers, not an error.
        self.chain, _, self.limits, _ = build_chain(robot, 'base_link', 'tcp')
        self.hull = LinkHull(robot, 'base_link', 'tcp')
        self.fk_solver = kdl.ChainFkSolverPos_recursive(self.chain)
        self.hold_solver = kdl.ChainIkSolverPos_LMA(self.chain, np.ones(6), 1e-10)
        self.free_solver = kdl.ChainIkSolverPos_LMA(
            self.chain, np.array([1.0, 1.0, 1.0, 0.0, 0.0, 0.0]), 1e-10)
        self.lo = np.array(BOUNDS['body_bounds_min'])
        self.hi = np.array(BOUNDS['body_bounds_max'])

    @staticmethod
    def jnt(q):
        a = kdl.JntArray(len(q))
        for i, v in enumerate(q):
            a[i] = v
        return a

    def fk(self, q):
        f = kdl.Frame()
        self.fk_solver.JntToCart(self.jnt(q), f)
        return f

    def ik(self, frame, seed, hold):
        out = kdl.JntArray(6)
        solver = self.hold_solver if hold else self.free_solver
        if solver.CartToJnt(self.jnt(seed), frame, out) < 0 and hold:
            return None
        q = [out[i] for i in range(6)]
        if any(v < a - LIMIT_CLAMP_TOL or v > b + LIMIT_CLAMP_TOL
               for v, (a, b) in zip(q, self.limits)):
            return None
        return [min(max(v, a), b) for v, (a, b) in zip(q, self.limits)]

    def violation(self, q):
        return self.hull.violation(self.fk_solver, self.jnt(q), self.lo, self.hi)[0]

    def clear(self, q):
        return hr.clearance(self.hull.points(self.fk_solver, self.jnt(q)))

    def valid_from(self, q0):
        """Return HOME's own rule: no link further outside the walls than at q0."""
        start = self.violation(q0)
        return lambda q: self.violation(q) <= start + BODY_TOLERANCE

    def plan(self, a, b, valid, max_iters):
        return plan_joint_path(a, b, self.limits, valid, random.Random(0), max_iters)

    def route(self, q0, park=PARK, plan=None):
        return drive(hr.plan_home(q0, HOME, self.fk, self.ik, self.valid_from(q0),
                                  self.clear, plan or self.plan, park_q=park))

    def old(self, q0):
        """Plan HOME's way before D-076: plan_joint_path round the walls alone."""
        return drive(self.plan(q0, HOME, self.valid_from(q0), None))

    def lift(self, q0, cap=math.inf, valid=None, clear=None):
        return drive(hr.lift(q0, self.fk, self.ik, valid or self.valid_from(q0),
                             clear or self.clear, cap))

    def xy(self, q):
        p = self.fk(q).p
        return np.array([p[0], p[1]])

    def z(self, q):
        return self.fk(q).p[2]

    def sideways_under(self, q0, path, height):
        """How far the tool moves across the floor while under `height`, m."""
        qs = dense([q0] + list(path), 0.01)
        total = 0.0
        for a, b in zip(qs, qs[1:]):
            if self.z(a) < height and self.z(b) < height:
                total += float(np.hypot(*(self.xy(b) - self.xy(a))))
        return total


def drive(gen):
    try:
        while True:
            next(gen)
    except StopIteration as done:
        return done.value


def dense(qs, step):
    out = []
    for a, b in zip(qs, qs[1:]):
        a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
        n = max(1, int(math.ceil(float(np.max(np.abs(b - a))) / step)))
        out += [list(a + (b - a) * (k / n)) for k in range(n)]
    out.append(list(qs[-1]))
    return out


@pytest.fixture(scope='module')
def arm():
    return RealArm()


def test_only_the_floor_and_ceiling_differ_from_the_shipped_enclosure():
    for key in ('ee_bounds_min', 'ee_bounds_max', 'body_bounds_min', 'body_bounds_max'):
        assert BOUNDS[key][:2] == pytest.approx(SHIPPED[key][:2]), key
    assert SHIPPED['floor_z'] > BOUNDS['floor_z']


def test_the_starts_are_low_inside_the_walls_and_as_described(arm):
    for q0 in (LOW, TILTED):
        assert arm.violation(q0) <= BODY_SKIN
        assert arm.z(q0) < 0.06
    assert arm.sideways_under(LOW, arm.old(LOW), 0.08) > 0.15


# --- the pieces -------------------------------------------------------------

def test_clearance_counts_only_what_is_out_past_the_base():
    pts = [[0.0, 0.0, -1.0], [0.05, 0.0, -0.5], [0.2, 0.0, 0.3], [0.0, -0.1, 0.12]]
    assert hr.clearance(pts) == pytest.approx(0.12)


def test_clearance_of_nothing_out_past_the_base_is_infinite():
    assert hr.clearance([[0.0, 0.0, 0.0], [0.03, 0.04, -0.2]]) == math.inf
    assert hr.clearance(np.empty((0, 3))) == math.inf


def test_near_line_takes_the_largest_joint_gap_from_the_segment():
    a, b = [0.0, 0.0], [1.0, 0.0]
    assert hr.near_line([0.5, 0.09], a, b, 0.1)
    assert not hr.near_line([0.5, 0.11], a, b, 0.1)
    # Beyond an end it is measured from that end, not from the line on.
    assert not hr.near_line([1.2, 0.0], a, b, 0.1)
    assert hr.near_line([-0.05, 0.05], a, b, 0.1)
    assert hr.near_line([0.3, 0.3], a, a, 0.3)


def test_plan_joint_path_gives_up_after_max_iters():
    """A wall between two points: no way round in one iteration, one in the default."""
    limits = [(-1.0, 1.0), (-1.0, 1.0)]

    def valid(q):
        return not (abs(q[0]) < 0.1 and q[1] < 0.5)

    start, goal = [-0.5, 0.0], [0.5, 0.0]
    assert drive(plan_joint_path(start, goal, limits, valid, random.Random(0), 1)) is None
    assert drive(plan_joint_path(start, goal, limits, valid, random.Random(0))) is not None


# --- up ---------------------------------------------------------------------

def test_from_low_down_the_tool_goes_straight_up_first(arm):
    path, how, _ = arm.route(LOW)
    assert how == hr.ROUTE_OVER
    up = arm.lift(LOW, cap=arm.clear(arm.lift(HOME)[-1]))
    assert len(up) == 55
    assert path[:len(up)] == up
    zs = [arm.z(LOW)] + [arm.z(q) for q in up]
    assert all(b - a == pytest.approx(hr.LIFT_STEP, abs=1e-4) for a, b in zip(zs, zs[1:]))
    assert all(np.hypot(*(arm.xy(q) - arm.xy(LOW))) < 1e-3 for q in up)
    assert zs[-1] - zs[0] > 0.25


def test_while_it_can_the_lift_holds_the_tools_orientation(arm):
    up = arm.lift(LOW)
    turns = [hr.turn_between(arm.fk(a).M, arm.fk(b).M) for a, b in zip([LOW] + up, up)]
    assert max(turns) <= hr.HOLD_TOL


def test_a_tool_held_out_level_tilts_a_little_at_a_time(arm):
    up = arm.lift(TILTED)
    turns = [hr.turn_between(arm.fk(a).M, arm.fk(b).M) for a, b in zip([TILTED] + up, up)]
    assert sum(t > hr.HOLD_TOL for t in turns) >= 1, 'holding would have done'
    assert max(turns) <= hr.TILT_STEP + 1e-9
    assert arm.z(up[-1]) - arm.z(TILTED) > 0.3
    # Holding the tool level, it rises 1 cm and no more (measured: 2 steps).
    held = drive(hr.lift(TILTED, arm.fk, lambda f, s, hold: arm.ik(f, s, True) if hold else None,
                         arm.valid_from(TILTED), arm.clear))
    assert len(held) <= 2


def test_the_lift_stops_where_the_arm_is_not_allowed(arm):
    ceiling = arm.z(LOW) + 0.05
    up = arm.lift(LOW, valid=lambda q: arm.z(q) <= ceiling + 1e-9)
    assert len(up) == 10
    assert arm.z(up[-1]) == pytest.approx(ceiling, abs=1e-4)


def test_the_lift_stops_once_it_is_as_high_as_asked(arm):
    cap = arm.clear(LOW) + 0.05
    up = arm.lift(LOW, cap=cap)
    assert arm.clear(up[-1]) >= cap > arm.clear(up[-2])


def test_the_lift_stops_before_the_arm_would_come_lower(arm):
    assert arm.lift(LOW, clear=lambda q: -arm.z(q)) == []


# --- across and down -------------------------------------------------------

def test_it_crosses_where_the_old_straight_line_dragged_the_tool_along_low(arm):
    path, how, _ = arm.route(LOW)
    assert how == hr.ROUTE_OVER
    assert arm.sideways_under(LOW, arm.old(LOW), 0.08) > 0.15
    assert arm.sideways_under(LOW, path, 0.08) < 0.005


@pytest.mark.parametrize('q0', [LOW, TILTED], ids=['low', 'tilted'])
def test_the_arm_never_comes_lower_than_where_it_started(arm, q0):
    """Lower than its start or HOME, whichever is lower: both are ends it must reach."""
    path, how, floor = arm.route(q0)
    assert how == hr.ROUTE_OVER
    lowest_end = min(arm.clear(q0), arm.clear(HOME))
    assert min(arm.clear(q) for q in dense([q0] + path, 0.005)) >= lowest_end - 1e-9
    assert floor > lowest_end + 0.1


@pytest.mark.parametrize('q0', [LOW, TILTED, DIPPER], ids=['low', 'tilted', 'dipper'])
def test_the_crossing_keeps_to_its_floor(arm, q0):
    path, how, floor = arm.route(q0)
    assert how == hr.ROUTE_OVER
    up = arm.lift(q0, cap=arm.clear(arm.lift(HOME)[-1]))
    down = arm.lift(HOME)
    crossing = path[len(up) - 1:len(path) - len(down)]
    assert crossing[0] == up[-1] and crossing[-1] == down[-1]
    assert min(arm.clear(q) for q in dense(crossing, 0.005)) >= floor - 1e-9


def test_a_crossing_round_the_walls_alone_would_sink_under_the_floor(arm):
    """The case the floor is for: DIPPER's crossing without it, from the same two tops."""
    _, _, floor = arm.route(DIPPER)
    down = arm.lift(HOME)
    a, b = arm.lift(DIPPER, cap=arm.clear(down[-1]))[-1], down[-1]
    loose = arm.plan(a, b, arm.valid_from(DIPPER), hr.CROSS_MAX_ITERS)
    sunk = min(arm.clear(q) for q in dense([a] + [list(w) for w in drive(loose)], 0.005))
    assert sunk < floor - 0.05


def test_it_comes_straight_down_into_home(arm):
    path, _, _ = arm.route(LOW)
    down = arm.lift(HOME)
    assert len(down) == 51
    tail = path[-len(down):]
    assert tail == list(reversed(down[:-1])) + [HOME]
    assert all(np.hypot(*(arm.xy(q) - arm.xy(HOME))) < 1e-3 for q in tail)
    zs = [arm.z(q) for q in tail]
    assert all(b < a for a, b in zip(zs, zs[1:]))
    assert zs[0] - arm.z(HOME) > 0.24


@pytest.mark.parametrize('q0', [LOW, TILTED, PARK, HOME, [HOME[0] + 0.3] + HOME[1:]],
                         ids=['low', 'tilted', 'rest', 'home', 'turned'])
def test_every_route_ends_exactly_at_home(arm, q0):
    path, _, _ = arm.route(q0)
    assert path[-1] == HOME


def test_the_same_start_plans_the_same_way(arm):
    assert arm.route(TILTED) == arm.route(TILTED)


# --- the straight ways -----------------------------------------------------

def test_from_the_rest_pose_it_goes_back_along_parks_line(arm):
    """TURN ARM ON's move: the station presses HOME on an arm woken at rest."""
    path, how, _ = arm.route(PARK)
    assert how == hr.ROUTE_PARK_LINE
    assert path == [list(q) for q in arm.old(PARK)] == [HOME]


def test_partway_down_parks_line_it_goes_back_up_it(arm):
    q0 = [h + 0.5 * (p - h) for h, p in zip(HOME, PARK)]
    path, how, _ = arm.route(q0)
    assert how == hr.ROUTE_PARK_LINE
    assert path == [HOME]


def test_a_little_off_parks_line_counts_as_on_it_and_further_does_not(arm):
    assert arm.route([PARK[0] + 0.09] + PARK[1:])[1] == hr.ROUTE_PARK_LINE
    assert arm.route([PARK[0] + 0.11] + PARK[1:])[1] == hr.ROUTE_OVER


def test_with_no_rest_pose_the_rest_pose_is_flown_up_out_of(arm):
    assert arm.route(PARK, park=None)[1] == hr.ROUTE_OVER


def test_close_to_home_it_goes_straight(arm):
    assert arm.route(HOME, park=None)[:2] == ([HOME], hr.ROUTE_NEAR)
    near = [HOME[0] + 0.03] + HOME[1:]
    assert np.hypot(*(arm.xy(near) - arm.xy(HOME))) < hr.SHORT_HOP
    assert arm.route(near, park=None)[:2] == ([HOME], hr.ROUTE_NEAR)


def test_further_along_than_a_short_hop_it_goes_over(arm):
    turned = [HOME[0] + 0.3] + HOME[1:]
    assert [list(q) for q in arm.old(turned)] == [HOME], 'the straight line is open'
    assert np.hypot(*(arm.xy(turned) - arm.xy(HOME))) > hr.SHORT_HOP
    assert arm.route(turned, park=None)[1] == hr.ROUTE_OVER


# --- when the crossing cannot be planned ------------------------------------

def test_a_crossing_it_cannot_plan_goes_the_old_way(arm):
    asked = []

    def plan(a, b, valid, max_iters):
        asked.append(max_iters)
        if max_iters is not None:
            return iter(())          # a generator that returns None at once
        return arm.plan(a, b, valid, max_iters)

    path, how, floor = arm.route(LOW, plan=plan)
    assert asked == [hr.CROSS_MAX_ITERS, None]
    assert (path, how, floor) == ([list(q) for q in arm.old(LOW)], hr.ROUTE_DIRECT, None)


def test_with_no_way_at_all_there_is_no_path(arm):
    path, how, _ = arm.route(LOW, plan=lambda a, b, valid, max_iters: iter(()))
    assert path is None and how == hr.ROUTE_DIRECT


# --- in teleop --------------------------------------------------------------

@pytest.fixture
def node(arm):
    rclpy.init()
    params = [Parameter('robot_description', Parameter.Type.STRING, arm.urdf),
              Parameter('tip_link', Parameter.Type.STRING, 'tcp'),
              Parameter('end_effector', Parameter.Type.STRING, 'adaptive_gripper'),
              Parameter('home_positions', Parameter.Type.DOUBLE_ARRAY, HOME),
              Parameter('park_positions_adaptive_gripper', Parameter.Type.DOUBLE_ARRAY, PARK)]
    params += [Parameter(name, Parameter.Type.DOUBLE, float(value))
               if isinstance(value, (int, float)) else
               Parameter(name, Parameter.Type.DOUBLE_ARRAY, [float(v) for v in value])
               for name, value in BOUNDS.items()]
    n = CartesianTeleop(parameter_overrides=params)
    yield n
    n.destroy_node()
    rclpy.shutdown()


def _joy(node, buttons=()):
    msg = Joy()
    msg.header.stamp = node.get_clock().now().to_msg()
    msg.axes = [0.0] * NUM_AXES
    msg.buttons = [0] * NUM_BUTTONS
    for index in buttons:
        msg.buttons[index] = 1
    node._on_joy(msg)


def _feedback(node, q):
    msg = JointState()
    msg.name = list(node.joint_names)
    msg.position = [float(v) for v in q]
    node._on_joint_states(msg)


def test_teleops_home_lifts_the_tool_first_and_ends_at_home(arm, node):
    sent = []
    node.traj_pub.publish = lambda msg: sent.append(list(msg.points[0].positions))
    _feedback(node, LOW)
    _joy(node, (BUTTON_GO_HOME,))
    _joy(node)
    assert node.mode == MODE_HOME
    for _ in range(20000):
        if node.mode != MODE_HOME:
            break
        _joy(node)
        _feedback(node, node.q_cmd)
        node._tick()
    else:
        raise AssertionError('still going home')
    assert sent[-1] == pytest.approx(HOME, abs=1e-9)
    risen = [q for q in sent if arm.z(q) < arm.z(LOW) + 0.2]
    assert len(risen) > 10
    # Every command until the tool is 20 cm up keeps it over where it was.
    first_high = next(i for i, q in enumerate(sent) if arm.z(q) >= arm.z(LOW) + 0.2)
    assert all(np.hypot(*(arm.xy(q) - arm.xy(LOW))) < 2e-3 for q in sent[:first_high])
