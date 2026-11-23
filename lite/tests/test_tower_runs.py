"""
Step 2 of docs/station-lite.md s7: Block Tower Training can be finished in Lite.

tower_drive.py starts Lite whole, offscreen, from a shell with no ROS, opens
the mission and flies it as a child does in Lite, from the keyboard, in
assisted mode, through the six waypoints. Here: every step went as it should, the tower
stands red, green, blue on the pad, and the goal is met.

About two minutes, so it runs only when asked for:

    LITE_SLOW=1 env -i HOME="$HOME" PATH=/usr/bin:/bin QT_QPA_PLATFORM=offscreen \\
        python3 -m pytest lite/tests/test_tower_runs.py
"""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

DRIVE = Path(__file__).with_name('tower_drive.py')


@pytest.mark.skipif(not os.environ.get('LITE_SLOW'), reason='about 2 minutes: set LITE_SLOW=1')
def test_block_tower_training_can_be_finished_through_the_gui(tmp_path):
    lite_home = tmp_path / 'lite'
    lite_home.mkdir()
    env = {'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin', 'QT_QPA_PLATFORM': 'offscreen',
           'STATION_LITE_HOME': str(lite_home), 'SDL_AUDIODRIVER': 'dummy'}
    done = subprocess.run([sys.executable, str(DRIVE)], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=600, env=env, cwd=DRIVE.parent)
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith('TOWER_DRIVE ')]
    assert done.returncode == 0 and lines, done.stderr[-3000:]
    report = json.loads(lines[-1][len('TOWER_DRIVE '):])
    assert report.get('error') is None, report.get('error')
    steps = report['steps']
    assert [s['arrived'] for s in steps] == [True] * 6
    assert [s['held'] for s in steps] == ['red_block', None, 'green_block', None,
                                          'blue_block', None]
    assert steps[-1]['rests'] == {'red_block': 'pad', 'green_block': 'red_block',
                                  'blue_block': 'green_block'}
    assert report['goal_met'] is True
    assert not [ln for ln in done.stderr.splitlines() if ln.startswith(('[ERROR]', '[FATAL]'))]
