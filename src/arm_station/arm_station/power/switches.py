"""POWER SWITCHES: the station's plugs, read and switched without the station (D-055).

    scripts/run_power_switches.sh       (what the POWER SWITCHES icon runs)

No Qt and no ROS: which plugs this machine has, the order an off or an on
happens in, and the words for each step. `switches_app.py` draws them.

**It is for when the station is not there to ask.** After the station is
force-quit, run_station.sh's cleanup stops every power node along with the
rest, and the plugs stay as they were: the arm, the camera Pi and the room
lights on. SHUT DOWN asks those nodes (D-025). With nobody to ask, this
switches the plugs itself, through the same MatterPlug and the same
chip-tool lock, so it never runs chip-tool beside a station that is still
up.

**SHUT DOWN's rules hold here too.** They protect the machines, so they
apply whether or not the station is running:
- a computer that answers ping is shut down over SSH first, and its plug is
  cut only once it has gone quiet and stayed quiet for the settle
  (sequence.try_halt, with each device's own STOP_TIMEOUT_S and HALT_SETTLE_S);
- a computer that refused the shutdown, or kept answering, is not cut;
- a plug that cannot be read is not switched off;
- a plug that reads OFF while its computer answers is not what powers it,
  unless that computer started just after the plug did: then it is sent ON,
  which changes nothing at the socket and puts its answer right
  (sequence.read_plug, D-082);
- the arm's computer silent on a live plug is not cut: halted, hung or still
  booting, and nobody here can tell which (arm_sequence's FAILED_SILENT). A
  silent camera Pi is cut, as SHUT DOWN cuts it (sequence.shut_down).

Where a plain off refuses, CUT POWER NOW is D-051's forced off: a computer
that answers is asked to halt once more, then the plug is cut whatever it
did. A plug that cannot be read, or reads OFF, is still never switched.

**Nothing here moves the arm.** It is switched off where it stands, and
falls if it is not resting (D-043). The window warns before.

**One job at a time.** A device's off, its on, and a plug read all wait in
one queue (switches_app.Runner): the order SHUT DOWN keeps, arm first and
lights last, and never two chip-tool runs at once.
"""

from dataclasses import dataclass
import os
import subprocess
import time

from arm_station.power import arm_sequence
from arm_station.power import plug as plugs
from arm_station.power import sequence
from arm_station.power import uptime
from arm_station.power.plug import MatterPlug
from arm_station.power.sequence import read_plug, ShutdownRefused, Stopped, try_halt
# SHUT DOWN's device names and order (power/shutdown.py): the arm first,
# because a person has to watch it; the lights last, so the room stays lit.
from arm_station.power.shutdown import ARM, CAMERAS, LIGHTS, ORDER

__all__ = ['ARM', 'CAMERAS', 'LIGHTS', 'ORDER', 'Stopped']

# --- where each device is -----------------------------------------------------
# The camera Pi: camera_pi_power's parameter defaults, which run_station.sh
# never overrides. CAMERA_PI_HOST overrides the host, as for pi_wake.sh.
CAMERA_PI_HOST = '192.168.0.246'
CAMERA_PI_USER = 'orbitalreach'
CAMERA_PI_PLUG_NODE = 1
# camera_pi_power.SHUTDOWN_COMMAND: the one command the Pi's sudoers allows.
CAMERA_PI_SHUTDOWN = 'sudo -n /usr/sbin/shutdown -h now'

# The arm: ARM_PLUG_NODE and MYCOBOT_HOST from ros.env, as run_station.sh
# passes them to arm_power; the user is arm_power's default.
ARM_HOST = '192.168.50.2'
ARM_USER = 'er'
# arm_power.SHUTDOWN_COMMAND.
ARM_SHUTDOWN = 'sudo -n shutdown -h now'

# A switch is tried this many times before it counts as failed, as the
# sequences do: giving up after one miss would leave a halted computer on a
# live plug, or a device that was asked for on, off.
PLUG_TRIES = sequence.PLUG_TRIES


@dataclass(frozen=True)
class Device:
    """One plug, and the computer behind it if there is one."""

    key: str                      # ARM, CAMERAS or LIGHTS
    title: str                    # what the window calls it
    detail: str                   # what is on the plug, in a few words
    plug_name: str                # what the log calls its plug
    plug_node: int
    plug_endpoint: int = 1
    host: str | None = None       # its computer, judged by ping; None: none
    ssh_target: str | None = None
    shutdown_command: str | None = None
    # Whether a silent computer on a live plug is cut (see the module docstring).
    cut_silent: bool = False
    stop_timeout_s: float = 0.0   # how long it may keep answering after the shutdown
    settle_s: float = 0.0         # quiet for this long before the cut
    force_stop_timeout_s: float = 0.0   # the same, in CUT POWER NOW

    @property
    def has_computer(self) -> bool:
        return self.host is not None


def _node(text) -> int | None:
    try:
        node = int(str(text).strip())
    except (TypeError, ValueError):
        return None
    return node if node >= 1 else None


def devices(env, lights=None) -> tuple:
    """The plugs this machine has, in ORDER.

    `env` is the environment run_power_switches.sh builds (ros.env read in);
    `lights` the LightSettings from lights.toml, or None. The arm is here
    only with ARM_PLUG_NODE, as arm_power runs only with it; the lights only
    with a plug_node. The camera Pi is always here, because camera_pi_power
    always runs: on a machine without its plug, the plug simply does not
    answer.
    """
    found = {}
    arm_node = _node(env.get('ARM_PLUG_NODE'))
    if arm_node is not None:
        host = env.get('MYCOBOT_HOST') or ARM_HOST
        found[ARM] = Device(
            ARM, 'REAL ARM', 'the myCobot and its computer', "the arm's plug",
            arm_node, host=host, ssh_target=f'{ARM_USER}@{host}',
            shutdown_command=ARM_SHUTDOWN, cut_silent=False,
            stop_timeout_s=arm_sequence.STOP_TIMEOUT_S,
            settle_s=arm_sequence.HALT_SETTLE_S,
            force_stop_timeout_s=arm_sequence.FORCE_STOP_TIMEOUT_S)
    pi_host = env.get('CAMERA_PI_HOST') or CAMERA_PI_HOST
    found[CAMERAS] = Device(
        CAMERAS, 'CAMERAS', 'the camera Pi', "the camera Pi's plug",
        CAMERA_PI_PLUG_NODE, host=pi_host,
        ssh_target=f'{CAMERA_PI_USER}@{pi_host}',
        shutdown_command=CAMERA_PI_SHUTDOWN, cut_silent=True,
        stop_timeout_s=sequence.STOP_TIMEOUT_S, settle_s=sequence.HALT_SETTLE_S,
        force_stop_timeout_s=sequence.FORCE_STOP_TIMEOUT_S)
    if lights is not None and lights.plug_node is not None:
        found[LIGHTS] = Device(
            LIGHTS, 'ROOM LIGHTS', "the LED strips' power", 'the lights plug',
            lights.plug_node)
    return tuple(found[key] for key in ORDER if key in found)


# --- what a job reports ---------------------------------------------------------
# Stable codes; the window looks up the words (WORDS) and the colour (LEVEL).
READING = 'READING'                  # reading the plug
HALTING = 'HALTING'                  # its computer told to shut down; waiting for quiet, then the settle
CUTTING = 'CUTTING'                  # switching the plug off
SWITCHING_ON = 'SWITCHING_ON'        # switching the plug on
OFF = 'OFF'                          # the plug confirmed OFF, or read OFF
ON = 'ON'                            # the plug confirmed ON
FAILED_READ = 'FAILED_READ'          # the plug did not answer a read: nothing switched
FAILED_SWITCH = 'FAILED_SWITCH'      # the plug did not confirm the switch
FAILED_ELSEWHERE = 'FAILED_ELSEWHERE'  # plug OFF, computer answers: powered from elsewhere
FAILED_SHUTDOWN = 'FAILED_SHUTDOWN'  # its computer refused, or kept answering: not cut
FAILED_SILENT = 'FAILED_SILENT'      # the arm's computer silent on a live plug: not cut

BUSY = frozenset({READING, HALTING, CUTTING, SWITCHING_ON})
FAILED = frozenset({FAILED_READ, FAILED_SWITCH, FAILED_ELSEWHERE,
                    FAILED_SHUTDOWN, FAILED_SILENT})
# A plain off refused these, and CUT POWER NOW may still do them.
FORCEABLE = frozenset({FAILED_SHUTDOWN, FAILED_SILENT})

WORDS = {
    READING: 'Reading its plug...',
    HALTING: 'Shutting its computer down, then waiting for it to finish...',
    CUTTING: 'Switching its plug off...',
    SWITCHING_ON: 'Switching its plug on...',
    OFF: 'Off.',
    ON: 'On.',
    FAILED_READ: ('Its plug did not answer, so nothing was switched. '
                  'Try again in a minute or two.'),
    FAILED_SWITCH: 'Its plug did not confirm the switch. Try again, or switch it by hand.',
    FAILED_ELSEWHERE: ('Its plug is off, but its computer still answers: it is '
                       'plugged in somewhere else. Nothing was switched.'),
    FAILED_SHUTDOWN: ('Its computer would not shut down, so its power was not cut. '
                      'CUT POWER NOW cuts it anyway.'),
    FAILED_SILENT: ('Its plug is on but its computer does not answer: it may be '
                    'starting up, or already halted. Its power was not cut. '
                    'CUT POWER NOW cuts it anyway.'),
}

# What an on adds, for a device with a computer: plug on to ping, 40.6-42.4 s
# for the camera Pi (docs/remote-power.md s15) and 40.7-46.1 s for the arm
# (docs/mycobot-hardware.md s13).
ON_WITH_COMPUTER = 'On. Its computer answers about 45 seconds later.'

OK, WARN, ERROR, WORKING = 'ok', 'warn', 'error', 'busy'
LEVEL = {state: WORKING for state in BUSY}
LEVEL.update({OFF: OK, ON: OK, FAILED_READ: WARN})
LEVEL.update({state: ERROR for state in FAILED - {FAILED_READ}})


def words(device, state) -> str:
    if state == ON and device.has_computer:
        return ON_WITH_COMPUTER
    return WORDS.get(state, state)


# --- the jobs -------------------------------------------------------------------
# `io` provides plug_is_on() (True, False, or None when the plug cannot be
# read), set_plug(on) (True once the plug confirmed it), answers(),
# shutdown() (raises ShutdownRefused only when it certainly was not done),
# plug_up_s() and computer_up_s() (sequence.read_plug's, for a device with a
# computer), now() and sleep(seconds), which may raise Stopped. Link below is the real
# one; the tests give fakes. Each job returns its last state.

def _switch(io, on) -> bool:
    return any(io.set_plug(on) for _ in range(PLUG_TRIES))


def _read(device, io):
    """The plug's state, put right by read_plug where there is a computer
    to disprove an OFF; a plain read for the lights."""
    return read_plug(io) if device.has_computer else io.plug_is_on()


def turn_off(device, io, report) -> str:
    """TURN OFF: its computer shut down first, then its plug, never under it."""
    def say(state):
        report(state)
        return state

    say(READING)
    plug_on = _read(device, io)
    if plug_on is None:
        return say(FAILED_READ)
    if device.has_computer:
        if io.answers():
            if not plug_on:
                return say(FAILED_ELSEWHERE)
            say(HALTING)
            if not try_halt(io, device.stop_timeout_s, device.settle_s):
                return say(FAILED_SHUTDOWN)
        elif plug_on and not device.cut_silent:
            return say(FAILED_SILENT)
    if not plug_on:
        return say(OFF)
    say(CUTTING)
    if not _switch(io, False):
        return say(FAILED_SWITCH)
    return say(OFF)


def force_off(device, io, report) -> str:
    """CUT POWER NOW (D-051's forced off): one more request to halt, then the plug."""
    def say(state):
        report(state)
        return state

    say(READING)
    plug_on = _read(device, io)
    if plug_on is None:
        return say(FAILED_READ)
    if not plug_on:
        if device.has_computer and io.answers():
            return say(FAILED_ELSEWHERE)
        return say(OFF)
    if device.has_computer and io.answers():
        say(HALTING)
        # Its last courtesy: the plug is cut whatever this says.
        try_halt(io, device.force_stop_timeout_s, device.settle_s)
    say(CUTTING)
    if not _switch(io, False):
        return say(FAILED_SWITCH)
    return say(OFF)


def turn_on(device, io, report) -> str:
    """TURN ON: the plug on. Nothing is read first: an ON plug switched on is
    left as it is, and the computer, if any, starts by itself."""
    report(SWITCHING_ON)
    state = ON if _switch(io, True) else FAILED_SWITCH
    report(state)
    return state


def turn_all_off(devices_in_order, run_off) -> list:
    """TURN EVERYTHING OFF: each device's turn_off in ORDER, stopping at the
    first that does not end OFF, as SHUT DOWN does (D-025): the lights stay
    on while someone sorts the arm out. `run_off(device)` runs one and
    returns its last state. Returns [(key, state)] for those run."""
    done = []
    for device in sorted(devices_in_order, key=lambda d: ORDER.index(d.key)):
        state = run_off(device)
        done.append((device.key, state))
        if state != OFF:
            break
    return done


# --- the real calls ---------------------------------------------------------------

def ping(host) -> bool:
    result = subprocess.run(['ping', '-c1', '-W1', host],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            stdin=subprocess.DEVNULL, check=False)
    return result.returncode == 0


def ssh_shutdown(ssh_target, command, log) -> None:
    """Ask a computer to halt, as camera_pi_power's and arm_power's links do.

    Raises ShutdownRefused only for the two answers that mean nothing was
    done. Anything else, including 255 from a computer dropping the
    connection as it goes down, is left for ping to judge.
    """
    try:
        result = subprocess.run(
            ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
             ssh_target, command],
            capture_output=True, stdin=subprocess.DEVNULL, text=True,
            timeout=30, check=False)
    except subprocess.TimeoutExpired:
        log.warn(f'ssh {ssh_target}: the shutdown timed out; judging by ping')
        return
    err = result.stderr.strip()
    if result.returncode == 0:
        return
    if 'password is required' in err or 'Permission denied' in err:
        log.error(f'{ssh_target} refused the shutdown: {err}')
        raise ShutdownRefused(err)
    log.info(f'ssh {ssh_target}: the shutdown exited {result.returncode}; judging by ping')


class Link:
    """One device's real plug, ping and SSH, as the jobs above want them."""

    def __init__(self, device, log, stop_event):
        self.device = device
        self.plug = MatterPlug(device.plug_node, device.plug_endpoint, log,
                               name=device.plug_name)
        self._log = log
        self._stop = stop_event

    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds) -> None:
        if self._stop.wait(seconds):
            raise Stopped()

    def plug_is_on(self):
        return self.plug.is_on()

    def read_once(self):
        """The plug's state from one read, for the window: True, False or None."""
        return self.plug.is_on(tries=1)

    def set_plug(self, on) -> bool:
        return self.plug.switch(on)

    def plug_up_s(self):
        return self.plug.up_s()

    def computer_up_s(self):
        return uptime.over_ssh(self.device.ssh_target, self._log)

    def answers(self) -> bool:
        return self.device.has_computer and ping(self.device.host)

    def shutdown(self) -> None:
        ssh_shutdown(self.device.ssh_target, self.device.shutdown_command, self._log)


# --- the station, if it is still up -----------------------------------------------
# By process name, never by a pattern on the command line (CLAUDE.md: a -f
# pattern matches its own shell). Each ROS node's process is named after its
# entry-point script; camera_pi_power is exactly the 15 characters a name keeps.
STATION_GUI = 'station'
STATION_PROCESSES = (STATION_GUI, 'arm_power', 'camera_pi_power', 'lights')


def station_processes() -> list:
    """Which of the station's GUI and power nodes are running, by name."""
    try:
        result = subprocess.run(['ps', '-C', ','.join(STATION_PROCESSES), '-o', 'comm='],
                                capture_output=True, stdin=subprocess.DEVNULL,
                                text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return sorted(set(result.stdout.split()) & set(STATION_PROCESSES))


def chip_tool_present() -> bool:
    """Whether this machine has the chip-tool the plugs are switched with."""
    return os.access(plugs.CHIP_TOOL, os.X_OK)
