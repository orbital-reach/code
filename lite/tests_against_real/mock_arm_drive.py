#!/usr/bin/env python3
"""
Put the mock arm through a fixed set of trajectories; print what /joint_states said. JSON out.

    python3 mock_arm_drive.py <workspace> real     # with ROS sourced: the station's own
    python3 mock_arm_drive.py <workspace> lite     # Lite's screen arm, on its stand-ins

`real` starts what arm_bringup's control.launch.xml starts for the screen
arm, as programs of their own, each in a session of its own:
robot_state_publisher and ros2_control_node, given the adaptive gripper's
description (Lite's expanded file, the same text: lite/tools/expand_urdf.py)
and arm_bringup's ros2_controllers.yaml through params files, and a spawner
for each controller. Run on the ROS domain the caller gives (test_mock_arm.py
gives a private one, LOCALHOST). Not `ros2 launch`: backgrounded, it ignores
SIGINT and can leave its nodes behind (CLAUDE.md). Every program is stopped
by its process group, and each PID is checked gone before this exits.

`lite` makes station_lite's ScreenArm in this process instead.

The same driver node then runs, in real time, in either world:

    step     one point, 0.5 s out, from rest: the curve's shape and arrival
    stream   one point every 20 ms, 20 ms out, joint1 at 0.4 rad/s: teleop's
             way, for the lag behind it
    gripper  the gripper's controller to -0.5 over 0.3 s: the mimic joints
    refused  a trajectory naming five of the six joints: nothing should move

and prints every /joint_states it heard, with when, relative to each send.
"""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time

ARM = [f'joint{i}' for i in range(1, 7)]
STEP = [0.2, -0.1, 0.15, 0.1, -0.2, 0.3]
STREAM_RAD_S = 0.4
TICK_S = 0.02
STARTUP_TIMEOUT_S = 60.0


def start_real(workspace: Path, urdf: str, folder: Path):
    """The station's four programs, each its own session; (processes, spawners)."""
    description = folder / 'description.yaml'
    import yaml
    description.write_text(yaml.safe_dump(
        {'/**': {'ros__parameters': {'robot_description': urdf}}}))
    controllers = workspace / 'src' / 'arm_bringup' / 'config' / 'ros2_controllers.yaml'
    lib = Path('/opt/ros/jazzy/lib')
    log = open(folder / 'programs.log', 'ab')

    def run(command):
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, start_new_session=True)
    programs = [
        run([str(lib / 'robot_state_publisher' / 'robot_state_publisher'), '--ros-args',
             '--params-file', str(description)]),
        run([str(lib / 'controller_manager' / 'ros2_control_node'), '--ros-args',
             '-r', '__node:=controller_manager',
             '--params-file', str(description), '--params-file', str(controllers)]),
    ]
    spawners = [run([sys.executable, str(lib / 'controller_manager' / 'spawner'), name,
                     '--switch-timeout', '30', '--service-call-timeout', '40'])
                for name in ('joint_state_broadcaster', 'arm_trajectory_controller',
                             'gripper_controller')]
    return programs, spawners


def stop(processes):
    """SIGINT each process's group, then SIGKILL what is left; True if all are gone."""
    for process in processes:
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGINT)
            except ProcessLookupError:
                pass
    deadline = time.monotonic() + 10.0
    for process in processes:
        try:
            process.wait(timeout=max(0.1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5.0)
    return all(not Path(f'/proc/{p.pid}').exists() for p in processes)


def drive(world: str, workspace: Path):
    import rclpy
    from rclpy.node import Node
    from rclpy.executors import SingleThreadedExecutor
    from sensor_msgs.msg import JointState
    from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

    urdf = (workspace / 'lite' / 'data' / 'urdf' / 'adaptive_gripper.urdf').read_text()
    rclpy.init()
    folder = Path(tempfile.mkdtemp())
    programs, spawners, arm = [], [], None
    out = {'world': world, 'events': {}}
    try:
        if world == 'real':
            programs, spawners = start_real(workspace, urdf, folder)
        else:
            sys.path.insert(0, str(workspace / 'lite'))
            from station_lite import screen_arm, stack
            from station_lite.screen_arm import ScreenArm
            out['screen_arm'] = screen_arm.__file__
            controllers = workspace / 'src' / 'arm_bringup' / 'config' / 'ros2_controllers.yaml'
            arm = ScreenArm(urdf, controllers, stack.controllers('adaptive_gripper'))

        node = Node('mock_arm_drive')
        heard = []

        def hear(m):
            stamp = m.header.stamp.sec + m.header.stamp.nanosec * 1e-9
            heard.append((time.monotonic(), stamp, list(m.name), list(m.position),
                          list(m.velocity), list(m.effort)))
        node.create_subscription(JointState, '/joint_states', hear, 1000)
        arm_out = node.create_publisher(JointTrajectory,
                                        '/arm_trajectory_controller/joint_trajectory', 10)
        grip_out = node.create_publisher(JointTrajectory,
                                         '/gripper_controller/joint_trajectory', 10)
        executor = SingleThreadedExecutor()
        executor.add_node(node)
        if arm is not None:
            executor.add_node(arm)
        spinning = threading.Thread(target=executor.spin, daemon=True)
        spinning.start()

        def send(publisher, names, positions, seconds):
            msg = JointTrajectory(joint_names=list(names))
            point = JointTrajectoryPoint(positions=[float(v) for v in positions])
            point.time_from_start.sec = int(seconds)
            point.time_from_start.nanosec = int(round((seconds % 1.0) * 1e9))
            msg.points = [point]
            publisher.publish(msg)
            return time.monotonic()

        began = time.monotonic()
        while time.monotonic() - began < STARTUP_TIMEOUT_S:
            if (len(heard) > 50 and all(s.poll() is not None for s in spawners)
                    and arm_out.get_subscription_count() and grip_out.get_subscription_count()):
                break
            time.sleep(0.05)
        out['spawners'] = [s.returncode for s in spawners]
        out['startup_s'] = round(time.monotonic() - began, 2)
        time.sleep(1.0)
        first = heard[-1]
        out['names'], out['first_position'] = first[2], first[3]
        out['first_velocity'], out['first_effort'] = first[4], first[5]
        here = dict(zip(first[2], first[3]))
        q0 = [here[j] for j in ARM]

        out['events']['step'] = send(arm_out, ARM, [a + b for a, b in zip(q0, STEP)], 0.5)
        time.sleep(1.0)
        q1 = [a + b for a, b in zip(q0, STEP)]
        start = time.monotonic()
        out['events']['stream'] = start
        sent = []
        for k in range(1, 101):
            target = list(q1)
            target[0] += STREAM_RAD_S * TICK_S * k
            sent.append((send(arm_out, ARM, target, TICK_S), target[0]))
            time.sleep(max(0.0, start + k * TICK_S - time.monotonic()))
        out['stream_sent'] = sent
        time.sleep(0.5)
        out['events']['gripper'] = send(grip_out, ['gripper_joint'], [-0.5], 0.3)
        time.sleep(0.8)
        before = dict(zip(heard[-1][2], heard[-1][3]))
        out['events']['refused'] = send(arm_out, ARM[:5], [0.0] * 5, 0.1)
        time.sleep(0.5)
        after = dict(zip(heard[-1][2], heard[-1][3]))
        out['refused_moved'] = max(abs(after[j] - before[j]) for j in ARM)
        out['heard'] = [(t, stamp, dict(zip(names, positions)))
                        for t, stamp, names, positions, _v, _e in heard]
        executor.shutdown()
    finally:
        out['stopped_all'] = stop(programs + spawners) if world == 'real' else True
        rclpy.try_shutdown()
    return out


if __name__ == '__main__':
    workspace = Path(sys.argv[1])
    json.dump(drive(sys.argv[2], workspace), sys.stdout)
