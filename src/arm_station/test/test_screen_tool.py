"""
The TOOL dropdown where no real arm is configured (D-083): screen_tool.

arm_power answers the dropdown where the real arm is, and starts only there.
screen_tool answers it everywhere else, for the arm on the screen: it saves
the choice and restarts the mock stack with it, and never says anything on
/station/arm/power, which the GUI reads as arm_power being there.
"""
from pathlib import Path
import re
import subprocess
import time
import xml.dom.minidom

import pytest

from arm_station.power import screen_tool
from arm_station.power import tool as tools

WS_ROOT = Path(__file__).resolve().parents[3]
LAUNCHER = WS_ROOT / 'scripts' / 'run_station.sh'
TEST_DOMAIN = 212


class Log:
    def __init__(self):
        self.lines = []

    def info(self, text):
        self.lines.append(('info', text))

    def warning(self, text):
        self.lines.append(('warning', text))

    def error(self, text):
        self.lines.append(('error', text))


def switcher(tool='flexible_gripper', mode='mock', code=0):
    """A ToolSwitcher on fakes, and the list of what each fake was asked."""
    calls = []
    s = screen_tool.ToolSwitcher(
        tool,
        stack_mode=lambda: calls.append(('status',)) or mode,
        swap_stack=lambda t: calls.append(('swap', t)) or code,
        save=lambda t: calls.append(('save', t)),
        publish=lambda t: calls.append(('say', t)),
        log=Log())
    return s, calls


# --- what a request does -------------------------------------------------------

def test_it_says_the_tool_the_stack_started_with():
    s, calls = switcher('magnet')
    s.start()
    assert calls == [('say', 'magnet')]


def test_a_new_tool_is_saved_said_then_the_screen_arm_restarted_with_it():
    """Said before the swap, as arm_power does: the dropdown and the twin
    follow at once, and the controls come back with it."""
    s, calls = switcher('flexible_gripper')
    assert s.change('lidar') is True
    assert calls == [('status',), ('save', 'lidar'), ('say', 'lidar'),
                     ('swap', 'lidar')]
    assert s.tool == 'lidar'


def test_the_tool_it_has_restarts_nothing():
    s, calls = switcher('lidar')
    assert s.change('lidar') is False
    assert calls == [('say', 'lidar')]


def test_a_tool_the_station_does_not_know_changes_nothing():
    s, calls = switcher('lidar')
    assert s.change('chainsaw') is False
    assert calls == [('say', 'lidar')]


@pytest.mark.parametrize('mode', ['real', 'none'])
def test_only_the_mock_stack_is_ever_swapped(mode):
    """Never a real arm's stack, whatever started it; and with no stack of
    the station's own (--no-stack) there is nothing to restart."""
    s, calls = switcher('flexible_gripper', mode=mode)
    assert s.change('lidar') is False
    assert calls == [('status',), ('say', 'flexible_gripper')]
    assert s.tool == 'flexible_gripper'


def test_a_swap_that_fails_keeps_the_new_tool_and_says_so():
    """As arm_power's FAILED_TOOL: the choice stands, and the log says why."""
    s, calls = switcher('flexible_gripper', code=1)
    assert s.change('magnet') is False
    assert ('swap', 'magnet') in calls and s.tool == 'magnet'
    assert any(level == 'error' for level, _ in s._log.lines)


def test_every_tool_the_dropdown_offers_can_be_asked_for():
    from arm_station.ui.views import TOOL_CHOICES
    for _, tool in TOOL_CHOICES:
        s, calls = switcher('none' if tool != 'none' else 'lidar')
        assert s.change(tool) is True, tool


def test_its_default_is_the_launch_files_own():
    """With ARM_END_EFFECTOR unset, arm_stack.sh leaves the tool to
    robot.launch.xml, and this has to say what that gives."""
    launch = WS_ROOT / 'src' / 'arm_bringup' / 'launch' / 'robot.launch.xml'
    args = xml.dom.minidom.parse(str(launch)).getElementsByTagName('arg')
    (end_effector,) = [a for a in args if a.getAttribute('name') == 'end_effector'
                       and a.hasAttribute('default')]
    assert end_effector.getAttribute('default') == screen_tool.LAUNCH_DEFAULT_TOOL
    assert screen_tool.LAUNCH_DEFAULT_TOOL in tools.TOOLS


# --- where run_station.sh starts it ---------------------------------------------

def started(tmp_path, configured, plug='', with_stack=1, end_effector=''):
    """The `ros2 run` lines arm_power's block of run_station.sh would run."""
    text = LAUNCHER.read_text(encoding='utf-8')
    at = text.index('ros2 run arm_station screen_tool')
    block = text[text.rfind('\nif ', 0, at) + 1:text.index('\nfi\n', at) + 4]
    assert 'ros2 run arm_station arm_power' in block
    # Each start is backgrounded with its output in a log: the stand-in
    # writes what it was asked into a file of its own instead.
    script = '\n'.join([
        'set -eu', 'ros2() { echo "RAN $*" >> "$TMPDIR/ran"; }',
        f'ARM_CONFIGURED={configured}', f'ARM_PLUG_NODE={plug}',
        f'WITH_STACK={with_stack}', f'ARM_END_EFFECTOR={end_effector}',
        'SCRIPT_DIR=/ws/scripts', 'MYCOBOT_HOST=192.0.2.1', block, 'wait'])
    done = subprocess.run(['bash', '-c', script],
                          env={'PATH': '/usr/bin:/bin', 'TMPDIR': str(tmp_path)},
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    ran = tmp_path / 'ran'
    text = ran.read_text(encoding='utf-8') if ran.exists() else ''
    return re.findall(r'^RAN run arm_station (\w+) (.*)$', text, re.M)


def test_without_a_real_arm_the_station_starts_screen_tool(tmp_path):
    ((node, args),) = started(tmp_path, 'mock')
    assert node == 'screen_tool'
    assert 'arm_stack:=/ws/scripts/arm_stack.sh' in args
    assert 'tool:=' not in args          # robot.launch.xml decides, and it says so


def test_screen_tool_is_told_the_saved_or_ros_env_tool(tmp_path):
    ((node, args),) = started(tmp_path, 'mock', end_effector='magnet')
    assert node == 'screen_tool' and 'tool:=magnet' in args


def test_with_the_real_arm_and_its_plug_it_is_arm_power_alone(tmp_path):
    ((node, _),) = started(tmp_path, 'mycobot', plug='2', end_effector='none')
    assert node == 'arm_power'


def test_with_the_real_arm_and_no_plug_neither_starts(tmp_path):
    """The real arm's stack is connected at launch there (D-039): a mock swap
    would take it down. screen_tool would refuse anyway (it reads the stack's
    mode), but it is not started at all."""
    assert started(tmp_path, 'mycobot', plug='') == []


def test_without_the_stations_own_stack_nothing_starts(tmp_path):
    assert started(tmp_path, 'mock', with_stack=0) == []


def test_the_teardown_and_the_install_know_it():
    procs = (WS_ROOT / 'scripts' / 'lib_sim_procs.sh').read_text(encoding='utf-8')
    assert '|arm_power|screen_tool|' in procs
    setup = (WS_ROOT / 'src' / 'arm_station' / 'setup.py').read_text(encoding='utf-8')
    assert "'screen_tool = arm_station.power.screen_tool:main'," in setup


# --- the node, on a private domain, against a stand-in arm_stack.sh -------------

FAKE_STACK = '''#!/usr/bin/env bash
echo "$1 ${ARM_END_EFFECTOR:-}" >> "$(dirname "$0")/calls"
[ "$1" = status ] && echo mock
exit 0
'''


@pytest.fixture
def ros_context():
    import rclpy
    rclpy.init(domain_id=TEST_DOMAIN)
    yield
    if rclpy.ok():
        rclpy.shutdown()


def test_the_node_says_the_tool_restarts_the_stack_and_never_says_power(
        tmp_path, monkeypatch, ros_context):
    import rclpy
    from rclpy.node import Node
    from rclpy.parameter import Parameter
    from std_msgs.msg import String
    # The choice is saved where station_env.sh looks: here, never the
    # user's own ~/.config.
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path / 'config'))
    stack = tmp_path / 'arm_stack.sh'
    stack.write_text(FAKE_STACK)
    stack.chmod(0o755)
    node = screen_tool.ScreenTool(parameter_overrides=[
        Parameter('arm_stack', value=str(stack)),
        Parameter('tool', value='flexible_gripper')])
    gui = Node('screen_tool_test_gui')
    heard = {'tool': [], 'fitted': []}
    gui.create_subscription(String, '/station/arm/tool',
                            lambda m: heard['tool'].append(m.data), screen_tool.LATCHED)
    gui.create_subscription(String, '/station/arm/fitted_tool',
                            lambda m: heard['fitted'].append(m.data), screen_tool.LATCHED)
    request = gui.create_publisher(String, '/station/arm/tool_request', screen_tool.REQUEST)

    def pump(done, seconds=10.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=0.02)
            rclpy.spin_once(gui, timeout_sec=0.02)
            if done():
                return True
        return False

    try:
        assert pump(lambda: heard['tool'] and heard['fitted'])
        assert heard['tool'] == ['flexible_gripper'] == heard['fitted']
        assert pump(lambda: request.get_subscription_count() > 0)
        request.publish(String(data='lidar'))
        calls = tmp_path / 'calls'
        assert pump(lambda: calls.exists() and 'mock lidar' in calls.read_text())
        assert pump(lambda: heard['tool'][-1:] == ['lidar'] == heard['fitted'][-1:])
        lines = calls.read_text().splitlines()
        assert lines[0].split()[0] == 'status' and lines[1] == 'mock lidar', lines
        assert tools.read_tool(config_home=str(tmp_path / 'config')) == 'lidar'
        assert gui.count_publishers('/station/arm/power') == 0
    finally:
        node.stop()
        node.destroy_node()
        gui.destroy_node()


# --- the confirmation's words ---------------------------------------------------

def test_without_a_real_arm_the_confirmation_does_not_ask_for_it_fitted(qapp, monkeypatch):
    from PyQt5.QtWidgets import QMessageBox
    from arm_station.ui import views
    asked = []
    monkeypatch.setattr(QMessageBox, 'question',
                        lambda parent, title, text, *a: asked.append(text) or QMessageBox.No)
    ops = views.OpsView()
    ops.set_tool('flexible_gripper')
    ops.real_arm_possible = False
    ops.tool_box.activated.emit(ops.tool_box.findData('lidar'))
    ops.real_arm_possible = True
    ops.tool_box.activated.emit(ops.tool_box.findData('lidar'))
    assert asked == [views.TOOL_CONFIRM_SCREEN.format(name='Lidar'),
                     views.TOOL_CONFIRM.format(name='Lidar')]
    assert 'fitted' not in asked[0] and 'fitted' in asked[1]
