"""
The absolute set topics, driven through the real node.

`docs/station-contracts.md` section 4 freezes these: the operator station's
control panel needs to say *what it wants*, not "the other one". A button only
knows how to flip, and a flip is wrong the moment either end misses an edge -
an on-screen switch drawn from latched state would then sit permanently
opposite the arm.

The claims worth holding up are:

- each topic reaches the SAME private setter the /joy button already calls, so
  the two can never diverge, and
- each is idempotent, because a panel is free to re-send what it believes.

Like `test_head_mode.py`, these stand up an actual CartesianTeleop rather than
reimplementing the dispatch, since dispatch is the whole feature.
"""
import math
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import (
    AXIS_JOINT_JOG, AXIS_LINEAR,
    BUTTON_ENCLOSURE, BUTTON_GRAVITY_LOCK, BUTTON_HALT, BUTTON_HEAD_MODE,
    BUTTON_LOCK_HORIZONTAL, BUTTON_SPEED_FAST, BUTTON_SPEED_FASTEST,
    BUTTON_SPEED_NORMAL,
    BUTTON_SPEED_SLOW, CartesianTeleop, HEADING_LOCK_DOWN,
    HEADING_LOCK_HORIZONTAL, HEADING_LOCK_NONE, MODE_ASSIST, MODE_CARTESIAN, MODE_HEAD,
    MODE_HOME, MODE_JOINT_EDIT, NUM_AXES, SPEED_FAST, SPEED_FASTEST,
    SPEED_NORMAL, SPEED_SLOW,
    TICK_RATE_HZ,
)
import pytest
import rclpy
from rclpy.parameter import Parameter
from sensor_msgs.msg import JointState, Joy
from std_msgs.msg import Bool, String
import xacro

NUM_BUTTONS = 20
HOME = [0.0, 0.11, -2.02, 1.00, -0.10, -0.10]


@pytest.fixture(scope='module')
def urdf():
    share = pathlib.Path(get_package_share_directory('arm_description'))
    doc = xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                             mappings={'robot_model': 'mycobot_280',
                                       'end_effector': 'none'})
    return doc.toxml()


class Arm:
    """A live CartesianTeleop, with what it published recorded."""

    def __init__(self, node):
        self.node = node
        self.sent = []
        self.modes = []
        self.enclosure = []
        self.halted = []
        self.locks = []
        self.speeds = []
        node.traj_pub.publish = self.sent.append
        node.mode_pub.publish = lambda msg: self.modes.append(msg.data)
        node.enclosure_pub.publish = lambda msg: self.enclosure.append(msg.data)
        node.halted_pub.publish = lambda msg: self.halted.append(msg.data)
        node.heading_lock_pub.publish = lambda msg: self.locks.append(msg.data)
        node.speed_pub.publish = lambda msg: self.speeds.append(msg.data)

    # -- input -------------------------------------------------------------

    def joy(self, buttons=()):
        msg = Joy()
        msg.header.stamp = self.node.get_clock().now().to_msg()
        msg.axes = [0.0] * NUM_AXES
        msg.buttons = [0] * NUM_BUTTONS
        for index in buttons:
            msg.buttons[index] = 1
        self.node._on_joy(msg)

    def press(self, *buttons):
        self.joy(buttons=buttons)
        self.joy()

    def hold(self, axes, ticks):
        """
        Hold axes (index -> value) for `ticks` ticks; return each tick's step.

        Joy and joint state are re-sent every tick, as test_head_mode's run()
        does, so the staleness guards never fire.
        """
        steps = []
        for _ in range(ticks):
            msg = Joy()
            msg.header.stamp = self.node.get_clock().now().to_msg()
            msg.axes = [0.0] * NUM_AXES
            for index, value in axes.items():
                msg.axes[index] = value
            msg.buttons = [0] * NUM_BUTTONS
            self.node._on_joy(msg)
            before = list(self.node.q_cmd)
            self.feedback(self.node.q_cmd)
            self.node._tick()
            steps.append([abs(a - b) for a, b in zip(self.node.q_cmd, before)])
        return steps

    def tool(self):
        p = self.node._fk(self.node.q_cmd).p
        return [p[0], p[1], p[2]]

    def feedback(self, q):
        msg = JointState()
        msg.name = list(self.node.joint_names)
        msg.position = [float(v) for v in q]
        self.node._on_joint_states(msg)

    # -- the topics under test ---------------------------------------------

    def set_mode(self, value):
        self.node._on_set_mode(String(data=value))

    def set_heading_lock(self, value):
        self.node._on_set_heading_lock(String(data=value))

    def set_gravity_lock(self, value):
        self.node._on_set_gravity_lock(Bool(data=value))

    def set_enclosure(self, value):
        self.node._on_set_enclosure(Bool(data=value))

    def set_halted(self, value):
        self.node._on_set_halted(Bool(data=value))

    def set_speed(self, value):
        self.node._on_set_speed(String(data=value))


@pytest.fixture
def arm(urdf):
    rclpy.init()
    node = CartesianTeleop(parameter_overrides=[
        Parameter('robot_description', Parameter.Type.STRING, urdf),
    ])
    live = Arm(node)
    live.feedback(HOME)
    yield live
    node.destroy_node()
    rclpy.shutdown()


# --- mode ------------------------------------------------------------------

@pytest.mark.parametrize('mode', [MODE_HEAD, MODE_JOINT_EDIT, MODE_HOME,
                                  MODE_CARTESIAN, MODE_ASSIST])
def test_every_mode_in_the_contract_can_be_set(arm, mode):
    arm.set_mode(mode)
    assert arm.node.mode == mode


# --- Fly the hand switched off (D-041) ----------------------------------------

def _station_arm(urdf, **params):
    """
    Make a CartesianTeleop as the station's launches start it.

    In HEAD, with CARTESIAN refused (D-041).
    """
    overrides = [Parameter('robot_description', Parameter.Type.STRING, urdf),
                 Parameter('default_mode', Parameter.Type.STRING, MODE_HEAD),
                 Parameter('fly_the_hand', Parameter.Type.BOOL, False)]
    for name, value in params.items():
        kind = (Parameter.Type.BOOL if isinstance(value, bool)
                else Parameter.Type.STRING)
        overrides = [o for o in overrides if o.name != name]
        overrides.append(Parameter(name, kind, value))
    return CartesianTeleop(parameter_overrides=overrides)


@pytest.fixture
def station_arm(urdf):
    rclpy.init()
    node = _station_arm(urdf)
    live = Arm(node)
    live.feedback(HOME)
    yield live
    node.destroy_node()
    rclpy.shutdown()


def test_the_station_arm_starts_in_point_the_head(station_arm):
    assert station_arm.node.mode == MODE_HEAD


def test_set_mode_cannot_reach_fly_the_hand(station_arm):
    station_arm.set_mode(MODE_CARTESIAN)
    assert station_arm.node.mode == MODE_HEAD
    assert MODE_CARTESIAN not in station_arm.modes


def test_the_head_mode_toggle_cannot_reach_fly_the_hand(station_arm):
    """The keyboard's m, or any /joy source pressing button 11."""
    station_arm.press(BUTTON_HEAD_MODE)
    assert station_arm.node.mode == MODE_HEAD


@pytest.mark.parametrize('away', [MODE_JOINT_EDIT, MODE_HOME])
def test_coming_back_from_one_joint_or_home_lands_in_point_the_head(
        station_arm, away):
    station_arm.set_mode(away)
    assert station_arm.node.mode == away
    station_arm.node._set_mode(station_arm.node.base_mode)
    assert station_arm.node.mode == MODE_HEAD


def test_the_other_modes_still_work_with_fly_the_hand_off(station_arm):
    for mode in (MODE_JOINT_EDIT, MODE_HEAD, MODE_HOME):
        station_arm.set_mode(mode)
        assert station_arm.node.mode == mode


def test_starting_in_fly_the_hand_with_it_off_is_refused(urdf):
    """A launch that asks for both is a mistake to stop at, not to guess at."""
    rclpy.init()
    try:
        with pytest.raises(RuntimeError, match='fly_the_hand'):
            _station_arm(urdf, default_mode=MODE_CARTESIAN)
    finally:
        rclpy.shutdown()


def test_fly_the_hand_is_on_unless_a_launch_says_otherwise(arm):
    """Every caller but the station's launches is unchanged."""
    assert arm.node.fly_the_hand is True
    arm.set_mode(MODE_HEAD)
    arm.press(BUTTON_HEAD_MODE)
    assert arm.node.mode == MODE_CARTESIAN


def test_setting_a_mode_publishes_it(arm):
    arm.set_mode(MODE_HEAD)
    assert arm.modes[-1] == MODE_HEAD


def test_an_unknown_mode_is_ignored(arm):
    arm.set_mode(MODE_HEAD)
    arm.set_mode('TELEPORT')
    assert arm.node.mode == MODE_HEAD, 'a typo changed the mode'


def test_an_unknown_mode_does_not_take_the_node_down(arm):
    """This topic is reachable by anything on the network."""
    for junk in ('', '   ', 'cartesian mode please', '42', 'HEAD\x00'):
        arm.set_mode(junk)
    assert arm.node.mode == MODE_CARTESIAN


def test_mode_is_case_and_space_insensitive(arm):
    arm.set_mode('  head  ')
    assert arm.node.mode == MODE_HEAD


def test_setting_the_mode_it_is_already_in_changes_nothing(arm):
    arm.set_mode(MODE_HEAD)
    before = len(arm.modes)
    arm.set_mode(MODE_HEAD)
    assert len(arm.modes) == before, 'an idempotent set republished'


def test_the_button_and_the_topic_agree(arm):
    """The whole point: one setter, so a toggle and a set cannot diverge."""
    arm.set_mode(MODE_HEAD)
    assert arm.node.mode == MODE_HEAD
    arm.press(BUTTON_HEAD_MODE)          # toggles HEAD -> CARTESIAN
    assert arm.node.mode == MODE_CARTESIAN
    arm.set_mode(MODE_HEAD)
    assert arm.node.mode == MODE_HEAD


# --- heading lock ----------------------------------------------------------

# A lock lives in HEAD (2026-10-15), so these ask for one there.

@pytest.mark.parametrize('lock', [HEADING_LOCK_HORIZONTAL, HEADING_LOCK_DOWN,
                                  HEADING_LOCK_NONE])
def test_every_heading_lock_in_the_contract_can_be_set(arm, lock):
    arm.set_mode(MODE_HEAD)
    arm.set_heading_lock(lock)
    assert arm.node.heading_lock == lock


def test_an_unknown_heading_lock_is_ignored(arm):
    arm.set_mode(MODE_HEAD)
    arm.set_heading_lock(HEADING_LOCK_DOWN)
    arm.set_heading_lock('sideways')
    assert arm.node.heading_lock == HEADING_LOCK_DOWN


def test_heading_lock_is_case_and_space_insensitive(arm):
    arm.set_mode(MODE_HEAD)
    arm.set_heading_lock('  GROUND-PARALLEL ')
    assert arm.node.heading_lock == HEADING_LOCK_HORIZONTAL


def test_a_heading_lock_outside_head_is_refused(arm):
    """Refused, not remembered: it would be lit over a head that is not."""
    assert arm.node.mode != MODE_HEAD
    before = len(arm.locks)
    arm.set_heading_lock(HEADING_LOCK_DOWN)
    assert arm.node.heading_lock == HEADING_LOCK_NONE
    assert len(arm.locks) == before, 'a refused lock was published'


# The station lights its lock buttons from /arm_teleop/heading_lock, so every
# change has to be published - including the two the arm makes on its own.

def test_setting_a_heading_lock_publishes_it(arm):
    arm.set_mode(MODE_HEAD)
    arm.set_heading_lock(HEADING_LOCK_HORIZONTAL)
    assert arm.node.heading_lock == HEADING_LOCK_HORIZONTAL
    assert arm.locks[-1] == HEADING_LOCK_HORIZONTAL
    arm.set_heading_lock(HEADING_LOCK_NONE)
    assert arm.locks[-1] == HEADING_LOCK_NONE


def test_the_button_publishes_the_lock_too(arm):
    arm.set_mode(MODE_HEAD)
    arm.press(BUTTON_LOCK_HORIZONTAL)
    assert arm.locks[-1] == HEADING_LOCK_HORIZONTAL


def test_re_sending_a_heading_lock_publishes_nothing(arm):
    arm.set_mode(MODE_HEAD)
    arm.set_heading_lock(HEADING_LOCK_HORIZONTAL)
    before = len(arm.locks)
    arm.set_heading_lock(HEADING_LOCK_HORIZONTAL)
    assert len(arm.locks) == before, 'an idempotent set republished'


def test_a_lock_the_pose_cannot_reach_is_reported_released(arm, monkeypatch):
    """Neither the wrist nor the whole arm can take it (2026-10-15: two plans)."""
    arm.set_mode(MODE_HEAD)
    monkeypatch.setattr(arm.node, '_plan_lock',
                        lambda elevation: (None, 'nothing reaches it'))
    arm.set_heading_lock(HEADING_LOCK_DOWN)
    assert arm.node.heading_lock == HEADING_LOCK_NONE
    assert arm.locks[-1] == HEADING_LOCK_NONE, 'a button would stay lit'


def test_aiming_the_head_keeps_the_lock(arm):
    """It used to release it (until 2026-10-15); a lock holds until Free aim."""
    from arm_teleop.cartesian_teleop import AXIS_HEAD_NOD
    arm.set_mode(MODE_HEAD)
    arm.set_heading_lock(HEADING_LOCK_HORIZONTAL)
    assert arm.node.heading_lock == HEADING_LOCK_HORIZONTAL
    arm.node.lock_goal = None           # the lock has been taken
    before = len(arm.locks)
    axes = [0.0] * NUM_AXES
    axes[AXIS_HEAD_NOD] = 0.5
    arm.node._tick_head(axes)
    assert arm.node.heading_lock == HEADING_LOCK_HORIZONTAL
    assert len(arm.locks) == before


def test_leaving_head_reports_the_lock_released(arm):
    """Leaving Point the head lights Free aim (user, 2026-10-15)."""
    arm.set_mode(MODE_HEAD)
    arm.set_heading_lock(HEADING_LOCK_DOWN)
    assert arm.node.heading_lock == HEADING_LOCK_DOWN
    arm.set_mode(MODE_JOINT_EDIT)
    assert arm.node.heading_lock == HEADING_LOCK_NONE
    assert arm.locks[-1] == HEADING_LOCK_NONE, 'a button would stay lit'


# --- gravity lock ----------------------------------------------------------

def test_gravity_lock_can_be_set_both_ways(arm):
    arm.set_gravity_lock(True)
    assert arm.node.levelled is True
    arm.set_gravity_lock(False)
    assert arm.node.levelled is False


def test_gravity_lock_button_and_topic_agree(arm):
    arm.set_gravity_lock(True)
    arm.press(BUTTON_GRAVITY_LOCK)       # toggles it back off
    assert arm.node.levelled is False


# --- enclosure -------------------------------------------------------------

def test_enclosure_can_be_set_both_ways(arm):
    arm.set_enclosure(False)
    assert arm.node.enclosure_on is False
    arm.set_enclosure(True)
    assert arm.node.enclosure_on is True


def test_setting_the_enclosure_publishes_it(arm):
    arm.set_enclosure(False)
    assert arm.enclosure[-1] is False


def test_resending_the_enclosure_state_republishes_nothing(arm):
    """A panel is free to re-send what it believes; that must stay quiet."""
    arm.set_enclosure(False)
    before = len(arm.enclosure)
    arm.set_enclosure(False)
    arm.set_enclosure(False)
    assert len(arm.enclosure) == before


def test_enclosure_button_and_topic_agree(arm):
    arm.set_enclosure(False)
    arm.press(BUTTON_ENCLOSURE)          # toggles it back on
    assert arm.node.enclosure_on is True


def test_turning_the_enclosure_off_clears_blocked(arm):
    """Nothing is guarding, so nothing can be refusing. See D-013."""
    arm.node.blocked = True
    arm.set_enclosure(False)
    assert arm.node.blocked is False


# --- halt ------------------------------------------------------------------

def test_halt_can_be_set_both_ways(arm):
    arm.set_halted(True)
    assert arm.node.halted is True
    arm.set_halted(False)
    assert arm.node.halted is False


def test_setting_halt_publishes_it(arm):
    arm.set_halted(True)
    assert arm.halted[-1] is True


def test_resending_halt_republishes_nothing(arm):
    arm.set_halted(True)
    before = len(arm.halted)
    arm.set_halted(True)
    assert len(arm.halted) == before


def test_halt_button_and_topic_agree(arm):
    """The halt button was an inline toggle until the set topics landed."""
    arm.set_halted(True)
    assert arm.node.halted is True
    arm.press(BUTTON_HALT)               # toggles it back off
    assert arm.node.halted is False
    arm.set_halted(True)
    assert arm.node.halted is True


def test_halting_drops_a_pending_drag(arm):
    """The behaviour the button had, which the extracted setter must keep."""
    arm.node.jog_goal['wrist'] = 1.0
    arm.set_halted(True)
    assert not arm.node.jog_goal


def test_an_idempotent_halt_does_not_drop_a_drag(arm):
    """Re-sending "halted" must not keep cancelling a drag that survived."""
    arm.set_halted(True)
    arm.node.jog_goal['wrist'] = 1.0
    arm.set_halted(True)
    assert arm.node.jog_goal, 'an idempotent set had a side effect'


# --- speed -----------------------------------------------------------------
#
# The station's Slow / Normal / Fast row. Unlike the switches above, a level
# changes how far every tick may move the arm, so beyond the setter plumbing
# these hold up the two numbers the feature rests on: NORMAL is still the speed
# the operator chose on 2026-10-01, and FAST stays 0.6 of what the slowest
# joint was timed at on 2026-10-07 (SPEED_SHARES).

def ceiling_rad_s(arm):
    return [s * TICK_RATE_HZ for s in arm.node.max_step]


def test_every_start_is_at_normal_speed(arm):
    assert arm.node.speed == SPEED_NORMAL


def test_every_speed_in_the_contract_can_be_set_and_is_published(arm):
    for level in (SPEED_SLOW, SPEED_FAST, SPEED_FASTEST, SPEED_NORMAL):
        arm.set_speed(level)
        assert arm.node.speed == level
        assert arm.speeds[-1] == level


def test_an_unknown_speed_is_ignored(arm):
    arm.set_speed(SPEED_SLOW)
    for junk in ('', '   ', 'ludicrous', '2.0', 'fast!'):
        arm.set_speed(junk)
    assert arm.node.speed == SPEED_SLOW


def test_speed_is_case_and_space_insensitive(arm):
    arm.set_speed('  Fast ')
    assert arm.node.speed == SPEED_FAST


def test_resending_the_speed_republishes_nothing(arm):
    arm.set_speed(SPEED_FAST)
    before = len(arm.speeds)
    arm.set_speed(SPEED_FAST)
    assert len(arm.speeds) == before


def test_each_speed_button_picks_its_own_level(arm):
    """Absolute, like the heading-lock trio: a press says which level."""
    for button, level in ((BUTTON_SPEED_SLOW, SPEED_SLOW),
                          (BUTTON_SPEED_FAST, SPEED_FAST),
                          (BUTTON_SPEED_FASTEST, SPEED_FASTEST),
                          (BUTTON_SPEED_NORMAL, SPEED_NORMAL)):
        arm.press(button)
        assert arm.node.speed == level
        assert arm.speeds[-1] == level


def test_normal_is_still_the_speed_the_operator_chose(arm):
    """
    0.222 rad/s per joint and the 2026-10-01 input scales, exactly.

    The URDF's joint_velocity and SPEED_SHARES[normal] are coupled: NORMAL's
    ceiling is their product times JOINT_SPEED_HEADROOM. This is the test that
    fails when one of them changes without the other.
    """
    assert ceiling_rad_s(arm) == pytest.approx([0.6 * 0.37] * arm.node.n)
    assert arm.node.linear_scale == pytest.approx(0.037)
    assert arm.node.angular_scale == pytest.approx(0.185)
    assert arm.node.joint_jog_scale == pytest.approx(0.185)
    assert arm.node.head_jog_scale == pytest.approx(0.185)


def test_fast_stays_within_what_the_slowest_joint_was_timed_at(arm):
    """0.503 rad/s: joint1 at speed 20, the slowest of six, 2026-10-07."""
    arm.set_speed(SPEED_FAST)
    assert max(ceiling_rad_s(arm)) <= 0.6 * 0.503
    assert min(ceiling_rad_s(arm)) > 0.6 * 0.37, 'FAST is no faster than NORMAL'


def test_fastest_is_faster_than_fast_and_the_bridge_never_trims_it(arm):
    """
    Stay under mycobot_bridge's 21 deg/s slew ceiling (MEASURED_DEGPS).

    A level past it would be cut back there, and released sticks would coast.
    """
    arm.set_speed(SPEED_FAST)
    fast = max(ceiling_rad_s(arm))
    arm.set_speed(SPEED_FASTEST)
    assert max(ceiling_rad_s(arm)) == pytest.approx(1.2 * fast)
    assert max(ceiling_rad_s(arm)) < math.radians(21.0)
    assert max(ceiling_rad_s(arm)) <= 0.503, "past the slowest joint's timed speed"


def test_slow_halves_the_inputs_and_the_ceiling_together(arm):
    normal = (ceiling_rad_s(arm), arm.node.linear_scale, arm.node.joint_jog_scale)
    arm.set_speed(SPEED_SLOW)
    assert ceiling_rad_s(arm) == pytest.approx([c / 2 for c in normal[0]])
    assert arm.node.linear_scale == pytest.approx(normal[1] / 2)
    assert arm.node.joint_jog_scale == pytest.approx(normal[2] / 2)


def test_a_joint_jog_moves_at_its_levels_rate(arm):
    """No IK in JOINT_EDIT, so the step is exactly scale x dt."""
    arm.set_mode(MODE_JOINT_EDIT)
    for level in (SPEED_SLOW, SPEED_NORMAL, SPEED_FAST, SPEED_FASTEST):
        arm.set_speed(level)
        steps = arm.hold({AXIS_JOINT_JOG: 1.0}, 5)
        assert [s[arm.node.selected] for s in steps] == pytest.approx(
            [arm.node.joint_jog_scale * arm.node.dt] * 5), level


def test_a_held_stick_goes_faster_at_each_level_and_never_past_its_ceiling(arm):
    """
    The claim the feature makes to a child: Fast is faster, Slow is slower.

    Inputs alone could not make it true - from this pose a full stick at
    NORMAL is already held to joint4's ceiling, so FAST has to raise the
    ceiling too. Measured on 2026-10-07 at 0.51 and 1.36 of NORMAL; the
    bounds here leave room for the ladder, not for a level that does nothing.
    """
    start = list(arm.node.q_cmd)
    travel = {}
    for level in (SPEED_SLOW, SPEED_NORMAL, SPEED_FAST):
        arm.set_speed(level)
        arm.set_mode(MODE_JOINT_EDIT)       # back to the same start pose,
        arm.node.q_cmd = list(start)        # and a target reseeded from it
        arm.feedback(start)
        arm.set_mode(MODE_CARTESIAN)
        before = arm.tool()
        steps = arm.hold({AXIS_LINEAR[0]: -1.0}, 50)
        for step in steps:
            for moved, ceiling in zip(step, arm.node.max_step):
                assert moved <= ceiling + 1e-12, level
        travel[level] = math.dist(before, arm.tool())
    assert travel[SPEED_SLOW] < 0.7 * travel[SPEED_NORMAL]
    assert travel[SPEED_FAST] > 1.2 * travel[SPEED_NORMAL]


def test_home_walks_at_the_levels_ceiling(arm):
    """HOME steps by the ceiling, so Slow has to reach it or HOME ignores Slow."""
    arm.set_mode(MODE_JOINT_EDIT)
    arm.hold({AXIS_JOINT_JOG: 1.0}, 60)     # take joint1 away from home
    arm.set_speed(SPEED_SLOW)
    arm.set_mode(MODE_HOME)
    biggest = 0.0
    # 3000 ticks: HOME goes up, across and down since D-076 (home_route),
    # 1916 ticks from here at Slow (measured 2026-11-18); under 600 before.
    for _ in range(3000):
        if arm.node.mode != MODE_HOME:
            break
        biggest = max(biggest, max(arm.hold({}, 1)[0]))
    assert arm.node.mode != MODE_HOME, 'HOME never arrived'
    assert biggest == pytest.approx(max(arm.node.max_step))


# --- before the first /joint_states ----------------------------------------
#
# The station draws its panel as soon as /arm_teleop/mode arrives, and that is
# latched at startup, before any joint state exists. Switching into HEAD or
# CARTESIAN in that window ran FK on q_cmd=None and killed the node, taking
# the arm with it (found 2026-09-30, from the station's own mode request).
# These topics are reachable by anything on the network and must never do that.

@pytest.fixture
def unseeded(urdf):
    rclpy.init()
    node = CartesianTeleop(parameter_overrides=[
        Parameter('robot_description', Parameter.Type.STRING, urdf),
    ])
    live = Arm(node)            # no feedback: q_cmd is still None
    assert node.q_cmd is None
    yield live
    node.destroy_node()
    rclpy.shutdown()


@pytest.mark.parametrize('request_', [
    ('set_mode', MODE_HEAD), ('set_mode', MODE_JOINT_EDIT), ('set_mode', MODE_HOME),
    ('set_heading_lock', HEADING_LOCK_DOWN), ('set_gravity_lock', True),
    ('set_enclosure', False), ('set_halted', True), ('set_speed', SPEED_FAST),
], ids=lambda r: f'{r[0]}:{r[1]}')
def test_a_request_before_the_first_joint_state_is_survived(unseeded, request_):
    name, value = request_
    getattr(unseeded, name)(value)
    unseeded.node._tick()


@pytest.mark.parametrize('button', range(NUM_BUTTONS))
def test_a_button_before_the_first_joint_state_is_survived(unseeded, button):
    unseeded.press(button)
    unseeded.node._tick()


def test_the_first_joint_state_still_seeds_a_mode_chosen_early(unseeded):
    unseeded.set_mode(MODE_HEAD)
    assert unseeded.node.mode == MODE_HEAD
    unseeded.feedback(HOME)
    assert unseeded.node.q_cmd is not None
    assert unseeded.node.target is not None


def test_a_lock_asked_for_before_the_arm_reports_is_refused(unseeded):
    """Remembering it would light "Point down" over a head that is not."""
    unseeded.set_mode(MODE_HEAD)
    unseeded.set_heading_lock(HEADING_LOCK_DOWN)
    assert unseeded.node.heading_lock == HEADING_LOCK_NONE
    assert HEADING_LOCK_DOWN not in unseeded.locks
