"""Building a `/joy` payload from on-screen controls.

The distinction this file exists for: **axes are levels and buttons are
edges.** A held stick must be re-sent every tick or `cartesian_teleop` drops
it as stale; a button must go high for at least one cycle and then back down,
or one press reads as a hold. Getting that backwards produces an arm that
either stops while a child is still pushing, or latches a toggle on and
refuses to let go - both of which look like the arm being broken.

Nothing here knows an index. `JoyContract` reads them from
`arm_teleop/config/joy_contract.yaml`, which that package's own tests hold
against its constants.
"""

from pathlib import Path

import pytest
import yaml

from arm_station.control.contract import ContractError, JoyContract, JoyFrame

TELEOP_CONTRACT = (Path(__file__).resolve().parents[2]
                   / 'arm_teleop' / 'config' / 'joy_contract.yaml')


@pytest.fixture(scope='module')
def contract():
    assert TELEOP_CONTRACT.is_file(), f'{TELEOP_CONTRACT} is missing'
    return JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding='utf-8')))


@pytest.fixture
def frame(contract):
    return JoyFrame(contract)


# --- the contract itself ---------------------------------------------------

def test_the_contract_knows_its_own_size(contract):
    assert contract.num_axes == 10
    assert contract.num_buttons == 24   # 20 and 21 since D-053, 22 since D-054, 23 D-075


def test_an_axis_index_depends_on_the_mode(contract):
    """Axis 0 is forward/back when flying and joint jog when untangling."""
    assert contract.axis_index('linear_x', 'CARTESIAN') == 0
    assert contract.axis_index('joint_jog', 'JOINT_EDIT') == 0
    assert contract.axis_index('joint_jog', 'CARTESIAN') is None


def test_the_orientation_trio_is_recut_in_head_mode(contract):
    assert contract.axis_index('angular_roll', 'CARTESIAN') == 3
    assert contract.axis_index('head_spin', 'HEAD') == 3
    assert contract.axis_index('angular_roll', 'HEAD') is None


def test_buttons_do_not_depend_on_the_mode(contract):
    assert contract.button_index('halt') == 6
    assert contract.button_index('gripper_toggle') == 14


def test_the_reserved_buttons_are_flagged(contract):
    assert contract.is_reserved('grasp')
    # Assisted mode's own since D-053, so a layout may bind them.
    for semantic in ('assisted_toggle', 'next_step', 'assist_prev', 'assist_next', 'halt'):
        assert not contract.is_reserved(semantic), semantic


def test_the_contract_carries_child_facing_wording(contract):
    assert contract.label('halt') == 'STOP'


def test_a_contract_missing_its_fields_says_so():
    with pytest.raises(ContractError):
        JoyContract({'version': 1})


# --- axes are levels -------------------------------------------------------

def test_an_axis_lands_on_the_index_the_contract_gives(frame):
    frame.set_axis('linear_x', 1.0, 'CARTESIAN')
    assert frame.axes()[0] == 1.0


def test_untouched_axes_are_centred(frame):
    frame.set_axis('linear_x', 1.0, 'CARTESIAN')
    axes = frame.axes()
    assert len(axes) == 10
    assert axes[1:] == [0.0] * 9


def test_a_held_axis_is_reported_every_time(frame):
    """A level, not an event: releasing is what makes it stop."""
    frame.set_axis('linear_x', 0.5, 'CARTESIAN')
    assert frame.axes()[0] == 0.5
    assert frame.axes()[0] == 0.5, 'reading the frame consumed the stick'


def test_axes_are_clamped(frame):
    frame.set_axis('linear_x', 4.0, 'CARTESIAN')
    frame.set_axis('linear_y', -9.0, 'CARTESIAN')
    assert frame.axes()[0] == 1.0
    assert frame.axes()[1] == -1.0


def test_an_axis_the_mode_does_not_have_is_refused(frame):
    """Better a control that reports it cannot work than one that sends 0."""
    assert frame.set_axis('head_turn', 1.0, 'CARTESIAN') is False
    assert frame.axes() == [0.0] * 10


def test_the_same_semantic_moves_index_with_the_mode(frame):
    frame.set_axis('angular_roll', 1.0, 'CARTESIAN')
    assert frame.axes()[3] == 1.0
    frame.clear_axes()
    frame.set_axis('head_spin', 1.0, 'HEAD')
    assert frame.axes()[3] == 1.0


def test_clearing_centres_everything(frame):
    frame.set_axis('linear_x', 1.0, 'CARTESIAN')
    frame.clear_axes()
    assert frame.axes() == [0.0] * 10
    assert frame.is_centred()


# --- buttons are edges -----------------------------------------------------

def test_a_press_lands_on_the_index_the_contract_gives(frame):
    frame.press('halt')
    assert frame.take_buttons()[6] == 1


def test_a_press_is_reported_exactly_once(frame):
    """Left set it would be a hold; cleared early it would be dropped."""
    frame.press('halt')
    assert frame.take_buttons()[6] == 1
    assert frame.take_buttons()[6] == 0


def test_several_presses_between_ticks_all_arrive(frame):
    frame.press('halt')
    frame.press('go_home')
    buttons = frame.take_buttons()
    assert buttons[6] == 1 and buttons[10] == 1


def test_pressing_the_same_button_twice_before_a_tick_is_one_press(frame):
    """Two presses inside one 50 ms tick cannot be sent as two edges."""
    frame.press('halt')
    frame.press('halt')
    assert frame.take_buttons().count(1) == 1


def test_an_unknown_button_is_refused(frame):
    assert frame.press('self_destruct') is False
    assert frame.take_buttons() == [0] * 24


def test_a_frame_with_nothing_pressed_is_all_zeros(frame):
    assert frame.take_buttons() == [0] * 24


def test_pending_presses_are_visible_before_the_tick(frame):
    assert not frame.has_pending_presses()
    frame.press('halt')
    assert frame.has_pending_presses()
    frame.take_buttons()
    assert not frame.has_pending_presses()


def test_axes_and_buttons_do_not_interfere(frame):
    """Taking the buttons must not centre a stick a child is still holding."""
    frame.set_axis('linear_x', 1.0, 'CARTESIAN')
    frame.press('halt')
    frame.take_buttons()
    assert frame.axes()[0] == 1.0
