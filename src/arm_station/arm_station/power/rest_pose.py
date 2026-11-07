"""Where SET REST POSE keeps the rest poses it sets (D-035).

    ~/.config/arm_station/rest_poses.yaml

A ROS parameter file, the same shape as arm_hardware's mycobot_teleop.yaml,
one park key per tool (park_positions, park_positions_flexible_gripper,
park_positions_adaptive_gripper, park_positions_lidar, park_positions_magnet).
cartesian_teleop writes it when SET REST POSE is
accepted, and reads it at start; arm_power reads it to judge "parked". A
pose here wins over the shipped one for that tool. SET HOME keeps its homes
here too, under home_positions* (D-044); only teleop reads those. Never under install/
(contracts invariant 1): a build would erase it.

scripts/arm_stack.sh names the same file for the real arm's stack, and
test_rest_pose.py holds the two together.
"""

import os
from pathlib import Path

FILE_NAME = 'rest_poses.yaml'


def rest_poses_file(config_home=None) -> Path:
    """Return where the poses are kept, as arm_stack.sh passes it to teleop."""
    base = config_home or os.environ.get('XDG_CONFIG_HOME') \
        or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / FILE_NAME
