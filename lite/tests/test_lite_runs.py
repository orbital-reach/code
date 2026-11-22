"""
Station Lite whole: the station's GUI flies the screen arm, with no ROS, and keeps to itself.

Step 1 of docs/station-lite.md s7 is done when this passes: lite_drive.py
starts Lite as run_lite.py does, in a process of its own, from a shell with
no ROS in it, and pushes the CONTROLS panel's stick. What is asked of the
machine, not of the code: that the process opened no socket of any kind and
started no other process while the arm flew, and that it wrote nothing in
the user's home folder but its own (both folders are empty to begin with).
Linux only, for /proc; the same questions are to be asked on Windows
(s5).
"""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

DRIVE = Path(__file__).with_name('lite_drive.py')
ARM = [f'joint{i}' for i in range(1, 7)]


@pytest.fixture(scope='module')
def flown(tmp_path_factory):
    if not Path('/proc/self/fd').is_dir():
        pytest.skip('asks /proc, which this machine has not')
    home = tmp_path_factory.mktemp('home')
    lite_home = home / 'lite'
    lite_home.mkdir()
    env = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'QT_QPA_PLATFORM': 'offscreen',
           'STATION_LITE_HOME': str(lite_home)}
    # stdin from nowhere: a shell's own stdin can be a socket (lite_drive's
    # sockets()), and it would be counted as Lite's.
    done = subprocess.run([sys.executable, str(DRIVE), '3'], capture_output=True,
                          stdin=subprocess.DEVNULL, text=True, timeout=180, env=env)
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith('LITE_DRIVE ')]
    assert done.returncode == 0 and lines, (done.returncode, done.stderr[-3000:])
    files = sorted(str(p.relative_to(home)) for p in home.rglob('*') if p.is_file())
    return json.loads(lines[-1][len('LITE_DRIVE '):]), done.stderr, files


def test_it_ran_on_the_stand_ins_with_no_ros_anywhere(flown):
    report, _log, _files = flown
    assert 'lite/standins' in report['rclpy'] and 'lite/standins' in report['PyKDL']
    assert report['ros_on_path'] == []
    assert report['exit'] == 0


def test_the_splash_lifted_and_teleop_said_its_mode(flown):
    report, _log, _files = flown
    events = [what for _t, what in report['events']]
    assert 'ready, mode HEAD' in events, events


def test_the_on_screen_stick_flew_the_arm(flown):
    report, _log, _files = flown
    assert report['heard_joy']
    moved = max(abs(report['after'][j] - report['before'][j]) for j in ARM)
    assert moved > 0.05, (report['before'], report['after'])


def test_it_opened_no_socket_and_started_no_process_while_the_arm_flew(flown):
    report, _log, _files = flown
    assert report['sockets'] == []
    assert report['children'] == []


def test_it_wrote_only_in_its_own_folder(flown):
    _report, _log, files = flown
    assert files, 'the missions are copied out on the first start'
    outside = [f for f in files if not f.startswith('lite' + os.sep)]
    assert not outside, outside


def test_nothing_went_wrong_in_the_log(flown):
    _report, log, _files = flown
    bad = [ln for ln in log.splitlines()
           if ln.startswith(('[ERROR]', '[FATAL]')) or 'Traceback' in ln]
    assert not bad, bad
