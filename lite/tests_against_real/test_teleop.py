"""
The station's cartesian_teleop on ROS and on Station Lite: the same commands.

teleop_drive.py puts the node through one fixed script of stick pushes in
each world. Here the two lists of joint commands are compared tick by tick.
The node, its file and its settings are the same; what differs is everything
under it: rclpy, the message classes, the URDF reader and PyKDL.

Each world runs in its own process, since both name their modules alike.
Needs ROS and a built workspace, so it is skipped anywhere else.

The push to the end of the arm's reach takes Lite minutes (docs/
station-lite.md s6), so it runs only when asked for:

    LITE_SLOW=1 env ... python3 -m pytest lite/tests_against_real/test_teleop.py
"""

import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest
import teleop_drive

WORKSPACE = Path(__file__).resolve().parents[2]
SCRIPT = Path(teleop_drive.__file__)
ROS_SETUP = Path('/opt/ros/jazzy/setup.bash')
OURS_SETUP = WORKSPACE / 'install' / 'setup.bash'
QUIET = {'HOME': os.environ.get('HOME', '/tmp'), 'PATH': '/usr/bin:/bin',
         # A private graph, in case the station is up: this makes a real node.
         'ROS_DOMAIN_ID': '97', 'ROS_AUTOMATIC_DISCOVERY_RANGE': 'LOCALHOST'}
TOOLS = ('adaptive_gripper', 'flexible_gripper', 'none')


def run(command, tool, which='short'):
    done = subprocess.run(['bash', '-c', f'{command} {SCRIPT} {WORKSPACE} {tool} {which}'],
                          capture_output=True, text=True, timeout=1200, env=QUIET)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout)


def in_both_worlds(tool, which='short'):
    if not (ROS_SETUP.is_file() and OURS_SETUP.is_file()):
        pytest.skip('no ROS here to compare with')
    real = run(f'source {ROS_SETUP} && source {OURS_SETUP} && python3', tool, which)
    lite = WORKSPACE / 'lite'
    paths = os.pathsep.join(str(p) for p in (lite / 'standins', lite))
    ours = run(f'PYTHONPATH={paths} {sys.executable}', tool, which)
    return real, ours


@pytest.fixture(scope='module', params=TOOLS)
def both(request):
    return in_both_worlds(request.param)


def test_each_ran_in_its_own_world_on_the_same_teleop(both):
    real, ours = both
    assert real['teleop'] == ours['teleop'] == str(
        WORKSPACE / 'src/arm_teleop/arm_teleop/cartesian_teleop.py')
    assert '/opt/ros/' in real['rclpy'] and real['PyKDL'].endswith('.so')
    assert 'lite/standins' in ours['rclpy'] and 'lite/standins' in ours['PyKDL']


def test_the_script_really_moves_the_arm(both):
    real, _ours = both
    commands = np.array(real['commands'])
    assert len(commands) == sum(ticks for ticks, _pushes in teleop_drive.SCRIPT)
    assert real['published'] > 500
    assert np.abs(commands[-1] - commands[0]).max() > 0.3
    # Every joint is asked to move by it, so none goes uncompared.
    assert (np.abs(commands - commands[0]).max(axis=0) > 0.01).all()


def test_the_commands_are_the_same_tick_for_tick(both):
    real, ours = both
    assert ours['published'] == real['published']
    assert ours['blocked'] == real['blocked']
    theirs, mine = np.array(real['commands']), np.array(ours['commands'])
    assert mine.shape == theirs.shape
    worst = float(np.abs(mine - theirs).max())
    # Joint angles, in radians, after 620 ticks each built on the last.
    # Measured 2026-11-13: 1e-12 at worst.
    assert worst < 1e-6, worst


@pytest.mark.skipif(not os.environ.get('LITE_SLOW'), reason='minutes in Lite: set LITE_SLOW=1')
def test_at_the_end_of_its_reach_the_arm_stops_in_the_same_place():
    real, ours = in_both_worlds('adaptive_gripper', 'long')
    theirs, mine = np.array(real['commands']), np.array(ours['commands'])
    step = np.abs(np.diff(theirs, axis=0)).max(axis=1)
    pushing = slice(20, 1120 - 1)
    # The precondition: held forward, the real arm does stop, for a good while.
    assert int((step[pushing] < 1e-9).sum()) > 100
    assert mine.shape == theirs.shape
    # Looser: a search that fails stops where its last step left it.
    assert float(np.abs(mine - theirs).max()) < 1e-3
