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
    # Flown as Lite is, from the keyboard (keyboard.py): Q, up, held.
    env = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'QT_QPA_PLATFORM': 'offscreen',
           'STATION_LITE_HOME': str(lite_home), 'LITE_KEY': 'q', 'SDL_AUDIODRIVER': 'dummy'}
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


def test_the_keyboard_flew_the_arm(flown):
    report, _log, _files = flown
    assert report['pushed'] == ['key', 'q'] and report['held_keys'] == ['q']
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


def test_it_fits_a_laptop_and_shows_nothing_that_needs_the_trailer(flown):
    """Step 3 (docs/station-lite.md s7): one window, filled; no trailer-only control."""
    report, _log, _files = flown
    fit = report['laptop']
    assert fit['windows'] == 1 and fit['maximized']
    # Each trailer-only control is a widget the station really builds...
    assert fit['named'] == ['blockCode', 'cameraGroup', 'cameraRestart', 'shutdownButton']
    # ...and none of them, nor the flashlight, is showing as the run ends.
    assert fit['named_showing'] == [] and not fit['flashlight_showing']
    # The station's CONTROLS panel, open, wearing its keys (the user, 2026-11-28).
    assert fit['controls_showing']
    assert 'Startup switches' not in fit['modes'] and fit['modes']
    # No camera views: the ARM VIEW is the one view of the arm (the user,
    # 2026-11-28). PATH's tab stays, as narrow as itself; no Custom tab.
    assert fit['tiles'] == [] and not fit['cameras_panel_showing']
    from arm_station.ui.views import PATH_TAB_WIDTH
    assert fit['path_tab_showing'] and fit['cameras_side_width'] == PATH_TAB_WIDTH, fit
    # One list, no tab row, nothing in Options that makes or changes a mission.
    assert fit['mission_tabs'] == ['All missions'] and not fit['mission_tabs_showing']
    assert not any('new mission' in o or 'Change this mission' in o for o in fit['options'])
    caps = report['caps']
    assert caps['mode'] == 'HEAD' and not caps['collapsed'], caps
    # No walls drawn (the user, 2026-11-28; stack.py, NO_WALLS).
    assert report['arm_view']['enclosure_markers'] == 0
    assert {'W', 'S', 'A', 'D', 'Q', 'E', 'SPACE', 'R', 'V'} <= set(caps['shown']), caps


def test_the_controls_get_the_height_they_need_on_a_laptop(tmp_path):
    """At 1366 x 728 the station's split left the controls 8 px short: a scroll bar (2026-11-28)."""
    lite_home = tmp_path / 'lite'
    lite_home.mkdir()
    env = {'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin', 'QT_QPA_PLATFORM': 'offscreen',
           'STATION_LITE_HOME': str(lite_home), 'SDL_AUDIODRIVER': 'dummy',
           'LITE_KEY': 'q', 'LITE_SIZE': '1366x728'}
    done = subprocess.run([sys.executable, str(DRIVE), '1'], capture_output=True,
                          stdin=subprocess.DEVNULL, text=True, timeout=180, env=env)
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith('LITE_DRIVE ')]
    assert done.returncode == 0 and lines, done.stderr[-3000:]
    caps = json.loads(lines[-1][len('LITE_DRIVE '):])['caps']
    assert caps['scroll_bars'] == [False, False], caps
    assert caps['arm_view_height'] >= 200, caps


def test_the_twin_draws_no_camera_picture(flown):
    report, _log, _files = flown
    assert report['twin']['watched'] == [] and report['twin']['pictures'] == 0, report['twin']


def test_listen_reads_a_mission_page_spoken_ahead(tmp_path):
    """LISTEN on Block Tower Training's briefing: Lite's voice reads that page."""
    from station_lite import sound
    if not sound.VOICE_DIR.is_dir():
        pytest.skip('lite/data/voice is not made here (lite/tools/make_voice.py)')
    lite_home = tmp_path / 'lite'
    lite_home.mkdir()
    env = {'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin', 'QT_QPA_PLATFORM': 'offscreen',
           'STATION_LITE_HOME': str(lite_home), 'SDL_AUDIODRIVER': 'dummy',
           'LITE_MISSION': 'block_tower', 'LITE_KEY': 'q', 'LITE_LISTEN': '1'}
    done = subprocess.run([sys.executable, str(DRIVE), '3'], capture_output=True,
                          stdin=subprocess.DEVNULL, text=True, timeout=180, env=env)
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith('LITE_DRIVE ')]
    assert done.returncode == 0 and lines, done.stderr[-3000:]
    listen = json.loads(lines[-1][len('LITE_DRIVE '):])['listen']
    assert listen['buttons'] == 1 and listen['read'] == 1
    assert 'not spoken ahead' not in done.stderr
