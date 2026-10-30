"""
The real arm camera's frames reach every copy of the description, and do
not steer teleop.

wrist_camera (arm_description/config/camera_mounts/arducam_flange.yaml) is a
description arg like camera_mount, and XML launch cannot share one xacro
expansion between files, so each of the three commands must pass it, or the
robot_state_publisher and the IK describe different robots. And
cartesian_teleop steers HEAD by `camera_frame` when the description has it:
the real camera is there to place tags, so with it fitted teleop is told none
and steers by the pretend camera on the gripper, as the station's stick
directions were set against (checked live 2026-10-29: "HEAD moves follow the
gripper ... camera_frame is empty").

Reads the launch files as text; nothing is launched.
"""
import pathlib
import re
import subprocess

HERE = pathlib.Path(__file__).resolve()
SRC = HERE.parents[2]
REPO = SRC.parent
XACRO_FILES = [SRC / 'arm_bringup' / 'launch' / 'control.launch.xml',
               SRC / 'arm_bringup' / 'launch' / 'robot.launch.xml',
               SRC / 'arm_hardware' / 'launch' / 'joint_control.launch.xml']
ROBOT = SRC / 'arm_bringup' / 'launch' / 'robot.launch.xml'


def test_every_xacro_command_passes_wrist_camera():
    for path in XACRO_FILES:
        commands = re.findall(r"command 'xacro [^']*'", path.read_text())
        assert commands, path
        for command in commands:
            assert 'wrist_camera:=$(var wrist_camera)' in command, (path.name, command)
        assert '<arg name="wrist_camera" default="none"' in path.read_text(), path.name


def test_robot_launch_hands_it_to_both_stacks():
    text = ROBOT.read_text()
    assert text.count('<arg name="wrist_camera" value="$(var wrist_camera)"/>') == 2


def test_teleop_is_told_no_camera_when_the_real_one_is_fitted():
    text = ROBOT.read_text()
    let = re.search(r'<let name="teleop_camera_frame"\s+value="\$\(eval (.*?)\)"/>', text, re.S)
    assert let, 'robot.launch.xml lost teleop_camera_frame'
    quoted = let.group(1)
    assert quoted[0] == quoted[-1] == "'", quoted
    expression = quoted[1:-1].replace("\\'", "'")      # launch's own quoting off
    for fitted, want in (('arducam_flange', ''), ('none', 'wrist_optical_frame')):
        assert eval(expression.replace('$(var wrist_camera)', fitted)) == want, fitted
    node = text[text.index('exec="cartesian_teleop"'):]
    node = node[:node.index('</node>')]
    assert '<param name="camera_frame" type="str" value="$(var teleop_camera_frame)"/>' in node


def test_the_station_fits_it_for_every_tool_and_ros_env_can_say_none():
    script = (REPO / 'scripts' / 'arm_stack.sh').as_posix()
    for tool in ('none', 'flexible_gripper', 'lidar', 'magnet'):
        for env, want in (('', 'wrist_camera:=arducam_flange'),
                          ('ARM_WRIST_CAMERA=none ', 'wrist_camera:=none')):
            out = subprocess.run(
                ['bash', '-c', f'source {script} >/dev/null 2>&1; {env}tool_args {tool}; '
                               'echo "${TOOL_ARGS[@]}"'],
                capture_output=True, text=True, check=True).stdout.split()
            assert want in out, (tool, env, out)
