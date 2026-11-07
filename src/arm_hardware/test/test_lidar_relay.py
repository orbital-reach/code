"""
lidar_relay, run as the real subprocess against a fake lidar on a pty.

It runs on the arm's Jetson (docs/lidar.md s18), so three of these guard
promises about that machine rather than behaviour, as test_flashlight_relay's
do: that it writes nothing (docs/mycobot-hardware.md section 1), that it
parses as Python 3.8, the Jetson's /usr/bin/python3, and that it imports the
stdlib alone: over ssh it is the whole program. The rest are mostly about
STOP: a C1 left scanning keeps spinning until its power goes.
"""
import ast
import fnmatch
import importlib
import os
import pathlib
import select
import signal
import subprocess
import sys
import time

import pytest
from test_rplidar_c1 import FakeC1, GET_HEALTH, SCAN, STOP

PKG = pathlib.Path(__file__).resolve().parents[1]
RELAY = PKG / 'arm_hardware' / 'lidar_relay.py'
# The two by-id names on the Jetson's hub, as listed there on 2026-11-06.
LIDAR_NAME = ('/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_'
              'Controller_a2621b78ed31f111ac6e8d5f30d20014-if00-port0')
ESP32_NAME = ('/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_'
              'Controller_0001-if00-port0')


@pytest.fixture
def mod():
    """Import the relay from this tree, not the installed copy."""
    sys.path.insert(0, str(PKG))
    relay = importlib.reload(importlib.import_module('arm_hardware.lidar_relay'))
    assert str(RELAY) == relay.__file__, relay.__file__
    return relay


@pytest.fixture
def fake():
    """Provide a healthy C1 that scans until told to stop."""
    f = FakeC1()
    yield f
    f.close()


def start(device, cwd=None, env=None):
    """Run the relay; return the process, its pipes binary and unbuffered."""
    return subprocess.Popen([sys.executable, '-u', str(RELAY), '--device', device],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, bufsize=0, cwd=cwd, env=env)


def read_line(stream, timeout=5.0):
    """Return one stderr line, or fail after `timeout` s."""
    ready, _, _ = select.select([stream], [], [], timeout)
    assert ready, 'no line from the relay in %.0f s' % timeout
    return stream.readline().decode().strip()


def read_bytes(stream, count, timeout=5.0):
    """Read at least `count` bytes from stdout, or fail after `timeout` s."""
    got = bytearray()
    end = time.monotonic() + timeout
    while len(got) < count and time.monotonic() < end:
        ready, _, _ = select.select([stream], [], [], 0.1)
        if ready:
            chunk = os.read(stream.fileno(), 65536)
            if not chunk:
                break
            got += chunk
    assert len(got) >= count, (len(got), count)
    return bytes(got)


def wait_for_stop(fake, timeout=5.0):
    """Wait until the fake's last request is STOP; return its requests."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fake.commands and fake.commands[-1] == STOP:
            return list(fake.commands)
        time.sleep(0.02)
    raise AssertionError('no STOP; requests were %s' % fake.commands)


def scanning(fake):
    """Start the relay, have the fake scan through it; return the relay."""
    proc = start(fake.path)
    assert read_line(proc.stderr) == 'LIDAR RELAY READY ' + fake.path
    proc.stdin.write(bytes([0xA5, SCAN]))
    read_bytes(proc.stdout, 7 + 1800)          # the descriptor and a revolution
    return proc


def test_it_says_ready_with_the_port_it_opened(fake):
    proc = start(fake.path)
    assert read_line(proc.stderr) == 'LIDAR RELAY READY ' + fake.path
    proc.stdin.close()
    assert proc.wait(timeout=5) == 0


def test_a_request_and_its_reply_pass_unchanged(fake):
    proc = start(fake.path)
    read_line(proc.stderr)
    proc.stdin.write(bytes([0xA5, GET_HEALTH]))
    reply = read_bytes(proc.stdout, 10)
    assert reply[:10] == bytes([0xA5, 0x5A, 3, 0, 0, 0, 0x06, 0, 0, 0])
    assert fake.commands == [GET_HEALTH]
    proc.stdin.close()
    proc.wait(timeout=5)


def test_a_scan_streams_through(fake):
    proc = scanning(fake)
    more = read_bytes(proc.stdout, 3 * 1800)
    assert len(more) >= 3 * 1800
    proc.stdin.close()
    proc.wait(timeout=5)


def test_closing_stdin_sends_stop_and_exits_0(fake):
    proc = scanning(fake)
    proc.stdin.close()                          # the station went away
    assert proc.wait(timeout=5) == 0
    assert wait_for_stop(fake)[-2:] == [SCAN, STOP]


@pytest.mark.parametrize('sig', [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_signal_sends_stop_and_exits_0(fake, sig):
    proc = scanning(fake)
    proc.send_signal(sig)
    assert proc.wait(timeout=5) == 0
    assert wait_for_stop(fake)[-2:] == [SCAN, STOP]
    proc.stdin.close()


def test_its_starter_going_sends_stop(fake):
    # sh starts the relay in the background with this test's pipe as its
    # stdin, then exits: the relay is left with stdin open and no starter,
    # as when sshd's session ends without closing it.
    sh = subprocess.Popen(
        ['sh', '-c', 'exec 3<&0; "$0" -u "$1" --device "$2" <&3 & sleep 1',
         sys.executable, str(RELAY), fake.path],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)
    end = time.monotonic() + 5
    while not fake.commands and time.monotonic() < end:
        sh.stdin.write(bytes([0xA5, SCAN]))     # the relay is up once it answers
        sh.stdin.flush()
        time.sleep(0.2)
    assert SCAN in fake.commands
    sh.wait(timeout=5)
    assert wait_for_stop(fake, timeout=5)[-1] == STOP
    sh.stdin.close()


def test_a_lidar_that_goes_away_is_an_error_and_exit_1():
    fake = FakeC1()
    proc = start(fake.path)
    read_line(proc.stderr)
    fake.close()                                # unplugged
    line = read_line(proc.stderr)
    assert line.startswith('LIDAR RELAY ERROR the lidar went away'), line
    assert proc.wait(timeout=5) == 1
    proc.stdin.close()


def test_a_missing_port_is_an_error_and_exit_1(tmp_path):
    proc = start(str(tmp_path / 'no-such-port'))
    line = read_line(proc.stderr)
    assert line.startswith('LIDAR RELAY ERROR'), line
    assert proc.wait(timeout=5) == 1
    proc.stdin.close()


def test_auto_takes_the_lidar_and_never_the_flashlights_esp32(mod):
    assert fnmatch.fnmatch(LIDAR_NAME, mod.BY_ID_PATTERN)
    assert not fnmatch.fnmatch(ESP32_NAME, mod.BY_ID_PATTERN)


def test_auto_takes_the_one_and_refuses_two_or_none(mod, tmp_path, monkeypatch):
    monkeypatch.setattr(mod, 'BY_ID_PATTERN', str(tmp_path / 'usb-Silicon_Labs_CP2102N_*'))
    with pytest.raises(RuntimeError, match='no lidar found'):
        mod.find_device('auto')
    one = tmp_path / 'usb-Silicon_Labs_CP2102N_a-if00-port0'
    one.touch()
    (tmp_path / 'usb-Silicon_Labs_CP2102_0001-if00-port0').touch()
    assert mod.find_device('auto') == str(one)
    (tmp_path / 'usb-Silicon_Labs_CP2102N_b-if00-port0').touch()
    with pytest.raises(RuntimeError, match='more than one CP2102N'):
        mod.find_device('auto')
    assert mod.find_device('/dev/ttyX') == '/dev/ttyX'


def test_nothing_is_written_where_it_runs(fake, tmp_path):
    env = {'PATH': '/usr/bin:/bin', 'HOME': str(tmp_path), 'TMPDIR': str(tmp_path)}
    proc = start(fake.path, cwd=str(tmp_path), env=env)
    read_line(proc.stderr)
    proc.stdin.write(bytes([0xA5, SCAN]))
    read_bytes(proc.stdout, 1800)
    proc.stdin.close()
    proc.wait(timeout=5)
    assert list(tmp_path.iterdir()) == []


def test_it_parses_as_python_3_8_and_imports_the_stdlib_alone():
    tree = ast.parse(RELAY.read_text(), feature_version=(3, 8))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split('.')[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add((node.module or '').split('.')[0])
    assert names == {'argparse', 'glob', 'os', 'select', 'signal', 'sys',
                     'termios', 'time'}, names
