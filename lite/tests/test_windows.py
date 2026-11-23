"""
What would stop Lite starting on Windows, acted out here. Windows has not run it (s7, step 4).

Two things in the station's code failed on Windows as they were imported,
found by reading every module Lite loads (2026-11-22): station_app named
`signal.SIGHUP`, which Windows has not, and children.py called
`ctypes.CDLL(None)`, an error there. Both are mended in the station (D-069
allows it "where a path is Linux's alone"). Here, in a process of its own,
SIGHUP is taken away and `CDLL(None)` made to fail as Windows makes it,
and Lite and the station's GUI must still load.
"""

from pathlib import Path
import subprocess
import sys

LITE = Path(__file__).resolve().parents[1]

ACTED_OUT = f'''
import ctypes, signal, sys
del signal.SIGHUP
real = ctypes.CDLL
def cdll(name, *args, **kwargs):
    if name is None:
        raise TypeError("LoadLibrary() argument 1 must be str, not None")
    return real(name, *args, **kwargs)
ctypes.CDLL = cdll
sys.path.insert(0, {str(LITE)!r})
import run_lite
run_lite.set_path()
from station_lite import app, keyboard, laptop, stack
from arm_station import station_app
from arm_station.cameras import twin
from arm_station.ui import rviz_view
from arm_station.lander import launcher
print('LOADED', sorted(int(s) for s in station_app.QUIT_SIGNALS))
'''


def test_lite_and_the_station_gui_load_without_sighup_or_libc():
    env = {'PATH': '/usr/bin:/bin', 'QT_QPA_PLATFORM': 'offscreen'}
    done = subprocess.run([sys.executable, '-c', ACTED_OUT], capture_output=True, text=True,
                          timeout=120, env=env)
    assert done.returncode == 0, done.stderr[-2000:]
    assert 'LOADED' in done.stdout
    import signal
    assert done.stdout.split('LOADED')[1].strip() == str(sorted([int(signal.SIGINT),
                                                                 int(signal.SIGTERM)]))
