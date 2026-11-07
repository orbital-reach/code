"""
lidar_link end to end, with everything but ssh and the Jetson.

The driver's own session code reads a fake lidar through the link's pty and
the real relay. The relay runs here as a subprocess in ssh's place (docs/lidar.md s18), so
what crosses between them is what ssh would carry. Nothing starts a ROS node.
"""
import base64
import importlib
import os
import pathlib
import select
import shlex
import sys
import termios
import threading
import time

import pytest
from test_rplidar_c1 import FakeC1, SCAN, STOP

PKG = pathlib.Path(__file__).resolve().parents[1]
RELAY = PKG / 'arm_hardware' / 'lidar_relay.py'


def load(name):
    """Import an arm_hardware module from this tree, never the installed one."""
    sys.path.insert(0, str(PKG))
    module = importlib.import_module('arm_hardware.' + name)
    assert module.__file__.startswith(str(PKG) + '/'), module.__file__
    return module


@pytest.fixture
def link_mod():
    return load('lidar_link')


@pytest.fixture
def driver():
    return load('rplidar_c1')


@pytest.fixture
def fake():
    f = FakeC1()
    yield f
    f.close()


class Log:
    """Collects (level, text) lines, as lidar_remote's logger would."""

    def __init__(self):
        self.lines = []

    def __call__(self, level, text):
        self.lines.append((level, text))

    def count(self, words):
        return sum(words in text for _, text in self.lines)

    def wait_for(self, words, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.count(words):
                return
            time.sleep(0.02)
        raise AssertionError('never logged %r: %s' % (words, self.lines))


def local_relay(device):
    """Return the relay's command as ssh would run it on the Jetson, but here."""
    return [sys.executable, '-u', str(RELAY), '--device', device]


def wait_until(test, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.02)
    return False


def test_the_drivers_session_reads_revolutions_through_the_link(link_mod, driver, fake):
    log = Log()
    link = link_mod.JetsonLink(local_relay(fake.path), log)
    assert not link.ready.is_set()
    link.start()
    log.wait_for('LIDAR RELAY READY')
    assert link.ready.is_set()               # what lidar_remote starts the driver on
    revolutions, stopping = [], threading.Event()
    session = threading.Thread(target=driver.run_session, daemon=True, args=(
        link.path, stopping, revolutions.append, log, time.monotonic))
    session.start()
    assert wait_until(lambda: len(revolutions) >= 5), (revolutions, log.lines)
    stopping.set()
    session.join(timeout=5)
    assert not session.is_alive()
    for rev in revolutions[:5]:
        assert len(rev.samples) == 360
        assert [d for _, d, _ in rev.samples[:3]] == [1000.0, 1001.0, 1002.0]
    # The driver's own STOP, on its way out, crossed the link.
    assert wait_until(lambda: fake.commands[-1:] == [STOP]), fake.commands
    assert SCAN in fake.commands
    link.stop()
    assert link.proc is None


def test_stopping_the_link_stops_the_lidar_with_no_driver(link_mod, fake):
    log = Log()
    link = link_mod.JetsonLink(local_relay(fake.path), log)
    link.start()
    log.wait_for('LIDAR RELAY READY')
    fake.scanning = True                     # left scanning by someone
    proc = link.proc
    # In a session of its own, so a signal to this one's group cannot end
    # it before the driver's STOP has crossed.
    assert os.getsid(proc.pid) == proc.pid != os.getsid(0)
    link.stop()
    assert proc.returncode == 0
    assert wait_until(lambda: fake.commands[-1:] == [STOP]), fake.commands
    assert not link._keeper.is_alive() and not link._pump.is_alive()


def test_the_pty_never_echoes(link_mod):
    # A new pty echoes: shown here on a bare one, so the check below can tell.
    master, slave = os.openpty()
    os.write(master, b'\xa5\x20')
    assert select.select([master], [], [], 0.5)[0], 'a bare pty did not echo'
    os.close(master)
    os.close(slave)
    link = link_mod.JetsonLink(['true'], Log())
    os.write(link.master, b'\xa5\x20')       # as if from the lidar
    assert not select.select([link.master], [], [], 0.5)[0]
    attrs = termios.tcgetattr(link._slave)
    assert not attrs[3] & termios.ECHO and not attrs[1] & termios.OPOST
    link.stop()


def test_a_failure_is_logged_once_however_often_it_is_retried(link_mod):
    log = Log()
    said = 'ssh: connect to host 192.0.2.1 port 22: No route to host'
    argv = [sys.executable, '-c',
            'import sys; sys.stderr.write(%r + "\\n"); sys.exit(255)' % said]
    link = link_mod.JetsonLink(argv, log, retry_s=0.1)
    link.start()
    time.sleep(1.0)
    link.stop()
    assert log.count(said) == 1, log.lines


def test_a_relay_that_will_not_start_is_logged_once(link_mod, tmp_path):
    log = Log()
    link = link_mod.JetsonLink([str(tmp_path / 'no-ssh')], log, retry_s=0.1)
    link.start()
    time.sleep(0.6)
    link.stop()
    assert log.count('could not start the lidar relay') == 1, log.lines


def test_a_lost_lidar_is_said_and_the_relay_is_started_again(link_mod):
    log = Log()
    fake = FakeC1()
    link = link_mod.JetsonLink(local_relay(fake.path), log, retry_s=0.1)
    link.start()
    log.wait_for('LIDAR RELAY READY')
    fake.close()                             # unplugged
    log.wait_for('lost the lidar relay on the Jetson')
    log.wait_for('LIDAR RELAY ERROR the lidar went away')
    # Started again: its port is gone now, said once however many tries.
    time.sleep(0.6)
    link.stop()
    assert log.count('No such file or directory') == 1, log.lines


def test_bytes_from_the_driver_with_no_relay_are_dropped_not_held(link_mod, tmp_path):
    link = link_mod.JetsonLink([str(tmp_path / 'no-ssh')], Log(), retry_s=10)
    link.start()
    fd = os.open(link.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    for _ in range(200):                     # far more than a pty holds
        os.write(fd, b'\xa5\x25' * 256)
        time.sleep(0.001)
    os.close(fd)
    link.stop()


def test_the_ssh_command_carries_this_relay_and_writes_nothing(link_mod):
    argv = link_mod.relay_argv('er', '192.168.50.2')
    assert argv[:3] == ['ssh', '-o', 'BatchMode=yes']
    assert 'er@192.168.50.2' in argv
    remote = shlex.split(argv[-1])
    assert remote[:3] == ['/usr/bin/python3', '-u', '-c'], remote[:4]
    assert base64.b64decode(remote[4]) == RELAY.read_bytes()
    assert remote[5:] == ['--device', 'auto']
