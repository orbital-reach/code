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
    assert axes[1] == 1.0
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
    assert buttons == [0] * 15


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
    rows = widgets_of(panel, sch.KIND_CHOICE)
    assert rows, 'the default CARTESIAN panel has no heading-lock row'
    panel.set_choice('heading_lock_down')
    assert rows[0].chosen == 'heading_lock_down'
    panel.set_choice('heading_lock_free')
    assert rows[0].chosen == 'heading_lock_free'


def test_a_choice_row_sends_the_one_that_was_pressed(panel):
    row = widgets_of(panel, sch.KIND_CHOICE)[0]
    row.press('heading_lock_down')
    _, buttons = sent(panel)
    assert buttons[1] == 1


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
    index = panel.mode_box.findData('HEAD')
    panel._on_mode_picked(index)
    assert panel.mode_box.currentData() == 'CARTESIAN'

    panel.set_mode('HEAD')
    assert panel.mode_box.currentData() == 'HEAD'


def test_asking_for_a_mode_releases_the_sticks(panel):
    widgets_of(panel, sch.KIND_JOYSTICK)[0].set_value(1.0, 1.0)
    panel._on_mode_picked(panel.mode_box.findData('HEAD'))
    axes, _ = sent(panel)
    assert axes == [0.0] * 10


def test_every_mode_in_the_scheme_is_offered(panel, scheme):
    offered = {panel.mode_box.itemData(i) for i in range(panel.mode_box.count())}
    assert offered == set(scheme.modes)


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
    assert buttons == [0] * 15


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
