"""
A stand-in for the flashlight's ESP32 on a pseudo-terminal (firmware/flashlight).

It speaks the firmware's protocol - LIGHT <0-255> and STATE in; "LIGHT <n>
<ms>" out; anything else ignored - so flashlight_relay and flashlight_driver
can be tested with no board. `device` is the path to open.

It is a model of firmware/flashlight/src/main.cpp, not that code: a change
to the firmware's protocol has to be made here too.
"""
import os
import re
import threading
import time

LIGHT = re.compile(r'^LIGHT (\d{1,3})$')


class FakeFlashlight:
    """An ESP32 running the flashlight firmware, on a pty; `silent` never answers."""

    def __init__(self, silent=False):
        self.master, slave = os.openpty()
        self.device = os.ttyname(slave)
        self._slave = slave
        self.silent = silent
        self.level = 0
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

    def report(self):
        ms = int((time.monotonic() - self.started) * 1000)
        self._say(f'LIGHT {self.level} {ms}')

    def reboot(self):
        """Restart as seen from outside: BOOT, then dark."""
        self.level = 0
        self.started = time.monotonic()
        self._say('FLASHLIGHT BOOT')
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
                match = LIGHT.match(line)
                if match and int(match.group(1)) <= 255:
                    self.level = int(match.group(1))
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
