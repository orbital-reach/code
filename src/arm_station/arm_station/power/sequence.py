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
not what powers the Pi, so that stops the restart too - unless the Pi came
up on that plug (read_plug, below).

**A plug can say OFF with its power on (2026-11-30, D-082).** After a power cut the
camera Pi's plug came back on by itself, as its start-up setting asks, and
went on answering OFF: the Pi ran on it all afternoon while SHUT DOWN
refused, "plugged in somewhere else". One ON put its answer right, and
switched nothing the Pi could feel. So `read_plug` sends that ON when the
plug says OFF and the computer behind it started within CAME_UP_WITHIN_S
after the plug did: then it came up on that plug's power. A computer up
longer than its plug, or started long after it, or either uptime unread,
is refused as before (docs/remote-power.md section 15).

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

**Two halves of it stand alone (D-025).** The station's SHUT DOWN button runs
`shut_down`: the restart's first half, with the plug left OFF. Opening the
station runs `wake`, which switches on only a plug that is OFF, and so brings
back what `shut_down` left.
"""

# The states this reports, which are also what /station/camera_pi/power
# carries. Stable codes, never words: the GUI looks up what to say, the same
# rule health/codes.py follows (contracts section 3). The names date from the
# ESP32: WAKING is now the plug's off-and-on, and a "waker" is the plug.
UNKNOWN = 'UNKNOWN'          # nothing measured yet
UP = 'UP'                    # answering ping
OFF = 'OFF'                  # not answering ping: halted, unplugged or off the network
CHECKING = 'CHECKING'        # a restart reading the plug, to be sure it can turn the Pi back on
STOPPING = 'STOPPING'        # shutdown sent, waiting for the Pi to go quiet; all of shut_down
WAKING = 'WAKING'            # switching the plug off and on (wake: only on)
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

# A computer that started this soon after its plug did came up on that plug
# (read_plug). The camera Pi's kernel started about 13 s after its plug on
# 2026-11-30 (both uptimes read, ~10 s apart, so that is rough); the arm's
# Jetson answers ping 40-46 s after its plug goes on (mycobot-hardware.md
# s13), its kernel sooner. ESTIMATED: a margin over both, not measured for
# the Jetson.
CAME_UP_WITHIN_S = 120.0

# The two uptimes are read seconds apart (a chip-tool run, then an ssh), so
# a computer may read a little older than its plug. ESTIMATED.
UPTIME_SKEW_S = 30.0

# How long SHUT DOWN's forced off waits for a Pi told to halt to go quiet,
# before cutting it anyway (D-051). ESTIMATED: a clean shutdown took 8 s on
# 2026-10-11, so this is a margin, not a measurement.
FORCE_STOP_TIMEOUT_S = 30.0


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


def came_up_on_plug(plug_up_s, computer_up_s) -> bool:
    """Whether a computer's boot began just after its plug last powered up.

    Both in seconds, from now; None (unread) is never evidence.
    """
    if plug_up_s is None or computer_up_s is None:
        return False
    return -UPTIME_SKEW_S <= plug_up_s - computer_up_s <= CAME_UP_WITHIN_S


def read_plug(io):
    """The plug's state, with an OFF that its own computer disproves put right.

    True, False, or None when it cannot be read, as io.plug_is_on(). A plug
    that reads OFF while the computer answers, where that computer came up
    on the plug (came_up_on_plug), is sent ON and read again: the plug is
    powering it, so ON changes nothing at the socket, and puts the plug's
    answer right (D-082, and the module docstring). Anything else is
    returned as read. `io` also provides plug_up_s() and computer_up_s()
    (seconds, or None), read only on this path.
    """
    plug_on = io.plug_is_on()
    if plug_on is not False or not io.answers():
        return plug_on
    if not came_up_on_plug(io.plug_up_s(), io.computer_up_s()):
        return False
    if not _switch(io, True):
        return False
    return io.plug_is_on()


def _halt(io) -> bool:
    """Shut down a Pi that answers, and wait until power can be cut under it.

    False when it must not be: SSH or sudo refused, or it is still answering.
    """
    try:
        io.shutdown()
    except ShutdownRefused:
        return False
    if not _wait_for(lambda: not io.answers(), STOP_TIMEOUT_S, io):
        return False
    io.sleep(HALT_SETTLE_S)
    # Back up, or never really down: never cut power under it.
    return not io.answers()


def restart(io, report) -> str:
    """Turn the camera Pi off if it is on, then on again. Returns the last state.

    `io` provides answers(), plug_is_on() (True, False, or None when the plug
    cannot be read), set_plug(on) (True once the plug confirmed it),
    plug_up_s() and computer_up_s() (read_plug's), shutdown(), now() and
    sleep(seconds); `report(state)` is called at each step. sleep() may
    raise `Stopped`, which is left to the caller.
    """
    def say(state):
        report(state)
        return state

    say(CHECKING)
    plug_on = read_plug(io)
    if plug_on is None:
        return say(FAILED_NO_WAKER)

    if io.answers():
        if not plug_on:
            # Something else is powering the Pi: cutting this plug would do
            # nothing, and nothing could turn the Pi back on after a shutdown.
            return say(FAILED_NO_WAKER)
        say(STOPPING)
        if not _halt(io):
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


def shut_down(io, report) -> str:
    """Turn the camera Pi off and leave it off: SHUT DOWN (D-025).

    The first half of a restart, and the plug left OFF, so that `wake` can
    turn it on when the station next opens. The plug is read first for the
    restart's reason: without it, nothing could turn the Pi back on. No
    CHECKING, because the station's log reads CHECKING as a restart.
    `io` and `report` as for restart().
    """
    def say(state):
        report(state)
        return state

    say(STOPPING)
    plug_on = read_plug(io)
    if plug_on is None:
        return say(FAILED_NO_WAKER)
    if io.answers():
        if not plug_on:
            return say(FAILED_NO_WAKER)
        if not _halt(io):
            return say(FAILED_SHUTDOWN)
    # A Pi that never answered is cut as a restart cuts it (D-023): halted,
    # hung or unpowered alike.
    if plug_on and not _switch(io, False):
        # Halted with its plug still on: harmless, but `wake` would leave it
        # off next time, so say so.
        return say(FAILED_NO_WAKER)
    return say(OFF)


def wake(io, report) -> str:
    """Switch the camera Pi on if its plug is off, as the station opens.

    Only an OFF plug is touched: that is the plug `shut_down` left. A silent
    Pi on a live plug may be booting after an outage (the plug comes back on
    by itself), or halted by hand, and cutting it is RESTART CAMERAS' to
    decide, with a person watching. Ping first, so a Pi that is up costs no
    chip-tool call. `io` and `report` as for restart().
    """
    def say(state):
        report(state)
        return state

    if io.answers():
        return say(UP)
    plug_on = io.plug_is_on()
    if plug_on is None:
        return say(FAILED_NO_WAKER)
    if plug_on:
        return say(OFF)
    say(WAKING)
    if not _switch(io, True):
        return say(FAILED_NO_WAKER)
    say(BOOTING)
    if _wait_for(io.answers, BOOT_TIMEOUT_S, io):
        return say(UP)
    return say(FAILED_BOOT)


def try_halt(io, stop_timeout_s, settle_s) -> bool:
    """Ask a computer that answers to halt, and give it `stop_timeout_s` to
    go quiet and `settle_s` more to finish. True if it went quiet and stayed
    so; False if it refused, never went quiet, or came back. Never fails:
    a forced off cuts either way, and this is only its last courtesy."""
    try:
        io.shutdown()
    except ShutdownRefused:
        return False
    if not _wait_for(lambda: not io.answers(), stop_timeout_s, io):
        return False
    io.sleep(settle_s)
    return not io.answers()


def force_off(io, report) -> str:
    """SHUT DOWN's forced off (D-051): the camera Pi off, whatever it is doing.

    The node interrupts whatever it was running before this starts. A Pi
    that answers is still asked to halt, and given FORCE_STOP_TIMEOUT_S and
    the settle to do it, because a clean halt is its card's best chance;
    then the plug is cut whether it halted or not. A silent Pi, booting
    or hung, is cut at once. What is never cut is a plug that cannot be
    read, or one that is off while the Pi answers: it is powered from
    somewhere else, and cutting would do nothing. `io` and `report` as for
    restart().
    """
    def say(state):
        report(state)
        return state

    say(STOPPING)
    plug_on = read_plug(io)
    if plug_on is None:
        return say(FAILED_NO_WAKER)
    if not plug_on:
        return say(FAILED_NO_WAKER if io.answers() else OFF)
    if io.answers():
        try_halt(io, FORCE_STOP_TIMEOUT_S, HALT_SETTLE_S)
    if not _switch(io, False):
        return say(FAILED_NO_WAKER)
    return say(OFF)
