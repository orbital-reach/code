"""
Lite's screen arm against the station's own: the real ros2_control mock arm, run beside it.

mock_arm_drive.py starts, in `real`, the four programs arm_bringup's
control.launch.xml starts for the screen arm, on a private ROS domain, and
puts them through one set of trajectories; in `lite`, station_lite's
ScreenArm. Here what each said on /joint_states is held together.

**It starts a private ros2_control stack on this machine**, which the
operator's station reaps by name, and which can stop the station starting
(CLAUDE.md, "A private test stack on the station host"). So it runs only
when asked, and only with no station running, and the asking is the
USER's each time (approved for the first runs, 2026-11-22):

    LITE_REAL_MOCK=1 env -i HOME="$HOME" PATH=/usr/bin:/bin \\
        python3 -m pytest lite/tests_against_real/test_mock_arm.py

What the first run found, and screen_arm.py then changed to match: the
names sorted, and the trajectory started where the joints were commanded
as it arrived and sampled one period ahead. The tolerances: the real
arm's own spread between two runs was small (half of a 0.5 s step at 254.2
and 253.7 ms, 0.501 and 0.503 of the way at 0.25 s), Lite's wider (its
timers are Python's: 255.3 and 258.4 ms, behind the stream 5.25 and 4.58
mrad, two runs). So the half-way time, read off 10 ms samples, is not
compared; the step's DELAY is, fitted by least squares to its straight part
(real -0.73 and -1.32 ms; Lite 0.52, 0.30 and 0.32; Lite sampling at the
update instead of one period ahead, 10.33 and 10.32), within 5 ms. And the
stream within 1.5 mrad (that same break: 7.7 against 5.34), the share at
0.25 s within 0.02.
"""

import json
import math
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

WORKSPACE = Path(__file__).resolve().parents[2]
DRIVE = Path(__file__).with_name('mock_arm_drive.py')
ROS_SETUP = Path('/opt/ros/jazzy/setup.bash')
OURS_SETUP = WORKSPACE / 'install' / 'setup.bash'
ARM = [f'joint{i}' for i in range(1, 7)]
STEP = [0.2, -0.1, 0.15, 0.1, -0.2, 0.3]
STATION = 'cartesian_teleop,arm_power,mycobot_bridge,rviz2,ros2,station,' \
          'ros2_control_node,robot_state_publisher'


def run(world):
    env = {'HOME': os.environ.get('HOME', '/tmp'), 'PATH': '/usr/bin:/bin',
           'ROS_DOMAIN_ID': '98', 'ROS_AUTOMATIC_DISCOVERY_RANGE': 'LOCALHOST'}
    if world == 'real':
        command = ['bash', '-c', f'source {ROS_SETUP} && source {OURS_SETUP} && '
                                 f'python3 {DRIVE} {WORKSPACE} real']
    else:
        env['PYTHONPATH'] = os.pathsep.join(str(WORKSPACE / 'lite' / p) for p in ('standins', ''))
        command = [sys.executable, str(DRIVE), str(WORKSPACE), 'lite']
    done = subprocess.run(command, capture_output=True, text=True, timeout=300, env=env,
                          stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout)


@pytest.fixture(scope='module')
def both():
    if not os.environ.get('LITE_REAL_MOCK'):
        pytest.skip('starts a private ros2_control stack: the user is asked first, '
                    'then LITE_REAL_MOCK=1')
    if not (ROS_SETUP.is_file() and OURS_SETUP.is_file()):
        pytest.skip('no ROS here to compare with')
    running = subprocess.run(['ps', '-C', STATION, '-o', 'pid='], capture_output=True,
                             text=True).stdout.split()
    if running:
        pytest.skip(f'the station or a stack is running ({len(running)} processes)')
    real = run('real')
    assert real['stopped_all'] and real['spawners'] == [0, 0, 0]
    return real, run('lite')


def step_delay(r):
    """How late the step is, s: least squares of share = (t - delay) / 0.5 over 0.05-0.45 s."""
    t0 = r['events']['step']
    q0 = np.array([r['first_position'][r['names'].index(j)] for j in ARM])
    out = [t - t0 - 0.5 * float(((np.array([h[j] for j in ARM]) - q0) / STEP).mean())
           for t, _s, h in r['heard'] if 0.05 <= t - t0 <= 0.45]
    return float(np.mean(out))


def step_share(r, at):
    t0 = r['events']['step']
    q0 = np.array([r['first_position'][r['names'].index(j)] for j in ARM])
    curve = [(t - t0, float(((np.array([h[j] for j in ARM]) - q0) / STEP).mean()))
             for t, _s, h in r['heard'] if -0.05 <= t - t0 <= 0.9]
    times, shares = zip(*curve)
    return float(np.interp(at, times, shares)), next(t for t, s in curve if s >= 0.5)


def stream_lag(r):
    sent = r['stream_sent']
    lags = [max(v for ts, v in sent if ts <= t) - h['joint1']
            for t, _s, h in r['heard'] if sent[20][0] <= t <= sent[-1][0]]
    return float(np.median(lags)), float(np.percentile(lags, 90))


def test_lites_side_ran_this_workspaces_screen_arm(both):
    _real, lite = both
    assert lite['screen_arm'] == str(WORKSPACE / 'lite' / 'station_lite' / 'screen_arm.py')


def test_joint_states_name_the_same_joints_in_the_same_order(both):
    real, lite = both
    assert lite['names'] == real['names']


def test_the_arm_starts_where_the_real_one_does(both):
    real, lite = both
    assert lite['first_position'] == pytest.approx(real['first_position'], abs=1e-12)


def test_velocity_and_effort_say_what_the_real_ones_say(both):
    real, lite = both
    for field in ('first_velocity', 'first_effort'):
        theirs = ['nan' if math.isnan(v) else v for v in real[field]]
        ours = ['nan' if math.isnan(v) else v for v in lite[field]]
        assert ours == theirs, field


def test_both_say_the_joints_100_times_a_second(both):
    for r in both:
        stamps = np.array([s for _t, s, _h in r['heard']])
        assert abs(float(np.median(np.diff(stamps))) - 0.010) < 0.0005


def test_a_step_follows_the_same_straight_line_at_the_same_time(both):
    real, lite = both
    theirs, _ = step_share(real, 0.25)
    ours, _ = step_share(lite, 0.25)
    assert abs(ours - theirs) < 0.02, (ours, theirs)
    assert abs(step_delay(lite) - step_delay(real)) < 0.005, (step_delay(lite), step_delay(real))


def test_a_teleop_stream_is_followed_as_closely(both):
    real, lite = both
    (theirs, their_p90), (ours, our_p90) = stream_lag(real), stream_lag(lite)
    assert abs(ours - theirs) < 0.0015 and abs(our_p90 - their_p90) < 0.0015, \
        ((ours, our_p90), (theirs, their_p90))


def test_the_gripper_and_its_mimic_joints_end_alike(both):
    real, lite = both
    ends = []
    for r in both:
        after = [h for t, _s, h in r['heard'] if t - r['events']['gripper'] > 0.6][0]
        ends.append({k: v for k, v in after.items() if k.startswith('gripper')})
    assert ends[1] == pytest.approx(ends[0], abs=1e-9)


def test_a_trajectory_for_the_wrong_joints_moves_neither(both):
    real, lite = both
    assert real['refused_moved'] == 0.0 and lite['refused_moved'] == 0.0
