"""What is on the arm's flange, as the station last chose it (D-031).

One word in ~/.config/arm_station/tool, written here when the operator picks
a tool and read by scripts/station_env.sh before ros.env, so the choice
survives a restart and every launcher and node agrees on it. Never under
install/ (contracts invariant 1): a build would erase it.

    flexible_gripper   the flexible gripper; description end_effector
                       flexible_gripper
    adaptive_gripper   the adaptive gripper (D-063); end_effector
                       adaptive_gripper
    lidar              the RPLIDAR C1; end_effector none plus lidar_mount
    magnet             the electromagnet (D-037); end_effector none plus
                       magnet_mount
    none               a bare flange

The station's own GUI names for them are its business; these words are the
contract with station_env.sh and arm_stack.sh's tool_args, and
test_tool.py holds the three lists together.
"""

import os
from pathlib import Path

TOOLS = ('flexible_gripper', 'adaptive_gripper', 'lidar', 'magnet', 'none')


def tool_file(config_home=None) -> Path:
    """Return where the choice is kept, as station_env.sh looks for it."""
    base = config_home or os.environ.get('XDG_CONFIG_HOME') \
        or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / 'tool'


def read_tool(config_home=None):
    """Return the saved tool, or None if there is none or it is not one we know."""
    try:
        text = tool_file(config_home).read_text(encoding='utf-8')
    except OSError:
        return None
    word = text.strip().split('\n')[0].strip() if text.strip() else ''
    return word if word in TOOLS else None


def save_tool(tool, config_home=None) -> Path:
    """Save the choice, all at once: a reader never sees half a word."""
    if tool not in TOOLS:
        raise ValueError(f'{tool!r} is not a tool the station knows: {TOOLS}')
    path = tool_file(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(tool + '\n', encoding='utf-8')
    os.replace(tmp, path)
    return path
