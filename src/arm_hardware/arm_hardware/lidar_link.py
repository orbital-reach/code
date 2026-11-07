"""
The lidar's serial port on the arm's Jetson, as a pseudo-terminal here.

Since 2026-11-06 the lidar is plugged into the USB hub on the arm's Jetson
(docs/lidar.md s18). The Jetson has no ROS, so the driver, rplidar_c1, runs
on the station, and it opens a serial port by its path. So this makes a pty,
runs lidar_relay on the Jetson over ssh, and passes bytes between the two.
The driver opens `link.path` as it would /dev/ttyUSB0 and cannot tell; its
protocol code is the same that read the lidar on the camera Pi.

    rplidar_c1 <-> pty <-> JetsonLink <-> ssh <-> lidar_relay <-> the lidar's port

THE PTY IS RAW FROM THE START. A new pty echoes what it is sent, and an
echoed byte here goes back to the lidar as a request. So it is made raw
before anything passes, and this end holds the driver's side open too: the
setting then lasts, and the pty does not hang up between the driver's
sessions, which each open and close it.

THE LINK RETRIES; THE DRIVER DOES NOT KNOW. While the arm is off the Jetson
is too, and ssh fails; the relay is started again every RETRY_S. A reason is
logged once, not at every retry, as the flashlight's driver does. Bytes the
driver sends while there is no link are dropped, and so is anything the
driver is too slow to take (counted in `dropped`): a lost byte costs the
parser a resync, never a wrong revolution (rplidar_c1's ScanParser).

No ROS here, so the tests drive it with the relay running locally against a
fake lidar.
"""
import os
import select
import subprocess
import threading
import tty

from arm_hardware import lidar_relay, magnet_driver

# After the relay stops by itself, before it is started again. The magnet's
# and the flashlight's drivers wait the same.
RETRY_S = 5.0
CHUNK = 4096
# How long a full pty may hold up the bytes from the Jetson before they are
# dropped. ESTIMATED: the driver reads within 0.2 s whenever it is running.
FULL_WAIT_S = 0.5
READY = 'LIDAR RELAY READY'


def relay_argv(user, host, device='auto'):
    """Return the ssh command that runs lidar_relay on the Jetson."""
    return magnet_driver.jetson_argv(user, host, device, relay=lidar_relay)


class JetsonLink:
    """A pty whose other end is the lidar's port on the Jetson."""

    def __init__(self, argv, log, retry_s=RETRY_S):
        """Make the pty; start nothing yet. `log(level, text)` takes lines."""
        self.argv = argv
        self.log = log
        self.retry_s = retry_s
        self.master, self._slave = os.openpty()
        tty.setraw(self._slave)
        os.set_blocking(self.master, False)
        self.path = os.ttyname(self._slave)
        self.proc = None
        self.dropped = 0
        # Set the first time a relay says READY, and never cleared: the
        # driver is started on it (lidar_remote), so a lidar whose arm is
        # off logs the link's reason once, not the driver's every 30 s.
        self.ready = threading.Event()
        self.stopping = threading.Event()
        self._lock = threading.Lock()
        self._last_problem = None
        self._keeper = threading.Thread(target=self._keep, daemon=True)
        self._pump = threading.Thread(target=self._from_driver, daemon=True)

    def start(self):
        """Start the relay, and keep it running, in the background."""
        self._pump.start()
        self._keeper.start()

    def _problem(self, text):
        """Log a reason the link is down, unless it is the last one again."""
        if text != self._last_problem:
            self._last_problem = text
            self.log('warn', text)

    def _keep(self):
        """Run the relay; when it stops, wait RETRY_S and run it again."""
        while True:
            with self._lock:
                if self.stopping.is_set():
                    return
                try:
                    # ssh in a session of its own: a signal to the whole
                    # group (Ctrl-C, timeout(1), a teardown) ended it before
                    # the driver's STOP had crossed (seen 2026-11-07; the
                    # relay's own STOP covered it). It still goes with this
                    # process, however that ends: its stdin closes then.
                    proc = subprocess.Popen(
                        self.argv, stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        bufsize=0, start_new_session=True)
                except OSError as e:
                    proc = None
                    self._problem('could not start the lidar relay: %s' % e)
                self.proc = proc
            if proc is not None:
                self._serve(proc)
            if self.stopping.wait(self.retry_s):
                return

    def _serve(self, proc):
        """Pass the relay's bytes to the driver until it ends; then say why."""
        said = {'ready': False}
        errors = threading.Thread(target=self._read_errors,
                                  args=(proc, said), daemon=True)
        errors.start()
        out = proc.stdout.fileno()
        while True:
            try:
                data = os.read(out, CHUNK)
            except OSError:
                data = b''
            if not data:
                break
            self._to_driver(data)
        code = proc.wait()
        errors.join(timeout=2.0)
        with self._lock:
            self.proc = None
        if self.stopping.is_set():
            return
        if said['ready']:
            self._last_problem = None
            self._problem('lost the lidar relay on the Jetson (exit %s); '
                          'trying again every %.0f s' % (code, self.retry_s))
        elif not said.get('reason'):
            self._problem('the lidar relay ended before it was ready '
                          '(exit %s)' % code)

    def _read_errors(self, proc, said):
        """Log the relay's stderr: its own lines, and ssh's."""
        for raw in proc.stderr:
            line = raw.decode('utf-8', 'replace').strip()
            if not line:
                continue
            if line.startswith(READY):
                said['ready'] = True
                self._last_problem = None
                self.log('info', 'jetson: ' + line)
                self.ready.set()
            else:
                said['reason'] = line
                self._problem('jetson: ' + line)

    def _to_driver(self, data):
        """Write the lidar's bytes into the pty; drop what will not fit."""
        waited = False
        while data:
            try:
                data = data[os.write(self.master, data):]
            except BlockingIOError:
                if waited:
                    self.dropped += len(data)
                    return
                select.select([], [self.master], [], FULL_WAIT_S)
                waited = True
            except OSError:
                self.dropped += len(data)
                return

    def _from_driver(self):
        """Pass the driver's requests to the relay, or drop them if none."""
        while not self.stopping.is_set():
            ready, _, _ = select.select([self.master], [], [], 0.2)
            if not ready:
                continue
            try:
                data = os.read(self.master, CHUNK)
            except BlockingIOError:
                continue
            except OSError:
                if self.stopping.wait(0.1):
                    return
                continue
            proc = self.proc
            if proc is None:
                continue
            try:
                fd = proc.stdin.fileno()
                while data:
                    data = data[os.write(fd, data):]
            except (OSError, ValueError):
                pass

    def stop(self, wait_s=5.0):
        """Close the relay's stdin, which sends the lidar STOP; then wait."""
        with self._lock:
            self.stopping.set()
            proc = self.proc
        if proc is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=wait_s)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        for thread, timeout in ((self._keeper, wait_s), (self._pump, 1.0)):
            if thread.is_alive():
                thread.join(timeout=timeout)
        for fd in (self.master, self._slave):
            try:
                os.close(fd)
            except OSError:
                pass
