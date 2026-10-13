"""
Hold up Step & scan (D-031): held motion goes out in steps, with pauses to scan.

The gate is pure arithmetic on the panel's /joy axes and a steady clock, so
these drive it with chosen times. Buttons never pass through it at all
(station_app hands it the axes only), so nothing here can hold back PARK.
"""
import pytest

from arm_station import lidar_mode as lm

PUSH = [0.0, 0.8, 0.0, 0.0]
REST = [0.0, 0.0, 0.0, 0.0]


@pytest.fixture
def gate():
    return lm.StepGate(move_s=0.4, pause_s=1.0)


def test_a_push_moves_at_once(gate):
    assert gate.apply(PUSH, now=100.0) == PUSH


def test_then_it_holds_still_for_the_pause(gate):
    gate.apply(PUSH, now=100.0)
    assert gate.apply(PUSH, now=100.39) == PUSH
    assert gate.apply(PUSH, now=100.41) == REST
    assert gate.apply(PUSH, now=101.39) == REST


def test_and_moves_again_for_as_long_as_it_is_held(gate):
    gate.apply(PUSH, now=100.0)
    assert gate.apply(PUSH, now=101.41) == PUSH          # second step
    assert gate.apply(PUSH, now=101.81) == REST          # second pause


def test_letting_go_starts_the_next_push_moving(gate):
    gate.apply(PUSH, now=100.0)
    assert gate.apply(PUSH, now=100.6) == REST           # mid-pause
    assert gate.apply(REST, now=100.7) == REST           # let go
    assert gate.apply(PUSH, now=100.8) == PUSH           # moves at once


def test_a_stick_at_rest_is_not_a_push(gate):
    drift = [0.0, 0.03, -0.02, 0.0]
    assert gate.apply(drift, now=100.0) == drift
    assert gate.started is None


def test_every_axis_is_held_back_in_a_pause(gate):
    both = [0.5, -0.5, 0.2, 1.0]
    gate.apply(both, now=0.0)
    assert gate.apply(both, now=0.5) == [0.0] * 4


def test_the_pause_outlasts_what_the_cloud_builder_waits_for():
    """A pause shorter than still_s (0.5 s) + one revolution keeps nothing."""
    assert lm.STEP_PAUSE_S > 0.5 + 0.1


# --- the remembered choice --------------------------------------------------

def test_step_mode_is_on_until_it_is_turned_off(tmp_path):
    assert lm.read_step_mode(str(tmp_path)) is True


def test_the_choice_is_remembered(tmp_path):
    lm.save_step_mode(False, str(tmp_path))
    assert lm.read_step_mode(str(tmp_path)) is False
    lm.save_step_mode(True, str(tmp_path))
    assert lm.read_step_mode(str(tmp_path)) is True
    assert [p.name for p in (tmp_path / 'arm_station').iterdir()] == ['lidar_step_mode']
