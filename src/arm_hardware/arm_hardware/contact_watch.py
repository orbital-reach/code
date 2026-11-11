"""
Watch the relay's servo-bus stream for the arm pushing on something.

scripts/jetson_relay.py passes the servo bus on at port 9001 (D-036). This
reads it on a thread of its own - never the thread that owns the arm's
socket, which pymycobot does not share - feeds contact_detector, and queues
what changed for mycobot_bridge to publish from its executor. A stream that
drops is retried for as long as the bridge runs, with a fresh detector each
time, so a streak from before a gap cannot finish after it.

No ROS in here, so it is tested against a socket and a recording.
"""
import collections
import socket
import threading
import time

from arm_hardware.contact_detector import ContactDetector

BUS_PORT = 9001
CONNECT_TIMEOUT_S = 3.0
# Between attempts while the stream is not there: an older relay without a
# bus port, or one still starting.
RETRY_S = 5.0
RECV_BYTES = 65536

Event = collections.namedtuple('Event', 'kind change measured')
CONNECTED = 'connected'
LOST = 'lost'
CHANGE = 'change'


class BusWatcher:
    """A thread that turns the bus stream into a queue of Events."""

    def __init__(self, host, port=BUS_PORT, log=None,
                 make_detector=ContactDetector,
                 connect=socket.create_connection, warn=None):
        """
        Start watching (host, port).

        log(text) is told what happens; warn(text), log unless given, a
        joint that has gone unreadable or come back (D-066).
        """
        self.address = (host, port)
        self.log = log or (lambda _text: None)
        self.warn = warn or self.log
        self.make_detector = make_detector
        self.connect = connect
        self.events = collections.deque()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True,
                                       name='contact-watch')
        self.thread.start()

    def take(self):
        """Every Event since the last call, oldest first."""
        out = []
        while self.events:
            out.append(self.events.popleft())
        return out

    def close(self, wait_s=None):
        """
        Stop the thread; wait_s waits that long for it to exit.

        It exits within about a second, or a connect's timeout if one is
        under way.
        """
        self.stop.set()
        if wait_s is not None:
            self.thread.join(wait_s)

    def _run(self):
        complained = False
        while not self.stop.is_set():
            try:
                sock = self.connect(self.address, timeout=CONNECT_TIMEOUT_S)
            except OSError as exc:
                if not complained:
                    self.log('no servo-bus stream at %s:%d (%s); contact '
                             'detection is OFF until it appears. A relay '
                             'from before D-036 has none.'
                             % (self.address + (exc,)))
                    complained = True
                self.stop.wait(RETRY_S)
                continue
            complained = False
            try:
                self._watch(sock)
            finally:
                sock.close()

    def _watch(self, sock):
        detector = self.make_detector()
        sock.settimeout(1.0)
        self.events.append(Event(CONNECTED, None, None))
        self.log('servo-bus stream at %s:%d: contact detection is on'
                 % self.address)
        while not self.stop.is_set():
            try:
                data = sock.recv(RECV_BYTES)
            except socket.timeout:
                continue
            except OSError:
                data = b''
            if not data:
                self.events.append(Event(LOST, None, None))
                self.log('the servo-bus stream ended; contact detection is '
                         'OFF until it is back')
                return
            ms = time.monotonic() * 1000.0
            for change in detector.feed(ms, data):
                self.events.append(
                    Event(CHANGE, change, detector.measured_degrees()))
            for note in detector.take_notes():
                self.warn(note)
