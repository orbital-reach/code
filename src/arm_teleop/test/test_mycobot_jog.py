"""
Exercise the jog loop's safety before it is ever pointed at the arm.

scripts/mycobot_jog.py commands the arm CONTINUOUSLY from held keys, which
makes it the most dangerous thing in this workspace: mycobot_move.py issues
one bounded step and stops, while this one keeps commanding for as long as a
key appears to be down. Every guard that decides when it stops is tested here
against a fake arm and a fake pygame, headless, with no hardware.

The guard worth reading first is test_losing_focus_stops_the_jog. A KEYUP
delivered to another window never reaches this one, so without that guard the
key reads as held forever and the arm jogs on its own. keyboard_teleop.py
learned that against a simulated arm; this is the same trap with a real one.
"""
import importlib.util
import pathlib
import sys
import types

import pytest

JOG = pathlib.Path(__file__).resolve().parents[3] / 'scripts' / 'mycobot_jog.py'

MIN_DEG = [-168.0, -140.0, -150.0, -150.0, -155.0, -180.0]
MAX_DEG = [168.0, 140.0, 150.0, 150.0, 160.0, 180.0]
POSE = [0.52, 0.61, 1.14, -3.77, 0.52, 0.35]


class FakePygame(types.ModuleType):
    """
    Stand in for pygame, scripted with the events each test needs.

    Real pygame needs a video device even under the dummy driver, and these
    tests are about which commands the loop sends, not about SDL. The loop
    only uses event.get, key.get_focused, display, font and time.wait, so
    those are all that is faked.
    """

    QUIT = 256
    KEYDOWN = 768
    KEYUP = 769
    K_ESCAPE = 27
    K_LEFT, K_RIGHT, K_a, K_d = 1073741904, 1073741903, 97, 100
    K_1, K_2, K_3, K_4, K_5, K_6 = 49, 50, 51, 52, 53, 54

    def __init__(self):
        """Build the fake with an empty script and a clock at a round number."""
        super().__init__('pygame')
        self.scripted = []
        self.focused = True
        self.waits = 0
        self.now = 1000.0

        mod = self

        class _Event:
            @staticmethod
            def get():
                return mod.scripted.pop(0) if mod.scripted else []

        class _Key:
            @staticmethod
            def get_focused():
                return mod.focused

            @staticmethod
            def name(key):
                return str(key)

        class _Display:
            @staticmethod
            def set_mode(size):
                return _Surface()

            @staticmethod
            def set_caption(text):
                pass

            @staticmethod
            def flip():
                pass

        class _Surface:
            @staticmethod
            def fill(colour):
                pass

            @staticmethod
            def blit(surf, at):
                pass

        class _Font:
            @staticmethod
            def SysFont(name, size):        # noqa: N802 - pygame's own name
                return _Rendered()

        class _Rendered:
            @staticmethod
            def render(text, aa, colour):
                return None

        class _Time:
            @staticmethod
            def wait(ms):
                # The loop paces itself on the wall clock, and a fake event
                # pump spins through hundreds of iterations in microseconds -
                # so without advancing a clock here, exactly one command ever
                # fires and every rate assertion below is vacuous. This is
                # what the loop really does: wait 2 ms, then look again.
                mod.waits += 1
                mod.now += ms / 1000.0

        self.event, self.key, self.display = _Event, _Key, _Display
        self.font, self.time = _Font, _Time

    def init(self):
        """Match pygame's API; nothing to do."""

    def quit(self):                         # noqa: A003 - pygame's own name
        """Match pygame's API; nothing to do."""


def _event(kind, key=None):
    """Build one fake pygame event."""
    ev = types.SimpleNamespace(type=kind)
    if key is not None:
        ev.key = key
    return ev


@pytest.fixture
def jogmod(monkeypatch):
    """Import the script with pygame faked, since it imports it at top level."""
    fake = FakePygame()
    monkeypatch.setitem(sys.modules, 'pygame', fake)
    spec = importlib.util.spec_from_file_location('mycobot_jog', JOG)
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, 'mycobot_jog', mod)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, 'time', types.SimpleNamespace(
        monotonic=lambda: fake.now, sleep=lambda s: None))
    mod._fake_pygame = fake
    return mod


class FakeArm:
    """Records every command without moving anything."""

    def __init__(self, err=0):
        """Start healthy, at the pose this arm was actually found in."""
        self.commanded = []
        self.fresh = [0]
        self.err = err
        self.angle_reads = 0
        self.colours = []

    def is_power_on(self):
        """Report powered."""
        return 1

    def is_all_servo_enable(self):
        """Report all six servos enabled."""
        return 1

    def is_controller_connected(self):
        """Report the basic board answering."""
        return 1

    def get_error_information(self):
        """Return the error code this fake was built with."""
        return self.err

    def get_angles(self):
        """Return the pose, and count the read so the loop can be policed."""
        self.angle_reads += 1
        return list(POSE)

    def get_joint_min_angle(self, j):
        """Return the firmware lower limit for joint `j`."""
        return MIN_DEG[j - 1]

    def get_joint_max_angle(self, j):
        """Return the firmware upper limit for joint `j`."""
        return MAX_DEG[j - 1]

    def get_fresh_mode(self):
        """Return the current refresh mode."""
        return self.fresh[-1]

    def set_fresh_mode(self, value):
        """Record the change, so a test can check it was put back."""
        self.fresh.append(value)

    def send_angles(self, pose, speed):
        """Record the command without moving anything."""
        self.commanded.append((list(pose), speed))

    def set_color(self, r, g, b):
        """Record the LED colour."""
        self.colours.append((r, g, b))


class Args:
    """The argparse namespace, with the script's own defaults."""

    joint = 1
    degps = 12.0
    speed = 20
    countdown = 0
    tick_hz = 25.0
    health_every = 2.0
    no_led = True
    device = '/dev/ttyTHS1'
    baud = 1000000
    host = None
    port = None


def _limits(mod):
    """Derive the jog ranges the script uses from the firmware limits."""
    return [(MIN_DEG[i] + mod.LIMIT_MARGIN, MAX_DEG[i] - mod.LIMIT_MARGIN)
            for i in range(6)]


# ---------------------------------------------------------------- the ceiling

def test_it_refuses_a_rate_faster_than_the_arm_has_been_measured(jogmod):
    """
    The one number that has been measured is the only one it will trust.

    Commanding faster than the servos follow makes the target pose run ahead
    of the real one, and then releasing the key does not stop the arm - it
    keeps going while it works through the gap. That is the failure that makes
    a jog feel like steering a boat, and it is a safety problem as well as a
    feel problem.
    """
    with pytest.raises(SystemExit) as exc:
        jogmod.main(['--degps', '40'])
    msg = str(exc.value)
    assert 'REFUSING' in msg
    assert '21' in msg, 'it should quote the measured rate'
    assert 'speed table' in msg, 'it should say what would raise the ceiling'


def test_the_default_rate_is_below_the_measured_one(jogmod):
    """A default that needed the ceiling to catch it would be the wrong default."""
    assert jogmod.JOG_DEGPS < jogmod.MEASURED_DEGPS


def test_the_command_rate_leaves_the_relay_room(jogmod):
    """
    The relay takes one client and sustained 55 Hz of round trips.

    A jog loop that used the whole budget would have nothing left for the
    health checks, and they would queue behind the commands.
    """
    assert jogmod.TICK_HZ < jogmod.RELAY_CEILING_HZ


# ----------------------------------------------------------------- clamping

def test_it_clamps_to_the_firmware_limit_not_the_urdfs(jogmod):
    """
    The URDF was looser than the firmware on four of six joints until today.

    The firmware is the thing that actually stops the joint, so it is the
    thing the jog clamps against.
    """
    pose = list(POSE)
    lim = _limits(jogmod)
    for _ in range(10000):
        jogmod.clamp_target(pose, 2, 1.0, lim)
    assert pose[1] == pytest.approx(MAX_DEG[1] - jogmod.LIMIT_MARGIN)
    assert pose[1] < MAX_DEG[1], 'it must stay clear of the hard stop'


def test_it_clamps_the_negative_direction_too(jogmod):
    """A guard on one side only is the classic sign-dependent bug."""
    pose = list(POSE)
    lim = _limits(jogmod)
    for _ in range(10000):
        jogmod.clamp_target(pose, 5, -1.0, lim)
    assert pose[4] == pytest.approx(MIN_DEG[4] + jogmod.LIMIT_MARGIN)


def test_reaching_the_limit_is_reported_so_the_screen_can_say_so(jogmod):
    """An operator holding a key against a stop should be told, not left guessing."""
    pose = list(POSE)
    lim = _limits(jogmod)
    assert jogmod.clamp_target(pose, 1, 1.0, lim) is False
    pose[0] = MAX_DEG[0] - jogmod.LIMIT_MARGIN
    assert jogmod.clamp_target(pose, 1, 1.0, lim) is True


def test_it_only_ever_moves_the_selected_joint(jogmod):
    """Five joints held and one moving is the whole contract of a joint jog."""
    pose = list(POSE)
    jogmod.clamp_target(pose, 3, 5.0, _limits(jogmod))
    assert pose[2] == pytest.approx(POSE[2] + 5.0)
    for i in (0, 1, 3, 4, 5):
        assert pose[i] == POSE[i]


# -------------------------------------------------------------- the key loop

def test_a_held_key_commands_repeatedly(jogmod):
    """Holding is the gesture; one command per hold would not be a jog."""
    arm = FakeArm()
    fake = jogmod._fake_pygame
    fake.scripted = [[_event(fake.KEYDOWN, fake.K_RIGHT)]]
    fake.scripted += [[] for _ in range(400)]
    fake.scripted += [[_event(fake.KEYDOWN, fake.K_ESCAPE)]]
    sends, _, _ = jogmod.jog(arm, list(POSE), _limits(jogmod), Args())
    assert len(arm.commanded) > 1
    assert len(sends) == len(arm.commanded)


def test_releasing_the_key_stops_the_commanding(jogmod):
    """Release is the deadman. Anything after it is the arm moving unasked."""
    arm = FakeArm()
    fake = jogmod._fake_pygame
    fake.scripted = [[_event(fake.KEYDOWN, fake.K_RIGHT)]]
    fake.scripted += [[] for _ in range(200)]
    fake.scripted += [[_event(fake.KEYUP, fake.K_RIGHT)]]
    fake.scripted += [[] for _ in range(200)]
    fake.scripted += [[_event(fake.KEYDOWN, fake.K_ESCAPE)]]
    jogmod.jog(arm, list(POSE), _limits(jogmod), Args())
    during = len(arm.commanded)
    assert during > 0, 'it should have jogged at all'

    arm2 = FakeArm()
    fake.scripted = [[_event(fake.KEYDOWN, fake.K_RIGHT)]]
    fake.scripted += [[] for _ in range(200)]
    fake.scripted += [[_event(fake.KEYUP, fake.K_RIGHT)]]
    fake.scripted += [[] for _ in range(600)]
    fake.scripted += [[_event(fake.KEYDOWN, fake.K_ESCAPE)]]
    jogmod.jog(arm2, list(POSE), _limits(jogmod), Args())
    assert len(arm2.commanded) == pytest.approx(during, abs=2), \
        'three times the idle time must not mean more commands'


def test_losing_focus_stops_the_jog(jogmod):
    """
    THE safety test. A KEYUP sent elsewhere never arrives here.

    Click another window mid-jog and the release goes to that window. Without
    this guard the key reads as held forever and the arm keeps jogging with
    nobody touching anything. keyboard_teleop.py carries the same guard and
    says outright that it stops the arm jogging on its own; there the arm was
    simulated.
    """
    arm = FakeArm()
    fake = jogmod._fake_pygame
    fake.focused = True
    fake.scripted = [[_event(fake.KEYDOWN, fake.K_RIGHT)]]
    fake.scripted += [[] for _ in range(60)]

    # Focus is lost here, and no KEYUP ever arrives.
    def lose_focus():
        fake.focused = False
        return []

    fake.scripted += [lose_focus]
    fake.scripted += [[] for _ in range(400)]
    fake.scripted += [[_event(fake.KEYDOWN, fake.K_ESCAPE)]]

    # The scripted list holds callables as well as lists, so unwrap them.
    original = fake.event.get

    def get():
        item = original()
        return item() if callable(item) else item

    fake.event = types.SimpleNamespace(get=get)
    jogmod.jog(arm, list(POSE), _limits(jogmod), Args())
    before = len(arm.commanded)
    assert before > 0

    # Same script, but focus never lost: it must command far more.
    arm2 = FakeArm()
    fake.focused = True
    fake.scripted = [[_event(fake.KEYDOWN, fake.K_RIGHT)]]
    fake.scripted += [[] for _ in range(460)]
    fake.scripted += [[_event(fake.KEYDOWN, fake.K_ESCAPE)]]
    fake.event = types.SimpleNamespace(
        get=lambda: fake.scripted.pop(0) if fake.scripted else [])
    jogmod.jog(arm2, list(POSE), _limits(jogmod), Args())
    assert len(arm2.commanded) > before, \
        'losing focus must stop commands that focus would have allowed'


def test_escape_quits(jogmod):
    """The operator needs one key that always ends it."""
    arm = FakeArm()
    fake = jogmod._fake_pygame
    fake.scripted = [[_event(fake.KEYDOWN, fake.K_ESCAPE)]]
    sends, _, _ = jogmod.jog(arm, list(POSE), _limits(jogmod), Args())
    assert sends == []
    assert arm.commanded == []


def test_closing_the_window_quits(jogmod):
    """Clicking the X must stop the arm, not orphan a commanding loop."""
    arm = FakeArm()
    fake = jogmod._fake_pygame
    fake.scripted = [[_event(fake.QUIT)]]
    jogmod.jog(arm, list(POSE), _limits(jogmod), Args())
    assert arm.commanded == []


def test_it_never_reads_angles_while_jogging(jogmod):
    """
    The open-loop design, asserted rather than intended.

    Reads collapse to 2.6-11 Hz once the arm is moving, so a read inside the
    tick would stall the loop exactly when the operator is moving the arm.
    The loop keeps its own target pose instead, and this is what stops a
    future edit from quietly putting a read back in.
    """
    arm = FakeArm()
    fake = jogmod._fake_pygame
    fake.scripted = [[_event(fake.KEYDOWN, fake.K_RIGHT)]]
    fake.scripted += [[] for _ in range(300)]
    fake.scripted += [[_event(fake.KEYDOWN, fake.K_ESCAPE)]]
    jogmod.jog(arm, list(POSE), _limits(jogmod), Args())
    assert arm.commanded, 'it must have jogged for this to mean anything'
    assert arm.angle_reads == 0


def test_an_arm_error_stops_the_loop(jogmod):
    """
    Codes 1-6 are joint limits and 16-19 collisions; neither is retryable.

    The check runs only while idle, because a read mid-jog would stall the
    loop, so this test holds no key at all.
    """
    arm = FakeArm(err=17)
    fake = jogmod._fake_pygame
    fake.scripted = [[] for _ in range(4000)]
    args = Args()
    args.health_every = 0.0
    jogmod.jog(arm, list(POSE), _limits(jogmod), args)
    assert arm.commanded == []


def test_selecting_a_joint_switches_which_one_moves(jogmod):
    """1-6 picks the joint, and the previous one must stop being commanded."""
    arm = FakeArm()
    fake = jogmod._fake_pygame
    fake.scripted = [[_event(fake.KEYDOWN, fake.K_4)],
                     [_event(fake.KEYDOWN, fake.K_RIGHT)]]
    fake.scripted += [[] for _ in range(300)]
    fake.scripted += [[_event(fake.KEYDOWN, fake.K_ESCAPE)]]
    jogmod.jog(arm, list(POSE), _limits(jogmod), Args())
    assert arm.commanded
    last = arm.commanded[-1][0]
    assert last[3] != POSE[3], 'joint 4 should have moved'
    for i in (0, 1, 2, 4, 5):
        assert last[i] == pytest.approx(POSE[i]), 'only joint 4 may move'


def test_both_directions_at_once_cancel(jogmod):
    """Holding left and right is contradictory; the safe reading is "stop"."""
    arm = FakeArm()
    fake = jogmod._fake_pygame
    fake.scripted = [[_event(fake.KEYDOWN, fake.K_LEFT),
                      _event(fake.KEYDOWN, fake.K_RIGHT)]]
    fake.scripted += [[] for _ in range(300)]
    fake.scripted += [[_event(fake.KEYDOWN, fake.K_ESCAPE)]]
    jogmod.jog(arm, list(POSE), _limits(jogmod), Args())
    assert arm.commanded == []


def test_the_commanded_speed_is_the_measured_one(jogmod):
    """Every command carries the speed the rate ceiling was derived from."""
    arm = FakeArm()
    fake = jogmod._fake_pygame
    fake.scripted = [[_event(fake.KEYDOWN, fake.K_RIGHT)]]
    fake.scripted += [[] for _ in range(300)]
    fake.scripted += [[_event(fake.KEYDOWN, fake.K_ESCAPE)]]
    jogmod.jog(arm, list(POSE), _limits(jogmod), Args())
    assert arm.commanded
    assert {speed for _, speed in arm.commanded} == {jogmod.MEASURED_SPEED}


# ------------------------------------------------------------- housekeeping

def test_it_is_not_a_ros_node_and_says_so(jogmod):
    """
    /joy is the only thing that drives the arm; this is exempt and must stay so.

    The exemption is the whole reason it exists - measuring the latency before
    building the bridge that would measure it properly. If this ever grows an
    rclpy import it has stopped being a bench instrument and become a second
    teleop path, which station-contracts.md forbids.
    """
    source = JOG.read_text()
    assert 'import rclpy' not in source
    assert 'sensor_msgs' not in source
    assert 'NOT THE TELEOP PATH' in source


def test_a_refused_relay_is_a_message_not_a_traceback(jogmod, monkeypatch):
    """The operator is about to jog an arm, not read a stack trace."""
    monkeypatch.setenv('MYCOBOT_HOST', '192.0.2.1')    # RFC 5737, unroutable
    monkeypatch.setenv('MYCOBOT_PORT', '9')

    def refuse(*a, **kw):
        """Stand in for a closed port."""
        raise ConnectionRefusedError(111, 'Connection refused')

    fake = types.ModuleType('pymycobot')
    fake.MyCobot280Socket = refuse
    fake.MyCobot280 = refuse
    monkeypatch.setitem(sys.modules, 'pymycobot', fake)

    with pytest.raises(SystemExit) as exc:
        jogmod.connect(Args())
    msg = str(exc.value)
    assert 'Nothing is listening' in msg
    assert 'nothing was commanded' in msg.lower()
    assert 'jetson_relay.py' in msg
    assert 'Traceback' not in msg


def test_percentiles_need_no_numpy(jogmod):
    """It has to run on the Jetson, whose Python is 3.8 with no numpy here."""
    assert jogmod.percentile([1, 2, 3, 4, 5], 0.5) == 3
    assert jogmod.percentile([1, 2, 3, 4, 5], 1.0) == 5
    assert jogmod.percentile([], 0.5) != jogmod.percentile([], 0.5)   # NaN


def test_the_report_compares_against_the_recorded_numbers(jogmod, capsys):
    """
    A felt judgement is worth far more beside the measured one.

    The operator's verdict is the output of this script; printing section 6's
    numbers next to it is what turns "it felt laggy" into a comparison.
    """
    jogmod.report([0.005] * 20, [0.04] * 20, 1.0)
    out = capsys.readouterr().out
    assert '17.2' in out, 'the relay round trip'
    assert '19-78' in out, 'the dead time'


def test_it_reports_the_idle_gap_between_commands(jogmod, capsys):
    """
    The surviving jitter hypothesis, after the first one was falsified.

    The first explanation was that 0.48 deg per command sat under the arm's
    0.77-1.05 deg error band. --tick-hz 10 gives 1.2 deg, clear of that band,
    and the operator reported it still jittery - so that explanation is dead.
    What is left is the opposite shape: at 12 deg/s the arm covers each step
    faster than the next command arrives and then waits, so it hops. The
    report prints that gap, because it is the number the next experiment
    turns on.
    """
    jogmod.report([0.005] * 20, [0.1] * 20, 1.0, tick_hz=10.0, degps=12.0)
    out = capsys.readouterr().out
    assert 'idle between commands' in out
    assert 'FINISHES EACH STEP AND WAITS' in out
    assert 'hypothesis' in out.lower(), 'it must not be stated as measured'


def test_it_does_not_cry_hop_when_the_step_fills_the_period(jogmod, capsys):
    """A warning that fires always teaches nothing."""
    jogmod.report([0.005] * 20, [0.05] * 20, 1.0,
                  tick_hz=20.0, degps=jogmod.MEASURED_DEGPS)
    assert 'FINISHES EACH STEP AND WAITS' not in capsys.readouterr().out


def test_the_command_rate_is_tunable_and_changes_the_step(jogmod):
    """
    Lowering the rate must mean larger steps, not slower jogging.

    The jog rate is deg/s and the tick rate is commands/s, so halving the
    tick rate must cover the same ground in the same time with half as many
    commands. If it jogged slower instead, the fix for the jitter would cost
    responsiveness and would not be worth having.
    """
    fake = jogmod._fake_pygame
    travelled = {}
    for hz in (25.0, 10.0):
        arm = FakeArm()
        fake.now = 1000.0
        fake.scripted = [[_event(fake.KEYDOWN, fake.K_RIGHT)]]
        fake.scripted += [[] for _ in range(500)]
        fake.scripted += [[_event(fake.KEYDOWN, fake.K_ESCAPE)]]
        args = Args()
        args.tick_hz = hz
        jogmod.jog(arm, list(POSE), _limits(jogmod), args)
        travelled[hz] = (arm.commanded[-1][0][0] - POSE[0], len(arm.commanded))

    far_25, n_25 = travelled[25.0]
    far_10, n_10 = travelled[10.0]
    assert n_10 < n_25, 'a lower tick rate must send fewer commands'
    assert far_10 == pytest.approx(far_25, rel=0.1), \
        'but must cover the same ground in the same time'


def test_a_loop_that_fell_behind_says_so(jogmod, capsys):
    """
    A slow loop is the thing most likely to make it feel bad.

    If it is the loop and not the arm, the report has to say which, or the
    operator's verdict gets attributed to the wrong component.
    """
    jogmod.report([0.2] * 10, [0.5] * 10, 5.0)
    assert 'DID NOT KEEP UP' in capsys.readouterr().out
