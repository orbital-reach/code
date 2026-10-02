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


# --------------------------------------------- what JTC reads on activation

def _command_seeded():
    """Map each arm joint to whether its POSITION command interface is seeded."""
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
    return seeded


def test_the_position_command_interface_starts_as_nan():
    """
    REVERSED on 2026-10-01. This test used to assert the opposite.

    joint_trajectory_controller's set_last_command_interface_value_as_state_
    on_activation defaults to TRUE, and its own documentation says: "If they
    have real numeric values, those will be used instead of state interfaces.
    Therefore it is important set command interfaces to NaN ... or state
    values when the hardware is started."

    So NaN on the command interface is not a gap - it is how the controller
    knows to fall back to measured state. A seed was added to "fix" D-020's
    second trap, which misread this, and the seed handed the controller the
    URDF home as a real numeric value: every activation then held the model's
    home instead of where the arm stood. On one real startup that was 559
    commands refused by the bridge's divergence guard, with the arm 50
    degrees from home on joint4. The guard is why nothing moved.

    The previous version of this test enforced that bug.
    """
    seeded = _command_seeded()
    assert seeded, 'the six arm joints should have position command interfaces'
    assert not any(seeded.values()), \
        'a seeded command interface overrides measured state on activation: ' \
        '%s' % [j for j, ok in seeded.items() if ok]


def test_the_state_interface_keeps_its_seed():
    """
    Unseeding the COMMAND interface must not unseed the STATE one.

    mock_components starts its state from this value, and with the command
    interface NaN the controller falls back to exactly this state - so on
    mock it is still where the arm begins. The two seeds were never
    symmetric, which is what the reversed test above got wrong.
    """
    doc = expand()
    # Inside <ros2_control> only. getElementsByTagName('joint') also returns
    # the URDF's kinematic <joint name="joint1" type="revolute">, which shares
    # the name and has no interfaces at all - the first version of this test
    # failed on exactly those, and the test it replaced only passed because
    # it compared None with None for them.
    control = doc.getElementsByTagName('ros2_control')
    assert len(control) == 1, 'expected one ros2_control block'
    checked = 0
    for joint in control[0].getElementsByTagName('joint'):
        if joint.getAttribute('name') not in JOINTS:
            continue
        checked += 1
        found = False
        for node in joint.getElementsByTagName('state_interface'):
            if node.getAttribute('name') != 'position':
                continue
            found = any(p.getAttribute('name') == 'initial_value'
                        for p in node.getElementsByTagName('param'))
        assert found, '%s lost its state seed' % joint.getAttribute('name')
    assert checked == len(JOINTS), 'checked %d joints, not %d' % (
        checked, len(JOINTS))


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


def test_the_arm_controller_interpolates_from_its_last_command():
    """
    Pin the fix for the real arm's shudder, found 2026-10-02.

    cartesian_teleop streams one-point trajectories every 20 ms. Started from
    the MEASURED state - on the real arm, mycobot_bridge's 25 Hz stair-step,
    behind the command - every new point yanked the command back and the
    speed limiter clipped the rush forward: +0.212, -0.141, +0.212 deg per
    cycle on joint1 in a steady hold. From the last command it is a ramp.

    It needs the command interfaces to start as NaN, or the controller would
    adopt a stale command on activation - which is the test above.
    """
    import yaml
    path = (pathlib.Path(get_package_share_directory('arm_bringup'))
            / 'config' / 'ros2_controllers.yaml')
    params = yaml.safe_load(path.read_text())['arm_trajectory_controller'][
        'ros__parameters']
    assert params.get('interpolate_from_desired_state') is True
