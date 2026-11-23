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


def stand_in_for_gazebo_and_rviz(station_app, stack) -> None:
    """Hand the station's GUI Lite's drawn ARM VIEW and twin, in RViz's and Gazebo's places.

    The station's code is unchanged: these are the names it looks up as it
    builds the window (ui/views.py builds `EmbeddedRvizView()`, station_app
    `SimTwin()` and asks `twin_available()`), each given Lite's own.
    """
    from arm_station.ui import views
    from station_lite import arm_view
    from station_lite import twin as lite_twin
    views.EmbeddedRvizView = lambda: arm_view.DrawnArmView(stack.view_source)
    station_app.SimTwin = lambda: lite_twin.LiteTwin(stack.sim_cameras)
    station_app.twin_available = lite_twin.available


def fit_for_a_laptop(station_app, stack, config_home) -> None:
    """One window, the cameras Lite draws, and no control that needs the trailer (laptop.py).

    The camera list the GUI is built from is cut to the twin's views, and
    the window is fitted as it is shown: the shell's class is wrapped where
    station_app looks it up, as a subclass of whatever is there now.
    """
    from station_lite import laptop
    laptop.write_station_config(config_home)
    cameras = station_app.open_cameras
    station_app.open_cameras = lambda: laptop.lite_cameras(cameras(), stack.sim_cameras.cameras)
    base = station_app.ShellController

    class LiteShell(base):
        def show_all(self, *args, **kwargs):
            super().show_all(*args, **kwargs)
            self.lite_hidden = laptop.fit(self)
    station_app.ShellController = LiteShell


def main(argv=None) -> int:
    home = lite_home.lite_home()
    os.environ.update(lite_home.station_environment(home))
    check_path()

    import rclpy
    from arm_station import station_app

    config_home = os.environ['XDG_CONFIG_HOME']
    rclpy.init()
    stack = lite_stack.Stack(choose_tool(config_home), config_home)
    stand_in_for_gazebo_and_rviz(station_app, stack)
    fit_for_a_laptop(station_app, stack, config_home)
    stack.start()
    try:
        return station_app.main(list(sys.argv[1:] if argv is None else argv))
    finally:
        stack.stop()
        rclpy.try_shutdown()
