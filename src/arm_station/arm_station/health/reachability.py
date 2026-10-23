"""Whether each device answers a ping, checked from a thread (D-046).

Pings only, never a TCP connection. The arm's relay takes one client, so a
probe that connected would hold the arm's serial port and lock the station
out of it (docs/mycobot-hardware.md, "What the vendor's relay does": listen(1)).
An ICMP echo never reaches the relay.

The pings run on their own thread so a silent device (up to PING_TIMEOUT_S
for each try) cannot hold up the supervisor's tick, which is what keeps
readiness being published on time.

What a silent ping MEANS is decided in assessment.py, not here.
"""

import subprocess
import threading

PING_PERIOD_S = 5.0
PING_TIMEOUT_S = 1.0


def answers(host: str) -> bool:
    """One ICMP echo. True if the host answered it in time."""
    try:
        done = subprocess.run(
            ['ping', '-c', '1', '-W', str(int(PING_TIMEOUT_S)), host],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=PING_TIMEOUT_S + 2)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


class Reachability:
    """Pings each target every period, and keeps the latest answer for each.

    Until a target has been pinged once it is absent from snapshot(), which
    the assessment reads as "not checked yet" rather than "silent".
    """

    def __init__(self, targets: dict, ping=answers, period_s=PING_PERIOD_S):
        self._targets = dict(targets)
        self._ping = ping
        self._period_s = period_s
        self._lock = threading.Lock()
        self._results: dict[str, bool] = {}
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run,
                                        name='device-ping', daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._results)

    def _run(self) -> None:
        while True:
            for name, host in self._targets.items():
                answered = self._ping(host)
                with self._lock:
                    self._results[name] = answered
            if self._stop.wait(self._period_s):
                return
