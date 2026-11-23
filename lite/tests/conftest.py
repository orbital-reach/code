"""
Station Lite's own tests: the stand-ins first on the path, and no ROS anywhere.

Run from a shell with no ROS in it, as Lite itself runs, so that a test
which passes only because the real thing was importable cannot pass:

    env -i HOME="$HOME" PATH=/usr/bin:/bin QT_QPA_PLATFORM=offscreen python3 -m pytest lite/tests

`lite/standins` goes FIRST: its modules carry the names of what they stand in
for (`rclpy`, `PyKDL`), and on the station host a compiled PyKDL sits in
dist-packages too. The order is run_lite.py's.
"""

import os
from pathlib import Path
import sys

# Sound plays to SDL's dummy output in tests: nothing aloud on the station host.
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pytest  # noqa: E402 - after the audio driver is chosen

LITE = Path(__file__).resolve().parents[1]
WORKSPACE = LITE.parent

sys.path.insert(0, str(LITE))
import run_lite  # noqa: E402,I100

run_lite.set_path()


@pytest.fixture
def ros():
    """A fresh graph with rclpy up; the log lines, as (level, node, text)."""
    from station_lite.ros import core
    import rclpy
    core.reset()
    lines = []
    core.log_sink = lambda level, name, text: lines.append((level, name, text))
    rclpy.init()
    yield lines
    core.log_sink = None
    core.reset()
