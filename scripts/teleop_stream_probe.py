#!/usr/bin/env python3
"""
Drive /joy like the station's panel and record every stage of the command path.

    python3 scripts/teleop_stream_probe.py --out stream.csv
    python3 scripts/teleop_stream_probe.py --analyze stream.csv

WHY. On the real arm RViz draws what mycobot_bridge SENT (its publish_sent),
not what the encoders read, so any unevenness RViz shows is unevenness in
the commands. Those are produced by three clocks in a row - cartesian_teleop
at 50 Hz, the controller at 100 Hz, the bridge at 25 Hz - and an IK ladder
that halves a step it cannot fit. This records each stage, all six joints:

    traj    /arm_trajectory_controller/joint_trajectory   teleop's points
    cmd     /mycobot/joint_commands                       the controller's output
    sent    /mycobot/joint_states                         what the bridge sent
    js      /joint_states                                 what RViz draws

It MOVES whatever the stack is connected to. Against
scripts/fake_mycobot_relay.py it moves nothing; against the arm it moves
the arm, by the panel's own speeds.

The input is the panel's: /joy at 20 Hz, one Cartesian axis at a time,
held, then released. --deflect sets how far the stick is pushed.

--listen SECONDS publishes NOTHING. It records the same four stages while
someone else drives - the operator at the station - plus every /joy message
(axes and buttons) and teleop's mode, speed level, selected joint, heading
lock and blocked/halted flags, flushed to the CSV as it goes so a run cut
short is not lost.
"""
import argparse
import csv
import math
import statistics
import sys
import time

AXES = {'x+': (0, 1.0), 'x-': (0, -1.0), 'y+': (1, 1.0), 'y-': (1, -1.0),
        'z+': (2, 1.0), 'z-': (2, -1.0), 'roll+': (3, 1.0),
        'pitch+': (4, 1.0), 'yaw+': (5, 1.0)}
JOINTS = ['joint1', 'joint2', 'joint3', 'joint4', 'joint5', 'joint6']
TOPICS = ('traj', 'cmd', 'sent', 'js')


def listen(a):
    """Record what someone else's driving does, publishing nothing."""
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import (DurabilityPolicy, QoSProfile,
                           qos_profile_sensor_data)
    from sensor_msgs.msg import Joy, JointState
    from std_msgs.msg import Bool, String
    from trajectory_msgs.msg import JointTrajectory

    rclpy.init()
    node = Node('teleop_stream_listener')
    t0 = time.monotonic()
    f = open(a.out, 'w', newline='')
    w = csv.writer(f)
    w.writerow(['t', 'topic'] + JOINTS)

    def now():
        return time.monotonic() - t0

    def by_name(names, positions):
        d = dict(zip(names, positions))
        return [d.get(j, float('nan')) for j in JOINTS]

    def on_js(tag):
        def cb(msg):
            w.writerow([now(), tag] + by_name(msg.name, msg.position))
        return cb

    def on_traj(msg):
        if msg.points:
            w.writerow([now(), 'traj']
                       + by_name(msg.joint_names, msg.points[0].positions))

    def on_joy(msg):
        axes = list(msg.axes) + [0.0] * 9
        w.writerow([now(), 'joy'] + axes[:9]
                   + [''.join(str(int(b)) for b in msg.buttons)])

    def on_state(name):
        def cb(msg):
            w.writerow([now(), 'event:%s=%s' % (name, msg.data)] + [''] * 6)
        return cb

    latched = QoSProfile(depth=1,
                         durability=DurabilityPolicy.TRANSIENT_LOCAL)
    node.create_subscription(JointTrajectory,
                             '/arm_trajectory_controller/joint_trajectory',
                             on_traj, 50)
    node.create_subscription(JointState, '/mycobot/joint_commands',
                             on_js('cmd'), qos_profile_sensor_data)
    node.create_subscription(JointState, '/mycobot/joint_states',
                             on_js('sent'), qos_profile_sensor_data)
    node.create_subscription(JointState, '/joint_states', on_js('js'),
                             qos_profile_sensor_data)
    # Best effort, as the station's panel publishes it (JOY_QOS in
    # arm_station's bridge.py): a reliable subscriber never matches a
    # best-effort publisher, and recorded no /joy at all on 2026-10-07.
    node.create_subscription(Joy, '/joy', on_joy, qos_profile_sensor_data)
    for name in ('mode', 'speed', 'selected_joint', 'heading_lock'):
        node.create_subscription(String, '/arm_teleop/' + name,
                                 on_state(name), latched)
    for name in ('blocked', 'halted'):
        node.create_subscription(Bool, '/arm_teleop/' + name,
                                 on_state(name), latched)
    print('listening for %.0f s, publishing nothing; writing %s'
          % (a.listen, a.out), flush=True)
    end = time.monotonic() + a.listen
    last_flush = time.monotonic()
    try:
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=0.05)
            if time.monotonic() - last_flush > 1.0:
                f.flush()
                last_flush = time.monotonic()
    except KeyboardInterrupt:
        pass
    finally:
        f.close()
        node.destroy_node()
        rclpy.shutdown()
    print('done', flush=True)


def record(a):
    """Run the /joy sequence and write one CSV row per message received."""
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import Joy, JointState
    from trajectory_msgs.msg import JointTrajectory

    rclpy.init()
    node = Node('teleop_stream_probe')
    rows = []
    t0 = time.monotonic()

    def now():
        return time.monotonic() - t0

    def by_name(names, positions):
        d = dict(zip(names, positions))
        return [d.get(j, float('nan')) for j in JOINTS]

    def on_js(tag):
        def cb(msg):
            rows.append([now(), tag] + by_name(msg.name, msg.position))
        return cb

    def on_traj(msg):
        if msg.points:
            rows.append([now(), 'traj']
                        + by_name(msg.joint_names, msg.points[0].positions))

    node.create_subscription(JointTrajectory,
                             '/arm_trajectory_controller/joint_trajectory',
                             on_traj, 50)
    node.create_subscription(JointState, '/mycobot/joint_commands',
                             on_js('cmd'), qos_profile_sensor_data)
    node.create_subscription(JointState, '/mycobot/joint_states',
                             on_js('sent'), qos_profile_sensor_data)
    node.create_subscription(JointState, '/joint_states', on_js('js'),
                             qos_profile_sensor_data)
    pub = node.create_publisher(Joy, '/joy', 10)

    # wait for the stack
    deadline = time.monotonic() + a.wait
    while time.monotonic() < deadline and not any(r[1] == 'js' for r in rows):
        rclpy.spin_once(node, timeout_sec=0.05)
    if not any(r[1] == 'js' for r in rows):
        sys.exit('no /joint_states within %.0f s - is the stack up, on this '
                 'domain?' % a.wait)

    plan = []
    for name in a.moves.split(','):
        plan.append((name, a.hold))
        plan.append((None, a.rest))
    period = 1.0 / a.joy_hz
    events = []
    nxt = time.monotonic()
    # settle first
    for name, dur in [(None, 1.0)] + plan:
        axes = [0.0] * 9
        if name:
            i, s = AXES[name]
            axes[i] = s * a.deflect
        events.append((now(), name or 'rest'))
        end = time.monotonic() + dur
        while time.monotonic() < end:
            msg = Joy()
            msg.header.stamp = node.get_clock().now().to_msg()
            msg.axes = axes
            msg.buttons = [0] * 14
            pub.publish(msg)
            nxt += period
            while time.monotonic() < nxt:
                rclpy.spin_once(node, timeout_sec=max(0.0,
                                                      nxt - time.monotonic()))
    with open(a.out, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['t', 'topic'] + JOINTS)
        for t, name in events:
            w.writerow([t, 'event:' + name] + [''] * 6)
        w.writerows(rows)
    print('wrote %d rows to %s' % (len(rows), a.out))
    node.destroy_node()
    rclpy.shutdown()


def load(path):
    """Return events [(t, name)] and {topic: [(t, [6 rad])]}."""
    events, series = [], {k: [] for k in TOPICS}
    with open(path) as f:
        r = csv.reader(f)
        next(r)
        for row in r:
            t, topic = float(row[0]), row[1]
            if topic.startswith('event:'):
                events.append((t, topic[6:]))
            elif topic in series:
                series[topic].append((t, [float(x) for x in row[2:8]]))
    return events, series


def windows(events, skip):
    """(name, start, end) of each held move, the first `skip` s dropped."""
    out = []
    for (t, name), (t2, _) in zip(events, events[1:]):
        if name != 'rest':
            out.append((name, t + skip, t2))
    return out


def dedupe(samples):
    """Drop consecutive samples whose positions are identical."""
    out = []
    for s in samples:
        if not out or s[1] != out[-1][1]:
            out.append(s)
    return out


def analyze(a):
    """Per move and per stage: how even are the steps on the moving joints."""
    events, series = load(a.analyze)
    print('samples: ' + ', '.join('%s %d' % (k, len(v))
                                  for k, v in series.items()))
    for name, t0, t1 in windows(events, a.skip):
        print('\n=== %s  (%.1f-%.1f s)' % (name, t0, t1))
        for topic in TOPICS:
            raw = [s for s in series[topic] if t0 <= s[0] < t1]
            pts = dedupe(raw)
            if len(pts) < 4:
                print('  %-5s too few samples (%d)' % (topic, len(pts)))
                continue
            dur = pts[-1][0] - pts[0][0]
            dts = [b[0] - a_[0] for a_, b in zip(pts, pts[1:])]
            line = '  %-5s %4d new / %4d msgs, dt p10/50/90 %4.1f/%4.1f/%4.1f ms' % (
                topic, len(pts), len(raw),
                1e3 * pctl(dts, 0.1), 1e3 * pctl(dts, 0.5),
                1e3 * pctl(dts, 0.9))
            print(line)
            for j in range(6):
                steps = [b[1][j] - a_[1][j] for a_, b in zip(pts, pts[1:])]
                total = pts[-1][1][j] - pts[0][1][j]
                if abs(total) < math.radians(0.5):
                    continue
                rate = math.degrees(total) / dur if dur else 0.0
                sgn = 1.0 if total > 0 else -1.0
                fwd = [sgn * math.degrees(s) for s in steps]
                back = sum(1 for s in fwd if s < -1e-6)
                zero = sum(1 for s in fwd if abs(s) <= 1e-6)
                m = statistics.mean(fwd)
                sd = statistics.pstdev(fwd)
                # speed per unit time, which is what the eye sees
                v = [f / (1e3 * d) * 1e3 for f, d in zip(fwd, dts) if d > 0]
                print('      %s %+6.2f deg/s  step %.3f deg  cv %3.0f%%  '
                      'min %.3f max %.3f  back %d zero %d  speed cv %3.0f%%'
                      % (JOINTS[j], rate, m, 100 * sd / abs(m) if m else 0,
                         min(fwd), max(fwd), back, zero,
                         100 * statistics.pstdev(v) / abs(statistics.mean(v))
                         if v and statistics.mean(v) else 0))


def pctl(xs, q):
    """Nearest-rank percentile."""
    xs = sorted(xs)
    return xs[int(round(q * (len(xs) - 1)))] if xs else float('nan')


def main():
    """Record or analyze."""
    p = argparse.ArgumentParser()
    p.add_argument('--out', default='stream.csv')
    p.add_argument('--analyze', metavar='CSV')
    p.add_argument('--listen', type=float, metavar='SECONDS',
                   help='record someone else driving; publish nothing')
    p.add_argument('--moves', default='x+,x-,y+,y-,z+,z-')
    p.add_argument('--deflect', type=float, default=0.3)
    p.add_argument('--hold', type=float, default=2.5)
    p.add_argument('--rest', type=float, default=1.5)
    p.add_argument('--joy-hz', type=float, default=20.0)
    p.add_argument('--wait', type=float, default=60.0)
    p.add_argument('--skip', type=float, default=0.6,
                   help='seconds dropped from the start of each hold')
    a = p.parse_args()
    if a.analyze:
        analyze(a)
    elif a.listen:
        listen(a)
    else:
        record(a)


if __name__ == '__main__':
    main()
