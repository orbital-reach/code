"""Ctrl+C, `kill`, and the terminal closing must each end the station.

They did not. `rclpy.init()` installs SIGINT and SIGTERM handlers that only
shut ROS down, so the window stayed up with a dead bridge: Ctrl+C in the
launcher's terminal ended the supervisor and left the GUI on screen, and a
plain `kill` needed a -9 behind it. Measured on the station host 2026-09-28.

These run the real entry point in a subprocess - a signal is not something a
test can safely send to its own process - under the same offscreen platform as
the rest of the suite, with its data and config in a temp directory and ROS on
a domain of its own, so its /joy never reaches a running station.
"""

import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

import pytest

PKG_ROOT = Path(__file__).resolve().parents[1]

# A domain nothing else here should be on, and reachable from this machine
# only. The GUI publishes /joy at 20 Hz; on a live station's graph that would
# be a second input fighting the real panel.
ISOLATED_ROS = {'ROS_DOMAIN_ID': '97', 'ROS_AUTOMATIC_DISCOVERY_RANGE': 'LOCALHOST'}

# Environment this test must UNSET rather than set. A domain of its own is not
# isolation on its own: on the station host ~/.bashrc sources station_env.sh,
# which exports a Fast DDS profile whose interfaceWhiteList names the wired
# address (192.168.0.220). A whitelist that does not include loopback filters
# LOCALHOST discovery out entirely, so the station comes up fine and `ros2 node
# list` simply never sees it - and this file fails as
# "station_gui never appeared on the graph", 60 s at a time, pointing at the
# GUI rather than at the shell that ran pytest. Measured 2026-09-29: with the
# profile inherited, 2 failures in 62 s; with it dropped, 5 passed in 3.7 s.
BANNED_ROS = ('FASTRTPS_DEFAULT_PROFILES_FILE',)


def isolated_env(**extra):
    """os.environ, put on a private graph this machine can actually see."""
    env = dict(os.environ, **extra, **ISOLATED_ROS)
    for name in BANNED_ROS:
        env.pop(name, None)
    return env

HANDLERS_UP_S = 60    # generous: a Pi under load starts slowly
BRIDGE_UP_S = 60
QUIT_WITHIN_S = 10    # bridge.stop() alone may take 2 s to join its thread


def caught_signals(pid) -> set:
    """The signals `pid` has handlers for, read from /proc: no cooperation needed."""
    try:
        status = Path(f'/proc/{pid}/status').read_text(encoding='utf-8')
    except OSError:
        return set()
    mask = int(next(line.split()[1] for line in status.splitlines()
                    if line.startswith('SigCgt:')), 16)
    return {sig for sig in signal.Signals if mask >> (sig - 1) & 1}


def start_station(tmp_path, *args):
    """The station as a subprocess, with its output in tmp_path/station.log."""
    env = isolated_env(QT_QPA_PLATFORM='offscreen',
                       ARM_STATION_DATA=str(tmp_path / 'data'),
                       XDG_CONFIG_HOME=str(tmp_path / 'config'))
    with open(tmp_path / 'station.log', 'wb') as log:
        return subprocess.Popen(
            [sys.executable, '-m', 'arm_station.station_app', *args],
            cwd=PKG_ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)


def wait_for_handlers(station, tmp_path):
    """Block until the station has installed its signal handlers."""
    deadline = time.monotonic() + HANDLERS_UP_S
    while time.monotonic() < deadline:
        if station.poll() is not None:
            pytest.fail('the station exited on its own:\n'
                        + (tmp_path / 'station.log').read_text(errors='replace'))
        if {signal.SIGHUP, signal.SIGTERM} <= caught_signals(station.pid):
            return
        time.sleep(0.1)
    station.kill()
    station.wait()
    pytest.fail('the station never installed its signal handlers')


def quits_on(station, sig) -> int:
    """Send `sig` and return the exit code, failing if the station stays up."""
    station.send_signal(sig)
    try:
        return station.wait(QUIT_WITHIN_S)
    except subprocess.TimeoutExpired:
        station.kill()
        station.wait()
        pytest.fail(f'still running {QUIT_WITHIN_S} s after {sig.name}')


def wait_for_node(station, name):
    """Block until `name` is on the isolated graph, i.e. the bridge is up."""
    env = isolated_env()
    deadline = time.monotonic() + BRIDGE_UP_S
    while time.monotonic() < deadline:
        done = subprocess.run(['ros2', 'node', 'list', '--no-daemon'],
                              env=env, capture_output=True, text=True, timeout=60)
        if f'/{name}' in done.stdout.split():
            return
        time.sleep(0.5)
    station.kill()
    station.wait()
    pytest.fail(f'{name} never appeared on the graph')


@pytest.mark.parametrize('sig', [signal.SIGINT, signal.SIGTERM, signal.SIGHUP],
                         ids=lambda sig: sig.name)
def test_each_session_ending_signal_quits_the_station(tmp_path, sig):
    station = start_station(tmp_path, '--no-ros')
    wait_for_handlers(station, tmp_path)
    assert quits_on(station, sig) == 0


@pytest.mark.parametrize('sig', [signal.SIGINT, signal.SIGTERM],
                         ids=lambda sig: sig.name)
def test_the_signals_still_quit_it_with_the_bridge_up(tmp_path, sig):
    """THE regression test, and the bug as it was found.

    These are the two signals rclpy.init() takes for itself by default, and
    before the app had handlers of its own, they shut ROS down and left the
    window up. It waits for the node, not for the handlers, so it asks the
    question the operator asked - does it close? - and not how.
    """
    pytest.importorskip('rclpy')
    if shutil.which('ros2') is None:
        pytest.skip('needs the ros2 CLI to see when the bridge is up')
    station = start_station(tmp_path)
    wait_for_node(station, 'station_gui')
    assert quits_on(station, sig) == 0
