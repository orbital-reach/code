#!/usr/bin/env python3
"""Owns the myCobot's power: turns it on and off on request, and says which it is.

    ros2 run arm_station arm_power --ros-args -p plug_node:=2 \\
        -p arm_host:=192.168.50.2 -p arm_stack:=$WS/scripts/arm_stack.sh \\
        -p power_on_start:=true

Runs on the station host beside camera_pi_power, started by run_station.sh
when ros.env says this machine has the real arm and names its plug
(ARM_PLUG_NODE). The GUI never touches hardware (contracts invariant 5), so
TURN ARM ON / TURN ARM OFF publish a request and this node does the plug, the
SSH and the stack swap. A physical control panel can publish the same request.
With `power_on_start`, which only run_station.sh passes, it also switches an
arm whose plug is OFF on as it starts: the icon turns the arm on (D-026). The
station then flies the arm on the screen, ON_SCREEN, with the real arm on and
resting, until SWITCH TO REAL ARM is pressed (D-039).

    /station/arm/power_request   std_msgs/Bool    in   true = on; volatile, never latched
    /station/arm/screen_request  std_msgs/Bool    in   true = fly the arm on the
                                                       screen, false = the real arm
                                                       again (D-028); volatile too
    /station/arm/force_off       std_msgs/Empty   in   SHUT DOWN's forced off
                                                       (D-051): interrupts what
                                                       runs, cuts the plug;
                                                       volatile too
    /station/arm/restart_request std_msgs/Empty   in   RESTART EVERYTHING after
                                                       a power cut (D-080): the
                                                       arm on again, flown on
                                                       the screen; volatile too
    /station/arm/tool_request    std_msgs/String  in   a tool from power/tool.py:
                                                       restart the stack with it on
                                                       the flange (D-031); volatile
    /station/arm/screen_tool_request
                                 std_msgs/String  in   block code's tool for the arm
                                                       on the screen alone (D-057),
                                                       '' for the fitted one again;
                                                       volatile
    /station/code/enabled        std_msgs/Bool    in   transient-local; BLOCK CODE,
                                                       whose going off puts the
                                                       fitted tool back
    /station/arm/tool            std_msgs/String  out  transient-local; the tool the
                                                       station runs with now: the
                                                       screen arm's, while block
                                                       code has given it one
    /station/arm/fitted_tool     std_msgs/String  out  transient-local; the tool on
                                                       the real arm, as the TOOL
                                                       dropdown last saved it
    /station/arm/power           std_msgs/String  out  transient-local; a code
                                                       from power/arm_sequence.py
    /station/arm/tool_open       std_msgs/Bool    out  transient-local; whether a
                                                       tool request is taken now:
                                                       the TOOL dropdown greys
                                                       from this (2026-12-02)

**The request topic must never be latched**, for the camera node's reason: a
latched request would be replayed to every new subscriber, so restarting this
node would switch the arm. A request that arrives while one runs is ignored,
except the forced off, which interrupts it at its next wait (D-051): a call
already blocking - a stack swap, a chip-tool run - finishes first.

And except a tool while the station opens (2026-12-02). The start-up
check (arm_sequence.wake) reads the plug and waits for the arm's computer,
which took 8 minutes on 2026-12-02 with a plug that never answered, and it
never touches the stack: the station opens on the arm on the screen
(D-039). A tool picked meanwhile restarts the screen arm's stack at once,
on a thread of its own, saying nothing on /station/arm/power, which is the
check's. Until then the pick sat queued, unseen, until the check ended.

What it does and why is in power/arm_sequence.py; the decision is D-024; the
measurements are docs/mycobot-hardware.md section 13.
"""

import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time

from ament_index_python.packages import get_package_share_directory
from controller_manager_msgs.srv import ListControllers
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import JointState
from std_msgs.msg import Bool, Empty, String
import yaml

from arm_station.health.assessment import DEFAULT_REQUIRED_CONTROLLERS
from arm_station.power import arm_sequence as seq
from arm_station.power import tool as tools
from arm_station.power import rest_pose
from arm_station.power import uptime
from arm_station.power.plug import MatterPlug

LATCHED = QoSProfile(depth=1,
                     durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)

# Volatile on purpose - see the module docstring.
REQUEST = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)

SENSOR = QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT)

# How often an idle node pings, to say ON or OFF.
MONITOR_S = 5.0

# How long TURN ARM OFF waits for the magnet's ESP32 to say OFF (D-037)
# before going on regardless: the power cut unpowers it anyway. ESTIMATED;
# the whole path answered in about 0.15 s on 2026-10-13
# (docs/electromagnet.md section 7).
MAGNET_OFF_WAIT_S = 2.0

# How long a FAILED_* code stays up before plain ON/OFF replaces it.
FAILURE_HOLD_S = 30.0

# The exact command the arm's computer allows `er` without a password (it has
# passwordless sudo, docs/mycobot-hardware.md section 3: nothing was changed).
SHUTDOWN_COMMAND = 'sudo -n shutdown -h now'

# Readable and writable by the login the relay runs as, AND NVIDIA's getty
# gone from it. Elephant's desktop autostart makes the port 0777 ~80 s after
# power-on (s13), but nvgetty's getty is still on it then, and when it exits
# it hangs the terminal up: every other program holding the port gets EIO.
# On 2026-10-12 the relay opened the port at chmod time and died 18 ms after
# nvgetty.service "Succeeded", ~13 s later. nvgetty is Restart=no, so once it
# is inactive it stays so. Not a process match: `systemctl is-active` cannot
# match its own command line.
PORT_CHECK = ('test -r /dev/ttyTHS1 && test -w /dev/ttyTHS1 && '
              '! systemctl is-active --quiet nvgetty && echo READY')

def profile_addresses(path) -> list:
    """The <address>es a Fast DDS profile names, as station_env.sh reads
    them; none for a file that cannot be read."""
    try:
        text = Path(path).read_text(encoding='utf-8')
    except OSError:
        return []
    return re.findall(r'<address>([^<]*)</address>', text)


def host_addresses() -> set:
    """This machine's addresses, from `hostname -I` as station_env.sh reads
    them."""
    try:
        done = subprocess.run(['hostname', '-I'], capture_output=True,
                              text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return set(done.stdout.split())


def network_ready(profile=None, have=host_addresses) -> bool:
    """Whether every address this process's Fast DDS profile names is on
    the machine now (D-080).

    The profile is the one station_env.sh chose when the station opened,
    which every node it starts inherits. A node started while one of its
    addresses is gone - the router off with the emergency stop - hears
    nothing for as long as it runs, even once the address is back
    (camera-pipeline.md s9, 2026-11-24). No profile, or one that names no
    address, is always ready: ROS then uses every interface.
    """
    if profile is None:
        profile = os.environ.get('FASTRTPS_DEFAULT_PROFILES_FILE', '')
    if not profile:
        return True
    wanted = profile_addresses(profile)
    if not wanted:
        return True
    present = have()
    return all(address in present for address in wanted)


def monitored_state(screen, stack, answers):
    """What an idle node reports: ON, ON_SCREEN or OFF.

    ON_SCREEN only while this node itself put the station on the screen arm
    and the arm still answers. Without that memory a mock stack beside a live
    arm would read as OFF within one check - and the station would offer to
    turn on an arm that is on.
    """
    if stack == 'real' and answers:
        return seq.ON
    if screen and stack == 'mock' and answers:
        return seq.ON_SCREEN
    return seq.OFF


# A pose older than this is not "where the arm is".
POSE_FRESH_S = 1.0

# /joint_states from the new stack before it counts as connected.
FRESH_STATES_NEEDED = 20

LIST_CONTROLLERS_TIMEOUT_S = 3.0

# The arm's chain, in park_positions' order.
ARM_JOINTS = ('joint1', 'joint2', 'joint3', 'joint4', 'joint5', 'joint6')


def park_key(end_effector):
    """The park pose's key for what is fitted: teleop's own choice (D-029)."""
    ee = end_effector or 'none'
    return 'park_positions' if ee == 'none' else f'park_positions_{ee}'


def read_park_pose(path, end_effector='none'):
    """The park pose teleop uses with `end_effector` fitted, or None.

    In ARM_JOINTS order, from mycobot_teleop.yaml. With a gripper fitted that
    is park_positions_<end_effector>, never the bare pose, which would lay the
    gripper into the table: no pose of its own is None, and this node then
    refuses to start rather than judge "parked" by the wrong pose.
    """
    try:
        data = yaml.safe_load(Path(path).read_text(encoding='utf-8'))
        park = data['cartesian_teleop']['ros__parameters'][park_key(end_effector)]
    except (OSError, yaml.YAMLError, KeyError, TypeError):
        return None
    park = [float(v) for v in park]
    return park if len(park) == len(ARM_JOINTS) else None


def park_pose(teleop_config, end_effector='none', store=None):
    """The park pose in force for `end_effector`: SET REST POSE's if one was
    saved in `store` for it (D-035), else mycobot_teleop.yaml's. None if
    neither has one. Teleop makes the same choice at its start."""
    saved = read_park_pose(store, end_effector) if store else None
    return saved if saved is not None else read_park_pose(teleop_config, end_effector)


def within(pose, target, tolerance_rad):
    """Whether every joint of pose is within tolerance of target."""
    return all(abs(a - b) <= tolerance_rad for a, b in zip(pose, target))


class ArmLink:
    """The real plug, ping, SSH, stack and ROS calls that arm_sequence is given."""

    def __init__(self, node, plug, host, user, stack_script, park, tolerance_rad,
                 stop_event):
        self.node = node
        self.plug = plug
        self.host = host
        self.ssh_target = f'{user}@{host}'
        self.stack_script = stack_script
        self.park = park
        self.tolerance = tolerance_rad
        self._stop = stop_event
        self._log = node.get_logger()

        self._lock = threading.Lock()
        self._pose = None
        self._pose_at = None
        self._fresh_since_swap = 0
        self._controllers = node.create_client(
            ListControllers, '/controller_manager/list_controllers')
        node.create_subscription(JointState, '/joint_states', self._on_joint_states,
                                 SENSOR)
        # What is on the flange (power/tool.py's word); ArmPower keeps it.
        self.tool = None
        # What the arm on the screen carries instead, while block code has
        # given it something else (D-057): the mock stack is started with it,
        # never the real one, and it is never saved. None: the fitted tool.
        self.screen_tool = None
        # The magnet (D-037): one OFF before the power goes, and the ESP32's
        # own answer, latched, from magnet_driver.
        self._magnet_on = None
        self._magnet_pub = node.create_publisher(Bool, '/magnet/command', REQUEST)
        node.create_subscription(Bool, '/magnet/state', self._on_magnet_state,
                                 LATCHED)

    # --- time, interruptible so the node can quit, or force the arm off,
    # mid-sequence (`stop_event` is the node's interrupt, D-051) ------------

    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds) -> None:
        if self._stop.wait(seconds):
            raise seq.Stopped()

    # --- the plug -----------------------------------------------------------

    def plug_is_on(self):
        return self.plug.is_on()

    def set_plug(self, on) -> bool:
        return self.plug.switch(on)

    def plug_up_s(self):
        return self.plug.up_s()

    # --- the arm's computer ---------------------------------------------------

    def answers(self) -> bool:
        result = subprocess.run(['ping', '-c1', '-W1', self.host],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, check=False)
        return result.returncode == 0

    def computer_up_s(self):
        return uptime.over_ssh(self.ssh_target, self._log)

    def _ssh(self, command, timeout=30):
        return subprocess.run(
            ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
             self.ssh_target, command],
            capture_output=True, stdin=subprocess.DEVNULL, text=True,
            timeout=timeout, check=False)

    def shutdown(self) -> None:
        """Ask the Jetson to halt. Raises ShutdownRefused only when it certainly did not."""
        try:
            result = self._ssh(SHUTDOWN_COMMAND)
        except subprocess.TimeoutExpired:
            self._log.warn('ssh shutdown timed out; judging by ping')
            return
        err = result.stderr.strip()
        if result.returncode == 0:
            return
        if 'password is required' in err or 'Permission denied' in err:
            self._log.error(f'{self.ssh_target} refused the shutdown: {err}')
            raise seq.ShutdownRefused(err)
        # 255 from the Jetson dropping the connection as it goes down is the
        # usual answer to a shutdown that worked (s13). Ping decides.
        self._log.info(f'ssh shutdown exited {result.returncode}; judging by ping')

    def network_ready(self) -> bool:
        return network_ready()

    def port_ready(self) -> bool:
        try:
            result = self._ssh(PORT_CHECK, timeout=15)
        except subprocess.TimeoutExpired:
            return False
        return result.stdout.strip() == 'READY'

    # --- the station's arm stack ----------------------------------------------

    def stack_mode(self) -> str:
        try:
            result = subprocess.run(['bash', self.stack_script, 'status'],
                                    capture_output=True, stdin=subprocess.DEVNULL,
                                    text=True, timeout=30, check=False)
        except subprocess.TimeoutExpired:
            return 'none'
        mode = result.stdout.strip()
        return mode if mode in ('real', 'mock') else 'none'

    def swap_stack(self, mode) -> int:
        self._log.info(f'arm stack -> {mode}')
        with self._lock:
            self._fresh_since_swap = 0
        # arm_stack.sh reads the tool from ARM_END_EFFECTOR: the fitted one,
        # from this process's environment, unless the screen arm has its own.
        env = None
        if mode == 'mock' and self.screen_tool:
            env = dict(os.environ, ARM_END_EFFECTOR=self.screen_tool)
        try:
            result = subprocess.run(['bash', self.stack_script, mode],
                                    capture_output=True, stdin=subprocess.DEVNULL,
                                    text=True, timeout=180, check=False, env=env)
        except subprocess.TimeoutExpired:
            self._log.error(f'arm_stack.sh {mode} did not finish in 180 s')
            return 124
        if result.returncode != 0:
            self._log.error(f'arm_stack.sh {mode} exited {result.returncode}: '
                            f'{result.stderr.strip()[-300:]}')
        with self._lock:
            # Anything that arrived while the old stack was coming down does
            # not count for the new one.
            self._fresh_since_swap = 0
        return result.returncode

    # --- what the arm reports ---------------------------------------------------

    def _on_joint_states(self, msg) -> None:
        positions = dict(zip(msg.name, msg.position))
        if not all(name in positions for name in ARM_JOINTS):
            return
        with self._lock:
            self._pose = [float(positions[name]) for name in ARM_JOINTS]
            self._pose_at = time.monotonic()
            self._fresh_since_swap += 1

    def _on_magnet_state(self, msg) -> None:
        with self._lock:
            self._magnet_on = bool(msg.data)

    def release_tool(self) -> None:
        """Switch the magnet OFF if it is the tool; wait briefly to hear it."""
        if self.tool != 'magnet':
            return
        self._magnet_pub.publish(Bool(data=False))
        end = self.now() + MAGNET_OFF_WAIT_S
        while self.now() < end:
            with self._lock:
                if self._magnet_on is False:
                    self._log.info('the magnet is OFF')
                    return
            self.sleep(0.1)
        self._log.warning(
            'the magnet did not say OFF; going on - the power cut unpowers it')

    def at_park(self):
        """True or False from a fresh pose, or None without one."""
        with self._lock:
            pose, at = self._pose, self._pose_at
        if pose is None or at is None or time.monotonic() - at > POSE_FRESH_S:
            return None
        return within(pose, self.park, self.tolerance)

    def _controllers_active(self) -> bool:
        if not self._controllers.service_is_ready():
            return False
        future = self._controllers.call_async(ListControllers.Request())
        deadline = time.monotonic() + LIST_CONTROLLERS_TIMEOUT_S
        while not future.done():
            if time.monotonic() > deadline:
                future.cancel()
                self._controllers.remove_pending_request(future)
                return False
            self.sleep(0.05)
        try:
            states = {c.name: c.state for c in future.result().controller}
        except Exception:                                  # noqa: BLE001
            return False
        return all(states.get(name) == 'active'
                   for name in DEFAULT_REQUIRED_CONTROLLERS)

    def arm_ready(self) -> bool:
        with self._lock:
            fresh = self._fresh_since_swap
        return (fresh >= FRESH_STATES_NEEDED and self.stack_mode() == 'real'
                and self._controllers_active())


class ArmPower(Node):

    def __init__(self):
        super().__init__('arm_power')
        plug_node = int(self.declare_parameter('plug_node', 2).value)
        plug_endpoint = int(self.declare_parameter('plug_endpoint', 1).value)
        host = self.declare_parameter('arm_host', '192.168.50.2').value
        user = self.declare_parameter('arm_user', 'er').value
        stack_script = self.declare_parameter(
            'arm_stack', str(Path.home() / 'arm_ws/scripts/arm_stack.sh')).value
        teleop_config = self.declare_parameter(
            'teleop_config',
            str(Path(get_package_share_directory('arm_hardware'))
                / 'config' / 'mycobot_teleop.yaml')).value
        tolerance_deg = float(self.declare_parameter('park_tolerance_deg', 3.0).value)
        # What is on the flange (ARM_END_EFFECTOR, passed by run_station.sh):
        # it picks the park pose, as it does for teleop.
        end_effector = str(self.declare_parameter('end_effector', 'none').value or 'none')
        # Off unless asked: only the station's launcher switches the arm on,
        # and opens on the screen arm beside it (D-039).
        self._power_on_start = bool(
            self.declare_parameter('power_on_start', False).value)

        self._teleop_config = teleop_config
        self._tool = end_effector
        # SET REST POSE's poses (D-035), which win over the shipped ones.
        self._rest_store = str(self.declare_parameter(
            'rest_store', str(rest_pose.rest_poses_file())).value)
        park = park_pose(teleop_config, end_effector, self._rest_store)
        if park is None:
            raise RuntimeError(
                f'no usable {park_key(end_effector)} in {teleop_config}: '
                'without the park pose this node could never tell whether the '
                'arm is resting')

        self._stop = threading.Event()
        # Set by stop() and by a forced off: the sequence running stops at
        # its next wait (ArmLink.sleep raises Stopped).
        self._interrupt = threading.Event()
        self._requested = threading.Event()
        # ('power', on), ('screen', on), ('tool', name), ('screen_tool',
        # name) or ('restart', True): the latest request, run next.
        self._wanted = None
        # SHUT DOWN's forced off (D-051): asked, and running.
        self._force_wanted = False
        self._forcing = False
        # Whether this node put the station on the screen arm (D-028).
        self._screen = False
        # Whether came_up has run since the arm last answered: once per time
        # it comes up, so a port that never opens is not waited on again and
        # again, holding the node busy, until the arm has gone and come back.
        self._came_up_tried = False
        plug = MatterPlug(plug_node, plug_endpoint, self.get_logger(),
                          name="the arm's plug")
        self._link = ArmLink(self, plug, host, user, stack_script, park,
                             math.radians(tolerance_deg), self._interrupt)
        self._link.tool = end_effector
        self._state = None
        self._failed_at = None
        self._lock = threading.Lock()
        # A tool picked during the start-up check (2026-12-02): taken beside
        # it, on its own thread. _swap_lock keeps that swap and everything
        # the loop runs after the check from ever overlapping.
        self._waking = False
        self._lane_busy = False
        self._lane_guard = threading.Lock()
        self._swap_lock = threading.Lock()
        self._tool_open = None
        self._open_lock = threading.Lock()

        self._pub = self.create_publisher(String, '/station/arm/power', LATCHED)
        self._tool_open_pub = self.create_publisher(Bool, '/station/arm/tool_open',
                                                    LATCHED)
        self.create_subscription(Bool, '/station/arm/power_request',
                                 self._on_request, REQUEST)
        self.create_subscription(Bool, '/station/arm/screen_request',
                                 self._on_screen_request, REQUEST)
        self.create_subscription(Empty, '/station/arm/force_off',
                                 self._on_force_off, REQUEST)
        # RESTART EVERYTHING (D-080), after the emergency stop cut the power.
        self.create_subscription(Empty, '/station/arm/restart_request',
                                 self._on_restart, REQUEST)
        self._tool_pub = self.create_publisher(String, '/station/arm/tool', LATCHED)
        self._fitted_pub = self.create_publisher(String, '/station/arm/fitted_tool',
                                                 LATCHED)
        self.create_subscription(String, '/station/arm/tool_request',
                                 self._on_tool_request, REQUEST)
        # Block code's tool for the arm on the screen (D-057), and BLOCK CODE
        # itself: the screen tool lasts only while it is on.
        self._code_on = False
        self.create_subscription(String, '/station/arm/screen_tool_request',
                                 self._on_screen_tool_request, REQUEST)
        self.create_subscription(Bool, '/station/code/enabled', self._on_code, LATCHED)
        # SET REST POSE changed teleop's park pose (D-035): judge 'parked'
        # by the new one from now on, or OFF would wait for the old.
        self.create_subscription(String, '/arm_teleop/park_result',
                                 self._on_park_result, REQUEST)
        self._publish_tool()
        self._report(seq.UNKNOWN)

        # Pings, SSH and the stack swap block for seconds to minutes, so they
        # run here rather than in a ROS callback, where they would stop the
        # executor delivering the very /joint_states this waits for.
        self._worker = threading.Thread(target=self._run, name='arm_power',
                                        daemon=True)
        self._worker.start()

    def _on_request(self, msg) -> None:
        self._ask(('power', bool(msg.data)))

    def _on_screen_request(self, msg) -> None:
        self._ask(('screen', bool(msg.data)))

    def _on_restart(self, _msg) -> None:
        self._ask(('restart', True))

    def _on_tool_request(self, msg) -> None:
        self._ask(('tool', str(msg.data)))

    def _on_screen_tool_request(self, msg) -> None:
        self._ask(('screen_tool', str(msg.data)))

    def _on_code(self, msg) -> None:
        self._code_on = bool(msg.data)
        if not self._code_on and self._link.screen_tool:
            # Dropped if busy; the idle check puts it back then.
            self._ask(('screen_tool', ''))

    def _on_force_off(self, msg) -> None:
        if self._forcing:
            self.get_logger().info('arm power: already forcing off')
            return
        self.get_logger().warning('arm power: FORCED OFF requested')
        self._force_wanted = True
        self._interrupt.set()
        self._requested.set()

    def _on_park_result(self, msg) -> None:
        if msg.data != 'SET':
            return
        park = park_pose(self._teleop_config, self._tool, self._rest_store)
        if park is None:
            return
        self._link.park = park
        self.get_logger().info(
            f'rest pose set for {self._tool}: {[round(v, 4) for v in park]}')

    def _publish_tool(self) -> None:
        self._tool_pub.publish(String(data=self._link.screen_tool or self._tool))
        self._fitted_pub.publish(String(data=self._tool))

    def _ask(self, wanted) -> None:
        if wanted[0] == 'tool' and self._waking:
            self._change_tool_beside(wanted[1])
            return
        if self._state in seq.BUSY:
            self.get_logger().info('arm power: busy; ignoring a request')
            return
        self._wanted = wanted
        self._requested.set()

    def _report(self, state) -> None:
        with self._lock:
            if state == self._state:
                return
            self._state = state
            self._failed_at = time.monotonic() if state in seq.FAILED else None
        self.get_logger().info(f'arm power: {state}')
        self._pub.publish(String(data=state))
        self._publish_tool_open()

    def _publish_tool_open(self) -> None:
        """Say whether a tool request is taken now; only when that changes."""
        with self._open_lock:
            taken = not self._lane_busy and (self._waking or self._state not in seq.BUSY)
            if taken == self._tool_open:
                return
            self._tool_open = taken
            self._tool_open_pub.publish(Bool(data=taken))

    def _run(self) -> None:
        if self._power_on_start and not self._wake():
            return
        while not self._stop.is_set():
            # A tool change begun beside the start-up check finishes first.
            with self._swap_lock:
                if self._requested.is_set():
                    self._requested.clear()
                    if self._stop.is_set():
                        return
                    if self._force_wanted:
                        if not self._force_off():
                            return
                    elif not self._serve(self._wanted):
                        return
                elif not self._monitor():
                    return
            self._requested.wait(MONITOR_S)

    def _wake(self) -> bool:
        """The start-up check, a tool taken beside it. False if quitting."""
        self._waking = True
        self._publish_tool_open()
        try:
            return self._sequence(seq.wake, 'switching the arm on as the station opens')
        finally:
            self._waking = False
            self._publish_tool_open()

    def _serve(self, wanted) -> bool:
        """Run what was asked for. False if the node is quitting."""
        kind, on = wanted
        if kind == 'screen_tool':
            return self._change_screen_tool(on)
        # Anything else ends the screen arm's own tool: a new tool, the real
        # arm, the power, or the screen arm again, all start from the fitted.
        self._drop_screen_tool()
        if kind == 'tool':
            return self._change_tool(on)
        if kind == 'restart':
            return self._sequence(seq.back_on, 'restart everything requested')
        if kind == 'power' and on:
            return self._sequence(seq.turn_on, 'turn arm on requested')
        if kind == 'power':
            return self._sequence(seq.turn_off, 'turn arm off requested')
        if on == self._screen:
            self.get_logger().info(
                'already on the ' + ('screen' if on else 'real') + ' arm')
            return True
        if on:
            return self._sequence(seq.to_screen, 'the arm on the screen requested')
        return self._sequence(seq.to_real, 'the real arm again requested')

    def _change_tool(self, tool) -> bool:
        """Save the new tool, take its PARK pose, restart the stack with it."""
        if not self._take_tool(tool):
            return True
        screen = self._screen
        return self._sequence(
            lambda io, report: seq.change_tool(io, report, screen=screen),
            f'the tool changed to {tool}')

    def _take_tool(self, tool) -> bool:
        """
        Save the new tool and take its PARK pose. False if nothing changed.

        A tool PARK has no pose for is refused before anything changes:
        this node judges 'parked' by that pose, and teleop drives to it.
        """
        if tool not in tools.TOOLS:
            self.get_logger().error(f'not a tool the station knows: {tool!r}')
            return False
        if tool == self._tool:
            self.get_logger().info(f'{tool} is already the tool')
            self._publish_tool()
            return False
        park = park_pose(self._teleop_config, tool, self._rest_store)
        if park is None:
            self.get_logger().error(
                f'no usable {park_key(tool)} in {self._teleop_config}: '
                f'not changing to {tool}, which PARK could not clear')
            return False
        tools.save_tool(tool)
        # arm_stack.sh reads it from here first (station_env.sh), and from
        # the saved file at the next icon start.
        os.environ['ARM_END_EFFECTOR'] = tool
        self._link.park = park
        self._link.tool = tool
        self._tool = tool
        self._publish_tool()
        return True

    def _change_tool_beside(self, tool) -> None:
        """
        A tool picked during the start-up check: the screen arm gets it now.

        Only the arm on the screen's stack is restarted, as change_tool does
        for a station on the screen arm; the check goes on beside it, and
        reads nothing of the stack until its last step, which waits for the
        mock stack to be up. One at a time: a pick while one runs is ignored,
        and the dropdown is greyed meanwhile (/station/arm/tool_open).
        """
        with self._lane_guard:
            if self._lane_busy:
                self.get_logger().info('arm power: changing the tool already; '
                                       'ignoring a request')
                return
            self._lane_busy = True
        self._publish_tool_open()
        threading.Thread(target=self._run_beside, args=(tool,),
                         name='arm_power_tool', daemon=True).start()

    def _run_beside(self, tool) -> None:
        try:
            with self._swap_lock:
                self._drop_screen_tool()
                if not self._take_tool(tool):
                    return
                self.get_logger().info(
                    f'the tool changed to {tool} during the start-up check: '
                    'the arm on the screen gets it now')
                if self._link.swap_stack('mock') != 0:
                    self.get_logger().error(
                        f'the arm on the screen did not restart with the {tool}')
        finally:
            with self._lane_guard:
                self._lane_busy = False
            self._publish_tool_open()

    def _drop_screen_tool(self) -> None:
        """Forget block code's tool, without restarting anything: the next
        stack started has the fitted one."""
        if self._link.screen_tool:
            self.get_logger().info(
                f"the screen arm's {self._link.screen_tool} goes; "
                f'{self._tool} is on the arm')
            self._link.screen_tool = None
            self._publish_tool()

    def _change_screen_tool(self, tool) -> bool:
        """Block code's tool for the arm on the screen (D-057): restart the
        screen arm's stack with it, saving nothing. '' puts the fitted tool
        back. Only on the screen arm, with BLOCK CODE on; never the real arm.
        """
        wanted = tool or None
        if wanted is not None and wanted not in tools.TOOLS:
            self.get_logger().error(f'not a tool the station knows: {tool!r}')
            self._publish_tool()
            return True
        if wanted == self._tool:
            wanted = None
        if wanted is not None and not (self._screen and self._code_on):
            self.get_logger().warning(
                f'block code asked for the {wanted} away from the screen arm, '
                'or with BLOCK CODE off: refused')
            self._publish_tool()
            return True
        if wanted == self._link.screen_tool:
            self._publish_tool()
            return True
        if not self._screen:
            self._drop_screen_tool()
            return True
        self._link.screen_tool = wanted
        self._publish_tool()
        return self._sequence(
            lambda io, report: seq.change_tool(io, report, screen=True),
            f"the screen arm's tool changed to {wanted or self._tool}"
            + ('' if wanted else ' (the fitted one)'))

    def _force_off(self) -> bool:
        """SHUT DOWN's forced off (D-051). False if the node is quitting."""
        self._forcing = True
        self._force_wanted = False
        self._interrupt.clear()
        self._drop_screen_tool()
        try:
            return self._sequence(seq.force_off, 'forcing the arm off')
        finally:
            self._forcing = False

    def _sequence(self, run, what) -> bool:
        """Run one of arm_sequence's sequences. False if the node is quitting."""
        self.get_logger().info(what)
        try:
            last = run(self._link, self._report)
        except seq.Stopped:
            if not self._stop.is_set():
                # A forced off interrupted it; _run starts that next.
                self.get_logger().warning(
                    f'interrupted during {self._state} for a forced off')
                return True
            if self._state in seq.BUSY:
                self.get_logger().error(
                    f'stopped during {self._state}; the arm may be left '
                    'half way. Check it before turning it on or off again.')
            return False
        # A failure leaves the screen flag as it was: a failed return to the
        # real arm still has the station on the screen arm, and the monitor
        # says which once the failure has been shown.
        if last == seq.ON_SCREEN:
            self._screen = True
        elif last in seq.CONNECTED or last == seq.OFF:
            self._screen = False
        return True

    def _monitor(self) -> bool:
        """The idle check. False if the node is quitting."""
        if (self._failed_at is not None
                and time.monotonic() - self._failed_at < FAILURE_HOLD_S):
            return True
        stack, answers = self._link.stack_mode(), self._link.answers()
        state = monitored_state(self._screen, stack, answers)
        if state != seq.ON_SCREEN:
            self._screen = False
            self._drop_screen_tool()
        elif self._link.screen_tool and not self._code_on:
            # BLOCK CODE went off while something else ran.
            return self._change_screen_tool('')
        if not answers:
            self._came_up_tried = False
        elif state == seq.OFF and stack == 'mock' and not self._came_up_tried:
            # An arm that answers is not OFF: arm_sequence.came_up.
            self._came_up_tried = True
            return self._sequence(
                seq.came_up, 'the arm answers on the screen arm\'s stack')
        self._report(state)
        return True

    def stop(self) -> None:
        self._stop.set()
        self._interrupt.set()
        self._requested.set()
        self._worker.join(timeout=3.0)


def main():
    rclpy.init()
    node = ArmPower()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.stop()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
