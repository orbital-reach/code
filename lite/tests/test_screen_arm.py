"""
The screen arm: what its docstring says it keeps of ros2_control's mock arm, rule by rule.

Against itself only, as the docstring says: nothing here has been run beside
the real mock stack.
"""

import math
import time

import pytest
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

from station_lite import screen_arm, stack
from station_lite.paths import get_package_share_directory

CONTROLLERS = get_package_share_directory('arm_bringup') + '/config/ros2_controllers.yaml'
ARM = [f'joint{i}' for i in range(1, 7)]


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def trajectory(names, *points):
    """A JointTrajectory, each point (seconds from start, positions)."""
    msg = JointTrajectory(joint_names=list(names))
    for t, q in points:
        point = JointTrajectoryPoint(positions=[float(v) for v in q])
        point.time_from_start.sec = int(t)
        point.time_from_start.nanosec = int(round((t % 1.0) * 1e9))
        msg.points.append(point)
    return msg


def spin_all(*nodes):
    executor = SingleThreadedExecutor()
    for node in nodes:
        executor.add_node(node)
    while any(n._work_ready() for n in nodes):
        executor.spin_once(timeout_sec=0)


@pytest.fixture
def arm(ros):
    clock = Clock()
    made = screen_arm.ScreenArm(stack.description('adaptive_gripper'), CONTROLLERS,
                                stack.controllers('adaptive_gripper'), clock=clock)
    made.clock = clock
    return made


def test_the_joints_and_where_they_start_are_the_descriptions():
    joints = screen_arm.read_description(stack.description('adaptive_gripper'))
    assert [j.name for j in joints][:7] == ARM + ['gripper_joint']
    assert [j.position for j in joints][:7] == [0.0, 0.43, -1.33, -0.08, -0.08, 0.1, 0.145]
    assert [j.name for j in joints if j.commanded] == ARM + ['gripper_joint']
    mimics = {j.name: j.mimic for j in joints if j.mimic}
    assert len(mimics) == 5 and {m[0] for m in mimics.values()} == {'gripper_joint'}


def test_a_bare_flange_has_no_gripper_controller():
    assert stack.controllers('none') == ['joint_state_broadcaster', 'arm_trajectory_controller']
    assert stack.controllers('flexible_gripper')[-1] == 'gripper_controller'


def test_the_controllers_joints_and_rate_are_the_stations_file():
    followers, rate = screen_arm.read_controllers(CONTROLLERS,
                                                  stack.controllers('adaptive_gripper'))
    assert rate == 100.0
    assert followers == {'arm_trajectory_controller': ARM, 'gripper_controller': ['gripper_joint']}


def test_a_controller_of_another_kind_is_refused(tmp_path):
    path = tmp_path / 'c.yaml'
    path.write_text('controller_manager:\n  ros__parameters:\n    x:\n      type: a/B\n')
    with pytest.raises(screen_arm.DescriptionError, match='cannot run'):
        screen_arm.read_controllers(path, ['x'])


def test_a_point_is_reached_in_a_straight_line_by_its_time():
    follower = screen_arm.Follower('c', ['a', 'b'])
    assert follower.take(trajectory(['a', 'b'], (0.02, [1.0, -2.0])), 10.0, [0.0, 0.0]) is None
    assert follower.command(10.0, [0.0, 0.0]) == [0.0, 0.0]
    assert follower.command(10.01, [0.0, 0.0]) == pytest.approx([0.5, -1.0])
    assert follower.command(10.02, [0.5, -1.0]) == pytest.approx([1.0, -2.0])
    assert follower.command(11.0, [1.0, -2.0]) == [1.0, -2.0]


def test_it_starts_from_where_the_joints_were_commanded_as_it_arrived():
    """interpolate_from_desired_state, as the real controller (test_mock_arm.py)."""
    follower = screen_arm.Follower('c', ['a'])
    follower.take(trajectory(['a'], (0.04, [4.0])), 10.0, [1.0])
    # Wherever the joint is said to be, the line starts at the command, 1.
    assert follower.command(10.01, [0.0]) == pytest.approx([1.75])
    assert follower.command(10.02, [9.0]) == pytest.approx([2.5])


def test_points_after_the_first_are_followed_in_turn():
    follower = screen_arm.Follower('c', ['a'])
    follower.take(trajectory(['a'], (1.0, [1.0]), (2.0, [3.0])), 0.0, [0.0])
    assert follower.command(1.5, [9.0]) == pytest.approx([2.0])


def test_a_new_trajectory_replaces_the_old_from_where_the_joints_are():
    follower = screen_arm.Follower('c', ['a'])
    follower.take(trajectory(['a'], (1.0, [10.0])), 0.0, [0.0])
    follower.take(trajectory(['a'], (1.0, [-1.0])), 0.5, [5.0])
    assert follower.command(0.5, [5.0]) == [5.0]
    assert follower.command(1.0, [5.0]) == pytest.approx([2.0])


def test_joint_names_in_another_order_are_mapped_by_name():
    follower = screen_arm.Follower('c', ['a', 'b'])
    follower.take(trajectory(['b', 'a'], (0.1, [2.0, 1.0])), 0.0, [0.0, 0.0])
    assert follower.command(0.1, [0.0, 0.0]) == [1.0, 2.0]


@pytest.mark.parametrize('msg, why', [
    (trajectory([], (0.1, [])), 'Empty joint names'),
    (trajectory(['a'], (0.1, [1.0])), "don't match"),
    (trajectory(['a', 'b', 'c'], (0.1, [1, 2, 3])), "don't match"),
    (trajectory(['a', 'b']), 'Empty trajectory'),
    (trajectory(['a', 'b'], (0.1, [1.0])), 'positions'),
    (trajectory(['a', 'b'], (0.2, [1, 2]), (0.1, [1, 2])), 'strictly increasing'),
])
def test_a_trajectory_the_controller_would_refuse_is_refused(msg, why):
    follower = screen_arm.Follower('c', ['a', 'b'])
    assert why in follower.take(msg, 0.0, [0.0, 0.0])
    assert follower.command(1.0, [7.0, 8.0]) == [7.0, 8.0]


def test_joint_states_say_where_the_trajectory_is_as_the_mock_arm_does(ros, arm):
    heard = []
    listener = Node('listener')
    listener.create_subscription(JointState, '/joint_states', heard.append, 10)
    teleop = Node('teleop')
    out = teleop.create_publisher(JointTrajectory,
                                  '/arm_trajectory_controller/joint_trajectory', 10)
    goal = [0.1, 0.5, -1.2, 0.0, 0.0, 0.2]
    out.publish(trajectory(ARM, (0.04, goal)))
    spin_all(arm)
    for _ in range(5):
        arm.clock.t += 0.01
        arm.update()
    spin_all(listener)
    said = [[dict(zip(m.name, m.position))[j] for j in ARM] for m in heard]
    start = [0.0, 0.43, -1.33, -0.08, -0.08, 0.1]

    def share(s):
        return [a + (b - a) * s for a, b in zip(start, goal)]
    # It arrived at 0 s and is reached at 0.04 s, from the start. Update 1
    # (0.01 s) says what was commanded before it, the start, and commands
    # the trajectory as it will be at 0.02 s; each update after says that
    # command, so what is said is where the trajectory is: half the way at
    # 0.02 s, three quarters at 0.03 s, the goal at 0.04 s.
    assert said[0] == pytest.approx(start)
    assert said[1] == pytest.approx(share(0.5))
    assert said[2] == pytest.approx(share(0.75))
    assert said[3] == pytest.approx(goal)
    assert said[4] == pytest.approx(goal)


def test_a_mimic_joint_follows_its_joint(ros, arm):
    teleop = Node('teleop')
    out = teleop.create_publisher(JointTrajectory, '/gripper_controller/joint_trajectory', 10)
    out.publish(trajectory(['gripper_joint'], (0.01, [-0.5])))
    spin_all(arm)
    for _ in range(3):
        arm.clock.t += 0.01
        arm.update()
    where = arm.positions()
    described = screen_arm.read_description(stack.description('adaptive_gripper'))
    joints = {j.name: j for j in described}
    assert where['gripper_joint'] == pytest.approx(-0.5)
    for name, joint in joints.items():
        if joint.mimic:
            _, multiplier, offset = joint.mimic
            assert where[name] == pytest.approx(-0.5 * multiplier + offset), name


MIMIC_URDF = """<?xml version="1.0"?>
<robot name="r">
  <link name="a"/><link name="b"/><link name="c"/>
  <joint name="j" type="revolute"><parent link="a"/><child link="b"/></joint>
  <joint name="m" type="revolute"><parent link="b"/><child link="c"/>
    <mimic joint="j" multiplier="-2.0" offset="0.25"/></joint>
  <ros2_control name="S" type="system">
    <hardware><plugin>mock_components/GenericSystem</plugin></hardware>
    <joint name="j"><command_interface name="position"/>
      <state_interface name="position"><param name="initial_value">0.5</param></state_interface>
    </joint>
    <joint name="m"><state_interface name="position"/></joint>
  </ros2_control>
</robot>
"""


def test_a_mimic_joints_multiplier_and_offset_both_count(ros, tmp_path):
    """The station's descriptions all have offset 0, so this one has not."""
    controllers = tmp_path / 'c.yaml'
    controllers.write_text(
        'controller_manager:\n  ros__parameters:\n    update_rate: 100\n'
        '    c:\n      type: joint_trajectory_controller/JointTrajectoryController\n'
        'c:\n  ros__parameters:\n    joints: [j]\n    command_interfaces: [position]\n')
    clock = Clock()
    made = screen_arm.ScreenArm(MIMIC_URDF, controllers, ['c'], clock=clock)
    made.update()
    assert made.positions() == {'j': 0.5, 'm': pytest.approx(0.5 * -2.0 + 0.25)}


def test_joint_states_name_every_joint_with_velocity_and_effort_where_it_has_them(ros, arm):
    heard = []
    listener = Node('listener')
    listener.create_subscription(JointState, '/joint_states', heard.append, 10)
    arm.update()
    spin_all(listener)
    msg = heard[-1]
    assert len(msg.name) == len(msg.position) == len(msg.velocity) == len(msg.effort) == 12
    assert list(msg.velocity) == [0.0] * 12
    efforts = dict(zip(msg.name, msg.effort))
    assert efforts['joint1'] == 0.0 and math.isnan(efforts['gripper_left_finger_joint'])
    assert msg.header.stamp.sec > 0


def test_a_best_effort_trajectory_is_not_heard_as_on_dds(ros, arm):
    teleop = Node('teleop')
    out = teleop.create_publisher(JointTrajectory, '/arm_trajectory_controller/joint_trajectory',
                                  QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT))
    out.publish(trajectory(ARM, (0.02, [1.0] * 6)))
    spin_all(arm)
    assert arm.followers['arm_trajectory_controller'].received == 0


def test_the_description_is_latched_for_a_late_listener(ros, arm):
    heard = []
    late = Node('late')
    late.create_subscription(String, '/robot_description', heard.append,
                             QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    spin_all(late)
    assert heard and heard[0].data.startswith('<?xml') and '<ros2_control' in heard[0].data


def test_it_updates_100_times_a_second_when_spun(ros):
    made = screen_arm.ScreenArm(stack.description('none'), CONTROLLERS, stack.controllers('none'))
    heard = []
    listener = Node('listener')
    listener.create_subscription(JointState, '/joint_states', heard.append, 1000)
    executor = SingleThreadedExecutor()
    executor.add_node(made)
    executor.add_node(listener)
    end = time.monotonic() + 1.0
    while time.monotonic() < end:
        executor.spin_once(timeout_sec=end - time.monotonic())
    assert 95 <= len(heard) <= 101, len(heard)
