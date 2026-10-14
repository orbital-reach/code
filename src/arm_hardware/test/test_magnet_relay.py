"""
magnet_relay, run as the real subprocess against a fake ESP32 on a pty.

The relay is what runs on the arm's Jetson, so two of these guard promises
made about that machine rather than behaviour: that it writes nothing
(docs/mycobot-hardware.md section 1) and that it parses as Python 3.8, the
Jetson's /usr/bin/python3. The second cannot catch a library call newer than
3.8; only running it there can.
"""
import ast
import pathlib
import queue
import subprocess
import sys
import threading
import time

from fake_esp32 import FakeEsp32
import pytest

RELAY = pathlib.Path(__file__).resolve().parents[1] / 'arm_hardware' \
    / 'magnet_relay.py'


class Relay:
    """The relay as a child process, its stdout read into a queue."""

    def __init__(self, *args):
        self.proc = subprocess.Popen(
            [sys.executable, '-u', str(RELAY), *args],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
            bufsize=1)
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            self.lines.put(line.rstrip('\n'))
        self.proc.stdout.close()

    def next_line(self, timeout=5.0):
        try:
            return self.lines.get(timeout=timeout)
        except queue.Empty:
            raise AssertionError(f'no line from the relay in {timeout} s')

    def expect(self, prefix, timeout=5.0):
        line = self.next_line(timeout)
        assert line.startswith(prefix), (prefix, line)
        return line

    def send(self, text):
        self.proc.stdin.write(text + '\n')
        self.proc.stdin.flush()

    def stop(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=5)
        try:
            self.proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass


@pytest.fixture
def board():
    fake = FakeEsp32()
    yield fake
    fake.close()


@pytest.fixture
def relay(board):
    live = Relay('--device', board.device)
    live.expect('RELAY READY')
    live.expect('MAGNET OFF')
    yield live
    live.stop()


def test_it_says_ready_only_after_the_esp32_answered(board, relay):
    assert board.received[0] == 'STATE'


def test_on_and_off_reach_the_board_and_its_answers_come_back(board, relay):
    relay.send('ON')
    relay.expect('MAGNET ON')
    assert board.on
    relay.send('OFF')
    relay.expect('MAGNET OFF')
    assert not board.on


def test_anything_but_the_three_commands_is_refused_not_passed_on(board,
                                                                  relay):
    relay.send('AT+CMEE=1')
    relay.expect('RELAY ERROR refused')
    relay.send('STATE')
    relay.expect('MAGNET OFF')
    assert 'AT+CMEE=1' not in board.received


def test_a_reboot_is_reported_as_the_magnet_going_off(board, relay):
    relay.send('ON')
    relay.expect('MAGNET ON')
    board.reboot()
    relay.expect('RELAY ERROR the ESP32 restarted')
    relay.expect('MAGNET OFF')


def test_it_exits_when_stdin_closes(relay):
    relay.proc.stdin.close()
    assert relay.proc.wait(timeout=5) == 0


def test_a_board_that_never_answers_is_named_not_waited_on_forever():
    fake = FakeEsp32(silent=True)
    try:
        live = Relay('--device', fake.device, '--answer-timeout', '0.5')
        line = live.expect('RELAY ERROR')
        assert 'did not answer' in line and 'firmware/magnet' in line
        assert live.proc.wait(timeout=5) == 4
    finally:
        fake.close()


def test_a_missing_port_says_so_and_exits():
    live = Relay('--device', '/dev/no-such-magnet')
    assert 'cannot open the ESP32' in live.expect('RELAY ERROR')
    assert live.proc.wait(timeout=5) == 3


def test_it_writes_nothing():
    """No file is opened or logged to: the Jetson must be left as it was."""
    text = RELAY.read_text()
    # Calls in the code, not words in the prose: the docstring says
    # "BEFORE open()" about the serial port, and a text search counted it.
    calls = [node.func for node in ast.walk(ast.parse(text))
             if isinstance(node, ast.Call)]
    builtin_opens = [f for f in calls
                     if isinstance(f, ast.Name) and f.id == 'open']
    assert builtin_opens == []
    names = {n.id for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Name)}
    for forbidden in ('logging', 'tempfile', 'shutil'):
        assert forbidden not in names, forbidden
    attributes = {f.attr for f in calls if isinstance(f, ast.Attribute)}
    for forbidden in ('remove', 'unlink', 'makedirs', 'mkdir', 'rename',
                      'write_text', 'write_bytes'):
        assert forbidden not in attributes, forbidden


def test_opening_the_port_leaves_dtr_and_rts_alone():
    """
    Clearing them reset the real board on every open (2026-10-13).

    A pty has no DTR or RTS, so this records what open_port sets instead.
    """
    sys.path.insert(0, str(RELAY.parent))
    import magnet_relay

    class Recorder:
        def __init__(self):
            object.__setattr__(self, 'set', {})

        def __setattr__(self, name, value):
            self.set[name] = value

        def open(self):                    # noqa: A003 - pyserial's name
            self.set['opened'] = True

    class FakeSerialModule:
        Serial = Recorder

    port = magnet_relay.open_port('/dev/ttyUSB9', FakeSerialModule)
    assert port.set.get('opened')
    assert 'dtr' not in port.set and 'rts' not in port.set, port.set


def test_it_parses_as_python_3_8():
    ast.parse(RELAY.read_text(), feature_version=(3, 8))


def test_the_first_answer_is_taken_not_waited_past(board):
    """Ready inside the 3 s answer timeout: the first STATE reply counts."""
    start = time.monotonic()
    live = Relay('--device', board.device)
    try:
        live.expect('RELAY READY')
        elapsed = time.monotonic() - start
        assert elapsed < 2.0, elapsed
    finally:
        live.stop()
