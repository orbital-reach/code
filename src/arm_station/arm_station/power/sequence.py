"""Restarting the camera Pi: what happens, in what order, with no ROS in sight.

The camera Pi can be shut down over SSH, and its power brick is plugged into
a Matter smart plug that the station host switches (docs/remote-power.md
section 15). Put together, those two are a restart that also works on a Pi
that is already off. This module is the order they happen in;
`camera_pi_power.py` supplies the real SSH, ping and plug, and the tests
supply fakes.

**Why not just `sudo reboot`?** It would do the same to a running Pi, and
nothing at all to a halted one. This path turns a halted Pi back on too,
and every restart exercises the plug, so a broken plug shows up on a day
nobody needed it.

**The plug is checked before anything is shut down.** Without it, a restart
with the plug unreachable would turn the Pi off and leave it off, with nobody
in the trailer to press anything. The check reads the plug's on/off state,
which switches nothing. A plug that reads OFF while the Pi answers ping is
not what powers the Pi, so that stops the restart too.

**Every judgement about the Pi is made by ping, never by an exit code.**
`ssh ... shutdown` commonly exits 255 because the Pi closes the connection
while shutting down, and reading that as "it failed" would stop here with the
Pi going down anyway. Only the two answers that definitely mean nothing
happened (see `ShutdownRefused`) end the sequence early.

**Power is never cut while the Pi answers ping.** Until 2026-10-11 the waker
was an ESP32 pulsing GPIO3, which does nothing to a running Pi, so a wake
could be repeated freely. Cutting power is not like that: on a Pi that is
still writing to its SD card it can corrupt it. So the sequence waits
`HALT_SETTLE_S` after ping goes quiet, checks once more, and cycles the
plug once. A Pi that never answered at all is cycled straight away: it is
halted, hung or unpowered, and a power cycle is the remedy for all three.
"""

# The states this reports, which are also what /station/camera_pi/power
# carries. Stable codes, never words: the GUI looks up what to say, the same
# rule health/codes.py follows (contracts section 3). The names date from the
# ESP32: WAKING is now the plug's off-and-on, and a "waker" is the plug.
UNKNOWN = 'UNKNOWN'          # nothing measured yet
UP = 'UP'                    # answering ping
OFF = 'OFF'                  # not answering ping: halted, unplugged or off the network
CHECKING = 'CHECKING'        # reading the plug, to be sure it can turn the Pi back on
STOPPING = 'STOPPING'        # shutdown sent, waiting for the Pi to go quiet
WAKING = 'WAKING'            # switching the plug off and on
BOOTING = 'BOOTING'          # plug on; waiting for the Pi to answer
FAILED_NO_WAKER = 'FAILED_NO_WAKER'  # plug unreachable, did not switch, or not the Pi's
FAILED_SHUTDOWN = 'FAILED_SHUTDOWN'  # SSH or sudo refused, or still answering; still running
FAILED_BOOT = 'FAILED_BOOT'          # plug back on, and it never came back

BUSY = frozenset({CHECKING, STOPPING, WAKING, BOOTING})
FAILED = frozenset({FAILED_NO_WAKER, FAILED_SHUTDOWN, FAILED_BOOT})
STATES = frozenset({UNKNOWN, UP, OFF}) | BUSY | FAILED

# How long the Pi may keep answering after it was told to shut down. A clean
# shutdown took it off the network in 8 s on 2026-10-11.
STOP_TIMEOUT_S = 60.0

# Ping goes quiet before the Pi has halted: on 2026-10-11 its journal stopped
# at 6.5 s and ping at 8.0 s, and what it does after that (unmount, final
# sync) cannot be seen from here - the plug has no power reading to show it.
# ESTIMATED: 30 s is a margin chosen to be generous, not measured to be
# enough. It is the value the one hand-run cycle used, and that boot was clean.
HALT_SETTLE_S = 30.0

# How long the plug stays off. ESTIMATED, not measured: long enough for the
# brick's output to fall, and the hand-run cycle used it.
OFF_S = 5.0

# From plug on to answering ping: 42.4 s and 40.6 s on 2026-10-11.
BOOT_TIMEOUT_S = 150.0

# The plug answers in about 2.3 s; a command that fails is tried again before
# giving up, because giving up after OFF leaves the Pi with no power.
PLUG_TRIES = 3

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


def _switch(io, on) -> bool:
    for _ in range(PLUG_TRIES):
        if io.set_plug(on):
            return True
    return False


def restart(io, report) -> str:
    """Turn the camera Pi off if it is on, then on again. Returns the last state.

    `io` provides answers(), plug_is_on() (True, False, or None when the plug
    cannot be read), set_plug(on) (True once the plug confirmed it),
    shutdown(), now() and sleep(seconds); `report(state)` is called at each
    step. sleep() may raise `Stopped`, which is left to the caller.
    """
    def say(state):
        report(state)
        return state

    say(CHECKING)
    plug_on = io.plug_is_on()
    if plug_on is None:
        return say(FAILED_NO_WAKER)

    if io.answers():
        if not plug_on:
            # Something else is powering the Pi: cutting this plug would do
            # nothing, and nothing could turn the Pi back on after a shutdown.
            return say(FAILED_NO_WAKER)
        say(STOPPING)
        try:
            io.shutdown()
        except ShutdownRefused:
            return say(FAILED_SHUTDOWN)
        if not _wait_for(lambda: not io.answers(), STOP_TIMEOUT_S, io):
            return say(FAILED_SHUTDOWN)
        io.sleep(HALT_SETTLE_S)
        if io.answers():
            # Back up, or never really down: never cut power under it.
            return say(FAILED_SHUTDOWN)

    say(WAKING)
    if plug_on:
        if not _switch(io, False):
            return say(FAILED_NO_WAKER)
        io.sleep(OFF_S)
    if not _switch(io, True):
        return say(FAILED_NO_WAKER)

    say(BOOTING)
    if _wait_for(io.answers, BOOT_TIMEOUT_S, io):
        return say(UP)
    return say(FAILED_BOOT)
