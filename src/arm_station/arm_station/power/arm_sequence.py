"""Turning the myCobot on and off: what happens, in what order, with no ROS in sight.

The arm's one power cord (Jetson and servos together) is on a Matter plug.
Its computer can be shut down over SSH, and the station's arm stack can be
swapped between the real arm and mock with scripts/arm_stack.sh. This module
is the order those happen in; `arm_power.py` supplies the real calls, and the
tests supply fakes. D-024 and docs/mycobot-hardware.md section 13 have the
reasoning and the measurements.

**Power is never cut while the arm's computer answers ping.** It halts first,
and the plug goes only once it has gone quiet and settled.

**OFF switches the arm off where it is (D-043).** It does not park it first:
the operator chose, on 2026-10-20, to be able to switch off an arm standing
upright, and to be warned instead. A myCobot whose power is cut goes limp and
falls (130 degrees at the shoulder on 2026-10-01); the parked pose is the one
that survived two power cuts unmoved. So the warning is the GUI's, in the
confirmation, and resting the arm first is GO TO REST POSE, pressed by a
person. Until D-043 OFF waited for the arm to be seen parked.

**Parking is the GUI's to do, not this module's.** `/joy` is the only way
anything drives the arm (contracts invariant), so the screen arm (below) only
says PARKING and waits; the station presses PARK when it sees that, live.

**Power-on starts a whole new stack.** mycobot_bridge has no reconnect, and
its divergence guard is armed only until its first accepted command; a
controller still holding an old target would drive a freshly powered arm to
it. So ON waits for the serial port, not just for SSH (the port is unusable
for ~80-90 s after power-on, s13), and then has arm_stack.sh start the real
stack the way the icon does.

**A plug that is ON with a silent computer is never cut.** The computer is
halted, hung or still booting, and which of them cannot be told from here.
ON waits for it to boot; OFF refuses, with FAILED_SILENT, and a person sorts
it out.

**Opening the station runs `wake` (D-026, D-039):** TURN ARM ON's power-up
for a plug that reads OFF, then ON_SCREEN: the real arm on and resting, the
station flying the arm on the screen. An arm that already answers goes
straight to ON_SCREEN. The station never connects the real arm by itself;
SWITCH TO REAL ARM does, when someone presses it.

**The arm on the screen while the real one is on (D-028).** `to_screen` parks
the real arm and swaps the station to the simulated arm, leaving the real one
powered and resting: ON_SCREEN. `to_real` connects a fresh real-arm stack, as
TURN ARM ON does, and the arm comes back ON_PARKED. Nothing flown on the
screen ever reaches the real arm. `turn_off` from the screen connects
nothing: no real stack is commanding the arm, so it shuts down at once.

**An arm already parked is not parked again.** PARK always goes HOME first,
even from the park pose, so saying PARKING to an arm that is already there
makes the station press PARK and lifts it toward HOME - and the sequence,
seeing it parked at that instant, would swap the station away part way up.
So when the arm is already at the park pose, nothing says PARKING and
nothing is pressed.
"""

from arm_station.power.sequence import ShutdownRefused, Stopped  # noqa: F401

# The states this reports, which are also what /station/arm/power carries.
# Stable codes, never words: the GUI looks up what to say (contracts s3).
UNKNOWN = 'UNKNOWN'          # nothing measured yet
ON = 'ON'                    # the real arm is connected
ON_PARKED = 'ON_PARKED'      # ...and was found at the park pose just now
OFF = 'OFF'                  # not connected: the station runs the simulated arm
ON_SCREEN = 'ON_SCREEN'      # on and resting; the station flies the simulated arm
CHECKING = 'CHECKING'        # reading the plug and the arm's computer
PARKING = 'PARKING'          # the screen arm: waiting for the station to park the arm
STOPPING = 'STOPPING'        # stack to mock, shutdown, wait, plug off
STARTING = 'STARTING'        # plug on; waiting for the computer and its port
CONNECTING = 'CONNECTING'    # starting the real-arm stack
TO_SCREEN = 'TO_SCREEN'      # parked; swapping the station to the simulated arm
FAILED_NO_PLUG = 'FAILED_NO_PLUG'        # unreadable, did not switch, or not the arm's
FAILED_SILENT = 'FAILED_SILENT'          # plug on, computer silent; nothing cut
FAILED_SHUTDOWN = 'FAILED_SHUTDOWN'      # would not shut down; nothing cut
FAILED_BOOT = 'FAILED_BOOT'              # the computer or its port never came up
FAILED_CONNECT = 'FAILED_CONNECT'        # powered, but the station could not connect
FAILED_SCREEN = 'FAILED_SCREEN'          # not connected, or never parked: still real
CHANGING_TOOL = 'CHANGING_TOOL'          # restarting the stack with another tool (D-031)
FAILED_TOOL = 'FAILED_TOOL'              # the stack with the new tool did not come up

BUSY = frozenset({CHECKING, PARKING, STOPPING, STARTING, CONNECTING, TO_SCREEN,
                  CHANGING_TOOL})
FAILED = frozenset({FAILED_NO_PLUG, FAILED_SILENT, FAILED_SHUTDOWN,
                    FAILED_BOOT, FAILED_CONNECT, FAILED_SCREEN, FAILED_TOOL})
# The real arm is switched on: TURN ARM OFF is what the station offers.
POWERED = frozenset({ON, ON_PARKED, ON_SCREEN})
# ...and the station is flying it, rather than the arm on the screen.
CONNECTED = frozenset({ON, ON_PARKED})
STATES = frozenset({UNKNOWN, OFF}) | POWERED | BUSY | FAILED

# HOME's planned leg plus the slow line in, for the screen arm. Generous: the
# station has to see PARKING, press PARK, and the arm has to travel.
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

# ESTIMATED: how long `wake` waits for the launcher's screen-arm stack. The
# launcher records it a few seconds after starting arm_power; on a cold arm
# it has been up for a minute by then.
SCREEN_STACK_TIMEOUT_S = 30.0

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


def _park(io, say) -> bool:
    """Have the station park the arm, unless it is parked already.

    PARKING is what makes the station press PARK, and PARK goes HOME first
    even from the park pose. Said to an arm already there, it would lift the
    arm while the caller - seeing it parked at that instant - went on.
    """
    if io.at_park() is True:
        return True
    say(PARKING)
    return _wait_for(lambda: io.at_park() is True, PARK_TIMEOUT_S, io)


def _connect(io, say) -> str:
    """A new real-arm stack, and wait for it. Returns the last state."""
    say(CONNECTING)
    if io.swap_stack('real') != 0:
        # FELL_BACK_TO_MOCK or worse: the station runs on mock, the arm is
        # powered and idle.
        return say(FAILED_CONNECT)
    if not _wait_for(io.arm_ready, CONNECT_TIMEOUT_S, io):
        return say(FAILED_CONNECT)
    return say(ON_PARKED if io.at_park() is True else ON)


def turn_off(io, report) -> str:
    """Stop the stack, shut down, cut power, wherever the arm is. Returns the last state.

    Nothing here moves the arm: it is switched off in the pose it is in, and
    an arm that is not resting falls when the plug goes (D-043). From the
    screen arm (ON_SCREEN) no real stack is running, so nothing is connected
    first and nothing needs stopping.

    `io` provides plug_is_on(), set_plug(on), answers(), shutdown(),
    stack_mode() ('real', 'mock' or 'none'), swap_stack(mode) (an exit code),
    release_tool(), now() and sleep(seconds). sleep() may raise `Stopped`.

    release_tool() lets go of whatever the tool holds while the stack that
    owns the tool still runs, so only from the real stack: the magnet
    switched OFF (D-037), nothing for any other tool. It never fails the
    sequence, because the power cut that follows unpowers the magnet's ESP32
    anyway.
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
            # Halted, hung or booting: which, nobody here can tell.
            return say(FAILED_SILENT)
        io.swap_stack('mock')
        return say(OFF)
    if not plug_on:
        # The arm's computer answers with its plug OFF: it is plugged in
        # somewhere else, and cutting this plug would do nothing.
        return say(FAILED_NO_PLUG)

    stack = io.stack_mode()
    if stack == 'real':
        io.release_tool()

    say(STOPPING)
    # The stack first, bridge before relay (arm_stack.sh), so nothing is
    # commanding the arm while it shuts down; mock up for the GUI. The
    # screen arm's mock stack is already that.
    if stack != 'mock' and io.swap_stack('mock') != 0:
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
    """The station opens: the arm on, flown on the screen (D-026, D-039).

    An OFF plug, which is how TURN ARM OFF and SHUT DOWN leave it, is
    switched on, with no CHECKING and no question. Either way the station
    stays on the arm on the screen: ON_SCREEN once the arm's port is usable
    and the launcher's screen stack is up, and the real arm is connected
    only when SWITCH TO REAL ARM is pressed. A silent computer on a live plug
    is left alone: it may be booting, and it is TURN ARM ON's, with a person
    watching. Returns None when it left the arm alone. `io` and `report` as
    for turn_on.
    """
    def say(state):
        report(state)
        return state

    plug_on = io.plug_is_on()
    if plug_on is None:
        return say(FAILED_NO_PLUG)
    if plug_on and not io.answers():
        return None
    if not plug_on or not io.port_ready():
        failed = _boot(io, say, plug_on)
        if failed:
            return failed
    if not _wait_for(lambda: io.stack_mode() == 'mock', SCREEN_STACK_TIMEOUT_S, io):
        # No screen stack to fly: the monitor says what there is.
        return None
    return say(ON_SCREEN)


def _boot(io, say, plug_on):
    """Plug on if it is off, then boot and port. A FAILED_* state, or None."""
    say(STARTING)
    if not plug_on and not _switch(io, True):
        return say(FAILED_NO_PLUG)
    if not _wait_for(io.answers, BOOT_TIMEOUT_S, io):
        return say(FAILED_BOOT)
    if not _wait_for(io.port_ready, PORT_TIMEOUT_S, io):
        return say(FAILED_BOOT)
    io.sleep(PORT_SETTLE_S)
    return None


def _power_up(io, say, plug_on) -> str:
    """Plug on if it is off, then boot, port, and a new real-arm stack."""
    return _boot(io, say, plug_on) or _connect(io, say)


def to_screen(io, report) -> str:
    """Park the real arm, then fly the one on the screen (D-028).

    Returns the last state: ON_SCREEN, or FAILED_SCREEN with the real arm
    still connected. `io` as for turn_off.
    """
    def say(state):
        report(state)
        return state

    say(CHECKING)
    if not io.answers() or io.stack_mode() != 'real':
        # Not flying the real arm: there is nothing to park and nothing to
        # switch away from.
        return say(FAILED_SCREEN)
    if not _park(io, say):
        return say(FAILED_SCREEN)
    say(TO_SCREEN)
    if io.swap_stack('mock') != 0:
        return say(FAILED_SCREEN)
    return say(ON_SCREEN)


def to_real(io, report) -> str:
    """Fly the real arm again: a fresh stack, from where the arm rests.

    Returns ON_PARKED (or ON), or FAILED_CONNECT. `io` as for turn_on.
    """
    def say(state):
        report(state)
        return state

    if not io.answers():
        return say(FAILED_CONNECT)
    return _connect(io, say)


def change_tool(io, report, screen=False) -> str:
    """Restart the station's arm stack with another tool on the flange (D-031).

    The caller saves the new choice first: arm_stack.sh reads it. Returns the
    last state.

    **It never says CONNECTING.** The GUI presses HOME when CONNECTING becomes
    ON_PARKED and its operator once asked for ON - a flag nothing clears - so
    a tool change reporting CONNECTING would move an arm nobody asked to
    move. This says CHANGING_TOOL until the new stack is up instead, and the
    arm stays exactly where it was.

    A real stack comes back real (ON or ON_PARKED). Any other station - the
    arm off, or on the screen - swaps its screen arm, so the new tool shows
    there: ON_SCREEN if the station was on the screen arm, OFF otherwise.
    `io` as for to_real.
    """
    def say(state):
        report(state)
        return state

    say(CHANGING_TOOL)
    if not screen and io.stack_mode() == 'real' and io.answers():
        if io.swap_stack('real') != 0:
            return say(FAILED_TOOL)
        if not _wait_for(io.arm_ready, CONNECT_TIMEOUT_S, io):
            return say(FAILED_TOOL)
        return say(ON_PARKED if io.at_park() is True else ON)
    if io.swap_stack('mock') != 0:
        return say(FAILED_TOOL)
    return say(ON_SCREEN if screen else OFF)
