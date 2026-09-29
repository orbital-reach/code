"""Restarting the camera Pi: what happens, in what order, with no ROS in sight.

The camera Pi can be shut down over SSH and woken by the remote-power ESP32,
which pulses a relay across its header pins 5 and 6 (docs/remote-power.md).
Put together, those two are a restart that also works on a Pi that is already
off. This module is the order they happen in; `camera_pi_power.py` supplies the
real SSH, ping and HTTP, and the tests supply fakes.

**Why not just `sudo reboot`?** It would do the same to a running Pi, and
nothing at all to a halted one. This path turns a halted Pi back on too,
and every restart exercises the wake, so a broken relay shows up on a day
nobody needed it.

**The ESP32 is checked before anything is shut down.** Without it, a restart
with the ESP32 unplugged would turn the Pi off and leave it off, with nobody in
the trailer to press anything. The check is a read-only GET of the button,
which the ESP32 answers without pressing it.

**Every judgement is made by ping, never by an exit code.** `ssh ... shutdown`
commonly exits 255 because the Pi closes the connection while shutting down,
and reading that as "it failed" would stop here with the Pi going down anyway.
Only the two answers that definitely mean nothing happened (see
`ShutdownRefused`) end the sequence early.

**A wake pulse on a running or booting Pi does nothing** (stage 1 and 2 of
docs/remote-power.md), so pressing a second time when the first seems not to
have taken is always safe. That is what `WAKE_TRIES` is for: ping goes quiet a
few seconds before the Pi has actually halted, and a pulse inside that window
is lost.
"""

# The states this reports, which are also what /station/camera_pi/power
# carries. Stable codes, never words: the GUI looks up what to say, the same
# rule health/codes.py follows (contracts section 3).
UNKNOWN = 'UNKNOWN'          # nothing measured yet
UP = 'UP'                    # answering ping
OFF = 'OFF'                  # not answering ping: halted, unplugged or off the network
CHECKING = 'CHECKING'        # asking the ESP32 whether it can wake the Pi
STOPPING = 'STOPPING'        # shutdown sent, waiting for the Pi to go quiet
WAKING = 'WAKING'            # pressing the wake relay
BOOTING = 'BOOTING'          # pressed; waiting for the Pi to answer
FAILED_NO_WAKER = 'FAILED_NO_WAKER'  # ESP32 unreachable or refused the password
FAILED_SHUTDOWN = 'FAILED_SHUTDOWN'  # SSH or sudo refused, or still answering; still running
FAILED_BOOT = 'FAILED_BOOT'          # pressed, and it never came back

BUSY = frozenset({CHECKING, STOPPING, WAKING, BOOTING})
FAILED = frozenset({FAILED_NO_WAKER, FAILED_SHUTDOWN, FAILED_BOOT})
STATES = frozenset({UNKNOWN, UP, OFF}) | BUSY | FAILED

# How long the Pi may keep answering after it was told to shut down. A clean
# shutdown takes it off the network in well under half a minute.
STOP_TIMEOUT_S = 60.0

# Ping goes quiet when the network stops, which is before the Pi has halted,
# and GPIO3 only wakes a Pi that HAS halted. So wait this long before
# pressing. Too short costs one wasted press, which WAKE_TRIES covers.
HALT_SETTLE_S = 15.0

# From press to answering ping. Stage 2 measured about 90 s from shutdown to
# boot, including a person walking over to press the button.
BOOT_TIMEOUT_S = 150.0

WAKE_TRIES = 2

POLL_S = 2.0


class ShutdownRefused(Exception):
    """The shutdown was definitely not carried out: SSH or sudo said no.

    Raised only for answers that cannot follow a successful shutdown. Anything
    ambiguous is left to ping to decide - see the module docstring.
    """


class Stopped(Exception):
    """The node is shutting down; abandon the sequence where it stands."""


def _wait_for(condition, timeout_s, io) -> bool:
    deadline = io.now() + timeout_s
    while True:
        if condition():
            return True
        if io.now() >= deadline:
            return False
        io.sleep(POLL_S)


def restart(io, report) -> str:
    """Turn the camera Pi off if it is on, then on again. Returns the last state.

    `io` provides answers(), waker_ready(), shutdown(), press(), now() and
    sleep(seconds); `report(state)` is called at each step. sleep() may raise
    `Stopped`, which is left to the caller.
    """
    def say(state):
        report(state)
        return state

    say(CHECKING)
    if not io.waker_ready():
        return say(FAILED_NO_WAKER)

    if io.answers():
        say(STOPPING)
        try:
            io.shutdown()
        except ShutdownRefused:
            return say(FAILED_SHUTDOWN)
        if not _wait_for(lambda: not io.answers(), STOP_TIMEOUT_S, io):
            return say(FAILED_SHUTDOWN)
        io.sleep(HALT_SETTLE_S)

    for _ in range(WAKE_TRIES):
        say(WAKING)
        if not io.press():
            return say(FAILED_NO_WAKER)
        say(BOOTING)
        if _wait_for(io.answers, BOOT_TIMEOUT_S, io):
            return say(UP)
    return say(FAILED_BOOT)
