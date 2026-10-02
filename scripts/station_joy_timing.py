#!/usr/bin/env python3
"""
Record how steadily the station's input reaches teleop, and whether motion stutters.

    source scripts/station_env.sh     # the station's domain and DDS profile
    python3 scripts/station_joy_timing.py --seconds 60

Listens only - it publishes nothing and cannot move anything. Run it while
someone drives the arm from the station's on-screen panel.

WHY. cartesian_teleop treats /joy older than JOY_STALE_TIMEOUT (0.2 s) as the
controls being released, and stops. The keyboard node publishes /joy from its
own process; the station's panel publishes it from a Qt timer on the GUI's
main thread, which also draws the camera views and the arm view. If that
thread stalls past 0.2 s, the arm stops and lurches back into motion - which
would look exactly like jitter that only happens from the GUI. This measures
the two things that would show it:

  /joy                    gaps between arrivals, and each message's age on
                          arrival (receive time minus its header stamp), so a
                          late SEND and a slow DELIVERY can be told apart.
  the arm's command topic gaps, and STALLS: stretches where the commanded
                          joints stop changing although /joy is asking for
                          motion.
"""
import argparse
import math
import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Joy, JointState

STALE_S = 0.2              # cartesian_teleop's JOY_STALE_TIMEOUT
STILL_S = 0.12             # a command stream unchanged this long is a stall
WARMUP_S = 1.0             # dropped from each topic's start: discovery, not the
                           # station - a self-test showed 230 ms ages there
MOVED_RAD = 1e-5           # smaller than this between commands is "unchanged"


def stats(xs):
    """Compact distribution string, in ms."""
    if not xs:
        return 'none'
    s = sorted(xs)

    def q(p):
        return s[int(round(p * (len(s) - 1)))]
    return ('n=%d  p50 %.0f  p90 %.0f  p99 %.0f  max %.0f ms'
            % (len(s), q(0.5), q(0.9), q(0.99), s[-1]))


class Recorder(Node):
    """Stamps every /joy and every arm command on arrival."""

    def __init__(self, command_topic):
        """Subscribe, with the QoS each publisher uses."""
        super().__init__('station_joy_timing')
        self.joy = []        # (arrival s, age ms, any axis or button active)
        self.cmd = []        # (arrival s, positions)
        self.create_subscription(Joy, '/joy', self.on_joy,
                                 qos_profile_sensor_data)
        self.create_subscription(JointState, command_topic, self.on_cmd,
                                 qos_profile_sensor_data)

    def on_joy(self, msg):
        """Record arrival time, age, and whether it asks for anything."""
        now = self.get_clock().now()
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        age = (now.nanoseconds * 1e-9 - stamp) * 1000.0 if stamp else math.nan
        active = any(abs(a) > 0.05 for a in msg.axes) or any(msg.buttons)
        self.joy.append((time.monotonic(), age, active))

    def on_cmd(self, msg):
        """Record arrival time and the commanded positions."""
        self.cmd.append((time.monotonic(), list(msg.position)))


def main():
    """Listen for --seconds, then print what the timing looked like."""
    p = argparse.ArgumentParser()
    p.add_argument('--seconds', type=float, default=60.0)
    p.add_argument('--command-topic', default='/mycobot/joint_commands',
                   help='the real arm; mock hardware has no such topic')
    a = p.parse_args()
    rclpy.init()
    node = Recorder(a.command_topic)
    end = time.monotonic() + a.seconds
    print('listening for %.0f s - drive the arm from the station now'
          % a.seconds, flush=True)
    while rclpy.ok() and time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.05)
    joy = [j for j in node.joy if j[0] >= node.joy[0][0] + WARMUP_S] \
        if node.joy else []
    cmd = [c for c in node.cmd if c[0] >= node.cmd[0][0] + WARMUP_S] \
        if node.cmd else []
    node.destroy_node()
    rclpy.shutdown()

    if len(joy) < 2:
        sys.exit('no /joy arrived - is the station up, on this ROS domain?')
    span = joy[-1][0] - joy[0][0]
    gaps = [(b[0] - a_[0]) * 1000.0 for a_, b in zip(joy, joy[1:])]
    active_gaps = [g for g, (a_, b) in zip(gaps, zip(joy, joy[1:]))
                   if a_[2] or b[2]]
    print('\n/joy: %d messages over %.1f s = %.1f Hz' % (len(joy), span,
                                                       (len(joy) - 1) / span))
    print('  gaps, all          %s' % stats(gaps))
    print('  gaps, while driving %s' % stats(active_gaps))
    print('  gaps over %.0f ms (teleop stops): %d, of them while driving: %d'
          % (STALE_S * 1000, sum(g > STALE_S * 1000 for g in gaps),
             sum(g > STALE_S * 1000 for g in active_gaps)))
    ages = [j[1] for j in joy if not math.isnan(j[1])]
    print('  age on arrival     %s' % stats(ages))

    if len(cmd) < 2:
        print('\n%s: %d messages - nothing to judge (mock hardware has no '
              'such topic)' % (a.command_topic, len(cmd)))
        return
    cgaps = [(b[0] - a_[0]) * 1000.0 for a_, b in zip(cmd, cmd[1:])]
    print('\n%s: %d messages = %.1f Hz' % (
        a.command_topic, len(cmd), (len(cmd) - 1) / (cmd[-1][0] - cmd[0][0])))
    print('  gaps               %s' % stats(cgaps))

    # stalls: the command stops changing while /joy is asking for motion
    def driving_at(t):
        recent = [j for j in joy if t - STALE_S <= j[0] <= t]
        return any(j[2] for j in recent)
    stalls, still_since = [], None
    for (t0, p0), (t1, p1) in zip(cmd, cmd[1:]):
        moved = any(abs(x - y) > MOVED_RAD for x, y in zip(p0, p1))
        if not moved and driving_at(t1):
            still_since = still_since if still_since is not None else t0
        else:
            if still_since is not None and t1 - still_since > STILL_S:
                stalls.append((still_since, (t1 - still_since) * 1000.0))
            still_since = None
    print('  stalls - commands unchanged over %.0f ms while /joy asked for '
          'motion: %d' % (STILL_S * 1000, len(stalls)))
    if stalls:
        print('  stall lengths      %s' % stats([s for _, s in stalls]))
        joy_gap_near = 0
        for t, _ in stalls:
            near = [g for g, (a_, b) in zip(gaps, zip(joy, joy[1:]))
                    if abs(b[0] - t) < 0.3 and g > STALE_S * 1000]
            joy_gap_near += bool(near)
        print('  stalls with a /joy gap over %.0f ms within 0.3 s: %d of %d'
              % (STALE_S * 1000, joy_gap_near, len(stalls)))


if __name__ == '__main__':
    main()
