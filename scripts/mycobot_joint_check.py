#!/usr/bin/env python3
"""
Move one joint at a time through the real stack, and compare what was
commanded, what the arm's encoders say, and what RViz draws.

    # the real-arm stack WITHOUT teleop, so nothing else commands the arm:
    ros2 launch arm_hardware joint_control.launch.xml rviz:=true
    python3 scripts/mycobot_joint_check.py --joints 2 3 4 5 1 6

    # bigger, slow, and from a slightly extended pose (2026-10-02):
    python3 scripts/mycobot_joint_check.py --joints 2 3 4 5 1 6 \
        --joint-degrees -15 -15 20 20 20 30 --rate 5 --offsets 0 -15 -15 0 0 0

Rehearse with no arm first: run scripts/fake_mycobot_relay.py, and start the
launch with MYCOBOT_HOST=127.0.0.1, MYCOBOT_PORT=<its port> and a ROS domain
of its own (the fake's docstring has the lines).

Each move takes one joint DELTA degrees from the controller's current command
- so no other joint is nudged - over --seconds, holds, and comes back. The
trajectory goes to the same arm_trajectory_controller teleop uses, so the
path is controller -> topic plugin -> mycobot_bridge -> relay -> arm.

What it reports, per move, once the arm has stopped:

  reached     how far the joint really moved, against how far it was told
  error       command minus encoder for the moved joint, at rest
  creep       how much the encoder changed between the first reading after
              the move and the last, i.e. still moving or sagging
  others      the largest change in any joint that was NOT commanded, and
              which joint it was - joint4 moving with joints 2 and 3 was
              found this way, 2026-10-02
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

from control_msgs.msg import JointTrajectoryControllerState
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
ENCODER_STEP_DEG = 360.0 / 4096.0


def which(r):
    """The uncommanded joint that moved most, or '-' if none moved a step."""
    if r['others'] < ENCODER_STEP_DEG:
        return '-'
    return 'j%d %+.2f' % (r['other_joint'], r['other_delta'])


class Check(Node):
    """Keeps the latest of each topic, timestamped on arrival."""

    def __init__(self):
        super().__init__('mycobot_joint_check')
        self.latest = {'cmd': None, 'measured': None, 'rviz': None,
                       'controller': None}
        self.measured_log = []
        for key, topic in (('cmd', '/mycobot/joint_commands'),
                           ('measured', '/mycobot/measured_joint_states'),
                           ('rviz', '/joint_states')):
            self.create_subscription(
                JointState, topic,
                lambda msg, k=key: self.on_msg(k, msg), qos_profile_sensor_data)
        self.create_subscription(
            JointTrajectoryControllerState,
            '/arm_trajectory_controller/controller_state',
            lambda msg: self.latest.update(controller=(time.monotonic(), None)),
            10)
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
    cmd_before = node.latest['cmd'][1]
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
    moved = [(abs(last[i] - before[i]), i) for i in range(6) if i != j]
    others, other_i = max(moved)
    return {
        'label': label,
        'told': target_deg[j] - cmd_before[j],
        'reached': last[j] - before[j],
        'error': cmd[j] - last[j],
        'creep': last[j] - first[j],
        'others': others,
        'other_joint': other_i + 1,
        'other_delta': last[other_i] - before[other_i],
        'rviz': max(abs(rviz[i] - last[i]) for i in range(6)),
        'settle_s': after[0][0] - t_end,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--joints', type=int, nargs='+', default=[2, 3, 4, 5, 1, 6])
    p.add_argument('--degrees', type=float, default=6.0,
                   help='per move; or give one value per --joints entry')
    p.add_argument('--joint-degrees', type=float, nargs='+', default=None,
                   help='one size per joint in --joints, overriding --degrees;'
                        ' a negative size moves that joint the other way')
    p.add_argument('--seconds', type=float, default=2.0)
    p.add_argument('--rate', type=float, default=None,
                   help='deg/s; if given, each move takes size/rate seconds')
    p.add_argument('--countdown', type=float, default=3.0)
    p.add_argument('--offsets', type=float, nargs=6, default=None,
                   help='first move slowly to the current pose plus these six '
                        'offsets (deg), test there, and come back at the end')
    a = p.parse_args()
    sizes = a.joint_degrees or [a.degrees] * len(a.joints)
    if len(sizes) != len(a.joints) or not all(0 < abs(s) <= 30 for s in sizes):
        sys.exit('sizes must be 0 < |size| <= 30, one per joint')
    if a.rate is not None and not 0.5 <= a.rate <= 15:
        sys.exit('--rate must be 0.5..15 deg/s: this is a gentle check')

    rclpy.init()
    node = Check()
    print('waiting for the controller and the arm...', flush=True)
    needed = ('measured', 'rviz', 'controller')
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and any(node.latest[k] is None
                                              for k in needed):
        node.spin_for(0.2)
    if any(node.latest[k] is None for k in needed):
        sys.exit('no data on %s - is joint_control.launch.xml up?' % ', '.join(
            k for k in needed if node.latest[k] is None))
    node.spin_for(2.0)
    if node.latest['cmd'] is None:
        # The topic plugin publishes a command only while it differs from the
        # state (trigger_joint_command_threshold, 1e-5 rad summed over the
        # joints). With the controller up, silence therefore MEANS command ==
        # state. Waiting for a command used to work only because the real
        # arm's encoders flicker by a count; a still arm never sent one.
        node.latest['cmd'] = node.latest['rviz']
        print('no command published: the controller holds exactly the '
              'measured pose, so that is the command', flush=True)
    if any(math.isnan(d) for d in node.latest['cmd'][1]):
        sys.exit('the controller is commanding NaN - not moving anything')
    print('start, encoders (deg): %s' % ' '.join(
        '%.2f' % d for d in node.latest['measured'][1]), flush=True)
    home_cmd = list(node.latest['cmd'][1])
    slow = a.rate or 5.0
    if a.offsets:
        pose = [c + o for c, o in zip(home_cmd, a.offsets)]
        for i, d in enumerate(pose):
            lo, hi = LIMITS_DEG[i]
            if not lo + LIMIT_MARGIN_DEG <= d <= hi - LIMIT_MARGIN_DEG:
                sys.exit('the offset pose puts joint%d at %.1f, within %.0f of a '
                         'stop; refused' % (i + 1, d, LIMIT_MARGIN_DEG))
        secs = max(abs(o) for o in a.offsets) / slow
        print('\nmoving to the offset pose %s over %.1f s - WATCH THE ARM'
              % (' '.join('%+.0f' % o for o in a.offsets), secs), flush=True)
        node.spin_for(a.countdown)
        node.send(pose, secs)
        node.spin_for(secs + HOLD_S)
        print('at the offset pose, encoders (deg): %s' % ' '.join(
            '%.2f' % d for d in node.latest['measured'][1]), flush=True)

    rows = []
    for jn, size in zip(a.joints, sizes):
        j = jn - 1
        seconds = abs(size) / a.rate if a.rate else a.seconds
        base = list(node.latest['cmd'][1])
        sign = 1.0
        lo, hi = LIMITS_DEG[j]
        if base[j] + size > hi - LIMIT_MARGIN_DEG:
            sign = -1.0
        target = list(base)
        target[j] = base[j] + sign * size
        if not lo + LIMIT_MARGIN_DEG <= target[j] <= hi - LIMIT_MARGIN_DEG:
            print('joint%d: %.1f deg would come within %.0f of a stop; skipped'
                  % (jn, target[j], LIMIT_MARGIN_DEG))
            continue
        print('\njoint%d: %+.0f deg and back, %.1f s each way, starting in '
              '%.0f s - WATCH IT ON THE ARM AND IN RVIZ'
              % (jn, sign * size, seconds, a.countdown), flush=True)
        node.spin_for(a.countdown)
        for tgt, label in ((target, 'joint%d out  %+.0f' % (jn, sign * size)),
                           (base, 'joint%d back %+.0f' % (jn, -sign * size))):
            r = move(node, j, tgt, seconds, label)
            if r is None:
                print('    no encoder reading after the move - stopping')
                node.destroy_node()
                rclpy.shutdown()
                return 1
            rows.append(r)
            print('    reached %+.2f of %+.2f, error %+.2f, creep %+.2f, others '
                  '%.2f (%s), rviz-vs-arm %.2f deg'
                  % (r['reached'], r['told'], r['error'], r['creep'],
                     r['others'], which(r), r['rviz']), flush=True)

    if a.offsets:
        secs = max(abs(o) for o in a.offsets) / slow
        print('\nreturning from the offset pose over %.1f s' % secs, flush=True)
        node.send(home_cmd, secs)
        node.spin_for(secs + HOLD_S)
    print('\nmove              told  reached  error(cmd-arm)  creep  '
          'others  which       rviz-arm  first read after')
    for r in rows:
        print('%-16s %+6.2f  %+6.2f   %+6.2f         %+6.2f  %5.2f  %-10s  %5.2f'
              '     %.2f s' % (r['label'], r['told'], r['reached'], r['error'],
                               r['creep'], r['others'], which(r), r['rviz'],
                               r['settle_s']))
    print('end, encoders (deg): %s' % ' '.join(
        '%.2f' % d for d in node.latest['measured'][1]))
    node.destroy_node()
    rclpy.shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
