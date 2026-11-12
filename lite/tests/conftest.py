"""
Station Lite's own tests: the stand-ins first on the path, and no ROS anywhere.

Run from a shell with no ROS in it, as Lite itself runs, so that a test
which passes only because the real thing was importable cannot pass:

    env -i HOME="$HOME" PATH=/usr/bin:/bin QT_QPA_PLATFORM=offscreen python3 -m pytest lite/tests

`lite/standins` goes FIRST: its modules carry the names of what they stand in
for (`rclpy`, `PyKDL`), and on the station host a compiled PyKDL sits in
dist-packages too.
"""

from pathlib import Path
import sys

LITE = Path(__file__).resolve().parents[1]
WORKSPACE = LITE.parent

for folder in (WORKSPACE / 'src' / 'arm_station', WORKSPACE / 'src' / 'arm_teleop',
               LITE, LITE / 'standins'):
    sys.path.insert(0, str(folder))
