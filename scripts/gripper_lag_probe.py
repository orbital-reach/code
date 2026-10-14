#!/usr/bin/env python3
"""
Drive the gripper through /joy as the panel does, and time every stage.

    python3 scripts/gripper_lag_probe.py --out grip.csv
    python3 scripts/gripper_lag_probe.py --analyze grip.csv --relay-log relay.log

WHY (2026-10-13, docs/gripper-handoff.md). The operator felt a lag between
the gripper control and the jaws. The jaws themselves start moving within
0.04 s of a command (scripts/mycobot_gripper_check.py), so what is left is
the station's own path, recorded here stage by stage:

    joy     /joy                                  axis 9 (hold) and button 14 (toggle)
    traj    /gripper_controller/joint_trajectory  gripper_teleop's points
    cmd     /mycobot/joint_commands               the controller's output
    state   /mycobot/joint_states                 the bridge: sent while the jaws
                                                  move, read once they settle

--relay-log adds the stage that matters most, each gripper send as the relay
saw it, and from those sends the jaws themselves: their motion is replayed
with the measured start delay and stroke time, so "jaws moving" and "jaws
stopped" are timed for every press. Times in the CSV are wall-clock, as the
relay log's are; on the arm the relay's clock is wrong (lesson 46 in
docs/mycobot-teleop-investigation.md), so pass --relay-offset, the seconds
to ADD to a relay time to get the station's.

WHAT IT MOVES: the gripper and nothing else. Every /joy it publishes is
zero except axis 9 and button 14, the gripper's own (joy_contract.yaml).
Against scripts/fake_mycobot_relay.py it moves nothing.
"""
import argparse
import ast
import csv
import datetime
import sys
import time

AXIS = 9                 # gripper hold: + opens, - closes
BUTTON = 14              # gripper toggle
NUM_AXES = 10            # keyboard_teleop's sizes
NUM_BUTTONS = 19
JOY_HZ = 20.0            # keyboard_teleop's rate
PRESS_TICKS = 3          # a button is held this many cycles, as keyboard_teleop does
# The jaws, MEASURED 2026-10-13 22:27 by reading them while they moved
# (scripts/mycobot_gripper_track.py): every command takes effect ~0.2 s late,
# from rest or mid-stroke, then 0-100 in ~0.9 s - as fake_mycobot_relay.py
# models them. (0.04 s, first written here, was the moving FLAG.)
JAW_START_S = 0.2
JAW_STROKE_S = 0.9
GRIPPER_JOINT = 'gripper_joint'

# (label, kind, value, seconds held, seconds after). kind: hold or toggle.
SEQUENCE = [
    ('hold close', 'hold', -1.0, 2.0, 2.5),
    ('hold open', 'hold', 1.0, 2.0, 2.5),
    ('tap close', 'hold', -1.0, 0.3, 2.5),
    ('tap close', 'hold', -1.0, 0.3, 2.5),
    ('tap open', 'hold', 1.0, 0.3, 2.5),
    ('tap open', 'hold', 1.0, 0.3, 2.5),
    ('toggle', 'toggle', 1, 0.0, 3.0),
    ('toggle', 'toggle', 1, 0.0, 3.0),
]


def joy_values(axis=0.0, button=0):
    """(axes, buttons) for one /joy message: zero but the gripper's two."""
    axes = [0.0] * NUM_AXES
    buttons = [0] * NUM_BUTTONS
    axes[AXIS] = max(-1.0, min(1.0, float(axis)))
    buttons[BUTTON] = 1 if button else 0
    return axes, buttons


def drive(a):
    """Publish the sequence on /joy and record every stage to a CSV."""
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import Joy, JointState
    from trajectory_msgs.msg import JointTrajectory

    rclpy.init()
    node = Node('gripper_lag_probe')
    f = open(a.out, 'w', newline='')
    w = csv.writer(f)
    w.writerow(['t', 'stage', 'value', 'label'])
    seen = {'state': False}

    def rec(stage, value, label=''):
        w.writerow(['%.4f' % time.time(), stage, '%.5f' % value, label])

    def grip_of(msg):
        if GRIPPER_JOINT in msg.name:
            i = msg.name.index(GRIPPER_JOINT)
            if i < len(msg.position):
                return msg.position[i]
        return None

    def on_state(msg):
        v = grip_of(msg)
        if v is not None:
            seen['state'] = True
            rec('state', v)

    def on_cmd(msg):
        v = grip_of(msg)
        if v is not None:
            rec('cmd', v)

    def on_traj(msg):
        if msg.points and msg.points[0].positions:
            rec('traj', msg.points[0].positions[0])

    # Best effort hears reliable and best-effort publishers alike: the
    # bridge publishes its state best effort, which a reliable subscriber
    # never receives.
    qos = QoSProfile(depth=50, reliability=ReliabilityPolicy.BEST_EFFORT)
    node.create_subscription(JointState, '/mycobot/joint_states', on_state, qos)
    node.create_subscription(JointState, '/mycobot/joint_commands', on_cmd, qos)
    node.create_subscription(JointTrajectory,
                             '/gripper_controller/joint_trajectory', on_traj, qos)
    pub = node.create_publisher(Joy, '/joy', 10)

    def spin_for(seconds, axis=0.0, button_ticks=0, label=''):
        end = time.time() + seconds
        tick = 0
        while True:
            msg = Joy()
            msg.header.stamp = node.get_clock().now().to_msg()
            msg.axes, msg.buttons = joy_values(axis, tick < button_ticks)
            pub.publish(msg)
            rec('joy', axis if axis else float(msg.buttons[BUTTON]), label)
            tick += 1
            nxt = time.time() + 1.0 / JOY_HZ
            while time.time() < nxt:
                rclpy.spin_once(node, timeout_sec=max(0.0, nxt - time.time()))
            if time.time() >= end and tick >= button_ticks:
                return

    deadline = time.time() + a.wait
    while not seen['state'] and time.time() < deadline:
        rclpy.spin_once(node, timeout_sec=0.1)
    if not seen['state']:
        sys.exit('no gripper_joint on /mycobot/joint_states in %.0f s: is the '
                 'stack up, with end_effector flexible_gripper, on this '
                 'ROS_DOMAIN_ID?' % a.wait)
    spin_for(1.0, label='idle')
    for label, kind, value, held, after in SEQUENCE:
        print('%s ...' % label, flush=True)
        if kind == 'hold':
            spin_for(held, axis=value, label=label)
        else:
            spin_for(0.0, button_ticks=PRESS_TICKS, label=label)
        spin_for(after, label='rest')
    f.close()
    node.destroy_node()
    rclpy.shutdown()
    print('wrote %s' % a.out)


def relay_sends(path, offset):
    """[(station time, value)] for every set_gripper_value in a relay log."""
    out = []
    for line in open(path, errors='replace'):
        if ' - INFO - get command: ' not in line:
            continue
        stamp, _, data = line.partition(' - INFO - get command: ')
        try:
            b = [int(x, 16) for x in ast.literal_eval(data.strip())]
            t = datetime.datetime.strptime(
                stamp.strip(), '%Y-%m-%d %H:%M:%S,%f').timestamp()
        except (ValueError, SyntaxError):
            continue
        if len(b) >= 7 and b[3] == 0x67:
            out.append((t + offset, b[4]))
    return out


def jaws(sends, t_from, value_from):
    """Replay the measured jaw motion over the sends: [(t, value)] at 10 ms."""
    rate = 100.0 / JAW_STROKE_S
    path, pos, target, go = [], float(value_from), float(value_from), None
    t = t_from
    pending = [s for s in sends if s[0] >= t_from]
    end = (pending[-1][0] if pending else t_from) + JAW_STROKE_S + 0.5
    while t <= end:
        while pending and pending[0][0] + JAW_START_S <= t:
            # Every command takes effect JAW_START_S late, moving or not.
            target, go = float(pending[0][1]), pending[0][0] + JAW_START_S
            pending.pop(0)
        if go is not None and t >= go and pos != target:
            step = rate * 0.01
            pos = target if abs(target - pos) <= step else \
                pos + (step if target > pos else -step)
        path.append((t, pos))
        t += 0.01
    return path


def analyze(a):
    """Per press: when each stage first moved, and when the jaws stopped."""
    rows = [(float(r['t']), r['stage'], float(r['value']), r['label'])
            for r in csv.DictReader(open(a.analyze))]
    presses = []
    prev = 0.0
    for t, stage, v, label in rows:
        if stage != 'joy':
            continue
        active = v != 0.0 and label not in ('idle', 'rest')
        if active and not prev:
            presses.append({'label': label, 'press': t})
        if not active and prev and presses and 'release' not in presses[-1]:
            presses[-1]['release'] = t
        prev = v if label not in ('idle', 'rest') else 0.0
    sends = relay_sends(a.relay_log, a.relay_offset) if a.relay_log else []
    first_state = next((v for t, s, v, _ in rows if s == 'state'), None)
    print('%-11s %7s %7s %7s %7s %8s %8s %9s %9s' % (
        'press', 'traj', 'cmd', 'state', 'send', 'jaws go', 'n sends',
        'rel>send', 'rel>stop'))
    for i, p in enumerate(presses):
        nxt = presses[i + 1]['press'] if i + 1 < len(presses) else 1e18

        def first(stage, after=p['press']):
            base = None
            for t, s, v, _ in rows:
                if s != stage or t > nxt:
                    continue
                if t < after:
                    base = v
                elif base is None or abs(v - base) > 1e-6:
                    return t
            return None

        cells = []
        for stage in ('traj', 'cmd', 'state'):
            t = first(stage)
            cells.append('%7.3f' % (t - p['press']) if t else '      -')
        mine = [s for s in sends if p['press'] <= s[0] < nxt]
        send_t = mine[0][0] - p['press'] if mine else None
        cells.append('%7.3f' % send_t if mine else '      -')
        go = stop_after_release = last_after_release = None
        if mine:
            before = [s for s in sends if s[0] < p['press']]
            start_v = before[-1][1] if before else (first_state or 100)
            path = jaws([s for s in sends if s[0] < nxt], p['press'], start_v)
            moving = [t for (t, v), (_, v0) in zip(path[1:], path) if v != v0]
            if moving:
                go = moving[0] - p['press']
                rel = p.get('release', p['press'])
                stop_after_release = moving[-1] - rel
            last_after_release = mine[-1][0] - p.get('release', p['press'])
        cells.append('%8.3f' % go if go is not None else '       -')
        cells.append('%8d' % len(mine))
        cells.append('%9.3f' % last_after_release
                     if last_after_release is not None else '        -')
        cells.append('%9.3f' % stop_after_release
                     if stop_after_release is not None else '        -')
        print('%-11s %s' % (p['label'], ' '.join(cells)))
    print('\nseconds after the press (or, for rel>, after the release): '
          'teleop point, controller output, bridge state, relay send, jaws '
          'moving (replayed from the sends with the measured motion), sends, '
          'last send and jaws stopped after the release')


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('--out', default='grip.csv')
    p.add_argument('--analyze', metavar='CSV')
    p.add_argument('--relay-log')
    p.add_argument('--relay-offset', type=float, default=0.0)
    p.add_argument('--wait', type=float, default=60.0)
    a = p.parse_args(argv)
    if a.analyze:
        analyze(a)
    else:
        drive(a)


if __name__ == '__main__':
    main()
