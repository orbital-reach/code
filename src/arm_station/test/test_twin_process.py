"""The twin the station starts for its SIMULATION views, without starting it.

Every process and signal here is a fake: a real killpg on a fake PID could
hit a real process group. What a real twin does - starts in 4.5 s, and goes
within a second of one SIGINT to its group - is roadmap evidence, measured
on the OptiPlex.
"""

import signal

import pytest

from arm_station.cameras import twin as twin_mod
from arm_station.cameras.twin import (SimTwin, SimulationViews, twin_available,
                                      twin_command)


class FakeProcess:
    pids = iter(range(4000, 5000))

    def __init__(self):
        self.pid = next(self.pids)
        self.returncode = None

    def poll(self):
        return self.returncode


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class Rig:
    """A SimTwin whose processes, groups and clock are all pretend."""

    def __init__(self):
        self.spawned = []
        self.signals = []
        self.alive = set()
        self.clock = Clock()
        self.twin = SimTwin(spawn=self.spawn, clock=self.clock, pid=77,
                            send_signal=self.signal, group_alive=self.alive.__contains__)

    def spawn(self, command, env):
        process = FakeProcess()
        self.alive.add(process.pid)
        self.spawned.append((command, process))
        return process

    def signal(self, pid, sig, group=False):
        self.signals.append((pid, sig, 'group' if group else 'leader'))

    def die(self, process):
        process.returncode = 0
        self.alive.discard(process.pid)


@pytest.fixture
def rig():
    return Rig()


# --- starting --------------------------------------------------------------

def test_start_launches_the_twin_in_a_partition_of_its_own(rig):
    assert rig.twin.start()
    command, _ = rig.spawned[0]
    assert command == twin_command('arm_station_twin_77_1')
    assert rig.twin.running


def test_starting_twice_starts_one(rig):
    rig.twin.start()
    rig.twin.start()
    assert len(rig.spawned) == 1


def test_each_start_gets_a_fresh_partition(rig):
    """A quick flip back can start one while the last is still exiting."""
    rig.twin.start()
    rig.twin.stop()
    rig.clock.now += 60
    rig.twin.start()
    partitions = [c[-1] for c, _ in rig.spawned]
    assert partitions[0] != partitions[1]


def test_no_ros2_is_an_answer_not_a_crash(rig):
    def spawn(command, env):
        raise FileNotFoundError("No such file or directory: 'ros2'")
    twin = SimTwin(spawn=spawn, send_signal=rig.signal, group_alive=lambda p: False)
    assert twin.start() is False
    assert 'ros2' in twin.last_error
    assert not twin.running


def test_a_twin_that_just_died_is_not_restarted_in_a_loop(rig):
    rig.twin.start()
    rig.die(rig.spawned[0][1])
    assert rig.twin.start() is False
    rig.clock.now += twin_mod.RESTART_AFTER_S
    assert rig.twin.start() is True


# --- stopping --------------------------------------------------------------

def test_stop_asks_the_launch_alone_and_does_not_wait(rig):
    """The launch stops its children. SIGINT to the group as well gave each
    child two, and the follower and bridge died noisily."""
    rig.twin.start()
    process = rig.spawned[0][1]
    rig.twin.stop()
    assert rig.signals == [(process.pid, signal.SIGINT, 'leader')]
    assert not rig.twin.running
    assert rig.twin.stopping


def test_a_group_that_will_not_go_is_killed_after_the_wait(rig):
    rig.twin.start()
    process = rig.spawned[0][1]
    rig.twin.stop()
    rig.twin.reap()
    assert (process.pid, signal.SIGKILL, 'group') not in rig.signals
    rig.clock.now += twin_mod.STOP_WAIT_S
    rig.twin.reap()
    assert (process.pid, signal.SIGKILL, 'group') in rig.signals


def test_the_launch_gets_to_escalate_first(rig):
    """launch sends SIGTERM 5 s after SIGINT; SIGKILL must come later."""
    assert twin_mod.STOP_WAIT_S > 5.0


def test_children_left_by_a_dead_launch_get_the_sigint_directly(rig):
    rig.twin.start()
    process = rig.spawned[0][1]
    process.returncode = 0             # launch gone, group still alive
    rig.twin.stop()
    assert rig.signals == [(process.pid, signal.SIGINT, 'group')]


def test_a_group_is_watched_after_its_leader_exits(rig):
    """The launch process can go before gzserver does."""
    rig.twin.start()
    process = rig.spawned[0][1]
    rig.twin.stop()
    process.returncode = 0             # leader gone, group still alive
    rig.twin.reap()
    assert rig.twin.stopping
    rig.alive.discard(process.pid)
    rig.twin.reap()
    assert not rig.twin.stopping


def test_shutdown_kills_what_is_left(rig):
    rig.twin.start()
    process = rig.spawned[0][1]
    twin_mod_wait = twin_mod.STOP_WAIT_S
    try:
        twin_mod.STOP_WAIT_S = 0.0
        rig.twin.shutdown()
    finally:
        twin_mod.STOP_WAIT_S = twin_mod_wait
    assert (process.pid, signal.SIGINT, 'leader') in rig.signals
    assert (process.pid, signal.SIGKILL, 'group') in rig.signals
    assert not rig.twin.stopping


def test_stopping_nothing_is_fine(rig):
    rig.twin.stop()
    rig.twin.reap()
    rig.twin.shutdown()
    assert rig.signals == []


# --- where it can run ------------------------------------------------------

def test_the_twin_is_available_where_its_launch_file_is(tmp_path):
    assert twin_available(tmp_path) is False
    (tmp_path / 'launch').mkdir()
    (tmp_path / 'launch' / twin_mod.TWIN_LAUNCH).write_text('<launch/>')
    assert twin_available(tmp_path) is True


# --- what the switch does ----------------------------------------------------

@pytest.fixture
def views(rig):
    watched = []
    sim = {'running': False}
    views = SimulationViews(rig.twin, watch=watched.append,
                            sim_running=lambda: sim['running'])
    return views, watched, sim


def test_showing_starts_the_twin_and_subscribes(rig, views):
    views, watched, _ = views
    views.show(True)
    assert rig.twin.running
    assert watched == [True]


def test_a_running_simulator_is_used_instead_of_a_twin(rig, views):
    views, watched, sim = views
    sim['running'] = True
    views.show(True)
    assert rig.spawned == []
    assert watched == [True]


def test_hiding_stops_the_twin_and_unsubscribes(rig, views):
    views, watched, _ = views
    views.show(True)
    views.show(False)
    assert not rig.twin.running
    assert rig.signals and rig.signals[-1][1] == signal.SIGINT
    assert watched == [True, False]


def test_a_twin_that_dies_while_shown_comes_back(rig, views):
    views, _, _ = views
    views.show(True)
    rig.die(rig.spawned[0][1])
    rig.clock.now += twin_mod.RESTART_AFTER_S
    views.tick()
    assert len(rig.spawned) == 2 and rig.twin.running


def test_nothing_starts_while_hidden(rig, views):
    views, _, _ = views
    views.tick()
    assert rig.spawned == []
