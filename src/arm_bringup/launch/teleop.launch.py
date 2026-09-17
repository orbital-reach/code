"""
Keyboard -> EE Cartesian teleop bringup.

Starts ros2_control + cartesian_teleop (per-tick IK streaming) +
keyboard_teleop + joint_edit_markers + RViz. No move_group in this stack -
use arm_moveit_config's demo.launch.py for drag-to-plan-and-execute instead.

Why position IK rather than MoveIt Servo: see the module docstring in
arm_teleop/arm_teleop/cartesian_teleop.py. Short version - CLAUDE.md
prefers Python, and this node tracks a commanded straight line to within
0.001 mm. Servo remains a viable fallback, not a ruled-out one.
"""
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition, UnlessCondition
from launch.substitutions import (
    Command, EqualsSubstitution, FindExecutable, LaunchConfiguration,
    PathJoinSubstitution)
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    args = [
        DeclareLaunchArgument(
            'hardware_plugin', default_value='mock_components/GenericSystem',
            description='ros2_control hardware plugin; swap for a real driver.'),
        DeclareLaunchArgument(
            'closed_loop', default_value='false',
            description='Re-seed IK from measured /joint_states every tick. '
                        'Leave false for mock hardware, true for real servos.'),
        DeclareLaunchArgument(
            'orientation_weight', default_value='0.01',
            description='IK weight on orientation error vs position error. '
                        'Lower trades wrist angle for position near singularities.'),
        DeclareLaunchArgument(
            'joint_markers', default_value='true',
            description='Publish the clickable column of joint names and '
                        'the drag ring for RViz. Pure overhead in scripted '
                        'runs with no RViz attached.'),
        DeclareLaunchArgument(
            'default_mode', default_value='CARTESIAN',
            description='Mode to start in: CARTESIAN (translate along fixed '
                        'base axes) or HEAD (translate along the control '
                        'frame the tool looks down). m toggles either way.'),
        DeclareLaunchArgument(
            'end_effector', default_value='adaptive_gripper',
            description='What is bolted to link6: adaptive_gripper, '
                        'flexible_gripper or none.'),
        DeclareLaunchArgument(
            'camera_mount', default_value='arducam_wrist',
            description='What sits between link6 and the end effector: '
                        'arducam_wrist (a bracket carrying a wrist camera) '
                        'or none. Mock hardware renders no images, but the '
                        'mount is still built so this is the same robot the '
                        'sim and the real arm use - bracket, 6 mm of extra '
                        'reach and all.'),
        DeclareLaunchArgument(
            'tip_link', default_value='tcp',
            description='The point Cartesian jogging moves and rotates '
                        'about. tcp is between the fingertips with the '
                        'gripper fitted, on ee_mount without.'),
    ]

    robot_description = {'robot_description': ParameterValue(
        Command([
            PathJoinSubstitution([FindExecutable(name='xacro')]), ' ',
            PathJoinSubstitution([
                FindPackageShare('arm_description'), 'urdf', 'arm.urdf.xacro']),
            ' hardware_plugin:=', LaunchConfiguration('hardware_plugin'),
            ' end_effector:=', LaunchConfiguration('end_effector'),
            ' camera_mount:=', LaunchConfiguration('camera_mount'),
        ]),
        value_type=str,
    )}
    has_gripper = UnlessCondition(
        EqualsSubstitution(LaunchConfiguration('end_effector'), 'none'))

    ros2_controllers_path = PathJoinSubstitution(
        [FindPackageShare('arm_moveit_config'), 'config', 'ros2_controllers.yaml'])

    def spawner(controller, condition=None):
        return Node(
            package='controller_manager', executable='spawner',
            arguments=[controller, '--controller-manager', '/controller_manager'],
            condition=condition)

    nodes = [
        Node(package='robot_state_publisher', executable='robot_state_publisher',
             name='robot_state_publisher', parameters=[robot_description]),
        Node(package='controller_manager', executable='ros2_control_node',
             name='controller_manager',
             parameters=[robot_description, ros2_controllers_path],
             output='screen'),
        spawner('joint_state_broadcaster'),
        spawner('arm_trajectory_controller'),
        spawner('gripper_controller', has_gripper),
        Node(package='arm_teleop', executable='cartesian_teleop',
             name='cartesian_teleop',
             parameters=[robot_description, {
                 'closed_loop': LaunchConfiguration('closed_loop'),
                 'orientation_weight': LaunchConfiguration('orientation_weight'),
                 'default_mode': LaunchConfiguration('default_mode'),
                 'tip_link': LaunchConfiguration('tip_link'),
             }],
             output='screen'),
        Node(package='arm_teleop', executable='gripper_teleop',
             name='gripper_teleop', parameters=[robot_description],
             condition=has_gripper, output='screen'),
        Node(package='arm_teleop', executable='keyboard_teleop',
             name='keyboard_teleop', output='screen'),
        # The RViz half of JOINT_EDIT: click a joint's name to select it,
        # drag the ring that appears on the joint to move it. Just another
        # input device publishing /joint_jog - cartesian_teleop owns the mode
        # and the joint limits either way, so dropping this node only costs
        # the mouse, not the mode.
        Node(package='arm_teleop', executable='joint_edit_markers',
             name='joint_edit_markers',
             parameters=[robot_description,
                         {'tip_link': LaunchConfiguration('tip_link')}],
             condition=IfCondition(LaunchConfiguration('joint_markers')),
             output='screen'),
        Node(package='rviz2', executable='rviz2', name='rviz2',
             arguments=['-d', PathJoinSubstitution(
                 [FindPackageShare('arm_description'), 'rviz', 'view_arm.rviz'])],
             parameters=[robot_description]),
    ]
    return LaunchDescription(args + nodes)
