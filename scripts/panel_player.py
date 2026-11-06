#!/usr/bin/env python3
"""
The control panel Pi's half of D-060: play the station's sound on the
speakers plugged into the panel's Pi.

The station's panel_speaker sends what the station host's own output plays,
taken after the music and the voice are mixed and before that output's
volume and mute, so the same sound comes out here and at the station host,
and the host can be muted alone. It arrives raw: 48 kHz, 16-bit, stereo,
192,000 bytes a second, and nothing else crosses.

It runs ON THE PANEL'S PI (a Raspberry Pi 1, Python 3.9: nothing newer in
here), piped in over SSH, and writes no file there:

    ssh pi@192.168.0.73 'python3 -u - --port 9201' < scripts/panel_player.py

It plays through `aplay` (alsa-utils), to the Pi's default output unless
--device names another (`aplay -L` lists them). aplay starts with a client's
first sound and ends 2 s after the client goes, so the speaker is free
while no station is sending.

**Two clocks.** The station host's sound card sets the pace the sound is
made at and the Pi's speaker the pace it is played at, and no two crystals
agree exactly. Left alone, the delay would creep up, or the sound would
stall for a moment every so often. So the sound waits here in a queue held
near --target-ms: while it is over half as long again, one sample (1/48000
s) is left out of each 20 ms played; while it is under half, one is played
twice. That is up to 50 a second either way. A queue past --max-ms (the
network stalled, then caught up) is cut back to the target. The status
line counts each.

One client at a time, and a new one replaces the old, as panel_sender.py's.
Like it, this stops on the hang-up (SIGHUP) its SSH session ending sends,
and a status line every 10 s, which fails on the closed pipe, is the slower
backstop. It needs no pins, so it runs beside panel_sender.py.
"""
import argparse
import fcntl
import select
import shlex
import signal
import socket
import subprocess
import sys
import threading
from time import monotonic

RATE = 48000
CHANNELS = 2
FRAME = 2 * CHANNELS            # bytes: two 16-bit samples
CHUNK_S = 0.02                  # played at a time, and one sample corrected in each
STATUS_EVERY_S = 10.0
PLAYER_IDLE_S = 2.0             # aplay ends this long after the client goes
PLAYER_RETRY_S = 5.0            # between starts of an aplay that failed
PIPE_BYTES = 4096               # aplay's stdin: the queue below holds the rest
F_SETPIPE_SZ = getattr(fcntl, 'F_SETPIPE_SZ', 1031)    # named from Python 3.10


class SoundQueue:
    """The sound waiting to be played, kept near a target length.

    No threads, sockets or players in here, so it can be tested alone.
    Lengths are whole frames: a client's sound starts on a frame, and only
    whole frames are ever taken off the front.
    """

    def __init__(self, target_s, max_s, rate=RATE, frame=FRAME, chunk_s=CHUNK_S):
        self.rate, self.frame = rate, frame
        self.target = int(target_s * rate) * frame
        self.low = self.target // 2 // frame * frame
        self.high = self.target * 3 // 2 // frame * frame
        self.most = max(int(max_s * rate) * frame, self.high + frame)
        self.chunk = max(1, int(chunk_s * rate)) * frame
        self.data = bytearray()
        self.filling = True
        self.reset_counts()

    def reset_counts(self):
        self.received = 0
        self.dropped = self.doubled = self.cut = self.gaps = 0
        self.shortest = self.longest = None

    def clear(self):
        """A new client: what the old one sent is not played."""
        del self.data[:]
        self.filling = True

    def add(self, received):
        self.data += received
        self.received += len(received)
        if len(self.data) > self.most:
            cut = (len(self.data) - self.target) // self.frame * self.frame
            del self.data[:cut]
            self.cut += cut // self.frame

    def ms(self, length):
        return 1000.0 * (length // self.frame) / self.rate

    def take(self):
        """The next piece to play, or None while the queue fills.

        It fills to the target before playing, at the start and after it ran
        dry (a gap: the sound stopped coming).
        """
        whole = len(self.data) // self.frame * self.frame
        if self.filling:
            if whole < self.target or whole == 0:
                return None
            self.filling = False
        if whole == 0:
            self.filling = True
            self.gaps += 1
            return None
        size = min(whole, self.chunk)
        piece = bytes(self.data[:size])
        del self.data[:size]
        left = len(self.data) // self.frame * self.frame
        self.shortest = left if self.shortest is None else min(self.shortest, left)
        self.longest = left if self.longest is None else max(self.longest, left)
        if left > self.high and size > self.frame:
            piece = piece[self.frame:]
            self.dropped += 1
        elif left < self.low:
            piece = piece[:self.frame] + piece
            self.doubled += 1
        return piece

    def status(self):
        span = ('-' if self.shortest is None else
                f'{self.ms(self.shortest):.0f}-{self.ms(self.longest):.0f}')
        return (f'queue {self.ms(len(self.data)):.0f} ms ({span}), '
                f'{self.dropped} left out, {self.doubled} doubled, '
                f'{self.cut} cut, {self.gaps} gaps')


class Player:
    """aplay (or --player), fed the sound on its stdin."""

    def __init__(self, command):
        self.command = command
        self.proc = None
        self.underruns = 0
        self.last_error = ''
        self.failed_at = None

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, now):
        if self.failed_at is not None and now - self.failed_at < PLAYER_RETRY_S:
            return False
        try:
            self.proc = subprocess.Popen(self.command, stdin=subprocess.PIPE,
                                         stdout=subprocess.DEVNULL,
                                         stderr=subprocess.PIPE)
        except OSError as error:
            self._failed(now, f'{self.command[0]} cannot start: {error}')
            return False
        try:
            fcntl.fcntl(self.proc.stdin.fileno(), F_SETPIPE_SZ, PIPE_BYTES)
        except OSError:
            pass                    # a bigger pipe only adds delay
        threading.Thread(target=self._read_errors, args=(self.proc,),
                         daemon=True).start()
        print(f'player started: {shlex.join(self.command)}', flush=True)
        return True

    def write(self, piece, now):
        try:
            self.proc.stdin.write(piece)
            self.proc.stdin.flush()
            return True
        except (BrokenPipeError, OSError, ValueError):
            code = self.proc.wait()
            self._failed(now, f'player ended ({code}): {self.last_error or "no output"}')
            self.proc = None
            return False

    def stop(self):
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        print('player stopped', flush=True)

    def _failed(self, now, why):
        self.failed_at = now
        print(why, flush=True)

    def _read_errors(self, proc):
        for raw in proc.stderr:
            line = raw.decode('utf-8', 'replace').strip()
            if not line:
                continue
            if 'underrun' in line:
                self.underruns += 1
            else:
                self.last_error = line[:200]
                print(f'player: {self.last_error}', flush=True)


def receive(listener, queue, lock, wake, state):
    """Accept clients and put what they send in the queue, until stopped."""
    client = None
    while not state['stopping']:
        watched = [listener] if client is None else [listener, client]
        try:
            ready, _, _ = select.select(watched, [], [], 0.5)
        except (OSError, ValueError):
            break
        if listener in ready:
            joined, address = listener.accept()
            if client is not None:
                client.close()
            client = joined
            with lock:
                queue.clear()
                state['client'] = address[0]
            print(f'client {address[0]} connected', flush=True)
            continue
        if client is not None and client in ready:
            try:
                data = client.recv(65536)
            except OSError:
                data = b''
            if data:
                with lock:
                    queue.add(data)
                wake.set()
            else:
                client.close()
                client = None
                with lock:
                    state['client'] = None
                    state['gone_at'] = monotonic()
                print('client gone', flush=True)
    if client is not None:
        client.close()


def player_command(args):
    if args.player:
        return shlex.split(args.player)
    command = ['aplay', '-q', '-t', 'raw', '-f', 'S16_LE', '-r', str(RATE),
               '-c', str(CHANNELS), '-B', str(int(args.buffer_ms * 1000))]
    if args.device:
        command += ['-D', args.device]
    return command


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0].strip())
    parser.add_argument('--port', type=int, default=9201)
    parser.add_argument('--device', default='',
                        help="aplay's -D: an output from `aplay -L`; default the Pi's own")
    parser.add_argument('--target-ms', type=float, default=120.0,
                        help='sound kept waiting here, against the network')
    parser.add_argument('--max-ms', type=float, default=1000.0,
                        help='more than this waiting is cut back to the target')
    parser.add_argument('--buffer-ms', type=float, default=100.0, help="aplay's own buffer")
    parser.add_argument('--player', default='',
                        help='a command to play raw sound from stdin instead of aplay '
                             '(for rehearsals)')
    args = parser.parse_args()

    state = {'stopping': False, 'client': None, 'gone_at': None}

    def stop(signum, frame):
        state['stopping'] = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    signal.signal(signal.SIGINT, stop)

    # The port first: a second copy, started while one runs, leaves at once.
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind(('', args.port))
    except OSError as error:
        listener.close()
        print(f'panel_player: port {args.port} is taken ({error}); '
              'another is probably running', flush=True)
        sys.exit(1)
    listener.listen(1)

    queue = SoundQueue(args.target_ms / 1000.0, args.max_ms / 1000.0)
    lock = threading.Lock()
    wake = threading.Event()
    player = Player(player_command(args))
    receiver = threading.Thread(target=receive, args=(listener, queue, lock, wake, state),
                                daemon=True)
    receiver.start()
    print(f'panel_player: port {args.port}, queue {args.target_ms:g} ms, '
          f'player {shlex.join(player.command)}', flush=True)

    next_status = monotonic() + STATUS_EVERY_S
    try:
        while not state['stopping']:
            with lock:
                piece = queue.take()
            now = monotonic()
            if piece is None:
                wake.wait(0.05)
                wake.clear()
                with lock:
                    idle = (state['client'] is None and state['gone_at'] is not None
                            and now - state['gone_at'] >= PLAYER_IDLE_S)
                if idle and player.running():
                    player.stop()
            elif player.running() or player.start(now):
                player.write(piece, now)
            # else: no player; the piece is let go, and starting is tried again

            if now >= next_status:
                with lock:
                    line = (f'STATUS client {state["client"] or "none"}, '
                            f'{queue.received / STATUS_EVERY_S / 1000:.0f} kB/s, '
                            f'{queue.status()}, ')
                    queue.reset_counts()
                line += (f'{player.underruns} underruns, '
                         f'player {"playing" if player.running() else "off"}')
                player.underruns = 0
                print(line, flush=True)
                next_status = now + STATUS_EVERY_S
    except BrokenPipeError:
        pass                        # the SSH session is gone: stop, as for SIGHUP
    finally:
        state['stopping'] = True
        player.stop()
        listener.close()


if __name__ == '__main__':
    main()
