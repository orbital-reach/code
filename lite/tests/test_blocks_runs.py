"""
BLOCK CODE in Lite, whole: a program made in the window's right half runs the arm.

blocks_drive.py, in a process of its own from a shell with no ROS, as
test_lite_runs.py runs lite_drive.py. About 20 s.
"""

import json
import math
from pathlib import Path
import subprocess
import sys

import pytest

DRIVE = Path(__file__).resolve().parent / 'blocks_drive.py'
SQUARE_M = 0.05


@pytest.fixture(scope='module')
def ran(tmp_path_factory):
    home = tmp_path_factory.mktemp('home')
    lite_home = home / 'lite'
    lite_home.mkdir()
    env = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'QT_QPA_PLATFORM': 'offscreen',
           'STATION_LITE_HOME': str(lite_home), 'SDL_AUDIODRIVER': 'dummy'}
    done = subprocess.run([sys.executable, str(DRIVE)], capture_output=True,
                          stdin=subprocess.DEVNULL, text=True, timeout=240, env=env)
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith('BLOCKS_DRIVE ')]
    assert done.returncode == 0 and lines, (done.returncode, done.stderr[-3000:])
    return json.loads(lines[-1][len('BLOCKS_DRIVE '):]), done.stderr


def test_block_code_takes_the_missions_place_and_gives_it_back(ran):
    report, _log = ran
    assert report['open'] == {**report['open'], 'switch_on': True, 'pane': True,
                              'missions': False, 'controls_folded': True, 'ready': True}
    # CONTROLS starts open in Lite (key_caps.py): put back open.
    assert report['back'] == {'switch_on': False, 'pane': False, 'missions': True,
                              'controls_folded': False}


def test_the_program_moved_the_arm_as_its_blocks_said(ran):
    report, _log = ran
    assert report['result'] == {'said': 'The program finished.', 'ok': True}, report['said']
    (x0, y0, z0), (x1, y1, z1) = report['before'], report['after']
    # down 1, left 1 twice, up 1: two squares left, and back to its height.
    assert math.isclose(y1 - y0, 2 * SQUARE_M, abs_tol=0.01), (y0, y1)
    assert abs(z1 - z0) < 0.005 and abs(x1 - x0) < 0.005, report


def test_each_block_lit_up_as_it_ran_in_order(ran):
    report, _log = ran
    down, loop, left, grip, wait, up = report['idents']
    assert report['lit'] == [down, left, grip, wait, up]


def test_the_program_is_kept_in_lites_folder(ran):
    report, _log = ran
    assert report['saved'] == report['open']['program']


def test_nothing_went_wrong_in_the_log(ran):
    _report, log = ran
    bad = [ln for ln in log.splitlines()
           if ln.startswith(('[ERROR]', '[FATAL]')) or 'Traceback' in ln]
    assert not bad, bad

