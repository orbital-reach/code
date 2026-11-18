"""What panel_driver sends the panel's Pi for its lights (D-071).

No rclpy and no sockets, like `wiring.py`: `panel/node.py` feeds this what
the GUI publishes and what the panel reads, and sends what `take()` gives
down the same connection the readings come up.

**The GUI decides the lights while it runs** (`panel/startup.py`, on
/station/panel/lights). **Before it is up, and after it has gone, the
driver decides alone**, from the panel's own switches (`startup.boot_lights`):
A on, since this machine is up; a switch's light blinking while it is on and
waiting for the station; A blinking once switch 1 has been turned off, the
computer on its way down.

A line goes on every change, and at least every RESEND_S whatever: the Pi
treats a station quiet for longer than its own limit as gone, and goes back
to its own pattern (scripts/panel_sender.py).
"""

import threading

from arm_station.panel import startup
from arm_station.panel import wiring as panel_wiring

# At least twice a second (control-panel.md s6, the SHOW line's rate).
RESEND_S = 0.5

WORDS = {code: word for word, code in startup.PATTERN_CODES.items()}


def from_message(names, codes) -> dict:
    """A PanelLights message's two lists as name -> pattern word."""
    return {str(n): WORDS.get(int(c), startup.OFF) for n, c in zip(names, codes)}


class LightsOut:
    """The lights the Pi should show, as LIGHTS lines, when they are due.

    Fed from two threads (ROS's, with the GUI's lights; the link's, with the
    panel's lines), so every call takes the lock.
    """

    def __init__(self, wiring, buttons_index: dict):
        self.wiring = wiring
        self._index = dict(buttons_index)
        self._lock = threading.Lock()
        self._gui = None
        self._switches = {}
        self._was_on = False
        self._stopping = False
        self._sent = None
        self._sent_at = None

    def gui_lights(self, lights) -> None:
        """The GUI's lights, name -> pattern; None once it has gone."""
        with self._lock:
            self._gui = dict(lights) if lights is not None else None

    @property
    def gui_running(self) -> bool:
        with self._lock:
            return self._gui is not None

    def panel_buttons(self, buttons) -> None:
        """One message's buttons from the panel: where the switches are."""
        def down(name):
            i = self._index.get(name)
            return i is not None and i < len(buttons) and bool(buttons[i])

        with self._lock:
            self._switches = {s.number: down(s.name) for s in startup.SWITCHES
                              if s.name in self._index}
            power = self._switches.get(startup.POWER)
            if power:
                self._was_on, self._stopping = True, False
            elif power is False and self._was_on:
                self._stopping = True

    def restart(self) -> None:
        """A new connection: send at once."""
        with self._lock:
            self._sent = None

    def lights(self) -> dict:
        with self._lock:
            if self._gui is not None:
                return dict(self._gui)
            return startup.boot_lights(self._switches, host_stopping=self._stopping)

    def take(self, now: float) -> bytes:
        """The line to send now, or b'' when the last one still stands."""
        line = panel_wiring.lights_line(self.wiring, self.lights())
        with self._lock:
            due = (line != self._sent or self._sent_at is None
                   or now - self._sent_at >= RESEND_S)
            if not due:
                return b''
            self._sent, self._sent_at = line, now
        return line.encode('ascii')
