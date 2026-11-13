#!/usr/bin/env python3
"""
Drive the station's cartesian_teleop through a fixed script; print what it commands.

The same file runs in two worlds: under a sourced ROS, where the node is on
rclpy and the real PyKDL, and in Station Lite, on the stand-ins.
test_teleop.py runs both and compares the commands, tick for tick. That is
the check the whole of D-069's step 1 rests on: not that each stand-in
matches its original, but that the station's own node does the same thing
on them.

The node is not spun. Its own callbacks are called in a fixed order, a joint
state, a /joy message, then one tick, so that nothing depends on timing.

    python3 teleop_drive.py <workspace> <tool> [long]     # prints JSON
"""

import json
from pathlib import Path
import sys

TOPIC = '/arm_trajectory_controller/joint_trajectory'
HOME = [0.0, 0.1, 1.85, 0.0, 0.85, 0.0]
JOINTS = [f'joint{i}' for i in range(1, 7)]
N_AXES, N_BUTTONS = 10, 23

# (ticks, {axis index: push}). HEAD mode's Move axes are 0 forward/back,
# 1 left/right, 2 up/down: each alone, and together.
SCRIPT = (
    (20, {}),
    (60, {0: 0.6}),
    (60, {1: -0.8}),
    (40, {2: 1.0}),
    (10, {}),
    (80, {0: -1.0, 1: 0.5, 2: -0.3}),
    (200, {2: -1.0}),
    (30, {}),
    (120, {0: 1.0}),
)

# Forward until the arm can reach no further, and held there. Measured
# 2026-11-13: it slows from about tick 400 of the push and stops near 910.
# Slow in Lite (minutes): each tick there is a search that fails.
LONG_SCRIPT = (
    (20, {}),
    (1100, {0: 1.0}),
    (40, {0: -1.0}),
)
SCRIPTS = {'short': SCRIPT, 'long': LONG_SCRIPT}


class Catch:
    """Stands where the trajectory publisher was, and keeps what is published."""

    def __init__(self):
        self.sent = []

    def publish(self, message):
        self.sent.append(message)


def drive(workspace: Path, tool: str, script=SCRIPT):
    """Return what the node commanded each tick, and what it said about itself."""
    import rclpy
    from rclpy.parameter import Parameter
    from sensor_msgs.msg import JointState, Joy
    import yaml

    from arm_teleop.cartesian_teleop import CartesianTeleop
    import arm_teleop.cartesian_teleop as module
    import PyKDL

    enclosure = yaml.safe_load(
        (workspace / 'src/arm_description/config/enclosure.yaml').read_text()
    )['enclosure']['ros__parameters']
    values = dict(enclosure)
    values.update(
        robot_description=(workspace / 'lite/data/urdf' / f'{tool}.urdf').read_text(),
        tip_link='tcp', default_mode='HEAD', enforce_enclosure=True)
    rclpy.init()
    node = CartesianTeleop(parameter_overrides=[
        Parameter(name, value=value) for name, value in values.items()])
    catch = Catch()
    swapped = [name for name, thing in vars(node).items()
               if getattr(thing, 'topic_name', None) == TOPIC]
    assert len(swapped) == 1, swapped
    setattr(node, swapped[0], catch)

    q = list(HOME)
    commands, blocked = [], []
    for ticks, pushes in script:
        for _ in range(ticks):
            state = JointState(name=list(JOINTS), position=list(q))
            state.header.stamp = node.get_clock().now().to_msg()
            node._on_joint_states(state)
            joy = Joy(axes=[0.0] * N_AXES, buttons=[0] * N_BUTTONS)
            for axis, push in pushes.items():
                joy.axes[axis] = push
            node._on_joy(joy)
            before = len(catch.sent)
            node._tick()
            if len(catch.sent) > before:
                q = list(catch.sent[-1].points[-1].positions)
            commands.append(list(q))
            blocked.append(bool(getattr(node, 'blocked', False)))
    node.destroy_node()
    rclpy.shutdown()
    return {
        'commands': commands,
        'published': len(catch.sent),
        'blocked': blocked,
        'teleop': module.__file__,
        'rclpy': rclpy.__file__,
        'PyKDL': PyKDL.__file__,
    }


if __name__ == '__main__':
    workspace = Path(sys.argv[1])
    # The source tree's teleop, not an installed copy that may be older.
    sys.path.insert(0, str(workspace / 'src' / 'arm_teleop'))
    which = sys.argv[3] if len(sys.argv) > 3 else 'short'
    json.dump(drive(workspace, sys.argv[2], SCRIPTS[which]), sys.stdout)
