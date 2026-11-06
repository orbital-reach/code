"""panel_speaker: the station's sound on the control panel Pi's speakers too (D-060).

    ros2 run arm_station panel_speaker --player-script scripts/panel_player.py

The `sound` node plays the music and the voice to this machine's default
output (D-033), and nothing here changes that. This takes a copy of what
that output plays, its monitor (`@DEFAULT_MONITOR@`, through GStreamer's
`gst-launch-1.0`), and sends it raw over TCP to `scripts/panel_player.py`
on the panel's Pi, which plays it on the speakers plugged in there. So the
sound comes out of both, and muting this machine's output silences only
this machine: the monitor is taken before the mute (measured 2026-11-05,
`docs/sound.md` s8). Whether it is taken before this machine's volume too
has not been measured.

No rclpy: it publishes nothing and owns no device. Where the Pi is comes
from panel.toml, beside the panel's own settings:

    host = "192.168.0.73"
    ssh_user = "pi"        # optional, as for the panel (D-048)

    [speaker]
    port = 9201            # optional; 9201
    device = ""            # optional: aplay's -D on the Pi; empty is its default

Without a [speaker] table there are no panel speakers: it says so and
exits, and run_station.sh does not start it. With ssh_user it starts the
Pi's half itself whenever the port does not answer, as panel_driver does
the panel's (`panel/starter.py`); without, the log says what to type.

It records only while connected: the capture starts on connecting and
stops when the link goes, so with no Pi this machine records nothing.
"""

import argparse
import os
from pathlib import Path
import select
import shlex
import signal
import socket
import subprocess
import sys
import time
import tomllib

from arm_station.panel import starter as panel_starter

DEFAULT_PORT = 9201
RATE = 48000
CHANNELS = 2
BYTES_PER_S = RATE * CHANNELS * 2

# Between attempts while the Pi cannot be reached, waited in steps so a stop
# is heard: kill_sim.sh gives 5 s before SIGKILL (as panel/link.py).
RETRY_S = 2.0
RETRY_STEP_S = 0.1
CONNECT_TIMEOUT_S = 2.0

# A Pi that takes no sound for this long has stopped playing it.
SEND_TIMEOUT_S = 2.0

# How often the log says how much sound went: about as many seconds of
# sound as of clock, while the station plays and the link holds.
REPORT_EVERY_S = 60.0

READ_BYTES = 4096
READ_WAIT_S = 0.5


def panel_path() -> Path:
    base = os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / 'panel.toml'


def pi_log_path() -> Path:
    return Path(os.environ.get('TMPDIR') or '/tmp') / 'arm_station_panel_speaker_pi.log'


def read_settings(path: Path):
    """(host, ssh_user or None, port, device) from panel.toml, or None where
    it has no [speaker]. Raises ValueError saying what is wrong."""
    try:
        data = tomllib.loads(path.read_text(encoding='utf-8'))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ValueError(f'{path} cannot be read: {error}') from error
    speaker = data.get('speaker')
    if speaker is None:
        return None
    if not isinstance(speaker, dict):
        raise ValueError(f'{path}: speaker must be a table, [speaker]')
    host = data.get('host')
    user = data.get('ssh_user')
    port = speaker.get('port', DEFAULT_PORT)
    device = speaker.get('device', '')
    if not isinstance(host, str) or not host.strip():
        raise ValueError(f'{path}: host = "<the panel Pi\'s address>" is missing')
    if user is not None and (not isinstance(user, str) or not user.strip()):
        raise ValueError(f'{path}: ssh_user must be an account name, like "pi"')
    if not isinstance(port, int) or isinstance(port, bool) or not 0 < port < 65536:
        raise ValueError(f'{path}: [speaker] port must be a number, 1-65535')
    if not isinstance(device, str):
        raise ValueError(f'{path}: [speaker] device must be text, like "plughw:CARD=Speaker"')
    return host.strip(), user.strip() if user is not None else None, port, device.strip()


def capture_command() -> list:
    """GStreamer, writing what this machine's default output plays, raw, to stdout."""
    return ['gst-launch-1.0', '-q', 'pulsesrc', 'device=@DEFAULT_MONITOR@',
            'client-name="Arm station: panel speaker"', '!',
            f'audio/x-raw,format=S16LE,rate={RATE},channels={CHANNELS}', '!',
            'fdsink', 'fd=1']


def player_args(port, device) -> str:
    """panel_player.py's arguments, as the Pi's shell will read them."""
    args = f'--port {port}'
    if device:
        args += f' --device {shlex.quote(device)}'
    return args


def stream(host, port, capture, say, keep_going, on_retry=None,
           sleep=time.sleep, clock=time.monotonic):
    """Until keep_going() is false: connect to the Pi's panel_player.py and,
    while connected, send it what the `capture` command writes to stdout.

    `on_retry` is called after every attempt that failed, before the wait:
    where the station starts the Pi's half itself.
    """
    said_offline = False
    while keep_going():
        try:
            sock = socket.create_connection((host, port), timeout=CONNECT_TIMEOUT_S)
        except OSError as error:
            if not said_offline:
                say(f'panel speaker at {host}:{port}: not reachable ({error})')
                said_offline = True
            if on_retry is not None and keep_going():
                on_retry()
            _wait(RETRY_S, keep_going, sleep)
            continue
        said_offline = False
        say(f'panel speaker at {host}:{port}: connected')
        why = _send(sock, capture, say, keep_going, clock)
        say(f'panel speaker at {host}:{port}: {why}')
        if keep_going():
            _wait(RETRY_S, keep_going, sleep)


def _send(sock, capture, say, keep_going, clock) -> str:
    """Send the capture's output down `sock` until one of them ends. Says why."""
    sock.settimeout(SEND_TIMEOUT_S)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    try:
        proc = subprocess.Popen(capture, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    except OSError as error:
        sock.close()
        return f'cannot record this machine\'s sound ({error})'
    since = clock()
    sent = 0
    try:
        while keep_going():
            ready, _, _ = select.select([proc.stdout], [], [], READ_WAIT_S)
            if ready:
                piece = os.read(proc.stdout.fileno(), READ_BYTES)
                if not piece:
                    return f'the recording ended ({proc.wait()})'
                try:
                    sock.sendall(piece)
                except OSError as error:
                    return f'gone ({error or type(error).__name__})'
                sent += len(piece)
            now = clock()
            if now - since >= REPORT_EVERY_S:
                say(f'sent {sent / BYTES_PER_S:.1f} s of sound in {now - since:.1f} s')
                since, sent = now, 0
        return 'stopped'
    finally:
        sock.close()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def _wait(seconds, keep_going, sleep):
    waited = 0.0
    while waited < seconds and keep_going():
        sleep(RETRY_STEP_S)
        waited += RETRY_STEP_S


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0].strip())
    parser.add_argument('--player-script', default='',
                        help="scripts/panel_player.py, started on the Pi over ssh "
                             "where panel.toml has ssh_user")
    args = parser.parse_args(argv)

    def say(text):
        print(time.strftime('%H:%M:%S ') + text, flush=True)

    path = panel_path()
    if not path.exists():
        say(f'panel_speaker: no {path}, so no control panel on this machine')
        return 0
    try:
        settings = read_settings(path)
    except ValueError as error:
        say(f'panel_speaker: {error}')
        return 1
    if settings is None:
        say(f'panel_speaker: {path} has no [speaker], so no panel speakers')
        return 0
    host, ssh_user, port, device = settings

    # A signal only asks the loop to stop, as panel_driver's does.
    stopping = []
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, lambda got, frame: stopping.append(got))

    remote = player_args(port, device)
    starter = None
    script = args.player_script
    if ssh_user and script and Path(script).is_file():
        starter = panel_starter.SenderStarter(
            host, ssh_user, port, script, say, log_path=pi_log_path(),
            what="the panel's speaker program", remote_args=remote)
        say(f'will start {script} on {ssh_user}@{host} when its port does not '
            f'answer; its output: {starter.log_path}')
    else:
        say(f'the Pi\'s half is started by hand: ssh {ssh_user or "pi"}@{host} '
            f'\'python3 -u - {remote}\' < scripts/panel_player.py')
    say(f'sending this machine\'s sound to the panel speaker at {host}:{port}')
    try:
        stream(host, port, capture_command(), say, keep_going=lambda: not stopping,
               on_retry=starter.poke if starter is not None else None)
    finally:
        if starter is not None:
            starter.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
