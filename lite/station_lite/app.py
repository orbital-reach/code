"""
Station Lite: the station's own GUI, flying the screen arm, in one process. D-069.

    python3 lite/run_lite.py            # what a school laptop will run

What it does, in order:

1. Points the station's files into Lite's own folder (home.py), before any of
   the station's code is loaded.
2. Starts rclpy, Lite's own (lite/standins, first on the path: run_lite.py
   puts it there), so nothing that follows can reach a ROS graph.
3. Starts the robot side on a thread of its own (stack.py): the screen arm,
   the station's cartesian_teleop and gripper_teleop, and the supervisor.
4. Runs the station's own `station_app.main()`, whose bridge finds rclpy
   already up and joins it.

When the window closes, the robot side is stopped and rclpy shut down.
"""

import os
import sys

from station_lite import home as lite_home
from station_lite import stack as lite_stack


def check_path() -> None:
    """Refuse to start unless rclpy and PyKDL are Lite's own: never a real ROS."""
    import PyKDL
    import rclpy
    for module in (rclpy, PyKDL):
        where = os.path.normpath(module.__file__)
        if os.path.join('lite', 'standins') not in where:
            raise RuntimeError(f'{module.__name__} is not Station Lite\'s own: {where}')


def choose_tool(config_home) -> str:
    """The tool the station's own file says, or Lite's default where it says none Lite flies."""
    from arm_station.power.tool import read_tool
    tool = read_tool(config_home)
    if tool is None or tool not in lite_stack.TOOL_ARGS:
        return lite_stack.DEFAULT_TOOL
    return tool


def main(argv=None) -> int:
    home = lite_home.lite_home()
    os.environ.update(lite_home.station_environment(home))
    check_path()

    import rclpy
    from arm_station import station_app

    config_home = os.environ['XDG_CONFIG_HOME']
    rclpy.init()
    stack = lite_stack.Stack(choose_tool(config_home), config_home)
    stack.start()
    try:
        return station_app.main(list(sys.argv[1:] if argv is None else argv))
    finally:
        stack.stop()
        rclpy.try_shutdown()
