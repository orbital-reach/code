"""
contact_watch: the relay's servo-bus stream, read on a thread (D-036).

It queues what the detector decides, for mycobot_bridge to publish
(test_mycobot_bridge_contact.py). Tested against a real local socket. No
rclpy here: importing it starts native threads, and a later test that forks
then warns, which is how a suite comes to hang.
"""
import importlib
import pathlib
import socket
import sys
import threading
import time

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1]
DETECTOR_TESTS = pathlib.Path(__file__).resolve().parent / \
    'test_contact_detector.py'


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope='module')
def packets():
    """Use the detector tests' packet builders."""
    return _load('contact_detector_tests', DETECTOR_TESTS)


@pytest.fixture(scope='module')
def cw():
    """Import arm_hardware.contact_watch from the source tree."""
    sys.path.insert(0, str(PKG))
    m = importlib.import_module('arm_hardware.contact_watch')
    assert str(PKG) in m.__file__
    return m


class OneShotServer:
    """Accept one connection, send the given bytes, then close or hold."""

    def __init__(self, data, hold_s=0.0):
        """Listen on an ephemeral localhost port and start serving."""
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.data = data
        self.hold_s = hold_s
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        conn, _addr = self.sock.accept()
        conn.sendall(self.data)
        time.sleep(self.hold_s)
        conn.close()
        self.sock.close()


def _events(watcher, until, timeout=5.0):
    got = []
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        got += watcher.take()
        if until(got):
            break
        time.sleep(0.02)
    return got


def test_the_stream_becomes_connected_contact_then_lost(cw, packets):
    """Three loud readings make CONTACT; the stream ending makes LOST."""
    loud = b''.join([packets.status(1, current=9)] * 3)
    server = OneShotServer(loud)
    logged = []
    watcher = cw.BusWatcher('127.0.0.1', server.port, log=logged.append)
    try:
        got = _events(watcher, lambda g: any(e.kind == cw.LOST for e in g))
    finally:
        # Joined, not left running: a live thread when a later test forks
        # is how a suite hangs.
        watcher.close(wait_s=5.0)
        server.thread.join(5.0)
    assert not watcher.thread.is_alive()
    kinds = [e.kind for e in got]
    assert kinds == [cw.CONNECTED, cw.CHANGE, cw.LOST]
    change = got[1].change
    assert (change.level, change.servo, change.why) == \
        ('CONTACT', 1, 'current')
    assert got[1].measured == {1: pytest.approx(0.0)}
    assert any('detection is on' in m for m in logged)
    assert any('OFF until it is back' in m for m in logged)


def test_no_stream_is_said_once_and_queues_nothing(cw):
    """Nothing listening: one log line, no events, and it keeps trying."""
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()                               # a port with nobody on it
    logged = []
    watcher = cw.BusWatcher('127.0.0.1', port, log=logged.append)
    try:
        time.sleep(0.5)
        assert watcher.take() == []
    finally:
        watcher.close(wait_s=5.0)
    assert not watcher.thread.is_alive()
    assert len(logged) == 1 and 'contact detection is OFF' in logged[0]
