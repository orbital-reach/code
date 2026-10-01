#!/usr/bin/env python3
"""
Time a held teleop key through every stage, from /joy to the arm and back.

    python3 scripts/teleop_latency.py --axis 1 --hold 1.0

Run against a live stack started with keyboard:=false (this script IS the
keyboard). It publishes /joy exactly as keyboard_teleop does - 10 axes,
15 buttons, continuously - holds one axis at full deflection, lets go, and
timestamps the first change on each stage after the press and the last change
after the release:

    /joy                                          the key
    /arm_trajectory_controller/joint_trajectory   cartesian_teleop reacted
    /mycobot/joint_commands                       the controller and plugin
    /joint_states                                 WHAT RVIZ SHOWS
    /mycobot/measured_joint_states                the arm, read once settled

Written 2026-10-01 because every fix that day was validated by a counter, and
the operator's experience did not improve the way the counters said it
should. This measures the thing the operator feels.

It drives the real arm. Keep the hold short and the axis gentle; +/-y near
the home pose is mostly base rotation.
"""
import argparse
import math
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import JointState, Joy
from trajectory_msgs.msg import JointTrajectory

NUM_AXES = 10          # keyboard_teleop's own sizes
NUM_BUTTONS = 15
JOY_HZ = 50.0
JOINTS = ['joint%d' % i for i in range(1, 7)]
MOVED = 0.002          # rad, about 0.1 deg - comfortably above read noise


class Stage:
    """First change after the press, last change after the release."""

    def __init__(self, name):
        """Start with nothing seen."""
        self.name = name
        self.base = None
        self.last = None
        self.first_change = None
        self.last_change = None
        self.count = 0

    def see(self, positions, now, pressed_at):
        """Record one message's positions at time now."""
        self.count += 1
        if self.base is None:
            self.base = list(positions)
            self.last = list(positions)
            return
        changed = any(abs(a - b) > 1e-6 for a, b in zip(positions, self.last))
        moved = any(abs(a - b) > MOVED for a, b in zip(positions, self.base))
        if pressed_at is not None and moved and self.first_change is None:
            self.first_change = now
        if changed:
            self.last_change = now
        self.last = list(positions)


class Probe(Node):
    """Publish /joy and watch every stage."""

    def __init__(self):
        """Wire up the publisher and the four subscriptions."""
        super().__init__('teleop_latency_probe')
        self.joy = self.create_publisher(Joy, '/joy', 10)
        self.pressed_at = None
        self.stages = {k: Stage(k) for k in
                       ('trajectory', 'commands', 'joint_states', 'measured')}
        self.create_subscription(
            JointTrajectory, '/arm_trajectory_controller/joint_trajectory',
            self.on_traj, 10)
        self.create_subscription(
            JointState, '/mycobot/joint_commands',
            lambda m: self.on_js('commands', m), qos_profile_sensor_data)
        self.create_subscription(
            JointState, '/joint_states',
            lambda m: self.on_js('joint_states', m), 10)
        self.create_subscription(
            JointState, '/mycobot/measured_joint_states',
            lambda m: self.on_js('measured', m), qos_profile_sensor_data)

    def on_traj(self, msg):
        """Teleop's output: the last point of each trajectory it sends."""
        if not msg.points:
            return
        idx = [msg.joint_names.index(j) for j in JOINTS
               if j in msg.joint_names]
        pos = [msg.points[-1].positions[i] for i in idx]
        self.stages['trajectory'].see(pos, time.monotonic(), self.pressed_at)

    def on_js(self, key, msg):
        """Any JointState stage, matched by name."""
        try:
            pos = [msg.position[list(msg.name).index(j)] for j in JOINTS]
        except (ValueError, IndexError):
            return
        self.stages[key].see(pos, time.monotonic(), self.pressed_at)

    def send_joy(self, axis=None, value=0.0):
        """One /joy message, as keyboard_teleop sends it."""
        m = Joy()
        m.header.stamp = self.get_clock().now().to_msg()
        m.axes = [0.0] * NUM_AXES
        m.buttons = [0] * NUM_BUTTONS
        if axis is not None:
            m.axes[axis] = value
        self.joy.publish(m)


def pump(node, seconds, axis=None, value=0.0):
    """Publish /joy at JOY_HZ for a while, servicing callbacks."""
    end = time.monotonic() + seconds
    nxt = time.monotonic()
    while time.monotonic() < end:
        if time.monotonic() >= nxt:
            node.send_joy(axis, value)
            nxt += 1.0 / JOY_HZ
        rclpy.spin_once(node, timeout_sec=0.002)


def main():
    """Hold one axis, release, and report each stage's timing."""
    p = argparse.ArgumentParser()
    p.add_argument('--axis', type=int, default=1)
    p.add_argument('--value', type=float, default=1.0)
    p.add_argument('--hold', type=float, default=1.0)
    p.add_argument('--after', type=float, default=3.0)
    p.add_argument('--countdown', type=int, default=8)
    a = p.parse_args()

    rclpy.init()
    node = Probe()
    pump(node, 2.0)                                 # idle, collect baselines
    for k, s in node.stages.items():
        if s.base is None:
            print('WARNING: nothing heard yet on %s' % k)

    print('*** WATCH THE ARM *** axis %d = %+.1f for %.1f s'
          % (a.axis, a.value, a.hold))
    for n in range(a.countdown, 0, -1):
        print('   pressing in %d...' % n, flush=True)
        pump(node, 1.0)

    node.pressed_at = time.monotonic()
    pump(node, a.hold, a.axis, a.value)
    released_at = time.monotonic()
    pump(node, a.after)

    t0 = node.pressed_at
    print('\nstage            first change   last change   msgs   moved by')
    for k in ('trajectory', 'commands', 'joint_states', 'measured'):
        s = node.stages[k]
        first = ('%7.0f ms' % ((s.first_change - t0) * 1000)
                 if s.first_change else '      never')
        last = ('%+7.0f ms' % ((s.last_change - released_at) * 1000)
                if s.last_change and s.last_change > released_at
                else '       -  ')
        moved = ''
        if s.base and s.last:
            moved = ' '.join('%+.1f' % math.degrees(b - c)
                             for b, c in zip(s.last, s.base))
        print('%-14s %12s   %11s   %4d   %s' % (k, first, last, s.count, moved))
    print('\n"first change" is from the key going down; "last change" is from '
          'the key coming up, i.e. how long it kept moving after release.')
    rclpy.shutdown()


if __name__ == '__main__':
    main()
