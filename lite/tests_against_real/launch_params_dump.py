#!/usr/bin/env python3
"""
Print the parameters robot.launch.xml gives its teleop nodes, as the real rcl reads them.

Run with ROS and the workspace sourced (test_launch_params.py does):

    python3 launch_params_dump.py <tool> <config home>      # prints JSON

The launch file is parsed and its arguments and `<let>`s evaluated by
launch's own code, with the arguments scripts/arm_stack.sh gives the screen
arm on the station (mock hardware, the tool's description args,
real_arm_poses, the rest poses read only, no RViz, no keyboard). No node is
started and nothing is included: only the `<let>`s and the two teleop
nodes' parameters are worked out. The params files launch writes for them,
and the ones they name with `from`, are then handed to the real rcl through
an rclpy Context of their own, and what a node of that name would be given
is printed: each parameter's type and value.
"""

import json
from pathlib import Path
import sys

from launch import LaunchContext
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.frontend import Parser
from launch_ros.actions import Node
from launch_ros.actions.set_parameter import SetParameter
import rclpy
from rclpy.context import Context

WANTED = ('cartesian_teleop', 'gripper_teleop')

# scripts/arm_stack.sh's tool_args, and what select_arm adds for mock.
TOOL_ARGS = {
    'none': {'end_effector': 'none', 'camera_mount': 'none'},
    'flexible_gripper': {'end_effector': 'flexible_gripper', 'camera_mount': 'none'},
    'adaptive_gripper': {'end_effector': 'adaptive_gripper', 'camera_mount': 'none'},
}


def screen_arm_args(tool, config_home):
    args = dict(TOOL_ARGS[tool], wrist_camera='arducam_flange', real_arm_poses='true',
                park_store=str(Path(config_home) / 'arm_station' / 'rest_poses.yaml'),
                rviz='false', keyboard='false')
    return args


def evaluate(tool, config_home):
    """{node name: [params file paths]} for the teleop nodes the launch starts."""
    from ament_index_python.packages import get_package_share_directory
    path = Path(get_package_share_directory('arm_bringup')) / 'launch' / 'robot.launch.xml'
    root, parser = Parser.load(str(path))
    description = parser.parse_description(root)
    context = LaunchContext()
    context.launch_configurations.update(screen_arm_args(tool, config_home))
    files, skipped = {}, []
    for entity in description.entities:
        if isinstance(entity, Node):
            if entity.condition is not None and not entity.condition.evaluate(context):
                continue
            entity._perform_substitutions(context)
            # '<node_namespace_unspecified>/cartesian_teleop' at this stage.
            name = entity.node_name.rsplit('/', 1)[-1]
            made = [p for p, _ in entity._Node__expanded_parameter_arguments]
            if name in WANTED:
                files[name] = made
            else:
                _remove_temporary(made)
        elif isinstance(entity, IncludeLaunchDescription):
            continue
        elif isinstance(entity, SetParameter):
            raise RuntimeError('a global <set_parameter>: this script does not apply those')
        elif isinstance(entity, DeclareLaunchArgument) or type(entity).__name__ in (
                'SetLaunchConfiguration',):
            entity.visit(context)
        else:
            skipped.append(type(entity).__name__)
    return files, skipped


def _remove_temporary(paths):
    """Delete the params files launch wrote for a node; never the ones it was given."""
    for path in paths:
        if Path(path).name.startswith('launch_params_'):
            Path(path).unlink()


def as_rcl_reads(name, paths):
    args = ['--ros-args']
    for path in paths:
        args += ['--params-file', path]
    context = Context()
    rclpy.init(args=args, context=context)
    try:
        node = rclpy.create_node(name, context=context)
        out = {}
        for key, parameter in node._parameter_overrides.items():
            value = parameter.value
            out[key] = [parameter.type_.name, list(value) if not isinstance(
                value, (str, bool, int, float)) else value]
        node.destroy_node()
        return out
    finally:
        rclpy.shutdown(context=context)


def main():
    tool, config_home = sys.argv[1], sys.argv[2]
    files, skipped = evaluate(tool, config_home)
    out = {'skipped': sorted(set(skipped)), 'nodes': {}}
    for name, paths in files.items():
        try:
            out['nodes'][name] = as_rcl_reads(name, paths)
        finally:
            _remove_temporary(paths)
    json.dump(out, sys.stdout)


if __name__ == '__main__':
    main()
