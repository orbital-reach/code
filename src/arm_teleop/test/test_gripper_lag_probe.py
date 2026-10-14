"""
Hold scripts/gripper_lag_probe.py to driving the gripper and nothing else.

It publishes /joy on whatever graph it is pointed at, the real arm's
included, under an approval that names the gripper alone. So the thing
worth proving is that no message it can build moves anything else, and
that its replay of the jaws matches the motion measured on 2026-10-13.
"""
import importlib.util
import pathlib

import pytest

SCRIPT = (pathlib.Path(__file__).resolve().parents[3] / 'scripts'
          / 'gripper_lag_probe.py')


@pytest.fixture(scope='module')
def probe():
    """Load the script as a module; importing it starts nothing."""
    spec = importlib.util.spec_from_file_location('gripper_lag_probe', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_joy_carries_only_the_grippers_axis_and_button(probe):
    """Axis 9 and button 14 are the gripper's (joy_contract.yaml)."""
    assert (probe.AXIS, probe.BUTTON) == (9, 14)
    for axis, button in ((-1.0, 0), (1.0, 0), (0.0, 1), (5.0, 1), (0.0, 0)):
        axes, buttons = probe.joy_values(axis, button)
        assert all(v == 0.0 for i, v in enumerate(axes) if i != probe.AXIS)
        assert all(v == 0 for i, v in enumerate(buttons) if i != probe.BUTTON)
        assert -1.0 <= axes[probe.AXIS] <= 1.0


def test_every_step_of_the_sequence_is_a_gripper_control(probe):
    assert {kind for _, kind, _, _, _ in probe.SEQUENCE} <= {'hold', 'toggle'}


def test_the_jaw_replay_strokes_at_the_measured_speed(probe):
    """From rest, JAW_START_S late, then 0-100 in JAW_STROKE_S."""
    path = probe.jaws([(10.0, 0)], 10.0, 100)
    moving = [t for (t, v), (_, v0) in zip(path[1:], path) if v != v0]
    assert moving[0] - 10.0 == pytest.approx(probe.JAW_START_S, abs=0.011)
    assert moving[-1] - moving[0] == pytest.approx(probe.JAW_STROKE_S, abs=0.03)


def test_a_moving_jaw_obeys_a_new_goal_late_too(probe):
    """Measured 2026-10-13: a stop sent mid-stroke was obeyed ~0.25 s late."""
    path = [(t, v) for t, v in probe.jaws([(10.0, 0), (10.5, 100)], 10.0, 100)
            if t >= 10.5]
    turned_at = min(path, key=lambda p: p[1])[0]
    assert turned_at == pytest.approx(10.5 + probe.JAW_START_S, abs=0.02)
