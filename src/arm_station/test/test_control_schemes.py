"""Control schemes, and the contract they are written against.

`station-contracts.md` section 7 names this file as what holds schemes up:
every `semantic` in every scheme must exist in `joy_contract.yaml`. That is
the check worth having, because a typo'd semantic is the quietest possible
bug - the control draws perfectly, a child presses it, and nothing happens.

No Qt here. The panel's layout is data, and this is a test of the data.
"""

from pathlib import Path

import pytest
import yaml

from arm_station.control import scheme as sch
from arm_station.control.contract import ContractError, JoyContract

# The real contract, read out of the SOURCE tree rather than the install, so
# this suite does not depend on arm_teleop having been built. What the
# install carries is arm_teleop's own test_config_installed.py's problem.
#
# parents[2] is src/, because this file is src/arm_station/test/<this>.
TELEOP_CONTRACT = (Path(__file__).resolve().parents[2]
                   / 'arm_teleop' / 'config' / 'joy_contract.yaml')


def test_the_contract_is_where_this_suite_thinks_it_is():
    """Guards every test below from skipping into silence.

    A `pytest.skip` on a missing contract would hide exactly the checks this
    file exists for - the same shape as a test whose two sides can both be
    empty. The two packages live in one repo, so the file not being there is
    a failure, not a reason to stand down.
    """
    assert TELEOP_CONTRACT.is_file(), (
        f'{TELEOP_CONTRACT} is missing - has arm_teleop/config moved?')


@pytest.fixture(scope='module')
def contract():
    return JoyContract(yaml.safe_load(
        TELEOP_CONTRACT.read_text(encoding='utf-8')))


@pytest.fixture(scope='module')
def schemes():
    names = sch.available()
    assert names, 'no control schemes ship at all'
    return names


# --- the shipped schemes ---------------------------------------------------

def test_a_default_scheme_ships(schemes):
    assert sch.DEFAULT_SCHEME in schemes
    assert schemes[0] == sch.DEFAULT_SCHEME, 'the default should be listed first'


def test_every_shipped_scheme_parses(schemes):
    for name in schemes:
        assert sch.load(name).name


def test_every_shipped_scheme_matches_the_contract(schemes, contract):
    """The load-bearing one. A name that is not in the contract sends nothing."""
    for name in schemes:
        loaded = sch.load(name)
        assert sch.check_against(loaded, contract) == [], name


def test_the_default_covers_every_driving_mode(contract):
    """A mode with no controls is a panel a child cannot get out of."""
    loaded = sch.load(sch.DEFAULT_SCHEME)
    for mode in ('CARTESIAN', 'HEAD', 'JOINT_EDIT'):
        assert loaded.controls_for(mode), f'{mode} has no controls'


def test_the_default_can_reach_every_mode_it_draws():
    """Every mode must have a way out, or it is a dead end.

    A mode in the mode list can be left through the list, as long as it
    offers another mode: the list asks the arm for a mode outright
    (/arm_teleop/set_mode), whatever mode it is in. Point the head lost its
    Fly mode button with D-041, and leaves by the list; One joint (Single
    joint mode) lost its Done button on 2026-11-11 (the operator) and leaves
    by the list too. The hidden Fly the hand still needs a button, because
    the list does not offer it.
    """
    loaded = sch.load(sch.DEFAULT_SCHEME)
    # Assisted mode (D-053) leaves by Fly by hand, its assisted_toggle.
    switching = {'head_mode', 'joint_edit', 'assisted_toggle'}
    for mode in loaded.modes:
        if mode in loaded.offered and len(loaded.offered) > 1:
            continue
        used = {s for c in loaded.controls_for(mode) for s in c.semantics}
        assert used & switching, f'{mode} has no way back out'


def test_the_default_hides_fly_the_hand_and_keeps_its_layout():
    """D-041: retired for now, written down in case it comes back."""
    loaded = sch.load(sch.DEFAULT_SCHEME)
    assert loaded.hidden == ('CARTESIAN',)
    # Follow a path is in the list since 2026-10-30 (D-053).
    assert loaded.offered == ['HEAD', 'ASSIST', 'JOINT_EDIT']
    assert loaded.controls_for('CARTESIAN'), 'the kept layout is empty'


def test_a_hidden_mode_must_be_one_the_scheme_has():
    """A typo would offer the very mode it meant to hide."""
    with pytest.raises(sch.SchemeError, match='CARTESAIN'):
        sch.from_dict({'name': 'x', 'hidden_modes': ['CARTESAIN'],
                       'modes': {'CARTESIAN': [], 'HEAD': []}})


def test_hidden_modes_must_be_a_list_of_names():
    with pytest.raises(sch.SchemeError, match='hidden_modes'):
        sch.from_dict({'name': 'x', 'hidden_modes': 'CARTESIAN',
                       'modes': {'CARTESIAN': []}})


def test_no_hidden_modes_offers_every_mode():
    loaded = sch.from_dict({'name': 'x', 'modes': {'HEAD': [], 'JOINT_EDIT': []}})
    assert loaded.offered == ['HEAD', 'JOINT_EDIT']


def test_stop_is_on_every_screen():
    loaded = sch.load(sch.DEFAULT_SCHEME)
    for mode in loaded.modes:
        used = {s for c in loaded.controls_for(mode) for s in c.semantics}
        assert 'halt' in used, f'{mode} has no STOP'


def test_the_gripper_is_reachable_in_every_mode():
    loaded = sch.load(sch.DEFAULT_SCHEME)
    for mode in loaded.modes:
        used = {s for c in loaded.controls_for(mode) for s in c.semantics}
        assert 'gripper' in used, f'{mode} cannot open the hand'


# --- what the contract check catches --------------------------------------

def test_a_semantic_that_does_not_exist_is_caught(contract):
    with pytest.raises(sch.SchemeError) as caught:
        sch.from_dict({'name': 'Typo',
                       'modes': {'CARTESIAN': [
                           {'kind': 'slider', 'semantic': 'linaer_x'}]}},
                      contract)
    assert any('linaer_x' in p for p in caught.value.problems)


def test_an_axis_used_in_the_wrong_mode_is_caught(contract):
    """head_turn exists, but only in HEAD. In CARTESIAN it would do nothing."""
    with pytest.raises(sch.SchemeError) as caught:
        sch.from_dict({'name': 'Wrong mode',
                       'modes': {'CARTESIAN': [
                           {'kind': 'slider', 'semantic': 'head_turn'}]}},
                      contract)
    assert any('head_turn' in p for p in caught.value.problems)


def test_a_mode_the_arm_does_not_have_is_caught(contract):
    with pytest.raises(sch.SchemeError) as caught:
        sch.from_dict({'name': 'Invented',
                       'modes': {'TELEPORT': []}}, contract)
    assert any('TELEPORT' in p for p in caught.value.problems)


def test_a_reserved_button_cannot_be_claimed(contract):
    """Button 5 is still reserved for assisted mode. A panel must not take it."""
    with pytest.raises(sch.SchemeError) as caught:
        sch.from_dict({'name': 'Greedy',
                       'always': [{'kind': 'button', 'semantic': 'grasp'}]},
                      contract)
    assert any('reserved' in p for p in caught.value.problems)


def test_an_always_on_axis_is_refused(contract):
    """An axis means different things per mode, so it cannot be mode-free."""
    with pytest.raises(sch.SchemeError) as caught:
        sch.from_dict({'name': 'Confused',
                       'always': [{'kind': 'slider', 'semantic': 'linear_x'}]},
                      contract)
    assert any('per mode' in p for p in caught.value.problems)


def test_every_problem_is_reported_at_once(contract):
    with pytest.raises(sch.SchemeError) as caught:
        sch.from_dict({'name': 'Messy',
                       'modes': {'CARTESIAN': [
                           {'kind': 'slider', 'semantic': 'nope_one'},
                           {'kind': 'slider', 'semantic': 'nope_two'}]}},
                      contract)
    assert len(caught.value.problems) >= 2


# --- parsing, without a contract ------------------------------------------

def test_a_joystick_needs_exactly_two_semantics():
    with pytest.raises(sch.SchemeError):
        sch.from_dict({'name': 'x', 'modes': {'CARTESIAN': [
            {'kind': 'joystick', 'semantics': ['linear_x']}]}})


def test_an_unknown_kind_is_refused():
    with pytest.raises(sch.SchemeError):
        sch.from_dict({'name': 'x', 'modes': {'CARTESIAN': [
            {'kind': 'trackball', 'semantic': 'linear_x'}]}})


def test_a_readout_must_say_what_it_shows():
    with pytest.raises(sch.SchemeError, match='what it shows'):
        sch.from_dict({'name': 'x', 'modes': {'ASSIST': [{'kind': 'readout', 'label': 'Going to'}]}})
    with pytest.raises(sch.SchemeError, match='sends no /joy semantic'):
        sch.from_dict({'name': 'x', 'modes': {'ASSIST': [
            {'kind': 'readout', 'shows': 'assist_target', 'semantic': 'next_step'}]}})
    ok = sch.from_dict({'name': 'x', 'modes': {'ASSIST': [
        {'kind': 'readout', 'shows': 'assist_target', 'label': 'Going to'}]}})
    assert ok.modes['ASSIST'][0].shows == 'assist_target'


def test_a_nameless_scheme_is_refused():
    with pytest.raises(sch.SchemeError):
        sch.from_dict({'modes': {}})


def test_a_missing_scheme_says_so():
    with pytest.raises(sch.SchemeError):
        sch.load('no_such_scheme')


# --- layout ----------------------------------------------------------------

def test_the_always_on_controls_come_last():
    """They are STOP and the mode switches: their corner must not move."""
    loaded = sch.load(sch.DEFAULT_SCHEME)
    controls = loaded.controls_for('CARTESIAN')
    assert controls[-len(loaded.always):] == list(loaded.always)


def test_a_mode_with_no_entry_still_shows_the_always_on_controls():
    loaded = sch.load(sch.DEFAULT_SCHEME)
    assert loaded.controls_for('HOME') == list(loaded.always)


def test_contract_loading_says_something_useful_when_it_is_missing(tmp_path):
    with pytest.raises(ContractError) as caught:
        JoyContract.load(share_dir=tmp_path)
    assert 'missing' in str(caught.value)
