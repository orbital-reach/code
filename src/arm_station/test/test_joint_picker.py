"""The "Pick a joint" buttons: one per joint, colored like the arm, lit by it.

Two halves, both offscreen.

**Agreement with the arm.** The buttons are only worth having if button 3 is
the joint the ARM VIEW paints in color 3. So the joint list is held against
`cartesian_teleop.chain_joints` on the real URDF, the chain's tip against the
launch files, and the palette against `joint_highlight`'s own reading of the
same file. Any one of those drifting would light one color on the screen and
another on the arm, with nothing to say so.

**Behaviour.** The same rules every control here follows: a press only asks,
the arm lights the answer, and a relayout forgets nothing the arm said.
"""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

from arm_station.control import joints as arm_joints
from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.ui import controls as ctl
from arm_station.ui.control_panel import ControlPanel

SRC = Path(__file__).resolve().parents[2]
TELEOP = SRC / 'arm_teleop'
LAUNCH_FILES = (SRC / 'arm_bringup' / 'launch' / 'robot.launch.xml',
                SRC / 'arm_gazebo' / 'launch' / 'sim_teleop.launch.xml')
SIX = ['joint1', 'joint2', 'joint3', 'joint4', 'joint5', 'joint6']


@pytest.fixture(scope='module')
def urdf_xml():
    import xacro
    from ament_index_python.packages import get_package_share_directory
    share = Path(get_package_share_directory('arm_description'))
    return xacro.process_file(
        str(share / 'urdf' / 'arm.urdf.xacro'),
        mappings={'end_effector': 'adaptive_gripper',
                  'camera_mount': 'arducam_wrist'}).toxml()


@pytest.fixture(scope='module')
def palette():
    return arm_joints.load_palette(TELEOP)


@pytest.fixture(scope='module')
def contract():
    path = TELEOP / 'config' / 'joy_contract.yaml'
    return JoyContract(yaml.safe_load(path.read_text(encoding='utf-8')))


@pytest.fixture
def panel(contract, palette, qapp):
    made = ControlPanel(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    made.set_joint_palette(palette)
    made.set_joints(SIX)
    made.set_mode('JOINT_EDIT')
    return made


def picker_of(panel):
    (found,) = [w for w in panel.widgets
                if w.control.kind == sch.KIND_JOINT_PICKER]
    return found


# --- agreeing with the arm ------------------------------------------------

def test_the_joints_are_the_ones_the_teleop_drives(urdf_xml):
    from urdf_parser_py.urdf import URDF
    from arm_teleop.cartesian_teleop import chain_joints
    robot = URDF.from_xml_string(urdf_xml)
    theirs = [j.name for j in chain_joints(robot, arm_joints.BASE_LINK,
                                           arm_joints.TIP_LINK)
              if j.type in ('revolute', 'continuous')]
    assert arm_joints.arm_joints(urdf_xml) == theirs == SIX


def test_the_gripper_gets_no_button(urdf_xml):
    assert not [n for n in arm_joints.arm_joints(urdf_xml) if 'gripper' in n]


@pytest.mark.parametrize('launch', LAUNCH_FILES, ids=lambda p: p.name)
def test_the_chain_ends_where_the_launch_files_say(launch):
    """joint_highlight gets tip_link from these; the station assumes it."""
    root = ET.parse(launch).getroot()
    (arg,) = [a for a in root.iter('arg') if a.get('name') == 'tip_link']
    assert arg.get('default') == arm_joints.TIP_LINK


def test_the_station_reads_the_palette_the_arm_is_painted_with(palette):
    from arm_teleop import joint_highlight as jh
    theirs = jh.load_palette(TELEOP / 'config' / 'joint_colors.yaml')
    ours = [tuple(int(c[i:i + 2], 16) / 255.0 for i in (1, 3, 5)) for c in palette]
    assert ours == pytest.approx(theirs)


def test_both_sides_wrap_the_same_way(palette):
    from arm_teleop import joint_highlight as jh
    for i in range(3 * len(palette)):
        assert (arm_joints.color_for(i, palette)
                == palette[jh.color_for(i, list(range(len(palette))))])


def test_no_joint_is_colored_like_stop(palette):
    """Red is STOP on this station. A red joint button would say otherwise."""
    for color in palette:
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        assert not (r > 180 and g < 90 and b < 90), color


# --- reading the description ----------------------------------------------

def test_a_description_that_is_not_xml_says_so():
    with pytest.raises(arm_joints.JointsError):
        arm_joints.arm_joints('not a robot')


def test_a_description_with_no_path_to_the_tip_says_so():
    xml = ('<robot name="r"><link name="base_link"/><link name="a"/>'
           '<joint name="j" type="revolute"><parent link="base_link"/>'
           '<child link="a"/></joint></robot>')
    with pytest.raises(arm_joints.JointsError):
        arm_joints.arm_joints(xml)


def test_fixed_joints_are_walked_through_but_not_listed():
    xml = ('<robot name="r"><link name="base_link"/><link name="a"/>'
           '<link name="b"/><link name="tcp"/>'
           '<joint name="j1" type="continuous"><parent link="base_link"/>'
           '<child link="a"/></joint>'
           '<joint name="mount" type="fixed"><parent link="a"/>'
           '<child link="b"/></joint>'
           '<joint name="j2" type="revolute"><parent link="b"/>'
           '<child link="tcp"/></joint></robot>')
    assert arm_joints.arm_joints(xml) == ['j1', 'j2']


def test_a_bad_palette_says_so(tmp_path):
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config' / 'joint_colors.yaml').write_text("colors: ['red']\n")
    with pytest.raises(arm_joints.JointsError):
        arm_joints.load_palette(tmp_path)


# --- the scheme -----------------------------------------------------------

def test_the_default_scheme_has_a_picker_in_joint_edit():
    loaded = sch.load(sch.DEFAULT_SCHEME)
    kinds = [c.kind for c in loaded.controls_for('JOINT_EDIT')]
    assert sch.KIND_JOINT_PICKER in kinds


def test_a_picker_cannot_claim_a_joy_semantic():
    with pytest.raises(sch.SchemeError):
        sch.from_dict({'name': 'x', 'modes': {'JOINT_EDIT': [
            {'kind': 'joint_picker', 'semantic': 'joint_next'}]}})


# --- the buttons ----------------------------------------------------------

def test_one_numbered_button_per_joint_base_first(panel):
    picker = picker_of(panel)
    assert list(picker.buttons) == SIX
    assert [b.text() for b in picker.buttons.values()] == ['1', '2', '3', '4', '5', '6']
    assert picker.buttons['joint3'].toolTip() == 'joint3'


def test_it_waits_until_the_arm_says_what_joints_it_has(contract, qapp):
    made = ControlPanel(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    made.set_mode('JOINT_EDIT')
    picker = picker_of(made)
    assert picker.buttons == {}
    assert not picker.waiting_label.isHidden()
    made.set_joints(SIX)
    assert list(picker.buttons) == SIX
    assert picker.waiting_label.isHidden()


def test_pressing_asks_the_arm(panel):
    asked = []
    panel.joint_requested.connect(asked.append)
    picker_of(panel).buttons['joint4'].click()
    assert asked == ['joint4']


def test_pressing_does_not_light_it(panel):
    picker = picker_of(panel)
    picker.press('joint4')
    assert picker.selected is None
    assert not picker.buttons['joint4'].property('lit')


def test_the_arm_lights_it(panel):
    panel.set_selected_joint('joint4')
    picker = picker_of(panel)
    assert picker.buttons['joint4'].property('lit')
    assert [n for n, b in picker.buttons.items() if b.property('lit')] == ['joint4']


def test_picking_a_joint_sends_nothing_on_joy(panel):
    """It asks on /arm_teleop/select_joint. /joy only knows prev/next."""
    picker_of(panel).press('joint2')
    payloads = []
    panel.joy_ready.connect(lambda axes, buttons: payloads.append(buttons))
    panel.tick()
    assert not any(payloads[-1])


def test_picking_a_joint_releases_the_jog(panel):
    (jog,) = [w for w in panel.widgets
              if w.control.kind == sch.KIND_SLIDER
              and w.control.semantic == 'joint_jog']
    jog.set_value(0.8)
    picker_of(panel).press('joint5')
    assert jog.value == 0.0


def test_a_joint_the_row_does_not_show_is_ignored(panel):
    asked = []
    panel.joint_requested.connect(asked.append)
    picker_of(panel).press('gripper_joint')
    assert asked == []


def test_a_relayout_keeps_the_joints_and_the_selection(panel):
    panel.set_selected_joint('joint2')
    panel.set_mode('CARTESIAN')
    panel.set_mode('JOINT_EDIT')
    picker = picker_of(panel)
    assert list(picker.buttons) == SIX
    assert picker.buttons['joint2'].property('lit')


def test_the_selection_is_learned_even_in_another_mode(panel):
    panel.set_mode('CARTESIAN')
    panel.set_selected_joint('joint6')
    panel.set_mode('JOINT_EDIT')
    assert picker_of(panel).buttons['joint6'].property('lit')


# --- the colors -----------------------------------------------------------

def test_each_button_is_its_joints_color(panel, palette):
    picker = picker_of(panel)
    for index, name in enumerate(SIX):
        assert picker.color_of(name) == palette[index]
        assert palette[index].lower() in picker.buttons[name].styleSheet().lower()


def test_the_selected_one_is_filled_and_rimmed(panel, palette):
    panel.set_selected_joint('joint3')
    sheet = picker_of(panel).buttons['joint3'].styleSheet().lower()
    assert f'background-color: {palette[2].lower()}' in sheet
    assert '#ffffff' in sheet


def test_the_others_are_darkened(panel, palette):
    panel.set_selected_joint('joint3')
    sheet = picker_of(panel).buttons['joint1'].styleSheet().lower()
    assert f'background-color: {palette[0].lower()}' not in sheet
    assert f'border: 2px solid {palette[0].lower()}' in sheet


def test_with_no_palette_the_buttons_are_plain(contract, qapp):
    made = ControlPanel(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    made.set_joints(SIX)
    made.set_mode('JOINT_EDIT')
    picker = picker_of(made)
    assert all(b.styleSheet() == '' for b in picker.buttons.values())
    assert picker.color_of('joint1') is None


def test_the_widget_builds_on_its_own(qapp, palette):
    control = sch.Control(kind=sch.KIND_JOINT_PICKER, semantics=(),
                          label='Pick a joint')
    picker = ctl.build(control)
    picker.set_joints(SIX, palette)
    assert len(picker.buttons) == 6
