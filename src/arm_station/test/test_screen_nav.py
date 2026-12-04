"""SCREEN MODE's decisions (D-079): where a jump lands, how the pointer and
a held stick move, and when the arm is frozen.

The jump tests are pages a child meets, drawn as boxes, each with what a
person looking at it would say "right" or "down" means there. No Qt.
"""

import pytest

from arm_station.control import screen_nav as sn
from arm_station.control.gamepad import ScreenState
from arm_station.panel.startup import MOST_FLASHES_PER_S

RIGHT, LEFT, DOWN, UP = (1, 0), (-1, 0), (0, 1), (0, -1)


def B(left, top, width=100, height=40):
    return sn.Box(left, top, width, height)


# --- where a jump lands ---------------------------------------------------------

def test_right_is_the_next_box_in_the_same_row_not_a_nearer_one_below():
    """YES  NO   with  HELP  just under the gap: right from YES is NO."""
    boxes = [B(0, 0), B(300, 0), B(120, 50)]
    assert sn.jump(boxes, 0, RIGHT) == 1
    assert sn.jump(boxes, 1, LEFT) == 0


def test_down_a_list_goes_one_at_a_time_and_stops_at_the_end():
    missions = [B(0, 60 * i, 400, 50) for i in range(4)]
    assert [sn.jump(missions, i, DOWN) for i in range(4)] == [1, 2, 3, None]
    assert [sn.jump(missions, i, UP) for i in range(4)] == [None, 0, 1, 2]


def test_down_from_a_tab_goes_to_what_is_under_it():
    """Three tabs over two side-by-side buttons: down from the right-hand
    tab is the right-hand button, not the first one."""
    tabs = [B(0, 0, 120, 30), B(130, 0, 120, 30), B(260, 0, 120, 30)]
    below = [B(0, 100, 180), B(200, 100, 180)]
    boxes = tabs + below
    assert sn.jump(boxes, 2, DOWN) == 4
    assert sn.jump(boxes, 0, DOWN) == 3
    assert sn.jump(boxes, 4, UP) in (1, 2)
    assert sn.jump(boxes, 3, UP) == 0


def test_with_nothing_level_the_nearest_that_way_wins_and_sideways_counts_heavily():
    """START at the right, below the text: right from BACK (at the left, a row
    higher) goes there, since it is the only box to the right; with a second,
    closer ahead but far down, the one less far sideways wins."""
    boxes = [B(0, 0), B(400, 100)]
    assert sn.jump(boxes, 0, RIGHT) == 1
    boxes.append(B(150, 600))
    assert sn.jump(boxes, 0, RIGHT) == 1


def test_a_box_barely_right_and_far_below_is_down_not_right():
    """Alone, it is still not where "right" goes: that is a push down."""
    boxes = [B(0, 0), B(150, 600)]
    assert sn.jump(boxes, 0, RIGHT) is None
    assert sn.jump(boxes, 0, DOWN) == 1


def test_a_box_behind_is_never_a_jump_forward():
    boxes = [B(200, 0), B(0, 0), B(100, 200)]
    assert sn.jump(boxes, 0, RIGHT) is None


def test_two_windows_side_by_side_are_one_screen():
    """The cameras window on the second monitor: right from the ops window's
    rightmost button reaches it."""
    ops = [B(1700, 500)]
    cameras = [B(1950, 480), B(3700, 900)]
    assert sn.jump(ops + cameras, 0, RIGHT) == 1


def test_a_diagonal_goes_to_the_box_that_way():
    grid = [B(0, 0), B(200, 0), B(0, 100), B(200, 100)]
    assert sn.jump(grid, 2, (1, -1)) == 1           # up-right from bottom-left
    assert sn.jump(grid, 1, (-1, 1)) == 2


def test_a_diagonal_with_nothing_that_way_takes_the_nearer_straight_step():
    """A row of two: a sloppy up-and-right from the left one means right."""
    row = [B(0, 0), B(200, 0)]
    assert sn.jump(row, 0, (1, -1)) == 1
    assert sn.jump(row, 1, (1, -1)) is None


def test_from_the_pointer_a_jump_goes_to_the_box_that_way_from_it():
    boxes = [B(0, 0), B(300, 0), B(300, 300)]
    assert sn.jump(boxes, None, RIGHT, point=(150, 20)) == 1
    assert sn.jump(boxes, None, DOWN, point=(350, 100)) == 2
    assert sn.jump(boxes, None, (0, 0), point=(0, 0)) is None


def test_with_a_pointer_the_ring_starts_on_the_box_nearest_it_not_the_biggest():
    """A window-tall edge tab is the biggest box, and never the one meant."""
    edge_tab = B(1880, 0, 40, 1080)
    boxes = [edge_tab, B(700, 500, 200, 60), B(100, 100, 200, 60)]
    assert sn.first_box(boxes, near=(800, 400)) == 1
    assert sn.first_box(boxes, near=(150, 130)) == 2         # inside it
    assert sn.first_box(boxes, preferred=[0], near=(800, 400)) == 0


def test_the_ring_starts_on_the_pages_main_box_else_the_biggest():
    boxes = [B(0, 0, 50, 30), B(100, 0, 300, 80), B(0, 100, 300, 80)]
    assert sn.first_box(boxes) == 1                  # biggest, top first
    assert sn.first_box(boxes, preferred=[2]) == 2
    assert sn.first_box([]) is None


# --- a held stick -----------------------------------------------------------------

def run(rep, held, start=0.0, until=None, dt=0.01):
    """Feed `held` (a function of time) every dt; the times of each step."""
    steps, t = [], start
    while t < until:
        d = rep.feed(held(t), t)
        if d is not None:
            steps.append((round(t, 3), d))
        t += dt
    return steps


def jumper():
    return sn.Repeater(sn.JUMP_SETTLE_S, sn.JUMP_DELAY_S, sn.JUMP_EVERY_S)


def test_one_push_is_one_jump():
    """Held for half a second, less than the pause before it repeats."""
    steps = run(jumper(), lambda t: RIGHT if t < 0.5 else (0, 0), until=2.0)
    assert [d for _, d in steps] == [RIGHT]


def test_held_it_repeats_after_a_pause_and_never_three_a_second():
    steps = run(jumper(), lambda t: DOWN, until=10.0)
    times = [t for t, _ in steps]
    assert times[1] - times[0] >= sn.JUMP_DELAY_S - 0.011
    gaps = [b - a for a, b in zip(times[1:], times[2:])]
    assert min(gaps) >= 1 / MOST_FLASHES_PER_S, min(gaps)
    assert len(steps) < 10 * MOST_FLASHES_PER_S


def test_two_switches_closed_close_together_are_one_diagonal_jump():
    """Right closes, and up 20 ms later: one jump, up-right."""
    steps = run(jumper(), lambda t: RIGHT if t < 0.02 else (1, -1), until=0.5)
    assert [d for _, d in steps] == [(1, -1)]


def test_a_switch_brushed_once_moving_does_not_turn_it():
    steps = run(jumper(), lambda t: RIGHT if t < 0.3 else (1, -1), until=1.5)
    assert {d for _, d in steps} == {RIGHT}


def test_swung_straight_across_with_no_reading_at_rest_is_a_new_push():
    steps = run(jumper(), lambda t: RIGHT if t < 0.3 else LEFT, until=0.5)
    assert [d for _, d in steps] == [RIGHT, LEFT]


def test_let_go_and_pushed_again_jumps_again_at_once():
    def held(t):
        return RIGHT if t < 0.1 or 0.2 <= t < 0.3 else (0, 0)
    assert len(run(jumper(), held, until=1.0)) == 2


# --- the pointer ---------------------------------------------------------------------

def travel(motion, x, y, seconds, dt=0.02):
    total, t = [0.0, 0.0], 0.0
    while t < seconds - 1e-9:
        dx, dy = motion.step(x, y, dt)
        total[0] += dx
        total[1] += dy
        t += dt
    return total


def test_the_pointer_starts_slow_enough_to_stop_on_a_small_button():
    """A tap of a fifth of a second moves it under 40 px, a button's height."""
    dx, dy = travel(sn.PointerMotion(), 1, 0, 0.2)
    assert 0 < dx < 40 and dy == 0


def test_held_it_speeds_up_enough_to_cross_a_screen_in_about_two_seconds():
    dx, _ = travel(sn.PointerMotion(), 1, 0, 2.5)
    assert dx > 1920


def test_up_is_up_the_screen_and_a_diagonal_is_no_faster():
    motion = sn.PointerMotion()
    _, dy = travel(motion, 0, 1, 0.2)
    assert dy < 0
    straight = travel(sn.PointerMotion(), 1, 0, 1.0)[0]
    diagonal = travel(sn.PointerMotion(), 1, 1, 1.0)
    assert abs((diagonal[0] ** 2 + diagonal[1] ** 2) ** 0.5 - straight) < 1e-6


def test_let_go_it_starts_slow_again():
    motion = sn.PointerMotion()
    travel(motion, 1, 0, 2.0)
    motion.step(0, 0, 0.02)
    assert motion.speed() == sn.POINTER_START_PX_S


# --- the freeze ---------------------------------------------------------------------

def test_screen_mode_freezes_the_arm_and_lets_it_go_after():
    f = sn.ScreenFreeze()
    f.halted_reported(False)
    assert f.screen_on() is True
    assert f.halted_reported(True) is None
    assert f.screen_off() is False


def test_an_arm_frozen_before_stays_frozen_after():
    f = sn.ScreenFreeze()
    f.halted_reported(True)                  # Help, before SCREEN MODE
    assert f.screen_on() is None
    assert f.screen_off() is None


def test_help_pressed_during_it_keeps_the_arm_frozen_after():
    f = sn.ScreenFreeze()
    f.halted_reported(False)
    f.screen_on()
    f.halted_reported(True)
    assert f.freeze_pressed() is None        # frozen already: nothing to send
    assert f.screen_off() is None


def test_while_it_is_on_an_arm_let_go_is_frozen_again():
    """A new arm stack starts unfrozen, and STOP on the screen lets go."""
    f = sn.ScreenFreeze()
    f.screen_on()                            # before teleop has said anything
    assert f.halted_reported(False) is True
    f.halted_reported(True)
    assert f.halted_reported(False) is True
    assert f.screen_off() is False
    assert f.halted_reported(False) is None  # off: not ours any more


def test_the_panel_lost_in_screen_mode_leaves_the_arm_frozen():
    f = sn.ScreenFreeze()
    f.halted_reported(False)
    f.screen_on()
    f.halted_reported(True)
    assert f.panel_lost() is None
    assert f.halted_reported(False) is None   # STOP on screen: let it go


def test_a_second_help_in_screen_mode_lets_the_arm_go_after():
    """Help toggles in SCREEN MODE as it does flying (2026-12-04)."""
    f = sn.ScreenFreeze()
    f.halted_reported(False)
    f.screen_on()
    f.halted_reported(True)
    assert f.freeze_pressed() is None        # Help's freeze on
    assert f.freeze_pressed() is None        # and off: frozen still, now
    assert f.screen_off() is False           # so SCREEN MODE lets go


def test_help_in_screen_mode_lets_go_of_a_freeze_from_before_it():
    f = sn.ScreenFreeze()
    f.halted_reported(True)                  # Help, flying
    assert f.screen_on() is None
    assert f.freeze_pressed() is None        # Help again, in SCREEN MODE
    assert f.screen_off() is False


def test_help_while_teleop_has_not_yet_refrozen_asks_again():
    f = sn.ScreenFreeze()
    f.screen_on()
    assert f.freeze_pressed() is True        # teleop silent: ask, either way
    assert f.freeze_pressed() is True


def test_an_arm_let_go_in_screen_mode_is_screen_modes_to_let_go_after():
    """STOP on screen let go of Help's freeze: frozen again while SCREEN
    MODE is on, and let go as it ends, as the STOP asked."""
    f = sn.ScreenFreeze()
    f.halted_reported(True)                  # Help, flying
    f.screen_on()
    assert f.halted_reported(False) is True
    f.halted_reported(True)
    assert f.screen_off() is False


def test_holds_is_screen_modes_own_freeze_until_teleop_lets_go():
    f = sn.ScreenFreeze()
    f.halted_reported(False)
    assert not f.holds and not f.help_frozen
    f.screen_on()
    f.halted_reported(True)
    assert f.holds and not f.help_frozen
    f.freeze_pressed()
    assert not f.holds and f.help_frozen     # Help's now
    f.freeze_pressed()
    assert f.holds and not f.help_frozen
    f.screen_off()
    assert f.holds and not f.help_frozen     # asked to let go, not yet done
    f.halted_reported(True)
    assert f.holds
    f.halted_reported(False)
    assert not f.holds and not f.help_frozen
    f.halted_reported(True)                  # Help, flying
    assert f.help_frozen


def test_holds_goes_with_the_panel():
    f = sn.ScreenFreeze()
    f.halted_reported(False)
    f.screen_on()
    f.halted_reported(True)
    f.panel_lost()
    assert not f.holds and f.help_frozen     # frozen, and nobody will let go


# --- the game -----------------------------------------------------------------------

@pytest.mark.parametrize('state, controls', [
    (ScreenState(), (0, False)),
    (ScreenState(pointer=(-1.0, 0.0)), (-1, False)),
    (ScreenState(scroll=(1.0, 1.0)), (1, True)),
    (ScreenState(jump=(0.0, 1.0)), (0, True)),
    (ScreenState(click=True), (0, True)),
    (ScreenState(pointer=(-1.0, 0.0), jump=(1.0, 0.0)), (0, False)),
])
def test_any_stick_leans_and_fires_and_so_does_the_click_button(state, controls):
    assert sn.game_controls(state) == controls
