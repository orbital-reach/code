"""
Hold scripts/mycobot_gripper_track.py to moving the gripper and nothing else.

It runs on the arm with a person watching, under an approval that names the
gripper alone: a fake arm offering ONLY the allowed calls raises on any
other, and every call must name the flexible gripper (type 4).
"""
import importlib.util
import pathlib

import pytest

SCRIPT = (pathlib.Path(__file__).resolve().parents[3] / 'scripts'
          / 'mycobot_gripper_track.py')
ALLOWED = {'set_gripper_value', 'get_gripper_value', 'is_gripper_moving'}


@pytest.fixture
def mod():
    """Load the script as a module, without running it."""
    spec = importlib.util.spec_from_file_location('mycobot_gripper_track', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Jaws:
    """A gripper that records its calls and refuses every other; jaws at 88 u/s."""

    def __init__(self, clock):
        """Start open, recording nothing."""
        self.calls, self.clock = [], clock
        self.pos, self.target, self.t = 100.0, 100.0, 0.0

    def _advance(self):
        dt, self.t = self.clock[0] - self.t, self.clock[0]
        step = 88.0 * dt
        err = self.target - self.pos
        self.pos = self.target if abs(err) <= step else self.pos + (step if err > 0 else -step)

    def __getattr__(self, name):
        """Hand out a recorder for an allowed call; refuse anything else."""
        if name not in ALLOWED:
            raise AssertionError('the track script called %s' % name)

        def call(*args):
            self.calls.append((name, args))
            self._advance()
            if name == 'set_gripper_value':
                self.target = float(args[0])
                return 1
            if name == 'get_gripper_value':
                return int(round(self.pos)) & 0xff
            return 1 if self.pos != self.target else 0
        return call


def _run(mod):
    clock = [0.0]
    arm = Jaws(clock)

    def sleep(s):
        clock[0] += s
    rows = mod.run(arm, sleep=sleep, now=lambda: clock[0], say=lambda *a: None)
    return arm, rows


def test_it_moves_the_gripper_and_nothing_else(mod):
    arm, _ = _run(mod)
    assert {n for n, _ in arm.calls} <= ALLOWED
    for name, args in arm.calls:
        assert args[-1] == 4 if name != 'is_gripper_moving' else True, (name, args)
        if name == 'set_gripper_value':
            assert 0 <= args[0] <= 100 and args[1] == mod.SPEED


def test_every_trial_records_a_release_and_reads(mod):
    _, rows = _run(mod)
    trials = {label for _, label, _, _ in rows}
    assert trials == {w + ' ' + d for w in ('stream', 'lead', 'end')
                      for d in ('close', 'open')}
    for label in trials:
        kinds = [k for _, lab, k, _ in rows if lab == label]
        assert kinds.count('release') == 1 and kinds.count('read') > 10


def test_the_stream_rises_at_the_stations_rate(mod):
    _, rows = _run(mod)
    sends = [(t, v) for t, lab, k, v in rows if lab == 'stream close' and k == 'send']
    gaps = [b[0] - a[0] for a, b in zip(sends, sends[1:-1])]
    assert all(g == pytest.approx(mod.STEP_S, abs=mod.POLL_S + 0.01) for g in gaps), gaps
