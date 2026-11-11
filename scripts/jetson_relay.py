#!/usr/bin/env python3
"""
Start Elephant's own TCP passthrough on the arm's Jetson, writing nothing.

This file lives in THIS repository and is never copied onto the robot. It is
piped in over SSH, runs in memory, and is gone the moment the SSH session
ends:

    ssh er@$MYCOBOT_HOST '/usr/bin/python3 -' < scripts/jetson_relay.py

Ctrl-C, and the Jetson is byte-identical to five seconds earlier. Nothing is
created, nothing is edited, nothing is enabled, and the vendor's own desktop
demos can reach the arm again immediately. That is the whole point of running
it this way - see section 1 of docs/mycobot-hardware.md, which is the rule
this file exists to obey.

WHY NO EDIT TO THE VENDOR'S FILE IS NEEDED
------------------------------------------
`~/pymycobot/demo/Server_280.py` ships on the arm's image and is the
passthrough: it accepts one TCP client and copies bytes to and from the servo
bus. Two of its defaults are wrong for this machine - it opens `/dev/ttyAMA0`,
which is a Raspberry Pi's serial device and does not exist here, and it
derives its bind address from `wlan0`, which on this arm is a Wi-Fi access
point, so it would be unreachable from the Ethernet switch.

Both of those live ONLY inside its `if __name__ == "__main__":` block, which
does not run on import. The class itself takes every value as an argument:

    def __init__(self, host, port, serial_num="/dev/ttyAMA0", baud=1000000)

and the module is inert on import - ten imports, a docstring, one constant,
one function, the class, and the guard. So we import their code and construct
it with the right arguments.

THE ONE METHOD THAT IS REPLACED: read()
---------------------------------------
Their protocol handling was used verbatim at first, so that a failure would
point at our wiring rather than our framing. On 2026-10-01 their framing
turned out to be the failure. Measured with scripts/mycobot_raw_serial.py, no
relay in the path, the board answered 200 of 200 get_angles requests in 7 to
10 ms - while through their relay a little over half of them came back empty.
Their read() loses replies in two ways on this arm:

  1. This serial port also carries the servo bus. Before each get_angles
     reply, about 140 bytes of servo traffic arrive (`ff ff ...` packets).
     When the last byte before the reply is itself 0xfe - servo 6's checksum,
     which flickers with the arm's sensor readings - the stream reads
     `fe fe fe 0e 20 ...`. Their parser takes the first two fe as the header,
     reads the third as a SIGNED length of -2, and ignores everything after
     it until its 0.5 s wait runs out. How often depends on the pose: about
     half the time at the afternoon pose of 2026-10-01, which is presumably
     why reads had seemed reliable that morning, at another pose.
  2. It throws away any frame equal to the command it sent, assuming the
     line echoes. This one does not echo - not once in 245 requests - and the
     board's acknowledgement of refresh mode 1 is byte for byte the command,
     so that answer was discarded every time.

with_strict_reads() replaces read() in a subclass - their file is untouched -
with one that takes the first complete frame whose opcode matches the command,
reading the length unsigned and requiring the closing 0xfa where the length
says it is. Its write() also drops stale input before sending, so a reply
cannot be a leftover from the previous command. `--vendor-parser` restores
theirs, for comparison.

The constructor BLOCKS. It binds, listens, opens the serial port and then
calls self.connect(), an infinite accept loop. There is no run() to call and
it never returns.

THE ONE THING THAT DOES WRITE, AND HOW IT IS STOPPED
----------------------------------------------------
Elephant's `get_logger` installs a rotating FILE handler on a RELATIVE path:

    save = logging.handlers.RotatingFileHandler("server.log", maxBytes=10485760, backupCount=1)

It is opened when `MycobotServer.__init__` runs, so simply starting their
relay appends to `server.log` in the process's working directory - on this arm,
`/home/er/server.log`, which their own earlier runs already created. It then
gets two records per command, each formatting every byte as hex.

**That was measured, not assumed, and it falsified an earlier claim in this
file that running the relay writes nothing.** It does. So `--vendor-log`
defaults to `console`, which replaces that handler with a no-op before their
code can construct it - in OUR file, not theirs. Pass `--vendor-log file` to
get their original behaviour back, and `--vendor-log none` to drop the console
handler too, which removes the per-command hex formatting as well.

WHAT THIS DOES NOT DO
---------------------
It does not set fresh mode, home the arm, enable servos or send any motion
command. It is a byte pipe; every decision of that kind belongs to whatever
connects to it. Nothing in this file can move the arm.

THE SERVO BUS, PASSED ON (D-036)
--------------------------------
Everything on the serial port besides the board's replies is the servo bus:
the board's poll of every servo before each command, and its write of their
goals. The relay has always dropped it, or with --tap printed it. Port 9001
(--bus-port; off from 2026-10-13, when the operator turned contact detection
off, and on by default again since D-066, 2026-11-10) streams those same
bytes to one client, the bridge's contact detector
(arm_hardware/contact_detector.py). With nobody
connected, the command path is exactly as before. With someone connected it
reads what it would have dropped, as --tap does, and never waits on them: the
bytes go into a bounded queue that a thread of their own sends from, and a
client that falls behind loses the oldest. Read-only, but unauthenticated
like port 9000.

PORT 9000 IS UNAUTHENTICATED. Anything that can reach this Jetson can drive
the arm by opening a socket - over the switch, or over the `ElephantRobotics_AP`
Wi-Fi the arm broadcasts. That is Elephant's design and cannot be fixed
without replacing the relay. It is a reason the segment has no WAN.

Python 3.8 on the Jetson, so nothing newer than that here.
"""
import argparse
import collections
import logging
import logging.handlers
import os
import socket
import sys
import threading
import time

VENDOR_DIR = '/home/er/pymycobot/demo'
SERIAL_DEV = '/dev/ttyTHS1'
BAUD = 1000000
PORT = 9000
BUS_PORT = 9001
# Chunks of bus bytes held for a client that has fallen behind: a few
# seconds at the bridge's command rate. Past it the oldest go.
BUS_QUEUE_CHUNKS = 400
# A client that cannot take one chunk in this long is dropped.
BUS_SEND_TIMEOUT_S = 2.0

# The vendor's own waits for a reply, kept: 1 s for two opcodes, 0.5 s for
# everything else.
SLOW_OPCODES = (0x87, 0x54)

# The longest frame believed to be a reply. get_angles, the longest this repo
# reads, has a length byte of 0x0e; a "frame" claiming far more is servo-bus
# traffic that happens to contain fe fe.
MAX_FRAME_LEN = 64


def find_reply(buf, opcode):
    """
    Return the first complete reply to `opcode` in buf, or None if none yet.

    A reply is fe fe, a length byte, then that many bytes: the opcode, any
    data, and a closing 0xfa. Every fe fe in the buffer is tried, so servo-bus
    traffic before the reply, and a stray 0xfe right before its header, cannot
    hide it. A candidate that is still arriving is not the end of the search -
    a later one may already be complete - which is exactly the fe fe fe case
    that the vendor's parser loses. See the module docstring.
    """
    start = buf.find(b'\xfe\xfe')
    while start != -1:
        if start + 3 < len(buf):
            length = buf[start + 2]
            end = start + 3 + length
            if (2 <= length <= MAX_FRAME_LEN and end <= len(buf)
                    and buf[start + 3] == opcode and buf[end - 1] == 0xfa):
                return bytes(buf[start:end])
        start = buf.find(b'\xfe\xfe', start + 1)
    return None


def tap_line(kind, data, t0=time.monotonic()):
    """
    One line of a --tap capture: S (sent) or R (received), ms, hex.

    The format scripts/mycobot_bus_decode.py reads, so a teleop run through
    the relay decodes exactly like a scripts/mycobot_bus_probe.py run.
    """
    if data:
        sys.stdout.write('%s %.2f %s\n' % (kind, (time.monotonic() - t0) * 1e3,
                                           bytes(data).hex()))
        # Every line: the relay leaves through os._exit when its session
        # ends (die_with_session), which flushes nothing.
        sys.stdout.flush()


class BusStream:
    """
    The servo bus, passed on to one TCP client without slowing the relay.

    put() is all the command path calls, and it only appends to a bounded
    queue; accepting and sending happen on threads of their own. A newer
    client replaces the one before. See the module docstring.
    """

    def __init__(self, bind, port):
        """Listen on (bind, port); raises OSError if it cannot."""
        self.queue = collections.deque(maxlen=BUS_QUEUE_CHUNKS)
        self.ready = threading.Event()
        self.lock = threading.Lock()
        self.client = None
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind((bind, port))
        self.listener.listen(1)
        for target, name in ((self._accept, 'bus-accept'),
                             (self._send, 'bus-send')):
            threading.Thread(target=target, daemon=True, name=name).start()

    @property
    def wanted(self):
        """Say whether someone is connected to take the bytes."""
        return self.client is not None

    def put(self, data):
        """Queue bytes for the client, if there is one. Never blocks."""
        if data and self.client is not None:
            self.queue.append(bytes(data))
            self.ready.set()

    def _drop(self, conn):
        with self.lock:
            if self.client is conn:
                self.client = None
        try:
            conn.close()
        except OSError:
            pass

    def _accept(self):
        while True:
            try:
                conn, _addr = self.listener.accept()
            except OSError:
                return
            conn.settimeout(BUS_SEND_TIMEOUT_S)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with self.lock:
                old, self.client = self.client, conn
            self.queue.clear()
            if old is not None:
                self._drop(old)

    def _send(self):
        while True:
            self.ready.wait(0.5)
            self.ready.clear()
            while self.queue:
                conn = self.client
                if conn is None:
                    self.queue.clear()
                    break
                try:
                    data = self.queue.popleft()
                except IndexError:
                    break
                try:
                    conn.sendall(data)
                except OSError:
                    self._drop(conn)


def with_strict_reads(base, tap=False, bus=None):
    """Return the vendor's class with read() replaced and write() cleaned up."""
    class StrictRelay(base):
        """Elephant's MycobotServer, answering every command the board answers."""

        def write(self, command):
            """Drop any stale input, then send exactly as the vendor does."""
            if tap or (bus is not None and bus.wanted):
                # What would be dropped is the servo bus's traffic since the
                # last reply - the board's sync-writes and position polls.
                # --tap keeps it, and so does a bus client. Its time is when
                # it was drained, not when it arrived; the order is exact.
                drained = self.mc.read(self.mc.in_waiting)
                if tap:
                    tap_line('R', drained)
                    tap_line('S', command)
                if bus is not None:
                    bus.put(drained)
            self.mc.reset_input_buffer()
            base.write(self, command)

        def read(self, command):
            """Wait for the board's reply to this command; b'' if none came."""
            opcode = command[3]
            wait = 1.0 if opcode in SLOW_OPCODES else 0.5
            buf = bytearray()
            started = time.time()
            while time.time() - started < wait:
                chunk = self.mc.read(self.mc.in_waiting or 1)
                if chunk:
                    if tap:
                        tap_line('R', chunk)
                    if bus is not None:
                        bus.put(chunk)
                    buf += chunk
                    reply = find_reply(buf, opcode)
                    if reply is not None:
                        return reply
            return b''

    return StrictRelay


def preflight(args):
    """
    Fail with an explanation rather than a traceback.

    Each of these has a specific cause worth naming, because the operator is
    at a bench with an arm and not reading Python.
    """
    if not os.path.exists(args.device):
        sys.exit(
            'No %s on this machine.\n'
            "Is this actually the arm's Jetson? On the 280 JN the servo bus "
            'is an internal UART and this is the only path to it; there is no '
            '/dev/ttyUSB*.' % args.device)

    if not os.access(args.device, os.R_OK | os.W_OK):
        sys.exit(
            'Cannot read/write %s.\n'
            'On this arm it is mode 0777 so this should not happen. Check '
            '`ls -l %s` before changing any group membership.'
            % (args.device, args.device))

    server = os.path.join(args.vendor_dir, 'Server_280.py')
    if not os.path.exists(server):
        sys.exit(
            "Elephant's passthrough is not at %s.\n"
            'It ships on the vendor image. If it has moved, pass '
            '--vendor-dir.' % server)

    # Catch the common case early, with the message that explains it.
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.settimeout(0.5)
        if probe.connect_ex(('127.0.0.1', args.port)) == 0:
            sys.exit(
                'Something is already serving port %d on this machine.\n'
                'Only one relay can hold the serial port. Find it with '
                '`ss -tlnp | grep %d` before starting another.'
                % (args.port, args.port))
    finally:
        probe.close()


def allow_rebind():
    """
    Set SO_REUSEADDR on the socket the vendor's class is about to make.

    Their __init__ binds before we can touch the socket, and they do not set
    the option, so a relay stopped with Ctrl-C leaves the port in TIME_WAIT
    and the next start dies with:

    OSError: [Errno 98] Address already in use

    That matters because characterising the arm means starting and stopping
    this many times. Patching socket.socket is done HERE, in our file, rather
    than by editing theirs.
    """
    real = socket.socket

    class Reusable(real):
        """A socket that permits rebinding a port still in TIME_WAIT."""

        def __init__(self, *a, **kw):
            """Create the socket, then set SO_REUSEADDR before any bind."""
            real.__init__(self, *a, **kw)
            try:
                self.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            except OSError:
                pass

    socket.socket = Reusable


def quiet_vendor_log(mode):
    """
    Stop Elephant's relay writing server.log, and optionally its console spam.

    Their get_logger() builds a RotatingFileHandler on the relative path
    "server.log" and a StreamHandler, then logs two records per command with
    every byte formatted as hex. The file handler opens the file during
    MycobotServer.__init__, so there is no window in which to reach in and
    remove it afterwards - the constructor never returns. Patching the handler
    classes before their module is imported is the only point of control that
    does not involve editing their file.
    """
    class _NullFile(logging.NullHandler):
        """A RotatingFileHandler that opens nothing and writes nothing."""

        def __init__(self, *a, **kw):
            """Swallow the filename and rotation arguments."""
            logging.NullHandler.__init__(self)

    if mode in ('console', 'none'):
        logging.handlers.RotatingFileHandler = _NullFile
    if mode == 'none':
        logging.StreamHandler = _NullFile


def die_with_session(poll=0.5):
    """
    Exit the moment the SSH session that started this relay goes away.

    WITHOUT THIS, CTRL-C DID NOT STOP THE RELAY. Found on 2026-10-01 when the
    operator pressed Ctrl-C exactly as this file's own docs said to, and the
    relay kept running on the arm for another 12 minutes, holding port 9000.
    Ctrl-C stops the ssh process on the STATION. Here, the vendor server sits
    blocked in accept() and never touches its closed stdout, so it never
    notices the session ended: it is simply re-parented to init and carries
    on. Two earlier relays in the same session had orphaned the same way.

    So this watches the one thing that does change when the session ends - its
    own parent process - and exits within `poll` seconds of it. os._exit, not
    sys.exit, because the main thread is blocked inside the vendor's accept()
    and would never see an exception raised here. The OS then closes the
    listening socket and the serial port, so the arm is free for Elephant's
    own software again, which is the whole reversibility promise.
    """
    parent = os.getppid()

    def watch():
        while True:
            time.sleep(poll)
            if os.getppid() != parent:
                try:
                    sys.stderr.write('relay: the session that started me has '
                                     'ended; exiting.\n')
                    sys.stderr.flush()
                except Exception:                  # noqa: BLE001 - pipe gone
                    pass
                os._exit(0)

    threading.Thread(target=watch, daemon=True, name='session-watch').start()


def main(argv=None):
    """Point Elephant's passthrough at this arm's real device and address."""
    p = argparse.ArgumentParser(
        description='Run the vendor TCP passthrough on the myCobot 280 JN.')
    p.add_argument('--device', default=SERIAL_DEV,
                   help='servo bus device (default %(default)s)')
    p.add_argument('--baud', type=int, default=BAUD)
    p.add_argument('--bind', default='0.0.0.0',
                   help='address to listen on; the vendor default of wlan0 '
                        "would bind this arm's Wi-Fi AP (default %(default)s)")
    p.add_argument('--port', type=int, default=PORT)
    p.add_argument('--vendor-dir', default=VENDOR_DIR,
                   help='where Server_280.py lives (default %(default)s)')
    p.add_argument('--stay', action='store_true',
                   help='keep running after the SSH session that started '
                        'this ends. Off by default; see die_with_session()')
    p.add_argument('--no-reuseaddr', action='store_true',
                   help='do not set SO_REUSEADDR; see allow_rebind()')
    p.add_argument('--vendor-parser', action='store_true',
                   help="use Elephant's own read(), which loses replies on "
                        'this arm; for comparison only. See the module '
                        'docstring')
    p.add_argument('--tap', action='store_true',
                   help='print every byte to and from the board, servo-bus '
                        'traffic included, as S/R lines on stdout, for '
                        'scripts/mycobot_bus_decode.py. Implies '
                        '--vendor-log none. Writes nothing to this machine')
    p.add_argument('--bus-port', type=int, default=BUS_PORT,
                   help='stream the servo bus to one client on this port, '
                        "for the bridge's contact detector; 0 switches it "
                        'off (default %(default)s, since D-066). See the '
                        'module docstring')
    p.add_argument('--vendor-log', choices=('console', 'file', 'none'),
                   default='console',
                   help='console: no server.log, keep their stdout (default). '
                        'file: their original behaviour, WRITES server.log. '
                        'none: neither, which also drops the per-command hex '
                        'formatting')
    args = p.parse_args(argv)

    preflight(args)
    if not args.stay:
        die_with_session()

    if not args.no_reuseaddr:
        allow_rebind()

    if args.tap:
        if args.vendor_parser:
            sys.exit('--tap needs our parser; drop --vendor-parser')
        args.vendor_log = 'none'
    quiet_vendor_log(args.vendor_log)

    bus = None
    if args.bus_port and not args.vendor_parser:
        try:
            bus = BusStream(args.bind, args.bus_port)
        except OSError as exc:
            # Never a reason not to relay: the arm still drives, and the
            # bridge says that contact detection is off.
            print('relay: cannot serve the servo bus on port %d (%s); '
                  'contact detection will be off.' % (args.bus_port, exc))

    sys.path.insert(0, args.vendor_dir)
    from Server_280 import MycobotServer          # noqa: E402 - path first
    server_cls = MycobotServer if args.vendor_parser \
        else with_strict_reads(MycobotServer, tap=args.tap, bus=bus)

    print('relay: %s @ %d  ->  %s:%d' % (args.device, args.baud,
                                         args.bind, args.port))
    if args.vendor_log == 'file':
        print('relay: --vendor-log file - their RotatingFileHandler WILL '
              'append to ./server.log on this machine.')
    else:
        print('relay: nothing is written to this machine (their server.log '
              'handler is suppressed).')
    print('relay: replies framed by %s.' % (
        "Elephant's own read() (--vendor-parser)" if args.vendor_parser
        else 'with_strict_reads(); --vendor-parser for theirs'))
    if not args.stay:
        print('relay: Ctrl-C on the station stops this within half a second.')
    print('relay: port %d is UNAUTHENTICATED - anything on this network can '
          'drive the arm.' % args.port)
    if bus is not None:
        print('relay: the servo bus is passed on at port %d, for the '
              "bridge's contact detector." % args.bus_port)
    sys.stdout.flush()

    try:
        # Blocks forever: binds, listens, opens serial, then accepts.
        server_cls(args.bind, args.port, args.device, args.baud)
    except KeyboardInterrupt:
        print('\nrelay: stopped. The vendor demos can reach the arm again.')
        return 0
    return 0


if __name__ == '__main__':
    sys.exit(main())
