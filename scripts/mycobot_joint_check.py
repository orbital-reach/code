#!/usr/bin/env python3
"""
Move one joint at a time through the real stack, and compare what was
commanded, what the arm's encoders say, and what RViz draws.

    # the real-arm stack WITHOUT teleop, so nothing else commands the arm:
    ros2 launch arm_hardware joint_control.launch.xml rviz:=true
    python3 scripts/mycobot_joint_check.py --joints 2 3 4 5 1 6

Each move takes one joint DELTA degrees from the controller's current command
- so no other joint is nudged - over --seconds, holds, and comes back. The
trajectory goes to the same arm_trajectory_controller teleop uses, so the
path is controller -> topic plugin -> mycobot_bridge -> relay -> arm.

What it reports, per move, once the arm has stopped:

  reached     how far the joint really moved, against how far it was told
  error       command minus encoder for the moved joint, at rest
  creep       how much the encoder changed between the first reading after
              the move and the last, i.e. still moving or sagging
  others      the largest change in any joint that was NOT commanded
  rviz        /joint_states (what RViz draws) minus the encoder, at rest

Watching the arm beside RViz is the part only a person can do: a joint that
turns the other way, or by a visibly different amount, in RViz than on the
arm is a convention error, and the encoders cannot see one.

Refuses any target within LIMIT_MARGIN_DEG of a joint's firmware stop.
"""
import argparse
import math
import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import JointState
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

JOINTS = ['joint%d' % i for i in range(1, 7)]
LIMITS_DEG = [(-168.0, 168.0), (-140.0, 140.0), (-150.0, 150.0),
              (-150.0, 150.0), (-155.0, 160.0), (-180.0, 180.0)]
LIMIT_MARGIN_DEG = 15.0
HOLD_S = 3.0


class Check(Node):
    """Keeps the latest of each topic, timestamped on arrival."""

    def __init__(self):
        super().__init__('mycobot_joint_check')
        self.latest = {'cmd': None, 'measured': None, 'rviz': None}
        self.measured_log = []
        for key, topic in (('cmd', '/mycobot/joint_commands'),
                           ('measured', '/mycobot/measured_joint_states'),
                           ('rviz', '/joint_states')):
            self.create_subscription(
                JointState, topic,
                lambda msg, k=key: self.on_msg(k, msg), qos_profile_sensor_data)
        self.pub = self.create_publisher(
            JointTrajectory, '/arm_trajectory_controller/joint_trajectory', 10)

    def on_msg(self, key, msg):
        pos = dict(zip(msg.name, msg.position))
        if not all(j in pos for j in JOINTS):
            return
        deg = [math.degrees(pos[j]) for j in JOINTS]
        self.latest[key] = (time.monotonic(), deg)
        if key == 'measured':
            self.measured_log.append((time.monotonic(), deg))

    def spin_for(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(self, timeout_sec=0.02)

    def send(self, target_deg, seconds):
        msg = JointTrajectory()
        msg.joint_names = list(JOINTS)
        pt = JointTrajectoryPoint()
        pt.positions = [math.radians(d) for d in target_deg]
        pt.time_from_start.sec = int(seconds)
        pt.time_from_start.nanosec = int((seconds % 1.0) * 1e9)
        msg.points = [pt]
        self.pub.publish(msg)


def move(node, j, target_deg, seconds, label):
    """Command one move, wait it out, and measure at rest."""
    before = node.latest['measured'][1]
    print('  %s ...' % label, flush=True)
    node.send(target_deg, seconds)
    t_end = time.monotonic() + seconds
    node.spin_for(seconds + HOLD_S)
    after = [m for m in node.measured_log if m[0] > t_end]
    if not after:
        return None
    first, last = after[0][1], after[-1][1]
    cmd = node.latest['cmd'][1]
    rviz = node.latest['rviz'][1]
    others = max(abs(last[i] - before[i]) for i in range(6) if i != j)
    return {
        'label': label,
        'told': target_deg[j] - before[j],
        'reached': last[j] - before[j],
        'error': cmd[j] - last[j],
        'creep': last[j] - first[j],
        'others': others,
        'rviz': max(abs(rviz[i] - last[i]) for i in range(6)),
        'settle_s': after[0][0] - t_end,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--joints', type=int, nargs='+', default=[2, 3, 4, 5, 1, 6])
    p.add_argument('--degrees', type=float, default=6.0)
    p.add_argument('--seconds', type=float, default=2.0)
    p.add_argument('--countdown', type=float, default=3.0)
    a = p.parse_args()
    if not 0 < a.degrees <= 10:
        sys.exit('--degrees must be in (0, 10]')

    rclpy.init()
    node = Check()
    print('waiting for the controller and the arm...', flush=True)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and None in node.latest.values():
        node.spin_for(0.2)
    if None in node.latest.values():
        sys.exit('no data on %s - is joint_control.launch.xml up?' % ', '.join(
            k for k, v in node.latest.items() if v is None))
    node.spin_for(2.0)
    print('start, encoders (deg): %s' % ' '.join(
        '%.2f' % d for d in node.latest['measured'][1]), flush=True)

    rows = []
    for jn in a.joints:
        j = jn - 1
        base = list(node.latest['cmd'][1])
        sign = 1.0
        lo, hi = LIMITS_DEG[j]
        if base[j] + a.degrees > hi - LIMIT_MARGIN_DEG:
            sign = -1.0
        target = list(base)
        target[j] = base[j] + sign * a.degrees
        if not lo + LIMIT_MARGIN_DEG <= target[j] <= hi - LIMIT_MARGIN_DEG:
            print('joint%d: %.1f deg would come within %.0f of a stop; skipped'
                  % (jn, target[j], LIMIT_MARGIN_DEG))
            continue
        print('\njoint%d: %+.0f deg and back, in %.0f s - WATCH IT ON THE ARM '
              'AND IN RVIZ' % (jn, sign * a.degrees, a.countdown), flush=True)
        node.spin_for(a.countdown)
        for tgt, label in ((target, 'joint%d out  %+.0f' % (jn, sign * a.degrees)),
                           (base, 'joint%d back %+.0f' % (jn, -sign * a.degrees))):
            r = move(node, j, tgt, a.seconds, label)
            if r is None:
                print('    no encoder reading after the move - stopping')
                node.destroy_node()
                rclpy.shutdown()
                return 1
            rows.append(r)
            print('    reached %+.2f of %+.2f, error %+.2f, creep %+.2f, others '
                  '%.2f, rviz-vs-arm %.2f deg' % (r['reached'], r['told'],
                                                  r['error'], r['creep'],
                                                  r['others'], r['rviz']),
                  flush=True)

    print('\nmove              told  reached  error(cmd-arm)  creep  others  '
          'rviz-arm  first read after')
    for r in rows:
        print('%-16s %+6.2f  %+6.2f   %+6.2f         %+6.2f  %5.2f   %5.2f'
              '     %.2f s' % (r['label'], r['told'], r['reached'], r['error'],
                               r['creep'], r['others'], r['rviz'],
                               r['settle_s']))
    print('end, encoders (deg): %s' % ' '.join(
        '%.2f' % d for d in node.latest['measured'][1]))
    node.destroy_node()
    rclpy.shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
