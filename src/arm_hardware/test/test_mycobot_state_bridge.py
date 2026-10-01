"""
Hold up the read-only bridge's guarantees before it is pointed at the arm.

Two of these matter more than the rest.

test_the_bridge_cannot_command_the_arm is why this node exists before the
command half: it is only safe to run beside a physical arm if it genuinely
has no write path, and "I did not write one" is not a guarantee a later
session inherits. The file is scanned for every pymycobot call that moves
something.

test_a_short_read_publishes_nothing is the one that protects something other
than the arm. D-020 names it: a JointState whose length disagrees with the
hardware interface throws std::out_of_range INSIDE controller_manager's read,
so a bad message takes down the whole control stack rather than this process.
The arm really does return unusable values - get_basic_version() answers -1 on
this unit every time - so this is not a hypothetical.
"""
import importlib
import math
import pathlib
import sys
import types

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1]
SOURCE = PKG / 'arm_hardware' / 'mycobot_state_bridge.py'

# Angles this arm was actually found reporting, in degrees.
POSE_DEG = [-15.64, -1.49, -1.05, 1.14, 0.96, -72.33]

# Every pymycobot call that makes the arm do something. None may appear in a
# node that is documented as read-only.
WRITE_CALLS = (
    'send_angles', 'send_angle', 'send_coords', 'send_coord',
    'sync_send_angles', 'sync_send_coords', 'jog_angle', 'jog_coord',
    'jog_stop', 'set_fresh_mode', 'release_all_servos', 'power_off',
    'power_on', 'set_free_mode', 'focus_servo', 'release_servo',
    'set_servo_calibration', 'set_joint_min', 'set_joint_max',
    'set_gripper_state', 'set_gripper_value', 'stop', 'pause', 'resume',
)


@pytest.fixture
def bridge(monkeypatch):
    """
    Import the node module with rclpy and sensor_msgs left real.

    Both are installed here, so there is nothing to fake: these tests drive
    the real message type and the real parameter machinery, the same way
    arm_teleop's tests drive the real nodes. Only pymycobot is absent, and
    the node imports it lazily, so nothing needs patching for the pure
    functions.
    """
    sys.path.insert(0, str(PKG))
    mod = importlib.import_module('arm_hardware.mycobot_state_bridge')
    return importlib.reload(mod)


class FakeArm:
    """Answers get_angles from a scripted list, and records nothing else."""

    def __init__(self, replies):
        """Take a list of what each successive read should return."""
        self.replies = list(replies)
        self.reads = 0

    def get_angles(self):
        """Return the next scripted reply, repeating the last one forever."""
        self.reads += 1
        if len(self.replies) > 1:
            return self.replies.pop(0)
        return self.replies[0]


# --------------------------------------------------------- the read-only vow

def test_the_bridge_cannot_command_the_arm():
    """
    The claim in the docstring, enforced instead of trusted.

    This node is run beside a physical arm specifically because it has no
    command path. If a later change adds one, that safety argument silently
    stops being true, and nothing else in the stack would notice.
    """
    source = SOURCE.read_text()
    found = [call for call in WRITE_CALLS if call + '(' in source]
    assert found == [], \
        'these move the arm and must not appear in a read-only node: %s' % found


def test_it_says_outright_that_it_cannot_move_the_arm():
    """
    The promise has to be readable where an operator will look.

    A guarantee that lives only in a test is one an operator at the bench
    cannot check before running the thing next to a robot.
    """
    assert 'CANNOT MOVE THE ARM' in SOURCE.read_text()


# ------------------------------------------------------- the message length

def test_a_short_read_publishes_nothing(bridge):
    """
    Five angles must not become a five-joint JointState.

    A length mismatch throws std::out_of_range inside controller_manager's
    read, which takes down the control stack rather than this node. Refusing
    to publish loses one sample; publishing loses the robot.
    """
    node = object.__new__(bridge.MycobotStateBridge)
    node.arm = FakeArm([POSE_DEG[:5]])
    node.get_logger = lambda: types.SimpleNamespace(
        warning=lambda m: None, error=lambda m: None, info=lambda m: None)
    assert node.read_pose() is None


@pytest.mark.parametrize('reply', [
    None, [], [0.0] * 5, [0.0] * 7, 'garbage', [0.0, 0.0, 0.0, 0.0, 0.0, None],
    # The int cases are here because their absence was a real bug, not for
    # completeness. pymycobot signals failure with a bare int; -1 is truthy,
    # so it survived `not angles` and reached len(-1), raising TypeError and
    # killing the node. Every other shape above was imagined; this one is
    # what the hardware actually returned on the first run that failed.
    -1, 0, 1, 1.5, True,
])
def test_every_unusable_read_is_refused(bridge, reply):
    """
    The arm returns all of these in practice, so each is a real case.

    get_basic_version() answers -1 on this unit every single time, which is
    the standing reminder that a pymycobot getter returning nonsense is
    normal rather than exceptional.
    """
    node = object.__new__(bridge.MycobotStateBridge)
    node.arm = FakeArm([reply])
    node.get_logger = lambda: types.SimpleNamespace(
        warning=lambda m: None, error=lambda m: None, info=lambda m: None)
    assert node.read_pose() is None


def test_a_good_read_comes_back_as_six_floats(bridge):
    """The happy path, so the refusals above are not refusing everything."""
    node = object.__new__(bridge.MycobotStateBridge)
    node.arm = FakeArm([POSE_DEG])
    node.get_logger = lambda: types.SimpleNamespace(
        warning=lambda m: None, error=lambda m: None, info=lambda m: None)
    got = node.read_pose()
    assert got == pytest.approx(POSE_DEG)
    assert all(isinstance(v, float) for v in got)


def test_a_read_that_raises_is_caught_not_fatal(bridge):
    """
    A dropped relay connection must not kill the node.

    The relay is single-client and gets restarted by hand at a bench; a node
    that dies on the first dropped socket makes that a two-step recovery for
    no reason.
    """
    class Broken:
        """An arm whose socket has gone away."""

        def get_angles(self):
            """Fail the way a closed socket fails."""
            raise OSError(104, 'Connection reset by peer')

    node = object.__new__(bridge.MycobotStateBridge)
    node.arm = Broken()
    said = []
    node.get_logger = lambda: types.SimpleNamespace(
        warning=said.append, error=said.append, info=said.append)
    assert node.read_pose() is None
    assert said, 'it should say something rather than fail silently'


# ------------------------------------------------- the startup read check

def _bare(bridge, arm):
    """Build a node object with just enough on it to call verify_readable."""
    node = object.__new__(bridge.MycobotStateBridge)
    node.arm = arm
    node.get_logger = lambda: types.SimpleNamespace(
        warning=lambda m: None, error=lambda m: None, info=lambda m: None)
    return node


def test_an_arm_that_never_answers_refuses_to_start(bridge, monkeypatch):
    """
    A TCP connect to the vendor relay proves nothing, so prove it by reading.

    The relay is listen(1), single-client and single-threaded: when another
    client already holds it, a second connection is accepted by the kernel
    and then never serviced. Without this check the node logs "connected",
    publishes nothing, and the operator's only symptom is RViz complaining
    that base_link does not exist - which is what happened on 2026-09-30.
    """
    monkeypatch.setattr(bridge.time, 'sleep', lambda s: None)
    node = _bare(bridge, FakeArm([None]))
    with pytest.raises(SystemExit) as exc:
        node.verify_readable()
    msg = str(exc.value)
    assert 'ALREADY CONNECTED' in msg, 'it must name the usual cause'
    assert 'single-client' in msg
    assert '9000' in msg, 'it must show how to find the other client'
    assert 'mycobot_probe.py' in msg, 'and what to run if nothing holds it'


def test_an_arm_that_answers_is_allowed_to_start(bridge, monkeypatch):
    """The happy path, so the guard is not refusing everything."""
    monkeypatch.setattr(bridge.time, 'sleep', lambda s: None)
    node = _bare(bridge, FakeArm([POSE_DEG]))
    node.verify_readable()


def test_a_slow_arm_is_given_several_tries(bridge, monkeypatch):
    """
    One bad read at startup is normal; a run of them is not.

    The arm returns unusable values often enough that refusing on the first
    failure would make startup flaky for no reason.
    """
    monkeypatch.setattr(bridge.time, 'sleep', lambda s: None)
    node = _bare(bridge, FakeArm([None, None, POSE_DEG]))
    node.verify_readable()
    assert bridge.STARTUP_READ_TRIES >= 3


# ------------------------------------------------------------- the mapping

def test_identity_is_degrees_to_radians_and_nothing_else(bridge):
    """
    What Elephant's own code for this model does, and all it does.

    listen_real.py converts with deg * pi/180: no negations, no offsets. So
    identity is not a guess about the firmware, and any departure from it has
    to be justified by the RViz comparison rather than by taste.
    """
    out = bridge.to_radians(POSE_DEG, [1.0] * 6, [0.0] * 6)
    assert out == pytest.approx([math.radians(d) for d in POSE_DEG])


def test_a_sign_flip_is_expressible_without_touching_the_urdf(bridge):
    """
    When the comparison finds a flip, this is where it goes.

    The URDF describes the robot; it does not describe the firmware's opinion
    of the robot. Correcting a sign there would make the model wrong in order
    to make the numbers right.
    """
    out = bridge.to_radians(POSE_DEG, [1, -1, 1, 1, 1, 1], [0.0] * 6)
    assert out[1] == pytest.approx(math.radians(-POSE_DEG[1]))
    assert out[0] == pytest.approx(math.radians(POSE_DEG[0]))


def test_an_offset_is_applied_in_degrees_before_the_conversion(bridge):
    """
    Offsets are in degrees because the firmware's numbers are.

    Mixing units in a correction table is how a 90 degree offset becomes a
    1.57 degree one, silently.
    """
    out = bridge.to_radians([0.0] * 6, [1.0] * 6, [90.0, 0, 0, 0, 0, 0])
    assert out[0] == pytest.approx(math.pi / 2)


def test_sign_and_offset_compose_in_a_stated_order(bridge):
    """
    Sign first, then offset. Ambiguity here is a silent error, not a crash.

    With sign -1 and offset 10 on a 20 degree reading, the two orders give
    -10 and -30. Both are plausible-looking numbers, so the order has to be
    pinned by a test rather than inferred from the code later.
    """
    out = bridge.to_radians([20.0] + [0.0] * 5, [-1.0] + [1.0] * 5,
                            [10.0] + [0.0] * 5)
    assert out[0] == pytest.approx(math.radians(-10.0))


# ------------------------------------------------------------------- shape

def test_six_joints_is_not_negotiable(bridge):
    """
    A joint_names list of the wrong length is refused at construction.

    Failing at startup is the whole point: the alternative is discovering it
    when controller_manager throws out_of_range mid-run.
    """
    assert bridge.JOINT_COUNT == 6
    assert len(bridge.DEFAULT_JOINTS) == 6
    assert bridge.DEFAULT_JOINTS[0] == 'joint1'
    assert bridge.DEFAULT_JOINTS[-1] == 'joint6'


def test_the_default_rate_is_decimated(bridge):
    """
    D-020 requires it, for a reason invisible in the serial-only numbers.

    The relay takes one client and sustained 55.6 Hz of round trips, while
    cartesian_teleop publishes at 50 Hz. State at 50 plus commands at 50
    needs 100 Hz on one socket. The state half has to give way.
    """
    assert bridge.DEFAULT_RATE_HZ <= 30.0


def test_the_env_var_wins_when_it_is_set(bridge, monkeypatch):
    """An explicit answer must never be second-guessed by a search."""
    monkeypatch.setenv('MYCOBOT_PYTHONPATH', '/explicit/path')
    assert bridge.venv_candidates() == ['/explicit/path']


def test_without_the_env_var_it_looks_in_the_conventional_place(
        bridge, monkeypatch, tmp_path):
    """
    A stale shell must not be able to break this.

    The variable's absence on 2026-09-30 took four correct steps to become
    "RViz says there are missing transforms": ros.env edited while a terminal
    was open, bashrc had the older copy, the import failed and the node
    exited, so robot_state_publisher had no angles. Searching the
    conventional location removes the first step.
    """
    monkeypatch.delenv('MYCOBOT_PYTHONPATH', raising=False)
    sp = tmp_path / '.venvs' / 'mycobot' / 'lib' / 'python3.12' / 'site-packages'
    sp.mkdir(parents=True)
    monkeypatch.setenv('HOME', str(tmp_path))
    assert bridge.venv_candidates() == [str(sp)]


def test_the_search_is_globbed_not_pinned_to_one_python(
        bridge, monkeypatch, tmp_path):
    """
    The venv only works while its version matches the system interpreter.

    Pinning 3.12 into the search would make the next Python upgrade fail the
    same silent way this already failed once.
    """
    monkeypatch.delenv('MYCOBOT_PYTHONPATH', raising=False)
    sp = tmp_path / '.venvs' / 'mycobot' / 'lib' / 'python3.14' / 'site-packages'
    sp.mkdir(parents=True)
    monkeypatch.setenv('HOME', str(tmp_path))
    assert bridge.venv_candidates() == [str(sp)]


def test_a_found_fallback_is_reported_not_used_silently(
        bridge, monkeypatch, tmp_path):
    """
    Implicit search is fine; an unlogged one is not.

    Someone debugging the wrong pymycobot version needs to know which copy
    was loaded. "It found one somewhere" is how that becomes an hour.
    """
    monkeypatch.delenv('MYCOBOT_PYTHONPATH', raising=False)
    sp = tmp_path / '.venvs' / 'mycobot' / 'lib' / 'python3.12' / 'site-packages'
    sp.mkdir(parents=True)
    monkeypatch.setenv('HOME', str(tmp_path))
    said = []
    fake = types.ModuleType('pymycobot')
    fake.MyCobot280 = object
    monkeypatch.setitem(sys.modules, 'pymycobot', fake)
    bridge.import_pymycobot('MyCobot280', said.append)
    assert any(str(sp) in m for m in said), 'it must name the path it used'


def test_nothing_anywhere_says_how_to_create_the_venv(
        bridge, monkeypatch, tmp_path):
    """A dead end should hand over the command that fixes it."""
    monkeypatch.delenv('MYCOBOT_PYTHONPATH', raising=False)
    monkeypatch.setenv('HOME', str(tmp_path))

    real = __import__

    def blocked(name, *a, **kw):
        """Refuse pymycobot, pass everything else through."""
        if name == 'pymycobot':
            raise ImportError('no pymycobot')
        return real(name, *a, **kw)

    monkeypatch.setattr('builtins.__import__', blocked)
    with pytest.raises(SystemExit) as exc:
        bridge.import_pymycobot('MyCobot280')
    msg = str(exc.value)
    assert 'python3 -m venv' in msg, 'it should give the creating command'
    assert 'terminal opened before the edit' in msg, \
        'the stale-shell trap is what actually bit, so it must be named'


def test_a_missing_pymycobot_names_the_venv(bridge, monkeypatch):
    """
    The most likely first failure, and a traceback would not explain it.

    pymycobot has no rosdep key and lives in a venv because Ubuntu 24.04 is
    PEP 668 marked, while a colcon-installed entry point runs under the
    system interpreter. So this failure is the default experience until
    MYCOBOT_PYTHONPATH is set, and the message is what closes that gap.
    """
    monkeypatch.delenv('MYCOBOT_PYTHONPATH', raising=False)
    monkeypatch.setitem(sys.modules, 'pymycobot', None)

    real_import = __builtins__['__import__'] \
        if isinstance(__builtins__, dict) else __builtins__.__import__

    def blocked(name, *args, **kwargs):
        """Refuse pymycobot, pass everything else through."""
        if name == 'pymycobot':
            raise ImportError('no pymycobot')
        return real_import(name, *args, **kwargs)

    monkeypatch.setitem(sys.modules, 'pymycobot', None)
    monkeypatch.setattr('builtins.__import__', blocked)
    with pytest.raises(SystemExit) as exc:
        bridge.import_pymycobot('MyCobot280Socket')
    msg = str(exc.value)
    assert 'MYCOBOT_PYTHONPATH' in msg
    assert 'ros.env' in msg
    assert 'Traceback' not in msg
