"""The on-screen control panel: what it sends, and when it relayouts.

All offscreen. Every widget has a programmatic API that its mouse handlers
also call, which is what makes this possible - and is also how a real
joystick will drive the same controls later.

The two properties worth more than the rest:

- **a released stick centres**, because a child's hand leaving the screen has
  to stop the arm, and
- **the panel follows the ARM's mode, not the dropdown**, because relayouting
  on the click would put HEAD labels over an arm still flying CARTESIAN.
"""

from pathlib import Path

import pytest
import yaml

from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.ui import controls as ctl
from arm_station.ui.control_panel import ControlPanel

TELEOP_CONTRACT = (Path(__file__).resolve().parents[2]
                   / 'arm_teleop' / 'config' / 'joy_contract.yaml')


@pytest.fixture(scope='module')
def contract():
    assert TELEOP_CONTRACT.is_file(), f'{TELEOP_CONTRACT} is missing'
    return JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding='utf-8')))


@pytest.fixture(scope='module')
def scheme(contract):
    return sch.load(sch.DEFAULT_SCHEME, contract=contract)


@pytest.fixture
def panel(contract, scheme, qapp):
    made = ControlPanel(contract, scheme)
    made.set_mode('CARTESIAN')
    return made


def widgets_of(panel, kind):
    return [w for w in panel.widgets if w.control.kind == kind]


def sent(panel):
    """The last payload the panel would publish."""
    payloads = []
    panel.joy_ready.connect(lambda a, b: payloads.append((a, b)))
    panel.tick()
    return payloads[-1]


# --- laying out ------------------------------------------------------------

def test_a_panel_with_no_scheme_says_so(qapp):
    made = ControlPanel(None, None)
    assert not made.ready
    assert made.status_label.isVisible() or made.status_label.text()


def test_nothing_is_drawn_until_the_arm_reports_a_mode(contract, scheme, qapp):
    made = ControlPanel(contract, scheme)
    assert made.mode is None
    assert made.widgets == []


def test_the_mode_the_arm_reports_is_what_gets_drawn(panel):
    assert panel.mode == 'CARTESIAN'
    assert panel.widgets


def test_each_mode_draws_its_own_controls(panel, scheme):
    for mode in ('CARTESIAN', 'HEAD', 'JOINT_EDIT'):
        panel.set_mode(mode)
        assert len(panel.widgets) == len(scheme.controls_for(mode)), mode


def test_stop_is_drawn_in_every_mode(panel):
    for mode in ('CARTESIAN', 'HEAD', 'JOINT_EDIT'):
        panel.set_mode(mode)
        semantics = {s for w in panel.widgets for s in w.semantics}
        assert 'halt' in semantics, mode


# --- axes are levels -------------------------------------------------------

def test_a_stick_sends_on_the_axes_its_scheme_names(panel):
    stick = widgets_of(panel, sch.KIND_JOYSTICK)[0]
    stick.set_value(1.0, -1.0)
    axes, _ = sent(panel)
    # The default scheme's first CARTESIAN stick is [linear_y, linear_x].
    # Right is -1 on linear_y, as the keyboard's `d` is. This asserted +1
    # until 2026-09-30, which pinned the reversed left/right in place.
    assert axes[1] == -1.0
    assert axes[0] == -1.0


def test_a_held_stick_keeps_being_sent(panel):
    """cartesian_teleop drops input it has not heard in a while."""
    widgets_of(panel, sch.KIND_JOYSTICK)[0].set_value(0.0, 1.0)
    first, _ = sent(panel)
    second, _ = sent(panel)
    assert first == second
    assert any(v != 0.0 for v in first)


def test_a_released_stick_centres(panel):
    """The most important line in this file."""
    stick = widgets_of(panel, sch.KIND_JOYSTICK)[0]
    stick.set_value(1.0, 1.0)
    stick.release()
    axes, _ = sent(panel)
    assert axes == [0.0] * 10


def test_a_small_wobble_is_ignored(panel):
    stick = widgets_of(panel, sch.KIND_JOYSTICK)[0]
    stick.set_value(0.01, -0.02)
    assert stick.value == (0.0, 0.0)


def test_a_slider_sends_on_its_own_axis(panel):
    slider = [w for w in widgets_of(panel, sch.KIND_SLIDER)
              if w.control.semantic == 'linear_z'][0]
    slider.set_value(1.0)
    axes, _ = sent(panel)
    assert axes[2] == 1.0


def test_switching_mode_releases_every_stick(panel):
    """A finger still down while the arm changes mode must not hold an axis."""
    widgets_of(panel, sch.KIND_JOYSTICK)[0].set_value(1.0, 1.0)
    panel.set_mode('HEAD')
    axes, _ = sent(panel)
    assert axes == [0.0] * 10


def test_release_all_centres_everything(panel):
    for stick in widgets_of(panel, sch.KIND_JOYSTICK):
        stick.set_value(1.0, 1.0)
    panel.release_all()
    axes, _ = sent(panel)
    assert axes == [0.0] * 10


def test_the_panel_keeps_sending_when_nothing_is_held(panel):
    """Going quiet would read as CONTROLS UNPLUGGED in the log strip."""
    axes, buttons = sent(panel)
    assert axes == [0.0] * 10
    assert buttons == [0] * 19


# --- buttons are edges -----------------------------------------------------

def test_a_button_press_is_sent_once(panel):
    button = [w for w in panel.widgets
              if getattr(w.control, 'semantic', None) == 'go_home'][0]
    button.press()
    _, first = sent(panel)
    _, second = sent(panel)
    assert first[10] == 1
    assert second[10] == 0, 'the press was held down'


def test_a_switch_press_sends_an_edge(panel):
    stop = [w for w in panel.widgets
            if getattr(w.control, 'semantic', None) == 'halt'][0]
    stop.press()
    _, buttons = sent(panel)
    assert buttons[6] == 1


# --- a switch is lit by the arm, never by the click -----------------------

def test_a_switch_does_not_light_itself(panel):
    """Contracts section 4: the GUI waits to see a set take effect."""
    stop = [w for w in panel.widgets
            if getattr(w.control, 'semantic', None) == 'halt'][0]
    assert stop.lit is False
    stop.press()
    assert stop.lit is False, 'the switch lit itself without the arm agreeing'


def test_the_arm_lights_the_switch(panel):
    stop = [w for w in panel.widgets
            if getattr(w.control, 'semantic', None) == 'halt'][0]
    panel.set_state('halted', True)
    assert stop.lit is True
    panel.set_state('halted', False)
    assert stop.lit is False


def test_the_walls_switch_is_lit_by_its_own_topic(panel):
    walls = [w for w in panel.widgets
             if getattr(w.control, 'semantic', None) == 'enclosure'][0]
    panel.set_state('enclosure', True)
    assert walls.lit is True


def test_a_choice_row_lights_what_the_arm_reports(panel):
    panel.set_mode('HEAD')
    rows = widgets_of(panel, sch.KIND_CHOICE)
    assert rows, 'the default HEAD panel has no heading-lock row'
    panel.set_choice('heading_lock_down')
    assert rows[0].chosen == 'heading_lock_down'
    panel.set_choice('heading_lock_free')
    assert rows[0].chosen == 'heading_lock_free'


def test_a_choice_row_sends_the_one_that_was_pressed(panel):
    panel.set_mode('HEAD')
    row = widgets_of(panel, sch.KIND_CHOICE)[0]
    row.press('heading_lock_down')
    _, buttons = sent(panel)
    assert buttons[1] == 1


def test_the_lock_buttons_are_where_the_arm_applies_them(scheme):
    """cartesian_teleop applies a heading lock in HEAD only. In CARTESIAN the
    row did nothing a child could see, and HEAD had no way to point down."""
    def locks(mode):
        return {s for c in scheme.controls_for(mode) for s in c.semantics
                if s.startswith('heading_lock_')}
    assert locks('HEAD') == {'heading_lock_horizontal', 'heading_lock_down',
                             'heading_lock_free'}
    assert not locks('CARTESIAN')


def test_the_head_row_is_stay_upright_point_down_free_aim(panel):
    """One three-way switch (user, 2026-10-15), and no second "Stay upright".

    The gravity lock's switch was also labelled Stay upright, only changed
    which way the Move controls went, and nothing lit it. The row's own
    button now does what the name says.
    """
    panel.set_mode('HEAD')
    row = widgets_of(panel, sch.KIND_CHOICE)[0]
    assert [b.text() for b in row.buttons.values()] == [
        'Stay upright', 'Point down', 'Free aim']
    assert not [w for w in panel.widgets
                if 'gravity_lock' in getattr(w.control, 'semantics', ())]


def test_the_arms_heading_lock_lights_its_button(panel):
    panel.set_mode('HEAD')
    row = widgets_of(panel, sch.KIND_CHOICE)[0]
    panel.set_heading_lock('ground-facing')
    assert row.chosen == 'heading_lock_down'
    panel.set_heading_lock('ground-parallel')
    assert row.chosen == 'heading_lock_horizontal'
    panel.set_heading_lock('none')
    assert row.chosen == 'heading_lock_free'
    panel.set_heading_lock('sideways')
    assert row.chosen is None


def test_pressing_a_lock_does_not_light_it(panel):
    panel.set_mode('HEAD')
    row = widgets_of(panel, sch.KIND_CHOICE)[0]
    row.press('heading_lock_down')
    assert row.chosen is None


def test_a_relayout_keeps_the_lit_lock(panel):
    panel.set_mode('HEAD')
    panel.set_heading_lock('ground-facing')
    panel.set_mode('CARTESIAN')
    panel.set_mode('HEAD')
    assert widgets_of(panel, sch.KIND_CHOICE)[0].chosen == 'heading_lock_down'


def test_the_lock_words_are_the_arms_and_the_contracts(contract):
    """Both sides of HEADING_LOCK_SEMANTICS, held against their sources."""
    from arm_teleop import cartesian_teleop as ct
    from arm_station.ui.control_panel import HEADING_LOCK_SEMANTICS
    assert set(HEADING_LOCK_SEMANTICS) == {
        ct.HEADING_LOCK_NONE, ct.HEADING_LOCK_HORIZONTAL, ct.HEADING_LOCK_DOWN}
    for semantic in HEADING_LOCK_SEMANTICS.values():
        assert contract.button_index(semantic) is not None, semantic
    assert (contract.button_index(HEADING_LOCK_SEMANTICS[ct.HEADING_LOCK_DOWN])
            == ct.BUTTON_LOCK_DOWN)


# --- the speed row ---------------------------------------------------------

def speed_row(panel):
    rows = [r for r in widgets_of(panel, sch.KIND_CHOICE)
            if 'speed_normal' in r.semantics]
    assert len(rows) == 1, 'expected exactly one speed row on screen'
    return rows[0]


def test_the_speed_row_is_on_every_screen(panel):
    """Speed applies in every mode, so the row must not vanish with one."""
    for mode in ('CARTESIAN', 'HEAD', 'JOINT_EDIT'):
        panel.set_mode(mode)
        assert speed_row(panel).semantics == (
            'speed_slow', 'speed_normal', 'speed_fast'), mode


def test_stop_is_still_first_of_the_always_on_controls(scheme):
    """The speed row was appended after it, so STOP keeps its corner."""
    assert scheme.always[0].semantic == 'halt'
    assert scheme.always[-1].kind == sch.KIND_CHOICE


def test_the_arms_speed_lights_its_button(panel):
    row = speed_row(panel)
    panel.set_speed('normal')
    assert row.chosen == 'speed_normal'
    panel.set_speed('fast')
    assert row.chosen == 'speed_fast'
    panel.set_speed('slow')
    assert row.chosen == 'speed_slow'
    panel.set_speed('ludicrous')
    assert row.chosen is None


def test_pressing_a_speed_sends_its_button_and_does_not_light_it(panel, contract):
    row = speed_row(panel)
    row.press('speed_fast')
    _, buttons = sent(panel)
    assert buttons[contract.button_index('speed_fast')] == 1
    assert sum(buttons) == 1
    assert row.chosen is None, 'lit by the click, not by the arm'


def test_speed_and_heading_lock_do_not_unlight_each_other(panel):
    """Two choice rows on one screen; each answers only to its own topic."""
    panel.set_mode('HEAD')
    lock = widgets_of(panel, sch.KIND_CHOICE)[0]
    panel.set_heading_lock('ground-facing')
    panel.set_speed('slow')
    assert lock.chosen == 'heading_lock_down'
    assert speed_row(panel).chosen == 'speed_slow'
    panel.set_heading_lock('none')
    assert speed_row(panel).chosen == 'speed_slow'


def test_a_relayout_keeps_the_lit_speed(panel):
    panel.set_speed('fast')
    panel.set_mode('HEAD')
    assert speed_row(panel).chosen == 'speed_fast'


def test_a_lock_reported_off_screen_is_lit_when_its_row_appears(panel):
    """The heading lock arrives in CARTESIAN, where its row is not drawn."""
    panel.set_heading_lock('ground-parallel')
    panel.set_mode('HEAD')
    assert widgets_of(panel, sch.KIND_CHOICE)[0].chosen == \
        'heading_lock_horizontal'


def test_the_speed_words_are_the_arms_and_the_contracts(contract):
    """Both sides of SPEED_SEMANTICS, held against their sources."""
    from arm_teleop import cartesian_teleop as ct
    from arm_station.ui.control_panel import SPEED_SEMANTICS
    assert set(SPEED_SEMANTICS) == set(ct.SPEED_SHARES)
    assert [contract.button_index(SPEED_SEMANTICS[level]) for level in
            (ct.SPEED_SLOW, ct.SPEED_NORMAL, ct.SPEED_FAST)] == [
        ct.BUTTON_SPEED_SLOW, ct.BUTTON_SPEED_NORMAL, ct.BUTTON_SPEED_FAST]


# --- the mode dropdown -----------------------------------------------------

def test_picking_a_mode_asks_the_arm_rather_than_relayouting(panel):
    asked = []
    panel.mode_requested.connect(asked.append)
    index = panel.mode_box.findData('HEAD')
    panel.mode_box.setCurrentIndex(index)
    panel._on_mode_picked(index)

    assert asked == ['HEAD']
    assert panel.mode == 'CARTESIAN', 'the panel relayouted before the arm agreed'


def test_the_dropdown_snaps_back_until_the_arm_agrees(panel):
    panel.set_mode('HEAD')
    index = panel.mode_box.findData('JOINT_EDIT')
    panel._on_mode_picked(index)
    assert panel.mode_box.currentData() == 'HEAD'

    panel.set_mode('JOINT_EDIT')
    assert panel.mode_box.currentData() == 'JOINT_EDIT'


def test_asking_for_a_mode_releases_the_sticks(panel):
    widgets_of(panel, sch.KIND_JOYSTICK)[0].set_value(1.0, 1.0)
    panel._on_mode_picked(panel.mode_box.findData('HEAD'))
    axes, _ = sent(panel)
    assert axes == [0.0] * 10


def test_every_mode_the_scheme_offers_is_in_the_list(panel, scheme):
    offered = [panel.mode_box.itemData(i) for i in range(panel.mode_box.count())]
    assert offered == scheme.offered


def test_fly_the_hand_is_not_in_the_list(panel):
    """Retired for now (D-041): its layout is kept, it is not offered."""
    offered = [panel.mode_box.itemData(i) for i in range(panel.mode_box.count())]
    assert offered == ['HEAD', 'JOINT_EDIT']


def test_point_the_head_has_no_fly_mode_button(panel):
    panel.set_mode('HEAD')
    drawn = [w.control for w in panel.widgets]
    assert drawn, 'HEAD drew nothing'
    assert 'Fly mode' not in [c.label for c in drawn]
    assert all('head_mode' not in c.semantics for c in drawn)


def test_an_arm_reported_in_fly_the_hand_still_gets_its_controls(panel):
    """An older stack may start there. Its sticks must say what they do."""
    panel.set_mode('HEAD')
    panel.set_mode('CARTESIAN')
    assert panel.mode == 'CARTESIAN'
    assert widgets_of(panel, sch.KIND_JOYSTICK), 'CARTESIAN drew nothing'


# --- the widgets on their own ---------------------------------------------

def test_a_joystick_reads_up_as_positive(contract, scheme, qapp):
    """Screen y grows downward; up on the pad must not drive the arm down."""
    control = [c for c in scheme.controls_for('CARTESIAN')
               if c.kind == sch.KIND_JOYSTICK][0]
    stick = ctl.VirtualJoystick(control)
    from PyQt5.QtCore import QPoint
    stick.mousePressEvent(type('E', (), {'pos': lambda self: QPoint(
        stick.width() // 2, 4)})())
    assert stick.value[1] > 0


def _push(panel, stick, x, y):
    stick.set_value(x, y)
    axes, _ = sent(panel)
    stick.release()
    return axes


@pytest.mark.parametrize('mode', ['CARTESIAN', 'HEAD'])
def test_every_stick_sends_left_and_up_as_positive(panel, contract, mode):
    """/joy's convention: a stick pushed LEFT or UP reads +1.

    Every stick sent right as +1 until 2026-09-30, so left and right drove
    the arm backwards on Move and Aim (and, unreported, on the other two
    sticks). Up was always right, which is what made it look like a problem
    with two controls rather than with the panel.
    """
    panel.set_mode(mode)
    sticks = widgets_of(panel, sch.KIND_JOYSTICK)
    assert sticks
    for stick in sticks:
        across, along = (contract.axis_index(s, mode) for s in stick.semantics)
        right = _push(panel, stick, 1.0, 0.0)
        assert right[across] < 0, f'{stick.control.label}: right sent +'
        up = _push(panel, stick, 0.0, 1.0)
        assert up[along] > 0, f'{stick.control.label}: up sent -'


def test_in_head_mode_the_move_stick_does_up_and_down(panel, contract):
    """HEAD swaps CARTESIAN's layout: stick up/down is height, the slider is
    forward/back. Left/right stays on the stick (user request, 2026-09-30)."""
    panel.set_mode('HEAD')
    (move,) = [w for w in widgets_of(panel, sch.KIND_JOYSTICK)
               if w.control.label == 'Move']
    up = _push(panel, move, 0.0, 1.0)
    assert up[contract.axis_index('linear_z', 'HEAD')] > 0
    assert up[contract.axis_index('linear_x', 'HEAD')] == 0
    right = _push(panel, move, 1.0, 0.0)
    assert right[contract.axis_index('linear_y', 'HEAD')] < 0

    (slider,) = [w for w in widgets_of(panel, sch.KIND_SLIDER)
                 if w.control.semantic == 'linear_x']
    slider.set_value(1.0)
    axes, _ = sent(panel)
    slider.release()
    assert axes[contract.axis_index('linear_x', 'HEAD')] > 0
    assert axes[contract.axis_index('linear_z', 'HEAD')] == 0
    assert not [w for w in widgets_of(panel, sch.KIND_SLIDER)
                if w.control.semantic == 'linear_z']


def test_the_convention_is_the_keyboards():
    """The keyboard is the other /joy source; the panel must agree with it."""
    from arm_teleop.keyboard_teleop import AXIS_KEYS
    for key in ('a', 'left', 'j', 'w', 'up'):
        assert AXIS_KEYS[key][1] > 0, key
    for key in ('d', 'right', 'l', 's', 'down'):
        assert AXIS_KEYS[key][1] < 0, key


# --- folding the panel away ------------------------------------------------

def test_a_panel_starts_open(panel):
    assert panel.collapsed is False


def test_collapsing_hides_the_controls(panel):
    panel.set_collapsed(True)
    assert panel.collapsed is True
    assert panel.scroll.isHidden()


def test_expanding_brings_them_back(panel):
    panel.set_collapsed(True)
    panel.set_collapsed(False)
    assert panel.collapsed is False
    assert not panel.scroll.isHidden()


def test_the_button_toggles(panel):
    before = panel.collapse_button.text()
    panel.collapse_button.click()
    assert panel.collapsed is True
    assert panel.collapse_button.text() != before
    panel.collapse_button.click()
    assert panel.collapsed is False


def test_collapsing_releases_the_sticks(panel):
    """THE one that matters: folding away with an axis held would leave the
    arm moving with nothing on screen to let go of."""
    stick = widgets_of(panel, sch.KIND_JOYSTICK)[0]
    stick.set_value(1.0, 1.0)
    panel.set_collapsed(True)
    axes, _ = sent(panel)
    assert axes == [0.0] * 10


def test_a_collapsed_panel_still_sends(panel):
    """Going quiet would read as CONTROLS UNPLUGGED in the log strip."""
    panel.set_collapsed(True)
    axes, buttons = sent(panel)
    assert axes == [0.0] * 10
    assert buttons == [0] * 19


def test_collapsing_is_announced(panel):
    seen = []
    panel.collapsed_changed.connect(seen.append)
    panel.set_collapsed(True)
    panel.set_collapsed(False)
    assert seen == [True, False]


def test_collapsing_twice_changes_nothing(panel):
    seen = []
    panel.collapsed_changed.connect(seen.append)
    panel.set_collapsed(True)
    panel.set_collapsed(True)
    assert seen == [True]


def test_the_controls_survive_being_folded_away(panel):
    """The widgets are hidden, not rebuilt - a mode change rebuilds them."""
    before = len(panel.widgets)
    panel.set_collapsed(True)
    panel.set_collapsed(False)
    assert len(panel.widgets) == before
