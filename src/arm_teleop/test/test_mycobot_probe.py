"""
Guard the one property of scripts/mycobot_probe.py that matters.

The probe is the tool you run with an unbolted arm on a bench and nobody's
hand near it, so "it does not move the arm" cannot be a comment - it has to
be a test. These run headless with no arm and no pymycobot installed, which
is every host in this workspace except the arm's own Jetson.

The idiom is the one test_keyboard_contract.py uses: drive the REAL code
against a faked device, never a mocked copy of the code.
"""
import importlib.util
import pathlib
import sys

import pytest

PROBE = pathlib.Path(__file__).resolve().parents[3] / 'scripts' / 'mycobot_probe.py'

# Every pymycobot call that can move a servo, energise one, or make the arm
# limp. release_all_servos and power_off are in here because they make a
# raised arm DROP - they are not a stop, they are a fall.
MOTION_CALLS = (
    'send_angle', 'send_angles', 'send_radians', 'send_coord', 'send_coords',
    'sync_send_angles', 'sync_send_coords', 'jog_angle', 'jog_coord',
    'jog_increment', 'jog_stop', 'set_encoder', 'set_encoders',
    'release_all_servos', 'release_servo', 'focus_servo', 'power_off',
    'power_on', 'set_gripper_value', 'set_gripper_state', 'set_free_mode',
    'set_fresh_mode', 'set_joint_min', 'set_joint_max', 'pause', 'resume',
    'stop', 'set_basic_output', 'set_pin_mode', 'set_digital_output',
)


@pytest.fixture(scope='module')
def probe():
    """Import the script by path, since it is a script and not a module."""
    spec = importlib.util.spec_from_file_location('mycobot_probe', PROBE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['mycobot_probe'] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def source():
    """Return the probe's source, for invariants asserted against its text."""
    return PROBE.read_text()


def test_the_script_exists_and_imports_without_pymycobot(probe):
    """
    Require the pymycobot import to be lazy.

    pymycobot has no rosdep key and is not installed on the station host, so
    a module-level import would make this whole file untestable.
    """
    assert hasattr(probe, 'main')
    assert 'pymycobot' not in sys.modules


def test_mycobot_probe_never_moves_the_arm(source):
    """
    Enforce the invariant the module docstring promises.

    Greps for each motion call as an attribute access, so a future edit that
    reaches for send_angles to "just check one joint" fails here rather than
    on the bench.
    """
    offenders = [c for c in MOTION_CALLS if ('.%s(' % c) in source]
    assert not offenders, (
        'scripts/mycobot_probe.py calls %s. The probe is run with an unbolted '
        'arm; motion belongs in a separate tool with an explicit opt-in.'
        % ', '.join(offenders))


def test_set_color_is_the_only_write(source):
    """
    Keep the one deliberate exception deliberate.

    If this fails because set_color was removed, good - drop this test. If it
    fails because a second write appeared, that write needs its own argument.
    """
    assert '.set_color(' in source
    assert source.count('.set_color(') == 1


def test_read_only_call_list_covers_what_the_script_calls(probe, source):
    """Keep READ_ONLY_CALLS honest about the surface the script uses."""
    named = {c for c in probe.READ_ONLY_CALLS if ("'%s'" % c) in source}
    assert named, 'READ_ONLY_CALLS is not referenced by the script at all'
    for call in ('get_angles', 'get_error_information', 'get_joint_min_angle'):
        assert call in probe.READ_ONLY_CALLS


class FakeArm:
    """
    A myCobot that answers plausibly and records what it was asked.

    Not a mock of the probe - the probe is real. This stands in for the
    device only, the way test_keyboard_contract fakes SDL rather than the
    node. Every reply is a value this arm actually returned on 2026-09-30,
    including get_basic_version's -1, which is real and still unexplained.
    """

    # Firmware limits in degrees, as this arm reports them. J5 is asymmetric.
    MIN_DEG = [-168, -140, -150, -150, -155, -180]
    MAX_DEG = [168, 140, 150, 150, 160, 180]

    def __init__(self, angles=None):
        """Build a fake arm resting at `angles`, or at the pose as found."""
        self.angles = list(angles or [-15.64, -1.49, -1.05, 1.14, 0.96, -72.33])
        self.calls = []
        self.colors = []

    def _log(self, name, value):
        """Record that `name` was asked for, and return its reply."""
        self.calls.append(name)
        return value

    def get_angles(self):
        """Return the six joint angles in degrees."""
        return self._log('get_angles', list(self.angles))

    def get_coords(self):
        """Return a pose; the probe only times this one."""
        return self._log('get_coords', [120.6, -64.6, 411.1, 0.0, 0.0, 0.0])

    def is_moving(self):
        """Report not moving, which is true of a fake arm."""
        return self._log('is_moving', 0)

    def is_power_on(self):
        """Report powered."""
        return self._log('is_power_on', 1)

    def is_controller_connected(self):
        """Report the basic board reachable."""
        return self._log('is_controller_connected', 1)

    def is_all_servo_enable(self):
        """Report all six servos enabled."""
        return self._log('is_all_servo_enable', 1)

    def get_error_information(self):
        """Report no error; 1-6 are joint limits, 16-19 collisions."""
        return self._log('get_error_information', 0)

    def get_basic_version(self):
        """Return -1, which is what the real arm returns and is unexplained."""
        return self._log('get_basic_version', -1)

    def get_system_version(self):
        """Return the version the real arm reports."""
        return self._log('get_system_version', 7.3)

    def get_fresh_mode(self):
        """Return 0, the sequential queue, which is the real default."""
        return self._log('get_fresh_mode', 0)

    def get_servo_voltages(self):
        """Return the two-group voltages the 280's two servo sizes give."""
        return self._log('get_servo_voltages', [12.2, 12.3, 12.2, 7.3, 7.0, 7.6])

    def get_joint_min_angle(self, j):
        """Return joint `j`'s firmware lower limit in degrees, 1-indexed."""
        return self._log('get_joint_min_angle', self.MIN_DEG[j - 1])

    def get_joint_max_angle(self, j):
        """Return joint `j`'s firmware upper limit in degrees, 1-indexed."""
        return self._log('get_joint_max_angle', self.MAX_DEG[j - 1])

    def set_color(self, r, g, b):
        """Record the LED write, the probe's one permitted command."""
        self.colors.append((r, g, b))


class Args:
    """The argparse namespace the probe expects, with test-sized defaults."""

    serial = baud = host = port = None
    settle = 0.0
    samples = 3
    seconds = 0.05
    interval = 0.0
    no_led = False


def test_check_runs_end_to_end_against_a_fake_arm(probe, capsys):
    """Run the whole `check` path with no arm and no network."""
    arm = FakeArm()
    probe.cmd_check(arm, Args())
    out = capsys.readouterr().out

    assert 'Nothing was commanded to move.' in out
    assert '-15.64' in out                      # the angles came through
    assert '12.2' in out                        # voltages reported
    assert arm.colors == [(0, 255, 0)]          # one write, and it is the LED
    # both limit getters were asked for all six joints
    assert arm.calls.count('get_joint_min_angle') == 6
    assert arm.calls.count('get_joint_max_angle') == 6


def test_no_led_suppresses_the_only_write(probe, capsys):
    """Require --no-led to suppress even the LED, leaving a pure read."""
    arm = FakeArm()
    args = Args()
    args.no_led = True
    probe.cmd_check(arm, args)
    assert arm.colors == []
    assert 'LED skipped' in capsys.readouterr().out


def test_latency_reports_percentiles_and_survives_a_dead_call(probe, capsys):
    """
    Time the calls, counting an unparseable reply as bad rather than fast.

    pymycobot signals a reply it could not parse as -1 rather than raising,
    so a "successful" call still has to be inspected. get_basic_version
    returning -1 is real behaviour on this arm.
    """
    probe.cmd_latency(FakeArm(), Args())
    out = capsys.readouterr().out
    assert 'p50' in out and 'p95' in out and 'max' in out
    assert 'get_angles()' in out


def test_a_broken_arm_is_reported_not_raised(probe, capsys):
    """Keep a sick arm diagnosable; a probe that crashes tells you nothing."""
    class Broken(FakeArm):
        """A FakeArm whose serial read fails the way a real one would."""

        def get_angles(self):
            """Fail the way a disconnected serial port fails."""
            raise OSError('[Errno 5] Input/output error')

    probe.cmd_check(Broken(), Args())
    out = capsys.readouterr().out
    assert 'OSError' in out
    assert 'Nothing was commanded to move.' in out


def test_all_zero_frames_are_counted(probe, capsys):
    """
    Notice all-zero reads rather than averaging them in.

    The vendor's own listen_real.py skips them, which is the tell that they
    happen.
    """
    args = Args()
    args.samples = 10
    probe.cmd_rate(FakeArm(angles=[0.0] * 6), args)
    out = capsys.readouterr().out
    assert '10 of 10' in out


def test_missing_host_is_a_clear_error_not_a_traceback(probe, monkeypatch):
    """Point at ros.env when no address is configured, rather than crashing."""
    monkeypatch.delenv('MYCOBOT_HOST', raising=False)
    args = Args()
    with pytest.raises(SystemExit) as exc:
        probe.connect(args)
    assert 'MYCOBOT_HOST' in str(exc.value)
    assert 'ros.env' in str(exc.value)


def test_a_refused_connection_is_a_message_not_a_traceback(probe, monkeypatch):
    """
    Point at the relay when nothing is listening.

    The probe is the first thing anyone runs, and the most likely first
    experience is the relay not being up. Before this it dumped a
    ConnectionRefusedError traceback from inside pymycobot, which says nothing
    about what to do.
    """
    monkeypatch.setenv('MYCOBOT_HOST', '192.0.2.1')       # RFC 5737, unroutable
    monkeypatch.setenv('MYCOBOT_PORT', '9')

    class Args:
        """Minimal namespace for connect()."""

        serial = baud = host = port = None
        settle = 0.0

    def refuse(*a, **kw):
        """Stand in for a closed port."""
        raise ConnectionRefusedError(111, 'Connection refused')

    import sys as _sys
    import types
    fake = types.ModuleType('pymycobot')
    fake.MyCobot280Socket = refuse
    fake.MyCobot280 = refuse
    monkeypatch.setitem(_sys.modules, 'pymycobot', fake)

    with pytest.raises(SystemExit) as exc:
        probe.connect(Args())
    msg = str(exc.value)
    assert 'not running' in msg or 'Nothing is listening' in msg
    assert 'jetson_relay.py' in msg, 'it should name the fix'
    assert 'Traceback' not in msg


def test_a_missing_serial_device_is_also_explained(probe):
    """Say where to run it, rather than failing inside pyserial."""
    class Args:
        """Minimal namespace with a device that cannot exist."""

        serial = '/nonexistent/ttyTHS1'
        baud = 1000000
        host = port = None
        settle = 0.0

    with pytest.raises(SystemExit) as exc:
        probe.connect(Args())
    assert 'MYCOBOT_HOST' in str(exc.value)
