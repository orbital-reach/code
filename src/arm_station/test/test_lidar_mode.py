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

def test_scanning_is_semi_auto_until_something_else_is_picked(tmp_path):
    assert lm.read_scan_mode(str(tmp_path)) == lm.SCAN_SEMI


def test_the_choice_is_remembered(tmp_path):
    for mode in (lm.SCAN_MANUAL, lm.SCAN_AUTO, lm.SCAN_SEMI):
        lm.save_scan_mode(mode, str(tmp_path))
        assert lm.read_scan_mode(str(tmp_path)) == mode
    assert [p.name for p in (tmp_path / 'arm_station').iterdir()] == ['lidar_scan_mode']


def test_an_unknown_mode_is_not_saved(tmp_path):
    with pytest.raises(ValueError):
        lm.save_scan_mode('sideways', str(tmp_path))
    assert not (tmp_path / 'arm_station' / 'lidar_scan_mode').exists()


@pytest.mark.parametrize('old, mode', [('on', lm.SCAN_SEMI), ('off', lm.SCAN_MANUAL)])
def test_the_old_step_and_scan_box_is_read_once_and_kept(tmp_path, old, mode):
    """D-031's box, on or off, becomes Semi-auto or Manual (D-054)."""
    folder = tmp_path / 'arm_station'
    folder.mkdir()
    (folder / 'lidar_step_mode').write_text(old + '\n', encoding='utf-8')
    assert lm.read_scan_mode(str(tmp_path)) == mode
    lm.save_scan_mode(lm.SCAN_AUTO, str(tmp_path))
    assert lm.read_scan_mode(str(tmp_path)) == lm.SCAN_AUTO   # the new file wins
