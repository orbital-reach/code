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

**Nothing here moves the arm.** `/joy` is the only way anything drives it
(contracts invariant), and since D-045 (2026-10-22) not even the screen arm
(below) parks it first. Until then it said PARKING and waited, and the
station pressed PARK when it saw that.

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
SWITCH TO REAL ARM does, when someone presses it. An arm silent at the
opening and answering later - plugged in late, still booting, or a missed
ping - is put ON_SCREEN the same way when the node's idle check sees it
(`came_up`, 2026-10-31); before that it read OFF all day.

**The arm on the screen while the real one is on (D-028).** `to_screen` swaps
the station to the simulated arm and leaves the real one powered, where it
is: ON_SCREEN. It does not park it first (D-045, the operator's choice); the
GUI warns instead. `to_real` connects a fresh real-arm stack, as TURN ARM ON
does, from wherever the arm is: ON_PARKED if it is resting, ON if not.
Nothing flown on the screen ever reaches the real arm. `turn_off` from the
screen connects nothing: no real stack is commanding the arm, so it shuts
down at once.
"""

from arm_station.power.sequence import read_plug, try_halt
from arm_station.power.sequence import ShutdownRefused, Stopped  # noqa: F401

# The states this reports, which are also what /station/arm/power carries.
# Stable codes, never words: the GUI looks up what to say (contracts s3).
UNKNOWN = 'UNKNOWN'          # nothing measured yet
ON = 'ON'                    # the real arm is connected
ON_PARKED = 'ON_PARKED'      # ...and was found at the park pose just now
OFF = 'OFF'                  # not connected: the station runs the simulated arm
ON_SCREEN = 'ON_SCREEN'      # on, left where it was; the station flies the simulated arm
CHECKING = 'CHECKING'        # reading the plug and the arm's computer
STOPPING = 'STOPPING'        # stack to mock, shutdown, wait, plug off
STARTING = 'STARTING'        # plug on; waiting for the computer and its port
CONNECTING = 'CONNECTING'    # starting the real-arm stack
TO_SCREEN = 'TO_SCREEN'      # swapping the station to the simulated arm
FAILED_NO_PLUG = 'FAILED_NO_PLUG'        # unreadable, did not switch, or not the arm's
FAILED_SILENT = 'FAILED_SILENT'          # plug on, computer silent; nothing cut
FAILED_SHUTDOWN = 'FAILED_SHUTDOWN'      # would not shut down; nothing cut
FAILED_BOOT = 'FAILED_BOOT'              # the computer or its port never came up
FAILED_CONNECT = 'FAILED_CONNECT'        # powered, but the station could not connect
FAILED_SCREEN = 'FAILED_SCREEN'          # not connected, or the swap failed
CHANGING_TOOL = 'CHANGING_TOOL'          # restarting the stack with another tool (D-031)
FAILED_TOOL = 'FAILED_TOOL'              # the stack with the new tool did not come up

BUSY = frozenset({CHECKING, STOPPING, STARTING, CONNECTING, TO_SCREEN,
                  CHANGING_TOOL})
FAILED = frozenset({FAILED_NO_PLUG, FAILED_SILENT, FAILED_SHUTDOWN,
                    FAILED_BOOT, FAILED_CONNECT, FAILED_SCREEN, FAILED_TOOL})
# The real arm is switched on: TURN ARM OFF is what the station offers.
POWERED = frozenset({ON, ON_PARKED, ON_SCREEN})
# ...and the station is flying it, rather than the arm on the screen.
CONNECTED = frozenset({ON, ON_PARKED})
STATES = frozenset({UNKNOWN, OFF}) | POWERED | BUSY | FAILED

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

# How long RESTART EVERYTHING waits for the station's own network address
# before it starts the screen arm's stack (D-080, back_on). After the
# emergency stop the router has to boot and the station host take its
# address again; neither has been timed. ESTIMATED.
NETWORK_TIMEOUT_S = 180.0

# How long SHUT DOWN's forced off waits for the arm's computer, told to
# halt, to go quiet before cutting it anyway (D-051). The shutdown took it
# off the network in 12.3-12.9 s (s13); this is that with a margin.
FORCE_STOP_TIMEOUT_S = 30.0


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
    release_tool(), plug_up_s() and computer_up_s() (sequence.read_plug's),
    now() and sleep(seconds). sleep() may raise `Stopped`.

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
    plug_on = read_plug(io)
    if plug_on is None:
        return say(FAILED_NO_PLUG)
    if not io.answers():
        if plug_on:
            # Halted, hung or booting: which, nobody here can tell.
            return say(FAILED_SILENT)
        io.swap_stack('mock')
        return say(OFF)
    if not plug_on:
        # The arm's computer answers with its plug OFF, and did not come up
        # on it (sequence.read_plug): it is plugged in somewhere else, and
        # cutting this plug would do nothing.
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


def force_off(io, report) -> str:
    """SHUT DOWN's forced off (D-051): the arm's plug cut, whatever the arm is doing.

    The node interrupts whatever it was running first: a power-on half way,
    a stack swap, a plain off. Nothing moves the arm, and it falls where it
    is if it is not resting. Unlike turn_off, the station's stack is left
    as it is: the station closes after a SHUT DOWN, and that stops it. A
    computer that answers is asked to halt, with FORCE_STOP_TIMEOUT_S and
    the settle to do it, after the tool lets go; then the plug is cut
    whether it halted or not. A silent one, booting or hung, is cut at once:
    the cases turn_off refuses as FAILED_SILENT. Never cut is a plug that
    cannot be read, or one that is off while the computer answers. `io` as
    for turn_off.
    """
    def say(state):
        report(state)
        return state

    say(STOPPING)
    plug_on = read_plug(io)
    if plug_on is None:
        return say(FAILED_NO_PLUG)
    if not plug_on:
        return say(FAILED_NO_PLUG if io.answers() else OFF)
    if io.answers():
        if io.stack_mode() == 'real':
            io.release_tool()
        try_halt(io, FORCE_STOP_TIMEOUT_S, HALT_SETTLE_S)
    if not _switch(io, False):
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


def came_up(io, report):
    """An arm that answers while the node calls it OFF beside the screen
    arm's stack: what wake would have done, done late (2026-10-31).

    The station opened while the arm's computer was silent on a live plug,
    and wake left it alone (D-039). On 2026-10-31 the arm was unplugged as
    the station opened and plugged in once it was open. Or a ping went
    unanswered later, which drops ON_SCREEN to OFF (monitored_state). Until
    this the node then said OFF for as long as the station ran, and SHUT
    DOWN, which skips what is off, left the arm and its plug on.

    It ends where wake ends: the port waited for, then ON_SCREEN. The plug
    is read, and switched only by read_plug: ON, to put right a plug that
    says OFF under a computer that came up on it (D-082). One that
    still reads OFF while the computer answers is not this arm's plug
    (turn_off's FAILED_NO_PLUG), and one that cannot be read cannot be cut
    either: for both the monitor's OFF stands.
    Returns the last state said, or None when it said nothing. `io` as for
    wake; the caller has just seen the computer answer beside a mock stack.
    """
    def say(state):
        report(state)
        return state

    if read_plug(io) is not True:
        return None
    if not io.port_ready():
        say(STARTING)
        if not _wait_for(io.port_ready, PORT_TIMEOUT_S, io):
            return say(FAILED_BOOT)
        io.sleep(PORT_SETTLE_S)
    if io.stack_mode() != 'mock':
        return None                    # the monitor says what there is
    return say(ON_SCREEN)


def back_on(io, report) -> str:
    """RESTART EVERYTHING's arm (D-080): back on after a power cut, flown on
    the screen.

    The emergency stop cut the arm's power, and its plug stays OFF after a
    cut (mycobot-hardware.md s13). The station's stack is whatever it was;
    a real stack holds a bridge to an arm that has gone, and mycobot_bridge
    has no reconnect. So the screen arm's stack goes up first, and the plug
    goes on after: nothing in the station commands the real arm while it
    boots, and nothing does afterwards until SWITCH TO REAL ARM (the user,
    2026-11-24, "on screen arm first"). Nothing here moves the arm.

    A plug that cannot be read stops it with nothing changed: the stop is
    still pressed in, or the router is not back yet. The stack is not
    swapped until the station's own address is back (io.network_ready()): a
    node started without the address its Fast DDS profile names hears
    nothing for as long as it runs (camera-pipeline.md s9, 2026-11-24). An
    arm flown for real that answers, with its controllers up, is left as it
    is: the cut did not take it.

    Returns ON_SCREEN; ON or ON_PARKED for that arm left as it was; or a
    FAILED_*. `io` as for turn_on, plus network_ready().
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
    if not _wait_for(io.network_ready, NETWORK_TIMEOUT_S, io):
        return say(FAILED_SCREEN)
    if io.stack_mode() != 'mock':
        say(TO_SCREEN)
        if io.swap_stack('mock') != 0:
            return say(FAILED_SCREEN)
    if not (plug_on and io.answers() and io.port_ready()):
        failed = _boot(io, say, plug_on)
        if failed:
            return failed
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
    """Fly the arm on the screen, leaving the real one where it is (D-028, D-045).

    Nothing moves the real arm: its stack stops, and it stays switched on,
    where it is. Until D-045 this parked it first.

    Returns the last state: ON_SCREEN, or FAILED_SCREEN with the real arm
    still connected. `io` as for turn_off.
    """
    def say(state):
        report(state)
        return state

    say(CHECKING)
    if not io.answers() or io.stack_mode() != 'real':
        # Not flying the real arm: there is nothing to switch away from.
        return say(FAILED_SCREEN)
    say(TO_SCREEN)
    if io.swap_stack('mock') != 0:
        return say(FAILED_SCREEN)
    return say(ON_SCREEN)


def to_real(io, report) -> str:
    """Fly the real arm again: a fresh stack, from wherever the arm is.

    Returns ON_PARKED if it is resting, ON if not, or FAILED_CONNECT. `io`
    as for turn_on.
    """
    def say(state):
        report(state)
        return state

    if not io.answers():
        return say(FAILED_CONNECT)
    return _connect(io, say)


def change_tool(io, report, screen=False) -> str:
    """Restart the station's arm stack with another tool on the flange (D-031).

    The caller saves the new choice first: arm_stack.sh reads it. For block
    code's tool on the arm on the screen (D-057) it saves nothing and sets
    `io.screen_tool` instead, which only a mock stack is started with.
    Returns the last state.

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
