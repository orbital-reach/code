"""
Hold up the hardware-plugin seam, which is one string and three parameters.

`hardware_plugin` is the only thing that differs between the simulator, mock
hardware and the real arm, so every guard here is about that swap staying
cheap and staying honest. Two of these tests exist because D-020 named traps
in the chosen plugin that do not appear until servos are moving, and a trap
that only shows up on hardware is exactly the kind worth catching in a test
that needs no hardware.

The parameter names are not taken from documentation. They were read out of
`libjoint_state_topic_hardware_interface.so` with `strings`, because the
binary is what runs. All three appear in `arm.ros2_control.xacro` with that
provenance recorded next to them.
"""
import pathlib

from ament_index_python.packages import get_package_share_directory
import pytest
import xacro

TOPIC_PLUGIN = 'joint_state_topic_hardware_interface/JointStateTopicSystem'
JOINTS = ['joint%d' % i for i in range(1, 7)]


def expand(**mappings):
    """Expand the real description with the given xacro arguments."""
    share = pathlib.Path(get_package_share_directory('arm_description'))
    base = {'robot_model': 'mycobot_280', 'end_effector': 'none',
            'camera_mount': 'none'}
    base.update(mappings)
    doc = xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                             mappings=base)
    return doc


def hardware_params(doc):
    """Return the <param> children of the <hardware> block, as a dict."""
    hw = doc.getElementsByTagName('hardware')
    assert len(hw) == 1, 'exactly one hardware block is expected'
    out = {}
    for node in hw[0].getElementsByTagName('param'):
        text = ''.join(c.nodeValue for c in node.childNodes if c.nodeValue)
        out[node.getAttribute('name')] = text.strip()
    return out


# ------------------------------------------------- the NaN activation trap

def test_the_position_command_interface_carries_an_initial_value():
    """
    D-020's second trap, and the only one with no runtime symptom.

    The topic based plugin has no on_activate, so until something writes a
    command the position command interface holds NaN - and the controller
    publishes that NaN onward for the whole activation window. Nothing errors.
    Seeding the command interface is the fix, and it has to be the COMMAND
    interface: the state interface was already seeded and that did not help,
    because they are separate storage.
    """
    doc = expand()
    seeded = {}
    for joint in doc.getElementsByTagName('joint'):
        name = joint.getAttribute('name')
        if name not in JOINTS:
            continue
        for cmd in joint.getElementsByTagName('command_interface'):
            if cmd.getAttribute('name') != 'position':
                continue
            params = [p.getAttribute('name')
                      for p in cmd.getElementsByTagName('param')]
            seeded[name] = 'initial_value' in params
    assert seeded, 'the six arm joints should have position command interfaces'
    assert all(seeded.values()), \
        'un-seeded position command interfaces stream NaN on activation: %s' \
        % [j for j, ok in seeded.items() if not ok]


def test_the_command_and_state_seeds_agree():
    """
    A command seed that differs from the state seed is a step at startup.

    If the command interface starts somewhere the state interface does not,
    the first control cycle sees an error it never asked for and the arm is
    commanded to close it.
    """
    doc = expand()
    for joint in doc.getElementsByTagName('joint'):
        if joint.getAttribute('name') not in JOINTS:
            continue
        seeds = {}
        for tag in ('command_interface', 'state_interface'):
            for node in joint.getElementsByTagName(tag):
                if node.getAttribute('name') != 'position':
                    continue
                for p in node.getElementsByTagName('param'):
                    if p.getAttribute('name') == 'initial_value':
                        text = ''.join(c.nodeValue for c in p.childNodes
                                       if c.nodeValue)
                        seeds[tag] = float(text)
        assert seeds.get('command_interface') == seeds.get('state_interface'), \
            '%s seeds disagree: %s' % (joint.getAttribute('name'), seeds)


# ------------------------------------------------------ the parameter seam

def test_mock_hardware_gets_no_parameters_at_all():
    """
    The default path must be untouched by the real arm's existence.

    This file is shared by the simulator, mock hardware and the real arm, and
    a stray parameter in the mock's hardware block is the kind of thing that
    works until some plugin starts validating its inputs.
    """
    assert hardware_params(expand()) == {}


def test_the_plugin_parameters_are_emitted_when_set():
    """The macro arguments must actually reach the hardware block."""
    doc = expand(hardware_plugin=TOPIC_PLUGIN,
                 hardware_joint_commands_topic='/mycobot/joint_commands',
                 hardware_joint_states_topic='/mycobot/joint_states')
    assert hardware_params(doc) == {
        'joint_commands_topic': '/mycobot/joint_commands',
        'joint_states_topic': '/mycobot/joint_states',
    }


def test_an_unset_parameter_is_omitted_rather_than_emitted_empty():
    """
    An empty <param> is not the same as no <param>.

    The plugin has its own defaults, /robot_joint_commands and
    /robot_joint_states. Emitting the parameter with an empty value would
    override those defaults with nothing, which is a subscription to the
    empty topic name rather than a fallback.
    """
    doc = expand(hardware_plugin=TOPIC_PLUGIN,
                 hardware_joint_states_topic='/mycobot/joint_states')
    params = hardware_params(doc)
    assert params == {'joint_states_topic': '/mycobot/joint_states'}
    assert 'joint_commands_topic' not in params


def test_the_plugin_swap_changes_nothing_but_the_plugin():
    """
    The seam's whole promise, asserted rather than believed.

    Everything outside <hardware> must be byte-identical between mock and the
    real plugin, because that is what makes the swap one string. If some
    future change makes the description depend on the plugin elsewhere, this
    is where it gets noticed.
    """
    def body(doc):
        """Return the description with its hardware block removed."""
        hw = doc.getElementsByTagName('hardware')[0]
        hw.parentNode.removeChild(hw)
        return doc.toxml()

    assert body(expand()) == body(expand(hardware_plugin=TOPIC_PLUGIN))


def test_sum_wrapped_joint_states_is_available_but_off():
    """
    It exists because the plugin reads it, and is unset because J6 is bounded.

    joint6's firmware limits are +/-180 and the URDF models it as revolute,
    not continuous, so there is nothing to unwrap. Leaving the parameter
    reachable costs nothing; turning it on without a wrapping joint would be
    cargo cult.
    """
    assert hardware_params(expand(hardware_plugin=TOPIC_PLUGIN)) == {}
    doc = expand(hardware_plugin=TOPIC_PLUGIN,
                 hardware_sum_wrapped_joint_states='true')
    assert hardware_params(doc) == {'sum_wrapped_joint_states': 'true'}, \
        'must be lowercase; see the comment in arm.ros2_control.xacro'


@pytest.mark.parametrize('given', ['true', 'True', 'TRUE'])
def test_a_boolean_parameter_is_emitted_lowercase(given):
    """
    Xacro capitalises booleans and ros2_control will not take them that way.

    ${the_param} is evaluated as a Python expression, so "true" becomes the
    bool True and emits as "True". parse_bool in hardware_interface holds
    only the lowercase literals and this plugin compares against "false"
    alone, so a capitalised value is not rejected - it is silently read as
    false, and the parameter looks set in the URDF while doing nothing.
    Found on 2026-10-01 by this test failing on its first run.
    """
    doc = expand(hardware_plugin=TOPIC_PLUGIN,
                 hardware_sum_wrapped_joint_states=given)
    assert hardware_params(doc)['sum_wrapped_joint_states'] == 'true'


def test_a_topic_name_is_not_mangled_by_the_same_evaluation():
    """
    The lowercasing must not reach the string parameters.

    A topic is a name, not a value to normalise. /MyCobot/Joint_Commands is
    a different topic from /mycobot/joint_commands, and only the boolean
    needed the treatment.
    """
    doc = expand(hardware_plugin=TOPIC_PLUGIN,
                 hardware_joint_states_topic='/MyCobot/Joint_States')
    assert hardware_params(doc)['joint_states_topic'] == '/MyCobot/Joint_States'


@pytest.mark.parametrize('plugin', [
    'mock_components/GenericSystem',
    TOPIC_PLUGIN,
])
def test_the_description_still_parses_for_each_plugin(plugin):
    """
    A description that only expands for one backend is not a seam.

    xacro exiting 0 is not the check - a comment containing two dashes once
    produced 253 test errors while xacro was perfectly happy, because the
    tests read the description with a strict parser. This asserts the parse
    the tests actually do.
    """
    doc = expand(hardware_plugin=plugin)
    assert doc.getElementsByTagName('plugin')[0].childNodes[0].nodeValue \
        .strip() == plugin
