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
to the firmware's protocol has to be made here too.

VIB <1-60000> (D-065) streams "VIB <low> <high> <mean> <n> <ms>" every 10 ms
for that long, then "VIB END <ms>", as the firmware does; `vibration` sets
the window it says, (low, high, mean) in mV. A restart stops the stream.

VIBREC <1-2000> (2026-11-10) waits that long, then says "VIBREC <n> <us> 0
<ms>", the readings as "VR <i> <hex>" lines of 32, and "VIBREC END <ms>",
as the firmware does; `recording` is the readings it says, in mV, over and
over. A VIB running meanwhile says no windows, and a VIBREC while one runs
is ignored.

IMU <1-60000> (D-067) streams "IMU <ax> <ay> <az> <gx> <gy> <gz> <ms>"
every 10 ms for that long, "IMUQ <w> <x> <y> <z> <sys> <gyro> <accel> 0
<read_us> <ms>" after every tenth, then "IMU END <ms>", as the firmware
does; `imu` is the sample it says, in the chip's counts, and `imu=None` a
board with no chip, which answers "IMU NONE <ms>". A VIBREC pauses it, and
a restart stops it.

The first IMU after a start sets the chip up, as the firmware does, and
says "IMUCAL LOADED <ms>" if the board keeps a calibration profile
(`stored_profile`, 22 bytes), which then becomes the chip's
(`imu_profile`), or "IMUCAL EMPTY <ms>". IMUCAL, IMUCAL SAVE and IMUCAL
CLEAR answer as the firmware's do.
"""
import os
import re
import threading
import time

LIGHT = re.compile(r'^LIGHT (\d{1,3})$')
REVERSE = re.compile(r'^MAGNET REVERSE (\d{1,4})$')
VIB = re.compile(r'^VIB (\d{1,5})$')
VIB_WINDOW_S = 0.01
VIB_READINGS = 20           # the firmware's readings in one window
VIBREC = re.compile(r'^VIBREC (\d{1,4})$')
VIBREC_PER_MS = 10          # the firmware's 10 kHz
VR_PER_LINE = 32
IMU = re.compile(r'^IMU (\d{1,5})$')
IMU_SLOW_EVERY = 10         # the firmware's IMUQ after every tenth sample
IMU_READ_US = 2700          # what the fake says a read took
IMUCAL_COMMANDS = ('IMUCAL', 'IMUCAL SAVE', 'IMUCAL CLEAR')


class FakeFlashlight:
    """An ESP32 running the flashlight firmware, on a pty; `silent` never answers."""

    def __init__(self, silent=False, door=False, imu=(10, -20, 30, 16, -32, 48)):
        self.master, slave = os.openpty()
        self.device = os.ttyname(slave)
        self._slave = slave
        self.silent = silent
        self.level = 0
        self.magnet = False
        self.reversed = False
        self.reversals = []         # every reverse's length, in ms
        self.door_open = door       # None: firmware from before the door
        self.vibration = (1560, 1620, 1590)   # a window: low, high, mean
        self._vib_until = None      # when the VIB running ends; None for none
        self._vib_lock = threading.Lock()
        self.recording = [1590, 1600, 1610]   # a VIBREC's readings, in mV
        self._recorder = None       # the thread saying a VIBREC, while it runs
        self.imu = imu              # a sample in counts; None: no chip
        self.imu_quaternion = (16384, 0, 0, 0)
        self.imu_calibration = (0, 3, 3)    # system, gyro, accel
        self._imu_until = None      # when the IMU running ends; None for none
        self._imu_count = 0
        self._imu_ready = False     # the chip set up since the last start
        self.imu_profile = bytes(range(22))    # the chip's own, as it runs
        self.stored_profile = None  # what the board keeps in its flash
        self._reverse_timer = None
        self.received = []          # every line it was sent, in order
        self.started = time.monotonic()
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._streamer = threading.Thread(target=self._stream, daemon=True)
        self._streamer.start()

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

    def _stream(self):
        """Every 10 ms, a VIB window and an IMU sample while each runs, then END."""
        while not self._stop:
            time.sleep(VIB_WINDOW_S)
            if self.recording_busy:
                continue
            with self._vib_lock:
                until = self._vib_until
                if until is not None and time.monotonic() >= until:
                    self._vib_until = None
                imu_until = self._imu_until
                if imu_until is not None and time.monotonic() >= imu_until:
                    self._imu_until = None
            if until is not None:
                if time.monotonic() < until:
                    low, high, mean = self.vibration
                    self._say(f'VIB {low} {high} {mean} {VIB_READINGS} {self._ms()}')
                else:
                    self._say(f'VIB END {self._ms()}')
            if imu_until is not None:
                if time.monotonic() < imu_until:
                    self._say_imu_sample()
                else:
                    self._say(f'IMU END {self._ms()}')

    def _say_imu_sample(self):
        sample = ' '.join(str(n) for n in self.imu)
        self._say(f'IMU {sample} {self._ms()}')
        self._imu_count += 1
        if self._imu_count % IMU_SLOW_EVERY == 0:
            w, x, y, z = self.imu_quaternion
            system, gyro, accel = self.imu_calibration
            self._say(f'IMUQ {w} {x} {y} {z} {system} {gyro} {accel} 0 '
                      f'{IMU_READ_US} {self._ms()}')

    def _set_imu_up(self):
        """Set the chip up if it is not, as the firmware does; False with no chip."""
        if self.imu is None:
            self._say(f'IMU NONE {self._ms()}')
            return False
        if not self._imu_ready:
            self._imu_ready = True
            if self.stored_profile is not None:
                self.imu_profile = self.stored_profile
                self._say(f'IMUCAL LOADED {self._ms()}')
            else:
                self._say(f'IMUCAL EMPTY {self._ms()}')
        return True

    def _calibration_command(self, line):
        if line == 'IMUCAL':
            if self.stored_profile is None:
                self._say(f'IMUCAL EMPTY {self._ms()}')
            else:
                self._say(f'IMUCAL STORED {self.stored_profile.hex().upper()} {self._ms()}')
        elif line == 'IMUCAL SAVE':
            if self._set_imu_up():
                self.stored_profile = bytes(self.imu_profile)
                system, gyro, accel = self.imu_calibration
                self._say(f'IMUCAL SAVED {self.stored_profile.hex().upper()} '
                          f'{system} {gyro} {accel} {self._ms()}')
        else:
            self.stored_profile = None
            self._say(f'IMUCAL CLEARED {self._ms()}')

    @property
    def imu_streaming(self):
        """Whether an IMU is running."""
        return self._imu_until is not None

    @property
    def recording_busy(self):
        """Whether a VIBREC is running."""
        return self._recorder is not None and self._recorder.is_alive()

    def _record(self, ms):
        """Wait `ms`, then say the readings as the firmware does."""
        end = time.monotonic() + ms / 1000.0
        while time.monotonic() < end:
            if self._stop:
                return
            time.sleep(0.005)
        n = ms * VIBREC_PER_MS
        readings = [self.recording[i % len(self.recording)] for i in range(n)]
        self._say(f'VIBREC {n} {(n - 1) * 100} 0 {self._ms()}')
        for i in range(0, n, VR_PER_LINE):
            if self._stop:
                return
            text = ''.join(f'{mv:03X}' for mv in readings[i:i + VR_PER_LINE])
            self._say(f'VR {i} {text}')
        self._say(f'VIBREC END {self._ms()}')

    @property
    def streaming(self):
        """Whether a VIB is running."""
        return self._vib_until is not None

    def reboot(self):
        """Restart as seen from outside: BOOT, then dark with the magnet off."""
        self.level = 0
        self._set_magnet(False)
        with self._vib_lock:
            self._vib_until = None  # a restarted board is not streaming
            self._imu_until = None
        self._imu_ready = False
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
                elif VIB.match(line) and 1 <= int(VIB.match(line).group(1)) <= 60000:
                    # A new VIB starts over.
                    with self._vib_lock:
                        self._vib_until = (time.monotonic()
                                           + int(VIB.match(line).group(1)) / 1000.0)
                elif (VIBREC.match(line)
                      and 1 <= int(VIBREC.match(line).group(1)) <= 2000
                      and not self.recording_busy):
                    self._recorder = threading.Thread(
                        target=self._record,
                        args=(int(VIBREC.match(line).group(1)),), daemon=True)
                    self._recorder.start()
                elif line in IMUCAL_COMMANDS:
                    self._calibration_command(line)
                elif IMU.match(line) and 1 <= int(IMU.match(line).group(1)) <= 60000:
                    if not self._set_imu_up():
                        continue
                    with self._vib_lock:
                        if self._imu_until is None:
                            self._imu_count = 0
                        self._imu_until = (time.monotonic()
                                           + int(IMU.match(line).group(1)) / 1000.0)

    def close(self):
        self._stop = True
        if self._reverse_timer is not None:
            self._reverse_timer.cancel()
        # The streamer must be gone before the pty is: a closed fd's number
        # is soon the next fake's, and a VIB line written to it then lands
        # in that fake's pty (2026-11-07, one test failed that way).
        self._streamer.join(timeout=1.0)
        if self._recorder is not None:
            self._recorder.join(timeout=1.0)
        for fd in (self._slave, self.master):
            try:
                os.close(fd)
            except OSError:
                pass
