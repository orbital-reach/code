"""The gamepad (D-027): what each control does, per mode, and that it does it
through the on-screen panel rather than around it.

The layout is the operator's of 2026-10-12. Most tests here are that layout
written down as assertions, so a change to `resources/gamepads/f310.yaml`
that moves a control has to move its test too - on purpose.

Offscreen like the rest of the suite. Nothing here reads a device: a gamepad
message is two lists, built by `pad()` from the layout's own names.
"""

from pathlib import Path

import pytest
import yaml

from arm_station.control import gamepad as gp
from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.ui import control_panel as cp
from arm_station.ui.control_panel import ControlPanel
from arm_station.ui.gamepad_input import GamepadInput
from arm_station.ui.shell import ShellController

TELEOP_CONTRACT = (Path(__file__).resolve().parents[2]
                   / 'arm_teleop' / 'config' / 'joy_contract.yaml')
JOINTS = ['joint1', 'joint2', 'joint3', 'joint4', 'joint5', 'joint6']


@pytest.fixture(scope='module')
def contract():
    return JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding='utf-8')))


@pytest.fixture(scope='module')
def layout(contract):
    return gp.load(gp.DEFAULT_GAMEPAD, contract=contract)


@pytest.fixture(scope='module')
def scheme(contract):
    return sch.load(sch.DEFAULT_SCHEME, contract=contract)


def pad(layout, **held):
    """A gamepad message with the named controls held: axes by value,
    buttons by truth. Sized like game_controller_node's, 6 axes and 21."""
    axes, buttons = [0.0] * 6, [0] * 21
    for name, value in held.items():
        if name in layout.axes:
            axes[layout.axes[name]] = float(value)
        else:
            buttons[layout.buttons[name]] = 1 if value else 0
    return axes, buttons


@pytest.fixture
def mapper(layout):
    made = gp.GamepadMapper(layout)
    made.set_mode('HEAD')
    made.set_speed('normal')
    made.set_joints(JOINTS)
    made.set_selected_joint('joint2')
    switch_on(made, layout)
    return made


def switch_on(mapper, layout, now=0.0):
    """Press and let go of the Logitech button: the gamepad starts off."""
    out = mapper.feed(*pad(layout, logitech=1), now)
    mapper.feed(*pad(layout), now)
    assert mapper.on, 'the Logitech button did not switch the gamepad on'
    return out


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def feed(mapper, layout, now=0.0, **held):
    return mapper.feed(*pad(layout, **held), now)


def driven(out):
    """Only the axes that are actually off zero."""
    return {s: v for s, v in out.levels.items() if v}


# --- the layout file ---------------------------------------------------------

def test_the_shipped_layout_loads_against_the_contract(layout):
    assert layout.name


def test_every_axis_it_drives_has_an_on_screen_control(layout, scheme):
    """The gamepad drives the PANEL: each axis it moves must be a control the
    child can see move. One with no widget would still reach the arm, through
    the frame, but nothing on screen would say so."""
    for mode, ml in layout.modes.items():
        on_screen = {s for c in scheme.controls_for(mode)
                     if c.kind in sch.AXIS_KINDS for s in c.semantics}
        assert ml.axis_semantics() <= on_screen, mode


def test_fly_the_hand_is_not_mapped(layout):
    """The operator, 2026-10-12: not mapped until that mode is kept."""
    assert 'CARTESIAN' not in layout.modes


def test_the_stick_clicks_are_not_mapped_anywhere(layout):
    for mode, ml in layout.modes.items():
        for button in ('left_stick', 'right_stick'):
            assert button not in ml.press and button not in ml.hold, (mode, button)


def test_x_is_free_aim_in_point_the_head_and_nothing_elsewhere(layout):
    """The head's three-way switch is A / Y / X (2026-10-15).

    A lock holds until Free aim now, and aiming no longer lets go of it, so
    without X nothing on the gamepad could.
    """
    for mode, ml in layout.modes.items():
        if mode == 'HEAD':
            assert ml.press['x'] == 'heading_lock_free'
        else:
            assert 'x' not in ml.press and 'x' not in ml.hold, mode


def test_the_logitech_button_is_the_on_off_switch_and_nothing_else(layout):
    assert layout.on_off == 'logitech'
    for mode, ml in layout.modes.items():
        assert 'logitech' not in ml.press and 'logitech' not in ml.hold, mode


def test_there_is_no_mode_button(layout):
    """MODE sends nothing, and swaps the left stick and the D-pad inside the
    gamepad (docs/gamepad.md). START switches modes instead."""
    assert 'mode' not in layout.buttons
    assert layout.modes['HEAD'].press['start'] == 'mode JOINT_EDIT'
    assert layout.modes['JOINT_EDIT'].press['start'] == 'mode HEAD'


def test_the_speed_steps_are_the_panels(contract):
    assert dict(gp.SPEED_LEVELS) == cp.SPEED_SEMANTICS
    for _, semantic in gp.SPEED_LEVELS:
        assert contract.button_index(semantic) is not None


def bad(contract, **changes):
    data = yaml.safe_load((gp.GAMEPAD_DIR / 'f310.yaml').read_text())
    for path, value in changes.items():
        node = data
        *parents, last = path.split('__')
        for key in parents:
            node = node[key]
        node[last] = value
    with pytest.raises(gp.GamepadError) as caught:
        gp.from_dict(data, contract)
    return ' | '.join(caught.value.problems)


def test_a_misspelt_axis_is_refused(contract):
    assert "'head_trun' is not an axis in HEAD" in bad(
        contract, modes__HEAD__sticks__none={'left_x': 'head_trun'})


def test_an_axis_from_another_mode_is_refused(contract):
    assert "'joint_jog' is not an axis in HEAD" in bad(
        contract, modes__HEAD__sticks__none={'left_x': 'joint_jog'})


def test_a_reserved_button_is_refused(contract):
    assert 'reserved' in bad(contract, modes__HEAD__press__x='grasp')


def test_a_misspelt_button_is_refused(contract):
    assert "'hlat' is not a button" in bad(contract, modes__HEAD__press__b='hlat')


def test_switching_to_an_unmapped_mode_is_refused(contract):
    assert 'does not map' in bad(contract, modes__HEAD__press__start='mode CARTESIAN')


def test_a_trigger_cannot_also_be_a_stick(contract):
    assert 'chooses the layer' in bad(
        contract, modes__HEAD__sticks__none={'lt': 'head_turn'})


def test_an_unknown_layer_is_refused(contract):
    assert 'unknown layer' in bad(contract, modes__HEAD__sticks__shift={})


def test_every_problem_is_reported_at_once(contract):
    found = bad(contract, modes__HEAD__press__b='hlat',
                modes__JOINT_EDIT__press__b='stpo')
    assert "'hlat'" in found and "'stpo'" in found


# --- Point the head ----------------------------------------------------------

def test_the_left_stick_aims(mapper, layout):
    assert driven(feed(mapper, layout, left_x=0.8, left_y=-0.5)) == {
        'head_turn': 0.8, 'head_nod': -0.5}


def test_the_right_stick_swings_left_and_right_only(mapper, layout):
    assert driven(feed(mapper, layout, right_x=0.7)) == {'head_swing': 0.7}
    assert driven(feed(mapper, layout, right_y=0.9)) == {}


def test_left_trigger_makes_the_sticks_move_the_head(mapper, layout):
    out = feed(mapper, layout, lt=1.0, left_x=0.6, left_y=0.4, right_y=-0.3)
    assert driven(out) == {'linear_y': 0.6, 'linear_z': 0.4, 'linear_x': -0.3}


def test_right_trigger_makes_the_left_stick_tilt_and_turn(mapper, layout):
    out = feed(mapper, layout, rt=1.0, left_x=0.6, left_y=0.4, right_x=1.0, right_y=1.0)
    assert driven(out) == {'head_yaw': 0.6, 'head_tilt': 0.4}


def test_in_follow_a_path_the_sticks_are_point_the_heads_with_no_trigger(mapper, layout):
    """
    Left stick Move, right stick's up and down Forward and back (2026-11-11).

    The operator: "the other joystick always does what the "move" joystick
    does in point the head". Forward and back goes along the path until the
    arm gets to the step, then along the head (docs/assisted-mode.md s17).
    """
    mapper.set_mode('ASSIST')
    out = feed(mapper, layout, left_x=0.6, left_y=0.4, right_y=-0.3)
    assert driven(out) == {'linear_y': 0.6, 'linear_z': 0.4, 'assist_along': -0.3}
    head = dict(layout.modes['HEAD'].sticks['lt'], right_y='assist_along')
    assert layout.modes['ASSIST'].sticks['none'] == head


def test_both_triggers_make_the_sticks_do_nothing(mapper, layout):
    out = feed(mapper, layout, lt=1.0, rt=1.0, left_x=1.0, left_y=1.0,
               right_x=1.0, right_y=1.0)
    assert driven(out) == {}


def test_a_trigger_reading_negative_still_counts(mapper, layout):
    """Which sign a squeezed trigger reads is the reader's business."""
    assert driven(feed(mapper, layout, lt=-1.0, left_x=0.5)) == {'linear_y': 0.5}


def test_a_light_brush_of_a_trigger_does_not_switch_layers(mapper, layout):
    assert driven(feed(mapper, layout, lt=0.3, left_x=0.5)) == {'head_turn': 0.5}


def test_letting_go_of_a_trigger_zeroes_what_its_layer_held(mapper, layout):
    """Every axis the mode can drive is in the answer, at zero when not
    driven - so the panel lets go of Move when the trigger comes up."""
    feed(mapper, layout, lt=1.0, left_x=0.6)
    out = feed(mapper, layout, left_x=0.6)
    assert out.levels['linear_y'] == 0.0
    assert out.levels['head_turn'] == 0.6


def test_the_d_pad_spins_the_gripper(mapper, layout):
    assert driven(feed(mapper, layout, dpad_left=1)) == {'head_spin': 1.0}
    assert driven(feed(mapper, layout, dpad_right=1)) == {'head_spin': -1.0}


def test_the_bumpers_open_and_close_the_gripper_while_held(mapper, layout):
    assert driven(feed(mapper, layout, lb=1)) == {'gripper': 1.0}
    assert driven(feed(mapper, layout, lb=1)) == {'gripper': 1.0}
    assert driven(feed(mapper, layout, rb=1)) == {'gripper': -1.0}
    assert driven(feed(mapper, layout)) == {}


def test_both_bumpers_cancel(mapper, layout):
    assert driven(feed(mapper, layout, lb=1, rb=1)) == {}


@pytest.mark.parametrize('button, semantic', [
    ('a', 'heading_lock_down'),
    ('y', 'heading_lock_horizontal'),
    ('x', 'heading_lock_free'),
    ('b', 'halt'),
    ('back', 'go_home'),
])
def test_the_face_buttons(mapper, layout, button, semantic):
    assert feed(mapper, layout, **{button: 1}).presses == [semantic]


def test_a_held_button_presses_once(mapper, layout):
    assert feed(mapper, layout, b=1).presses == ['halt']
    assert feed(mapper, layout, b=1).presses == []
    feed(mapper, layout)
    assert feed(mapper, layout, b=1).presses == ['halt']


def test_start_asks_for_one_joint(mapper, layout):
    out = feed(mapper, layout, start=1)
    assert out.mode == 'JOINT_EDIT' and out.presses == []


# --- speed -------------------------------------------------------------------

@pytest.mark.parametrize('reported, button, wanted', [
    ('slow', 'dpad_up', 'speed_normal'),
    ('normal', 'dpad_up', 'speed_fast'),
    ('normal', 'dpad_down', 'speed_slow'),
    ('fast', 'dpad_down', 'speed_normal'),
    ('fast', 'dpad_up', 'speed_fastest'),
    ('fastest', 'dpad_down', 'speed_fast'),
])
def test_the_d_pad_asks_for_the_speed_next_to_the_arms(mapper, layout,
                                                       reported, button, wanted):
    mapper.set_speed(reported)
    assert feed(mapper, layout, **{button: 1}).presses == [wanted]


@pytest.mark.parametrize('reported, button', [
    ('fastest', 'dpad_up'), ('slow', 'dpad_down'), (None, 'dpad_up'), ('warp', 'dpad_up')])
def test_no_speed_past_the_ends_or_from_a_speed_never_reported(mapper, layout,
                                                              reported, button):
    mapper.set_speed(reported)
    assert feed(mapper, layout, **{button: 1}).presses == []


def test_the_step_is_from_what_the_arm_reported_not_from_the_last_press(mapper, layout):
    """Two quick presses before the arm answers ask for the same level twice.
    That is the absolute-button rule doing its job: a press the arm never saw
    cannot make the next one overshoot."""
    assert feed(mapper, layout, dpad_up=1).presses == ['speed_fast']
    feed(mapper, layout)
    mapper.set_speed('normal')
    assert feed(mapper, layout, dpad_up=1).presses == ['speed_fast']


# --- One joint ---------------------------------------------------------------

def test_in_one_joint_the_left_stick_up_and_down_moves_the_joint(mapper, layout):
    mapper.set_mode('JOINT_EDIT')
    assert driven(feed(mapper, layout, left_y=0.7)) == {'joint_jog': 0.7}
    assert driven(feed(mapper, layout, left_x=0.7)) == {}
    assert driven(feed(mapper, layout, right_y=0.7, right_x=0.7)) == {}


def test_in_one_joint_the_triggers_are_ignored(mapper, layout):
    mapper.set_mode('JOINT_EDIT')
    assert driven(feed(mapper, layout, lt=1.0, left_y=0.7)) == {'joint_jog': 0.7}


def test_the_d_pad_steps_through_the_joints_and_wraps(mapper, layout):
    mapper.set_mode('JOINT_EDIT')
    assert feed(mapper, layout, dpad_right=1).joint == 'joint3'
    feed(mapper, layout)
    assert feed(mapper, layout, dpad_left=1).joint == 'joint1'
    feed(mapper, layout)
    mapper.set_selected_joint('joint6')
    assert feed(mapper, layout, dpad_right=1).joint == 'joint1'
    feed(mapper, layout)
    mapper.set_selected_joint('joint1')
    assert feed(mapper, layout, dpad_left=1).joint == 'joint6'


def test_no_joint_step_before_the_arm_says_which_is_selected(layout):
    fresh = gp.GamepadMapper(layout)
    fresh.set_mode('JOINT_EDIT')
    fresh.set_joints(JOINTS)
    switch_on(fresh, layout)
    assert feed(fresh, layout, dpad_right=1).joint is None


@pytest.mark.parametrize('button, semantic', [('b', 'halt'), ('back', 'go_home')])
def test_stop_and_home_work_in_one_joint(mapper, layout, button, semantic):
    mapper.set_mode('JOINT_EDIT')
    assert feed(mapper, layout, **{button: 1}).presses == [semantic]


def test_in_one_joint_the_face_buttons_do_nothing_else(mapper, layout):
    mapper.set_mode('JOINT_EDIT')
    for button in ('a', 'x', 'y'):
        assert feed(mapper, layout, **{button: 1}).presses == []
        feed(mapper, layout)


def test_start_goes_back_to_point_the_head(mapper, layout):
    mapper.set_mode('JOINT_EDIT')
    assert feed(mapper, layout, start=1).mode == 'HEAD'


# --- modes the gamepad does not fly ------------------------------------------

def test_in_fly_the_hand_the_gamepad_does_nothing_at_all(mapper, layout):
    mapper.set_mode('CARTESIAN')
    every = {name: 1 for name in layout.buttons if name != layout.on_off}
    every.update(left_x=1.0, left_y=1.0, right_x=1.0, right_y=1.0)
    out = feed(mapper, layout, **every)
    assert out.levels == {} and out.presses == []
    assert out.mode is None and out.joint is None


def test_going_home_can_be_stopped_or_cancelled_and_nothing_else(mapper, layout):
    mapper.set_mode('HOME')
    assert feed(mapper, layout, b=1).presses == ['halt']
    assert feed(mapper, layout, back=1, b=1).presses == ['go_home']
    feed(mapper, layout)
    assert driven(feed(mapper, layout, left_x=1.0, lb=1)) == {}
    assert feed(mapper, layout, start=1).mode is None


def test_parking_can_only_be_stopped(mapper, layout):
    mapper.set_mode('PARK')
    assert feed(mapper, layout, b=1).presses == ['halt']
    feed(mapper, layout)
    assert feed(mapper, layout, back=1).presses == []


# --- holding off after the arm changes under a held input ---------------------

def test_a_stick_held_through_a_mode_change_waits_to_be_let_go(mapper, layout):
    feed(mapper, layout, left_y=0.8)
    mapper.set_mode('JOINT_EDIT')
    assert driven(feed(mapper, layout, left_y=0.8)) == {}
    feed(mapper, layout)
    assert driven(feed(mapper, layout, left_y=0.8)) == {'joint_jog': 0.8}


def test_a_stick_held_through_a_joint_change_waits_to_be_let_go(mapper, layout):
    """Otherwise the jog carries straight on into the NEW joint."""
    mapper.set_mode('JOINT_EDIT')
    feed(mapper, layout, left_y=0.8)
    mapper.set_selected_joint('joint4')
    assert driven(feed(mapper, layout, left_y=0.8)) == {}


def test_asking_for_a_joint_holds_off_at_once(mapper, layout):
    """Before the arm answers, too: the panel releases the sticks when it
    asks, and a held stick must not drive the OLD joint in the meantime."""
    mapper.set_mode('JOINT_EDIT')
    out = feed(mapper, layout, left_y=0.8, dpad_right=1)
    assert out.joint == 'joint3'
    assert driven(feed(mapper, layout, left_y=0.8)) == {}


def test_a_held_bumper_waits_to_be_let_go_too(mapper, layout):
    feed(mapper, layout, lb=1)
    mapper.set_mode('JOINT_EDIT')
    assert driven(feed(mapper, layout, lb=1)) == {}


def test_a_stick_already_centred_is_not_held_off(mapper, layout):
    feed(mapper, layout, left_y=0.05)
    mapper.set_mode('JOINT_EDIT')
    assert driven(feed(mapper, layout, left_y=0.8)) == {'joint_jog': 0.8}


# --- a gamepad that goes quiet -----------------------------------------------

def test_silence_lets_go_of_everything_once(mapper, layout):
    feed(mapper, layout, now=0.0, left_x=1.0)
    assert mapper.tick(gp.STALE_AFTER_S - 0.01) is None
    out = mapper.tick(gp.STALE_AFTER_S + 0.01)
    assert out is not None and driven(out) == {}
    assert 'head_turn' in out.levels
    assert out.event == gp.LOST and not mapper.on
    assert mapper.tick(gp.STALE_AFTER_S + 5) is None


def test_after_silence_it_stays_off_until_switched_on_again(mapper, layout):
    """Unplugged and plugged back in - perhaps with a stick knocked over -
    the gamepad does nothing until a person presses the Logitech button."""
    feed(mapper, layout, now=0.0)
    mapper.tick(10.0)
    assert feed(mapper, layout, now=10.1, b=1).presses == []
    assert driven(feed(mapper, layout, now=10.2, left_x=1.0)) == {}
    feed(mapper, layout, now=10.3)
    assert switch_on(mapper, layout, now=10.4).event == gp.SWITCHED_ON
    assert feed(mapper, layout, now=10.5, b=1).presses == ['halt']


def test_no_letting_go_before_anything_was_heard(off):
    assert off.tick(1000.0) is None


def test_an_inverted_axis_reads_the_other_way(contract):
    data = yaml.safe_load((gp.GAMEPAD_DIR / 'f310.yaml').read_text())
    data['invert'] = ['left_x']
    flipped = gp.GamepadMapper(gp.from_dict(data, contract))
    flipped.set_mode('HEAD')
    switch_on(flipped, flipped.layout)
    assert driven(feed(flipped, flipped.layout, left_x=0.5)) == {'head_turn': -0.5}


# --- through the panel --------------------------------------------------------

@pytest.fixture
def station(contract, scheme, layout, qapp):
    """A panel in HEAD with a gamepad on it, and what the panel sends."""
    panel = ControlPanel(contract, scheme)
    clock = Clock()
    pad_in = GamepadInput(panel, layout, clock=clock)
    for target in (panel, pad_in):
        target.set_mode('HEAD')
        target.set_speed('normal')
        target.set_joints(JOINTS)
        target.set_selected_joint('joint2')
    sent, modes, joints = [], [], []
    panel.joy_ready.connect(lambda a, b: sent.append((a, b)))
    panel.mode_requested.connect(modes.append)
    panel.joint_requested.connect(joints.append)

    def send(**held):
        pad_in.on_joy(*pad(layout, **held))
        panel.tick()
        return sent[-1]

    send(logitech=1)
    send()
    assert pad_in.mapper.on
    return panel, pad_in, clock, send, modes, joints


def axis(contract, semantic, mode='HEAD'):
    return contract.axis_index(semantic, mode)


def widget_for(panel, semantic):
    return next(w for w in panel.widgets
                if w.control.kind in sch.AXIS_KINDS and semantic in w.semantics)


def test_the_gamepad_reaches_joy_through_the_panel(station, contract):
    panel, _, _, send, _, _ = station
    axes, _ = send(left_x=1.0, left_y=0.5)
    assert axes[axis(contract, 'head_turn')] == 1.0
    assert axes[axis(contract, 'head_nod')] == 0.5


def test_the_on_screen_stick_moves_with_the_real_one(station):
    """Left on the gamepad is left on screen: the widget is in screen terms,
    right = +x, and /joy has left = +1."""
    panel, _, _, send, _, _ = station
    send(left_x=1.0, left_y=0.5)
    assert widget_for(panel, 'head_turn').value == (-1.0, 0.5)


def test_the_bumpers_hold_the_gripper_and_show_its_button_pressed(station,
                                                                   contract):
    """Its slider moved with them until D-059; OPEN shows pressed now."""
    panel, _, _, send, _, _ = station
    axes, _ = send(lb=1)
    assert axes[axis(contract, 'gripper')] == 1.0
    opened = next(w for w in panel.widgets if w.control.kind == sch.KIND_HOLD
                  and w.control.value == 1.0)
    assert opened.isDown()
    axes, _ = send()
    assert axes[axis(contract, 'gripper')] == 0.0
    assert not opened.isDown()


def test_an_idle_gamepad_leaves_a_finger_alone(station, contract):
    panel, _, _, send, _, _ = station
    send()
    widget_for(panel, 'head_swing').set_value(0.6)
    for _ in range(5):
        axes, _ = send()
    assert axes[axis(contract, 'head_swing')] == 0.6


def test_a_gamepad_button_is_sent_as_the_panels_press(station, contract):
    _, _, _, send, _, _ = station
    _, buttons = send(b=1)
    assert buttons[contract.button_index('halt')] == 1
    _, buttons = send(b=1)
    assert buttons[contract.button_index('halt')] == 0


def test_start_asks_through_the_panel_and_opens_it(station):
    panel, _, _, send, modes, _ = station
    panel.set_collapsed(True)
    send(start=1)
    assert modes == ['JOINT_EDIT']
    assert not panel.collapsed
    # Asking is not the arm agreeing: the panel is still drawn for HEAD.
    assert panel.mode == 'HEAD'


def test_the_d_pad_picks_a_joint_through_the_panel(station):
    panel, pad_in, _, send, _, joints = station
    panel.set_mode('JOINT_EDIT')
    pad_in.set_mode('JOINT_EDIT')
    send(dpad_right=1)
    assert joints == ['joint3']


def test_a_gamepad_gone_quiet_centres_the_on_screen_stick(station, contract):
    panel, pad_in, clock, send, _, _ = station
    send(left_x=1.0)
    clock.now += gp.STALE_AFTER_S + 0.1
    pad_in.tick()
    panel.tick()
    assert widget_for(panel, 'head_turn').value == (0.0, 0.0)


def test_in_fly_the_hand_the_gamepad_sends_nothing(station, contract):
    panel, pad_in, _, send, modes, _ = station
    panel.set_mode('CARTESIAN')
    pad_in.set_mode('CARTESIAN')
    axes, buttons = send(left_x=1.0, left_y=1.0, right_x=1.0, b=1, start=1)
    assert not any(axes) and not any(buttons) and modes == []


def test_a_new_mode_drives_its_own_controls(station, contract):
    """After the arm switches, the gamepad finds the NEW panel's widgets."""
    panel, pad_in, _, send, _, _ = station
    send()
    panel.set_mode('JOINT_EDIT')
    pad_in.set_mode('JOINT_EDIT')
    axes, _ = send(left_y=0.7)
    assert axes[axis(contract, 'joint_jog', 'JOINT_EDIT')] == 0.7
    assert widget_for(panel, 'joint_jog').value == 0.7


# --- switching it on and off with the Logitech button ------------------------

@pytest.fixture
def off(layout):
    """A gamepad in Point the head that nobody has switched on."""
    made = gp.GamepadMapper(layout)
    made.set_mode('HEAD')
    made.set_speed('normal')
    return made


def test_it_starts_off_and_does_nothing(off, layout):
    assert not off.on
    out = feed(off, layout, left_x=1.0, lb=1, b=1, start=1, dpad_up=1)
    assert driven(out) == {} and out.presses == [] and out.mode is None


def test_the_logitech_button_switches_it_on_and_off(off, layout):
    assert switch_on(off, layout).event == gp.SWITCHED_ON
    assert driven(feed(off, layout, left_x=1.0)) == {'head_turn': 1.0}
    out = feed(off, layout, left_x=1.0, logitech=1)
    assert out.event == gp.SWITCHED_OFF and not off.on
    assert driven(out) == {}
    assert driven(feed(off, layout, left_x=1.0)) == {}


def test_switching_off_lets_go_of_what_it_held(off, layout):
    """Every axis it can drive comes back at zero, so the panel lets go."""
    switch_on(off, layout)
    feed(off, layout, left_x=1.0)
    out = feed(off, layout, left_x=1.0, logitech=1)
    assert out.levels['head_turn'] == 0.0


def test_holding_the_logitech_button_switches_once(off, layout):
    feed(off, layout, logitech=1)
    assert off.on
    assert feed(off, layout, logitech=1).event is None and off.on


def test_a_button_pressed_with_the_switch_is_not_pressed(off, layout):
    out = feed(off, layout, logitech=1, b=1)
    assert out.presses == []
    assert feed(off, layout, b=1).presses == []


def test_a_stick_held_when_it_is_switched_on_waits_to_be_let_go(off, layout):
    feed(off, layout, left_x=1.0)
    feed(off, layout, left_x=1.0, logitech=1)
    assert driven(feed(off, layout, left_x=1.0)) == {}
    feed(off, layout)
    assert driven(feed(off, layout, left_x=1.0)) == {'head_turn': 1.0}


def test_the_switch_works_in_fly_the_hand_too(off, layout):
    """It is the gamepad's own on/off, not an arm control."""
    off.set_mode('CARTESIAN')
    assert switch_on(off, layout).event == gp.SWITCHED_ON


def test_going_quiet_while_off_says_nothing(off, layout):
    feed(off, layout, now=0.0)
    out = off.tick(10.0)
    assert out is not None and out.event is None


def test_a_layout_must_name_its_switch(contract):
    assert 'on_off' in bad(contract, on_off=None)


def test_the_switch_cannot_also_be_a_control(contract):
    assert 'cannot do anything else' in bad(
        contract, modes__HEAD__press__logitech='halt')


def test_the_switch_must_be_a_button_it_has(contract):
    assert "no button called 'guide'" in bad(contract, on_off='guide')


# --- and the MISSION LOG saying so ---------------------------------------------

@pytest.fixture
def shell(qapp, tmp_path):
    from arm_station.missions.store import MissionStore
    return ShellController(
        mission_store=MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'none'))


def log_titles(shell):
    strip = shell.ops_view.log_panel
    rows = [strip.history.item(i).text() for i in range(strip.history.count())]
    return [row.split('   ', 1)[1] for row in reversed(rows)]


def test_switching_on_and_off_is_logged(shell, contract, layout, qapp):
    panel = ControlPanel(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    clock = Clock()
    pad_in = GamepadInput(panel, layout, clock=clock, on_event=shell.note_gamepad)
    pad_in.set_mode('HEAD')
    for held in ({'logitech': 1}, {}, {'logitech': 1}, {}, {'logitech': 1}, {}):
        pad_in.on_joy(*pad(layout, **held))
    clock.now += gp.STALE_AFTER_S + 0.1
    pad_in.tick()
    assert log_titles(shell)[-4:] == [
        'GAME CONTROLLER ON', 'GAME CONTROLLER OFF', 'GAME CONTROLLER ON',
        'GAME CONTROLLER DISCONNECTED']


def test_every_gamepad_event_has_a_log_line():
    from arm_station.ui.shell import GAMEPAD_EVENTS
    assert set(GAMEPAD_EVENTS) == {gp.SWITCHED_ON, gp.SWITCHED_OFF, gp.LOST}
