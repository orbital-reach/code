"""
flashlight_relay, run as the real subprocess against a fake ESP32 on a pty.

The relay may run on the arm's Jetson, so two of these guard promises made
about that machine rather than behaviour, as test_magnet_relay.py's do: that
it writes nothing (docs/mycobot-hardware.md section 1) and that it parses as
Python 3.8, the Jetson's /usr/bin/python3. And a third, that it imports
nothing of this package's: over ssh it is the whole program.
"""
import ast
import pathlib
import queue
import signal
import subprocess
import sys
import threading
import time

from fake_flashlight import FakeFlashlight
import pytest

RELAY = pathlib.Path(__file__).resolve().parents[1] / 'arm_hardware' \
    / 'flashlight_relay.py'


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
    fake = FakeFlashlight()
    yield fake
    fake.close()


@pytest.fixture
def relay(board):
    live = Relay('--device', board.device)
    live.expect('RELAY READY')
    live.expect('LIGHT 0 ')
    live.expect('MAGNET OFF ')
    live.expect('DOOR CLOSED ')
    yield live
    live.stop()


def test_it_says_ready_only_after_the_esp32_answered(board, relay):
    assert board.received[0] == 'STATE'


def test_the_first_answers_magnet_line_is_passed_on_not_lost(board, relay):
    """
    The answer to STATE is three lines, and READY waits only for the first.

    The fixture's expects of MAGNET OFF and DOOR CLOSED are the check: the
    second line, read in the same chunk as the first, was dropped until the
    rest of that chunk was handed on (D-058). Asked once only: no STATE
    since.
    """
    assert board.received == ['STATE']


def test_the_magnet_is_switched_and_its_answer_comes_back(board, relay):
    relay.send('MAGNET ON')
    relay.expect('MAGNET ON ')
    assert board.magnet is True
    relay.send('MAGNET OFF')
    relay.expect('MAGNET OFF ')
    assert board.magnet is False


def test_a_level_reaches_the_board_and_its_answer_comes_back(board, relay):
    relay.send('LIGHT 128')
    relay.expect('LIGHT 128 ')
    assert board.level == 128
    relay.send('LIGHT 0')
    relay.expect('LIGHT 0 ')
    assert board.level == 0


@pytest.mark.parametrize('command', ['AT+CMEE=1', 'LIGHT 256', 'LIGHT -1',
                                     'LIGHT', 'LIGHT 12 3', 'ON', 'OFF',
                                     'MAGNET', 'MAGNET on', 'MAGNET BOOT',
                                     'MAGNET ON 5', 'MAGNET REVERSE',
                                     'MAGNET REVERSE 0', 'MAGNET REVERSE 5001',
                                     'MAGNET REVERSE 12345', 'door',
                                     'DOOR OPEN', 'DOOR 1'])
def test_anything_else_is_refused_not_passed_on(board, relay, command):
    relay.send(command)
    relay.expect('RELAY ERROR refused')
    relay.send('STATE')
    relay.expect('LIGHT 0 ')
    assert command not in board.received


def test_the_door_is_asked_for_and_its_answer_comes_back(board, relay):
    relay.send('DOOR')
    relay.expect('DOOR CLOSED ')
    board.set_door(True, say=False)
    relay.send('DOOR')
    relay.expect('DOOR OPEN ')
    assert board.received.count('DOOR') == 2


def test_a_door_that_moves_is_passed_on_unasked(board, relay):
    """The board says each change of the door by itself (D-061)."""
    board.set_door(True)
    relay.expect('DOOR OPEN ')
    board.set_door(False)
    relay.expect('DOOR CLOSED ')
    assert 'DOOR' not in board.received


def test_a_reverse_goes_through_and_its_end_comes_back(board, relay):
    """The board ends a reverse by its own clock, and says MAGNET OFF."""
    relay.send('MAGNET REVERSE 300')
    relay.expect('MAGNET REVERSE ')
    assert board.reversals == [300]
    relay.expect('MAGNET OFF ', timeout=2.0)
    assert board.magnet is False


def test_a_reboot_is_passed_on(board, relay):
    relay.send('LIGHT 200')
    relay.expect('LIGHT 200 ')
    board.reboot()
    relay.expect('FLASHLIGHT BOOT')
    relay.expect('LIGHT 0 ')
    relay.expect('MAGNET OFF ')
    relay.expect('DOOR CLOSED ')


def test_it_exits_when_stdin_closes(relay):
    relay.proc.stdin.close()
    assert relay.proc.wait(timeout=5) == 0


def wait_for(condition, timeout=5.0):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, f'not true within {timeout} s'
        time.sleep(0.02)


def light_and_magnet_on(relay):
    relay.send('LIGHT 200')
    relay.expect('LIGHT 200 ')
    relay.send('MAGNET ON')
    relay.expect('MAGNET ON ')


def test_it_puts_the_light_out_when_stdin_closes(board, relay):
    light_and_magnet_on(relay)
    relay.proc.stdin.close()
    assert relay.proc.wait(timeout=5) == 0
    wait_for(lambda: board.level == 0)
    # The magnet is left as it is: only SHUT DOWN and TURN ARM OFF (D-037).
    assert board.magnet is True
    assert board.received[-1] == 'LIGHT 0', board.received


@pytest.mark.parametrize('signum', [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_it_puts_the_light_out_when_signalled(board, relay, signum):
    """
    The station's teardown may reach the relay before the driver.

    SIGTERM to the whole session did, end to end (2026-11-02); a closed
    terminal's SIGHUP would reach both too, not tried.
    """
    light_and_magnet_on(relay)
    relay.proc.send_signal(signum)
    assert relay.proc.wait(timeout=5) == 0
    wait_for(lambda: board.level == 0)
    assert board.magnet is True
    assert board.received[-1] == 'LIGHT 0', board.received


def test_a_board_that_never_answers_is_named_not_waited_on_forever():
    fake = FakeFlashlight(silent=True)
    try:
        live = Relay('--device', fake.device, '--answer-timeout', '0.5')
        line = live.expect('RELAY ERROR')
        assert 'did not answer' in line and 'firmware/flashlight' in line
        assert live.proc.wait(timeout=5) == 4
    finally:
        fake.close()


def test_a_missing_port_says_so_and_exits():
    live = Relay('--device', '/dev/no-such-flashlight')
    assert 'cannot open the ESP32' in live.expect('RELAY ERROR')
    assert live.proc.wait(timeout=5) == 3


def test_it_writes_nothing():
    """No file is opened or logged to: the Jetson must be left as it was."""
    tree = ast.parse(RELAY.read_text())
    calls = [node.func for node in ast.walk(tree) if isinstance(node, ast.Call)]
    builtin_opens = [f for f in calls
                     if isinstance(f, ast.Name) and f.id == 'open']
    assert builtin_opens == []
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    for forbidden in ('logging', 'tempfile', 'shutil'):
        assert forbidden not in names, forbidden
    attributes = {f.attr for f in calls if isinstance(f, ast.Attribute)}
    for forbidden in ('remove', 'unlink', 'makedirs', 'mkdir', 'rename',
                      'write_text', 'write_bytes'):
        assert forbidden not in attributes, forbidden


def test_it_imports_only_the_standard_library_and_pyserial():
    """Sent over ssh it is the whole program: nothing of arm_hardware's."""
    tree = ast.parse(RELAY.read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or '').split('.')[0])
    assert imported <= {'argparse', 'glob', 'os', 're', 'signal', 'sys',
                        'threading', 'time', 'serial'}, imported


def test_opening_the_port_leaves_dtr_and_rts_alone():
    """Clearing them reset the magnet's board on every open (2026-10-13)."""
    sys.path.insert(0, str(RELAY.parent))
    import flashlight_relay

    class Recorder:
        def __init__(self):
            object.__setattr__(self, 'set', {})

        def __setattr__(self, name, value):
            self.set[name] = value

        def open(self):                    # noqa: A003 - pyserial's name
            self.set['opened'] = True

    class FakeSerialModule:
        Serial = Recorder

    port = flashlight_relay.open_port('/dev/ttyUSB9', FakeSerialModule)
    assert port.set.get('opened')
    assert 'dtr' not in port.set and 'rts' not in port.set, port.set


def test_it_parses_as_python_3_8():
    ast.parse(RELAY.read_text(), feature_version=(3, 8))


@pytest.mark.parametrize('command', ['VIB', 'VIB 0', 'VIB 60001',
                                     'VIB 123456', 'vib 5', 'VIB END 5',
                                     'VIB 1 2 3 4 5'])
def test_a_vib_out_of_the_boards_range_is_refused(board, relay, command):
    relay.send(command)
    relay.expect('RELAY ERROR refused')
    assert command not in board.received


@pytest.mark.parametrize('command', ['VIBREC', 'VIBREC 0', 'VIBREC 2001',
                                     'VIBREC 12345', 'vibrec 5',
                                     'VIBREC END 5', 'VR 0 5A1'])
def test_a_vibrec_out_of_the_boards_range_is_refused(board, relay, command):
    relay.send(command)
    relay.expect('RELAY ERROR refused')
    assert command not in board.received


def test_a_recording_comes_back_whole(board, relay):
    """
    VIBREC (2026-11-10): the header, every reading in order, then the END.

    50 readings make a line of 32 and one of 18.
    """
    board.recording = [0x5A1, 0x63F, 0xFFF]
    relay.send('VIBREC 5')
    head = relay.expect('VIBREC 50 ').split()
    assert head[1:4] == ['50', '4900', '0'], head
    readings = []
    while True:
        line = relay.next_line(timeout=2.0)
        if line.startswith('VIBREC END '):
            break
        word, first, text = line.split(' ')
        assert word == 'VR' and int(first) == len(readings), line
        readings += [int(text[i:i + 3], 16) for i in range(0, len(text), 3)]
    assert readings == [board.recording[i % 3] for i in range(50)]
    assert 'VIBREC 5' in board.received


def test_a_vib_pauses_for_a_recording_and_goes_on_after(board, relay):
    """No VIB window comes between a recording's header and its END."""
    relay.send('VIB 1000')
    relay.expect('VIB 1560 1620 1590 20 ')
    relay.send('VIBREC 50')
    while not relay.next_line().startswith('VIBREC 500 '):
        pass
    while True:
        line = relay.next_line(timeout=2.0)
        if line.startswith('VIBREC END '):
            break
        assert line.startswith('VR '), line
    relay.expect('VIB 1560 1620 1590 20 ', timeout=1.0)


def test_a_vib_streams_the_sensors_windows_until_it_ends(board, relay):
    """The vibration sensor (D-065): a window every 10 ms, then VIB END."""
    board.vibration = (100, 900, 500)
    relay.send('VIB 200')
    first = relay.expect('VIB 100 900 500 20 ')
    assert len(first.split()) == 6, first
    while True:
        line = relay.next_line(timeout=2.0)
        if line.startswith('VIB END '):
            break
        assert line.startswith('VIB 100 900 500 20 '), line
    assert 'VIB 200' in board.received


@pytest.mark.parametrize('command', ['IMU', 'IMU 0', 'IMU 60001',
                                     'IMU 123456', 'imu 5', 'IMU END 5',
                                     'IMU NONE 5', 'IMUQ 5', 'IMU 1 2'])
def test_an_imu_out_of_the_boards_range_is_refused(board, relay, command):
    relay.send(command)
    relay.expect('RELAY ERROR refused')
    assert command not in board.received


def test_only_whole_motion_sensor_lines_are_passed_back():
    """D-067: the firmware's three IMU lines, signed where the chip's numbers are."""
    from arm_hardware import flashlight_relay
    assert flashlight_relay.__file__ == str(RELAY), 'the installed copy, not src'
    match = flashlight_relay.ANSWER_IMU.match
    for good in ['IMU -1 2 -3 4 -5 6 789', 'IMU 0 0 0 0 0 0 0',
                 'IMUQ 16384 0 -1 0 0 3 3 0 2700 789',
                 'IMU NONE 5', 'IMU END 5']:
        assert match(good), good
    for bad in ['IMU 1 2 3 4 5 6', 'IMU 1 2 3 4 5 6 -7',
                'IMU 1 2 3 4 5 6 7 8', 'IMUQ 1 2 3 4 5 6 7 8 9',
                'IMUQ 1 2 3 4 -5 6 7 8 9 10', 'IMU LOST 5', 'IMU 1 2 x 4 5 6 7']:
        assert not match(bad), bad


def test_an_imu_streams_its_samples_and_orientation_until_it_ends(board, relay):
    """The motion sensor (D-067): a sample every 10 ms, an IMUQ after each tenth, then IMU END."""
    board.imu = (-981, 5, 12, -16, 0, 32)
    relay.send('IMU 250')
    relay.expect('IMUCAL EMPTY ')          # the set-up, with no profile kept
    samples, slow = 0, []
    while True:
        line = relay.next_line(timeout=2.0)
        if line.startswith('IMU END '):
            break
        if line.startswith('IMUQ '):
            slow.append(line)
            continue
        assert line.startswith('IMU -981 5 12 -16 0 32 '), line
        samples += 1
    assert samples >= 10 and slow, (samples, slow)
    assert slow[0].split()[1:8] == ['16384', '0', '0', '0', '0', '3', '3'], slow[0]
    assert 'IMU 250' in board.received


def test_a_board_with_no_motion_sensor_says_so():
    fake = FakeFlashlight(imu=None)
    live = Relay('--device', fake.device)
    try:
        live.expect('RELAY READY')
        live.send('IMU 1000')
        while not live.next_line().startswith('IMU NONE '):
            pass
        assert 'IMU 1000' in fake.received
    finally:
        live.stop()
        fake.close()


@pytest.mark.parametrize('command', ['IMUCAL SAVED', 'IMUCAL LOAD', 'imucal',
                                     'IMUCAL SAVE 1', 'IMUCAL STORED 00',
                                     'IMUCAL CLEARED'])
def test_only_the_three_calibration_commands_go_through(board, relay, command):
    relay.send(command)
    relay.expect('RELAY ERROR refused')
    assert command not in board.received


def test_only_whole_calibration_answers_are_passed_back():
    from arm_hardware import flashlight_relay
    match = flashlight_relay.ANSWER_IMUCAL.match
    profile = '0A' * 22
    for good in [f'IMUCAL SAVED {profile} 0 3 3 5', f'IMUCAL STORED {profile} 5',
                 'IMUCAL EMPTY 5', 'IMUCAL LOADED 5', 'IMUCAL CLEARED 5',
                 'IMUCAL FAILED 5']:
        assert match(good), good
    for bad in [f'IMUCAL SAVED {profile} 0 3 5', f'IMUCAL STORED {profile[:-2]} 5',
                f'IMUCAL STORED {profile.lower()} 5', 'IMUCAL EMPTY', 'IMUCAL GONE 5']:
        assert not match(bad), bad


def test_a_profile_is_saved_read_back_and_cleared_through_it(board, relay):
    """D-067's calibration: what the board keeps comes back whole, and goes."""
    board.imu_profile = bytes(range(100, 122))
    hexed = board.imu_profile.hex().upper()
    relay.send('IMUCAL')
    relay.expect('IMUCAL EMPTY ')
    relay.send('IMUCAL SAVE')
    relay.expect('IMUCAL EMPTY ')          # the chip set up first
    saved = relay.expect('IMUCAL SAVED ').split()
    assert saved[2] == hexed and saved[3:6] == ['0', '3', '3'], saved
    relay.send('IMUCAL')
    assert relay.expect('IMUCAL STORED ').split()[2] == hexed
    relay.send('IMUCAL CLEAR')
    relay.expect('IMUCAL CLEARED ')
    relay.send('IMUCAL')
    relay.expect('IMUCAL EMPTY ')
