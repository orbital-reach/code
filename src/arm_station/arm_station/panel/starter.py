"""Starting the control panel's program on its Pi, over SSH (D-048).

No rclpy, so it can be tested with a stand-in for ssh; `panel/node.py` uses
it. Until the panel boots itself and starts its own sender (D-040's plan:
the panel's key switch starts the station, not the other way round), the
station starts it. Whenever `panel_driver` cannot reach the panel's port it
pokes this, which runs

    ssh pi@<host> 'python3 -u - --port <port>' < scripts/panel_sender.py

and keeps that ssh running, as `arm_stack.sh` does `jetson_relay.py` for the
arm. Nothing of ours is installed on the Pi; it needs only this machine's
SSH key in the `pi` account, because BatchMode never stops to ask for a
password: without the key, ssh fails at once and the log says so.

**It only ever starts a sender when the port does not answer.** A sender
someone started by hand, or one the Pi starts itself one day, is simply
found, and this never runs. The sender takes its port before its pins, so
two started by mistake cannot spoil each other (`panel_sender.py`).

The ssh, and so the sender, stops with `panel_driver`: on 2026-10-24 the
sender was gone 1.6 s after its ssh was stopped. What the sender prints, and
why an ssh ended, go to `${TMPDIR:-/tmp}/arm_station_panel_pi.log`.

`panel_speaker` starts the Pi's half of the panel's speakers the same way
(D-060, `panel/speaker.py`): `what` names that program in the log, and
`remote_args` are its arguments in place of `--port <port>`.
"""

import os
from pathlib import Path
import subprocess
import time

# Between starts. A Pi 1 takes a few seconds to start Python and the
# sender; a Pi that is off, or has no key for us, is not hammered.
RESTART_S = 15.0

# A sender still not answering this long after its ssh started is stuck
# (a Pi 1 starting a sender takes seconds, not this), and is started again.
STUCK_S = 30.0


def pi_log_path() -> Path:
    return Path(os.environ.get('TMPDIR') or '/tmp') / 'arm_station_panel_pi.log'


class SenderStarter:
    """Starts the sender over ssh when poked, and keeps one running."""

    def __init__(self, host, user, port, script, say, log_path=None,
                 popen=subprocess.Popen, clock=time.monotonic,
                 what='the panel program', remote_args=None):
        self.host, self.user, self.port = host, user, port
        self.what = what
        self.remote_args = remote_args if remote_args is not None else f'--port {port}'
        self.script = Path(script)
        self._say = say
        self.log_path = Path(log_path) if log_path is not None else pi_log_path()
        self._popen = popen
        self._clock = clock
        self._child = None
        self._started_at = None
        self._last_reason = None

    def command(self) -> list:
        return ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
                '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=3',
                '-o', 'StrictHostKeyChecking=accept-new',
                f'{self.user}@{self.host}', f'python3 -u - {self.remote_args}']

    def poke(self) -> None:
        """The panel's port did not answer: start a sender, if it is time."""
        now = self._clock()
        if self._child is not None:
            code = self._child.poll()
            if code is None:
                if now - self._started_at < STUCK_S:
                    return                    # still starting
                self._say(f'{self.what} on {self.host} has not answered for '
                          f'{STUCK_S:g} s; starting it again')
                self.stop()
            else:
                reason = f'ssh ended ({code}): {self._last_line() or "no output"}'
                if reason != self._last_reason:
                    self._say(f'{self.what} on {self.host} stopped: {reason}')
                    self._last_reason = reason
                self._child = None
        if self._started_at is not None and now - self._started_at < RESTART_S:
            return
        self._start(now)

    def stop(self) -> None:
        """End the ssh, and with it the sender. Safe to call at any time."""
        child, self._child = self._child, None
        if child is None or child.poll() is not None:
            return
        child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()

    def _start(self, now) -> None:
        if self._started_at is None:
            self._say(f'starting {self.what} on {self.user}@{self.host} over ssh')
        self._started_at = now
        with open(self.script, 'rb') as script, open(self.log_path, 'ab') as log:
            self._child = self._popen(self.command(), stdin=script, stdout=log,
                                      stderr=subprocess.STDOUT)

    def _last_line(self) -> str:
        try:
            with open(self.log_path, 'rb') as log:
                log.seek(0, os.SEEK_END)
                log.seek(max(0, log.tell() - 2048))
                tail = log.read().decode('utf-8', 'replace')
        except OSError:
            return ''
        lines = [line.strip() for line in tail.splitlines() if line.strip()]
        return lines[-1][:200] if lines else ''
