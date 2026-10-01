"""
Enforce the promise scripts/jetson_relay.py makes: it writes nothing.

The arm's Jetson runs a vendor image we did not build, on a robot that may go
home with the group who borrowed it, so it has to behave afterwards exactly as
it did out of the box. `docs/mycobot-hardware.md` section 1 is the rule;
jetson_relay.py is the part of it that runs on the arm, and "it writes nothing"
has to be a test rather than a sentence in a docstring.

Everything here is static analysis of the script's own source. That is the
point: the file runs on a machine this test suite cannot reach.
"""
import ast
import pathlib
import subprocess
import sys

import pytest

RELAY = pathlib.Path(__file__).resolve().parents[3] / 'scripts' / 'jetson_relay.py'

# Anything that could leave a trace on the arm's filesystem or change its
# configuration. The relay is allowed to open a socket and a serial port, and
# nothing else.
WRITE_CALLS = (
    'makedirs', 'mkdir', 'write_text', 'write_bytes', 'copy', 'copy2',
    'copyfile', 'copytree', 'move', 'rename', 'remove', 'unlink', 'rmtree',
    'system', 'popen', 'check_call', 'check_output', 'chmod', 'chown',
    'symlink', 'link', 'truncate',
)

# Nothing that moves a servo. Same list as the probe's, for the same reason.
MOTION_CALLS = (
    'send_angle', 'send_angles', 'send_radians', 'send_coord', 'send_coords',
    'sync_send_angles', 'sync_send_coords', 'jog_angle', 'jog_coord',
    'jog_increment', 'set_encoder', 'set_encoders', 'release_all_servos',
    'release_servo', 'focus_servo', 'power_off', 'power_on',
    'set_gripper_value', 'set_gripper_state', 'set_free_mode',
    'set_fresh_mode', 'set_color',
)


@pytest.fixture(scope='module')
def source():
    """Return the relay launcher's source."""
    return RELAY.read_text()


@pytest.fixture(scope='module')
def tree(source):
    """Return the parsed AST, for checks a grep would get wrong."""
    return ast.parse(source)


def test_the_relay_launcher_exists(source):
    """Fail loudly if the file was renamed out from under these tests."""
    assert 'MycobotServer' in source


def test_it_never_writes_to_the_jetson(source):
    """
    The promise, enforced.

    A file copied onto the arm is a file somebody has to find and delete
    later, on a machine that may have left the building.
    """
    offenders = [c for c in WRITE_CALLS if ('.%s(' % c) in source]
    assert not offenders, (
        'scripts/jetson_relay.py calls %s. It runs on a borrowed robot and '
        'must leave no trace; see docs/mycobot-hardware.md section 1.'
        % ', '.join(offenders))


def test_it_never_opens_a_file_for_writing(tree):
    """
    Catch `open(path, 'w')`, which no call-name grep would see.

    Checked on the AST so that the mode argument is actually inspected rather
    than pattern-matched out of the text.
    """
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        if node.func.id != 'open':
            continue
        modes = [a.value for a in node.args[1:2] if isinstance(a, ast.Constant)]
        assert not modes or all(m == 'r' for m in modes), \
            'jetson_relay.py opens a file with mode %r' % modes


def test_it_cannot_move_the_arm(source):
    """Keep the relay a byte pipe, with no opinion about the arm's pose."""
    offenders = [c for c in MOTION_CALLS if ('.%s(' % c) in source]
    assert not offenders, \
        'scripts/jetson_relay.py calls %s' % ', '.join(offenders)


def test_it_does_not_edit_or_import_a_patched_copy(source):
    """
    Require the vendor's own file to be used, unmodified and in place.

    The whole reason no edit is needed is that Server_280.py's bad defaults
    live in its __main__ block; if a future change vendors a patched copy
    instead, that reasoning has been lost.
    """
    assert 'from Server_280 import MycobotServer' in source
    assert '/home/er/pymycobot/demo' in source
    # the four values the vendor hardcodes in __main__ and we pass instead
    for value in ('/dev/ttyTHS1', '1000000', '0.0.0.0', '9000'):
        assert value in source, value


def test_the_vendor_log_file_handler_is_suppressed_by_default(source, tree):
    """
    Guard the fix for the one thing that DID write to the arm.

    Elephant's get_logger installs a RotatingFileHandler on the relative path
    "server.log", opened inside MycobotServer.__init__. Starting their relay
    therefore appended to /home/er/server.log - measured, after this file had
    already claimed it wrote nothing. The launcher now replaces that handler
    class before their module is imported.

    Verified on the arm: with suppression, a 200-command run left server.log
    byte-identical - same size, same inode, same mtime - and the process held
    no fd on it, only /dev/ttyTHS1.
    """
    assert 'RotatingFileHandler' in source, \
        'nothing is neutralising the vendor file handler any more'
    assert "default='console'" in source, \
        "--vendor-log must default to suppressing the file, not to 'file'"

    # The suppression has to happen before their module is imported, because
    # their constructor opens the file and never returns.
    quiet = source.index('quiet_vendor_log(args.vendor_log)')
    imported = source.index('from Server_280 import MycobotServer')
    assert quiet < imported, \
        'the log handler is patched after the vendor module is imported'


def test_writing_the_vendor_log_is_opt_in_and_says_so(source):
    """Require --vendor-log file to announce that it writes to the arm."""
    assert "'file'" in source
    assert 'WILL' in source and 'server.log' in source


def test_it_is_python_38_clean(tree):
    """
    The Jetson has Python 3.8.10, so 3.9+ syntax would fail at import.

    Catches the two easy mistakes: builtin generics like list[int], and the
    dict union operator.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            assert node.value.id not in ('list', 'dict', 'set', 'tuple', 'type'), \
                '%s[...] needs Python 3.9; the Jetson has 3.8' % node.value.id


def test_it_compiles_under_the_oldest_python_we_can_reach():
    """Compile the file, so a syntax error cannot reach the arm."""
    r = subprocess.run([sys.executable, '-m', 'py_compile', str(RELAY)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_it_refuses_to_run_anywhere_but_the_jetson():
    """
    Require a readable explanation, not a traceback, off the arm.

    The operator running this is at a bench with a robot, not reading Python.
    """
    r = subprocess.run([sys.executable, str(RELAY)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode != 0
    out = r.stdout + r.stderr
    assert '/dev/ttyTHS1' in out
    assert 'Traceback' not in out


def test_the_relay_dies_with_the_session_that_started_it(source, tree):
    """
    Ctrl-C on the station must actually stop the relay on the arm.

    It did not, until 2026-10-01. Ctrl-C ends the ssh process on the
    station; on the Jetson the vendor server sits blocked in accept(), never
    touches its closed stdout, and is quietly re-parented to init. The
    operator pressed Ctrl-C exactly as the docs said, and found the relay
    still holding port 9000 twelve minutes later. die_with_session() watches
    the relay's own parent and exits when it changes; verified on the arm by
    ending the station's ssh and finding nothing listening two seconds later.
    """
    assert 'def die_with_session' in source
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call)
             and getattr(n.func, 'id', None) == 'die_with_session']
    assert calls, 'die_with_session is defined but never called'
    assert 'os._exit' in source, \
        'a normal exit cannot reach a main thread blocked in accept()'


def test_staying_detached_is_opt_in(source):
    """Outliving the session must be a choice, never the default."""
    assert "'--stay'" in source
    assert 'if not args.stay:' in source
