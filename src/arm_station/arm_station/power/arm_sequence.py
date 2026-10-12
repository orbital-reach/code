"""Turning the myCobot on and off: what happens, in what order, with no ROS in sight.

The arm's one power cord (Jetson and servos together) is on a Matter plug.
Its computer can be shut down over SSH, and the station's arm stack can be
swapped between the real arm and mock with scripts/arm_stack.sh. This module
is the order those happen in; `arm_power.py` supplies the real calls, and the
tests supply fakes. D-024 and docs/mycobot-hardware.md section 13 have the
reasoning and the measurements.

**Power is never cut while the arm's computer answers ping, and never unless
the arm was seen parked.** A myCobot whose power is cut goes limp and falls
(130 degrees at the shoulder on 2026-10-01). The parked pose is the one that
survived two power cuts unmoved. So OFF waits for the station to park the arm,
judged by /joint_states from the REAL stack, before it stops anything.

**Parking is the GUI's to do, not this module's.** `/joy` is the only way
anything drives the arm (contracts invariant), so OFF only says PARKING and
waits; the station presses PARK when it sees that, live.

**Power-on starts a whole new stack.** mycobot_bridge has no reconnect, and
its divergence guard is armed only until its first accepted command; a
controller still holding an old target would drive a freshly powered arm to
it. So ON waits for the serial port, not just for SSH (the port is unusable
for ~80-90 s after power-on, s13), and then has arm_stack.sh start the real
stack the way the icon does.

**A plug that is ON with a silent computer is never cut.** The computer is
halted, hung or still booting, and nobody knows where the arm is. ON waits for
it to boot; OFF refuses.

**Opening the station runs `wake` (D-026):** TURN ARM ON's power-up for a plug
that reads OFF, and nothing for any other. Unlike the button, it is not
followed by HOME: nobody asked, so the arm stays where it rests.
"""

from arm_station.power.sequence import ShutdownRefused, Stopped  # noqa: F401

# The states this reports, which are also what /station/arm/power carries.
# Stable codes, never words: the GUI looks up what to say (contracts s3).
UNKNOWN = 'UNKNOWN'          # nothing measured yet
ON = 'ON'                    # the real arm is connected
ON_PARKED = 'ON_PARKED'      # ...and was found at the park pose just now
OFF = 'OFF'                  # not connected: the station runs the simulated arm
CHECKING = 'CHECKING'        # reading the plug and the arm's computer
PARKING = 'PARKING'          # waiting for the station to park the arm
STOPPING = 'STOPPING'        # stack to mock, shutdown, wait, plug off
STARTING = 'STARTING'        # plug on; waiting for the computer and its port
CONNECTING = 'CONNECTING'    # starting the real-arm stack
FAILED_NO_PLUG = 'FAILED_NO_PLUG'        # unreadable, did not switch, or not the arm's
FAILED_NOT_PARKED = 'FAILED_NOT_PARKED'  # never seen parked; nothing stopped
FAILED_SHUTDOWN = 'FAILED_SHUTDOWN'      # would not shut down; nothing cut
FAILED_BOOT = 'FAILED_BOOT'              # the computer or its port never came up
FAILED_CONNECT = 'FAILED_CONNECT'        # powered, but the station could not connect

BUSY = frozenset({CHECKING, PARKING, STOPPING, STARTING, CONNECTING})
FAILED = frozenset({FAILED_NO_PLUG, FAILED_NOT_PARKED, FAILED_SHUTDOWN,
                    FAILED_BOOT, FAILED_CONNECT})
POWERED = frozenset({ON, ON_PARKED})
STATES = frozenset({UNKNOWN, OFF}) | POWERED | BUSY | FAILED

# HOME's planned leg plus the slow line in. Generous: the station has to see
# PARKING, press PARK, and the arm has to travel.
PARK_TIMEOUT_S = 150.0

# The shutdown took the computer off the network in 12.3-12.9 s (s13).
STOP_TIMEOUT_S = 60.0

# ESTIMATED, not measured, as for the camera Pi: what the Jetson does after
# its network stops cannot be seen from here, and the plug has no power
# reading. Its journal is not even kept across boots (s13).
HALT_SETTLE_S = 30.0

# Plug on to ping: 40.7-46.1 s (s13).
BOOT_TIMEOUT_S = 150.0

# Plug on to a usable serial port: ~79 and 88.9 s, so ~45 s after ping.
PORT_TIMEOUT_S = 180.0

# ESTIMATED: once the port is free (port_ready: unlocked AND nvgetty's getty
# gone), Elephant's set-permissions may still be running probe-ttyTHS.py,
# which opens it too and reads the angles (s13). Starting the
# relay in the same second would put two clients on the servo bus. A margin
# for that one read, not a measurement.
PORT_SETTLE_S = 5.0

# arm_stack.sh real returns once run_robot.sh is started; the bridge and the
# delayed spawners take the rest. The icon waits 20 s before the GUI.
CONNECT_TIMEOUT_S = 90.0

# The plug answers in about 2.3 s; a switch that fails is tried again, because
# giving up after OFF leaves the arm's computer without power.
PLUG_TRIES = 3

# arm_stack.sh real's exit code when it fell back to mock.
FELL_BACK_TO_MOCK = 3

POLL_S = 2.0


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


def turn_off(io, report) -> str:
    """Park, shut down, cut power. Returns the last state.

    `io` provides plug_is_on(), set_plug(on), answers(), shutdown(),
    stack_mode() ('real', 'mock' or 'none'), swap_stack(mode) (an exit code),
    at_park() (True, False, or None when no fresh pose from the real arm),
    now() and sleep(seconds). sleep() may raise `Stopped`.
    """
    def say(state):
        report(state)
        return state

    say(CHECKING)
    plug_on = io.plug_is_on()
    if plug_on is None:
        return say(FAILED_NO_PLUG)
    if not io.answers():
        if plug_on:
            # Halted, hung or booting, and nobody knows where the arm is.
            return say(FAILED_NOT_PARKED)
        io.swap_stack('mock')
        return say(OFF)
    if not plug_on:
        # The arm's computer answers with its plug OFF: it is plugged in
        # somewhere else, and cutting this plug would do nothing.
        return say(FAILED_NO_PLUG)
    if io.stack_mode() != 'real':
        # Without the real stack nothing can park the arm, and /joint_states
        # would be the mock arm's.
        return say(FAILED_NOT_PARKED)

    say(PARKING)
    if not _wait_for(lambda: io.at_park() is True, PARK_TIMEOUT_S, io):
        return say(FAILED_NOT_PARKED)

    say(STOPPING)
    # The stack first, bridge before relay (arm_stack.sh), so nothing is
    # commanding the arm while it shuts down; mock up for the GUI.
    if io.swap_stack('mock') != 0:
        return say(FAILED_SHUTDOWN)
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
    if not _switch(io, False):
        # Halted with its servos still powered and holding: harmless, but
        # say so, because the plug is not doing what it was asked.
        return say(FAILED_NO_PLUG)
    return say(OFF)


def turn_on(io, report) -> str:
    """Power, boot, connect. Returns the last state.

    `io` as for turn_off, plus port_ready() (the arm's serial port opens) and
    arm_ready() (the real stack's controllers are active and its
    /joint_states are fresh).
    """
    def say(state):
        report(state)
        return state

    say(CHECKING)
    plug_on = io.plug_is_on()
    if plug_on is None:
        return say(FAILED_NO_PLUG)
    if plug_on and io.answers() and io.stack_mode() == 'real' and io.arm_ready():
        return say(ON_PARKED if io.at_park() is True else ON)
    return _power_up(io, say, plug_on)


def wake(io, report):
    """Switch the arm on as the station opens, if its plug is OFF (D-026).

    The icon's half of TURN ARM ON, with no CHECKING and no question: only an
    OFF plug is touched, which is how TURN ARM OFF and SHUT DOWN leave it. A
    live plug is left to the launcher, which connects to an arm that answers,
    and to TURN ARM ON otherwise: a silent computer on it may be booting.
    Returns None when it left the arm alone. `io` and `report` as for turn_on.
    """
    def say(state):
        report(state)
        return state

    plug_on = io.plug_is_on()
    if plug_on is None:
        return say(FAILED_NO_PLUG)
    if plug_on:
        return None
    return _power_up(io, say, plug_on)


def _power_up(io, say, plug_on) -> str:
    """Plug on if it is off, then boot, port, and a new real-arm stack."""
    say(STARTING)
    if not plug_on and not _switch(io, True):
        return say(FAILED_NO_PLUG)
    if not _wait_for(io.answers, BOOT_TIMEOUT_S, io):
        return say(FAILED_BOOT)
    if not _wait_for(io.port_ready, PORT_TIMEOUT_S, io):
        return say(FAILED_BOOT)
    io.sleep(PORT_SETTLE_S)

    say(CONNECTING)
    if io.swap_stack('real') != 0:
        # FELL_BACK_TO_MOCK or worse: the station runs on mock, the arm is
        # powered and idle.
        return say(FAILED_CONNECT)
    if not _wait_for(io.arm_ready, CONNECT_TIMEOUT_S, io):
        return say(FAILED_CONNECT)
    return say(ON_PARKED if io.at_park() is True else ON)
