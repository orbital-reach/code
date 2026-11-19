"""The TCP link to the control panel's Pi (D-047): connect, read lines, retry.

No rclpy, so it can be tested against a local server; `panel/node.py`
publishes what comes in. The Pi's `scripts/panel_sender.py` listens and
takes one client, and a new client replaces the old, so a driver that
restarts never finds its own dead connection still holding the panel.
"""

import socket
import time

CONNECTED = 'CONNECTED'
OFFLINE = 'OFFLINE'

# Between attempts while the panel cannot be reached. A Pi 1 takes about a
# minute to boot, so there is no point trying harder. Waited in steps, with
# keep_going() asked between them: kill_sim.sh gives 5 s before SIGKILL, and
# a connect attempt to a Pi that is off already takes CONNECT_TIMEOUT_S.
RETRY_S = 2.0
RETRY_STEP_S = 0.1

# A connection with no line for this long is dead. The sender sends 50 lines
# a second, so a second of nothing is not a pause. The GUI has already let
# go by then: it lets go after 0.5 s (control/gamepad.py, STALE_AFTER_S).
SILENT_S = 1.0

CONNECT_TIMEOUT_S = 2.0

# A line longer than this is not from our sender; drop what has built up.
MAX_LINE = 4096


def run(host, port, on_line, on_state, keep_going, sleep=time.sleep, hello=b'',
        on_retry=None, outgoing=None):
    """Until keep_going() is false: connect, send `hello`, hand each line to
    on_line, and tell on_state each time the link changes between CONNECTED
    and OFFLINE. `hello` is what the Pi needs to hear on every connection:
    where the knob is (wiring.hello). `on_retry` is called after every
    attempt that failed or connection that ended, before the wait: where the
    station starts the panel's program itself (D-048). `outgoing()`, asked
    after every batch of lines, gives bytes to send the Pi or b'': its
    lights (D-072, panel/outputs.py).
    """
    state = None

    def report(new):
        nonlocal state
        if new != state:
            state = new
            on_state(new)

    while keep_going():
        try:
            with socket.create_connection((host, port), timeout=CONNECT_TIMEOUT_S) as sock:
                sock.settimeout(SILENT_S)
                if hello:
                    sock.sendall(hello)
                report(CONNECTED)
                pending = b''
                while keep_going():
                    chunk = sock.recv(4096)
                    if not chunk:
                        break          # the panel closed it
                    pending += chunk
                    *lines, pending = pending.split(b'\n')
                    for line in lines:
                        on_line(line.decode('ascii', 'replace'))
                    if outgoing is not None:
                        data = outgoing()
                        if data:
                            sock.sendall(data)
                    if len(pending) > MAX_LINE:
                        pending = b''
        except OSError:
            pass                       # refused, unreachable, or silent too long
        report(OFFLINE)
        if on_retry is not None and keep_going():
            on_retry()
        waited = 0.0
        while waited < RETRY_S and keep_going():
            sleep(RETRY_STEP_S)
            waited += RETRY_STEP_S
