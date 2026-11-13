"""
The station's own cartesian_teleop, running in Station Lite with no ROS.

lite/tests_against_real/test_teleop.py holds its commands against the same
node's under ROS. This is the half a school laptop can run: that it starts
on the stand-ins, and flies.
"""

from pathlib import Path
import sys

import numpy as np

WORKSPACE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(WORKSPACE / 'lite' / 'tests_against_real'))

import teleop_drive  # noqa: E402,I100


def test_teleop_starts_and_flies_on_the_stand_ins():
    from station_lite.ros import core
    core.reset()
    lines = []
    core.log_sink = lambda level, name, text: lines.append((level, text))
    try:
        out = teleop_drive.drive(WORKSPACE, 'adaptive_gripper')
    finally:
        core.log_sink = None
        core.reset()
    assert 'lite/standins' in out['rclpy'] and 'lite/standins' in out['PyKDL']
    assert out['teleop'].endswith('src/arm_teleop/arm_teleop/cartesian_teleop.py')
    assert 'rclpy' in sys.modules and '/opt/ros' not in sys.modules['rclpy'].__file__
    commands = np.array(out['commands'])
    assert out['published'] > 500
    assert (np.abs(commands - commands[0]).max(axis=0) > 0.01).all()
    assert any('Ready to jog' in text for _level, text in lines)
    assert not [text for level, text in lines if level in ('ERROR', 'FATAL')]
