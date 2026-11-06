"""The panel's speakers (D-060): the station's half, panel/speaker.py, and the
Pi's, scripts/panel_player.py.

Nothing here makes a sound or records one. The station's capture is
replaced by a program writing known bytes, and the Pi's aplay by one that
reads its stdin at the speaker's pace into a file.
"""

import ast
import importlib.util
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import threading
import time

import pytest

from arm_station.panel import speaker
from arm_station.panel import starter as panel_starter

WS = Path(__file__).resolve().parents[3]
PLAYER = WS / 'scripts' / 'panel_player.py'


@pytest.fixture(scope='module')
def player():
    """scripts/panel_player.py, imported as a module (it needs nothing the Pi lacks)."""
    spec = importlib.util.spec_from_file_location('panel_player', PLAYER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- panel.toml -------------------------------------------------------------------

def write_toml(tmp_path, text):
    path = tmp_path / 'panel.toml'
    path.write_text(text, encoding='utf-8')
    return path


def test_no_speaker_table_means_no_panel_speakers(tmp_path):
    path = write_toml(tmp_path, 'host = "192.168.0.73"\nport = 9200\n')
    assert speaker.read_settings(path) is None


def test_the_speaker_settings_and_their_defaults(tmp_path):
    path = write_toml(tmp_path, 'host = "192.168.0.73"\nport = 9200\n[speaker]\n')
    assert speaker.read_settings(path) == ('192.168.0.73', None, 9201, '')
    path = write_toml(tmp_path, 'host = " 10.0.0.5 "\nssh_user = "pi"\n'
                                '[speaker]\nport = 9300\ndevice = "plughw:CARD=Speaker"\n')
    assert speaker.read_settings(path) == ('10.0.0.5', 'pi', 9300, 'plughw:CARD=Speaker')


@pytest.mark.parametrize('text, says', [
    ('[speaker]\n', 'host'),
    ('host = "h"\n[speaker]\nport = 0\n', 'port'),
    ('host = "h"\n[speaker]\nport = "9201"\n', 'port'),
    ('host = "h"\n[speaker]\nport = true\n', 'port'),
    ('host = "h"\n[speaker]\ndevice = 5\n', 'device'),
    ('host = "h"\nssh_user = ""\n[speaker]\n', 'ssh_user'),
    ('host = "h"\nspeaker = 1\n', 'table'),
    ('host = "h"\n[speaker\n', 'cannot be read'),
])
def test_a_bad_setting_says_what_is_wrong(tmp_path, text, says):
    with pytest.raises(ValueError, match=says):
        speaker.read_settings(write_toml(tmp_path, text))


def test_the_pis_device_is_quoted_for_its_shell():
    assert speaker.player_args(9201, '') == '--port 9201'
    assert (speaker.player_args(9201, 'plughw:CARD=My Speaker')
            == "--port 9201 --device 'plughw:CARD=My Speaker'")


# --- the two ends agree -------------------------------------------------------------

def test_the_capture_records_the_default_outputs_copy_in_the_players_format(player):
    command = speaker.capture_command()
    assert command[0] == 'gst-launch-1.0'
    assert 'device=@DEFAULT_MONITOR@' in command
    assert f'audio/x-raw,format=S16LE,rate={player.RATE},channels={player.CHANNELS}' in command
    assert (speaker.RATE, speaker.CHANNELS) == (player.RATE, player.CHANNELS)
    assert speaker.DEFAULT_PORT == 9201
    assert '--port 9201' in speaker.player_args(speaker.DEFAULT_PORT, '')


def test_the_pis_half_runs_on_its_python_3_9_with_nothing_installed():
    """The panel's Pi has Python 3.9.2 (control-panel.md s9) and only what
    Raspberry Pi OS ships; it runs `python3 -` on what ssh pipes in."""
    source = PLAYER.read_text(encoding='utf-8')
    tree = ast.parse(source, feature_version=(3, 9))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module.split('.')[0])
    assert imported <= {'argparse', 'fcntl', 'select', 'shlex', 'signal', 'socket',
                        'subprocess', 'sys', 'threading', 'time'}, imported
    assert PLAYER.stat().st_mode & 0o111, 'panel_player.py lost its x bit'


# --- starting the Pi's half over ssh ------------------------------------------------

class FakeSsh:
    def __init__(self, cmd, stdin, stdout, stderr):
        self.cmd = cmd
        self.script = stdin.read()
        self.code = None

    def poll(self):
        return self.code


def test_the_starter_runs_the_speaker_program_with_its_own_arguments(tmp_path):
    script = tmp_path / 'panel_player.py'
    script.write_text('print("the player")\n')
    said, made = [], []

    def popen(*args, **kw):
        made.append(FakeSsh(*args, **kw))
        return made[-1]
    s = panel_starter.SenderStarter(
        '192.168.0.73', 'pi', 9201, script, said.append, log_path=tmp_path / 'pi.log',
        popen=popen, what="the panel's speaker program",
        remote_args=speaker.player_args(9201, 'plughw:CARD=X'))
    s.poke()
    assert made[0].cmd[-2:] == ['pi@192.168.0.73',
                                'python3 -u - --port 9201 --device plughw:CARD=X']
    assert made[0].script == b'print("the player")\n'
    assert said == ["starting the panel's speaker program on pi@192.168.0.73 over ssh"]


# --- the station's end: capture -> TCP ----------------------------------------------

def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def test_what_the_capture_writes_reaches_the_pi():
    sound = bytes(range(256)) * 400                  # 102,400 bytes
    capture = [sys.executable, '-c',
               'import sys, time; d = bytes(range(256)) * 400; '
               'sys.stdout.buffer.write(d); sys.stdout.buffer.flush(); time.sleep(30)']
    got = bytearray()
    said = []
    with socket.socket() as server:
        server.bind(('127.0.0.1', 0))
        server.listen(1)
        port = server.getsockname()[1]
        stop = threading.Event()
        sending = threading.Thread(
            target=speaker.stream,
            args=('127.0.0.1', port, capture, said.append, lambda: not stop.is_set()))
        sending.start()
        try:
            client, _ = server.accept()
            client.settimeout(5)
            with client:
                while len(got) < len(sound):
                    piece = client.recv(65536)
                    if not piece:
                        break
                    got += piece
        finally:
            stop.set()
            sending.join(timeout=5)
    assert not sending.is_alive(), 'a stop was not heard while sending'
    assert bytes(got) == sound
    assert said[0] == f'panel speaker at 127.0.0.1:{port}: connected'
    assert said[-1] == f'panel speaker at 127.0.0.1:{port}: stopped'


def test_a_pi_that_is_not_there_is_retried_and_said_once():
    port = free_port()
    pokes, said = [], []
    speaker.stream('127.0.0.1', port, ['true'], said.append, lambda: len(pokes) < 3,
                   on_retry=lambda: pokes.append(1), sleep=lambda s: None)
    assert len(pokes) == 3
    assert len(said) == 1 and said[0].startswith(f'panel speaker at 127.0.0.1:{port}: '
                                                 'not reachable')


def test_a_recording_that_ends_is_said_and_the_link_is_let_go():
    said = []
    with socket.socket() as server:
        server.bind(('127.0.0.1', 0))
        server.listen(1)
        port = server.getsockname()[1]
        speaker.stream('127.0.0.1', port, [sys.executable, '-c', 'pass'], said.append,
                       lambda: not any('recording ended' in s for s in said),
                       sleep=lambda s: None)
        client, _ = server.accept()
        client.settimeout(5)
        assert client.recv(10) == b''                 # closed by the station
        client.close()
    assert said[-1] == f'panel speaker at 127.0.0.1:{port}: the recording ended (0)'


# --- the Pi's end: the queue between two clocks -------------------------------------

def make_queue(player, target_s=0.12, max_s=1.0):
    return player.SoundQueue(target_s, max_s)


def frames(player, n):
    return b'\0' * (n * player.FRAME)


def test_the_queue_fills_to_its_target_before_playing(player):
    q = make_queue(player)
    q.add(frames(player, int(0.12 * player.RATE) - 1))
    assert q.take() is None
    q.add(frames(player, 1))
    piece = q.take()
    assert len(piece) == q.chunk


def test_within_its_band_nothing_is_corrected(player):
    q = make_queue(player)
    q.add(frames(player, int(0.12 * player.RATE)))
    for _ in range(50):
        q.add(frames(player, int(0.02 * player.RATE)))
        assert len(q.take()) == q.chunk
    assert (q.dropped, q.doubled, q.cut, q.gaps) == (0, 0, 0, 0)


def test_a_long_queue_leaves_out_one_frame_per_piece(player):
    q = make_queue(player)
    q.add(frames(player, int(0.25 * player.RATE)))
    assert len(q.take()) == q.chunk - player.FRAME
    assert q.dropped == 1


def test_a_short_queue_plays_one_frame_twice(player):
    q = make_queue(player)
    q.add(frames(player, int(0.12 * player.RATE)))
    while len(q.data) - q.chunk >= q.low:
        q.take()
    assert len(q.take()) == q.chunk + player.FRAME
    assert q.doubled == 1


def test_a_queue_past_its_most_is_cut_to_its_target(player):
    q = make_queue(player)
    q.add(frames(player, int(1.5 * player.RATE)))
    assert len(q.data) == q.target
    assert q.cut == int(1.5 * player.RATE) - int(0.12 * player.RATE)


def test_a_queue_run_dry_is_a_gap_and_fills_again(player):
    q = make_queue(player)
    q.add(frames(player, int(0.12 * player.RATE)))
    while q.take() is not None:
        pass
    assert q.gaps == 1
    q.add(frames(player, 10))
    assert q.take() is None                          # filling again, not playing 10 frames


def test_a_frame_split_between_two_reads_is_never_split_in_play(player):
    q = make_queue(player)
    sound = struct.pack('<%dI' % 20000, *range(20000))
    played = bytearray()
    for start in range(0, len(sound), 1003):            # not a whole number of frames
        q.add(sound[start:start + 1003])
        if start % 4012 == 0:                           # a take every fourth read
            piece = q.take()
            if piece is not None:
                assert len(piece) % player.FRAME == 0
                played += piece
    q.add(b'\1\2')                                      # a client gone mid-frame
    while True:
        piece = q.take()
        if piece is None:
            break
        assert len(piece) % player.FRAME == 0
        played += piece
    assert q.gaps == 1                                  # only at the end
    assert len(played) // player.FRAME >= 20000 - q.dropped
    values = struct.unpack('<%dI' % (len(played) // 4), bytes(played))
    steps = {b - a for a, b in zip(values, values[1:])}
    assert steps <= {0, 1, 2}, steps                     # repeated, next, or one left out


@pytest.mark.parametrize('ppm', [-500, 500])
def test_a_speaker_fast_or_slow_keeps_the_queue_in_its_band(player, ppm):
    """Five minutes of a speaker 500 ppm off the station's clock: the queue
    stays in its band (give or take a piece) with no gap after the start,
    and the corrections make up the difference, frame for frame."""
    q = make_queue(player)
    speaker_rate = player.RATE * (1 + ppm / 1e6)
    sent_every, sent_frames = 0.01, int(0.01 * player.RATE)
    now = next_send = 0.0
    play_at = None
    seconds = 300.0
    shortest, longest = None, 0
    while now < seconds:
        while next_send <= now:
            q.add(frames(player, sent_frames))
            next_send += sent_every
        if play_at is None or play_at <= now:
            piece = q.take()
            if piece is None:
                play_at = None
            else:
                start = now if play_at is None else play_at
                play_at = start + (len(piece) // player.FRAME) / speaker_rate
                if now > 1.0:
                    shortest = len(q.data) if shortest is None else min(shortest, len(q.data))
                    longest = max(longest, len(q.data))
        now += 0.001
    assert q.gaps == 0
    assert q.low - q.chunk <= shortest and longest <= q.high + q.chunk, \
        (q.ms(shortest), q.ms(longest))
    corrections = q.doubled - q.dropped
    expected = (speaker_rate - player.RATE) * seconds
    assert abs(corrections - expected) <= q.target // player.FRAME, (corrections, expected)


# --- the Pi's end, whole: a client, its sound, the speaker's pace -------------------

FAKE_APLAY = '''\
import sys, time
out = open(sys.argv[1], 'wb')
rate = float(sys.argv[2])          # bytes a second
start = time.monotonic()
done = 0
while True:
    due = int((time.monotonic() - start) * rate) - done
    if due < 1920:
        time.sleep(0.005)
        continue
    piece = sys.stdin.buffer.read(due // 4 * 4)
    if not piece:
        break
    out.write(piece)
    out.flush()
    done += len(piece)
'''


def test_the_pi_plays_a_clients_sound_in_order_and_stops_on_a_hang_up(player, tmp_path):
    fake = tmp_path / 'fake_aplay.py'
    fake.write_text(FAKE_APLAY)
    out = tmp_path / 'played.raw'
    n = player.RATE                                     # one second of sound
    port = free_port()
    pi = subprocess.Popen(
        [sys.executable, str(PLAYER), '--port', str(port),
         '--player', f'{sys.executable} {fake} {out} {player.RATE * player.FRAME}'],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lines = []
    reading = threading.Thread(target=lambda: lines.extend(pi.stdout), daemon=True)
    reading.start()
    try:
        deadline = time.monotonic() + 10
        while not any(line.startswith('panel_player: port') for line in lines):
            assert pi.poll() is None and time.monotonic() < deadline, lines
            time.sleep(0.05)
        # The station's end, sending frame numbers at the station's pace in
        # pieces that are not whole frames.
        capture = [sys.executable, '-c',
                   'import struct, sys, time\n'
                   f'd = struct.pack("<%dI" % {n}, *range({n}))\n'
                   f'rate = {player.RATE * player.FRAME}\n'
                   't = time.monotonic()\n'
                   'for i in range(0, len(d), 1003):\n'
                   '    time.sleep(max(0, t + i / rate - time.monotonic()))\n'
                   '    sys.stdout.buffer.write(d[i:i + 1003]); sys.stdout.buffer.flush()\n']
        # Sends once: stops when its recording ends, so it never reconnects
        # and starts the frame numbers again.
        said = []
        speaker.stream('127.0.0.1', port, capture, said.append,
                       lambda: not any('recording ended' in s for s in said))
        # The Pi plays what is queued, then lets aplay go PLAYER_IDLE_S later.
        while not any(line.startswith('player stopped') for line in lines):
            assert time.monotonic() < deadline + 10, lines
            time.sleep(0.05)
        played = out.read_bytes()
        values = struct.unpack('<%dI' % (len(played) // 4), played[:len(played) // 4 * 4])
        assert values[0] == 0 and values[-1] == n - 1, (values[0], values[-1])
        steps = {b - a for a, b in zip(values, values[1:])}
        assert steps <= {0, 1, 2}, steps
        pi.send_signal(signal.SIGHUP)
        assert pi.wait(timeout=5) == 0
    finally:
        if pi.poll() is None:
            pi.kill()
            pi.wait()
    reading.join(timeout=5)
    assert any(line.startswith('client 127.0.0.1 connected') for line in lines), lines
    assert any(line.startswith('player started') for line in lines), lines


def test_a_second_pi_player_on_a_taken_port_leaves_at_once():
    with socket.socket() as held:
        held.bind(('', 0))
        held.listen(1)
        done = subprocess.run([sys.executable, str(PLAYER), '--port',
                               str(held.getsockname()[1])],
                              capture_output=True, text=True, timeout=10)
    assert done.returncode == 1
    assert 'is taken' in done.stdout
