"""
Tests that hold Lite's stand-ins up against the real thing they stand in for.

They need the real library, so they run on the station host and are skipped
anywhere else. `lite/` goes on the path for `station_lite`. `lite/standins`
goes LAST, not first as in Lite: `import PyKDL` then still finds the real
one in dist-packages (first, it would find the stand-in and compare it with
itself), while the message packages, which only ROS has, come from the
stand-ins. Run from a shell with no ROS in it, as Lite itself runs:

    env -i HOME="$HOME" PATH=/usr/bin:/bin python3 -m pytest lite/tests_against_real
"""

from pathlib import Path
import sys

LITE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LITE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.append(str(LITE / 'standins'))
