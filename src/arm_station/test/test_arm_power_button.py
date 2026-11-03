"""TURN ARM ON / TURN ARM OFF: the button, its line, its presses, and the log.

All offscreen. The button follows arm_power's report and never the click,
like RESTART CAMERAS. The part worth more than the rest is WHEN the panel
presses HOME on its own: only on a transition it saw happen, never on a
first report, which is history replayed from a latched topic. It pressed
PARK on PARKING too, until D-045 took parking out of SWITCH TO SIMULATION.
"""
from pathlib import Path

import pytest
import yaml

from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.health import codes
from arm_station.health.log_model import LogModel
from arm_station.power import arm_sequence as arm
from arm_station.ui.control_panel import (ARM_AT_REST_TEXT, ARM_OFF_CONFIRM,
                                          ARM_OFF_REST_FIRST,
                                          ARM_OFF_REST_FIRST_SCREEN, ARM_OFF_TEXT,
                                          ARM_ON_TEXT, ARM_POWER_STATUS,
                                          ARM_WAIT_TEXT, ControlPanel)
from arm_station.ui.views import (HOME_GO_TEXT, HOME_SET_TEXT, OpsView, POSES_REAL_ONLY,
                                  POSES_REAL_ONLY_TEXT, POSES_REAL_ONLY_WAIT,
                                  POSES_TEXT, REST_GO_TEXT, REST_SET_TEXT,
                                  SCREEN_BACK_TEXT, SCREEN_BACK_TOOLTIP,
                                  SCREEN_TO_CONFIRM, SCREEN_TO_TEXT, SCREEN_WAIT)
from PyQt5.QtWidgets import QPushButton

TELEOP_CONTRACT = (Path(__file__).resolve().parents[2]
                   / 'arm_teleop' / 'config' / 'joy_contract.yaml')


@pytest.fixture(scope='module')
def contract():
    return JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding='utf-8')))


@pytest.fixture
def panel(contract, qapp):
    made = ControlPanel(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    made.set_mode('CARTESIAN')
    return made


def pressed(panel, contract):
    """The semantics the panel's next /joy payload presses."""
    payloads = []
    panel.joy_ready.connect(lambda axes, buttons: payloads.append(buttons))
    panel.tick()
    buttons = payloads[-1]
    return {s for s in contract.button_semantics()
            if buttons[contract.button_index(s)]}


# --- the button ----------------------------------------------------------------

def test_with_no_arm_power_node_there_is_no_button(panel):
    """A station without the real arm shows nothing it cannot do."""
    assert panel.arm_power is None
    assert not panel.power_button.isVisibleTo(panel)
    assert not panel.request_arm_power()


def test_an_off_arm_offers_to_turn_it_on(panel):
    panel.set_arm_power(arm.OFF)
    assert panel.power_button.isVisibleTo(panel)
    assert panel.power_button.text() == ARM_ON_TEXT
    assert panel.power_button.isEnabled()
    assert panel.power_label.text() == ARM_POWER_STATUS[arm.OFF]


@pytest.mark.parametrize('state', sorted(arm.POWERED))
def test_an_on_arm_offers_to_turn_it_off(panel, state):
    panel.set_arm_power(state)
    assert panel.power_button.text() == ARM_OFF_TEXT
    assert panel.power_button.isEnabled()


@pytest.mark.parametrize('state', sorted(arm.BUSY | {arm.UNKNOWN}))
def test_while_busy_it_cannot_be_pressed(panel, state):
    panel.set_arm_power(state)
    assert panel.power_button.text() == ARM_WAIT_TEXT
    assert not panel.power_button.isEnabled()
    assert not panel.request_arm_power()


@pytest.mark.parametrize('state', sorted(arm.FAILED))
def test_a_failure_says_so_and_offers_the_same_again(panel, monkeypatch, state):
    panel.set_arm_power(arm.ON)
    monkeypatch.setattr(panel, '_confirm_arm_power', lambda on: True)
    assert panel.request_arm_power()                 # asked for OFF
    panel.set_arm_power(state)
    assert panel.power_label.text()
    assert panel.power_button.isEnabled()
    assert panel.power_button.text() == ARM_OFF_TEXT


def test_every_state_has_words(panel):
    for state in arm.STATES:
        assert state in ARM_POWER_STATUS


def test_the_click_asks_first_and_sends_the_way_the_button_says(panel, monkeypatch):
    """A child tapping it by accident must not switch the arm."""
    asked = []
    panel.arm_power_requested.connect(asked.append)
    panel.set_arm_power(arm.OFF)
    monkeypatch.setattr(panel, '_confirm_arm_power', lambda on: False)
    panel.power_button.click()
    assert asked == []
    monkeypatch.setattr(panel, '_confirm_arm_power', lambda on: True)
    panel.power_button.click()
    assert asked == [True]
    panel.set_arm_power(arm.ON)
    panel.power_button.click()
    assert asked == [True, False]


def test_the_button_changes_only_on_the_report(panel, monkeypatch):
    panel.set_arm_power(arm.OFF)
    monkeypatch.setattr(panel, '_confirm_arm_power', lambda on: True)
    panel.request_arm_power()
    assert panel.power_button.text() == ARM_ON_TEXT


# --- TURN ARM OFF warns: it does not park the arm (D-043) ----------------------

@pytest.mark.parametrize('state', sorted(arm.POWERED))
def test_turning_off_warns_that_the_arm_may_fall(panel, state):
    panel.set_arm_power(state)
    text = panel.arm_power_confirm_text(False)
    assert ARM_OFF_CONFIRM in text
    assert 'may fall' in text and REST_GO_TEXT in text


def test_from_the_screen_arm_it_says_to_switch_back_first(panel):
    """GO TO REST POSE is shown only while the real arm is connected."""
    panel.set_arm_power(arm.ON_SCREEN)
    assert ARM_OFF_REST_FIRST_SCREEN in panel.arm_power_confirm_text(False)
    panel.set_arm_power(arm.ON)
    text = panel.arm_power_confirm_text(False)
    assert ARM_OFF_REST_FIRST in text and ARM_OFF_REST_FIRST_SCREEN not in text


def test_the_way_to_rest_it_names_the_buttons_as_they_read():
    assert REST_GO_TEXT in ARM_OFF_REST_FIRST and POSES_TEXT in ARM_OFF_REST_FIRST
    assert SCREEN_BACK_TEXT in ARM_OFF_REST_FIRST_SCREEN
    assert REST_GO_TEXT in ARM_OFF_REST_FIRST_SCREEN
    assert POSES_TEXT in ARM_OFF_REST_FIRST_SCREEN


def test_off_asks_in_a_warning_box_and_on_in_a_question(panel, monkeypatch):
    from PyQt5.QtWidgets import QMessageBox
    boxes = []
    monkeypatch.setattr(QMessageBox, 'warning',
                        lambda *args: boxes.append('warning') or QMessageBox.No)
    monkeypatch.setattr(QMessageBox, 'question',
                        lambda *args: boxes.append('question') or QMessageBox.No)
    assert not panel._confirm_arm_power(False)
    assert not panel._confirm_arm_power(True)
    assert boxes == ['warning', 'question']


def test_while_it_switches_off_the_line_says_keep_clear(panel):
    panel.set_arm_power(arm.ON)
    panel.set_arm_power(arm.STOPPING)
    assert 'limp' in panel.power_label.text()


# --- what it presses on its own ------------------------------------------------

def test_turn_arm_on_ends_by_pressing_home(panel, contract, monkeypatch):
    """Its confirmation said the arm would move to its home position."""
    panel.set_arm_power(arm.OFF)
    monkeypatch.setattr(panel, '_confirm_arm_power', lambda on: True)
    assert panel.request_arm_power()
    for state in (arm.CHECKING, arm.STARTING, arm.CONNECTING, arm.ON_PARKED):
        panel.set_arm_power(state)
    assert pressed(panel, contract) == {'go_home'}
    assert panel.power_label.text() == ARM_POWER_STATUS[arm.ON_PARKED]


def test_an_arm_the_icon_switched_on_stays_at_rest(panel, contract):
    """Nobody asked, so nothing moves (D-026): the panel says to press Go home."""
    panel.set_arm_power(arm.OFF)
    for state in (arm.STARTING, arm.CONNECTING, arm.ON_PARKED):
        panel.set_arm_power(state)
    assert pressed(panel, contract) == set()
    assert panel.power_label.text() == ARM_AT_REST_TEXT
    # The monitor's ON a few seconds later does not hide it...
    panel.set_arm_power(arm.ON)
    assert panel.power_label.text() == ARM_AT_REST_TEXT
    # ...the arm moving home does, whichever input asked for it.
    panel.set_mode('HOME')
    assert panel.power_label.text() == ARM_POWER_STATUS[arm.ON]


def test_the_at_rest_line_goes_when_the_arm_goes_off(panel):
    for state in (arm.STARTING, arm.CONNECTING, arm.ON_PARKED, arm.CHECKING,
                  arm.STOPPING):
        panel.set_arm_power(state)
    assert panel.power_label.text() == ARM_POWER_STATUS[arm.STOPPING]
    panel.set_arm_power(arm.OFF)
    panel.set_arm_power(arm.ON)
    assert panel.power_label.text() != ARM_AT_REST_TEXT


def test_asking_to_turn_it_off_then_seeing_it_come_on_presses_nothing(
        panel, contract, monkeypatch):
    """Only an ON the operator confirmed sends the arm home."""
    panel.set_arm_power(arm.ON)
    monkeypatch.setattr(panel, '_confirm_arm_power', lambda on: True)
    panel.request_arm_power()                          # asked for OFF
    for state in (arm.CHECKING, arm.FAILED_SILENT, arm.STARTING,
                  arm.CONNECTING, arm.ON_PARKED):
        panel.set_arm_power(state)
    assert pressed(panel, contract) == set()


def test_an_arm_not_found_parked_is_not_sent_home(panel, contract):
    panel.set_arm_power(arm.CONNECTING)
    panel.set_arm_power(arm.ON)
    assert pressed(panel, contract) == set()


def test_a_first_report_of_on_parked_presses_nothing(panel, contract):
    panel.set_arm_power(arm.ON_PARKED)
    assert pressed(panel, contract) == set()


def test_on_parked_from_the_monitor_presses_nothing(panel, contract):
    """Only CONNECTING -> ON_PARKED is a power-on; anything else is not."""
    panel.set_arm_power(arm.ON)
    panel.set_arm_power(arm.ON_PARKED)
    assert pressed(panel, contract) == set()


# --- the log --------------------------------------------------------------------

def test_the_log_says_each_change_once():
    model = LogModel()
    lines = [model.note_arm_power(s) for s in
             (arm.OFF, arm.CHECKING, arm.STARTING, arm.CONNECTING, arm.ON_PARKED,
              arm.ON, arm.CHECKING, arm.STOPPING, arm.OFF)]
    said = [entry.code for entry in lines if entry is not None]
    assert said == [codes.ARM_POWER_OFF, codes.ARM_POWER_STARTING,
                    codes.ARM_POWER_ON, codes.ARM_POWER_STOPPING,
                    codes.ARM_POWER_OFF]


@pytest.mark.parametrize('state', sorted(arm.FAILED))
def test_every_failure_is_logged_as_an_error(state):
    entry = LogModel().note_arm_power(state)
    # The screen arm failing is not the arm's power failing (D-028).
    wanted = (codes.ARM_SCREEN_FAILED if state == arm.FAILED_SCREEN
              else codes.ARM_POWER_FAILED)
    assert entry is not None and entry.code == wanted
    assert entry.level == codes.ERROR


# --- the arm on the screen while the real one is on (D-028) -----------------------
# SWITCH TO SIMULATION / SWITCH TO REAL ARM is in the ARM VIEW (2026-10-20), and
# asks through the control panel, which has to know the request was the button's.

@pytest.fixture
def ops(contract, qapp):
    made = OpsView(contract=contract,
                   scheme=sch.load(sch.DEFAULT_SCHEME, contract=contract))
    made.control_panel.set_mode('CARTESIAN')
    return made


def screen_asks(panel):
    asked = []
    panel.screen_requested.connect(asked.append)
    return asked


def test_with_no_arm_power_node_there_is_no_screen_button(ops):
    """A station without the real arm shows nothing it cannot do."""
    assert ops.screen_button.isHidden()
    assert ops.arm_panel.notice_label.isHidden()
    assert not ops.request_screen()


@pytest.mark.parametrize('state', sorted(arm.STATES - arm.POWERED))
def test_while_the_real_arm_is_not_on_the_screen_button_is_greyed_with_why(ops, state):
    """Shown, not hidden, since 2026-11-02. The operator: "there should still
    be the button to switch to real arm, but it should have some sort of
    inidcation that it cant be chosen because the real arm is not up yet"."""
    ops.set_arm_power(state)
    why = SCREEN_WAIT.get(state, ARM_POWER_STATUS[state])
    assert why
    assert not ops.screen_button.isHidden()
    assert not ops.screen_button.isEnabled()
    assert ops.screen_button.toolTip() == why
    assert ops.arm_panel.notice_label.text() == why
    assert not ops.arm_panel.notice_label.isHidden()
    assert ops.arm_panel.isAncestorOf(ops.arm_panel.notice_label)
    assert not ops.request_screen()


def test_as_the_station_opens_it_offers_the_real_arm_greyed_until_it_is_up(ops):
    """What the 2026-11-02 report was about: the station opens on the screen
    arm while the real one is checked and switched on (D-039)."""
    for state in (arm.UNKNOWN, arm.STARTING):
        ops.set_arm_power(state)
        assert ops.screen_button.text() == SCREEN_BACK_TEXT, state
        assert not ops.screen_button.isEnabled(), state
    assert 'two minutes' in ops.arm_panel.notice_label.text()
    ops.set_arm_power(arm.ON_SCREEN)
    assert ops.screen_button.isEnabled()
    assert ops.screen_button.toolTip() == SCREEN_BACK_TOOLTIP
    assert ops.arm_panel.notice_label.isHidden()


def test_while_busy_it_keeps_offering_the_arm_it_offered(ops):
    ops.set_arm_power(arm.ON)
    ops.set_arm_power(arm.CHANGING_TOOL)
    assert ops.screen_button.text() == SCREEN_TO_TEXT
    ops.set_arm_power(arm.ON_SCREEN)
    ops.set_arm_power(arm.CONNECTING)
    assert ops.screen_button.text() == SCREEN_BACK_TEXT


@pytest.mark.parametrize('state', [arm.ON, arm.ON_PARKED])
def test_a_connected_arm_offers_the_screen(ops, state):
    ops.set_arm_power(state)
    assert not ops.screen_button.isHidden()
    assert ops.screen_button.isEnabled()
    assert ops.screen_button.text() == SCREEN_TO_TEXT
    assert ops.arm_panel.notice_label.isHidden()


def test_on_the_screen_it_offers_the_real_arm_and_still_turning_it_off(ops):
    ops.set_arm_power(arm.ON_SCREEN)
    panel = ops.control_panel
    assert ops.screen_button.text() == SCREEN_BACK_TEXT
    assert panel.power_button.text() == ARM_OFF_TEXT
    assert panel.power_label.text() == ARM_POWER_STATUS[arm.ON_SCREEN]


def test_go_home_is_in_arm_poses_not_in_the_controls(ops):
    """Out of the CONTROLS since 2026-10-22, and in ARM POSES beside GO TO
    REST POSE since 2026-10-29 (the operator: "it does not make sense for it
    to get its own button when the rest pose doesnt either")."""
    assert ops.home_go_action in ops.poses_menu.actions()
    assert ops.home_go_action.text() == HOME_GO_TEXT
    assert not [b for b in ops.arm_panel.findChildren(QPushButton)
                if b.text() == HOME_GO_TEXT]
    scheme = sch.load(sch.DEFAULT_SCHEME)
    controls = list(scheme.always) + [c for mode in scheme.modes.values() for c in mode]
    assert not [c for c in controls if 'go_home' in c.semantics]
    assert not [w for w in ops.control_panel.widgets
                if 'go_home' in w.control.semantics]


def test_go_home_is_offered_once_the_arm_says_its_mode_on_either_arm(contract, qapp):
    made = OpsView(contract=contract,
                   scheme=sch.load(sch.DEFAULT_SCHEME, contract=contract))
    assert made.poses_button.isHidden(), 'shown before teleop said anything'
    made.control_panel.set_mode('HEAD')
    assert not made.poses_button.isHidden()
    assert made.home_go_action.isVisible()
    for state in (arm.ON, arm.ON_SCREEN, arm.OFF):
        made.set_arm_power(state)
        assert not made.poses_button.isHidden(), state
        assert made.home_go_action.isVisible(), state


def test_on_the_screen_arm_both_gos_work_and_the_sets_are_greyed_with_why(contract, qapp):
    """The screen arm has the real arm's poses since 2026-11-02, so both GOs
    work there. A pose is set on the real arm only (D-035), and the operator
    chose to see the SETs greyed, with the reason, rather than not at all."""
    made = OpsView(contract=contract,
                   scheme=sch.load(sch.DEFAULT_SCHEME, contract=contract))
    made.control_panel.set_mode('HEAD')
    made.set_rest_pose_known(True)
    made.set_arm_power(arm.ON_SCREEN)
    made.set_arm_connected(False)
    shown = [a.text() for a in made.poses_menu.actions() if a.isVisible()]
    assert shown == [HOME_GO_TEXT, REST_GO_TEXT, '', POSES_REAL_ONLY[arm.ON_SCREEN],
                     HOME_SET_TEXT, REST_SET_TEXT]
    live = [a.text() for a in made.poses_menu.actions()
            if a.isVisible() and a.isEnabled() and a.text()]
    assert live == [HOME_GO_TEXT, REST_GO_TEXT]
    made.set_arm_power(arm.ON)
    made.set_arm_connected(True)
    shown = [a.text() for a in made.poses_menu.actions() if a.isVisible()]
    assert shown == [HOME_GO_TEXT, REST_GO_TEXT, '', HOME_SET_TEXT, REST_SET_TEXT]
    assert all(a.isEnabled() for a in made.poses_menu.actions() if a.isVisible())


@pytest.mark.parametrize('state, words', [
    (arm.ON_SCREEN, POSES_REAL_ONLY[arm.ON_SCREEN]),
    (arm.OFF, POSES_REAL_ONLY[arm.OFF]),
    (arm.UNKNOWN, POSES_REAL_ONLY_WAIT),
    (arm.STARTING, POSES_REAL_ONLY_WAIT),
    (arm.CONNECTING, POSES_REAL_ONLY_WAIT),
    (arm.FAILED_CONNECT, POSES_REAL_ONLY_TEXT),
])
def test_the_line_over_the_sets_says_why_they_are_greyed(ops, state, words):
    ops.set_arm_power(state)
    assert ops.poses_note.text() == words
    assert ops.poses_note.isVisible() and not ops.poses_note.isEnabled()


def test_a_greyed_set_asks_nothing_even_when_triggered(ops):
    """trigger() fires a greyed item too (Qt 5.15), so the SETs check."""
    asked = []
    ops.rest_set_requested.connect(lambda: asked.append('set'))
    ops.home_set_requested.connect(lambda: asked.append('set home'))
    ops.confirm_rest = ops.confirm_home = lambda name: True
    ops.set_arm_power(arm.ON_SCREEN)
    ops.rest_set_action.trigger()
    ops.home_set_action.trigger()
    assert asked == []


def test_go_home_with_no_controls_is_not_offered(qapp):
    """No contract, no /joy to press it on: no item that does nothing."""
    made = OpsView()
    made.control_panel.set_mode('HEAD')
    assert made.poses_button.isHidden()
    assert not made.home_go_action.isVisible()


def test_go_home_only_asks(ops):
    asked = []
    ops.home_go_requested.connect(lambda: asked.append('go home'))
    ops.home_go_action.trigger()
    assert asked == ['go home']


def test_the_screen_button_lives_in_the_arm_view(ops):
    """Not in the CONTROLS title row, where it was until 2026-10-20."""
    assert ops.arm_panel.isAncestorOf(ops.screen_button)
    assert not ops.control_panel.isAncestorOf(ops.screen_button)


def test_the_screen_button_asks_first(ops):
    asked = screen_asks(ops.control_panel)
    ops.set_arm_power(arm.ON)
    ops.confirm_screen = lambda to_screen: False
    ops.screen_button.click()
    assert asked == []
    ops.confirm_screen = lambda to_screen: True
    ops.screen_button.click()
    assert asked == [True]
    ops.set_arm_power(arm.ON_SCREEN)
    assert ops.request_screen() and asked == [True, False]


def test_back_from_the_screen_by_the_button_presses_nothing(ops, contract):
    """The button asks through the panel, so the panel knows nobody asked for
    HOME: the arm comes back where it rests."""
    panel = ops.control_panel
    ops.confirm_screen = lambda to_screen: True
    ops.set_arm_power(arm.OFF)
    panel.switch_arm(True)                 # TURN ARM ON, which asks for HOME
    ops.set_arm_power(arm.CONNECTING)
    ops.set_arm_power(arm.ON_PARKED)
    assert pressed(panel, contract) == {'go_home'}
    ops.set_arm_power(arm.ON_SCREEN)
    ops.screen_button.click()
    ops.set_arm_power(arm.CONNECTING)
    ops.set_arm_power(arm.ON_PARKED)
    assert pressed(panel, contract) == set()
    assert panel.power_label.text() == ARM_AT_REST_TEXT


def test_to_the_screen_presses_nothing(panel, contract):
    """The real arm is left where it is (D-045): no PARK, no HOME."""
    panel.set_arm_power(arm.ON)
    panel.switch_screen(True)
    for state in (arm.CHECKING, arm.TO_SCREEN, arm.ON_SCREEN):
        panel.set_arm_power(state)
        assert pressed(panel, contract) == set()


def test_to_the_screen_is_a_warning_and_back_is_a_question(ops, monkeypatch):
    """As TURN ARM OFF's box is (D-043): the arm is left where it is (D-045)."""
    from PyQt5.QtWidgets import QMessageBox
    boxes = []
    monkeypatch.setattr(QMessageBox, 'warning',
                        lambda *args: boxes.append('warning') or QMessageBox.No)
    monkeypatch.setattr(QMessageBox, 'question',
                        lambda *args: boxes.append('question') or QMessageBox.No)
    ops.set_arm_power(arm.ON)
    assert not ops.request_screen()
    ops.set_arm_power(arm.ON_SCREEN)
    assert not ops.request_screen()
    assert boxes == ['warning', 'question']


def test_the_screen_warning_says_it_stays_where_it_is_and_how_to_rest_it():
    assert 'does NOT move to its resting position' in SCREEN_TO_CONFIRM
    assert 'may fall' in SCREEN_TO_CONFIRM
    assert REST_GO_TEXT in SCREEN_TO_CONFIRM and POSES_TEXT in SCREEN_TO_CONFIRM


def test_back_to_an_arm_left_standing_presses_nothing(panel, contract):
    """Left where it was, it comes back ON, and nobody asked for HOME."""
    panel.set_arm_power(arm.ON_SCREEN)
    panel.switch_screen(False)
    panel.set_arm_power(arm.CONNECTING)
    panel.set_arm_power(arm.ON)
    assert pressed(panel, contract) == set()
    assert panel.power_label.text() != ARM_AT_REST_TEXT


def test_coming_back_from_the_screen_presses_nothing(panel, contract):
    """It comes back ON_PARKED after CONNECTING, as TURN ARM ON does - but
    nobody asked it to go home, so it rests and the line says so."""
    panel.set_arm_power(arm.OFF)
    panel.switch_arm(True)                 # turned on earlier with the button
    panel.set_arm_power(arm.CONNECTING)
    panel.set_arm_power(arm.ON_PARKED)
    pressed(panel, contract)               # TURN ARM ON's own HOME, sent
    panel.set_arm_power(arm.ON_SCREEN)
    panel.switch_screen(False)
    panel.set_arm_power(arm.CONNECTING)
    panel.set_arm_power(arm.ON_PARKED)
    assert pressed(panel, contract) == set()
    assert panel.power_label.text() == ARM_AT_REST_TEXT


def test_turn_arm_on_still_goes_home_after_a_screen_trip(panel, contract):
    panel.set_arm_power(arm.ON_SCREEN)
    panel.switch_screen(False)
    panel.switch_arm(True)
    panel.set_arm_power(arm.CONNECTING)
    panel.set_arm_power(arm.ON_PARKED)
    assert pressed(panel, contract) == {'go_home'}


def test_the_screen_trip_is_logged():
    model = LogModel()
    lines = [model.note_arm_power(s) for s in
             (arm.ON, arm.CHECKING, arm.TO_SCREEN, arm.ON_SCREEN,
              arm.CONNECTING, arm.ON_PARKED)]
    said = [entry.code for entry in lines if entry is not None]
    assert said == [codes.ARM_POWER_ON, codes.ARM_ON_SCREEN, codes.ARM_POWER_ON]


# --- a tool change (D-031) ----------------------------------------------------

def _turned_on_by_this_panel(panel, contract, monkeypatch):
    """TURN ARM ON pressed here, its HOME pressed and consumed."""
    panel.set_arm_power(arm.OFF)
    monkeypatch.setattr(panel, '_confirm_arm_power', lambda on: True)
    assert panel.request_arm_power()
    for state in (arm.CHECKING, arm.STARTING, arm.CONNECTING, arm.ON_PARKED):
        panel.set_arm_power(state)
    assert pressed(panel, contract) == {'go_home'}


def test_a_tool_change_never_sends_the_arm_home(panel, contract, monkeypatch):
    """Even after this panel once asked for ON: the reconnect moves nothing."""
    _turned_on_by_this_panel(panel, contract, monkeypatch)
    for state in (arm.CHANGING_TOOL, arm.ON_PARKED):
        panel.set_arm_power(state)
    assert 'go_home' not in pressed(panel, contract)


def test_why_a_tool_change_must_not_say_connecting(panel, contract, monkeypatch):
    """The hazard change_tool avoids: CONNECTING then ON_PARKED presses HOME."""
    _turned_on_by_this_panel(panel, contract, monkeypatch)
    for state in (arm.CONNECTING, arm.ON_PARKED):
        panel.set_arm_power(state)
    assert pressed(panel, contract) == {'go_home'}


def test_a_tool_change_shows_as_busy_and_its_failure_has_words(panel):
    panel.set_arm_power(arm.CHANGING_TOOL)
    assert not panel.power_button.isEnabled()
    assert ARM_POWER_STATUS[arm.FAILED_TOOL]

