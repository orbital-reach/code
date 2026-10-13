"""PLAY LUNAR LANDER from the station's side (D-034): one window, gone with us.

Fakes for the rules; one real start at the end, offscreen, which is the
evidence that `python3 -P -m arm_station.lander` runs, survives being asked
to come forward, and closes cleanly when told to.
"""

import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

import arm_station
from arm_station.lander import launcher as ll


class FakeProcess:
    def __init__(self):
        self.signals = []
        self.returncode = None

    def poll(self):
        return self.returncode

    def send_signal(self, sig):
        self.signals.append(sig)

    def terminate(self):
        self.signals.append(signal.SIGTERM)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def started():
    return []


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def launcher(started, clock):
    def spawn(command, env):
        started.append((command, env))
        return FakeProcess()
    return ll.LanderLauncher(spawn=spawn, clock=clock)


def test_the_first_press_starts_the_game(launcher, started):
    assert launcher.open() == ll.STARTED
    assert launcher.running and len(started) == 1


def test_a_press_while_it_starts_is_the_same_press_twice(launcher, started):
    launcher.open()
    assert launcher.open() == ll.STARTING
    assert len(started) == 1
    assert launcher._process.signals == [], 'SIGUSR1 this early could end it'


def test_a_later_press_brings_the_open_game_forward_instead_of_another(launcher, started, clock):
    launcher.open()
    clock.now += ll.RAISE_AFTER_S + 0.1
    assert launcher.open() == ll.RAISED
    assert len(started) == 1
    assert launcher._process.signals == [signal.SIGUSR1]


def test_closing_ends_the_game(launcher):
    launcher.open()
    process = launcher._process
    launcher.close()
    assert process.signals == [signal.SIGTERM]
    assert not launcher.running
    launcher.close()                # closing twice, or with no game, is harmless


def test_a_game_closed_by_its_own_window_is_started_afresh(launcher, started):
    launcher.open()
    launcher._process.returncode = 0
    assert not launcher.running
    assert launcher.open() == ll.STARTED
    assert len(started) == 2


def test_a_game_that_will_not_start_says_so_and_is_not_running(clock):
    def spawn(command, env):
        raise FileNotFoundError('no python')
    launcher = ll.LanderLauncher(spawn=spawn, clock=clock)
    assert launcher.open() == ll.FAILED
    assert not launcher.running


def test_the_child_runs_this_very_package(launcher, started):
    launcher.open()
    command, env = started[0]
    assert command == [sys.executable, '-P', '-m', 'arm_station.lander']
    first = env['PYTHONPATH'].split(os.pathsep)[0]
    assert Path(first) / 'arm_station' == Path(arm_station.__file__).resolve().parent


def test_an_existing_pythonpath_is_kept_behind_it():
    env = ll.lander_env({'PYTHONPATH': '/opt/ros/jazzy/lib/python3.12/site-packages'})
    assert env['PYTHONPATH'].split(os.pathsep) == [
        ll.package_parent(), '/opt/ros/jazzy/lib/python3.12/site-packages']


def test_the_real_game_starts_comes_forward_and_closes_cleanly(tmp_path, monkeypatch):
    monkeypatch.setattr(ll, 'LOG_PATH', tmp_path / 'lander.log')
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    monkeypatch.setenv('ARM_STATION_DATA', str(tmp_path / 'data'))
    launcher = ll.LanderLauncher()
    assert launcher.open() == ll.STARTED
    process = launcher._process
    try:
        time.sleep(ll.RAISE_AFTER_S + 1.0)
        assert process.poll() is None, (tmp_path / 'lander.log').read_text()
        launcher._started_at -= ll.RAISE_AFTER_S     # past the grace, if the sleep was not
        assert launcher.open() == ll.RAISED
        time.sleep(1.0)
        assert process.poll() is None, 'SIGUSR1 must bring it forward, not end it'
        launcher.close()
        assert process.wait(timeout=10) == 0, (tmp_path / 'lander.log').read_text()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
    assert not (tmp_path / 'data' / 'lander' / 'scores.json').exists(), \
        'no game was played, so nothing should have been saved'


def test_the_real_game_runs_from_the_folder_the_station_is_in(tmp_path, monkeypatch):
    # -P keeps the working directory off sys.path: started from inside some
    # other checkout's src/, the child still imports this one.
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'arm_station').mkdir()
    (tmp_path / 'arm_station' / '__init__.py').write_text('raise SystemExit(7)\n')
    python, flag = ll.lander_command()[:2]
    assert flag == '-P'
    result = subprocess.run(
        [python, flag, '-c', 'import arm_station; print(arm_station.__file__)'],
        env=ll.lander_env(), capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    imported = Path(result.stdout.strip()).resolve().parent
    assert imported == Path(arm_station.__file__).resolve().parent
