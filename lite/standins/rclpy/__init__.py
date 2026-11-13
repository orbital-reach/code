"""
rclpy's name, for Station Lite: station_lite/ros/core.py. D-069.

This folder goes first on Lite's sys.path and never on the station's.
"""

from station_lite.ros.core import (create_node, init, ok, Parameter, shutdown,  # noqa: F401
                                   spin, spin_once, try_shutdown)
