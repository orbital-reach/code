"""
Hold scripts/mycobot_gripper_check.py to moving the gripper and nothing else.

It is run with a person watching the arm, under an approval that names the
gripper alone, so the thing worth proving is that no joint can move: a fake
arm that offers ONLY the calls the script is allowed raises on anything else.
"""
import importlib.util
import pathlib

import pytest

SCRIPT = (pathlib.Path(__file__).resolve().parents[3] / 'scripts'
          / 'mycobot_gripper_check.py')
ALLOWED = {'get_gripper_value', 'set_gripper_value', 'set_gripper_state',
           'set_color', 'is_gripper_moving', 'get_servo_data'}


@pytest.fixture
def mod():
    """Load the script as a module, without running it."""
    spec = importlib.util.spec_from_file_location('mycobot_gripper_check', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OnlyGripper:
    """An arm that records the calls it allows and refuses every other."""

    def __init__(self):
        """Record nothing yet."""
        self.calls = []

    def __getattr__(self, name):
        """Hand out a recorder for an allowed call; refuse anything else."""
        if name not in ALLOWED:
            raise AssertionError('the gripper check called %s' % name)

        def call(*args):
            self.calls.append((name, args))
            return 255 if name == 'get_gripper_value' else 1
        return call


def _run(mod, arm, **kw):
    clock = [0.0]

    def sleep(s):
        clock[0] += s
    return mod.run(arm, sleep=sleep, now=lambda: clock[0], out=lambda *a: None, **kw)


def test_it_moves_the_gripper_and_nothing_else(mod):
    arm = OnlyGripper()
    _run(mod, arm)
    assert {name for name, _ in arm.calls} <= ALLOWED
    moves = [c for c in arm.calls if c[0].startswith('set_gripper')]
    assert moves


def test_every_gripper_call_names_the_flexible_gripper(mod):
    arm = OnlyGripper()
    _run(mod, arm)
    for name, args in arm.calls:
        if name.startswith('set_gripper') or name == 'get_gripper_value':
            assert args[-1] == 4, (name, args)


def test_with_the_adaptive_gripper_every_gripper_call_names_type_1(mod):
    """--gripper adaptive (D-063): the same sequence, pymycobot's type 1."""
    arm = OnlyGripper()
    _run(mod, arm, gripper_type=mod.GRIPPER_TYPES['adaptive'])
    named = [args for name, args in arm.calls
             if name.startswith('set_gripper') or name == 'get_gripper_value']
    assert named and all(args[-1] == 1 for args in named), named
    assert {name for name, _ in arm.calls} <= ALLOWED


def test_the_stream_step_is_shaped_like_the_bridges(mod):
    """Ten steps of 10 down to closed, 0.24 s apart, at speed 50."""
    arm = OnlyGripper()
    record = _run(mod, arm)
    stream = [r for r in record if r[1].startswith('CLOSE as the station')]
    values = [r[2][1][0] for r in stream]
    assert values == list(range(90, -1, -10))
    assert all(r[2][1][1] == 50 for r in stream)
    gaps = [b[0] - a[0] for a, b in zip(stream, stream[1:])]
    assert gaps == pytest.approx([mod.STREAM_GAP_S] * len(gaps))


def test_it_ends_blue_even_if_a_call_fails(mod):
    """The LED says 'finished' whichever way it finished."""
    arm = OnlyGripper()
    original = arm.__getattr__('set_gripper_value')
    count = [0]

    def failing(*args):
        count[0] += 1
        if count[0] == 2:
            raise OSError('link dropped')
        return original(*args)
    arm.set_gripper_value = failing
    with pytest.raises(OSError):
        _run(mod, arm)
    assert arm.calls[-1] == ('set_color', (0, 0, 255))


def test_servo_reads_touch_the_gripper_servo_only(mod):
    """get_servo_data is a read, and only ever of servo 7, never a joint's."""
    arm = OnlyGripper()
    _run(mod, arm)
    reads = [args for name, args in arm.calls if name == 'get_servo_data']
    assert reads
    assert all(args[0] == 7 for args in reads), reads


def test_the_moving_flag_is_read_while_watching(mod):
    """Every step is timed when the flag answers."""
    arm = OnlyGripper()
    _run(mod, arm)
    polls = sum(1 for name, _ in arm.calls if name == 'is_gripper_moving')
    assert polls >= len(mod.STEPS) * int(mod.WATCH_S / mod.POLL_S), polls
