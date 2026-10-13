"""Keep the strips matching the scene the station last asked for.

The lights node's logic, without ROS: test_lights.py drives it with a fake
ESP32. One step() checks the ESP32 is there, then sends only what differs
from what it last got through.

The ESP32 restarting is the case this exists for. The decoder holds the last
frame while the ESP32 is gone, but the ESP32 comes back at its power-up dim
white (docs/led-strips/README.md), so after a restart, or any spell when it
did not answer, nothing it was sent before can be assumed and the whole
scene goes again.
"""

import threading

from arm_station.lights import plan
from arm_station.lights.settings import LightSettings

# One missed reply is not an ESP32 that has gone. On 2026-10-12 a single
# uptime check went unanswered while another program was polling the same
# ESP32, and treating it as OFFLINE resent the whole scene for nothing. Two
# in a row, about ten seconds apart, is gone.
MISSES_BEFORE_OFFLINE = 2


class Lights:

    def __init__(self, settings: LightSettings, esp32, log=None):
        self.settings = settings
        self.esp32 = esp32
        self._log = log or (lambda text: None)
        self._lock = threading.Lock()
        self._wanted: list[plan.StripTarget] | None = None
        self._sent: dict[int, plan.StripTarget] = {}
        self._uptime: float | None = None
        self._misses = 0

    def want(self, requests) -> list[str]:
        """Take a new scene; step() sends it. Returns what was ignored."""
        targets, problems = plan.targets(requests, self.settings)
        with self._lock:
            self._wanted = targets
        return problems

    def step(self) -> str:
        """Check the ESP32, send what changed. Returns ONLINE or OFFLINE."""
        uptime = self.esp32.uptime()
        if uptime is None:
            self._misses += 1
            if self._uptime is not None and self._misses < MISSES_BEFORE_OFFLINE:
                self._log('the LED ESP32 missed one check; trying again next time')
                return plan.ONLINE
            if self._uptime is not None:
                self._log('the LED ESP32 stopped answering')
            self._forget()
            return plan.OFFLINE
        self._misses = 0
        if self._uptime is not None and uptime < self._uptime:
            self._log(f'the LED ESP32 restarted (uptime {self._uptime:.0f} s -> '
                      f'{uptime:.0f} s); sending the whole scene again')
            self._sent.clear()
        self._uptime = uptime

        with self._lock:
            wanted = self._wanted
        if wanted is None:
            # Nothing asked for yet: leave the strips as the ESP32 has them.
            return plan.ONLINE
        for target in wanted:
            sent = self._sent.get(target.output)
            for path in plan.calls(target, sent, self.settings.transition_s):
                # Once more before giving up, for the same reason as above.
                if not (self.esp32.post(path) or self.esp32.post(path)):
                    self._log(f'the LED ESP32 did not take {path}')
                    self._forget()
                    return plan.OFFLINE
            self._sent[target.output] = plan.sent_after(target, sent)
        return plan.ONLINE

    def forget(self) -> None:
        """Assume nothing about the ESP32: after its plug was switched, it is
        booting or gone, so a missed reply is OFFLINE, not one blip, and
        whatever it held before is resent once it answers."""
        self._forget()
        self._misses = 0

    def _forget(self) -> None:
        self._sent.clear()
        self._uptime = None
