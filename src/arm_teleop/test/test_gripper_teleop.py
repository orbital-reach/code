"""
gripper_teleop, driven through the real node against the real description.

Same approach as test_head_mode: stand up an actual GripperTeleop, feed it
actual Joy, JointState and Bool messages, and read the JointTrajectory it
publishes. The plant is perfect - measured position is the last command -
so these are about the control law: which way a press sends the jaws, how
fast, and what stops them.
"""
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import (JOINT_LIMIT_MARGIN, JOINT_SPEED_HEADROOM,
                                         TICK_RATE_HZ)
from arm_teleop.gripper_teleop import (AXIS_GRIPPER, BUTTON_GRIPPER_TOGGLE,
                                       GRIPPER_CLOSING, GRIPPER_IDLE,
                                       gripper_joint_limits, GRIPPER_OPENING,
                                       GRIPPER_STATE_TOPIC, GripperTeleop)
import pytest
import rclpy
from rclpy.duration import Duration
from rclpy.parameter import Parameter
from sensor_msgs.msg import JointState, Joy
from std_msgs.msg import Bool
from urdf_parser_py.urdf import URDF
import xacro
import yaml

SHARE = pathlib.Path(get_package_share_directory('arm_description'))

# Every test runs against each gripper: the node must not care which is fitted.
# The value is a joint that mimics gripper_joint, which the node must refuse.
GRIPPERS = {
    'adaptive_gripper': 'gripper_right_finger_joint',
    'flexible_gripper': 'gripper_mirror_joint',
}


def _expand(end_effector):
    return xacro.process_file(str(SHARE / 'urdf' / 'arm.urdf.xacro'),
                              mappings={'robot_model': 'mycobot_280',
                                        'end_effector': end_effector}).toxml()


@pytest.fixture(scope='module', params=sorted(GRIPPERS))
def end_effector(request):
    return request.param


@pytest.fixture(scope='module')
def urdf(end_effector):
    return _expand(end_effector)


class Gripper:
    """A live GripperTeleop with a perfect plant bolted to it."""

    def __init__(self, node):
        self.node = node
        self.sent = []
        node.traj_pub.publish = self.sent.append

    def joy(self, axis=0.0, buttons=(), n_axes=10, n_buttons=15):
        msg = Joy()
        msg.axes = [0.0] * n_axes
        if n_axes > AXIS_GRIPPER:
            msg.axes[AXIS_GRIPPER] = axis
        msg.buttons = [0] * n_buttons
        for index in buttons:
            msg.buttons[index] = 1
        self.node._on_joy(msg)

    def press(self):
        self.joy(buttons=(BUTTON_GRIPPER_TOGGLE,))
        self.joy()

    def feedback(self, position):
        msg = JointState()
        msg.name = ['gripper_joint', 'gripper_mirror_joint']
        msg.position = [float(position), -float(position)]
        self.node._on_joint_states(msg)

    def tick(self):
        self.feedback(self.node.g_cmd)
        self.node._tick()

    def run(self, ticks, axis=0.0):
        """Hold `axis` for `ticks` ticks, re-sending Joy so it stays fresh."""
        for _ in range(ticks):
            self.joy(axis=axis)
            self.tick()

    def settle(self, limit=500):
        """Tick until a toggle has arrived; return the positions published."""
        start = len(self.sent)
        for _ in range(limit):
            if self.node.goal is None:
                return [m.points[0].positions[0] for m in self.sent[start:]]
            self.run(1)
        raise AssertionError(f'toggle still travelling after {limit} ticks')

    def positions(self):
        return [m.points[0].positions[0] for m in self.sent]


@pytest.fixture
def gripper(urdf):
    rclpy.init()
    node = GripperTeleop(parameter_overrides=[
        Parameter('robot_description', Parameter.Type.STRING, urdf),
    ])
    live = Gripper(node)
    live.feedback(node.upper)        # starts open, as ros2_control does
    yield live
    node.destroy_node()
    rclpy.shutdown()


def _age(node, stamp_attr, seconds):
    setattr(node, stamp_attr, node.get_clock().now() - Duration(seconds=seconds))


# ---- where the numbers come from -----------------------------------------

def test_limits_and_speed_come_from_the_description(gripper, end_effector):
    """Closed and open sit just inside the URDF limits; speed is the URDF's."""
    node = gripper.node
    cfg = yaml.safe_load(
        (SHARE / 'config' / 'end_effectors' / f'{end_effector}.yaml').read_text()
    )[end_effector]
    if end_effector == 'adaptive_gripper':
        assert (node.lower, node.upper) == (cfg['closed'], cfg['open'])
    else:
        assert (node.lower, node.upper) == (0.0, cfg['open_angle'])
    assert node.closed == pytest.approx(node.lower + JOINT_LIMIT_MARGIN)
    assert node.open == pytest.approx(node.upper - JOINT_LIMIT_MARGIN)
    assert node.max_step == pytest.approx(
        JOINT_SPEED_HEADROOM * cfg['velocity'] / TICK_RATE_HZ)
    assert node.percent_open(node.open) == pytest.approx(100.0)
    assert node.percent_open(node.closed) == pytest.approx(0.0)


def test_speed_share_can_be_changed_on_a_running_node(gripper, end_effector):
    """
    The real gripper runs at 0.8 of its limit (mycobot_teleop.yaml), Gazebo 0.6.

    Settable live, so its effect can be compared on the arm without a restart.
    """
    node = gripper.node
    cfg = yaml.safe_load(
        (SHARE / 'config' / 'end_effectors' / f'{end_effector}.yaml').read_text()
    )[end_effector]
    ok = node.set_parameters([Parameter('speed_share', Parameter.Type.DOUBLE, 0.8)])
    assert ok[0].successful
    assert node.max_step == pytest.approx(0.8 * cfg['velocity'] / TICK_RATE_HZ)
    for bad in (0.0, 1.5):
        res = node.set_parameters(
            [Parameter('speed_share', Parameter.Type.DOUBLE, bad)])
        assert not res[0].successful
    assert node.max_step == pytest.approx(0.8 * cfg['velocity'] / TICK_RATE_HZ)


def test_the_real_arms_config_gives_the_gripper_its_measured_speed():
    """mycobot_teleop.yaml: 0.8 of 0.8 rad/s, under the jaws' measured ~0.7."""
    hw = pathlib.Path(__file__).resolve().parents[2] / 'arm_hardware'
    cfg = yaml.safe_load((hw / 'config' / 'mycobot_teleop.yaml').read_text())
    share = cfg['gripper_teleop']['ros__parameters']['speed_share']
    velocity = yaml.safe_load(
        (SHARE / 'config' / 'end_effectors' / 'flexible_gripper.yaml')
        .read_text())['flexible_gripper']['velocity']
    assert share * velocity < 0.7 <= velocity


def test_no_command_ever_lands_on_a_joint_limit(gripper):
    """
    In Gazebo a jaw servoed exactly onto its limit sticks there.

    Measured: settled on the lower limit, the jaw ignored every later
    command until another joint in the arm moved. 0.001 rad inside, it
    reopened every time. So nothing this node publishes may equal a limit -
    not the toggle, not the hold, not from any direction.
    """
    node = gripper.node
    ticks = int((node.upper - node.lower) / node.max_step) + 20
    gripper.press()
    gripper.settle()
    gripper.run(ticks, axis=-1.0)
    gripper.press()
    gripper.settle()
    gripper.run(ticks, axis=1.0)
    went = gripper.positions()
    assert went, 'nothing was published'
    assert min(went) >= node.lower + JOINT_LIMIT_MARGIN - 1e-12
    assert max(went) <= node.upper - JOINT_LIMIT_MARGIN + 1e-12


def test_holding_open_from_the_startup_angle_does_not_close_them(gripper):
    """They start at the URDF's open angle, past `open` - r there must do nothing."""
    gripper.run(20, axis=1.0)
    assert gripper.sent == []


def test_a_mimic_joint_or_no_gripper_is_refused(urdf, end_effector):
    """Pointed at the wrong joint, the node must fail loudly, not idle."""
    robot = URDF.from_xml_string(urdf)
    with pytest.raises(RuntimeError, match='mimics'):
        gripper_joint_limits(robot, GRIPPERS[end_effector])
    with pytest.raises(RuntimeError, match='no joint'):
        gripper_joint_limits(URDF.from_xml_string(_expand('none')), 'gripper_joint')


# ---- the toggle -----------------------------------------------------------

def test_nothing_is_published_while_idle(gripper):
    gripper.run(30)
    assert gripper.sent == []


def test_a_press_closes_an_open_gripper_at_the_speed_limit(gripper):
    node = gripper.node
    gripper.press()
    went = gripper.settle()
    assert went[-1] == node.closed
    steps = [a - b for a, b in zip([node.upper] + went, went)]
    assert all(0.0 < s <= node.max_step + 1e-12 for s in steps), 'not monotone at the ceiling'
    ticks = len(went)
    assert ticks == pytest.approx((node.upper - node.closed) / node.max_step, abs=1.0)


def test_a_second_press_opens_it_again(gripper):
    node = gripper.node
    gripper.press()
    gripper.settle()
    gripper.press()
    assert gripper.settle()[-1] == node.open


def test_a_press_mid_stroke_reverses_the_jaws(gripper):
    """Judged by where they are heading, not where they are."""
    node = gripper.node
    gripper.press()                  # closing
    gripper.run(5)
    turned_at = node.g_cmd
    assert node.lower < turned_at < node.upper
    gripper.press()                  # past half-open still, but heading shut
    went = gripper.settle()
    assert went[-1] == node.open
    assert min(went) >= turned_at - 1e-12, 'it kept closing after the press'


def test_a_toggle_starts_from_where_the_jaws_are(gripper):
    """A gripper stopped short by an object must not jump on the next press."""
    node = gripper.node
    blocked = node.lower + 0.4 * (node.upper - node.lower)   # the object held it here
    gripper.feedback(blocked)
    gripper.press()
    gripper.run(1)
    assert gripper.positions()[0] == pytest.approx(blocked + node.max_step)


# ---- the hold axis --------------------------------------------------------

def test_holding_closes_gradually_and_stops_at_the_limit(gripper):
    node = gripper.node
    ticks = int((node.upper - node.lower) / node.max_step) + 10
    gripper.run(ticks, axis=-1.0)
    went = gripper.positions()
    assert went[-1] == node.closed
    assert len(went) < ticks, 'kept publishing against the limit'
    gripper.run(10, axis=-1.0)
    assert len(gripper.positions()) == len(went)


def test_the_hold_speed_follows_the_deflection(gripper):
    """A half-pulled trigger closes at half speed."""
    node = gripper.node
    gripper.run(3, axis=-0.5)
    went = gripper.positions()
    assert node.upper - went[0] == pytest.approx(0.5 * node.max_step)


def test_letting_go_stops_the_jaws_where_they_are(gripper):
    gripper.run(5, axis=-1.0)
    count, where = len(gripper.sent), gripper.node.g_cmd
    gripper.run(20)
    assert len(gripper.sent) == count
    assert gripper.node.g_cmd == where


def test_the_hold_overrides_a_toggle_in_flight(gripper):
    node = gripper.node
    gripper.press()                  # closing
    gripper.run(5)
    low = node.g_cmd
    gripper.run(3, axis=1.0)         # open, by hand - short of `open`
    assert node.goal is None
    assert node.g_cmd > low
    gripper.run(10)
    assert node.g_cmd == pytest.approx(low + 3 * node.max_step)


# ---- what stops it --------------------------------------------------------

def test_halt_stops_the_jaws_and_cancels_the_toggle(gripper):
    """Cancelled, not paused: releasing halt must not set them moving again."""
    node = gripper.node
    gripper.press()
    gripper.run(3)
    node._on_halted(Bool(data=True))
    count = len(gripper.sent)
    gripper.run(10)
    gripper.press()
    gripper.run(10, axis=-1.0)
    assert len(gripper.sent) == count, 'moved while halted'
    node._on_halted(Bool(data=False))
    gripper.run(10)
    assert len(gripper.sent) == count, 'the halted toggle resumed'


def test_the_door_stops_the_jaws_as_halt_does(gripper):
    """/arm_teleop/door_frozen (D-061, amended 2026-11-30): cancelled, not paused."""
    node = gripper.node
    gripper.press()
    gripper.run(3)
    node._on_door_frozen(Bool(data=True))
    count = len(gripper.sent)
    gripper.press()
    gripper.run(10, axis=-1.0)
    assert len(gripper.sent) == count, 'moved while the door held the arm'
    node._on_door_frozen(Bool(data=False))
    gripper.run(10)
    assert len(gripper.sent) == count, 'the held toggle resumed'
    gripper.run(10, axis=-1.0)
    assert len(gripper.sent) > count, 'still held after the door let go'


@pytest.mark.parametrize('first', ['halt', 'door'])
def test_halt_and_the_door_each_hold_until_both_let_go(gripper, first):
    """Releasing one of the two leaves the other holding."""
    node = gripper.node
    halt = lambda on: node._on_halted(Bool(data=on))          # noqa: E731
    door = lambda on: node._on_door_frozen(Bool(data=on))     # noqa: E731
    halt(True)
    door(True)
    (halt if first == 'halt' else door)(False)
    count = len(gripper.sent)
    gripper.run(10, axis=-1.0)
    assert len(gripper.sent) == count, f'moved with only {first} released'
    (door if first == 'halt' else halt)(False)
    gripper.run(10, axis=-1.0)
    assert len(gripper.sent) > count


def test_stale_joy_stops_the_hold(gripper):
    """A dead input must not latch a rate."""
    node = gripper.node
    gripper.joy(axis=-1.0)
    _age(node, 'last_joy_time', 1.0)
    for _ in range(10):
        gripper.tick()
    assert gripper.sent == []


def test_stale_joy_lets_a_toggle_finish(gripper):
    """A toggle is a goal, like HOME: finite, limit-clamped, cannot run away."""
    node = gripper.node
    gripper.press()
    _age(node, 'last_joy_time', 1.0)
    for _ in range(200):
        gripper.tick()
    assert node.g_cmd == node.closed


def test_stale_joint_states_hold(gripper):
    """No measurement, no command - the controller keeps its last point."""
    node = gripper.node
    gripper.press()
    _age(node, 'last_js_time', 1.0)
    node._tick()
    assert gripper.sent == []


def test_a_device_with_fewer_axes_and_buttons_does_nothing(gripper):
    """The contract is append-only: an old six-axis, seven-button pad sends neither."""
    for _ in range(5):
        gripper.joy(n_axes=6, n_buttons=7)
        gripper.tick()
    assert gripper.sent == []


# --- assisted mode's open and close (D-053) --------------------------------

def _command(gripper, word):
    from std_msgs.msg import String
    gripper.node._on_command(String(data=word))


def test_assisted_close_and_open_run_the_full_stroke(gripper):
    from arm_teleop.assist import GRIP_CLOSE, GRIP_OPEN
    _command(gripper, GRIP_CLOSE)
    assert gripper.settle()[-1] == pytest.approx(gripper.node.closed)
    _command(gripper, GRIP_OPEN)
    assert gripper.settle()[-1] == pytest.approx(gripper.node.open)


def test_assisted_commands_obey_halt_and_refuse_other_words(gripper):
    from arm_teleop.assist import GRIP_CLOSE
    gripper.node._on_halted(Bool(data=True))
    _command(gripper, GRIP_CLOSE)
    assert gripper.node.goal is None
    gripper.node._on_halted(Bool(data=False))
    _command(gripper, 'squeeze')
    assert gripper.node.goal is None
    gripper.run(20)
    assert gripper.sent == []


# --- PARK's close (D-035 amended, 2026-11-11) ------------------------------

def _rest(gripper):
    from std_msgs.msg import Empty
    gripper.node._on_rest(Empty())


def _answers(gripper):
    answers = []
    gripper.node.rested_pub.publish = lambda msg: answers.append(len(gripper.sent))
    return answers


def _settle_ticks():
    from arm_teleop.gripper_teleop import REST_SETTLE_S
    return round(REST_SETTLE_S * TICK_RATE_HZ)


def test_park_closes_the_jaws_and_answers_once_settle_after(gripper):
    """A full stroke, as a toggle's; the answer REST_SETTLE_S after the command arrives."""
    answers = _answers(gripper)
    _rest(gripper)
    gripper.run(5)
    _rest(gripper)                       # PARK asks again while it waits
    assert gripper.settle()[-1] == pytest.approx(gripper.node.closed)
    gripper.run(_settle_ticks() - 1)
    assert answers == []
    gripper.run(1)
    assert len(answers) == 1
    gripper.run(50)
    assert len(answers) == 1, 'answered more than once'


def test_park_with_the_jaws_already_closed_answers_without_moving_them(gripper):
    answers = _answers(gripper)
    gripper.press()
    gripper.settle()
    gripper.run(1)                       # the plant reads the last step too
    count = len(gripper.sent)
    _rest(gripper)
    gripper.run(_settle_ticks() + 1)
    assert len(answers) == 1
    assert len(gripper.sent) == count


def test_a_halt_cancels_parks_close_and_the_next_ask_closes_them(gripper):
    answers = _answers(gripper)
    _rest(gripper)
    gripper.run(5)
    gripper.node._on_halted(Bool(data=True))
    gripper.node._on_halted(Bool(data=False))
    gripper.run(200)
    assert answers == []
    assert gripper.node.g_cmd > gripper.node.closed
    _rest(gripper)
    gripper.settle()
    gripper.run(_settle_ticks())
    assert len(answers) == 1


def test_the_operators_own_controls_cancel_the_answer(gripper):
    """A toggle or a hold decides where the jaws go; PARK's next ask is answered."""
    answers = _answers(gripper)
    _rest(gripper)
    gripper.run(5)
    gripper.press()                      # reverses them, open again
    gripper.settle()
    gripper.run(50)
    _rest(gripper)
    gripper.run(5)
    gripper.run(200, axis=-1.0)          # the hold closes them, its own way
    gripper.run(50)
    assert answers == []
    _rest(gripper)
    gripper.run(_settle_ticks() + 1)
    assert len(answers) == 1


# --- what it says it is doing (GRIPPER_STATE_TOPIC, 2026-11-21) ------------

def _states(gripper):
    """Every word the node publishes from now on."""
    words = []
    gripper.node.state_pub.publish = lambda msg: words.append(msg.data)
    return words


def _squeeze(gripper, at, ticks):
    """Hold CLOSE for `ticks` ticks with the jaws read at `at` throughout."""
    for _ in range(ticks):
        gripper.joy(axis=-1.0)
        gripper.feedback(at)
        gripper.node._tick()


def test_it_starts_idle_on_a_latched_topic(gripper):
    """IDLE at once, so a restarted node puts out the old one's light."""
    from rclpy.qos import DurabilityPolicy
    pub = gripper.node.state_pub
    assert gripper.node.state == GRIPPER_IDLE
    assert pub.topic_name == GRIPPER_STATE_TOPIC
    assert pub.qos_profile.durability == DurabilityPolicy.TRANSIENT_LOCAL
    assert pub.qos_profile.depth == 1


def test_a_toggle_says_closing_all_the_way_then_idle(gripper):
    """One word per change: no flicker over a whole stroke."""
    words = _states(gripper)
    gripper.press()
    assert len(gripper.settle()) > 5         # a stroke of many ticks
    assert words == [GRIPPER_CLOSING]
    gripper.run(1)
    assert words == [GRIPPER_CLOSING, GRIPPER_IDLE]
    gripper.press()
    gripper.settle()
    gripper.run(1)
    assert words[2:] == [GRIPPER_OPENING, GRIPPER_IDLE]


def test_jaws_stopped_on_something_say_closing_while_the_hold_squeezes(gripper):
    """
    The user's case: jaws round a block do not move, and the command does.

    CLOSING for as long as the command travels, though every reading puts
    the jaws where they stopped; IDLE once it is at closed, and holding on
    there sends nothing more.
    """
    node = gripper.node
    block = (node.closed + node.open) / 2.0
    gripper.feedback(block)
    words = _states(gripper)
    for ticks in range(1, 500):
        _squeeze(gripper, block, 1)
        if node.g_cmd == node.closed:
            break
    else:
        raise AssertionError('the command never reached closed')
    assert ticks > 5, ticks
    assert node.g_meas == block
    assert words == [GRIPPER_CLOSING]
    count = len(gripper.sent)
    _squeeze(gripper, block, 20)
    assert words == [GRIPPER_CLOSING, GRIPPER_IDLE]
    assert len(gripper.sent) == count, 'held on at closed, it sent more'


def test_whatever_moves_them_says_so(gripper):
    """Assisted mode's open and close and PARK's close, as the toggle."""
    from arm_teleop.assist import GRIP_CLOSE, GRIP_OPEN
    words = _states(gripper)
    _command(gripper, GRIP_CLOSE)
    gripper.settle()
    gripper.run(1)
    _command(gripper, GRIP_OPEN)
    gripper.settle()
    gripper.run(1)
    _rest(gripper)
    gripper.settle()
    gripper.run(1)
    assert words == [GRIPPER_CLOSING, GRIPPER_IDLE, GRIPPER_OPENING,
                     GRIPPER_IDLE, GRIPPER_CLOSING, GRIPPER_IDLE]


def test_a_hold_says_which_way_and_letting_go_says_idle(gripper):
    words = _states(gripper)
    gripper.run(5, axis=-0.5)
    gripper.run(5, axis=0.5)
    gripper.run(1)
    assert words == [GRIPPER_CLOSING, GRIPPER_OPENING, GRIPPER_IDLE]


def test_a_halt_mid_stroke_says_idle_on_the_next_tick(gripper):
    words = _states(gripper)
    gripper.press()
    gripper.run(5)
    gripper.node._on_halted(Bool(data=True))
    gripper.run(1)
    assert words == [GRIPPER_CLOSING, GRIPPER_IDLE]


def test_stale_joint_states_say_idle(gripper):
    """Nothing is sent then, so nothing is moving the jaws."""
    words = _states(gripper)
    gripper.press()
    gripper.run(5)
    _age(gripper.node, 'last_js_time', 1.0)
    gripper.node._tick()
    assert words == [GRIPPER_CLOSING, GRIPPER_IDLE]


def test_opening_from_jaws_read_past_closed_says_opening(gripper):
    """By the direction: from below closed, opening goes TOWARD closed first."""
    node = gripper.node
    past = node.closed - 0.05
    assert node.max_step < 0.05, node.max_step     # the first tick stays below
    gripper.feedback(past)
    gripper.press()
    words = _states(gripper)
    gripper.run(1)
    assert node.goal == node.open
    assert past < node.g_cmd < node.closed, node.g_cmd
    assert words == [GRIPPER_OPENING]


def test_a_hold_from_a_stale_command_says_the_holds_way_at_once(gripper):
    """
    The hold starts from where the jaws ARE (_reseed), not from the command.

    With the command left at open and the jaws read halfway, holding OPEN
    opens from halfway: its first word is OPENING, though the command is
    lower than it was.
    """
    node = gripper.node
    halfway = (node.closed + node.open) / 2.0
    assert node.g_cmd > halfway + node.max_step, node.g_cmd
    gripper.feedback(halfway)
    words = _states(gripper)
    gripper.joy(axis=1.0)
    gripper.feedback(halfway)
    node._tick()
    assert node.g_cmd == pytest.approx(halfway + node.max_step)
    assert words == [GRIPPER_OPENING]
