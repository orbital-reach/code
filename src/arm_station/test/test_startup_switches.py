"""The control panel's startup switches and status lights (D-071).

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
from arm_station.ui.shell import ShellController
from arm_station.ui.startup_link import open_controller, SCREEN_FIRST_PIN, StartupLink

WS = Path(__file__).resolve().parents[3]
TELEOP_CONTRACT = WS / 'src' / 'arm_teleop' / 'config' / 'joy_contract.yaml'
APP = Path(__file__).resolve().parents[1] / 'arm_station' / 'station_app.py'

# The lit buttons, the user's numbers of 2026-11-18, by panel.yaml's names.
LIT_BUTTONS = {7: 'a4', 8: 'a2', 9: 'forward', 10: 'backward', 11: 'square_3',
               12: 'square_2', 13: 'square_1', 14: 'big'}
UNLIT_BUTTONS = ('a1', 'a3')        # swing right and left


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


def test_j_follows_switch_6():
    assert su.lights(facts(panel_on=True))['J'] == su.ON
    assert su.lights(facts(panel_on=False))['J'] == su.OFF


def test_before_the_station_only_the_switches_waiting_show():
    out = su.boot_lights({su.SCREENS: True, su.CAMERA_FEED: True, su.LIGHTS: False,
                          su.REAL_ARM: True, su.PANEL: True})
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


def test_the_knobs_lights_are_on_while_the_panel_is():
    """"on always unless control input is not toggled" (the user, 2026-11-18)."""
    assert su.control_lights(set(), [], ['head', 'mode'], True) == {'head': su.ON, 'mode': su.ON}
    assert su.control_lights(set(), [], ['head', 'mode'], False) == {'head': su.OFF, 'mode': su.OFF}


# --- who is in charge --------------------------------------------------------------------

def test_with_no_panel_the_screens_switches_count_and_start_as_the_station_did():
    s = su.StartupSwitches()
    assert s.effective() == {1: None, 2: None, 3: True, 4: True, 5: False, 6: None}
    assert not s.panel_in_charge


def panel(s, **positions):
    s.panel_live = True
    s.set_physical({int(k[1:]): v for k, v in positions.items()})


def test_the_panel_is_in_charge_with_its_switch_6_on():
    s = su.StartupSwitches()
    panel(s, s1=True, s2=True, s3=False, s4=False, s5=True, s6=True)
    assert s.panel_in_charge
    assert s.effective() == {1: True, 2: True, 3: False, 4: False, 5: True, 6: True}


def test_with_switch_6_off_the_screen_is_in_charge_from_where_the_panel_was():
    s = su.StartupSwitches()
    panel(s, s3=False, s4=True, s5=True, s6=True)
    panel(s, s3=False, s4=True, s5=True, s6=False)
    assert not s.panel_in_charge
    # The screen's switches followed the panel's, so nothing changed.
    assert {n: s.effective()[n] for n in (3, 4, 5)} == {3: False, 4: True, 5: True}
    # And now the panel's are ignored.
    panel(s, s3=True, s4=False, s5=False, s6=False)
    assert {n: s.effective()[n] for n in (3, 4, 5)} == {3: False, 4: True, 5: True}


def test_the_screen_put_in_charge_overrules_the_panel():
    s = su.StartupSwitches()
    panel(s, s3=True, s4=True, s5=False, s6=True)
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

    def __init__(self, layout):
        self.c = open_controller(layout)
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

    def took(self, kind):
        return [v for k, v in self.calls if k == kind]


ALL_ON = ('switch_1', 'switch_2', 'switch_3', 'switch_4', 'switch_5', 'switch_6')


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
    ctl.joy(*[n for n in ALL_ON if n != 'switch_2'])
    ctl.joy(*[n for n in ALL_ON if n != 'switch_2'])
    assert ctl.took('power_off') == [2]


def test_a_switch_first_seen_off_shuts_nothing_down(ctl):
    """Only a turn to off counts (control-panel.md s8, question 6)."""
    ctl.joy('switch_3', 'switch_6')
    ctl.joy('switch_3', 'switch_6')
    assert ctl.took('power_off') == []


def test_a_panel_gone_quiet_shuts_nothing_down(ctl):
    ctl.joy(*ALL_ON)
    ctl.c.tick(ctl.now + su.PANEL_STALE_S + 0.1)
    assert not ctl.c.switches.panel_live
    assert ctl.took('power_off') == []


def test_switch_1_off_shuts_down_and_blinks_a_until_it_is_on_again(ctl):
    ctl.joy(*ALL_ON)
    ctl.joy(*ALL_ON[1:])
    assert ctl.took('power_off') == [1]
    assert ctl.c.lights()['A'] == su.BLINK
    ctl.joy(*ALL_ON)
    assert ctl.c.lights()['A'] == su.ON


def test_a_panel_found_with_switch_5_on_asks_for_the_real_arm(ctl):
    """"Found on, it connects the real arm" (the user, 2026-10-15)."""
    ctl.c.arm_reported(arm.ON_SCREEN)
    ctl.c.start()
    assert ctl.took('arm') == []
    ctl.joy(*ALL_ON)
    assert ctl.took('arm') == [su.TO_REAL]


def test_a_panel_found_with_switch_5_off_leaves_the_arm_on_the_screen(ctl):
    ctl.c.arm_reported(arm.ON_SCREEN)
    ctl.c.start()
    ctl.joy(*[n for n in ALL_ON if n != 'switch_5'])
    assert ctl.took('arm') == []


def test_switch_3_and_4_off_say_so_once(ctl):
    ctl.c.start()
    ctl.joy(*ALL_ON)
    ctl.joy('switch_1', 'switch_2', 'switch_5', 'switch_6')
    ctl.joy('switch_1', 'switch_2', 'switch_5', 'switch_6')
    assert ctl.took('feed') == [True, False] and ctl.took('lights') == [True, False]


def test_with_switch_6_off_the_panels_switches_3_to_5_do_nothing(ctl):
    ctl.c.start()
    ctl.joy('switch_1', 'switch_2', 'switch_3', 'switch_4')
    ctl.joy('switch_1', 'switch_2')
    assert ctl.took('feed') == [True] and ctl.took('lights') == [True]


def test_held_buttons_light_and_with_the_panel_off_only_freeze(ctl):
    ctl.joy('switch_1', 'switch_6', 'a4', 'big', 'a1')
    lights = ctl.c.lights()
    assert lights['a4'] == su.ON and lights['big'] == su.ON
    assert 'a1' not in lights
    ctl.joy('switch_1', 'a4', 'big')
    lights = ctl.c.lights()
    assert lights['a4'] == su.OFF and lights['big'] == su.ON
    assert lights['head'] == su.OFF and lights['mode'] == su.OFF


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
        feed()
        assert feed(big).presses == ['halt'], mode          # off
        feed()
        feed(sw6)                                            # on
        assert feed(sw6, big).presses == ['halt'], mode
        feed()                                               # off again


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
    wiring = pw.load()[0]
    named = set(su.LIGHT_NAMES) | {su.HELP_LIGHT, 'head', 'mode'} | set(LIT_BUTTONS.values())
    assert set(wiring.lights) == named
    assert len(set(wiring.lights.values())) == len(named)
    assert not set(UNLIT_BUTTONS) & set(wiring.lights)
    assert wiring.outputs == 24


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


def test_only_the_screens_own_switches_can_be_moved(qapp):
    page = sp.StartupPage()
    show(page)
    assert {n for n, b in page.switch_buttons.items() if b.isEnabled()} == {3, 4, 5}
    assert page.switch_buttons[1].text() == sp.UNKNOWN_TEXT
    assert page.notes[1].text() == sp.PANEL_ONLY_TEXT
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
    assert set(page.lights) == set(su.LIGHT_NAMES)


# --- joined to the station --------------------------------------------------------------------------

class Station:
    """A shell with two real cameras and a simulation view, a lighting
    director, and the link, its requests caught."""

    def __init__(self, contract, layout, monkeypatch, tmp_path):
        cameras = (reg.Camera(id='cam_a', label='A'), reg.Camera(id='cam_b', label='B'),
                   reg.Camera(id='sim_a', label='Sim', group=reg.GROUP_SIMULATION))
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
        self.link = StartupLink(self.ctl, self.shell, lighting=self.lighting)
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
        self.ctl.panel_joy(row, 0.0)

    def arm(self, state):
        self.panel.set_arm_power(state)
        self.ctl.arm_reported(state)

    def tile(self, camera_id):
        return self.shell.cameras_view.panel.tile(camera_id)


@pytest.fixture
def station(qapp, contract, layout, monkeypatch, tmp_path):
    return Station(contract, layout, monkeypatch, tmp_path)


def test_the_screens_feed_switch_blanks_the_real_cameras_only(station):
    page = station.panel.startup_page
    page.flip(su.CAMERA_FEED)
    assert station.tile('cam_a').state == FEED_OFF_TEXT
    assert station.tile('cam_b').state == FEED_OFF_TEXT
    assert station.tile('sim_a').state != FEED_OFF_TEXT
    assert page.position(su.CAMERA_FEED) is False
    page.flip(su.CAMERA_FEED)
    assert station.tile('cam_a').state != FEED_OFF_TEXT


def test_a_picture_arriving_with_the_feed_off_is_not_shown(station):
    from PyQt5.QtGui import QImage
    station.panel.startup_page.flip(su.CAMERA_FEED)
    picture = QImage(8, 8, QImage.Format_RGB888)
    station.shell.cameras_view.panel.set_frame('cam_a', picture)
    assert not station.tile('cam_a').has_picture
    assert not station.shell.cameras_view.panel.real_feed_shown()
    station.panel.startup_page.flip(su.CAMERA_FEED)
    station.shell.cameras_view.panel.set_frame('cam_a', picture)
    assert station.shell.cameras_view.panel.real_feed_shown()


def test_the_screens_lights_switch_puts_the_room_dark_and_back(station):
    station.panel.startup_page.flip(su.LIGHTS)
    assert [r.brightness for r in station.sent[-1]] == [0.0, 0.0]
    station.panel.startup_page.flip(su.LIGHTS)
    assert all(r.brightness > 0 for r in station.sent[-1])


def test_the_screens_arm_switch_asks_switch_to_real_arms_question(station, monkeypatch):
    asked = []
    station.shell.ops_view.confirm_screen = lambda to_screen: asked.append(to_screen) or True
    station.arm(arm.ON_SCREEN)
    station.panel.startup_page.flip(su.REAL_ARM)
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
    assert station.power_asked == [True]


def test_to_the_screen_asks_the_pin_and_the_warning(station, monkeypatch):
    pins = []
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: pins.append(what) or True)
    station.shell.ops_view.confirm_screen = lambda to_screen: True
    station.arm(arm.ON_SCREEN)
    station.panel.startup_page.flip(su.REAL_ARM)
    station.arm(arm.ON)
    station.panel.startup_page.flip(su.REAL_ARM)
    assert pins == ['switch to the simulation'] and station.screen_asked == [False, True]


def test_the_panels_switch_2_off_shuts_down_with_no_pin(station, monkeypatch):
    def no_pin(parent, what):
        raise AssertionError(f'asked the PIN to {what}')
    monkeypatch.setattr(pin_dialog, 'require', no_pin)
    station.joy(*ALL_ON)
    station.joy(*[n for n in ALL_ON if n != 'switch_2'])
    # Nothing on this shell reports power, so SHUT DOWN finishes at once.
    assert station.closed == [True]


def test_the_panels_switch_5_asks_no_question(station, monkeypatch):
    station.shell.ops_view.confirm_screen = lambda to_screen: pytest.fail('asked')
    station.arm(arm.ON_SCREEN)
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
    assert lights['E'].pattern == su.ON and lights['F'].pattern == su.ON
    assert lights['G'].pattern == su.BLINK        # no picture yet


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
