"""
A stand-in for the magnet's ESP32 on a pseudo-terminal (firmware/magnet).

It speaks the firmware's protocol - ON, OFF and STATE in; "MAGNET ON <ms>"
or "MAGNET OFF <ms>" out; anything else ignored - so magnet_relay and
magnet_driver can be tested with no board. `device` is the path to open.

It is a model of firmware/magnet/src/main.cpp, not that code: a change to
the firmware's protocol has to be made here too.
"""
import os
import threading
import time


class FakeEsp32:
    """An ESP32 running the magnet firmware, on a pty; `silent` never answers."""

    def __init__(self, silent=False):
        self.master, slave = os.openpty()
        self.device = os.ttyname(slave)
        self._slave = slave
        self.silent = silent
        self.on = False
        self.received = []          # every line it was sent, in order
        self.started = time.monotonic()
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _say(self, text):
        os.write(self.master, (text + '\r\n').encode('ascii'))

    def report(self):
        ms = int((time.monotonic() - self.started) * 1000)
        self._say(f'MAGNET {"ON" if self.on else "OFF"} {ms}')

    def reboot(self):
        """Restart as seen from outside: BOOT, then OFF."""
        self.on = False
        self.started = time.monotonic()
        self._say('MAGNET BOOT')
        self.report()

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
                if line == 'ON':
                    self.on = True
                elif line == 'OFF':
                    self.on = False
                elif line != 'STATE':
                    continue
                self.report()

    def close(self):
        self._stop = True
        for fd in (self._slave, self.master):
            try:
                os.close(fd)
            except OSError:
                pass
