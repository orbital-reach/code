# Copyright 2025 bcdav
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""
config/joy_contract.yaml must agree with the nodes it describes.

`test_keyboard_contract.py` already holds keyboard_teleop against
cartesian_teleop by driving the real node. This file holds the *written*
contract against the same constants, which matters because a fourth party -
the operator station's on-screen control panel, in a different package - is
about to build widgets from the YAML rather than from these Python names.

If the two drifted, the panel's STOP button would quietly send something
other than halt, and nothing anywhere would error. Following
`arm_gazebo/test/test_enclosure_consistency.py`, which asserts on the
contents of a config file rather than trusting it.
"""
import pathlib

from arm_teleop import cartesian_teleop as ct
from arm_teleop import gripper_teleop as gt
import pytest
import yaml

CONTRACT_PATH = (pathlib.Path(__file__).resolve().parent.parent
                 / 'config' / 'joy_contract.yaml')

# semantic -> the constant in the nodes that owns that index.
AXIS_OWNERS = {
    'linear_x': ct.AXIS_LINEAR[0],
    'linear_y': ct.AXIS_LINEAR[1],
    'linear_z': ct.AXIS_LINEAR[2],
    'angular_roll': ct.AXIS_ANGULAR[0],
    'angular_pitch': ct.AXIS_ANGULAR[1],
    'angular_yaw': ct.AXIS_ANGULAR[2],
    'joint_jog': ct.AXIS_JOINT_JOG,
    'head_spin': ct.AXIS_HEAD_SPIN,
    'head_tilt': ct.AXIS_HEAD_TILT,
    'head_yaw': ct.AXIS_HEAD_YAW,
    'head_turn': ct.AXIS_HEAD_TURN,
    'head_nod': ct.AXIS_HEAD_NOD,
    'head_swing': ct.AXIS_HEAD_SWING,
    'gripper': gt.AXIS_GRIPPER,
    'assist_along': ct.AXIS_ASSIST,
}

BUTTON_OWNERS = {
    'heading_lock_horizontal': ct.BUTTON_LOCK_HORIZONTAL,
    'heading_lock_down': ct.BUTTON_LOCK_DOWN,
    'heading_lock_free': ct.BUTTON_LOCK_FREE,
    'halt': ct.BUTTON_HALT,
    'joint_edit': ct.BUTTON_JOINT_EDIT,
    'joint_prev': ct.BUTTON_JOINT_PREV,
    'joint_next': ct.BUTTON_JOINT_NEXT,
    'go_home': ct.BUTTON_GO_HOME,
    'head_mode': ct.BUTTON_HEAD_MODE,
    'gravity_lock': ct.BUTTON_GRAVITY_LOCK,
    'enclosure': ct.BUTTON_ENCLOSURE,
    'gripper_toggle': gt.BUTTON_GRIPPER_TOGGLE,
    'speed_slow': ct.BUTTON_SPEED_SLOW,
    'speed_normal': ct.BUTTON_SPEED_NORMAL,
    'speed_fast': ct.BUTTON_SPEED_FAST,
    'speed_fastest': ct.BUTTON_SPEED_FASTEST,
    'park': ct.BUTTON_PARK,
    'assisted_toggle': ct.BUTTON_ASSIST_TOGGLE,
    'next_step': ct.BUTTON_ASSIST_CONFIRM,
    'assist_prev': ct.BUTTON_ASSIST_PREV,
    'assist_next': ct.BUTTON_ASSIST_NEXT,
    'lidar_scan': ct.BUTTON_LIDAR_SCAN,
    'assist_look': ct.BUTTON_ASSIST_LOOK,
}

# Reserved for assisted mode long before the station existed. 3 and 4 are its
# own since D-053; 5 stays reserved (the confirm is the grasp), listed in the
# YAML so nothing else claims it.
RESERVED_BUTTONS = {'grasp': 5}


@pytest.fixture(scope='module')
def contract():
    with CONTRACT_PATH.open(encoding='utf-8') as handle:
        return yaml.safe_load(handle)


@pytest.fixture(scope='module')
def axes(contract):
    return {entry['index']: entry for entry in contract['axes']}


@pytest.fixture(scope='module')
def buttons(contract):
    return {entry['index']: entry for entry in contract['buttons']}


# --- the file itself -------------------------------------------------------

def test_the_contract_file_ships(contract):
    assert contract['version'] == 1


def test_axis_and_button_counts_match_the_nodes(contract):
    # cartesian_teleop pads to its own NUM_AXES; the gripper axis sits past
    # it, so the contract's count is the higher of the two.
    assert contract['num_axes'] == max(ct.NUM_AXES, gt.AXIS_GRIPPER + 1)
    assert contract['num_buttons'] == max(BUTTON_OWNERS.values()) + 1


def test_every_index_is_listed_exactly_once(contract, axes, buttons):
    assert sorted(axes) == list(range(contract['num_axes']))
    assert sorted(buttons) == list(range(contract['num_buttons']))


# --- axes ------------------------------------------------------------------

@pytest.mark.parametrize('semantic,index', sorted(AXIS_OWNERS.items()))
def test_each_axis_semantic_sits_on_the_index_the_node_reads(semantic, index, axes):
    """The load-bearing assertion: the YAML and the constants agree."""
    listed = [i for i, entry in axes.items()
              if semantic in entry.get('modes', {}).values()]
    assert listed == [index], (
        f'{semantic} is index {index} in the nodes but {listed} in the contract')


def test_every_axis_semantic_in_the_contract_is_one_a_node_reads(axes):
    """The other direction: no invented semantics nothing will ever act on."""
    named = {s for entry in axes.values() for s in entry.get('modes', {}).values()}
    assert named - set(AXIS_OWNERS) == set()


def test_joint_edit_reuses_the_forward_axis(axes):
    """`a mode changes what the sticks MEAN, not how many there are`."""
    assert axes[ct.AXIS_JOINT_JOG]['modes']['JOINT_EDIT'] == 'joint_jog'
    assert axes[ct.AXIS_LINEAR[0]]['modes']['CARTESIAN'] == 'linear_x'


def test_assisted_mode_slides_the_head_as_point_the_heads_move(axes):
    """Left/right and up/down in assisted mode are Point the head's (2026-11-11)."""
    for index in (ct.AXIS_ASSIST_SIDE, ct.AXIS_ASSIST_UP):
        assert axes[index]['modes']['ASSIST'] == axes[index]['modes']['HEAD']
    assert (ct.AXIS_ASSIST_SIDE, ct.AXIS_ASSIST_UP) == ct.AXIS_LINEAR[1:]


def test_head_mode_recuts_the_orientation_trio(axes):
    """Axes 3-5 are roll/pitch/yaw in CARTESIAN and spin/tilt/yaw in HEAD."""
    for index, cartesian, head in (
            (ct.AXIS_ANGULAR[0], 'angular_roll', 'head_spin'),
            (ct.AXIS_ANGULAR[1], 'angular_pitch', 'head_tilt'),
            (ct.AXIS_ANGULAR[2], 'angular_yaw', 'head_yaw')):
        assert axes[index]['modes']['CARTESIAN'] == cartesian
        assert axes[index]['modes']['HEAD'] == head


def test_the_aim_axes_are_head_only(axes):
    """They were appended for HEAD; a six-axis device never sends them."""
    for index in (ct.AXIS_HEAD_TURN, ct.AXIS_HEAD_NOD, ct.AXIS_HEAD_SWING):
        assert set(axes[index]['modes']) == {'HEAD'}


def test_every_mode_named_is_a_mode_the_node_has(axes):
    known = {ct.MODE_CARTESIAN, ct.MODE_HEAD, ct.MODE_JOINT_EDIT, ct.MODE_HOME,
             ct.MODE_ASSIST}
    for entry in axes.values():
        assert set(entry.get('modes', {})) <= known, entry


# --- buttons ---------------------------------------------------------------

@pytest.mark.parametrize('semantic,index', sorted(BUTTON_OWNERS.items()))
def test_each_button_semantic_sits_on_the_index_the_node_reads(semantic, index,
                                                               buttons):
    assert buttons[index]['semantic'] == semantic


def test_every_button_semantic_in_the_contract_is_real_or_reserved(buttons):
    named = {entry['semantic'] for entry in buttons.values()}
    assert named - set(BUTTON_OWNERS) - set(RESERVED_BUTTONS) == set()


@pytest.mark.parametrize('semantic,index', sorted(RESERVED_BUTTONS.items()))
def test_the_still_reserved_buttons_stay_reserved(semantic, index, buttons):
    """Button 5 is assisted mode's, still unclaimed: nothing else may take it."""
    assert buttons[index]['semantic'] == semantic
    assert buttons[index]['reserved'] is True


def test_nothing_else_is_marked_reserved(buttons):
    reserved = {entry['index'] for entry in buttons.values()
                if entry.get('reserved')}
    assert reserved == set(RESERVED_BUTTONS.values())


def test_no_live_button_collides_with_a_reserved_one(buttons):
    assert set(BUTTON_OWNERS.values()) & set(RESERVED_BUTTONS.values()) == set()


def test_halt_is_marked_latching(buttons):
    """It is the one button whose press does not end when it is released."""
    assert buttons[ct.BUTTON_HALT]['latching'] is True


# --- the things a panel will draw from -------------------------------------

def test_everything_has_a_label_for_a_child_to_read(axes, buttons):
    for entry in list(axes.values()) + list(buttons.values()):
        assert entry.get('label', '').strip(), entry


def test_the_gripper_entries_say_who_owns_them(axes, buttons):
    """A panel cannot tell from the index that a different node listens."""
    assert axes[gt.AXIS_GRIPPER]['owner'] == 'gripper_teleop'
    assert buttons[gt.BUTTON_GRIPPER_TOGGLE]['owner'] == 'gripper_teleop'
