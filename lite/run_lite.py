#!/usr/bin/env python3
"""
Start Station Lite: the station's GUI, flying the screen arm, with no ROS. D-069.

    python3 lite/run_lite.py

From a shell with no ROS in it, on this machine as on a school laptop. The
path is set here, before anything is imported: `lite/standins` FIRST, since
its modules are named `rclpy` and `PyKDL` on purpose and this machine has a
compiled PyKDL in dist-packages too; then Lite's own code; then the
station's packages, from `src/`, unchanged. docs/station-lite.md s8.
"""

import os
from pathlib import Path
import sys

LITE = Path(__file__).resolve().parent
SOURCE = LITE.parent / 'src'
STATION_CODE = ('arm_station', 'arm_teleop', 'arm_vision')


def set_path() -> None:
    first = [LITE / 'standins', LITE] + [SOURCE / package for package in STATION_CODE]
    # sim_scenes.py, the twin's scene rules and kinematics, which is no
    # package's module: arm_gazebo installs it as a script.
    first.append(SOURCE / 'arm_gazebo' / 'scripts')
    sys.path[:0] = [str(folder) for folder in first]


def utf8_mode() -> None:
    """On Windows, start again in Python's UTF-8 mode, unless packaged with it.

    Windows reads a text file opened without an encoding in its own code
    page, and the station opens its missions and settings so; they hold
    UTF-8 (the arrows on PATH's buttons, a mission's names). A packaged Lite
    sets the mode in the package (docs/station-lite.md s8); run from source,
    this restarts Python with it. Not run on Windows yet.
    """
    if os.name == 'nt' and not sys.flags.utf8_mode and not getattr(sys, 'frozen', False):
        os.execv(sys.executable, [sys.executable, '-X', 'utf8'] + sys.argv)


if __name__ == '__main__':
    utf8_mode()
    set_path()
    from station_lite import app
    sys.exit(app.main())
