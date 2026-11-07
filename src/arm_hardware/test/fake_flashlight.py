"""
A stand-in for the flashlight's ESP32 on a pseudo-terminal (firmware/flashlight).

It speaks the firmware's protocol - LIGHT <0-255>, MAGNET ON, MAGNET OFF,
MAGNET REVERSE <1-5000>, STATE and DOOR in; "LIGHT <n> <ms>", "MAGNET
ON|OFF|REVERSE <ms>" and "DOOR OPEN|CLOSED <ms>" out, STATE getting all
three, a reverse ending by itself with "MAGNET OFF <ms>", and the door said
at each change (D-061); anything else ignored - so flashlight_relay and
flashlight_driver can be tested with no board. `device` is the path to open.
`door=None` is a board whose firmware has no door: it says nothing about one.

It is a model of firmware/flashlight/src/main.cpp, not that code: a change
to the firmware's protocol has to be made here too. VIB, the vibration
sensor's trial command (docs/flashlight.md s11), is not modelled: the relay
never sends it.
"""
import os
import re
import threading
import time

LIGHT = re.compile(r'^LIGHT (\d{1,3})$')
REVERSE = re.compile(r'^MAGNET REVERSE (\d{1,4})$')


class FakeFlashlight:
    """An ESP32 running the flashlight firmware, on a pty; `silent` never answers."""

    def __init__(self, silent=False, door=False):
        self.master, slave = os.openpty()
        self.device = os.ttyname(slave)
        self._slave = slave
        self.silent = silent
        self.level = 0
        self.magnet = False
        self.reversed = False
        self.reversals = []         # every reverse's length, in ms
        self.door_open = door       # None: firmware from before the door
        self._reverse_timer = None
        self.received = []          # every line it was sent, in order
        self.started = time.monotonic()
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _say(self, text):
        try:
            os.write(self.master, (text + '\r\n').encode('ascii'))
        except OSError:
            pass                    # closed while answering: nobody to hear

    def _ms(self):
        return int((time.monotonic() - self.started) * 1000)

    def report(self):
        self._say(f'LIGHT {self.level} {self._ms()}')

    def report_magnet(self):
        word = 'REVERSE' if self.reversed else 'ON' if self.magnet else 'OFF'
        self._say(f'MAGNET {word} {self._ms()}')

    def report_door(self):
        if self.door_open is not None:
            word = 'OPEN' if self.door_open else 'CLOSED'
            self._say(f'DOOR {word} {self._ms()}')

    def set_door(self, door_open, say=True):
        """Move the door; the firmware says so unasked, unless `say` is False."""
        self.door_open = door_open
        if say:
            self.report_door()

    def _set_magnet(self, on, reverse_ms=None):
        if self._reverse_timer is not None:
            self._reverse_timer.cancel()
            self._reverse_timer = None
        self.magnet, self.reversed = on, reverse_ms is not None
        if reverse_ms is not None:
            self.reversals.append(reverse_ms)
            self._reverse_timer = threading.Timer(reverse_ms / 1000.0,
                                                  self._end_reverse)
            self._reverse_timer.daemon = True
            self._reverse_timer.start()

    def _end_reverse(self):
        self.magnet, self.reversed = False, False
        self._reverse_timer = None
        self.report_magnet()

    def reboot(self):
        """Restart as seen from outside: BOOT, then dark with the magnet off."""
        self.level = 0
        self._set_magnet(False)
        self.started = time.monotonic()
        self._say('FLASHLIGHT BOOT')
        self.report()
        self.report_magnet()
        self.report_door()

    def _run(self):
        pending = b''
        while not self._stop:
            try:
                pending += os.read(self.master, 64)
            except OSError:
                return
            while b'\n' in pending:
                raw, pending = pending.split(b'\n', 1)
                line = raw.decode('ascii', 'replace').strip()
                self.received.append(line)
                if self.silent:
                    continue
                match = LIGHT.match(line)
                if match and int(match.group(1)) <= 255:
                    self.level = int(match.group(1))
                    self.report()
                elif line in ('MAGNET ON', 'MAGNET OFF'):
                    self._set_magnet(line == 'MAGNET ON')
                    self.report_magnet()
                elif (REVERSE.match(line)
                      and 1 <= int(REVERSE.match(line).group(1)) <= 5000):
                    # Powered, as ON is, until the board's own clock ends it.
                    self._set_magnet(True, int(REVERSE.match(line).group(1)))
                    self.report_magnet()
                elif line == 'STATE':
                    self.report()
                    self.report_magnet()
                    self.report_door()
                elif line == 'DOOR':
                    self.report_door()

    def close(self):
        self._stop = True
        if self._reverse_timer is not None:
            self._reverse_timer.cancel()
        for fd in (self._slave, self.master):
            try:
                os.close(fd)
            except OSError:
                pass
