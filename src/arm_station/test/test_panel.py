"""The physical control panel (D-040, D-047): its wiring, what each control
does, and the link that brings it in.

`MEASURED` below is docs/control-panel.md section 14's table, measured on
2026-12-01 with the user working each control (section 9's, of 2026-10-23,
before it). The wiring in
`resources/gamepads/panel.yaml` must agree with it, so a typo there fails
here, and a rewiring has to change both on purpose - after
scripts/panel_input_check.py has said where everything went.

Offscreen like the rest. Nothing here reads the panel: a reading is built
from chip-pin names by `line()`, the way the panel's Pi would send it.
"""

import importlib.util
import math
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time
import types

import pytest
import yaml

from arm_station.control import gamepad as gp
from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.panel import link
from arm_station.panel import node as panel_node
from arm_station.panel import starter as panel_starter
from arm_station.panel import wiring as pw
from arm_station.ui.control_panel import ControlPanel
from arm_station.ui.gamepad_input import GamepadInput
from arm_station.ui.shell import ShellController

WS = Path(__file__).resolve().parents[3]
TELEOP_CONTRACT = WS / 'src' / 'arm_teleop' / 'config' / 'joy_contract.yaml'
SENDER = WS / 'scripts' / 'panel_sender.py'
JOINTS = ['joint1', 'joint2', 'joint3', 'joint4', 'joint5', 'joint6']

# The chain as the teammate's diagram draws it, IR5 nearest the Pi: written
# out here, not taken from the YAML, so a wrong chain there is caught.
CHAIN = ['IR5', 'IR4', 'IR3', 'IR2', 'IR1']

# control-panel.md s14, 2026-12-01: which chip pin each control is on;
# switches 2, 4 and 6 measured again 2026-12-04, after a solder repair.
MEASURED_BUTTONS = {
    # Startup switches 2-6 (D-072): SCREENS, CAMERA FEED, LIGHTS, REAL ARM,
    # and SCREEN MODE (it was PANEL).
    'switch_2': 'IR5.G', 'switch_3': 'IR5.E', 'switch_4': 'IR4.H',
    'switch_5': 'IR5.F', 'switch_6': 'IR5.H',
    'square_1': 'IR3.H', 'square_2': 'IR3.F', 'square_3': 'IR3.G', 'big': 'IR3.E',
    'a1': 'IR4.F', 'a2': 'IR1.G', 'a3': 'IR4.G', 'a4': 'IR1.F',
    'forward': 'IR1.H', 'backward': 'IR1.E',
}
# Inputs with nothing on them that read LOW at rest: the spare chip's six on
# 2026-10-24, and none on 2026-12-01.
SPARE_LOW = ()
MEASURED_KNOBS = {   # knob: (turned left, turned right)
    'head': ('IR5.B', 'IR5.C'),
    'mode': ('IR5.A', 'IR5.D'),
}
MEASURED_STICKS = {  # stick: up, down, left, right
    'j1': ('IR3.D', 'IR3.C', 'IR3.B', 'IR3.A'),     # Tilt and turn, far left
    'j2': ('IR2.C', 'IR2.D', 'IR2.A', 'IR2.B'),     # Aim, middle
    'j3': ('IR4.D', 'IR4.C', 'IR4.B', 'IR4.A'),     # Move, far right
}
# Each slider's ADC channel: Volume A2, Arm speed A0, Flashlight A1.
MEASURED_POTS = {'pot_1': 2, 'pot_2': 0, 'pot_3': 1}
# Every slider's ends in panel.yaml, in mV: at least 130 mV inside what was read
# on 2026-12-01, 2.75-2.79 V at the bottom and -0.13 V resting at the top
# (s14), so each stop is exactly 0 or 1 (they were 2700 and -100).
BOTTOM_MV, TOP_MV = 2600, 0
MEASURED_KNOB = ('IR1.C', 'IR1.B')   # the encoder's a and b; B changes first clockwise


def position(pin):
    chip, letter = pin.split('.')
    return CHAIN.index(chip) * 8 + 'HGFEDCBA'.index(letter)


def line(*pressed, adc=(BOTTOM_MV,) * 3, seq=0, enc=None, encmiss=0):
    """A RAW line with these pins pressed. At rest every input reads high,
    but any in SPARE_LOW, and every slider is at its bottom."""
    bits = ['1'] * 40
    for pin in SPARE_LOW:
        bits[position(pin)] = '0'
    for pin in pressed:
        bits[position(pin)] = '0'
    fields = ','.join('-' if v is None else str(v) for v in adc)
    knob = '' if enc is None else f' enc={enc} encmiss={encmiss}'
    return f'RAW seq={seq} bits={"".join(bits)} adc={fields}{knob}'


@pytest.fixture(scope='module')
def contract():
    return JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding='utf-8')))


@pytest.fixture(scope='module')
def layout(contract):
    return gp.load('panel', contract=contract)


@pytest.fixture(scope='module')
def wired():
    return pw.load()


@pytest.fixture
def reader(wired):
    return pw.PanelReader(*wired)


# Switch 6, SCREEN MODE (D-079), flipped since 2026-12-02 (panel.yaml's
# wiring.flipped, the user's "switch 6 from on to off"): its input closed,
# the switch on, the panel flies the arm; open, off, SCREEN MODE. `joy()`
# closes it unless SCREEN is among the pins, so every test flies the arm
# unless it asks for SCREEN MODE.
SWITCH_6 = MEASURED_BUTTONS['switch_6']
SCREEN = 'switch 6 off'


def joy(reader, *pressed, now=None, **kw):
    """The message for a line with these pins pressed, and switch 6 on."""
    pins = [p for p in pressed if p not in (SCREEN, SWITCH_6)]
    if SCREEN not in pressed:
        pins.append(SWITCH_6)
    return reader.joy(pw.parse_line(line(*pins, **kw)), now)


def held(wired, axes, buttons):
    """What a message holds: buttons by name, and axes away from zero."""
    _, axes_index, buttons_index = wired
    on = {name for name, i in buttons_index.items() if buttons[i]}
    moved = {name: axes[i] for name, i in axes_index.items()
             if axes[i] != 0 and not name.startswith('pot_')}
    return on, moved


# Knobs in the middle, and the speed slider at its bottom, its first band.
# And switch 1: `line()` sends no wake= field, as a
# sender not reading the wake pin does, and a running Pi is one whose switch
# 1 is on (D-072).
AT_REST = {'head_middle', 'mode_middle', 'speed_1', 'switch_1'}


# --- the layout and its wiring ---------------------------------------------------

def test_the_layout_loads_against_the_contract(layout):
    assert layout.name == 'Control panel'
    assert layout.on_while == gp.HEARD and layout.on_off is None
    assert layout.screen_while == 'switch_6'
    assert layout.always == {'big': 'halt'}


def test_the_wiring_loads_and_names_every_index(wired):
    w, axes_index, buttons_index = wired
    assert w.axis_names() == set(axes_index)
    assert w.button_names() == set(buttons_index)
    assert w.inputs == 40


def test_the_wiring_is_the_measured_one(wired):
    w = wired[0]
    assert w.buttons == {'switch_1': pw.WAKE,
                         **{n: position(p) for n, p in MEASURED_BUTTONS.items()}}
    assert w.knobs == {n: (position(a), position(b)) for n, (a, b) in MEASURED_KNOBS.items()}
    assert w.sticks == {n: dict(zip(('up', 'down', 'left', 'right'), map(position, pins)))
                        for n, pins in MEASURED_STICKS.items()}
    assert w.pots == MEASURED_POTS
    assert w.pot_ends == {n: (BOTTOM_MV, TOP_MV) for n in MEASURED_POTS}
    assert w.bands == {'speed': ('pot_2', 3)}
    knob = w.encoders['knob']
    assert (knob.a, knob.b) == tuple(map(position, MEASURED_KNOB))
    assert set(w.encoders) == {'knob'}
    assert w.flipped == {'switch_6'}


def test_at_rest_only_the_knobs_middles_and_a_speed_are_held(wired, reader):
    """Nothing pressed but switch 6 on, every free input high, every slider
    at its bottom."""
    assert held(wired, *joy(reader)) == (AT_REST, {})


@pytest.mark.parametrize('name, pin', sorted((n, p) for n, p in MEASURED_BUTTONS.items()
                                             if n != 'switch_6'))
def test_each_button_is_its_own(wired, reader, name, pin):
    assert held(wired, *joy(reader, pin)) == (AT_REST | {name}, {})


def test_switch_6_says_screen_mode_while_it_is_off(wired, reader):
    """Flipped (the user, 2026-12-02): its input open, as with the switch
    off, every input at rest, or its wire broken, the message holds
    switch_6, SCREEN MODE; closed, the switch on, it does not."""
    assert held(wired, *reader.joy(pw.parse_line(line()))) == (AT_REST | {'switch_6'}, {})
    assert held(wired, *reader.joy(pw.parse_line(line(SWITCH_6)))) == (AT_REST, {})


@pytest.mark.parametrize('knob', sorted(MEASURED_KNOBS))
def test_each_knob_reads_left_middle_right(wired, reader, knob):
    left, right = MEASURED_KNOBS[knob]
    others = AT_REST - {f'{knob}_middle'}
    assert held(wired, *joy(reader, left))[0] == others | {f'{knob}_left'}
    assert held(wired, *joy(reader))[0] == others | {f'{knob}_middle'}
    assert held(wired, *joy(reader, right))[0] == others | {f'{knob}_right'}
    # Both ends at once is a fault: no position, so no press.
    assert held(wired, *joy(reader, left, right))[0] == others


@pytest.mark.parametrize('stick', sorted(MEASURED_STICKS))
def test_each_stick_reads_the_joy_contracts_way_round(wired, reader, stick):
    """Up and left read +1, as on the F310 and in the /joy contract."""
    up, down, left, right = MEASURED_STICKS[stick]
    assert held(wired, *joy(reader, up))[1] == {f'{stick}_y': 1.0}
    assert held(wired, *joy(reader, down))[1] == {f'{stick}_y': -1.0}
    assert held(wired, *joy(reader, left))[1] == {f'{stick}_x': 1.0}
    assert held(wired, *joy(reader, right))[1] == {f'{stick}_x': -1.0}
    assert held(wired, *joy(reader, up, left))[1] == {f'{stick}_x': 1.0, f'{stick}_y': 1.0}


def mv_at(fraction):
    """What a slider reads this far up its travel, by panel.yaml's ends."""
    return round(BOTTOM_MV + fraction * (TOP_MV - BOTTOM_MV))


def test_the_sliders_are_their_channels_scaled_to_their_measured_ends(wired, reader):
    """Wired top to bottom and offset, so the bottom reads high (s14)."""
    axes, _ = joy(reader, adc=(BOTTOM_MV, mv_at(0.5), TOP_MV))
    index = wired[1]
    assert axes[index['pot_2']] == 0.0          # Arm speed is A0
    assert axes[index['pot_3']] == 0.5          # Flashlight is A1
    assert axes[index['pot_1']] == 1.0          # Volume is A2
    axes, _ = joy(reader, adc=(2790, mv_at(0.5), -290))      # the ends as read
    assert axes[index['pot_2']] == 0.0 and axes[index['pot_1']] == 1.0
    axes, _ = joy(reader, adc=(2750, mv_at(0.5), -130))      # and at rest
    assert axes[index['pot_2']] == 0.0 and axes[index['pot_1']] == 1.0


def test_a_slider_given_only_its_channel_reads_0_to_3v3(wired):
    reader = pw.PanelReader(*pw.from_dict(panel_data(wiring__pots__pot_2=0)))
    axes, _ = reader.joy(pw.parse_line(line(adc=(1650, 0, 0))))
    assert axes[wired[1]['pot_2']] == 0.5


def test_slider_ends_too_close_or_missing_are_refused():
    close = {'channel': 0, 'bottom_mv': 1000, 'top_mv': 1500}
    assert 'at least 1000 apart' in bad_wiring(wiring__pots__pot_2=close)
    assert 'bottom_mv and top_mv' in bad_wiring(
        wiring__pots__pot_2={'channel': 0, 'bottom_mv': 2700})


def test_a_failed_slider_read_keeps_the_last_value(wired, reader):
    joy(reader, adc=(mv_at(0.5), 0, 0))
    axes, _ = joy(reader, adc=(None, 0, 0))
    assert axes[wired[1]['pot_2']] == 0.5


def test_a_slider_not_yet_read_is_nan_not_the_bottom(wired, reader):
    """0 would turn the volume or the flashlight down (`levels`)."""
    axes, _ = joy(reader, adc=(None, None, 0))
    assert math.isnan(axes[wired[1]['pot_2']]) and math.isnan(axes[wired[1]['pot_3']])
    assert axes[wired[1]['pot_1']] == 1.0


def speed(wired, reader, mv):
    on = held(wired, *joy(reader, adc=(mv, 0, 0)))[0]
    return sorted(n for n in on if n.startswith('speed_'))


def test_the_speed_slider_is_three_bands_with_some_give(wired, reader):
    third, give = 1 / 3, pw.BAND_HYSTERESIS
    nudge = 5 / abs(TOP_MV - BOTTOM_MV)                                     # 5 mV of its travel
    assert speed(wired, reader, BOTTOM_MV) == ['speed_1']                   # at the bottom
    assert speed(wired, reader, mv_at(third + give - nudge)) == ['speed_1']  # not far enough
    assert speed(wired, reader, mv_at(third + give + nudge)) == ['speed_2']
    assert speed(wired, reader, mv_at(third - give + nudge)) == ['speed_2']  # back, not far enough
    assert speed(wired, reader, mv_at(third - give - nudge)) == ['speed_1']
    assert speed(wired, reader, TOP_MV) == ['speed_3']
    assert speed(wired, reader, mv_at(0.5)) == ['speed_2']


def test_no_band_before_the_slider_is_read(wired, reader):
    assert speed(wired, reader, None) == []


def test_lines_that_are_not_raw_lines_are_refused(reader):
    for text in ('', 'hello', 'AT', 'RAW seq=x bits=0101 adc=1,2,3',
                 'RAW seq=1 bits=0121 adc=1,2,3', 'RAW seq=1 bits=01 adc=a,b'):
        assert pw.parse_line(text) is None, text
    short = pw.parse_line('RAW seq=1 bits=0101 adc=1,2,3')
    assert short is not None and reader.joy(short) is None


def test_a_raw_line_parses(reader):
    reading = pw.parse_line('RAW seq=7 bits=' + '1' * 40 + ' adc=1,-,3\n')
    assert reading.seq == 7 and reading.adc_mv == (1, None, 3) and len(reading.bits) == 40
    assert reading.enc is None and reading.enc_missed is None
    reading = pw.parse_line('RAW seq=7 bits=' + '1' * 40 + ' adc=1,-,3 enc=-12 encmiss=4')
    assert reading.enc == -12 and reading.enc_missed == 4


# --- reads no hand could make (control-panel.md s19) ---------------------------

def bits_line(bits):
    return f'RAW seq=0 bits={"".join(bits)} adc={BOTTOM_MV},{BOTTOM_MV},{BOTTOM_MV}'


def why(wired, text):
    return pw.impossible(wired[0], pw.parse_line(text))


def test_every_input_pressed_is_no_hands_doing(wired):
    """The panel turned over, 2026-12-01: all 40 LOW for 40 ms to 0.9 s (s14)."""
    assert why(wired, bits_line('0' * 40)) == 'every input pressed'


def test_the_flexed_boards_read_is_no_hands_doing(wired):
    """s14's board-flex fault: IR5's own eight right (here four switches on,
    the knobs in the middle), every input after them pressed. The sticks,
    on IR2-IR4, give it away."""
    bits = ['1'] * 8 + ['0'] * 32
    for pin in ('IR5.H', 'IR5.E', 'IR5.G', 'IR5.F'):
        bits[position(pin)] = '0'
    both = 'up and down, left and right at once'
    assert why(wired, bits_line(bits)) == f'stick j1 {both}; stick j2 {both}; stick j3 {both}'


@pytest.mark.parametrize('chip, caught', [
    ('IR5', 'the head knob at both ends; the mode knob at both ends'),
    ('IR4', 'stick j3 up and down, left and right at once'),
    ('IR3', 'stick j1 up and down, left and right at once'),
    ('IR2', 'stick j2 up and down, left and right at once'),
    ('IR1', None),
])
def test_one_chip_all_pressed_is_caught_where_it_holds_a_stick_or_the_knobs(wired, chip, caught):
    """s12's IR1 with its load pin loose read all eight pressed. IR1 holds
    the gripper's two buttons, forward and backward and the encoder: all of
    them a hand can press at once, so that one is not caught."""
    assert why(wired, line(*(f'{chip}.{letter}' for letter in 'ABCDEFGH'))) == caught


@pytest.mark.parametrize('stick', sorted(MEASURED_STICKS))
def test_a_stick_two_opposite_ways_is_no_hands_doing_and_a_diagonal_is(wired, stick):
    up, down, left, right = MEASURED_STICKS[stick]
    assert why(wired, line(up, down)) == f'stick {stick} up and down at once'
    assert why(wired, line(left, right)) == f'stick {stick} left and right at once'
    for diagonal in ((up, left), (up, right), (down, left), (down, right)):
        assert why(wired, line(*diagonal)) is None, diagonal


@pytest.mark.parametrize('knob', sorted(MEASURED_KNOBS))
def test_a_knob_at_both_ends_is_no_hands_doing(wired, knob):
    assert why(wired, line(*MEASURED_KNOBS[knob])) == f'the {knob} knob at both ends'


def test_a_busy_panel_is_still_a_hands_doing(wired, reader):
    """Every button and switch at once, every stick on a diagonal, each knob
    at one end, the encoder's pins both low: a lot, but all of it a hand's.
    And at rest, nothing pressed at all."""
    pins = (list(MEASURED_BUTTONS.values()) + list(MEASURED_KNOB)
            + [p for up, down, left, right in MEASURED_STICKS.values() for p in (up, left)]
            + [left for left, right in MEASURED_KNOBS.values()])
    assert len(pins) == len(set(pins)) == 15 + 2 + 6 + 2
    assert why(wired, line(*pins)) is None
    assert why(wired, line()) is None
    # Read as it is: every button held (switch 6 is flipped, so not it).
    buttons = set(MEASURED_BUTTONS) - {'switch_6'}
    assert buttons <= held(wired, *reader.joy(pw.parse_line(line(*pins))))[0]


def test_a_line_of_the_wrong_length_is_left_to_the_reader(wired, reader):
    assert why(wired, 'RAW seq=1 bits=0000 adc=1,2,3') is None
    assert reader.joy(pw.parse_line('RAW seq=1 bits=0000 adc=1,2,3')) is None


# --- the knob ------------------------------------------------------------------

def test_the_driver_tells_the_pi_where_the_knob_is(wired):
    a, b = map(position, MEASURED_KNOB)
    assert pw.hello(wired[0]) == f'ENCODER a={a} b={b}\n' == 'ENCODER a=37 b=38\n'


def knob_held(wired, reader, enc, now):
    on = held(wired, *joy(reader, enc=enc, now=now))[0]
    return sorted(n for n in on if n.startswith('knob_'))


def test_a_click_holds_its_button_for_a_moment(wired, reader):
    assert knob_held(wired, reader, 0, 0.0) == []                # the first count is a baseline
    assert knob_held(wired, reader, 1, 1.0) == []                # one step is half a click
    assert knob_held(wired, reader, 2, 1.1) == ['knob_cw']       # count up is clockwise (s14)
    assert knob_held(wired, reader, 2, 1.1 + pw.KNOB_HOLD_S - 0.01) == ['knob_cw']
    assert knob_held(wired, reader, 2, 1.1 + pw.KNOB_HOLD_S + 0.01) == []


def test_turning_back_lets_go_at_once(wired, reader):
    knob_held(wired, reader, 0, 0.0)
    assert knob_held(wired, reader, 2, 1.0) == ['knob_cw']
    assert knob_held(wired, reader, 0, 1.02) == ['knob_ccw']


def test_a_new_connection_is_a_new_baseline(wired, reader):
    knob_held(wired, reader, 50, 0.0)
    reader.restart()
    assert knob_held(wired, reader, 0, 1.0) == []                # the Pi counts from 0 again
    assert knob_held(wired, reader, 2, 1.1) == ['knob_cw']


def test_a_jump_is_a_restarted_count_not_a_turn(wired, reader):
    knob_held(wired, reader, 0, 0.0)
    assert knob_held(wired, reader, pw.KNOB_JUMP + 2, 1.0) == []


def test_no_count_means_no_turn(wired, reader):
    knob_held(wired, reader, 0, 0.0)
    assert knob_held(wired, reader, None, 1.0) == []
    assert knob_held(wired, reader, 8, 1.1) == []                # a baseline again


def test_a_skipped_line_starts_the_knobs_count_again(wired, reader):
    """What the Pi counted through a bad read is not a turn (s19)."""
    unskipped = pw.PanelReader(*wired)
    knob_held(wired, unskipped, 0, 0.0)
    assert knob_held(wired, unskipped, 4, 1.0) == ['knob_cw']    # without it, a turn
    knob_held(wired, reader, 0, 0.0)
    reader.skip()
    assert knob_held(wired, reader, 4, 1.0) == []                # a baseline again
    assert knob_held(wired, reader, 6, 1.1) == ['knob_cw']


def panel_data(**changes):
    """panel.yaml as data, with `a__b=value` set (or deleted, for None)."""
    data = yaml.safe_load((gp.GAMEPAD_DIR / 'panel.yaml').read_text(encoding='utf-8'))
    for key, value in changes.items():
        target = data
        *path, last = key.split('__')
        for part in path:
            target = target[part]
        if value is None:
            del target[last]
        else:
            target[last] = value
    return data


def bad_wiring(**changes):
    with pytest.raises(pw.WiringError) as error:
        pw.from_dict(panel_data(**changes))
    return str(error.value)


def test_a_pin_used_twice_is_refused():
    assert 'IR4.H is also' in bad_wiring(wiring__buttons__switch_3='IR4.H')


@pytest.mark.parametrize('flipped, problem', [
    (['nothing'], "no button called 'nothing'"),
    (['switch_1'], 'which the Pi reads for itself'),
    ('switch_6', 'a list of buttons'),
])
def test_a_flipped_list_that_cannot_work_is_refused(flipped, problem):
    assert problem in bad_wiring(wiring__flipped=flipped)


def test_a_pin_off_the_chain_is_refused():
    assert 'not a pin of a chip' in bad_wiring(wiring__buttons__switch_3='IR9.A')


def test_an_index_nothing_reads_is_refused():
    assert 'comes out of nothing' in bad_wiring(buttons__extra=30)


def test_a_wired_control_with_no_index_is_refused():
    assert 'which has no index' in bad_wiring(buttons__switch_2=None)


# --- the engine: a switch instead of an on/off button ------------------------------

class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def mapper(layout):
    made = gp.GamepadMapper(layout)
    made.set_mode('HEAD')
    made.set_speed('normal')
    made.set_joints(JOINTS)
    made.set_selected_joint('joint2')
    return made


def feed(mapper, reader, *pressed, now=0.0, **kw):
    return mapper.feed(*joy(reader, *pressed, now=now, **kw), now)


def on(mapper, reader):
    out = feed(mapper, reader)
    assert out.event == gp.SWITCHED_ON
    return out


def driven(out):
    return {s: v for s, v in out.levels.items() if v}


def test_it_comes_on_when_first_heard_and_the_station_can_ignore_it(mapper, reader):
    """Switch 6 is SCREEN MODE since D-079: the panel counts whenever it is
    heard, and THE SCREEN IS IN CHARGE is its off (set_ignored)."""
    assert not mapper.on
    up = MEASURED_STICKS['j3'][0]
    on(mapper, reader)
    assert driven(feed(mapper, reader, up)) == {'linear_z': 1.0}
    mapper.set_ignored(True)
    out = mapper.refeed()
    assert out.event == gp.SWITCHED_OFF and driven(out) == {} and not mapper.on
    assert driven(feed(mapper, reader, up)) == {}
    mapper.set_ignored(False)
    assert feed(mapper, reader, up).event == gp.SWITCHED_ON
    # Held through the change: it waits to be let go.
    assert driven(feed(mapper, reader, up)) == {}
    feed(mapper, reader)
    assert driven(feed(mapper, reader, up)) == {'linear_z': 1.0}


def test_a_stick_held_when_the_panel_is_first_heard_waits_to_be_let_go(mapper, reader):
    up = MEASURED_STICKS['j3'][0]
    feed(mapper, reader, up)
    assert driven(feed(mapper, reader, up)) == {}
    feed(mapper, reader)
    assert driven(feed(mapper, reader, up)) == {'linear_z': 1.0}


def test_heard_again_it_comes_back_on(mapper, reader):
    on(mapper, reader)
    out = mapper.tick(gp.STALE_AFTER_S + 0.1)
    assert out.event == gp.LOST and not mapper.on
    assert mapper.refeed() is None
    assert feed(mapper, reader, now=5.0).event == gp.SWITCHED_ON


def test_a_layout_names_one_switch_not_both(contract):
    data = yaml.safe_load((gp.GAMEPAD_DIR / 'panel.yaml').read_text(encoding='utf-8'))
    data['on_off'] = 'big'
    with pytest.raises(gp.GamepadError, match='not both'):
        gp.from_dict(data, contract)
    del data['on_off'], data['on_while']
    with pytest.raises(gp.GamepadError, match='on_off'):
        gp.from_dict(data, contract)


def test_the_screen_mode_switch_cannot_also_be_a_control(contract):
    data = yaml.safe_load((gp.GAMEPAD_DIR / 'panel.yaml').read_text(encoding='utf-8'))
    data['modes']['HEAD']['press']['switch_6'] = 'halt'
    with pytest.raises(gp.GamepadError, match='SCREEN MODE switch and cannot do'):
        gp.from_dict(data, contract)


def test_triggers_are_needed_only_by_a_layout_with_layers(contract):
    data = yaml.safe_load((gp.GAMEPAD_DIR / 'panel.yaml').read_text(encoding='utf-8'))
    gp.from_dict(data, contract)          # no triggers, no layers: fine
    data['modes']['HEAD']['sticks']['lt'] = {'j2_x': 'head_turn'}
    with pytest.raises(gp.GamepadError, match='no lt'):
        gp.from_dict(data, contract)


# --- what each control does: Point the head -----------------------------------------

@pytest.mark.parametrize('stick, pin_index, semantic, value', [
    ('j2', 0, 'linear_z', 1.0), ('j2', 2, 'linear_y', 1.0),
    ('j3', 0, 'head_nod', 1.0), ('j3', 3, 'head_turn', -1.0),
    ('j1', 1, 'head_tilt', -1.0), ('j1', 2, 'head_yaw', 1.0),
])
def test_point_the_head_sticks(mapper, reader, stick, pin_index, semantic, value):
    """Move, Aim, and Tilt and turn: the plan's three sticks (s3), with
    Tilt and turn on J1, Move on J2 and Aim on J3 (the user, 2026-12-04)."""
    on(mapper, reader)
    pin = MEASURED_STICKS[stick][pin_index]
    assert driven(feed(mapper, reader, pin)) == {semantic: value}


@pytest.mark.parametrize('button, semantic, value', [
    ('forward', 'linear_x', 1.0), ('backward', 'linear_x', -1.0),
    # A1 and A4 swapped jobs (the user, 2026-10-24).
    ('a4', 'gripper', 1.0), ('a2', 'gripper', -1.0),
    ('a3', 'head_swing', 1.0), ('a1', 'head_swing', -1.0),
])
def test_point_the_head_held_buttons(mapper, reader, button, semantic, value):
    on(mapper, reader)
    assert driven(feed(mapper, reader, MEASURED_BUTTONS[button])) == {semantic: value}


@pytest.mark.parametrize('pins, presses', [
    (('square_3',), ['go_home']),
    (('square_2',), ['park']),               # Go to rest
    (('square_1',), []),                     # Switch joint: only in One joint
    (('big',), ['halt']),
])
def test_point_the_head_presses(mapper, reader, pins, presses):
    on(mapper, reader)
    out = feed(mapper, reader, *(MEASURED_BUTTONS[p] for p in pins))
    assert out.presses == presses


def test_the_knob_spins_the_gripper_a_moment_per_click(mapper, reader):
    on(mapper, reader)
    feed(mapper, reader, enc=0, now=1.0)
    assert driven(feed(mapper, reader, enc=2, now=1.1)) == {'head_spin': -1.0}
    assert driven(feed(mapper, reader, enc=2, now=1.1 + pw.KNOB_HOLD_S + 0.01)) == {}
    assert driven(feed(mapper, reader, enc=0, now=2.0)) == {'head_spin': 1.0}


def test_the_head_knob_sends_a_lock_when_it_moves_and_only_then(mapper, reader):
    left, right = MEASURED_KNOBS['head']
    on(mapper, reader)
    assert feed(mapper, reader, left).presses == ['heading_lock_down']
    assert feed(mapper, reader, left).presses == []          # held: not again
    assert feed(mapper, reader).presses == ['heading_lock_free']
    assert feed(mapper, reader, right).presses == ['heading_lock_horizontal']


def test_the_mode_knob_turned_left_is_one_joint_and_right_assisted(mapper, reader):
    """Right is Assisted since 2026-12-01 (the user: "knob does not turn on
    assisted mode"); until then it did nothing."""
    left, right = MEASURED_KNOBS['mode']
    on(mapper, reader)
    assert feed(mapper, reader, left).mode == 'JOINT_EDIT'
    assert feed(mapper, reader).mode is None             # middle: here already
    assert feed(mapper, reader, right).mode == 'ASSIST'


def test_the_speed_slider_asks_for_each_speed_as_it_moves(mapper, reader):
    on(mapper, reader)
    feed(mapper, reader, adc=(BOTTOM_MV, 0, 0))
    assert feed(mapper, reader, adc=(mv_at(0.5), 0, 0)).presses == ['speed_normal']
    assert feed(mapper, reader, adc=(TOP_MV, 0, 0)).presses == ['speed_fast']
    assert feed(mapper, reader, adc=(BOTTOM_MV, 0, 0)).presses == ['speed_slow']


def test_ignored_and_nothing_but_freeze_does_anything(mapper, reader):
    """The big button freezes whatever the station says of the panel (D-072,
    D-079): "freezes arm if any freeze button anywhere is pushed" (the user,
    2026-11-18). Switch 6 is left out: it is SCREEN MODE, tested below."""
    mapper.set_ignored(True)
    every = [*MEASURED_BUTTONS.values(), *MEASURED_KNOBS['head'][:1]]
    every = [p for p in every if p != MEASURED_BUTTONS['switch_6']]
    out = feed(mapper, reader, *every, MEASURED_STICKS['j3'][0])
    assert driven(out) == {} and out.presses == ['halt'] and out.mode is None
    without_big = [p for p in every if p != MEASURED_BUTTONS['big']]
    out = feed(mapper, reader, *without_big, MEASURED_STICKS['j3'][0])
    assert out.presses == []


# --- One joint ----------------------------------------------------------------------

@pytest.fixture
def one_joint(mapper, reader):
    mapper.set_mode('JOINT_EDIT')
    on(mapper, reader)
    return mapper


@pytest.mark.parametrize('stick', sorted(MEASURED_STICKS))
def test_in_one_joint_every_stick_moves_the_joint(one_joint, reader, stick):
    """All three feed one axis (the plan's s3): the one pushed wins, so a
    stick at rest does not cancel it, whichever order they are read in."""
    up, down, left, _ = MEASURED_STICKS[stick]
    assert driven(feed(one_joint, reader, up)) == {'joint_jog': 1.0}
    feed(one_joint, reader)
    assert driven(feed(one_joint, reader, down)) == {'joint_jog': -1.0}
    feed(one_joint, reader)
    assert driven(feed(one_joint, reader, left)) == {}


def test_in_one_joint_square_1_switches_joint_and_square_2_goes_to_rest(one_joint, reader):
    assert feed(one_joint, reader, MEASURED_BUTTONS['square_1']).joint == 'joint3'
    feed(one_joint, reader)
    assert feed(one_joint, reader, MEASURED_BUTTONS['square_2']).presses == ['park']


def test_in_one_joint_a3_and_a1_pick_the_joint_and_a4_opens(one_joint, reader):
    assert feed(one_joint, reader, MEASURED_BUTTONS['a1']).joint == 'joint3'
    feed(one_joint, reader)
    assert feed(one_joint, reader, MEASURED_BUTTONS['a3']).joint == 'joint1'
    feed(one_joint, reader)
    assert driven(feed(one_joint, reader, MEASURED_BUTTONS['a4'])) == {'gripper': 1.0}


def test_in_one_joint_the_mode_knob_middle_goes_back(one_joint, reader):
    feed(one_joint, reader, MEASURED_KNOBS['mode'][0])
    assert feed(one_joint, reader).mode == 'HEAD'


def test_in_one_joint_the_head_knob_does_nothing(one_joint, reader):
    out = feed(one_joint, reader, MEASURED_KNOBS['head'][0])
    assert out.presses == [] and out.mode is None


def test_in_one_joint_the_mode_knob_right_is_assisted(one_joint, reader):
    assert feed(one_joint, reader, MEASURED_KNOBS['mode'][1]).mode == 'ASSIST'


# --- Assisted (2026-12-01) ------------------------------------------------------------

@pytest.fixture
def assisted(mapper, reader):
    mapper.set_mode('ASSIST')
    on(mapper, reader)
    return mapper


def test_in_assisted_the_move_stick_is_local_move_and_the_others_do_nothing(assisted, reader):
    """As on the screen (schemes/default.yaml's ASSIST) and the F310's."""
    up, _, left, _ = MEASURED_STICKS['j2']
    assert driven(feed(assisted, reader, up)) == {'linear_z': 1.0}
    feed(assisted, reader)
    assert driven(feed(assisted, reader, left)) == {'linear_y': 1.0}
    for stick in ('j1', 'j3'):
        feed(assisted, reader)
        assert driven(feed(assisted, reader, MEASURED_STICKS[stick][0])) == {}


@pytest.mark.parametrize('button, semantic, value', [
    ('forward', 'assist_along', 1.0), ('backward', 'assist_along', -1.0),
    ('a4', 'gripper', 1.0), ('a2', 'gripper', -1.0),
])
def test_in_assisted_forward_and_backward_go_along_the_path(assisted, reader, button,
                                                           semantic, value):
    assert driven(feed(assisted, reader, MEASURED_BUTTONS[button])) == {semantic: value}


@pytest.mark.parametrize('button, presses', [
    ('a3', ['assist_prev']), ('a1', ['assist_next']),      # Swing left / right
    ('square_3', ['go_home']), ('square_2', ['park']), ('big', ['halt']),
    ('square_1', []),                                      # Switch joint
])
def test_in_assisted_the_presses(assisted, reader, button, presses):
    assert feed(assisted, reader, MEASURED_BUTTONS[button]).presses == presses


def test_in_assisted_the_mode_knob_goes_back_or_to_one_joint(assisted, reader):
    left, right = MEASURED_KNOBS['mode']
    assert feed(assisted, reader, right).mode is None      # turned to here
    assert feed(assisted, reader).mode == 'HEAD'
    assert feed(assisted, reader, left).mode == 'JOINT_EDIT'


def test_going_home_big_stops_and_square_3_cancels(mapper, reader):
    mapper.set_mode('HOME')
    on(mapper, reader)
    assert feed(mapper, reader, MEASURED_BUTTONS['big']).presses == ['halt']
    feed(mapper, reader)
    assert feed(mapper, reader, MEASURED_BUTTONS['square_3']).presses == ['go_home']


# --- SCREEN MODE: switch 6 off (D-079; off since 2026-12-02, SCREEN above) ---------


def screen_on(mapper, reader, *held):
    on(mapper, reader)
    out = feed(mapper, reader, SCREEN, *held)
    assert out.screen_event == gp.SWITCHED_ON and mapper.screen_on
    return out


def test_screen_mode_lets_go_of_the_arm_and_drives_nothing_on_it(mapper, reader):
    on(mapper, reader)
    up = MEASURED_STICKS['j3'][0]
    assert driven(feed(mapper, reader, up)) == {'linear_z': 1.0}
    feed(mapper, reader)
    out = feed(mapper, reader, SCREEN)
    assert out.screen_event == gp.SWITCHED_ON and out.event is None
    assert driven(out) == {} and out.screen == gp.ScreenState()
    big = MEASURED_BUTTONS['big']
    every = [p for p in MEASURED_BUTTONS.values() if p not in (SWITCH_6, big)]
    out = feed(mapper, reader, SCREEN, *every, up, MEASURED_KNOBS['mode'][0])
    assert driven(out) == {} and out.presses == [] and out.mode is None and out.joint is None


@pytest.mark.parametrize('stick, role', [('j3', 'pointer'), ('j1', 'jump'), ('j2', 'scroll')])
def test_in_screen_mode_each_stick_has_its_job_with_right_and_up_positive(
        mapper, reader, stick, role):
    up, down, left, right = MEASURED_STICKS[stick]
    screen_on(mapper, reader)
    for pin, want in ((up, (0.0, 1.0)), (down, (0.0, -1.0)),
                      (left, (-1.0, 0.0)), (right, (1.0, 0.0))):
        state = feed(mapper, reader, SCREEN, pin).screen
        assert getattr(state, role) == want, (pin, state)
        others = {'pointer', 'jump', 'scroll'} - {role}
        assert all(getattr(state, o) == (0.0, 0.0) for o in others)


def test_open_presses_while_held_and_close_goes_back_once_a_press(mapper, reader):
    screen_on(mapper, reader)
    a4, a2 = MEASURED_BUTTONS['a4'], MEASURED_BUTTONS['a2']
    assert feed(mapper, reader, SCREEN, a4).screen.click
    assert feed(mapper, reader, SCREEN, a4).screen.click
    assert not feed(mapper, reader, SCREEN).screen.click
    assert feed(mapper, reader, SCREEN, a2).screen.back
    assert not feed(mapper, reader, SCREEN, a2).screen.back      # held: once
    feed(mapper, reader, SCREEN)
    assert feed(mapper, reader, SCREEN, a2).screen.back


def test_in_screen_mode_the_freeze_button_is_kept_out_of_the_arms_presses(mapper, reader):
    """Help toggles; the station decides what it means while SCREEN MODE
    holds the arm frozen (control/screen_nav.py, ScreenFreeze)."""
    screen_on(mapper, reader)
    out = feed(mapper, reader, SCREEN, MEASURED_BUTTONS['big'])
    assert out.presses == [] and out.screen_always == ['halt']


def test_a_stick_held_as_screen_mode_goes_on_or_off_waits_to_be_let_go(mapper, reader):
    up = MEASURED_STICKS['j3'][0]
    screen_on(mapper, reader, up)
    assert feed(mapper, reader, SCREEN, up).screen.pointer == (0.0, 0.0)
    feed(mapper, reader, SCREEN)
    assert feed(mapper, reader, SCREEN, up).screen.pointer == (0.0, 1.0)
    out = feed(mapper, reader, up)
    assert out.screen_event == gp.SWITCHED_OFF and out.screen is None
    assert driven(feed(mapper, reader, up)) == {}
    feed(mapper, reader)
    assert driven(feed(mapper, reader, up)) == {'linear_z': 1.0}


def test_screen_mode_ends_when_the_panel_goes_quiet_or_is_ignored(mapper, reader):
    screen_on(mapper, reader)
    out = mapper.tick(gp.STALE_AFTER_S + 0.1)
    assert out.screen_event == gp.LOST and out.event == gp.LOST
    assert not mapper.screen_on
    out = feed(mapper, reader, SCREEN, now=5.0)
    assert out.event == gp.SWITCHED_ON and out.screen_event == gp.SWITCHED_ON
    mapper.set_ignored(True)
    out = mapper.refeed()
    assert out.event == gp.SWITCHED_OFF and out.screen_event == gp.SWITCHED_OFF
    assert out.screen is None and not mapper.screen_on


@pytest.mark.parametrize('change, problem', [
    (lambda d: d.pop('screen'), 'name both or neither'),
    (lambda d: d['screen'].update(click='big'), 'already does something else'),
    (lambda d: d['screen'].update(back='a4'), 'one button has two jobs'),
    (lambda d: d['screen'].update(jump='j3'), 'one stick has two jobs'),
    (lambda d: d['screen'].update(scroll='j9'), "no stick called 'j9'"),
    (lambda d: d.update(screen_while='big'), 'already does something else'),
])
def test_a_screen_section_that_cannot_work_is_refused(contract, change, problem):
    data = yaml.safe_load((gp.GAMEPAD_DIR / 'panel.yaml').read_text(encoding='utf-8'))
    change(data)
    with pytest.raises(gp.GamepadError, match=problem):
        gp.from_dict(data, contract)


# --- the Volume and Flashlight sliders (2026-12-01) --------------------------------

def sliders(mapper, reader, volume, flashlight, *pressed):
    """What the panel's Volume and Flashlight sliders, at these fractions
    up their travel (None: not read), send the station."""
    mv = [None if f is None else mv_at(f) for f in (0.5, flashlight, volume)]
    return feed(mapper, reader, *pressed, adc=tuple(mv)).station_levels


def test_the_sliders_say_where_they_are_once_the_panel_is_on(mapper, reader):
    on(mapper, reader)
    assert sliders(mapper, reader, 0.5, 0.25) == {'volume': 0.5, 'flashlight': 0.25}
    assert sliders(mapper, reader, 0.5, 0.25) == {}       # unmoved: nothing


def test_a_small_move_is_not_sent_and_a_bigger_one_is(mapper, reader):
    """So the ADC's noise never fights a finger on the on-screen slider."""
    on(mapper, reader)
    sliders(mapper, reader, 0.5, 0.5)
    assert sliders(mapper, reader, 0.51, 0.49) == {}
    assert sliders(mapper, reader, 0.53, 0.5) == {'volume': 0.53}


def test_each_stop_is_sent_exactly_however_little_it_moved(mapper, reader):
    on(mapper, reader)
    sliders(mapper, reader, 0.99, 0.01)
    assert sliders(mapper, reader, 1.0, 0.0) == {'volume': 1.0, 'flashlight': 0.0}
    axes, buttons = joy(reader, adc=(0, 2790, -290), now=0.0)     # past both ends
    assert mapper.feed(axes, buttons, 0.0).station_levels == {}


def test_a_slider_not_yet_read_sends_nothing(mapper, reader):
    unread = (None, None, None)
    assert feed(mapper, reader, adc=unread).event == gp.SWITCHED_ON
    assert feed(mapper, reader, adc=unread).station_levels == {}
    assert sliders(mapper, reader, 0.5, None) == {'volume': 0.5}


def test_in_screen_mode_only_volume_moves_and_ignored_nothing(mapper, reader):
    """The user, 2026-12-01: Volume "regardless" of switch 6."""
    on(mapper, reader)
    sliders(mapper, reader, 0.5, 0.5)
    feed(mapper, reader, SCREEN)
    assert sliders(mapper, reader, 0.9, 0.9, SCREEN) == {'volume': 0.9}
    assert sliders(mapper, reader, 0.0, 0.1, SCREEN) == {'volume': 0.0}
    # Switch 6 off, that message alone; then the Flashlight's slider catches up.
    assert sliders(mapper, reader, 0.0, 0.1) == {}
    assert sliders(mapper, reader, 0.0, 0.1) == {'flashlight': 0.1}
    mapper.set_ignored(True)
    mapper.refeed()
    assert sliders(mapper, reader, 0.1, 0.1) == {}


def test_heard_again_the_sliders_say_where_they_are_again(mapper, reader):
    on(mapper, reader)
    sliders(mapper, reader, 0.5, 0.5)
    mapper.tick(gp.STALE_AFTER_S + 0.1)
    feed(mapper, reader, now=5.0)                            # on again
    assert sliders(mapper, reader, 0.5, 0.5) == {'volume': 0.5, 'flashlight': 0.5}


@pytest.mark.parametrize('levels, problem', [
    ({'pot_9': 'volume'}, "no axis called 'pot_9'"),
    ({'pot_1': 'lights'}, "'lights' is not one of"),
    ({'pot_1': 'volume', 'pot_3': 'volume'}, 'two sliders move volume'),
])
def test_a_levels_section_that_cannot_work_is_refused(contract, levels, problem):
    with pytest.raises(gp.GamepadError, match=problem):
        gp.from_dict(panel_data(levels=levels), contract)


@pytest.mark.parametrize('screen_levels, problem', [
    (['lights'], "no slider in levels: moves 'lights'"),
    ('volume', 'screen_levels must be a list'),
])
def test_a_screen_levels_list_that_cannot_work_is_refused(contract, screen_levels, problem):
    with pytest.raises(gp.GamepadError, match=problem):
        gp.from_dict(panel_data(levels={'pot_1': 'volume'}, screen_levels=screen_levels),
                     contract)


def test_the_panel_names_volume_alone_for_screen_mode(layout):
    assert layout.screen_levels == ('volume',)


# --- through the on-screen panel, and the MISSION LOG -------------------------------

@pytest.fixture
def shell(qapp, tmp_path):
    from arm_station.missions.store import MissionStore
    return ShellController(
        mission_store=MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'none'))


def log_titles(shell):
    strip = shell.ops_view.log_panel
    rows = [strip.history.item(i).text() for i in range(strip.history.count())]
    return [row.split('   ', 1)[1] for row in reversed(rows)]


def test_it_moves_the_on_screen_controls_and_the_log_says_so(shell, contract, layout, reader, qapp):
    panel = ControlPanel(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    panel.set_mode('HEAD')
    sent = []
    panel.joy_ready.connect(lambda a, b: sent.append(a))
    clock = Clock()
    physical = GamepadInput(panel, layout, clock=clock, on_event=shell.note_panel)
    physical.set_mode('HEAD')
    physical.on_joy(*joy(reader))
    physical.on_joy(*joy(reader, MEASURED_STICKS['j3'][2]))
    panel.tick()
    assert sent[-1][contract.axis_index('head_turn', 'HEAD')] == 1.0
    physical.set_ignored(True)
    physical.set_ignored(False)
    clock.now += gp.STALE_AFTER_S + 0.1
    physical.tick()
    assert log_titles(shell)[-4:] == ['CONTROL PANEL ON', 'CONTROL PANEL OFF',
                                      'CONTROL PANEL ON', 'CONTROL PANEL DISCONNECTED']


def test_the_sliders_move_the_on_screen_volume_and_flashlight(contract, layout, reader, qapp):
    panel = ControlPanel(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    panel.set_mode('HEAD')
    physical = GamepadInput(panel, layout, clock=Clock())
    physical.set_mode('HEAD')
    physical.on_joy(*joy(reader))
    physical.on_joy(*joy(reader, adc=(BOTTOM_MV, mv_at(0.25), mv_at(0.75))))
    assert panel.volume.level == 0.75 and panel.flashlight.level == 0.25
    panel.volume.set_level(0.1)                     # a finger on the screen
    physical.on_joy(*joy(reader, adc=(BOTTOM_MV, mv_at(0.25), mv_at(0.75))))
    assert panel.volume.level == 0.1                # the slider left alone


# --- the link to the Pi --------------------------------------------------------------

def serve_once(lines):
    """A one-shot panel on localhost: sends the lines, then hangs up."""
    server = socket.socket()
    server.bind(('127.0.0.1', 0))
    server.listen(1)

    def run():
        conn, _ = server.accept()
        with conn:
            for text in lines:
                conn.sendall(text.encode('ascii'))
        server.close()
    threading.Thread(target=run, daemon=True).start()
    return server.getsockname()[1]


def test_the_link_hands_over_whole_lines_and_says_when_it_drops():
    port = serve_once(['RAW seq=1 bits=1 ad', 'c=1,2,3\nRAW seq=2 bits=0 adc=-\n', 'tail'])
    got, states, tries = [], [], []

    def keep_going():
        return len(tries) < 1

    link.run('127.0.0.1', port, got.append, states.append, keep_going,
             sleep=tries.append)
    assert got == ['RAW seq=1 bits=1 adc=1,2,3', 'RAW seq=2 bits=0 adc=-']
    assert states == [link.CONNECTED, link.OFFLINE]
    assert tries == [link.RETRY_STEP_S]


def test_the_link_calls_back_after_each_failed_attempt():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        pokes, tries = [], []
        link.run('127.0.0.1', probe.getsockname()[1], lambda _: None, lambda _: None,
                 lambda: len(pokes) < 2, sleep=tries.append, on_retry=lambda: pokes.append(1))
    assert len(pokes) == 2


# --- starting the panel's program over ssh (D-048) ---------------------------------

class FakeSsh:
    """A stand-in for the ssh process: running until told otherwise."""

    def __init__(self, cmd, stdin, stdout, stderr):
        self.cmd = cmd
        self.script = stdin.read()
        self.code = None
        self.terminated = False

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated = True
        self.code = -15

    def wait(self, timeout=None):
        return self.code

    def kill(self):
        self.code = -9


@pytest.fixture
def starter(tmp_path):
    script = tmp_path / 'panel_sender.py'
    script.write_text('print("the sender")\n')
    clock = Clock()
    said, made = [], []

    def popen(*args, **kw):
        made.append(FakeSsh(*args, **kw))
        return made[-1]
    s = panel_starter.SenderStarter('192.168.0.73', 'pi', 9200, script, said.append,
                                    log_path=tmp_path / 'pi.log', popen=popen, clock=clock)
    return s, clock, said, made


def test_the_first_poke_starts_the_sender_over_ssh(starter):
    s, clock, said, made = starter
    s.poke()
    assert len(made) == 1
    assert made[0].cmd[0] == 'ssh' and 'BatchMode=yes' in made[0].cmd
    assert made[0].cmd[-2:] == ['pi@192.168.0.73', 'python3 -u - --port 9200']
    assert made[0].script == b'print("the sender")\n'
    assert said == ['starting the panel program on pi@192.168.0.73 over ssh']


def test_a_starting_sender_is_left_to_start(starter):
    s, clock, said, made = starter
    s.poke()
    clock.now += panel_starter.STUCK_S - 1
    s.poke()
    assert len(made) == 1


def test_an_ended_ssh_says_why_once_and_is_not_restarted_too_soon(starter, tmp_path):
    s, clock, said, made = starter
    s.poke()
    (tmp_path / 'pi.log').write_text('ssh: connect to host 192.168.0.73 port 22: No route to host\n')
    made[0].code = 255
    clock.now += 1
    s.poke()
    assert len(made) == 1                                    # too soon
    assert said[-1].endswith('ssh ended (255): ssh: connect to host 192.168.0.73 '
                             'port 22: No route to host')
    clock.now = panel_starter.RESTART_S + 0.1
    s.poke()
    assert len(made) == 2
    made[1].code = 255
    clock.now += panel_starter.RESTART_S + 0.1
    s.poke()
    assert len(made) == 3 and len(said) == 2                 # the same reason, not said again


def test_a_stuck_sender_is_started_again(starter):
    s, clock, said, made = starter
    s.poke()
    clock.now += panel_starter.STUCK_S + 1
    s.poke()
    assert made[0].terminated and len(made) == 2


def test_stopping_ends_the_ssh(starter):
    s, clock, said, made = starter
    s.poke()
    s.stop()
    assert made[0].terminated
    s.stop()                                                 # twice is fine


def test_a_stop_is_noticed_between_steps_of_the_retry_wait():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        tries = []
        link.run('127.0.0.1', probe.getsockname()[1], lambda _: None, lambda _: None,
                 lambda: len(tries) < 3, sleep=tries.append)
    assert tries == [link.RETRY_STEP_S] * 3
    assert link.RETRY_S / link.RETRY_STEP_S > 3      # so it stopped part way through


def test_the_link_says_where_the_knob_is_on_every_connection():
    server = socket.socket()
    server.bind(('127.0.0.1', 0))
    server.listen(1)
    heard = []

    def run():
        conn, _ = server.accept()
        with conn:
            conn.settimeout(2.0)
            heard.append(conn.recv(100))
        server.close()
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    tries = []
    link.run('127.0.0.1', server.getsockname()[1], lambda _: None, lambda _: None,
             lambda: len(tries) < 1, sleep=tries.append, hello=b'ENCODER a=25 b=26\n')
    thread.join(2.0)
    assert heard == [b'ENCODER a=25 b=26\n']


def test_the_link_says_offline_once_while_nobody_answers():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]      # bound, never listening: refused
        states, tries = [], []
        link.run('127.0.0.1', port, lambda _: None, states.append,
                 lambda: len(tries) < 3, sleep=tries.append)
    assert states == [link.OFFLINE] and len(tries) == 3


# --- the node's settings and counts --------------------------------------------------

def test_panel_toml_is_per_machine_under_xdg_config(monkeypatch, tmp_path):
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    assert panel_node.panel_path() == tmp_path / 'arm_station' / 'panel.toml'


def test_panel_toml_settings(tmp_path):
    path = tmp_path / 'panel.toml'
    path.write_text('host = "192.168.0.73"\n', encoding='utf-8')
    assert panel_node.read_settings(path) == ('192.168.0.73', panel_node.DEFAULT_PORT, None)
    path.write_text('host = "192.168.0.73"\nport = 9200\nssh_user = "pi"\n', encoding='utf-8')
    assert panel_node.read_settings(path) == ('192.168.0.73', 9200, 'pi')
    path.write_text('host = "x"\nssh_user = ""\n', encoding='utf-8')
    with pytest.raises(ValueError, match='ssh_user'):
        panel_node.read_settings(path)
    path.write_text('host = "x"\nport = 70000\n', encoding='utf-8')
    with pytest.raises(ValueError, match='port'):
        panel_node.read_settings(path)
    path.write_text('port = 9200\n', encoding='utf-8')
    with pytest.raises(ValueError, match='host'):
        panel_node.read_settings(path)


@pytest.mark.parametrize('signum', [signal.SIGINT, signal.SIGTERM])
def test_the_driver_stops_cleanly_mid_stream(tmp_path, signum):
    """A real panel_driver, fed lines by a local fake panel, then signalled.

    Under rclpy's own handlers SIGTERM, which kill_sim.sh sends, shut the
    context down and the next line's publish() raised: a traceback and exit
    1 at every station close (2026-10-23). Against that code the SIGTERM case
    fails and the SIGINT one passes (rclpy also raises KeyboardInterrupt,
    which it caught). Private domain, and the lines have switch 5 off, so
    even a leak would be a panel switched off.
    """
    server = socket.socket()
    server.bind(('127.0.0.1', 0))
    server.listen(1)
    accepted, done = threading.Event(), threading.Event()

    def serve():
        conn, _ = server.accept()
        accepted.set()
        with conn:
            while not done.is_set():
                try:
                    conn.sendall((line() + '\n').encode('ascii'))
                except OSError:
                    return
                time.sleep(0.02)
    threading.Thread(target=serve, daemon=True).start()

    (tmp_path / 'arm_station').mkdir()
    (tmp_path / 'arm_station' / 'panel.toml').write_text(
        f'host = "127.0.0.1"\nport = {server.getsockname()[1]}\n', encoding='utf-8')
    env = dict(os.environ, XDG_CONFIG_HOME=str(tmp_path), ROS_DOMAIN_ID='87',
               ROS_AUTOMATIC_DISCOVERY_RANGE='LOCALHOST')
    env.pop('FASTRTPS_DEFAULT_PROFILES_FILE', None)
    # From the package's own folder, so the child imports what this test did.
    import arm_station
    proc = subprocess.Popen(
        [sys.executable, '-c', 'import sys; from arm_station.panel import node; sys.exit(node.main())'],
        cwd=Path(arm_station.__file__).resolve().parents[1], env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert accepted.wait(15), 'the driver never connected'
        time.sleep(0.5)                       # lines flowing
        proc.send_signal(signum)
        _, err = proc.communicate(timeout=5)
    finally:
        done.set()
        server.close()
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 0, err
    assert 'Traceback' not in err, err


def test_lost_lines_are_counted_across_the_wrap():
    counter = panel_node.LineCounter()
    for seq in (65533, 65534, 1, 2):
        counter.saw(seq)
    assert counter.lines == 4 and counter.lost == 2
    counter.restart()
    counter.saw(100)
    assert counter.lost == 2


# --- bad reads: dropped, and logged (control-panel.md s19) -------------------------

WALL = 1764707190.125      # what BadReads is told the wall clock says


def bad_run(watch, reasons, start=10.0, every=0.02):
    """Feed one line a step; what it logged, and the time after the last."""
    logged, now = [], start
    for reason in reasons:
        logged += watch.step(reason, now)
        now += every
    return logged, now


def test_a_short_run_is_one_line_when_it_ends():
    watch = panel_node.BadReads(wall=lambda: WALL)
    assert bad_run(watch, [None] * 5)[0] == []
    logged, now = bad_run(watch, ['every input pressed'] * 15)
    assert logged == []                                       # nothing while it lasts
    logged = watch.step(None, now)
    assert logged == [f'the panel read what no hand can make from '
                      f'{panel_node.clock_time(WALL)} for 0.30 s (15 lines, none used), '
                      'until it read right again: every input pressed']
    assert watch.step(None, now + 0.02) == [] and watch.runs == 1


def test_the_clock_time_has_its_milliseconds():
    assert panel_node.clock_time(WALL).endswith('.125')
    assert panel_node.clock_time(WALL) == time.strftime(
        '%H:%M:%S', time.localtime(WALL)) + '.125'


def test_a_run_that_stays_is_logged_while_it_stays_once():
    watch = panel_node.BadReads(wall=lambda: WALL)
    logged, now = bad_run(watch, ['every input pressed'] * 100)    # 2 s
    assert len(logged) == 1, logged
    assert logged[0].startswith(f'the panel has read what no hand can make since '
                                f'{panel_node.clock_time(WALL)}, 1.0 s: every input pressed.')
    assert 'for 2.00 s (100 lines, none used)' in watch.step(None, now)[0]


def test_a_run_says_each_kind_it_held_and_counts_past_three():
    watch = panel_node.BadReads(wall=lambda: WALL)
    _, now = bad_run(watch, ['a', 'b', 'a', 'c', 'd', 'e'])
    assert watch.step(None, now)[0].endswith(': a; b; c; and 2 other kinds')


def test_a_run_cut_by_the_link_is_logged_then():
    watch = panel_node.BadReads(wall=lambda: WALL)
    _, now = bad_run(watch, ['every input pressed'] * 3)
    assert watch.end(now, until='the link dropped')[0].endswith(
        '(3 lines, none used), until the link dropped: every input pressed')
    assert watch.end(now) == []


def test_bad_reads_are_counted_with_the_lines():
    counter = panel_node.LineCounter()
    counter.saw(1)
    counter.saw(2)
    counter.ignored += 1
    assert str(counter) == '2 lines, 0 lost, 0 not understood, 1 ignored as bad reads'


# A listener on the driver's topic, printing each message's buttons. In a
# process of its own, with the driver's environment, so the two find each
# other as the driver finds the GUI.
LISTENER = '''
import sys
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Joy
rclpy.init()
node = Node('panel_bad_read_listener')
node.create_subscription(
    Joy, sys.argv[1], lambda m: print(''.join(map(str, m.buttons)), flush=True),
    qos_profile_sensor_data)
rclpy.spin(node)
'''
BAD_LINES = 15


def test_the_driver_publishes_no_bad_read_and_logs_it(tmp_path):
    """A real panel_driver, fed by a local fake panel: good lines, then
    BAD_LINES with every input LOW (the panel turned over, s14), then good
    again, while a listener prints every message it publishes. No message
    holds the big Help / Freeze button, which every bad line presses, and
    the driver's log says the run's length in lines. Private domain, and
    nothing here would reach the arm: the GUI reads this topic, not teleop."""
    big = pw.load()[2]['big']
    server = socket.socket()
    server.bind(('127.0.0.1', 0))
    server.listen(1)
    heard, after = [], {}
    sent_bad, done = threading.Event(), threading.Event()

    def serve():
        conn, _ = server.accept()
        seq = 0

        def send(text):
            nonlocal seq
            conn.sendall((text.replace('seq=0', f'seq={seq}', 1) + '\n').encode('ascii'))
            seq += 1
            time.sleep(0.02)
        with conn:
            try:
                while len(heard) < 5 and not done.is_set():      # the listener hears it
                    send(line())
                for _ in range(BAD_LINES):
                    send(bits_line('0' * 40))
                after['from'] = len(heard)
                sent_bad.set()
                while not done.is_set():
                    send(line())
            except OSError:
                return
    threading.Thread(target=serve, daemon=True).start()

    (tmp_path / 'arm_station').mkdir()
    (tmp_path / 'arm_station' / 'panel.toml').write_text(
        f'host = "127.0.0.1"\nport = {server.getsockname()[1]}\n', encoding='utf-8')
    # Its log in tmp_path, not ~/.ros/log: a search there for a real
    # panel's bad reads must not find this test's (control-panel.md s19).
    env = dict(os.environ, XDG_CONFIG_HOME=str(tmp_path), ROS_DOMAIN_ID='89',
               ROS_AUTOMATIC_DISCOVERY_RANGE='LOCALHOST',
               ROS_LOG_DIR=str(tmp_path / 'ros_log'))
    env.pop('FASTRTPS_DEFAULT_PROFILES_FILE', None)
    import arm_station
    here = Path(arm_station.__file__).resolve().parents[1]
    listener = subprocess.Popen([sys.executable, '-c', LISTENER, panel_node.TOPIC],
                                cwd=here, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)

    def listen():
        for text in iter(listener.stdout.readline, ''):
            heard.append(text)
    threading.Thread(target=listen, daemon=True).start()
    driver = 'import sys; from arm_station.panel import node; sys.exit(node.main())'
    proc = subprocess.Popen(
        [sys.executable, '-c', driver],
        cwd=here, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert sent_bad.wait(30), f'the listener heard {len(heard)} messages'
        end = time.monotonic() + 10
        while len(heard) < after['from'] + 10 and time.monotonic() < end:
            time.sleep(0.05)
        proc.send_signal(signal.SIGINT)
        _, err = proc.communicate(timeout=5)
    finally:
        done.set()
        server.close()
        for child in (proc, listener):
            if child.poll() is None:
                child.kill()
        listener.wait(timeout=5)
    assert proc.returncode == 0, err
    assert len(heard) >= after['from'] + 10, (len(heard), after)   # heard on both sides
    assert [m for m in heard if m.strip()[big] != '0'] == []
    said = f'({BAD_LINES} lines, none used), until it read right again: every input pressed'
    assert said in err, err
    logs = list((tmp_path / 'ros_log').glob('*.log'))
    assert any(said in f.read_text(encoding='utf-8') for f in logs), logs


# --- the Pi's end: its line is the one the station reads -----------------------------

@pytest.fixture
def sender(monkeypatch):
    """scripts/panel_sender.py, imported with its hardware stubbed out."""
    rpi = types.ModuleType('RPi')
    rpi.GPIO = types.ModuleType('RPi.GPIO')
    monkeypatch.setitem(sys.modules, 'RPi', rpi)
    monkeypatch.setitem(sys.modules, 'RPi.GPIO', rpi.GPIO)
    monkeypatch.setitem(sys.modules, 'smbus', types.ModuleType('smbus'))
    spec = importlib.util.spec_from_file_location('panel_sender', SENDER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_senders_line_is_what_the_station_parses(sender, reader):
    bits = [1] * 40
    bits[position(MEASURED_BUTTONS['switch_6'])] = 0
    text = sender.format_line(65535, bits, [400, None, 3300])
    reading = pw.parse_line(text)
    assert reading == pw.Reading(seq=65535, bits=tuple(bits), adc_mv=(400, None, 3300))
    assert reader.joy(reading) is not None


def bits_with(a, b, knob_a=25, knob_b=26):
    raw = [1] * 40
    raw[knob_a], raw[knob_b] = a, b
    return raw


def test_the_sender_counts_the_knob_in_both_directions(sender):
    knob = sender.encoder_from('ENCODER a=25 b=26', bits_with(0, 0))
    for a, b in ((0, 1), (1, 1), (1, 0), (0, 0)):
        knob.update(bits_with(a, b))
    assert (knob.count, knob.missed) == (4, 0)
    for a, b in ((1, 0), (1, 1), (0, 1), (0, 0)):
        knob.update(bits_with(a, b))
    assert (knob.count, knob.missed) == (0, 0)


def test_the_sender_counts_a_step_it_missed_and_does_not_guess(sender):
    knob = sender.encoder_from('ENCODER a=25 b=26', bits_with(0, 0))
    knob.update(bits_with(1, 1))         # both changed between two scans
    assert (knob.count, knob.missed) == (0, 1)


def test_the_sender_takes_only_a_sensible_encoder_line(sender):
    raw = bits_with(1, 1)
    for text in ('ENCODER a=25', 'ENCODER a=25 b=25', 'ENCODER a=25 b=40', 'hello'):
        assert sender.encoder_from(text, raw) is None, text
    assert sender.encoder_from('ENCODER a=25 b=26\r', raw) is not None


def test_the_senders_knob_count_is_what_the_station_reads(sender, wired):
    knob = sender.encoder_from(pw.hello(wired[0]), bits_with(1, 1))
    knob.count, knob.missed = -7, 3
    reading = pw.parse_line(sender.format_line(5, bits_with(1, 1), [1, 2, 3], knob))
    assert (reading.enc, reading.enc_missed) == (-7, 3)


def test_the_knob_turned_each_way_is_a_click_that_way(sender, wired, reader):
    """Turned clockwise on 2026-12-01, IR1.B changed before IR1.C at every
    click, high to low and back; counter-clockwise, C first (s14). The Pi's
    count of each, read by the station, is a click that way."""
    pin_b, pin_c = position('IR1.B'), position('IR1.C')

    def raw(b, c):
        bits = [1] * 40
        bits[pin_b], bits[pin_c] = b, c
        return bits

    knob = sender.encoder_from(pw.hello(wired[0]), raw(1, 1))
    assert knob_held(wired, reader, knob.count, 0.0) == []          # the baseline
    now = 1.0
    for steps, way in ((((0, 1), (0, 0)), 'knob_cw'), (((1, 0), (1, 1)), 'knob_cw'),
                       (((1, 0), (0, 0)), 'knob_ccw'), (((0, 1), (1, 1)), 'knob_ccw')):
        for b, c in steps:
            knob.update(raw(b, c))
        assert knob.missed == 0
        assert knob_held(wired, reader, knob.count, now) == [way], (steps, knob.count)
        now += 1.0


def test_a_second_sender_leaves_without_touching_the_pins(sender, monkeypatch):
    """Its port is taken, so it exits before any GPIO call: the stub RPi.GPIO
    has no functions at all, so touching it would fail differently."""
    with socket.socket() as taken:
        taken.bind(('', 0))
        taken.listen(1)
        monkeypatch.setattr(sys, 'argv', ['-', '--port', str(taken.getsockname()[1])])
        with pytest.raises(SystemExit) as stopped:
            sender.main()
    assert stopped.value.code == 1


def test_the_sender_lets_a_change_count_only_once_it_holds(sender):
    inputs = sender.Debounced([1, 1])
    inputs.update([0, 1], 0.000)
    inputs.update([1, 1], 0.010)         # a bounce
    inputs.update([0, 1], 0.015)
    inputs.update([0, 1], 0.030)
    assert inputs.state == [1, 1]        # held 15 ms since the bounce: not yet
    inputs.update([0, 1], 0.036)
    assert inputs.state == [0, 1]
