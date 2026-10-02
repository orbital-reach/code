"""
mycobot_servo_params.py reads freely and writes only what it is allowed to.

Tested against a fake arm: the script writes only what it is told, where it is
allowed to, after saying how to undo it.

The script exists because Elephant's own tools tune the myCobot's servos
(docs/mycobot-hardware.md section 10), and a servo register may persist
across power cycles. The arm has to be able to go home behaving as it came,
so the write path is the part worth pinning down: one register, from a short
list, inside a range, with the old value and the undo printed before the
write and the result read back after it.
"""
import importlib.util
import pathlib
import sys
import types

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[3] / 'scripts' / 'mycobot_servo_params.py'


@pytest.fixture
def mod(monkeypatch):
    """Import the script as a module, with sleeps made instant."""
    spec = importlib.util.spec_from_file_location('mycobot_servo_params', SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m.time, 'sleep', lambda _s: None)
    return m


class FakeArm:
    """Servo registers set to the factory table, plus a log of writes."""

    def __init__(self, factory, broken=()):
        self.reg = {(j, a): vals[j - 1] for a, (_n, vals) in factory.items()
                    for j in range(1, 7)}
        self.writes = []
        self.broken = set(broken)

    def get_servo_data(self, joint, address):
        """Return the register, or -1 the way a failed read does."""
        if (joint, address) in self.broken:
            return -1
        return self.reg[(joint, address)]

    def set_servo_data(self, joint, address, value):
        """Record and apply one write."""
        self.writes.append((joint, address, value))
        self.reg[(joint, address)] = value


def run(mod, monkeypatch, arm, *args):
    """Call main() with these arguments against this fake arm."""
    fake = types.ModuleType('pymycobot')
    fake.MyCobot280Socket = lambda host, port: arm
    monkeypatch.setitem(sys.modules, 'pymycobot', fake)
    monkeypatch.setattr(sys, 'argv', ['mycobot_servo_params.py', *args])
    return mod.main()


def test_reading_a_factory_arm_finds_no_difference(mod, monkeypatch, capsys):
    """A read-only pass over a factory-set arm writes nothing and differs nowhere."""
    arm = FakeArm(mod.FACTORY)
    assert run(mod, monkeypatch, arm) == 0
    assert arm.writes == []
    assert '0 differ' in capsys.readouterr().out


def test_a_changed_register_is_reported(mod, monkeypatch, capsys):
    """One register off the factory value shows as one difference."""
    arm = FakeArm(mod.FACTORY)
    arm.reg[(1, 23)] = 1
    assert run(mod, monkeypatch, arm) == 2
    assert '1 differ' in capsys.readouterr().out


def test_a_write_prints_its_undo_first_and_reads_back(mod, monkeypatch, capsys):
    """--set prints the old value and the undo, writes once, and verifies."""
    arm = FakeArm(mod.FACTORY)
    assert run(mod, monkeypatch, arm, '--set', '1', '23', '1') == 0
    out = capsys.readouterr().out
    assert arm.writes == [(1, 23, 1)]
    assert 'now 0, factory 0' in out
    assert '--set 1 23 0' in out                       # the undo
    assert out.index('UNDO') < out.index('wrote')
    assert 'read back 1' in out


@pytest.mark.parametrize('args', [
    ('--set', '1', '9', '1'),        # not a tuning register
    ('--set', '1', '5', '9'),        # the servo's ID
    ('--set', '1', '23', '50'),      # I far outside its range here
    ('--set', '7', '23', '1'),       # no joint 7
    ('--set', '0', '21', '20'),
])
def test_refused_writes_touch_nothing(mod, monkeypatch, args):
    """Anything outside the short list, its range, or joints 1-6 is refused."""
    arm = FakeArm(mod.FACTORY)
    with pytest.raises(SystemExit):
        run(mod, monkeypatch, arm, *args)
    assert arm.writes == []


def test_an_unreadable_register_is_not_written(mod, monkeypatch):
    """No old value means no undo, so no write."""
    arm = FakeArm(mod.FACTORY, broken={(1, 23)})
    with pytest.raises(SystemExit):
        run(mod, monkeypatch, arm, '--set', '1', '23', '1')
    assert arm.writes == []


def test_writing_the_value_already_there_writes_nothing(mod, monkeypatch, capsys):
    """Restoring a register that is already restored is a no-op."""
    arm = FakeArm(mod.FACTORY)
    assert run(mod, monkeypatch, arm, '--set', '2', '21', '32') == 0
    assert arm.writes == []
    assert 'nothing written' in capsys.readouterr().out
