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
from PyQt5.QtCore import QPoint
from PyQt5.QtWidgets import QFrame, QLabel

from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.ui import control_panel as cp
from arm_station.ui import controls as ctl
from arm_station.ui.control_panel import ControlPanel
from arm_station.ui.theme import load_stylesheet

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
    assert buttons == [0] * 24


# --- buttons are edges -----------------------------------------------------

def test_a_button_press_is_sent_once(panel):
    # One joint (joint_edit, button 7): Go home was this test's button until
    # it moved to the ARM VIEW (2026-10-22).
    button = [w for w in panel.widgets
              if getattr(w.control, 'semantic', None) == 'joint_edit'][0]
    button.press()
    _, first = sent(panel)
    _, second = sent(panel)
    assert first[7] == 1
    assert second[7] == 0, 'the press was held down'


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


def test_the_head_mode_row_is_horizontal_downward_free(panel):
    """One three-way switch (user, 2026-10-15), and no second "Stay upright".

    The gravity lock's switch was also labelled Stay upright, only changed
    which way the Move controls went, and nothing lit it. The row's own
    button now does what the name says. Head mode, Horizontal, Downward and
    Free since 2026-11-11 (the operator); Keep the head, Stay upright, Point
    down and Free aim before.
    """
    panel.set_mode('HEAD')
    row = widgets_of(panel, sch.KIND_CHOICE)[0]
    assert row.control.label == 'Head mode'
    assert [b.text() for b in row.buttons.values()] == [
        'Horizontal', 'Downward', 'Free']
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
            'speed_slow', 'speed_normal', 'speed_fast', 'speed_fastest'), mode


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
    panel.set_speed('fastest')
    assert row.chosen == 'speed_fastest'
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
            (ct.SPEED_SLOW, ct.SPEED_NORMAL, ct.SPEED_FAST,
             ct.SPEED_FASTEST)] == [
        ct.BUTTON_SPEED_SLOW, ct.BUTTON_SPEED_NORMAL, ct.BUTTON_SPEED_FAST,
        ct.BUTTON_SPEED_FASTEST]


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


# --- the PIN on the mode list (D-032; the user, 2026-11-24) ----------------

@pytest.fixture
def pin(monkeypatch):
    """What the PIN was asked for, and its answer: yes until a test says no."""
    from arm_station.ui import pin_dialog

    class Pin:
        answer = True

        def __init__(self):
            self.asked = []

        def require(self, parent, what):
            self.asked.append(what)
            return self.answer

    made = Pin()
    monkeypatch.setattr(pin_dialog, 'require', made.require)
    return made


def pick(panel, data):
    """Pick an item as a click does: the list moves first, then says so."""
    index = panel.mode_box.findData(data)
    assert index >= 0, data
    panel.mode_box.setCurrentIndex(index)
    panel._on_mode_picked(index)


@pytest.fixture
def in_head(panel):
    """The panel with the arm in Manual mode, which the list holds."""
    panel.set_mode('HEAD')
    panel.asked = []
    panel.mode_requested.connect(panel.asked.append)
    return panel


def test_picking_another_mode_asks_for_the_pin_first(in_head, pin):
    pick(in_head, 'JOINT_EDIT')
    assert pin.asked == ['switch to Single joint mode']
    assert in_head.asked == ['JOINT_EDIT']


def test_a_refused_pin_asks_the_arm_nothing_and_puts_the_list_back(in_head, pin):
    pin.answer = False
    pick(in_head, 'ASSIST')
    assert pin.asked == ['switch to Assisted mode']
    assert in_head.asked == []
    assert in_head.mode == 'HEAD'
    assert in_head.mode_box.currentData() == 'HEAD'


def test_the_arms_own_mode_asks_no_pin(in_head, pin):
    pin.answer = False
    pick(in_head, 'HEAD')
    assert pin.asked == []
    assert in_head.asked == ['HEAD']


def test_startup_switches_and_back_ask_no_pin(in_head, pin):
    pin.answer = False
    pick(in_head, cp.STARTUP_PAGE)
    assert in_head.showing_startup
    pick(in_head, 'HEAD')
    assert not in_head.showing_startup
    assert pin.asked == [] and in_head.asked == []


def test_from_startup_switches_a_refused_pin_stays_on_the_page(in_head, pin):
    in_head.show_startup(True)
    pin.answer = False
    pick(in_head, 'JOINT_EDIT')
    assert pin.asked == ['switch to Single joint mode']
    assert in_head.showing_startup and in_head.asked == []
    assert in_head.mode_box.currentData() == cp.STARTUP_PAGE


def test_a_refused_pin_before_the_arm_reports_leaves_the_list_blank(contract, scheme, qapp, pin):
    """Not on the line between the modes and Startup switches, which is
    where findData(None) lands."""
    made = ControlPanel(contract, scheme)
    assert made.mode is None
    line = made.mode_box.findData(None)
    assert line >= 0 and made.mode_box.itemData(line) is None, line
    pin.answer = False
    pick(made, 'HEAD')
    assert pin.asked == ['switch to Manual mode']
    assert made.mode_box.currentIndex() == -1


def test_request_mode_asks_no_pin(in_head, pin):
    """The gamepad's, the physical panel's and block code's mode presses,
    and PATH's own, come in here (gamepad_input, station_app)."""
    pin.answer = False
    in_head.request_mode('JOINT_EDIT')
    assert pin.asked == []
    assert in_head.asked == ['JOINT_EDIT']


def arm_items(panel):
    """The list's modes: every item but the line and Startup switches
    under it, which is not a mode (D-072, test_startup_switches.py)."""
    return [i for i in range(panel.mode_box.count())
            if panel.mode_box.itemData(i) not in (None, cp.STARTUP_PAGE)]


def test_every_mode_the_scheme_offers_is_in_the_list(panel, scheme):
    offered = [panel.mode_box.itemData(i) for i in arm_items(panel)]
    assert offered == scheme.offered


def test_fly_the_hand_is_not_in_the_list(panel):
    """Retired for now (D-041): its layout is kept, it is not offered."""
    offered = [panel.mode_box.itemData(i) for i in arm_items(panel)]
    assert offered == ['HEAD', 'ASSIST', 'JOINT_EDIT']


def test_assisted_mode_says_where_it_is_going_and_keeps_it(panel):
    """Going to, beside the sliders (2026-10-30), kept across a relayout."""
    panel.set_readout('assist_target', 'Step 2 of 6: Pad')
    panel.set_mode('ASSIST')
    (going,) = widgets_of(panel, sch.KIND_READOUT)
    assert going.text() == 'Step 2 of 6: Pad'
    panel.set_readout('assist_target', 'Step 3 of 6: Green block')
    assert going.text() == 'Step 3 of 6: Green block'
    panel.set_mode('HEAD')
    panel.set_mode('ASSIST')
    (going,) = widgets_of(panel, sch.KIND_READOUT)
    assert going.text() == 'Step 3 of 6: Green block'


def test_assisted_mode_has_previous_and_next_for_reached_and_fly_by_hand(panel, contract):
    panel.set_mode('ASSIST')
    labels = [w.control.label for w in widgets_of(panel, sch.KIND_BUTTON)]
    assert labels[:2] == ['\u25c0 Previous', 'Next \u25b6']
    assert 'Reached' not in labels and 'Fly by hand' not in labels
    (nxt,) = [w for w in widgets_of(panel, sch.KIND_BUTTON) if w.control.label == 'Next \u25b6']
    nxt.press()
    _, buttons = sent(panel)
    assert buttons[contract.button_index('assist_next')] == 1


def test_assisted_mode_is_in_the_list_by_its_name(panel):
    """The operator, 2026-10-30: assisted mode its own mode in the dropdown.
    Follow a path until 2026-11-11."""
    asked = []
    panel.mode_requested.connect(asked.append)
    i = panel.mode_box.findData('ASSIST')
    assert panel.mode_box.itemText(i) == 'Assisted mode'
    panel._on_mode_picked(i)
    assert asked == ['ASSIST']


def test_the_modes_are_named_as_the_operator_asked(panel):
    """2026-11-11: Manual mode, Assisted mode, Single joint mode, in that order."""
    names = [panel.mode_box.itemText(i) for i in arm_items(panel)]
    assert names == ['Manual mode', 'Assisted mode', 'Single joint mode']


def test_single_joint_mode_has_no_done_button(panel):
    """The operator, 2026-11-11: "get rid of the "done" button in one joint
    control". The mode list leaves it, as it leaves every other mode."""
    panel.set_mode('JOINT_EDIT')
    texts = [getattr(w.control, 'label', None) for w in panel.widgets]
    assert 'Done' not in texts, texts
    assert not [w for w in panel.widgets
                if 'joint_edit' in getattr(w.control, 'semantics', ())]
    i = panel.mode_box.findData('HEAD')
    assert i >= 0 and panel.mode_box.isEnabled()
    asked = []
    panel.mode_requested.connect(asked.append)
    panel._on_mode_picked(i)
    assert asked == ['HEAD']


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
               if w.control.label == 'Local move']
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
    assert buttons == [0] * 24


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


# --- how it is laid out (2026-10-20) ---------------------------------------
#
# The station's Operations window opens 1280 wide (shell.py), so the panel
# is 1260 inside its margins, and views.py asks the splitter for 350 of its
# height.

STATION_WIDTH = 1260
STATION_HEIGHT = 350
MODES = ('CARTESIAN', 'HEAD', 'JOINT_EDIT', 'ASSIST')


@pytest.fixture
def on_screen(panel, qapp):
    """The panel shown at the station's size, as a person sees it.

    In the station's theme: its fonts and padding are what decide whether
    the sticks fit beside the buttons. Set on the panel, not the app, so it
    reaches no other test.
    """
    panel.setStyleSheet(load_stylesheet())
    panel.resize(STATION_WIDTH, STATION_HEIGHT)
    panel.show()
    settle(qapp)
    yield panel
    panel.close()


def settle(qapp):
    """Let a relayout reach the scroll bars before measuring anything.

    One pass of the loop is not enough: after a mode change, the old grid's
    scroll bar appeared and STOP moved down 39 px on the SECOND pass
    (2026-10-20), so a test that measured after one passed on a layout that
    needed scrolling. Two settled it; three for margin.
    """
    for _ in range(3):
        qapp.processEvents()


def show_mode(panel, qapp, mode):
    panel.set_mode(mode)
    settle(qapp)


def stop_of(panel):
    return [w for w in widgets_of(panel, sch.KIND_SWITCH) if w.control.danger][0]


@pytest.mark.parametrize('mode', MODES)
def test_at_the_stations_size_the_buttons_are_beside_the_sticks(on_screen, qapp, mode):
    show_mode(on_screen, qapp, mode)
    assert on_screen.side_by_side, on_screen.sticks_zone.minimumSizeHint().width()


@pytest.mark.parametrize('mode', MODES)
def test_at_the_stations_size_nothing_needs_scrolling_to(on_screen, qapp, mode):
    """The old grid put the speed row under the fold at this height."""
    show_mode(on_screen, qapp, mode)
    assert not on_screen.scroll.verticalScrollBar().isVisible()
    assert not on_screen.scroll.horizontalScrollBar().isVisible()


def test_stop_is_in_the_same_place_in_every_mode(on_screen, qapp):
    """The old grid had STOP first in Point the head and second in One joint,
    after Done. Now the always-on buttons head the button column, and Done
    is gone (2026-11-11)."""
    places = set()
    for mode in MODES:
        show_mode(on_screen, qapp, mode)
        stop = stop_of(on_screen)
        corner = stop.mapTo(on_screen, QPoint(0, 0))
        places.add((corner.x(), corner.y(), stop.width(), stop.height()))
    assert len(places) == 1, places


def test_stop_is_bigger_than_the_buttons_beside_it(on_screen, qapp):
    show_mode(on_screen, qapp, 'HEAD')
    stop = stop_of(on_screen)
    # Invisible walls, under it. Go home sat beside it, half a row each,
    # until it moved to the ARM VIEW (2026-10-22); alone, Invisible walls
    # takes its whole row (_button_rows), so it is as wide as STOP now.
    walls = [w for w in widgets_of(on_screen, sch.KIND_SWITCH)
             if w.control.semantic == 'enclosure'][0]
    assert stop.height() > walls.height()
    assert stop.width() >= walls.width()


def test_a_stick_and_the_slider_after_it_share_a_box(on_screen, qapp):
    show_mode(on_screen, qapp, 'HEAD')
    boxes = on_screen.sticks_zone.findChildren(QFrame, 'controlCluster')
    groups = sorted(
        sorted(label.text() for label in box.findChildren(QLabel, 'controlCaption'))
        for box in boxes)
    # The gripper's OPEN and CLOSE share a box with no caption: their words
    # are on them (D-059). Its slider, captioned Open and close, was here.
    assert groups == [[], ['Forward and back', 'Local move'],
                      ['Global move', 'Swing'], ['Spin', 'Tilt and turn']], groups


def test_a_groups_captions_sit_on_one_line(on_screen, qapp):
    """A stick is shorter than a slider; their words still line up."""
    show_mode(on_screen, qapp, 'HEAD')
    tops = {label.mapTo(on_screen, QPoint(0, 0)).y()
            for label in on_screen.sticks_zone.findChildren(QLabel, 'controlCaption')}
    assert len(tops) == 1, tops


def test_the_lit_choice_is_no_wider_than_the_others(on_screen, qapp):
    """Lit is bold, and bold words once pushed Stay upright past its row."""
    show_mode(on_screen, qapp, 'HEAD')
    on_screen.set_heading_lock('ground-parallel')
    # Every level: Fastest, the longest word, joined the row on 2026-10-28.
    for level in ('slow', 'normal', 'fast', 'fastest'):
        on_screen.set_speed(level)
        settle(qapp)
        for row in widgets_of(on_screen, sch.KIND_CHOICE):
            widths = [button.width() for button in row.buttons.values()]
            assert max(widths) - min(widths) <= 1, (row.control.label, level, widths)
            for button in row.buttons.values():
                assert button.sizeHint().width() <= button.width(), (
                    button.text(), level, button.sizeHint().width(), button.width())


def test_too_narrow_puts_the_buttons_under_the_sticks(on_screen, qapp):
    show_mode(on_screen, qapp, 'HEAD')
    on_screen.resize(900, STATION_HEIGHT)
    settle(qapp)
    assert not on_screen.side_by_side
    assert not on_screen.scroll.horizontalScrollBar().isVisible()
    # And back, once there is room again.
    on_screen.resize(STATION_WIDTH, STATION_HEIGHT)
    settle(qapp)
    assert on_screen.side_by_side


# --- the gripper's OPEN and CLOSE (D-059) ----------------------------------
#
# The user, 2026-11-05: "two buttons rather than a slider ... for all
# grippers": held to open or close the gripper; with the magnet or the lidar,
# whose nodes read the axis as one push, a press is a click.

TOOLS = (None, 'flexible_gripper', 'magnet', 'lidar', 'none')


def holds_of(panel):
    """OPEN then CLOSE: the hold buttons, by the value each holds."""
    return sorted(widgets_of(panel, sch.KIND_HOLD),
                  key=lambda w: -w.control.value)


def gripper_axis(panel, contract):
    axes, _ = sent(panel)
    return axes[contract.axis_index('gripper', panel.mode)]


@pytest.mark.parametrize('mode', MODES)
def test_the_gripper_is_two_buttons_in_every_mode(panel, mode):
    panel.set_mode(mode)
    opened, closed = holds_of(panel)
    assert (opened.control.value, closed.control.value) == (1.0, -1.0)
    assert {opened.control.semantic, closed.control.semantic} == {'gripper'}
    assert not [w for w in widgets_of(panel, sch.KIND_SLIDER)
                if w.control.semantic == 'gripper']


def test_a_held_button_holds_the_axis_and_letting_go_centres_it(
        on_screen, qapp, contract):
    from PyQt5.QtCore import Qt
    from PyQt5.QtTest import QTest
    show_mode(on_screen, qapp, 'HEAD')
    opened, closed = holds_of(on_screen)
    QTest.mousePress(opened, Qt.LeftButton)
    assert gripper_axis(on_screen, contract) == 1.0
    QTest.mouseRelease(opened, Qt.LeftButton)
    assert gripper_axis(on_screen, contract) == 0.0
    QTest.mousePress(closed, Qt.LeftButton)
    assert gripper_axis(on_screen, contract) == -1.0
    QTest.mouseRelease(closed, Qt.LeftButton)
    assert gripper_axis(on_screen, contract) == 0.0


def test_folding_away_lets_go_of_a_held_button(panel, contract):
    """As for the sticks: folded with the axis held, nothing would let go."""
    opened, _ = holds_of(panel)
    opened.pressed.emit()
    assert gripper_axis(panel, contract) == 1.0
    panel.set_collapsed(True)
    assert gripper_axis(panel, contract) == 0.0
    assert not opened.is_held


def test_a_new_mode_lets_go_of_a_held_button(panel, contract):
    opened, _ = holds_of(panel)
    opened.pressed.emit()
    panel.set_mode('HEAD')
    assert gripper_axis(panel, contract) == 0.0


def test_letting_go_of_one_leaves_the_other_held(panel, contract):
    """Two fingers on a touch screen: the last pressed holds the axis."""
    opened, closed = holds_of(panel)
    opened.pressed.emit()
    closed.pressed.emit()
    assert gripper_axis(panel, contract) == -1.0
    opened.released.emit()
    assert gripper_axis(panel, contract) == -1.0
    closed.released.emit()
    assert gripper_axis(panel, contract) == 0.0


def test_the_words_follow_the_tool(panel):
    words = {}
    for tool in TOOLS:
        panel.set_tool(tool)
        words[tool] = [w.text() for w in holds_of(panel)]
    assert words == {None: ['Open', 'Close'],
                     'flexible_gripper': ['Open', 'Close'],
                     'magnet': ['Magnet off', 'Magnet on'],
                     'lidar': ['Pause scan', 'Record scan'],
                     'none': ['Open', 'Close']}
    # And a relayout keeps them.
    panel.set_tool('magnet')
    panel.set_mode('HEAD')
    assert [w.text() for w in holds_of(panel)] == ['Magnet off', 'Magnet on']


def test_close_is_lit_by_its_tools_own_state(panel):
    opened, closed = holds_of(panel)
    panel.set_tool('magnet')
    panel.set_state('magnet_on', True)
    assert closed.lit and not opened.lit
    panel.set_state('lidar_recording', False)
    assert closed.lit
    panel.set_tool('flexible_gripper')
    assert not closed.lit
    # The magnet's state came while the gripper was flown; it lights at once.
    panel.set_tool('magnet')
    assert closed.lit
    panel.set_tool('lidar')
    assert not closed.lit
    panel.set_state('lidar_recording', True)
    assert closed.lit


# The tools gripper_teleop runs with, so the ones whose OPEN and CLOSE it lights.
GRIPPER_TOOLS = ('flexible_gripper', 'adaptive_gripper')


def test_with_a_gripper_open_and_close_are_lit_while_its_jaws_are_moved(panel):
    """From gripper_teleop's word, whatever moved them; never from a press."""
    opened, closed = holds_of(panel)
    for tool in GRIPPER_TOOLS:
        panel.set_tool(tool)
        closed.pressed.emit()
        assert not closed.lit, 'lit by the press'
        closed.released.emit()
        panel.set_gripper('CLOSING')
        assert closed.lit and not opened.lit, tool
        panel.set_gripper('OPENING')
        assert opened.lit and not closed.lit, tool
        panel.set_gripper('IDLE')
        assert not opened.lit and not closed.lit, tool
        panel.set_gripper('CLOSING')
        panel.set_gripper('SQUEEZING')
        assert not opened.lit and not closed.lit, 'an unknown word lit something'
    # The light follows a relayout, as the magnet's does.
    panel.set_gripper('CLOSING')
    panel.set_mode('HEAD')
    assert [w.lit for w in holds_of(panel)] == [False, True]


def test_the_gripper_lights_no_other_tools_buttons(panel):
    panel.set_gripper('CLOSING')
    for tool in TOOLS:
        panel.set_tool(tool)
        lit = [w.lit for w in holds_of(panel)]
        assert lit == ([False, True] if tool in GRIPPER_TOOLS
                       else [False, False]), (tool, lit)


def test_the_gripper_words_are_gripper_teleops_and_the_tools_are_tools(scheme):
    """GRIPPER_LIT against gripper_teleop, and the scheme's tool words against tool.py."""
    from arm_teleop import gripper_teleop as gt
    from arm_station.power import tool
    assert set(cp.GRIPPER_LIT) == {gt.GRIPPER_OPENING, gt.GRIPPER_CLOSING}
    assert set(gt.GRIPPER_STATES) - set(cp.GRIPPER_LIT) == {gt.GRIPPER_IDLE}
    assert set(GRIPPER_TOOLS) <= set(tool.TOOLS)
    lit_by = {}
    for control in scheme.modes['CARTESIAN']:
        if control.kind == sch.KIND_HOLD:
            lit_by[control.value] = {
                t: control.lit_for(t) for t in GRIPPER_TOOLS}
    assert lit_by == {
        1.0: dict.fromkeys(GRIPPER_TOOLS, cp.GRIPPER_LIT[gt.GRIPPER_OPENING]),
        -1.0: dict.fromkeys(GRIPPER_TOOLS, cp.GRIPPER_LIT[gt.GRIPPER_CLOSING]),
    }


def test_a_stack_swap_puts_the_gripper_lights_out(panel):
    """The gripper_teleop that lit them is stopped wherever it was."""
    from arm_station.power import arm_sequence as ap
    panel.set_tool('flexible_gripper')
    _, closed = holds_of(panel)
    panel.set_arm_power(ap.OFF)
    panel.set_gripper('CLOSING')
    panel.set_arm_power(ap.ON_SCREEN)
    assert closed.lit, 'a report that swaps nothing put it out'
    for state in sorted(ap.BUSY):
        panel.set_gripper('CLOSING')
        panel.set_arm_power(state)
        assert not closed.lit, state


def test_every_word_fits_its_button_lit_or_not(on_screen, qapp):
    """Lit is bold; "Record scan" lit measured 118 px of HOLD_WIDTH's 124."""
    from arm_station.ui.control_panel import HOLD_WIDTH
    show_mode(on_screen, qapp, 'HEAD')
    for tool in TOOLS:
        on_screen.set_tool(tool)
        for lit in (False, True):
            on_screen.set_state('magnet_on', lit)
            on_screen.set_state('lidar_recording', lit)
            on_screen.set_state('gripper_opening', lit)
            on_screen.set_state('gripper_closing', lit)
            settle(qapp)
            for widget in holds_of(on_screen):
                assert widget.sizeHint().width() <= HOLD_WIDTH, (
                    tool, lit, widget.text(), widget.sizeHint().width())


def test_held_close_is_filled_while_closing_and_not_after(on_screen, qapp):
    """
    The user's case, held on the screen: the fill is the lit look alone.

    A held button used to be filled the same as a lit one, so CLOSE held
    looked the same whether the jaws were still being closed or had gone
    as far as they would (#0e7490 both, rendered 2026-11-21).
    """
    on_screen.set_tool('flexible_gripper')
    _, closed = holds_of(on_screen)
    closed.setDown(True)
    fills = {}
    for word in ('CLOSING', 'IDLE'):
        on_screen.set_gripper(word)
        settle(qapp)
        assert closed.isDown() and closed.lit == (word == 'CLOSING')
        image = closed.grab().toImage()
        fills[word] = image.pixelColor(10, image.height() // 2).name()
    closed.setDown(False)
    assert fills['CLOSING'] != fills['IDLE'], fills
