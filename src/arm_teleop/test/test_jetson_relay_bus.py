"""
The relay passes the servo bus on, and never lets that slow the arm.

scripts/jetson_relay.py's port 9001 streams what the relay would otherwise
drop - the board's servo polls and goal writes - to the bridge's contact
detector (D-036). What matters is what it must not do: change the command
path when nobody is listening, or wait on a listener that is slow or gone.
The fake serial port and vendor stand-in are test_jetson_relay_framing.py's.
"""
import importlib.util
import pathlib
import socket
import time

import pytest

HERE = pathlib.Path(__file__).resolve()
RELAY = HERE.parents[3] / 'scripts' / 'jetson_relay.py'
FRAMING = HERE.parent / 'test_jetson_relay_framing.py'


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope='module')
def relay():
    """Import the launcher as a module; importing it starts nothing."""
    return _load('jetson_relay', RELAY)


@pytest.fixture(scope='module')
def framing():
    """Load the framing test's fakes and the arm's 2026-10-01 bytes."""
    return _load('relay_framing', FRAMING)


class FakeBus:
    """Collects what the relay passes on; `wanted` says a client is there."""

    def __init__(self, wanted):
        """Start empty."""
        self.wanted = wanted
        self.got = []

    def put(self, data):
        """Keep it, as the real one queues it."""
        if data:
            self.got.append(bytes(data))


def _strict(relay, framing, serial, bus):
    node = object.__new__(relay.with_strict_reads(framing.VendorStandIn,
                                                  bus=bus))
    node.mc = serial
    return node


def test_without_a_client_the_command_path_is_unchanged(relay, framing):
    """Nobody on the bus port: nothing is read, only reset, as before."""
    port = framing.FakeSerial(b'\xff\xff\x07\x02\x01\xf5', chunk=64)
    bus = FakeBus(wanted=False)
    _strict(relay, framing, port, bus).write(framing.GET_ANGLES)
    assert port.calls == ['reset', ('write', framing.GET_ANGLES)]
    assert bus.got == []
    assert bytes(port.data) == b'\xff\xff\x07\x02\x01\xf5'


def test_a_client_gets_what_write_would_drop(relay, framing):
    """The servo traffic since the last reply goes to the bus, then reset."""
    port = framing.FakeSerial(b'\xff\xff\x07\x02\x01\xf5', chunk=64)
    bus = FakeBus(wanted=True)
    _strict(relay, framing, port, bus).write(framing.GET_ANGLES)
    assert bus.got == [b'\xff\xff\x07\x02\x01\xf5']
    assert port.calls == ['reset', ('write', framing.GET_ANGLES)]


def test_a_client_gets_every_byte_read_waiting_for_a_reply(relay, framing):
    """The poll in front of a reply reaches the bus; the reply still returns."""
    port = framing.FakeSerial(framing.CAPTURE_1, chunk=13)
    bus = FakeBus(wanted=True)
    node = _strict(relay, framing, port, bus)
    assert node.read(framing.GET_ANGLES) == framing.REPLY
    assert b''.join(bus.got) == framing.CAPTURE_1


def _wait(predicate, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def _recv(conn, n, timeout=2.0):
    conn.settimeout(timeout)
    out = b''
    while len(out) < n:
        chunk = conn.recv(n - len(out))
        if not chunk:
            break
        out += chunk
    return out


@pytest.fixture
def stream(relay):
    """Serve a real BusStream on an ephemeral localhost port; close it after."""
    bus = relay.BusStream('127.0.0.1', 0)
    yield bus, bus.listener.getsockname()[1]
    bus.listener.close()
    if bus.client is not None:
        bus.client.close()


def test_with_no_client_put_keeps_nothing(stream):
    """Bytes with nowhere to go are not queued."""
    bus, _port = stream
    bus.put(b'\x01\x02')
    assert not bus.wanted and len(bus.queue) == 0


def test_a_client_receives_the_bytes_in_order(stream):
    """What is put arrives, in order, over TCP."""
    bus, port = stream
    conn = socket.create_connection(('127.0.0.1', port), timeout=2.0)
    try:
        assert _wait(lambda: bus.wanted)
        bus.put(b'abc')
        bus.put(b'def')
        assert _recv(conn, 6) == b'abcdef'
    finally:
        conn.close()


def test_a_newer_client_replaces_the_one_before(stream):
    """Only the latest client is fed; the first is closed."""
    bus, port = stream
    first = socket.create_connection(('127.0.0.1', port), timeout=2.0)
    try:
        assert _wait(lambda: bus.wanted)
        old = bus.client
        second = socket.create_connection(('127.0.0.1', port), timeout=2.0)
        try:
            assert _wait(lambda: bus.client is not old)
            bus.put(b'xyz')
            assert _recv(second, 3) == b'xyz'
            assert _recv(first, 1) == b''
        finally:
            second.close()
    finally:
        first.close()


def test_a_client_that_never_reads_cannot_block_the_relay(relay, stream):
    """Thousands of chunks into a stalled client: put() stays instant."""
    bus, port = stream
    conn = socket.create_connection(('127.0.0.1', port), timeout=2.0)
    try:
        assert _wait(lambda: bus.wanted)
        chunk = bytes(1024)
        started = time.monotonic()
        for _ in range(20000):
            bus.put(chunk)
        assert time.monotonic() - started < 1.0
        assert len(bus.queue) <= relay.BUS_QUEUE_CHUNKS
    finally:
        conn.close()


def test_the_bus_port_is_on_by_default():
    """Off from 2026-10-13 (D-036), on again since D-066 (2026-11-10)."""
    source = RELAY.read_text()
    assert "p.add_argument('--bus-port', type=int, default=BUS_PORT," in source
