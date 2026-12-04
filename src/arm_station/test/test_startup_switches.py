"""The control panel's startup switches and status lights (D-072).

The user's words of 2026-11-18 are the specification: six switches, lights
A to J beside and above them, the lit buttons 7 to 14 and the knobs' lights,
and who is in charge when the panel and the screen disagree. Offscreen like
the rest; nothing here reads a panel or moves an arm.
"""

from pathlib import Path
import re

import pytest
import yaml
from PyQt5.QtWidgets import QMessageBox

from arm_station.cameras import registry as reg
from arm_station.control import gamepad as gp
from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.lights.director import LightingDirector
from arm_station.lights.settings import LightSettings, Strip
from arm_station.missions import model
from arm_station.panel import startup as su
from arm_station.panel import wiring as pw
from arm_station.power import arm_sequence as arm
from arm_station.power import sequence as cams
from arm_station.ui import control_panel as cp
from arm_station.ui import pin_dialog
from arm_station.ui import startup_page as sp
from arm_station.ui.camera_view import FEED_OFF_TEXT
from arm_station.ui.screen_mode import ScreenMode
from arm_station.ui.shell import ShellController
from arm_station.ui.startup_link import open_controller, SCREEN_FIRST_PIN, StartupLink

WS = Path(__file__).resolve().parents[3]
TELEOP_CONTRACT = WS / 'src' / 'arm_teleop' / 'config' / 'joy_contract.yaml'
APP = Path(__file__).resolve().parents[1] / 'arm_station' / 'station_app.py'

# The lit buttons, the user's numbers of 2026-11-18, by panel.yaml's names.
LIT_BUTTONS = {7: 'a4', 8: 'a2', 9: 'forward', 10: 'backward', 11: 'square_3',
               12: 'square_2', 13: 'square_1', 14: 'big'}
UNLIT_BUTTONS = ('a1', 'a3')        # swing right and left

# control-panel.md s22, 2026-12-04: which 595 output each light is on, lit
# one at a time and named by the user. Written out here, not taken from
# panel.yaml, so a wrong map there is caught. No output lit a help light.
MEASURED_LIGHTS = {
    'OR1.QA': 'F', 'OR1.QB': 'a4', 'OR1.QC': 'a2', 'OR1.QD': 'forward',
    'OR1.QE': 'backward', 'OR1.QF': 'square_3', 'OR1.QG': 'C', 'OR1.QH': 'square_2',
    'OR2.QA': 'A', 'OR2.QB': 'mode', 'OR2.QC': 'big', 'OR2.QD': 'square_1',
    'OR2.QE': 'G', 'OR2.QF': 'B', 'OR2.QG': 'D', 'OR2.QH': 'head',
    'OR3.QB': 'E', 'OR3.QC': 'J', 'OR3.QD': 'I', 'OR3.QE': 'H',
}


@pytest.fixture(scope='module')
def contract():
    return JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding='utf-8')))


@pytest.fixture(scope='module')
def layout(contract):
    return gp.load('panel', contract=contract)


def facts(**kw):
    switches = kw.pop('switches', {})
    return su.Facts(switches=switches, **kw)


# --- the patterns ------------------------------------------------------------------

def test_on_and_off_do_not_blink():
    assert all(su.lit(su.ON, t / 10) for t in range(40))
    assert not any(su.lit(su.OFF, t / 10) for t in range(40))


@pytest.mark.parametrize('pattern', [su.SLOW, su.BLINK, su.FAST])
def test_a_blink_is_on_for_half_its_period(pattern):
    period = su.BLINK_PERIOD_S[pattern]
    steps = [period * i / 100 for i in range(100)]
    assert sum(su.lit(pattern, t) for t in steps) == 50


def test_slow_is_slower_than_blink_and_blink_than_fast():
    p = su.BLINK_PERIOD_S
    assert p[su.SLOW] > p[su.BLINK] > p[su.FAST]


# --- each light, in the user's words ------------------------------------------------

def test_a_is_steady_once_up_and_blinks_while_the_computer_goes():
    assert su.lights(facts())['A'] == su.ON
    assert su.lights(facts(host_stopping=True))['A'] == su.BLINK


@pytest.mark.parametrize('state, pattern', [
    (None, su.OFF), (cams.OFF, su.OFF), (cams.UNKNOWN, su.OFF),
    (cams.WAKING, su.SLOW), (cams.BOOTING, su.SLOW), (cams.UP, su.ON),
    (cams.FAILED_BOOT, su.OFF), (cams.FAILED_SHUTDOWN, su.ON)])
def test_b_the_camera_computer_slow_while_it_boots(state, pattern):
    """"off when cam computer is off, blinks slowly while cam computer boots,
    and steady when booted and ready"."""
    assert su.lights(facts(camera_pi=state))['B'] == pattern


@pytest.mark.parametrize('state, contact, pattern', [
    (None, None, su.OFF), (arm.OFF, None, su.OFF),
    (arm.STARTING, None, su.SLOW), (arm.CONNECTING, None, su.SLOW),
    (arm.ON, 'NONE', su.ON), (arm.ON_PARKED, None, su.ON),
    (arm.ON_SCREEN, None, su.ON),
    (arm.ON, 'CONTACT', su.FAST), (arm.ON, 'HARD', su.FAST),
    # Pushing counts only on the arm being flown: on the screen it is not.
    (arm.ON_SCREEN, 'HARD', su.ON),
    (arm.FAILED_CONNECT, None, su.OFF)])
def test_c_the_arm_fast_while_it_is_pushing(state, contact, pattern):
    """"off when arm computer off, blink slow when connecting, steady when
    ready to drive, and blinks fast when arm colliding with something"."""
    assert su.lights(facts(arm=state, contact=contact))['C'] == pattern


@pytest.mark.parametrize('door, state, pattern', [
    ('CLOSED', arm.ON, su.OFF), ('UNKNOWN', arm.ON, su.OFF), (None, None, su.OFF),
    ('OPEN', arm.ON, su.FAST), ('OPEN', arm.ON_SCREEN, su.FAST),
    ('OPEN', arm.STARTING, su.FAST), ('OPEN', arm.OFF, su.SLOW), ('OPEN', None, su.SLOW)])
def test_d_the_door_fast_with_the_arm_on_slow_with_it_off(door, state, pattern):
    assert su.lights(facts(door=door, arm=state))['D'] == pattern


def test_e_and_the_help_light_while_frozen():
    assert su.lights(facts(halted=True))['E'] == su.ON
    assert su.lights(facts(halted=True))[su.HELP_LIGHT] == su.ON
    assert su.lights(facts())['E'] == su.OFF
    assert su.lights(facts())[su.HELP_LIGHT] == su.OFF


def test_screen_modes_own_freeze_is_e_and_not_help():
    """E shows every freeze; help only Help's, which SCREEN MODE's own is
    not, as SCREEN MODE's router says (2026-12-04)."""
    out = su.lights(facts(halted=True, help_frozen=False))
    assert out['E'] == su.ON and out[su.HELP_LIGHT] == su.OFF
    assert su.lights(facts(halted=False, help_frozen=True))[su.HELP_LIGHT] == su.ON


@pytest.mark.parametrize('light, switch, fact, ready', [
    ('F', su.SCREENS, 'station_ready', True),
    ('G', su.CAMERA_FEED, 'feed_shown', True),
    ('H', su.LIGHTS, 'lights', 'ONLINE'),
    ('I', su.REAL_ARM, 'arm', arm.ON)])
def test_a_switchs_light_off_with_it_blinks_until_ready(light, switch, fact, ready):
    assert su.lights(facts(switches={switch: False}, **{fact: ready}))[light] == su.OFF
    assert su.lights(facts(switches={switch: True}))[light] == su.BLINK
    assert su.lights(facts(switches={switch: True}, **{fact: ready}))[light] == su.ON


def test_i_blinks_on_the_screen_arm_or_a_failure():
    for state in (arm.ON_SCREEN, arm.OFF, arm.CONNECTING, arm.FAILED_BOOT):
        assert su.lights(facts(switches={su.REAL_ARM: True}, arm=state))['I'] == su.BLINK


def test_f_with_no_panel_is_the_screen_being_up():
    """No switch 2 to read: the station being up says the screens are on."""
    assert su.lights(facts(station_ready=True))['F'] == su.ON


def test_j_is_on_while_screen_mode_is():
    """Switch 6 is SCREEN MODE since D-079; J is beside it."""
    assert su.lights(facts(screen_mode=True))['J'] == su.ON
    assert su.lights(facts(screen_mode=False))['J'] == su.OFF


def test_before_the_station_only_the_switches_waiting_show():
    out = su.boot_lights({su.SCREENS: True, su.CAMERA_FEED: True, su.LIGHTS: False,
                          su.REAL_ARM: True, su.SCREEN_MODE: True})
    assert out == {'A': su.ON, 'B': su.OFF, 'C': su.OFF, 'D': su.OFF, 'E': su.OFF,
                   'F': su.BLINK, 'G': su.BLINK, 'H': su.OFF, 'I': su.BLINK, 'J': su.ON,
                   su.HELP_LIGHT: su.OFF}
    assert su.boot_lights({}, host_stopping=True)['A'] == su.BLINK


# --- buttons' and knobs' lights --------------------------------------------------------

def test_a_held_button_is_lit_only_while_the_panel_is_on():
    lit = su.control_lights({'a4'}, ['a4', 'a2'], [], panel_on=True)
    assert lit == {'a4': su.ON, 'a2': su.OFF}
    assert su.control_lights({'a4'}, ['a4'], [], panel_on=False) == {'a4': su.OFF}


def test_freeze_lights_with_the_panel_off_because_it_still_works():
    lit = su.control_lights({'big', 'a4'}, ['big', 'a4'], [], panel_on=False,
                            always=('big',))
    assert lit == {'big': su.ON, 'a4': su.OFF}


def test_the_knobs_lights_are_on_while_the_panel_flies_the_arm():
    """"on always unless control input is not toggled" (the user, 2026-11-18):
    and in SCREEN MODE the knobs do nothing (D-079)."""
    knobs = ['head', 'mode']
    assert su.control_lights(set(), [], knobs, True) == {'head': su.ON, 'mode': su.ON}
    assert su.control_lights(set(), [], knobs, False) == {'head': su.OFF, 'mode': su.OFF}
    assert su.control_lights(set(), [], knobs, True, screen_mode=True) == {
        'head': su.OFF, 'mode': su.OFF}


def test_in_screen_mode_only_press_back_and_freeze_light():
    held = {'a4', 'a2', 'big', 'square_3'}
    buttons = ['a4', 'a2', 'big', 'square_3']
    lit = su.control_lights(held, buttons, [], True, always=('big',), screen_mode=True,
                            screen_buttons=('a4', 'a2'))
    assert lit == {'a4': su.ON, 'a2': su.ON, 'big': su.ON, 'square_3': su.OFF}


@pytest.mark.parametrize('panel_on, screen_mode', [
    (True, False), (True, True), (False, False)])
def test_the_freeze_button_stays_lit_while_helps_freeze_is_on(panel_on, screen_mode):
    """"make it stay red when the estop is on" (the user, 2026-12-04):
    unheld, flying, in SCREEN MODE or ignored; no other button."""
    lit = su.control_lights(set(), ['big', 'a4'], [], panel_on, always=('big',),
                            screen_mode=screen_mode, screen_buttons=('a4',),
                            helping=True)
    assert lit == {'big': su.ON, 'a4': su.OFF}
    lit = su.control_lights(set(), ['big', 'a4'], [], panel_on, always=('big',),
                            screen_mode=screen_mode, screen_buttons=('a4',))
    assert lit == {'big': su.OFF, 'a4': su.OFF}


# --- who is in charge --------------------------------------------------------------------

def test_with_no_panel_the_screens_switches_count_and_start_as_the_station_did():
    s = su.StartupSwitches()
    assert s.effective() == {1: None, 2: None, 3: True, 4: True, 5: False, 6: None}
    assert not s.panel_in_charge


def panel(s, **positions):
    s.panel_live = True
    s.set_physical({int(k[1:]): v for k, v in positions.items()})


def test_the_panel_is_in_charge_whenever_it_is_connected():
    """Switch 6 is SCREEN MODE since D-079, not the panel's on: either way
    the panel's switches count."""
    for six in (True, False):
        s = su.StartupSwitches()
        panel(s, s1=True, s2=True, s3=False, s4=False, s5=True, s6=six)
        assert s.panel_in_charge
        assert s.effective() == {1: True, 2: True, 3: False, 4: False, 5: True, 6: six}


def test_the_screen_put_in_charge_starts_from_where_the_panel_was():
    s = su.StartupSwitches()
    panel(s, s3=False, s4=True, s5=True)
    s.set_screen_first(True)
    assert not s.panel_in_charge
    # The screen's switches followed the panel's, so nothing changed.
    assert {n: s.effective()[n] for n in (3, 4, 5)} == {3: False, 4: True, 5: True}
    # And now the panel's are ignored.
    panel(s, s3=True, s4=False, s5=False)
    assert {n: s.effective()[n] for n in (3, 4, 5)} == {3: False, 4: True, 5: True}


def test_handing_back_with_screen_mode_on_says_so():
    """The arm freezes when the panel's SCREEN MODE takes over again."""
    s = su.StartupSwitches()
    panel(s, s3=True, s4=True, s5=False, s6=True)
    s.set_screen_first(True)
    assert s.handover() == {su.SCREEN_MODE: True}


def test_the_screen_put_in_charge_overrules_the_panel():
    s = su.StartupSwitches()
    panel(s, s3=True, s4=True, s5=False)
    s.set_screen_first(True)
    assert not s.panel_in_charge
    assert s.set_screen(su.REAL_ARM, True)
    assert s.effective()[su.REAL_ARM] is True
    assert s.handover() == {su.REAL_ARM: False}


def test_the_screen_cannot_move_a_switch_the_panel_is_in_charge_of():
    s = su.StartupSwitches()
    panel(s, s3=True, s6=True)
    assert not s.set_screen(su.CAMERA_FEED, False)
    assert not s.set_screen(su.POWER, False)


def test_a_panel_gone_quiet_leaves_its_last_positions_on_the_screen():
    s = su.StartupSwitches()
    panel(s, s3=False, s4=False, s5=True, s6=True)
    s.set_panel_live(False)
    assert {n: s.effective()[n] for n in (3, 4, 5)} == {3: False, 4: False, 5: True}
    assert s.effective()[su.POWER] is None


# --- switch 5 ------------------------------------------------------------------------------

@pytest.mark.parametrize('want, state, action', [
    (True, arm.OFF, su.TURN_ON), (True, arm.ON_SCREEN, su.TO_REAL),
    (True, arm.ON, None), (True, arm.ON_PARKED, None),
    (False, arm.ON, su.TO_SCREEN), (False, arm.ON_PARKED, su.TO_SCREEN),
    (False, arm.ON_SCREEN, None), (False, arm.OFF, None)])
def test_the_arm_wanted_and_the_arm_there_say_what_to_ask(want, state, action):
    assert su.arm_action(want, state) == action


def test_a_move_while_the_arm_is_busy_waits_for_it():
    f = su.ArmFollower()
    f.arm_reported(arm.CONNECTING)
    assert f.switch_moved(False) is None
    assert f.arm_reported(arm.ON_PARKED) == su.TO_SCREEN
    assert f.arm_reported(arm.ON) is None         # once


def test_a_failed_turn_on_is_not_tried_again_by_itself():
    f = su.ArmFollower()
    f.arm_reported(arm.OFF)
    assert f.switch_moved(True) == su.TURN_ON
    for state in (arm.CHECKING, arm.STARTING, arm.FAILED_BOOT, arm.OFF, arm.OFF):
        assert f.arm_reported(state) is None
    assert f.switch_moved(True) == su.TURN_ON     # moved again: tried again


def test_no_arm_power_here_and_nothing_is_asked():
    f = su.ArmFollower()
    assert f.switch_moved(True) is None
    assert f.pending is True


# --- the controller -------------------------------------------------------------------------

class Ctl:
    """A controller on the panel's real layout, every call it makes caught."""

    def __init__(self, layout, from_switches=False):
        self.c = open_controller(layout, from_switches=from_switches)
        self.buttons = layout.buttons
        self.calls = []
        self.c.on_feed = lambda on: self.calls.append(('feed', on))
        self.c.on_lights = lambda on: self.calls.append(('lights', on))
        self.c.on_arm = lambda a: self.calls.append(('arm', a))
        self.c.on_power_off = lambda n: self.calls.append(('power_off', n))
        self.now = 0.0

    def joy(self, *held, dt=0.02):
        self.now += dt
        row = [0] * (max(self.buttons.values()) + 1)
        for name in held:
            row[self.buttons[name]] = 1
        self.c.panel_joy(row, self.now)

    def held(self, *held):
        """A line, and the same line once the hold has passed: a switch
        left where it is (control-panel.md s15)."""
        self.joy(*held)
        self.joy(*held, dt=HOLD)

    def settled(self, *held):
        """A line, and the same line once switches 3-5 have settled."""
        self.joy(*held)
        self.joy(*held, dt=SETTLE)

    def took(self, kind):
        return [v for k, v in self.calls if k == kind]


ALL_ON = ('switch_1', 'switch_2', 'switch_3', 'switch_4', 'switch_5', 'switch_6')
# A turn to off counts once it has held this long, here and in panel_keeper.
HOLD = su.panel_keeper.OFF_HOLD_S
# A switch 3-5 moved counts once it has stayed put this long.
SETTLE = su.SWITCH_SETTLE_S


@pytest.fixture
def ctl(layout):
    return Ctl(layout)


def test_the_controller_knows_which_buttons_and_knobs_are_lit(ctl):
    assert set(ctl.c._lit_buttons) == set(LIT_BUTTONS.values())
    assert set(ctl.c._knobs) == {'head', 'mode'}
    assert ctl.c._always == {'big'}


def test_started_with_no_panel_the_feed_and_lights_are_on(ctl):
    ctl.c.start()
    assert ctl.calls == [('feed', True), ('lights', True)]


def test_switch_2_turned_off_shuts_down_once(ctl):
    ctl.joy(*ALL_ON)
    ctl.held(*[n for n in ALL_ON if n != 'switch_2'])
    ctl.joy(*[n for n in ALL_ON if n != 'switch_2'])
    assert ctl.took('power_off') == [2]


def test_a_switch_first_seen_off_shuts_nothing_down(ctl):
    """Only a turn to off counts (control-panel.md s8, question 6)."""
    ctl.held('switch_3', 'switch_6')
    assert ctl.took('power_off') == []


@pytest.mark.parametrize('number', ['switch_1', 'switch_2'])
def test_a_flick_off_and_on_shorter_than_the_hold_shuts_nothing_down(ctl, number):
    """A child's flick (control-panel.md s15)."""
    off = [n for n in ALL_ON if n != number]
    ctl.joy(*ALL_ON)
    ctl.joy(*off)
    ctl.joy(*off, dt=HOLD - 0.1)
    assert ctl.took('power_off') == []
    ctl.joy(*ALL_ON)
    ctl.joy(*off)                                 # the hold starts again
    ctl.joy(*off, dt=HOLD - 0.1)
    assert ctl.took('power_off') == [] and ctl.c.lights()['A'] == su.ON
    ctl.joy(*off, dt=0.2)
    assert ctl.took('power_off') == [int(number[-1])]


def test_a_station_the_keeper_started_counts_a_switch_first_seen_off(layout):
    """Turned off while the station was still starting (s15)."""
    started = Ctl(layout, from_switches=True)
    started.held(*[n for n in ALL_ON if n != 'switch_2'])
    assert started.took('power_off') == [2]
    started = Ctl(layout, from_switches=True)
    started.held(*ALL_ON[1:])
    assert started.took('power_off') == [1]
    started = Ctl(layout, from_switches=True)
    started.held(*ALL_ON)
    assert started.took('power_off') == []


def test_a_panel_gone_quiet_shuts_nothing_down(ctl):
    ctl.joy(*ALL_ON)
    ctl.c.tick(ctl.now + su.PANEL_STALE_S + 0.1)
    assert not ctl.c.switches.panel_live
    assert ctl.took('power_off') == []


def test_switch_1_off_shuts_down_and_blinks_a_until_it_is_on_again(ctl):
    ctl.joy(*ALL_ON)
    ctl.held(*ALL_ON[1:])
    assert ctl.took('power_off') == [1]
    assert ctl.c.lights()['A'] == su.BLINK
    ctl.joy(*ALL_ON)
    assert ctl.c.lights()['A'] == su.ON


def test_a_panel_found_with_switch_5_on_asks_for_the_real_arm(ctl):
    """"Found on, it connects the real arm" (the user, 2026-10-15)."""
    ctl.c.arm_reported(arm.ON_SCREEN)
    ctl.c.start()
    assert ctl.took('arm') == []
    ctl.settled(*ALL_ON)
    assert ctl.took('arm') == [su.TO_REAL]


def test_a_panel_found_with_switch_5_off_leaves_the_arm_on_the_screen(ctl):
    ctl.c.arm_reported(arm.ON_SCREEN)
    ctl.c.start()
    ctl.joy(*[n for n in ALL_ON if n != 'switch_5'])
    assert ctl.took('arm') == []


def test_switch_3_and_4_off_say_so_once(ctl):
    ctl.c.start()
    ctl.joy(*ALL_ON)
    ctl.settled('switch_1', 'switch_2', 'switch_5', 'switch_6')
    ctl.joy('switch_1', 'switch_2', 'switch_5', 'switch_6')
    assert ctl.took('feed') == [True, False] and ctl.took('lights') == [True, False]


def _flick(ctl, kind, off, held_s, flicks):
    """Switch flicked `flicks` times, each position held `held_s`, with the
    panel's line every 0.02 s: when each change of `kind` was made."""
    changed_at, before = [], len(ctl.took(kind))
    for i in range(flicks):
        for _ in range(round(held_s / 0.02)):
            ctl.joy(*(off if i % 2 == 0 else ALL_ON))
            if len(ctl.took(kind)) != before:
                changed_at.append(ctl.now)
                before = len(ctl.took(kind))
    return changed_at


@pytest.mark.parametrize('switch, kind', [('switch_3', 'feed'), ('switch_4', 'lights')])
def test_switch_3_or_4_flicked_never_flashes_the_views_or_the_room(ctl, switch, kind):
    """Three flashes a second and more can trigger seizures (s15):
    flicked faster than the settle, nothing changes; flicked slower, each
    position held SWITCH_SETTLE_S, at most two changes (one flash) a second."""
    ctl.c.start()
    ctl.joy(*ALL_ON)
    off = [n for n in ALL_ON if n != switch]
    assert _flick(ctl, kind, off, 0.2, 20) == []          # five flicks a second
    assert _flick(ctl, kind, off, 0.4, 10) == []
    changed_at = _flick(ctl, kind, off, 0.6, 20)
    assert len(changed_at) >= 10
    for at in changed_at:
        assert sum(at <= other < at + 1.0 for other in changed_at) <= 2, changed_at


def test_a_flick_of_switch_5_turns_no_arm_on(ctl):
    ctl.c.arm_reported(arm.OFF)
    ctl.c.start()
    no_arm = [n for n in ALL_ON if n != 'switch_5']
    ctl.joy(*no_arm)
    ctl.joy(*no_arm, dt=SETTLE)
    ctl.joy(*ALL_ON)
    ctl.joy(*ALL_ON, dt=SETTLE - 0.1)
    ctl.joy(*no_arm)
    ctl.joy(*no_arm, dt=SETTLE)
    assert ctl.took('arm') == []
    ctl.settled(*ALL_ON)
    assert ctl.took('arm') == [su.TURN_ON]


def test_with_the_screen_in_charge_the_panels_switches_3_to_5_do_nothing(ctl):
    ctl.c.start()
    ctl.c.set_screen_first(True)
    ctl.joy('switch_1', 'switch_2', 'switch_3', 'switch_4')
    ctl.joy('switch_1', 'switch_2')
    assert ctl.took('feed') == [True] and ctl.took('lights') == [True]


def test_held_buttons_light_in_screen_mode_only_press_back_and_freeze(ctl):
    ctl.joy('switch_1', 'a4', 'big', 'a1', 'square_3')
    lights = ctl.c.lights()
    assert lights['a4'] == su.ON and lights['big'] == su.ON and lights['square_3'] == su.ON
    assert lights['head'] == su.ON and lights['J'] == su.OFF
    assert 'a1' not in lights
    ctl.joy('switch_1', 'switch_6', 'a4', 'a2', 'big', 'square_3')
    lights = ctl.c.lights()
    assert (lights['a4'], lights['a2'], lights['big']) == (su.ON, su.ON, su.ON)
    assert lights['square_3'] == su.OFF and lights['J'] == su.ON
    assert lights['head'] == su.OFF and lights['mode'] == su.OFF


def test_with_the_screen_in_charge_only_freeze_lights(ctl):
    ctl.c.set_screen_first(True)
    ctl.joy('switch_1', 'switch_6', 'a4', 'big')
    lights = ctl.c.lights()
    assert lights['a4'] == su.OFF and lights['big'] == su.ON
    assert lights['J'] == su.OFF                  # SCREEN MODE ignored too
    assert lights['head'] == su.OFF and lights['mode'] == su.OFF


def test_the_freeze_buttons_light_follows_helps_freeze_unheld(ctl):
    ctl.joy(*ALL_ON)
    assert ctl.c.lights()['big'] == su.OFF
    ctl.c.set_fact('halted', True)
    assert ctl.c.lights()['big'] == su.ON
    ctl.c.set_fact('help_frozen', False)          # SCREEN MODE's own freeze
    lights = ctl.c.lights()
    assert lights['big'] == su.OFF and lights['E'] == su.ON
    ctl.c.set_fact('help_frozen', True)
    assert ctl.c.lights()['big'] == su.ON
    ctl.c.set_fact('help_frozen', False)
    ctl.c.set_fact('halted', False)
    assert ctl.c.lights()['big'] == su.OFF


# --- Help in either position of switch 6, and its light (2026-12-04) -----------------------

class _Pointer:
    def set_active(self, on):
        pass

    def set_paused(self, on):
        pass

    def feed(self, state):
        pass


class HelpRig:
    """The panel's real layout from its message to teleop and back.

    The mapper (control/gamepad.py), SCREEN MODE (ui/screen_mode.py) and
    the lights' controller, wired as station_app.py wires them. Teleop is
    faked: /joy's halt toggles its freeze, set_halted sets it, and it
    answers on /arm_teleop/halted when `answer()` is called, as it does a
    moment later, never inside the call that asked. Its answer reaches
    SCREEN MODE first and the lights second, the order station_app.py
    connects them in. `shown` is the big button's light at every redraw,
    each of which the station publishes to the panel.
    """

    def __init__(self, layout):
        self.ctl = Ctl(layout)
        self.mapper = gp.GamepadMapper(layout)
        self.mapper.set_mode('HEAD')
        self.halted = False
        self.asked = []
        self.mode = ScreenMode(_Pointer(), self.asked.append)
        self.mode.on_help = lambda frozen: self.ctl.c.set_fact('help_frozen', frozen)
        self.shown = []
        self.ctl.c.on_changed = lambda: self.shown.append(self.light)
        self.answer()

    def answer(self):
        for on in self.asked:
            self.halted = on
        self.asked.clear()
        self.mode.halted_changed(self.halted)
        self.ctl.c.set_fact('halted', self.halted)

    def joy(self, *held, answer=True):
        self.ctl.joy(*held)
        row = [0] * (max(self.ctl.buttons.values()) + 1)
        for name in held:
            row[self.ctl.buttons[name]] = 1
        out = self.mapper.feed([0.0] * 9, row, self.ctl.now)
        for semantic in out.presses:
            if semantic == 'halt':
                self.asked.append(not self.halted)
        if out.screen is not None or out.screen_event is not None or out.screen_always:
            self.mode.on_screen(out.screen, out.screen_event, list(out.screen_always))
        if answer:
            self.answer()

    def press_help(self, *held):
        """Help pressed and let go, the other inputs as they are."""
        self.joy(*held, 'big')
        self.joy(*held)

    @property
    def light(self):
        return self.ctl.c.lights()['big']


FLYING = ('switch_1', 'switch_2')
IN_SCREEN_MODE = FLYING + ('switch_6',)


@pytest.fixture
def rig(layout):
    return HelpRig(layout)


def test_help_flying_freezes_and_lets_go_and_its_light_stays_on_between(rig):
    rig.joy(*FLYING)
    rig.press_help(*FLYING)
    assert rig.halted and rig.light == su.ON          # let go of, still lit
    rig.press_help(*FLYING)
    assert not rig.halted and rig.light == su.OFF


def test_help_in_screen_mode_toggles_and_its_light_shows_each_press(rig):
    rig.joy(*FLYING)
    rig.joy(*IN_SCREEN_MODE)
    assert rig.halted and rig.light == su.OFF         # SCREEN MODE's own freeze
    assert rig.ctl.c.lights()['E'] == su.ON
    rig.press_help(*IN_SCREEN_MODE)
    assert rig.halted and rig.light == su.ON
    rig.press_help(*IN_SCREEN_MODE)
    assert rig.halted and rig.light == su.OFF         # frozen still: SCREEN MODE
    rig.press_help(*IN_SCREEN_MODE)
    rig.joy(*FLYING)
    assert rig.halted and rig.light == su.ON          # Help's freeze outlasts it
    rig.press_help(*FLYING)
    assert not rig.halted and rig.light == su.OFF


def test_a_freeze_from_flying_is_let_go_by_help_in_screen_mode(rig):
    """"work regardless of if switch 6 is flipped" (the user, 2026-12-04)."""
    rig.joy(*FLYING)
    rig.press_help(*FLYING)
    rig.joy(*IN_SCREEN_MODE)
    assert rig.halted and rig.light == su.ON
    rig.press_help(*IN_SCREEN_MODE)
    assert rig.halted and rig.light == su.OFF
    rig.joy(*FLYING)
    assert not rig.halted and rig.light == su.OFF


def test_leaving_screen_mode_never_flashes_the_freeze_light(rig):
    """Between SCREEN MODE's let-go and teleop's answer the arm is still
    frozen; the light must not say Help froze it."""
    rig.joy(*FLYING)
    rig.joy(*IN_SCREEN_MODE)
    rig.shown.clear()
    rig.joy(*FLYING, answer=False)
    assert rig.asked == [False]
    assert rig.halted and rig.light == su.OFF
    rig.answer()
    assert not rig.halted and rig.light == su.OFF
    assert rig.shown and su.ON not in rig.shown, rig.shown


def test_help_with_the_screen_in_charge_still_freezes_and_lights(rig):
    rig.ctl.c.set_screen_first(True)
    rig.mapper.set_ignored(True)
    rig.joy(*IN_SCREEN_MODE)
    rig.press_help(*IN_SCREEN_MODE)
    assert rig.halted and rig.light == su.ON
    rig.press_help(*IN_SCREEN_MODE)
    assert not rig.halted and rig.light == su.OFF


def test_a_pressed_button_redraws_once_not_every_line(ctl):
    drawn = []
    ctl.c.on_changed = lambda: drawn.append(True)
    ctl.joy(*ALL_ON)
    drawn.clear()
    ctl.joy(*ALL_ON, 'a4')
    ctl.joy(*ALL_ON, 'a4')
    ctl.joy(*ALL_ON, 'a4')
    assert len(drawn) == 1
    ctl.joy(*ALL_ON)
    assert len(drawn) == 2


# --- the engine: freeze works with switch 6 off ---------------------------------------------

def test_an_always_button_cannot_do_anything_else(contract):
    data = yaml.safe_load((gp.GAMEPAD_DIR / 'panel.yaml').read_text(encoding='utf-8'))
    data['modes']['HEAD']['press']['big'] = 'go_home'
    with pytest.raises(gp.GamepadError, match='in always'):
        gp.from_dict(data, contract)


def test_an_always_press_must_be_a_button_of_the_contract(contract):
    data = yaml.safe_load((gp.GAMEPAD_DIR / 'panel.yaml').read_text(encoding='utf-8'))
    data['always'] = {'big': 'freeze_please'}
    with pytest.raises(gp.GamepadError, match='not a button'):
        gp.from_dict(data, contract)


def test_freeze_is_pressed_off_on_and_in_every_mode(layout):
    mapper = gp.GamepadMapper(layout)
    big, sw6 = layout.buttons['big'], layout.buttons['switch_6']
    row = [0] * (max(layout.buttons.values()) + 1)

    def feed(*on, now=0.0):
        r = list(row)
        for i in on:
            r[i] = 1
        return mapper.feed([0.0] * 9, r, now)

    for mode in ('HEAD', 'JOINT_EDIT', 'HOME', 'PARK'):
        mapper.set_mode(mode)
        mapper.set_ignored(True)
        feed()
        assert feed(big).presses == ['halt'], mode          # ignored
        feed()
        mapper.set_ignored(False)
        feed()
        assert feed(big).presses == ['halt'], mode          # flying the arm
        feed()
        feed(sw6)                                            # SCREEN MODE: the
        out = feed(sw6, big)                                 # station decides
        assert out.presses == [] and out.screen_always == ['halt'], mode
        feed()


def test_the_f310_has_no_always_presses(contract):
    assert gp.load('f310', contract=contract).always == {}


# --- the wiring: switch 1 on the wake pin, and the lights' line --------------------------------

def raw(wake=None):
    field_ = '' if wake is None else f' wake={wake}'
    return f'RAW seq=1 bits={"1" * 40} adc=400,400,400{field_}'


@pytest.mark.parametrize('wake, on', [(0, 1), (1, 0), (None, 1)])
def test_switch_1_is_the_wake_pin_low_and_on_with_no_wake_field(wake, on):
    wiring, axes, buttons = pw.load()
    _, row = pw.PanelReader(wiring, axes, buttons).joy(pw.parse_line(raw(wake)))
    assert row[buttons['switch_1']] == on


def test_a_line_with_the_wake_field_and_the_knob_parses():
    reading = pw.parse_line(raw(0) + ' enc=-4 encmiss=1')
    assert (reading.wake, reading.enc, reading.enc_missed) == (0, -4, 1)


def test_two_switches_on_the_wake_pin_are_refused():
    data = yaml.safe_load((gp.GAMEPAD_DIR / 'panel.yaml').read_text(encoding='utf-8'))
    data['wiring']['buttons']['switch_2'] = 'WAKE'
    with pytest.raises(pw.WiringError, match='WAKE is also'):
        pw.from_dict(data)


def test_every_light_the_user_named_has_an_output_of_its_own():
    """All but the help light, which the panel does not have (s22)."""
    wiring = pw.load()[0]
    named = set(su.LIGHT_NAMES) | {'head', 'mode'} | set(LIT_BUTTONS.values())
    assert set(wiring.lights) == named
    assert su.HELP_LIGHT not in wiring.lights
    assert len(set(wiring.lights.values())) == len(named)
    assert not set(UNLIT_BUTTONS) & set(wiring.lights)
    assert wiring.outputs == 24


def test_the_lights_are_on_the_outputs_measured():
    wiring = pw.load()[0]
    names = [f'OR{1 + i // 8}.Q{"ABCDEFGH"[i % 8]}' for i in range(wiring.outputs)]
    placed = {names[spot]: light for light, spot in wiring.lights.items()}
    assert placed == MEASURED_LIGHTS


def test_the_lights_line_puts_each_pattern_on_its_output():
    wiring = pw.load()[0]
    line = pw.lights_line(wiring, {'A': su.ON, 'B': su.SLOW, 'J': su.FAST,
                                   'big': su.BLINK, 'not_a_light': su.ON})
    assert re.fullmatch(r'LIGHTS out=[01sbf]{24}\n', line)
    out = line.split('=')[1].strip()
    assert out[wiring.lights['A']] == '1' and out[wiring.lights['B']] == 's'
    assert out[wiring.lights['J']] == 'f' and out[wiring.lights['big']] == 'b'
    assert out.count('0') == 20


def test_a_light_on_an_output_twice_or_named_for_nothing_is_refused():
    data = yaml.safe_load((gp.GAMEPAD_DIR / 'panel.yaml').read_text(encoding='utf-8'))
    data['wiring']['outputs']['lights']['B'] = 'OR1.QA'
    data['wiring']['outputs']['lights']['spaceship'] = 'OR3.QH'
    with pytest.raises(pw.WiringError) as error:
        pw.from_dict(data)
    assert 'OR1.QA is also' in str(error.value)
    assert 'spaceship: not a status light' in str(error.value)


# --- the lighting director: switch 4 -------------------------------------------------------------

def light_settings():
    return LightSettings(host='h', secrets=Path('/none'),
                         strips=(Strip('ceiling', 'Ceiling', 1), Strip('floor', 'Floor', 3)))


def test_lights_off_is_every_strip_dark_and_on_shows_what_was_asked():
    sent = []
    director = LightingDirector(light_settings(), sent.append)
    red = model.Lighting(all=model.StripLighting(color=(255, 0, 0), brightness=1.0))
    director.mission_opened(type('M', (), {'lighting': red})())
    director.set_enabled(False)
    assert [r.brightness for r in sent[-1]] == [0.0, 0.0]
    director.test(red)                        # TEST LIGHTS too
    assert [r.brightness for r in sent[-1]] == [0.0, 0.0]
    director.set_enabled(True)
    assert [(r.rgb, r.brightness) for r in sent[-1]] == [((255, 0, 0), 1.0)] * 2


def test_lights_switched_before_anything_was_asked_send_nothing():
    sent = []
    director = LightingDirector(light_settings(), sent.append)
    director.set_enabled(False)
    director.set_enabled(True)
    assert sent == []


# --- the page in CONTROLS -------------------------------------------------------------------------

@pytest.fixture
def scheme(contract):
    return sch.load(sch.DEFAULT_SCHEME, contract=contract)


@pytest.fixture
def ctrl(qapp, contract, scheme):
    made = cp.ControlPanel(contract, scheme)
    made.set_mode('HEAD')
    made.asked = []
    made.mode_requested.connect(made.asked.append)
    return made


def test_startup_switches_is_last_in_the_list_under_a_line(ctrl):
    box = ctrl.mode_box
    last = box.count() - 1
    assert box.itemData(last) == cp.STARTUP_PAGE
    assert box.itemText(last) == sp.PAGE_TITLE
    assert box.itemData(last - 1) is None          # the separator


def test_picking_it_shows_the_page_and_asks_the_arm_nothing(ctrl):
    ctrl._on_mode_picked(ctrl.mode_box.findData(cp.STARTUP_PAGE))
    assert ctrl.showing_startup and ctrl.asked == []
    assert ctrl.scroll.isHidden() and not ctrl.startup_scroll.isHidden()
    assert ctrl.mode_box.currentData() == cp.STARTUP_PAGE


def test_the_arms_own_mode_brings_the_controls_back_asking_nothing(ctrl):
    ctrl.show_startup(True)
    ctrl._on_mode_picked(ctrl.mode_box.findData('HEAD'))
    assert not ctrl.showing_startup and ctrl.asked == []
    assert not ctrl.scroll.isHidden() and ctrl.startup_scroll.isHidden()
    assert ctrl.mode_box.currentData() == 'HEAD'


def test_another_mode_brings_the_controls_back_and_asks_for_it(ctrl):
    ctrl.show_startup(True)
    ctrl._on_mode_picked(ctrl.mode_box.findData('JOINT_EDIT'))
    assert not ctrl.showing_startup and ctrl.asked == ['JOINT_EDIT']


def test_the_arm_changing_mode_leaves_the_page_where_it_is(ctrl):
    ctrl.show_startup(True)
    ctrl.set_mode('JOINT_EDIT')
    assert ctrl.showing_startup and ctrl.mode_box.currentData() == cp.STARTUP_PAGE
    assert ctrl.mode == 'JOINT_EDIT'


def test_folding_and_unfolding_keeps_the_page(ctrl):
    ctrl.show_startup(True)
    ctrl.set_collapsed(True)
    assert ctrl.startup_scroll.isHidden() and ctrl.scroll.isHidden()
    ctrl.set_collapsed(False)
    assert not ctrl.startup_scroll.isHidden() and ctrl.scroll.isHidden()


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def show(page, effective=None, live=False, in_charge=False, first=False, lights=None,
         busy=False):
    page.show_state(effective or {1: None, 2: None, 3: True, 4: True, 5: False, 6: None},
                    live, in_charge, first, lights or {}, arm_busy=busy)


def test_only_the_screens_own_switches_are_on_the_page(qapp):
    """1, 2 and 6, and their lights F and J, are the panel's alone (the
    user, 2026-11-18)."""
    page = sp.StartupPage()
    show(page)
    assert set(page.switch_buttons) == {3, 4, 5}
    assert all(b.isEnabled() for b in page.switch_buttons.values())
    assert set(page.lights) == {'A', 'B', 'C', 'D', 'E', 'G', 'H', 'I'}
    assert page.charge_label.text() == sp.NO_PANEL_TEXT


def test_with_the_panel_in_charge_none_can_be_moved(qapp):
    page = sp.StartupPage()
    show(page, {1: True, 2: True, 3: False, 4: True, 5: True, 6: True}, live=True,
         in_charge=True)
    assert not any(b.isEnabled() for b in page.switch_buttons.values())
    assert page.notes[3].text() == sp.SET_BY_PANEL_TEXT
    assert page.switch_buttons[3].text() == sp.OFF_TEXT
    assert page.charge_label.text() == sp.PANEL_IN_CHARGE_TEXT


def test_switch_5_waits_while_the_arm_is_busy(qapp):
    page = sp.StartupPage()
    show(page, busy=True)
    assert not page.switch_buttons[5].isEnabled()
    assert page.notes[5].text() == sp.ARM_BUSY_TEXT


def test_a_click_asks_for_the_other_position_and_moves_nothing(qapp):
    page = sp.StartupPage()
    show(page)
    asked = []
    page.switch_flipped.connect(lambda n, on: asked.append((n, on)))
    page.flip(3)
    page.flip(5)
    assert asked == [(3, False), (5, True)]
    assert page.position(3) is True


def test_the_box_moves_only_when_told(qapp):
    page = sp.StartupPage()
    show(page)
    asked = []
    page.screen_first_requested.connect(asked.append)
    page.screen_first_box.click()
    assert asked == [True] and not page.screen_first_box.isChecked()
    show(page, first=True)
    assert page.screen_first_box.isChecked()
    assert page.charge_label.text() == sp.SCREEN_IN_CHARGE_TEXT


def test_the_lights_blink_at_their_rates(qapp):
    clock = Clock()
    page = sp.StartupPage(clock=clock)
    show(page, lights={'A': su.ON, 'B': su.SLOW, 'C': su.FAST, 'G': su.BLINK})
    a, b, c, g = (page.lights[n] for n in 'ABCG')
    seen = {n: set() for n in 'ABCG'}
    for i in range(40):
        clock.now = i * 0.05
        for n, light in zip('ABCG', (a, b, c, g)):
            seen[n].add(light.lit)
    assert seen['A'] == {True} and all(seen[n] == {True, False} for n in 'BCG')
    assert not page.lights['D'].lit


# --- joined to the station --------------------------------------------------------------------------

class Station:
    """A shell with two real cameras, a simulation view, a drawing on each
    of the three sides, a lighting director, and the link, its requests
    caught."""

    def __init__(self, contract, layout, monkeypatch, tmp_path):
        cameras = (reg.Camera(id='cam_a', label='A'), reg.Camera(id='cam_b', label='B'),
                   reg.Camera(id='radar', label='Radar', source=reg.SOURCE_RENDER),
                   reg.Camera(id='sim_a', label='Sim', group=reg.GROUP_SIMULATION),
                   reg.Camera(id='sim_radar', label='Sim radar', source=reg.SOURCE_RENDER,
                              group=reg.GROUP_SIMULATION),
                   reg.Camera(id='lidar', label='Lidar', source=reg.SOURCE_RENDER,
                              group=reg.GROUP_LIDAR))
        self.closed = []
        self.shell = ShellController(
            contract=contract, scheme=sch.load(sch.DEFAULT_SCHEME, contract=contract),
            cameras=cameras, on_closed=lambda: self.closed.append(True))
        self.panel = self.shell.ops_view.control_panel
        self.panel.set_mode('HEAD')
        self.sent = []
        self.lighting = LightingDirector(light_settings(), self.sent.append)
        self.lighting.station_started()
        self.ctl = open_controller(layout)
        # Where the real arm is, as the bridge's at_rest would say.
        self.rest = None
        # One clock for the panel's lines and the link's ticks.
        self.now = 0.0
        self.link = StartupLink(self.ctl, self.shell, lighting=self.lighting,
                                at_rest=lambda tolerance_rad: self.rest,
                                clock=lambda: self.now)
        self.link.save_screen_first = lambda on: su.save_screen_first(on, tmp_path)
        self.buttons = layout.buttons
        self.screen_asked, self.power_asked = [], []
        self.panel.screen_requested.connect(self.screen_asked.append)
        self.panel.arm_power_requested.connect(self.power_asked.append)
        self.ctl.start()

    def joy(self, *held):
        row = [0] * (max(self.buttons.values()) + 1)
        for name in held:
            row[self.buttons[name]] = 1
        self.now += 0.02
        self.ctl.panel_joy(row, self.now)

    def held(self, *held):
        """A line, and the same line once the hold has passed."""
        self.joy(*held)
        self.now += HOLD
        self.joy(*held)

    def settle(self):
        """Time enough for a switch 3-5 to settle, and a tick to act on it."""
        self.now += SETTLE
        self.link.tick()

    def arm(self, state):
        self.panel.set_arm_power(state)
        self.ctl.arm_reported(state)

    def tile(self, camera_id):
        return self.shell.cameras_view.panel.tile(camera_id)


@pytest.fixture
def station(qapp, contract, layout, monkeypatch, tmp_path):
    return Station(contract, layout, monkeypatch, tmp_path)


ALL_TILES = ('cam_a', 'cam_b', 'radar', 'sim_a', 'sim_radar', 'lidar')


def test_the_screens_feed_switch_blanks_every_view(station):
    """The real cameras, the SIMULATION and LIDAR sides, and the drawings
    (the user, 2026-12-01: "turn those other views off as well")."""
    page = station.panel.startup_page
    page.flip(su.CAMERA_FEED)
    station.settle()
    for camera_id in ALL_TILES:
        assert station.tile(camera_id).state == FEED_OFF_TEXT, camera_id
    assert page.position(su.CAMERA_FEED) is False
    page.flip(su.CAMERA_FEED)
    station.settle()
    for camera_id in ALL_TILES:
        assert station.tile(camera_id).state != FEED_OFF_TEXT, camera_id


def test_a_picture_arriving_with_the_feed_off_is_not_shown(station):
    from PyQt5.QtGui import QImage
    panel = station.shell.cameras_view.panel
    station.panel.startup_page.flip(su.CAMERA_FEED)
    station.settle()
    picture = QImage(8, 8, QImage.Format_RGB888)
    for camera_id in ALL_TILES:
        panel.set_frame(camera_id, picture)
        assert not station.tile(camera_id).has_picture, camera_id
    assert not panel.real_feed_shown()
    station.panel.startup_page.flip(su.CAMERA_FEED)
    station.settle()
    for camera_id in ALL_TILES:
        panel.set_frame(camera_id, picture)
        assert station.tile(camera_id).has_picture, camera_id
    assert panel.real_feed_shown()


def test_light_g_still_asks_for_a_real_cameras_picture(station):
    """Switch 3 blanks every view, but light G stays the real cameras'
    answer: a simulation picture alone is not the camera feed arriving."""
    from PyQt5.QtGui import QImage
    panel = station.shell.cameras_view.panel
    picture = QImage(8, 8, QImage.Format_RGB888)
    for camera_id in ('radar', 'sim_a', 'sim_radar', 'lidar'):
        panel.set_frame(camera_id, picture)
    assert not panel.real_feed_shown()
    panel.set_frame('cam_b', picture)
    assert panel.real_feed_shown()


def test_the_screens_lights_switch_puts_the_room_dark_and_back(station):
    station.panel.startup_page.flip(su.LIGHTS)
    station.settle()
    assert [r.brightness for r in station.sent[-1]] == [0.0, 0.0]
    station.panel.startup_page.flip(su.LIGHTS)
    station.settle()
    assert all(r.brightness > 0 for r in station.sent[-1])


def test_the_screens_lights_switch_clicked_fast_flashes_nothing(station):
    """The screen's switch settles as the panel's does (s15)."""
    sent = len(station.sent)
    for _ in range(9):
        station.panel.startup_page.flip(su.LIGHTS)
        station.now += 0.15
        station.link.tick()
    assert len(station.sent) == sent
    station.settle()
    assert [r.brightness for r in station.sent[-1]] == [0.0, 0.0]
    assert len(station.sent) == sent + 1


def test_the_screens_arm_switch_asks_switch_to_real_arms_question(station, monkeypatch):
    asked = []
    station.shell.ops_view.confirm_screen = lambda to_screen: asked.append(to_screen) or True
    station.arm(arm.ON_SCREEN)
    station.panel.startup_page.flip(su.REAL_ARM)
    station.settle()
    assert asked == [False] and station.screen_asked == [False]


def test_the_screens_arm_switch_said_no_to_moves_nothing(station):
    station.shell.ops_view.confirm_screen = lambda to_screen: False
    station.arm(arm.ON_SCREEN)
    station.panel.startup_page.flip(su.REAL_ARM)
    assert station.screen_asked == []
    assert station.panel.startup_page.position(su.REAL_ARM) is False


def test_the_screens_arm_switch_turns_an_off_arm_on_after_its_question(station, monkeypatch):
    monkeypatch.setattr(station.panel, '_confirm_arm_power', lambda on: True)
    station.arm(arm.OFF)
    station.panel.startup_page.flip(su.REAL_ARM)
    station.settle()
    assert station.power_asked == [True]


def test_to_the_screen_asks_the_pin_and_the_warning(station, monkeypatch):
    pins = []
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: pins.append(what) or True)
    station.shell.ops_view.confirm_screen = lambda to_screen: True
    station.arm(arm.ON_SCREEN)
    station.panel.startup_page.flip(su.REAL_ARM)
    station.settle()
    station.arm(arm.ON)
    station.panel.startup_page.flip(su.REAL_ARM)
    station.settle()
    assert pins == ['switch to the simulation'] and station.screen_asked == [False, True]


def test_the_panels_switch_2_off_shuts_down_with_no_pin(station, monkeypatch):
    def no_pin(parent, what):
        raise AssertionError(f'asked the PIN to {what}')
    monkeypatch.setattr(pin_dialog, 'require', no_pin)
    station.joy(*ALL_ON)
    station.held(*[n for n in ALL_ON if n != 'switch_2'])
    # Nothing on this shell reports power, so SHUT DOWN finishes at once.
    assert station.closed == [True]


def test_a_switchs_shut_down_leaves_the_file_for_the_keeper(station, tmp_path):
    """So panel_keeper opens the station again if both switches are on by
    the time it has closed (control-panel.md s15)."""
    station.shell.closed_by_switch_file = tmp_path / 'closed_by_switch'
    station.joy(*ALL_ON)
    station.held(*[n for n in ALL_ON if n != 'switch_2'])
    assert station.closed == [True]
    assert station.shell.closed_by_switch_file.exists()


def test_a_flick_shorter_than_the_hold_closes_nothing(station):
    station.joy(*ALL_ON)
    station.joy(*[n for n in ALL_ON if n != 'switch_2'])
    station.now += HOLD - 0.1
    station.joy(*[n for n in ALL_ON if n != 'switch_2'])
    station.joy(*ALL_ON)
    station.now += 10
    station.joy(*ALL_ON)
    assert station.closed == []


def test_the_panels_switch_5_asks_no_question(station, monkeypatch):
    station.shell.ops_view.confirm_screen = lambda to_screen: pytest.fail('asked')
    station.arm(arm.ON_SCREEN)
    station.joy(*ALL_ON)
    station.now += SETTLE
    station.joy(*ALL_ON)
    assert station.screen_asked == [False]


def test_putting_the_screen_in_charge_asks_the_pin_and_is_kept(station, monkeypatch, tmp_path):
    pins = []
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: pins.append(what) or True)
    station.joy(*ALL_ON)
    assert station.ctl.switches.panel_in_charge
    station.panel.startup_page.screen_first_box.click()
    assert pins == [SCREEN_FIRST_PIN]
    assert not station.ctl.switches.panel_in_charge
    assert su.read_screen_first(tmp_path) is True


def test_handing_back_lists_what_will_change(station, monkeypatch, tmp_path):
    station.joy(*ALL_ON)
    station.panel.startup_page.screen_first_box.click()
    station.panel.startup_page.flip(su.CAMERA_FEED)
    texts = []
    station.link.confirm_handover = lambda text: texts.append(text) or False
    station.panel.startup_page.screen_first_box.click()
    assert len(texts) == 1 and '3 CAMERA FEED: ON' in texts[0]
    assert station.ctl.switches.screen_first        # said no: still the screen's
    station.link.confirm_handover = lambda text: True
    station.panel.startup_page.screen_first_box.click()
    assert station.ctl.switches.panel_in_charge
    assert station.tile('cam_a').state != FEED_OFF_TEXT
    assert su.read_screen_first(tmp_path) is False


def test_the_kept_choice_reads_on_only_for_on(tmp_path):
    assert su.read_screen_first(tmp_path) is False
    su.save_screen_first(True, tmp_path)
    assert su.read_screen_first(tmp_path) is True
    su.screen_first_file(tmp_path).write_text('yes\n', encoding='utf-8')
    assert su.read_screen_first(tmp_path) is False


def test_the_page_draws_the_stations_lights(station):
    station.ctl.set_fact('halted', True)
    station.ctl.set_fact('station_ready', True)
    lights = station.panel.startup_page.lights
    assert lights['E'].pattern == su.ON
    assert lights['G'].pattern == su.BLINK        # no picture yet
    assert station.ctl.lights()['F'] == su.ON     # on the panel, not the page


def test_the_handover_box_is_a_question_with_no_as_its_default(station, monkeypatch):
    seen = []
    monkeypatch.setattr(QMessageBox, 'question',
                        lambda *a: seen.append(a) or QMessageBox.No)
    assert station.link.confirm_handover('x') is False
    assert seen[0][-1] == QMessageBox.No


# --- the station's own wiring ------------------------------------------------------------------------

def test_the_station_joins_it_before_ros_comes_up_and_starts_it_after():
    source = APP.read_text(encoding='utf-8')
    start = re.search(r'^\s*bridge\.start\(\)$', source, re.M).start()
    joined = re.findall(r'^\s*startup_link\.connect_bridge\(bridge\)$', source, re.M)
    started = list(re.finditer(r'^\s*startup_controller\.start\(\)$', source, re.M))
    assert len(joined) == 1 and len(started) == 1
    assert source.index('startup_link.connect_bridge(bridge)') < start < started[0].start()
    assert len(re.findall(r'^\s*joy_timer\.timeout\.connect\(startup_link\.tick\)$',
                          source, re.M)) == 1


# --- the lights to the panel: never too fast, the same on both ends ---------------------------------

SENDER = WS / 'scripts' / 'panel_sender.py'


@pytest.fixture
def sender(monkeypatch):
    """scripts/panel_sender.py, imported with its hardware stubbed out, as
    test_panel.py does."""
    import importlib.util
    import sys
    import types
    rpi = types.ModuleType('RPi')
    rpi.GPIO = types.ModuleType('RPi.GPIO')
    monkeypatch.setitem(sys.modules, 'RPi', rpi)
    monkeypatch.setitem(sys.modules, 'RPi.GPIO', rpi.GPIO)
    monkeypatch.setitem(sys.modules, 'smbus', types.ModuleType('smbus'))
    spec = importlib.util.spec_from_file_location('panel_sender_d072', SENDER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_no_light_flashes_three_times_a_second_or_more():
    """These lights face children: three flashes a second and more can
    trigger seizures (WCAG), and the room's strips refuse under 0.5 s."""
    for pattern, period in su.BLINK_PERIOD_S.items():
        assert 1 / period < su.MOST_FLASHES_PER_S, pattern


def test_the_pi_blinks_at_the_stations_rates(sender):
    chars = {pw.PATTERN_CHARS[p]: s for p, s in su.BLINK_PERIOD_S.items()}
    assert sender.BLINK_PERIOD_S == chars


def test_the_pi_reads_exactly_the_line_the_station_writes(sender):
    wiring = pw.load()[0]
    line = pw.lights_line(wiring, {'A': su.ON, 'C': su.FAST, 'G': su.SLOW, 'big': su.BLINK})
    pattern = sender.lights_from(line, wiring.outputs)
    assert pattern == line.split('=')[1].strip()
    assert sender.lights_from(line, wiring.outputs - 8) is None   # not this panel's
    assert sender.lights_from('ENCODER a=25 b=26', wiring.outputs) is None


def test_the_pi_blinks_every_light_from_one_clock(sender):
    t = 0.1
    assert sender.levels('01sbf', t) == [0, 1, 1, 1, 1]
    assert sender.levels('01sbf', 0.3) == [0, 1, 1, 1, 0]          # fast's off half
    assert sender.levels('01sbf', 1.7) == [0, 1, 0, 0, 1]          # slow and blink off


def test_the_first_bit_clocked_in_is_the_last_chips_qh(sender):
    bits = list(range(24))
    assert sender.shift_order(bits)[0] == 23 and sender.shift_order(bits)[-1] == 0


CHECKER = WS / 'scripts' / 'panel_output_check.py'


def test_the_light_checker_writes_each_output_as_the_sender_does(sender):
    """scripts/panel_output_check.py says a light that comes on in it comes on
    for the station too: the same pins, edges and order for every output, and
    its names count the way the station's wiring does."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('panel_output_check', CHECKER)
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    # One stub RPi.GPIO serves both modules: record each write in turn.
    assert checker.GPIO is sender.GPIO
    calls = []
    sender.GPIO.output = lambda pin, value: calls.append((pin, value))
    wiring = pw.load()[0]
    names = checker.output_names(wiring.outputs)
    chain = [f'OR{n}' for n in range(1, 1 + wiring.outputs // 8)]
    for i, name in enumerate(names):
        bits = checker.one_hot(wiring.outputs, i)
        sender.write_outputs(bits)
        sent = calls[:]
        del calls[:]
        checker.write_outputs(bits)
        checked = calls[:]
        del calls[:]
        assert checked == sent and len(sent) == 3 * wiring.outputs + 2, name
        match = pw.OUT_PIN_RE.match(name)
        assert chain.index(match.group(1)) * 8 + pw.OUT_LETTERS.index(match.group(2)) == i
    assert (checker.DATA, checker.CLOCK, checker.LATCH, checker.ENABLE) == (
        sender.OUT_DATA, sender.OUT_CLOCK, sender.OUT_LATCH, sender.OUT_ENABLE)
    assert names[0] == 'OR1.QA' and names[-1] == f'OR{len(chain)}.QH'


def test_with_no_station_the_pi_blinks_light_a_alone(sender):
    wiring = pw.load()[0]
    own = sender.own_pattern(wiring.outputs, wiring.lights['A'])
    assert own[wiring.lights['A']] == 'b' and own.count('0') == wiring.outputs - 1
    assert sender.own_pattern(8, None) == '0' * 8


def test_a_wake_on_lan_packet_is_six_ffs_and_the_mac_sixteen_times(sender):
    packet = sender.magic_packet('54:bf:64:7e:ef:88')
    assert len(packet) == 102 and packet[:6] == b'\xff' * 6
    assert packet[6:12] == bytes.fromhex('54bf647eef88') and packet[-6:] == packet[6:12]
    with pytest.raises(ValueError):
        sender.magic_packet('54:bf:64')


IP_ADDR = (
    '1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever preferred_lft forever\n'
    '2: eth0    inet 192.168.0.73/24 brd 192.168.0.255 scope global noprefixroute eth0\\'
    '       valid_lft forever preferred_lft forever\n')


def test_a_wake_goes_to_the_cables_broadcast_then_the_limited_one(sender):
    """The panel's Pi, `ip -4 -o addr` on its direct cable (2026-12-01)."""
    assert sender.broadcast_addresses(IP_ADDR) == ['192.168.0.255', '255.255.255.255']
    assert sender.broadcast_addresses('') == ['255.255.255.255']


class FakeUdp:
    """A socket that refuses the addresses in `refused`, as the Pi with no
    default route refuses 255.255.255.255."""

    def __init__(self, refused):
        self.refused, self.sent = refused, []

    def __call__(self, *args):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def setsockopt(self, *args):
        pass

    def sendto(self, data, where):
        if where[0] in self.refused:
            raise OSError(101, 'Network is unreachable')
        self.sent.append(where)


def test_a_wake_one_address_refuses_still_goes_by_the_others(sender, monkeypatch):
    udp = FakeUdp({'255.255.255.255'})
    monkeypatch.setattr(sender.socket, 'socket', udp)
    went = sender.send_wake('54:bf:64:7e:ef:88', ['192.168.0.255', '255.255.255.255'])
    assert went == ['192.168.0.255'] and udp.sent == [('192.168.0.255', 9)]


def test_a_wake_no_address_takes_says_so(sender, monkeypatch):
    monkeypatch.setattr(sender.socket, 'socket', FakeUdp({'255.255.255.255'}))
    with pytest.raises(OSError, match='unreachable'):
        sender.send_wake('54:bf:64:7e:ef:88', ['255.255.255.255'])


def test_the_pis_wake_field_is_what_the_station_parses(sender):
    line = sender.format_line(7, [1] * 40, [400, 400, 400], wake=0)
    reading = pw.parse_line(line)
    assert reading is not None and reading.wake == 0
    assert pw.parse_line(sender.format_line(7, [1] * 40, [400, 400, 400])).wake is None


def test_switch_1_counts_once_it_has_held(sender):
    s = sender.Settled(1, 0.5)
    assert s.update(0, 0.0) == 1 and s.update(0, 0.4) == 1
    assert s.update(0, 0.6) == 0
    assert s.update(1, 0.7) == 0 and s.update(0, 0.8) == 0     # a bounce


def test_the_pi_halts_once_the_station_computer_has_gone(sender):
    p = sender.PowerDown(grace_s=20, wait_s=900)
    assert not p.step(0, True, True, 0)
    assert not p.step(1, False, True, 0)            # off: SHUT DOWN under way
    assert not p.step(60, False, False, 1)          # its link gone, one ping missed
    assert p.step(65, False, False, sender.PINGS_GONE)


def test_the_pi_found_off_with_nobody_connected_halts_after_its_grace(sender):
    p = sender.PowerDown(grace_s=20, wait_s=900)
    assert not p.step(0, False, False, 0) and not p.step(19, False, False, 0)
    assert p.step(20, False, False, 0)


def test_the_pi_waits_no_longer_than_its_limit_for_a_computer_that_stays(sender):
    p = sender.PowerDown(grace_s=20, wait_s=900)
    p.step(0, True, True, 0)
    assert not p.step(10, False, True, 0) and not p.step(800, False, False, 0)
    assert p.step(910, False, False, 0)


def test_switch_1_back_on_cancels_the_halt(sender):
    p = sender.PowerDown(grace_s=20, wait_s=900)
    p.step(0, False, False, 0)
    assert not p.step(10, True, False, 0)
    assert not p.step(25, False, False, 0)           # the wait starts again
    assert not p.step(44, False, False, 0)
    assert p.step(45, False, False, 0)


def test_the_pis_asked_field_is_what_the_station_parses(sender):
    line = sender.format_line(7, [1] * 40, [400, 400, 400], wake=1, asked=True)
    assert ' wake=1 asked=1' in line
    reading = pw.parse_line(line)
    assert reading is not None and (reading.wake, reading.asked) == (1, 1)
    assert pw.parse_line(sender.format_line(7, [1] * 40, [400] * 3, wake=0)).asked is None


def test_asked_from_switch_1_on_with_nobody_until_a_computer_sees_it_on(sender):
    """control-panel.md s15: the turn to off a booting computer never saw."""
    a = sender.Asked(for_s=300, seen_s=2)
    assert not a.update(0, False, False)
    assert a.update(1, True, False)               # on, nobody to see it
    assert a.update(30, False, False)             # off again while it boots
    assert a.update(90, False, True)              # it connects: still said
    assert a.update(95, False, True)
    assert not a.update(96, False, False)         # it read it for 6 s, and went


def test_asked_goes_once_a_connected_computer_sees_switch_1_on(sender):
    a = sender.Asked(for_s=300, seen_s=2)
    a.update(0, True, False)
    assert not a.update(40, True, True)
    assert not a.update(41, False, True)          # its own turn to off now
    assert not a.update(42, False, False)


def test_asked_outlives_a_connection_too_short_to_read_it(sender):
    """The OptiPlex's link dropped four times in 32 s as it booted (s14)."""
    a = sender.Asked(for_s=300, seen_s=2)
    a.update(0, True, False)
    a.update(10, False, False)
    a.update(60, False, True)
    assert a.update(61, False, False)


def test_asked_lapses_when_no_computer_comes(sender):
    a = sender.Asked(for_s=300, seen_s=2)
    a.update(0, True, False)
    assert a.update(299, False, False)
    assert not a.update(300, False, False)


def test_the_pi_waits_for_a_computer_it_woke_before_halting(sender):
    """Switch 1 on and off while the computer boots: halting then would
    leave it on, with nobody to tell it switch 1 is off (s15)."""
    p = sender.PowerDown(grace_s=20, wait_s=900)
    assert not p.step(0, True, False, 0, expecting=True)
    assert not p.step(10, False, False, 0, expecting=True)
    assert not p.step(200, False, False, 5, expecting=True)
    assert not p.step(310, False, False, 0, expecting=False)     # asked lapsed
    assert p.step(330, False, False, 0, expecting=False)          # its grace


def test_the_pi_halts_once_the_woken_computer_has_come_and_gone(sender):
    p = sender.PowerDown(grace_s=20, wait_s=900)
    p.step(0, True, False, 0, expecting=True)
    p.step(10, False, False, 0, expecting=True)
    assert not p.step(90, False, True, 0, expecting=True)         # connected
    assert not p.step(100, False, False, 1, expecting=False)      # gone
    assert p.step(105, False, False, sender.PINGS_GONE, expecting=False)


def test_the_sender_tells_and_waits_by_the_same_asked(sender):
    source = SENDER.read_text(encoding='utf-8')
    assert 'asked_now = asked.update(now, switch_on, client is not None)' in source
    assert 'expecting=asked_now' in source
    assert 'said = None if wake is None else asked_now' in source


HALT_WAKE = WS / 'scripts' / 'panel-halt-wake'


@pytest.mark.parametrize('action, level, rebooted', [
    ('halt', 0, True), ('poweroff', 0, True), ('halt', 1, False),
    ('reboot', 0, False), ('kexec', 0, False)])
def test_the_pi_reboots_rather_than_halt_with_switch_1_on(tmp_path, action, level, rebooted):
    """A Pi halted with switch 1 on stays dark (measured, s15): the hook
    makes the halt a reboot, and leaves every other ending alone."""
    import subprocess
    gpio = tmp_path / 'raspi-gpio'
    gpio.write_text(f'#!/bin/sh\necho "GPIO 3: level={level} fsel=4 alt=0 func=SCL1"\n')
    gpio.chmod(0o755)
    trigger = tmp_path / 'sysrq-trigger'
    done = subprocess.run(['sh', str(HALT_WAKE), action], capture_output=True, text=True,
                          env={'PANEL_GPIO_READ': str(gpio), 'PANEL_SYSRQ_TRIGGER': str(trigger)})
    assert done.returncode == 0 and done.stderr == ''
    assert (trigger.read_text() if trigger.exists() else '') == ('b\n' if rebooted else '')


def test_the_halt_hook_does_nothing_without_raspi_gpio(tmp_path):
    import subprocess
    trigger = tmp_path / 'sysrq-trigger'
    done = subprocess.run(['sh', str(HALT_WAKE), 'halt'], capture_output=True, text=True,
                          env={'PANEL_GPIO_READ': str(tmp_path / 'none'),
                               'PANEL_SYSRQ_TRIGGER': str(trigger)})
    assert done.returncode == 0 and not trigger.exists()


def test_the_halt_hook_is_executable_and_reads_the_pis_own_paths():
    import os
    assert os.access(HALT_WAKE, os.X_OK)
    text = HALT_WAKE.read_text(encoding='utf-8')
    assert 'read_gpio=${PANEL_GPIO_READ:-/usr/bin/raspi-gpio}' in text
    assert 'trigger=${PANEL_SYSRQ_TRIGGER:-/proc/sysrq-trigger}' in text


def test_halting_needs_switch_1(sender, monkeypatch):
    import sys
    monkeypatch.setattr(sys, 'argv', ['panel_sender', '--halt'])
    with pytest.raises(SystemExit):
        sender.main()


# --- the driver: the GUI's lights, or its own -------------------------------------------------

from arm_station.panel import link            # noqa: E402
from arm_station.panel import outputs as po   # noqa: E402


@pytest.fixture
def out(layout):
    wiring, _, buttons = pw.load()
    return po.LightsOut(wiring, buttons), wiring, buttons


def press(buttons, *names):
    row = [0] * (max(buttons.values()) + 1)
    for name in names:
        row[buttons[name]] = 1
    return row


def chars(line, wiring):
    return line.decode('ascii').split('=')[1].strip()


def test_before_the_gui_the_driver_shows_a_on_and_waiting_switches_blinking(out):
    lo, wiring, buttons = out
    lo.panel_buttons(press(buttons, 'switch_1', 'switch_2', 'switch_4', 'switch_6'))
    c = chars(lo.take(0.0), wiring)
    at = wiring.lights
    assert (c[at['A']], c[at['F']], c[at['G']], c[at['H']], c[at['J']]) == ('1', 'b', '0', 'b', '1')


def test_the_guis_lights_win_while_it_publishes_and_not_after(out):
    lo, wiring, buttons = out
    lo.panel_buttons(press(buttons, 'switch_1', 'switch_2'))
    lo.gui_lights({'A': su.ON, 'F': su.ON, 'E': su.ON})
    c = chars(lo.take(0.0), wiring)
    assert c[wiring.lights['F']] == '1' and c[wiring.lights['E']] == '1'
    lo.gui_lights(None)
    c = chars(lo.take(1.0), wiring)
    assert c[wiring.lights['F']] == 'b' and c[wiring.lights['E']] == '0'


def test_switch_1_turned_off_blinks_a_on_the_drivers_own(out):
    lo, wiring, buttons = out
    lo.panel_buttons(press(buttons, 'switch_1'))
    lo.panel_buttons(press(buttons))
    assert chars(lo.take(0.0), wiring)[wiring.lights['A']] == 'b'


def test_a_line_goes_on_a_change_and_twice_a_second_otherwise(out):
    lo, wiring, buttons = out
    assert lo.take(0.0)
    assert lo.take(0.1) == b'' and lo.take(0.4) == b''
    assert lo.take(0.0 + po.RESEND_S)
    lo.gui_lights({'E': su.ON})
    assert lo.take(0.6)
    lo.restart()
    assert lo.take(0.61)


def test_a_message_reads_back_as_the_guis_words():
    assert po.from_message(['A', 'C', 'Z'], [1, 4, 99]) == {'A': su.ON, 'C': su.FAST, 'Z': su.OFF}


def test_the_codes_are_the_messages_own():
    from arm_interfaces.msg import PanelLights
    for word, code in su.PATTERN_CODES.items():
        assert getattr(PanelLights, word.upper()) == code


def test_the_link_sends_what_outgoing_gives_it():
    import socket
    import threading
    server = socket.socket()
    server.bind(('127.0.0.1', 0))
    server.listen(1)
    heard = []

    def run():
        conn, _ = server.accept()
        with conn:
            conn.settimeout(2.0)
            conn.sendall(b'RAW seq=1 bits=1 adc=-\n')
            data = b''
            while b'LIGHTS' not in data:
                data += conn.recv(100)
            heard.append(data)
        server.close()
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    tries = []
    link.run('127.0.0.1', server.getsockname()[1], lambda _: None, lambda _: None,
             lambda: len(tries) < 1, sleep=tries.append,
             outgoing=lambda: b'LIGHTS out=1\n')
    thread.join(2.0)
    assert heard == [b'LIGHTS out=1\n']


def test_the_driver_sends_the_lights_and_checks_the_gui_is_there():
    source = (Path(__file__).resolve().parents[1] / 'arm_station' / 'panel'
              / 'node.py').read_text(encoding='utf-8')
    assert 'outgoing=outgoing' in source
    assert 'node.count_publishers(startup.LIGHTS_TOPIC) == 0' in source
    assert 'SignalHandlerOptions.NO' in source


# --- panel_keeper: switches 1 and 2 on the station computer ---------------------------------------

from arm_station.panel import keeper as kp   # noqa: E402
from arm_station.panel import node as panel_node   # noqa: E402


def on(*numbers, off=()):
    return {**{n: True for n in numbers}, **{n: False for n in off}}


class Keep:
    """A Keeper on a clock: each step 0.02 s after the last, as lines come.

    And its loading screen, as node.py's process: up once asked for, down
    once ended, and taken over and ended by a station that runs.
    """

    def __init__(self):
        self.k = kp.Keeper()
        self.now = 0.0
        self.splash = False

    def step(self, switches, running, dt=0.02, **kw):
        self.now += dt
        if running:
            self.splash = False
        kw.setdefault('splash_up', self.splash)
        out = self.k.step(switches, running, now=self.now, **kw)
        if kp.SHOW_SPLASH in out:
            self.splash = True
        if kp.END_SPLASH in out:
            self.splash = False
        return out

    def held(self, switches, running, **kw):
        """A switch left where it is past the hold: both steps' actions."""
        return self.step(switches, running, **kw) + self.step(switches, running,
                                                              dt=kp.OFF_HOLD_S, **kw)


# Everything switch 1 takes down: the loading screen, the screens, the computer.
ALL_OFF = [kp.END_SPLASH, kp.MONITORS_OFF, kp.POWER_OFF]


def test_found_on_at_boot_the_screens_the_loading_screen_then_the_station():
    k = Keep()
    assert k.step(on(1, 2), running=False) == [kp.MONITORS_ON, kp.SHOW_SPLASH, kp.START_STATION]
    assert k.step(on(1, 2), running=False) == []          # once


def test_a_station_already_running_is_not_started_again():
    assert Keep().step(on(1, 2), running=True) == [kp.MONITORS_ON]


def test_switch_2_off_goes_back_to_the_loading_screen_once_the_station_has_closed():
    """The user, 2026-12-02: "when switch 2 is turned off, it just goes back
    to loading screen". The screens stay on: they are switch 1's."""
    k = Keep()
    k.step(on(1, 2), True)
    assert k.held(on(1, off=(2,)), True) == []                     # SHUT DOWN under way
    assert k.step(on(1, off=(2,)), False) == [kp.SHOW_SPLASH]
    assert k.step(on(1, off=(2,)), False) == []


def test_switch_1_alone_puts_up_the_screens_and_the_loading_screen():
    """The user, 2026-12-02: switch 1, "after it boots stuff, it also
    automatically turns on monitors and shows loading screen"."""
    k = Keep()
    assert k.held(on(1, off=(2,)), False) == [kp.MONITORS_ON, kp.SHOW_SPLASH]
    assert k.held(on(1, off=(2,)), False) == []


def test_switch_2_then_starts_the_station_and_hands_it_the_loading_screen():
    """No second loading screen: node.py gives the station this one's PID.
    The screens are asked on again, for a desktop that blanked them while
    the loading screen stood."""
    k = Keep()
    k.step(on(1, off=(2,)), False)
    assert k.step(on(1, 2), False) == [kp.MONITORS_ON, kp.START_STATION]
    assert k.step(on(1, 2), False) == []
    assert k.step(on(1, 2), True) == []


def test_a_station_closed_on_screen_is_not_started_again_by_itself():
    k = Keep()
    k.step(on(1, 2), True)
    assert k.step(on(1, 2), False) == [kp.SHOW_SPLASH]
    assert k.held(on(1, off=(2,)), False) == []
    assert k.step(on(1, 2), False) == [kp.MONITORS_ON, kp.START_STATION]


def test_switch_1_off_powers_off_once_the_station_has_closed():
    k = Keep()
    k.step(on(1, 2), True)
    assert k.held(on(2, off=(1,)), True) == []
    assert k.k.powering_off
    assert k.step(on(2, off=(1,)), False) == ALL_OFF
    assert k.step(on(2, off=(1,)), False) == []


def test_switch_1_off_with_no_station_takes_everything_down_at_once():
    k = Keep()
    k.step(on(1, off=(2,)), False)
    assert k.splash
    assert k.held(on(off=(1, 2)), False) == ALL_OFF
    assert not k.splash
    assert k.held(on(off=(1, 2)), False) == []


def test_switch_1_on_again_in_time_powers_nothing_off():
    k = Keep()
    k.step(on(1, 2), True)
    assert k.held(on(2, off=(1,)), True) == []
    assert k.k.powering_off
    k.step(on(1, 2), True)
    assert not k.k.powering_off
    assert k.step(on(1, 2), False) == [kp.SHOW_SPLASH]       # closed on the screen


def test_switch_1_first_seen_off_powers_nothing_off():
    """The maintenance route: a computer started by its own button."""
    k = Keep()
    assert k.held(on(off=(1, 2)), False) == []
    assert k.step(on(off=(1, 2)), False) == []


def test_switch_2_turned_on_with_switch_1_off_starts_nothing():
    assert Keep().held(on(2, off=(1,)), False) == []


# --- switches flipped at any moment (control-panel.md s15) ------------------------------------

@pytest.mark.parametrize('number', [1, 2])
def test_a_flick_shorter_than_the_hold_is_no_turn(number):
    k = Keep()
    k.step(on(1, 2), True)
    flicked = on(*({1, 2} - {number}), off=(number,))
    assert k.step(flicked, True) == []
    assert k.step(flicked, True, dt=kp.OFF_HOLD_S - 0.1) == []
    assert k.step(on(1, 2), True) == []
    assert not k.k.powering_off
    assert k.step(on(1, 2), False) == [kp.SHOW_SPLASH]   # closed on the screen later


@pytest.mark.parametrize('number', [1, 2])
def test_a_station_a_switch_closed_opens_again_with_both_on(number):
    """SHUT DOWN cannot be called back: turned on again before it ended,
    the station opens once it has closed, from the file the GUI left."""
    k = Keep()
    k.step(on(1, 2), True)
    k.held(on(*({1, 2} - {number}), off=(number,)), True)
    assert k.step(on(1, 2), True) == [kp.MONITORS_ON]
    assert k.step(on(1, 2), False, closed_by_switch=True) == [kp.SHOW_SPLASH, kp.START_STATION]
    assert k.step(on(1, 2), False, closed_by_switch=True) == []          # once
    assert k.step(on(1, 2), True) == []
    assert k.step(on(1, 2), False) == [kp.SHOW_SPLASH]   # its next close is the screen's


def test_a_station_a_switch_closed_stays_closed_with_a_switch_still_off():
    k = Keep()
    k.step(on(1, 2), True)
    k.held(on(1, off=(2,)), True)
    assert k.step(on(1, off=(2,)), False, closed_by_switch=True) == [kp.SHOW_SPLASH]
    k = Keep()
    k.step(on(1, 2), True)
    k.held(on(2, off=(1,)), True)
    assert k.step(on(2, off=(1,)), False, closed_by_switch=True) == ALL_OFF


def test_switch_1_off_on_and_off_again_still_powers_off():
    k = Keep()
    k.step(on(1, 2), True)
    k.held(on(2, off=(1,)), True)
    k.step(on(1, 2), True)
    k.held(on(2, off=(1,)), True)
    assert k.step(on(2, off=(1,)), False, closed_by_switch=True) == ALL_OFF


def test_switch_1_turned_on_after_switch_2_starts_the_station():
    """Found with switch 2 on and switch 1 off (started by its own button),
    then switch 1 on: both on, the station."""
    k = Keep()
    assert k.held(on(2, off=(1,)), False) == []
    assert k.step(on(1, 2), False) == [kp.MONITORS_ON, kp.SHOW_SPLASH, kp.START_STATION]


def test_switch_1_on_and_off_unseen_while_this_booted_powers_off():
    """The Pi's asked=1: turned on (and this woken) and off again before
    this was reading it."""
    k = Keep()
    assert k.held(on(2, off=(1,)), False, asked=True) == ALL_OFF


def test_asked_counts_only_for_the_first_look():
    """Seen on first, the turn to off is its own; and the maintenance
    route stays: found off with nothing asked, left alone."""
    k = Keep()
    k.step(on(1, 2), True, asked=True)
    assert k.step(on(1, 2), True, asked=True) == []
    assert not k.k.powering_off
    assert Keep().held(on(2, off=(1,)), False, asked=False) == []


# --- the loading screen switch 1 puts up (control-panel.md s16) ---------------------------------


def test_no_loading_screen_while_a_station_runs():
    k = Keep()
    assert k.step(on(1, 2), True) == [kp.MONITORS_ON]
    assert k.held(on(1, 2), True, splash_up=False) == []
    assert k.step(on(1, 2), True, dt=kp.SPLASH_RETRY_S, splash_up=False) == []


def test_a_loading_screen_that_died_is_asked_for_again_but_not_on_every_line():
    k = Keep()
    assert k.step(on(1, off=(2,)), False) == [kp.MONITORS_ON, kp.SHOW_SPLASH]
    assert k.step(on(1, off=(2,)), False, splash_up=False) == []
    assert k.step(on(1, off=(2,)), False, dt=kp.SPLASH_RETRY_S - 0.1, splash_up=False) == []
    assert k.step(on(1, off=(2,)), False, dt=0.2, splash_up=False) == [kp.SHOW_SPLASH]
    assert k.step(on(1, off=(2,)), False, splash_up=True) == []


def test_one_still_up_when_a_station_closes_is_not_doubled():
    """A station opened from the icon over the loading screen, closed
    before the loading screen's own 15 s ended it."""
    k = Keep()
    k.step(on(1, off=(2,)), False)
    assert k.step(on(1, off=(2,)), True, splash_up=True) == []
    assert k.step(on(1, off=(2,)), False, splash_up=True) == []


def test_with_no_switch_1_in_the_wiring_the_screens_are_switch_2s_as_before():
    """A panel.yaml naming no switch_1. (A Pi not reading its wake pin
    is not this: its lines read as switch 1 on.)"""
    k = Keep()
    assert k.step({2: True}, False) == [kp.MONITORS_ON, kp.SHOW_SPLASH, kp.START_STATION]
    k.step({2: True}, True)
    assert k.held({2: False}, True) == []
    assert k.step({2: False}, False) == [kp.END_SPLASH, kp.MONITORS_OFF]
    assert k.step({2: False}, False) == []
    assert not k.k.powering_off


class Waits:
    """A Popen that finishes in time, or never."""

    def __init__(self, finishes=True):
        self.finishes, self.waited = finishes, None

    def wait(self, timeout=None):
        self.waited = timeout
        if not self.finishes:
            import subprocess
            raise subprocess.TimeoutExpired('monitors.sh', timeout)
        return 0


@pytest.mark.parametrize('finishes', [True, False])
def test_the_power_off_waits_for_the_screens_command_then_goes(finishes):
    """Started beside it, the power-off would stop the session, and
    monitors.sh with it, before the monitors had heard."""
    order, said, screens = [], [], Waits(finishes)
    kp.power_off_after(screens, lambda: order.append('power_off'), 3.0, said.append)
    assert screens.waited == 3.0
    assert order == ['power_off']
    assert bool(said) is not finishes


def test_with_no_screens_command_it_powers_off_at_once():
    order = []
    kp.power_off_after(None, lambda: order.append('power_off'))
    assert order == ['power_off']


def test_the_keeper_runs_the_loading_screen_and_the_power_off_so():
    text = Path(panel_node.__file__).read_text(encoding='utf-8')
    assert "commands['show_splash'] = panel_keeper.splash_command(os.getpid())" in text
    assert "starts.start(splash['child'].pid if splash_up() else None)" in text
    assert 'splash_up=splash_up()):' in text
    assert "splash['child'].terminate()" in text
    assert 'target=panel_keeper.power_off_after' in text
    assert 'args=(last.get(panel_keeper.MONITORS_OFF),' in text
    assert text.count('last[action] = launch(action, commands.get(action))') == 1


def test_the_station_is_told_who_started_it_and_the_file_is_read_once():
    source = (Path(__file__).resolve().parents[1] / 'arm_station' / 'panel'
              / 'node.py').read_text(encoding='utf-8')
    assert "env = dict(os.environ, **{panel_keeper.STARTED_ENV: '1'})" in source
    assert 'start_new_session=True, env=env' in source
    assert 'asked=bool(reading.asked)' in source
    assert 'marker.unlink(missing_ok=True)' in source
    app = (Path(__file__).resolve().parents[1] / 'arm_station'
           / 'station_app.py').read_text(encoding='utf-8')
    assert "os.environ.get(panel_keeper.STARTED_ENV) == '1'" in app
    assert 'shell.closed_by_switch_file = panel_keeper.closed_by_switch_path()' in app


def test_the_file_is_in_the_logins_runtime_folder(tmp_path):
    (tmp_path / '1000').mkdir()
    assert kp.closed_by_switch_path(1000, tmp_path) == tmp_path / '1000' / kp.CLOSED_BY_SWITCH
    elsewhere = kp.closed_by_switch_path(1001, tmp_path)
    assert elsewhere.name == f'{kp.CLOSED_BY_SWITCH}_1001'


def test_the_keepers_commands_default_and_can_be_changed(tmp_path):
    path = tmp_path / 'panel.toml'
    path.write_text('host = "x"\n', encoding='utf-8')
    assert panel_node.read_keeper(path)['power_off'] == ['systemctl', 'poweroff']
    assert panel_node.read_keeper(path)['monitors_off'] == ['xset', 'dpms', 'force', 'off']
    path.write_text('host = "x"\n[keeper]\nmonitors_off = "ddcutil setvcp D6 04"\n',
                    encoding='utf-8')
    assert panel_node.read_keeper(path)['monitors_off'] == ['ddcutil', 'setvcp', 'D6', '04']


def fake_proc(root, pid, comm, state='S'):
    (root / pid).mkdir()
    (root / pid / 'comm').write_text(comm + '\n')
    (root / pid / 'stat').write_text(f'{pid} ({comm}) {state} 1 {pid} {pid} 0 -1\n')


def test_the_station_is_found_by_its_process_name(tmp_path):
    fake_proc(tmp_path, '12', 'bash')
    fake_proc(tmp_path, '34', 'run_station.sh')
    assert panel_node.script_running(proc=tmp_path)
    (tmp_path / '34' / 'comm').write_text('run_station.shx\n')
    assert not panel_node.script_running(proc=tmp_path)


def test_a_station_that_has_exited_unreaped_is_not_running(tmp_path):
    """The first end-to-end run: panel_keeper's own child, closed and never
    waited on, held the power-off back for ever."""
    fake_proc(tmp_path, '34', 'run_station.sh', state='Z')
    assert not panel_node.script_running(proc=tmp_path)
    fake_proc(tmp_path, '35', 'run_station.sh', state='S')
    assert panel_node.script_running(proc=tmp_path)


def test_a_real_zombie_is_not_running(tmp_path):
    import subprocess
    import time
    script = tmp_path / 'zmb_d072_probe'       # a name nothing else has
    script.write_text('#!/bin/sh\nexit 0\n')
    script.chmod(0o755)
    child = subprocess.Popen([str(script)])
    time.sleep(0.5)
    comm = Path(f'/proc/{child.pid}/comm')
    try:
        assert comm.read_text().strip() == 'zmb_d072_probe'   # a zombie, its comm kept
        assert not panel_node.script_running(name='zmb_d072_probe')
    finally:
        child.wait()


# A keeper restarted while a station ran started a second one beside it
# (2026-12-01, control-panel.md s14): the launcher's comm is `bash`, and the
# station's topics were not yet discovered. The fake /proc above modelled the
# launcher as a process named run_station.sh, which it never is.


def fake_args(root, pid, *args, comm='bash', state='S'):
    fake_proc(root, pid, comm, state)
    (root / pid / 'cmdline').write_bytes(b'\0'.join(a.encode() for a in args) + b'\0')


def test_the_launcher_is_found_by_its_arguments(tmp_path):
    fake_args(tmp_path, '40', 'bash', '/home/x/arm_ws/scripts/run_station.sh', '--splash')
    assert panel_node.launcher_running(proc=tmp_path)
    assert panel_node.station_here(proc=tmp_path)


@pytest.mark.parametrize('args', [
    ('bash', '-c', 'cd ~/arm_ws && scripts/run_station.sh --check'),
    ('bash', '/home/x/arm_ws/scripts/run_station.sh.orig'),
    ('python3', '/home/x/arm_ws/scripts/run_station.sh'),
    ('bash',),
    ('vim', 'scripts/run_station.sh'),
])
def test_a_command_line_that_only_names_the_launcher_is_not_it(tmp_path, args):
    fake_args(tmp_path, '41', *args)
    assert not panel_node.launcher_running(proc=tmp_path)
    assert not panel_node.station_here(proc=tmp_path)


def test_a_launcher_that_has_exited_unreaped_is_not_running(tmp_path):
    fake_args(tmp_path, '42', 'bash', '/x/scripts/run_station.sh', state='Z')
    assert not panel_node.station_here(proc=tmp_path)


def test_the_gui_alone_is_a_station_here(tmp_path):
    """A station whose launcher is gone, or one started by `ros2 run`."""
    fake_proc(tmp_path, '43', 'station_supervi')
    assert not panel_node.station_here(proc=tmp_path)
    fake_proc(tmp_path, '44', 'station')
    assert panel_node.station_here(proc=tmp_path)


def test_a_real_env_bash_script_is_named_bash_and_found_by_its_arguments(tmp_path):
    """What the real run_station.sh does, with a name nothing else has: its
    first line is the launcher's own."""
    import subprocess
    import time
    launcher = Path(__file__).resolve().parents[3] / 'scripts' / 'run_station.sh'
    first = launcher.read_text(encoding='utf-8').splitlines()[0]
    script = tmp_path / 'zz_keeper_probe.sh'
    script.write_text(first + '\nsleep 30\n')
    script.chmod(0o755)
    child = subprocess.Popen([str(script), '--splash'])
    try:
        deadline = time.monotonic() + 5
        comm = Path(f'/proc/{child.pid}/comm')
        while comm.read_text().strip() != 'bash' and time.monotonic() < deadline:
            time.sleep(0.05)       # env, then bash
        assert comm.read_text().strip() == 'bash'
        assert not panel_node.script_running(name='zz_keeper_probe.sh')
        assert panel_node.launcher_running(script='zz_keeper_probe.sh')
    finally:
        child.kill()
        child.wait()
    assert not panel_node.launcher_running(script='zz_keeper_probe.sh')


def test_the_keeper_asks_station_here():
    text = (Path(panel_node.__file__)).read_text(encoding='utf-8')
    assert text.count('or station_here())') == 1


def test_the_stations_close_does_not_sweep_the_keeper_away():
    """kill_sim.sh sweeps by lib_sim_procs.sh's SIM_ALL_PY: panel_driver is
    in it, and panel_keeper must not be, or closing the station would end
    what powers the computer off."""
    lib = (WS / 'scripts' / 'lib_sim_procs.sh').read_text(encoding='utf-8')
    pattern = re.search(r"^SIM_ALL_PY='([^']+)'", lib, re.M).group(1)
    lib_dir = '/home/u/arm_ws/install/arm_station/lib/arm_station/'
    assert re.search(pattern, lib_dir + 'panel_driver')
    assert not re.search(pattern, lib_dir + 'panel_keeper')


def test_run_station_leaves_the_panel_to_a_running_keeper():
    script = (WS / 'scripts' / 'run_station.sh').read_text(encoding='utf-8')
    assert len(re.findall(r'pgrep -x panel_keeper', script)) == 1
    assert 'panel_keeper' in (Path(__file__).resolve().parents[1] / 'setup.py').read_text()


def test_the_keeper_starts_with_the_session_and_runs_the_installed_program():
    launcher = WS / 'scripts' / 'run_panel_keeper.sh'
    assert launcher.stat().st_mode & 0o111
    text = launcher.read_text(encoding='utf-8')
    assert 'lib/arm_station/panel_keeper' in text
    assert not re.search(r'^\s*set\s+-[a-z]*u', text, re.M)   # the statement, not the warning
    entry = (WS / 'scripts' / 'panel-keeper.desktop.in').read_text(encoding='utf-8')
    assert 'Exec=@WS_ROOT@/scripts/run_panel_keeper.sh' in entry


def test_the_pis_service_matches_the_light_map():
    """Its lights, where it drives them, are panel.yaml's. Left out, as
    installed on 2026-12-01 (the rewired board's 595 pins not yet checked),
    the unit says why."""
    unit = (WS / 'scripts' / 'panel-sender.service').read_text(encoding='utf-8')
    exec_line = re.search(r'^ExecStart=(.*)$', unit, re.M).group(1)
    wiring = pw.load()[0]
    if '--outputs' in exec_line:
        assert f'--outputs {wiring.outputs}' in exec_line
        assert f'--boot-light {wiring.lights["A"]}' in exec_line
    else:
        assert '--boot-light' not in exec_line
        assert '# Left out until the lights' in unit
    assert '--wake-pin 3' in exec_line and '--halt' in exec_line
    assert '--i2c-bus 3' in exec_line
    pipeline = (WS / 'docs' / 'camera-pipeline.md').read_text(encoding='utf-8')
    mac = re.search(r'--wake-mac (\S+)', exec_line).group(1)
    assert f'OptiPlex `{mac}`' in pipeline


# --- switch 1 or 2 off with the real arm standing (the user, 2026-11-18) ------------------------

from arm_station.ui import startup_link as sl   # noqa: E402

OFF_2 = [n for n in ALL_ON if n != 'switch_2']


def test_standing_puts_up_the_box_and_shuts_nothing_down(station):
    station.arm(arm.ON)
    station.rest = False
    station.link.tick()
    station.joy(*ALL_ON)
    station.held(*OFF_2)
    box = station.link.standing_box
    assert box is not None and box.isVisible() and not box.isModal()
    assert 'turn switch 2 back on' in box.text() and 'GO TO REST POSE' in box.text()
    assert station.closed == []


def test_the_switch_turned_back_on_takes_the_box_away(station):
    station.arm(arm.ON)
    station.rest = False
    station.link.tick()
    station.joy(*ALL_ON)
    station.held(*OFF_2)
    station.joy(*ALL_ON)
    station.link.tick()
    assert station.link.standing_box is None and station.closed == []


def test_coming_to_rest_with_the_switch_off_goes_on_to_shut_down(station):
    station.arm(arm.ON)
    station.rest = False
    station.link.tick()
    station.joy(*ALL_ON)
    station.held(*OFF_2)
    station.link.tick()
    assert station.closed == []
    station.rest = True
    station.link.tick()
    assert station.link.standing_box is None and station.closed == [True]


def test_resting_shuts_down_at_once(station):
    station.arm(arm.ON_PARKED)
    station.rest = True
    station.link.tick()
    station.joy(*ALL_ON)
    station.held(*OFF_2)
    assert station.link.standing_box is None and station.closed == [True]


def test_shut_down_anyway_asks_the_pin(station, monkeypatch):
    station.arm(arm.ON)
    station.rest = False
    station.link.tick()
    station.joy(*ALL_ON)
    station.held(*OFF_2)
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: False)
    assert not station.link.shut_down_anyway() and station.closed == []
    asked = []
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: asked.append(what) or True)
    assert station.link.shut_down_anyway()
    assert asked == [sl.ANYWAY_PIN] and station.closed == [True]


def test_a_real_arm_never_seen_from_the_screen_arm_counts_as_standing(station):
    station.arm(arm.ON_SCREEN)
    station.link.tick()
    station.joy(*ALL_ON)
    station.held(*[n for n in ALL_ON if n != 'switch_1'])
    assert 'SWITCH TO REAL ARM' in station.link.standing_box.text()
    assert 'switch 1' in station.link.standing_box.text()
    assert station.closed == []


def test_a_real_arm_left_resting_for_the_screen_arm_is_still_resting(station):
    station.arm(arm.ON)
    station.rest = True
    station.link.tick()
    station.arm(arm.TO_SCREEN)
    station.rest = False              # the screen arm's joints now: not the real one
    station.link.tick()
    station.arm(arm.ON_SCREEN)
    station.link.tick()
    station.joy(*ALL_ON)
    station.held(*OFF_2)
    assert station.closed == [True]


def test_no_real_arm_on_no_box(station):
    station.arm(arm.OFF)
    station.link.tick()
    station.joy(*ALL_ON)
    station.held(*OFF_2)
    assert station.link.standing_box is None and station.closed == [True]


def test_resting_is_what_arm_power_counts_as_resting():
    source = (Path(__file__).resolve().parents[1] / 'arm_station' / 'power'
              / 'arm_power.py').read_text(encoding='utf-8')
    default = re.search(r"declare_parameter\('park_tolerance_deg', ([0-9.]+)\)", source)
    assert float(default.group(1)) == sl.REST_TOLERANCE_DEG


def test_the_bridge_judges_rest_by_every_joint_of_the_rest_pose():
    import math
    from arm_station.ros.bridge import StationBridge
    bridge = StationBridge(cameras=())
    tol = math.radians(3)
    assert bridge.at_rest(tol) is None                       # no rest pose yet
    bridge._rest_pose = {'joint1': 0.0, 'joint2': 1.0}
    assert bridge.at_rest(tol) is None                       # no joints yet
    bridge._joints = {'joint1': 0.01, 'joint2': 1.02, 'joint3': 9.0}
    assert bridge.at_rest(tol) is True
    bridge._joints = {'joint1': 0.01, 'joint2': 1.2}
    assert bridge.at_rest(tol) is False
    bridge._joints = {'joint1': 0.01}
    assert bridge.at_rest(tol) is None


# --- the monitors, by ddcutil ---------------------------------------------------------------------

def test_monitors_sh_switches_every_monitor_ddcutil_finds(tmp_path):
    import subprocess
    calls = tmp_path / 'calls'
    fake = tmp_path / 'ddcutil'
    fake.write_text(f"""#!/bin/sh
echo "$*" >> {calls}
if [ "$1" = detect ]; then
  printf 'Display 1\\n   I2C bus:  /dev/i2c-4\\n\\nInvalid display\\n   I2C bus:  /dev/i2c-5\\n\\nDisplay 2\\n   I2C bus:  /dev/i2c-6\\n'
fi
""")
    fake.chmod(0o755)
    script = WS / 'scripts' / 'monitors.sh'
    env = {'PATH': f'{tmp_path}:/usr/bin:/bin'}
    assert subprocess.run([str(script), 'off'], env=env).returncode == 0
    assert subprocess.run([str(script), 'on'], env=env).returncode == 0
    assert calls.read_text().splitlines() == [
        'detect --brief', '--display 1 setvcp D6 04', '--display 2 setvcp D6 04',
        'detect --brief', '--display 1 setvcp D6 01', '--display 2 setvcp D6 01']
    assert subprocess.run([str(script), 'sideways'], env=env,
                          capture_output=True).returncode == 2


def test_monitors_sh_with_no_monitor_says_so_and_fails(tmp_path):
    import subprocess
    fake = tmp_path / 'ddcutil'
    fake.write_text('#!/bin/sh\nexit 1\n')
    fake.chmod(0o755)
    out = subprocess.run([str(WS / 'scripts' / 'monitors.sh'), 'off'],
                         env={'PATH': f'{tmp_path}:/usr/bin:/bin'}, capture_output=True, text=True)
    assert out.returncode == 1 and 'no monitor' in out.stderr


def test_the_keeper_takes_the_monitors_script_unless_panel_toml_says_otherwise(tmp_path):
    path = tmp_path / 'panel.toml'
    path.write_text('host = "x"\n', encoding='utf-8')
    defaults = dict(panel_node.KEEPER_DEFAULTS, monitors_off='/ws/scripts/monitors.sh off')
    assert panel_node.read_keeper(path, defaults)['monitors_off'] == ['/ws/scripts/monitors.sh', 'off']
    path.write_text('host = "x"\n[keeper]\nmonitors_off = "xset dpms force off"\n',
                    encoding='utf-8')
    assert panel_node.read_keeper(path, defaults)['monitors_off'] == ['xset', 'dpms', 'force', 'off']
    launcher = (WS / 'scripts' / 'run_panel_keeper.sh').read_text(encoding='utf-8')
    assert 'monitors_script:="$SCRIPT_DIR/monitors.sh"' in launcher


def test_a_panel_gone_quiet_drops_the_waiting_shut_down(station):
    """The safe side: nothing shuts down once the switch is no longer heard."""
    station.arm(arm.ON)
    station.rest = False
    station.link.tick()
    station.joy(*ALL_ON)
    station.held(*OFF_2)
    station.now += su.PANEL_STALE_S + 0.1
    station.link.tick()
    station.rest = True
    station.link.tick()
    assert station.link.standing_box is None and station.closed == []


def _keeper_wait(tmp_path, *, profile, address_up, uptime, devices):
    """Run run_panel_keeper.sh's own wait for the wired address.

    station_env.sh, nmcli and /proc/uptime are stood in for, and its 2 s
    sleep only counted. Returns how many times it slept: 0 is no wait, 60
    the whole two minutes.
    """
    import subprocess
    text = (WS / 'scripts' / 'run_panel_keeper.sh').read_text(encoding='utf-8')
    found = re.findall(r'^for _ in \$\(seq 60\); do\n.*?^done\n', text, re.M | re.S)
    assert len(found) == 1, found
    block = found[0]
    assert block.count('/proc/uptime') == 1, block
    assert block.count('sleep 2') == 1, block
    (tmp_path / 'uptime').write_text(f'{uptime}.42 1.00\n', encoding='utf-8')
    (tmp_path / 'station_env.sh').write_text(
        ('export ARM_DDS_PROFILE=/x/fastdds.xml\n' if profile else '')
        + ('export FASTRTPS_DEFAULT_PROFILES_FILE=/x/fastdds.xml\n' if address_up else ''),
        encoding='utf-8')
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'nmcli').write_text(
        '#!/bin/sh\nprintf \'%s\' "' + devices + '"\n', encoding='utf-8')
    (bin_dir / 'nmcli').chmod(0o755)
    slept = tmp_path / 'slept'
    block = block.replace('/proc/uptime', str(tmp_path / 'uptime'))
    block = block.replace('sleep 2', f'echo >> {slept}')
    subprocess.run(['bash', '-c', block], check=True, timeout=30,
                   env={'PATH': f'{bin_dir}:/usr/bin:/bin', 'SCRIPT_DIR': str(tmp_path)})
    return len(slept.read_text().splitlines()) if slept.exists() else 0


ARCHER_OUT = 'ethernet:unavailable\nethernet:connected\nwifi:connected\n'


@pytest.mark.parametrize('devices', [
    ARCHER_OUT,
    'ethernet:unavailable\nwifi:connecting (getting IP configuration)\n',
    'ethernet:disconnected\n',
    '',
])
def test_the_keeper_does_not_wait_for_an_address_that_cannot_come(tmp_path, devices):
    """No address, the boot 30 s gone and no Ethernet device being set up.

    The Archer's cable out, as on 2026-12-01, when the keeper waited two
    minutes before reading the panel (control-panel.md s14, "Switch 2 slow
    after a boot"). A Wi-Fi still connecting does not hold it, and no nmcli
    at all (nothing printed) does not either.
    """
    assert _keeper_wait(tmp_path, profile=True, address_up=False, uptime=300,
                        devices=devices) == 0


@pytest.mark.parametrize('uptime, devices', [
    (5, ARCHER_OUT),
    (300, 'ethernet:connecting (getting IP configuration)\nethernet:connected\n'),
])
def test_the_keeper_waits_for_an_address_that_can_still_come(tmp_path, uptime, devices):
    """Just after boot, or with a cable being set up, it waits as before.

    The stand-in's uptime and devices stand still, so the wait runs to its
    two minutes.
    """
    assert _keeper_wait(tmp_path, profile=True, address_up=False, uptime=uptime,
                        devices=devices) == 60


@pytest.mark.parametrize('profile, address_up', [(True, True), (False, False)])
def test_the_keeper_goes_at_once_with_the_address_or_no_profile(tmp_path, profile,
                                                               address_up):
    """The address there, or no profile named: no wait, whatever the clock."""
    assert _keeper_wait(tmp_path, profile=profile, address_up=address_up, uptime=5,
                        devices='ethernet:connecting (getting IP configuration)\n') == 0


# --- the keeper stops with its desktop session (control-panel.md s18) ----------------------------


def test_the_parent_watch_sees_its_parent_go():
    parents = [1631]
    watch = kp.ParentWatch(getppid=lambda: parents[-1])
    assert watch.parent == 1631 and not watch.gone()
    parents.append(1359)        # handed to the user's systemd, as at the logout
    assert watch.gone()


def test_a_keeper_started_by_something_that_stays_never_sees_it_go():
    watch = kp.ParentWatch(getppid=lambda: 1359)
    assert not any(watch.gone() for _ in range(3))


def test_the_watch_is_made_before_rclpy_and_asked_by_the_link():
    text = Path(panel_node.__file__).read_text(encoding='utf-8')
    assert text.count('session = panel_keeper.ParentWatch() if keeper else None') == 1
    assert text.index('panel_keeper.ParentWatch()') < text.index('rclpy.init(args=args')
    assert text.count('keep_going=keep_going') == 1


# The desktop session's stand-in: it starts panel_keeper, says its PID, and
# lasts until its stdin closes.
SESSION = """
import subprocess, sys
keeper = subprocess.Popen(
    [sys.executable, '-c',
     'import sys; from arm_station.panel import node; sys.exit(node.keeper_main())'],
    stdout=open(sys.argv[1], 'w'), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
print(keeper.pid, flush=True)
sys.stdin.read()
"""


def _alive(pid):
    """Running, by /proc: gone or a zombie is not."""
    try:
        stat = Path(f'/proc/{pid}/stat').read_text()
    except OSError:
        return False
    return stat.rsplit(')', 1)[-1].split()[:1] != ['Z']


def test_a_real_keeper_stops_when_the_session_that_started_it_ends(tmp_path):
    """
    The logout of 2026-12-02, with a stand-in for the desktop session.

    The stand-in starts panel_keeper; the fake panel takes its connection
    and sends no line, so the keeper never steps (no screens, no station,
    no power-off), and its commands are `true` besides. While the stand-in
    lasts the keeper runs; once it has gone, the keeper stops by itself
    and says why. Private domain, as the driver's test.
    """
    import os
    import signal
    import socket
    import subprocess
    import sys
    import threading
    import time

    server = socket.socket()
    server.bind(('127.0.0.1', 0))
    server.listen(5)
    server.settimeout(0.2)
    accepted, done, held = threading.Event(), threading.Event(), []

    def serve():
        while not done.is_set():
            try:
                held.append(server.accept()[0])
                accepted.set()
            except OSError:
                pass
    threading.Thread(target=serve, daemon=True).start()

    (tmp_path / 'arm_station').mkdir()
    (tmp_path / 'arm_station' / 'panel.toml').write_text(
        f'host = "127.0.0.1"\nport = {server.getsockname()[1]}\n\n[keeper]\n'
        'monitors_on = "true"\nmonitors_off = "true"\npower_off = "true"\n',
        encoding='utf-8')
    log = tmp_path / 'keeper.log'
    env = dict(os.environ, XDG_CONFIG_HOME=str(tmp_path), TMPDIR=str(tmp_path),
               ROS_DOMAIN_ID='88', ROS_AUTOMATIC_DISCOVERY_RANGE='LOCALHOST')
    env.pop('FASTRTPS_DEFAULT_PROFILES_FILE', None)
    import arm_station
    session = subprocess.Popen(
        [sys.executable, '-c', SESSION, str(log)],
        cwd=Path(arm_station.__file__).resolve().parents[1], env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    pid = None
    try:
        pid = int(session.stdout.readline())
        assert accepted.wait(20), 'the keeper never connected'
        time.sleep(1.5)
        assert _alive(pid), log.read_text()       # the session lasts: so does it
        session.stdin.close()
        session.wait(timeout=5)
        deadline = time.monotonic() + 10
        while _alive(pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not _alive(pid), log.read_text()
    finally:
        done.set()
        if pid is not None and _alive(pid):
            os.kill(pid, signal.SIGKILL)
        if session.poll() is None:
            session.kill()
        for conn in held:
            conn.close()
        server.close()
    text = log.read_text()
    assert 'the desktop session that started this has ended' in text, text
    assert 'Traceback' not in text, text
