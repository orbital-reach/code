#!/usr/bin/env python3
"""Owns the camera Pi's power: restarts it on request, and says whether it is up.

    ros2 run arm_station camera_pi_power

Runs on the station host, beside the supervisor. The GUI never touches
hardware (contracts invariant 5), so the RESTART CAMERAS button publishes a
request and this node does the SSH and switches the plug.

    /station/camera_pi/restart  std_msgs/Empty   in   volatile, never latched
    /station/camera_pi/power    std_msgs/String  out  transient-local; a code
                                                       from power/sequence.py

**The request topic must never be latched.** A latched request would be
replayed to every new subscriber, so restarting this node would restart the
Pi. A request that arrives while one is running is ignored.

What the restart does and why is in power/sequence.py. What it needs outside
this repo, once per machine, is in docs/remote-power.md sections 14 and 15:
an SSH key on the Pi, a sudoers line letting that key run exactly
`shutdown -h now`, and the plug paired to this host's `chip-tool`.
"""

import re
import subprocess
import threading
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Empty, String

from arm_station.power import sequence

LATCHED = QoSProfile(depth=1,
                     durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)

# Volatile on purpose - see the module docstring.
REQUEST = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)

# How often an idle node pings, to say UP or OFF.
MONITOR_S = 5.0

# How long a FAILED_* code stays up before plain UP/OFF replaces it, so that
# the button has time to say what went wrong.
FAILURE_HOLD_S = 30.0

# The exact command the sudoers line on the Pi allows. It is the one stages 1
# and 2 of docs/remote-power.md were tested with. Change one, change both.
SHUTDOWN_COMMAND = 'sudo -n /usr/sbin/shutdown -h now'

# By full path: /snap/bin is not on the PATH the desktop icon's `env -i`
# launch gives this node.
CHIP_TOOL = '/snap/bin/chip-tool'

# The plug answers in about 2.3 s. Allow for a slow Wi-Fi reconnect, and no
# more: a hung chip-tool must not hold the restart forever.
CHIP_TOOL_TIMEOUT_S = 45.0

# chip-tool colours its log even into a pipe.
_ANSI = re.compile(r'\x1b\[[0-9;]*m')
_ON_OFF = re.compile(r'Data = (true|false),')
_SUCCESS = 'status = 0x00 (SUCCESS)'


def read_on_off(output):
    """True or False from `chip-tool onoff read on-off`'s log, None if absent."""
    found = _ON_OFF.findall(_ANSI.sub('', output))
    if len(found) != 1:
        return None
    return found[0] == 'true'


def command_succeeded(output):
    """Whether `chip-tool onoff on|off`'s log carries the plug's SUCCESS."""
    return _SUCCESS in _ANSI.sub('', output)


class PiLink:
    """The real ping, SSH and plug calls that sequence.restart() is given."""

    def __init__(self, pi_host, ssh_target, plug_node, plug_endpoint,
                 stop_event, log):
        self.pi_host = pi_host
        self.ssh_target = ssh_target
        self.plug_node = str(plug_node)
        self.plug_endpoint = str(plug_endpoint)
        self._stop = stop_event
        self._log = log

    # --- time, interruptible so the node can quit mid-restart --------------

    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds) -> None:
        if self._stop.wait(seconds):
            raise sequence.Stopped()

    # --- the Pi ------------------------------------------------------------

    def answers(self) -> bool:
        result = subprocess.run(['ping', '-c1', '-W1', self.pi_host],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, check=False)
        return result.returncode == 0

    def shutdown(self) -> None:
        """Ask the Pi to halt. Raises ShutdownRefused only when it certainly did not."""
        try:
            result = subprocess.run(
                ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
                 self.ssh_target, SHUTDOWN_COMMAND],
                capture_output=True, text=True, timeout=30, check=False)
        except subprocess.TimeoutExpired:
            self._log.warn('ssh shutdown timed out; judging by ping')
            return
        err = result.stderr.strip()
        if result.returncode == 0:
            return
        # The two answers that mean nothing was done. Everything else,
        # including 255 from the Pi dropping the connection as it goes down,
        # is left for ping to judge.
        if 'password is required' in err or 'Permission denied' in err:
            self._log.error(f'{self.ssh_target} refused the shutdown: {err} '
                            '- see docs/remote-power.md section 14')
            raise sequence.ShutdownRefused(err)
        self._log.warn(f'ssh shutdown exited {result.returncode} ({err}); '
                       'judging by ping')

    # --- the plug ----------------------------------------------------------

    def _chip_tool(self, *args):
        """chip-tool's log, or '' if it could not be run.

        Its output must come back through a pipe, never a file: the snap is
        denied any file it inherits (AppArmor `file_inherit`), and then prints
        nothing and still exits 0 (docs/remote-power.md section 15). That is
        also why nothing here trusts its exit code alone.
        """
        try:
            result = subprocess.run([CHIP_TOOL, *args], capture_output=True,
                                    stdin=subprocess.DEVNULL, text=True,
                                    timeout=CHIP_TOOL_TIMEOUT_S, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            self._log.warn(f'chip-tool {" ".join(args)}: {error}')
            return ''
        return result.stdout + result.stderr

    def plug_is_on(self):
        """The plug's state: True, False, or None when it cannot be read."""
        state = read_on_off(self._chip_tool('onoff', 'read', 'on-off',
                                            self.plug_node, self.plug_endpoint))
        if state is None:
            self._log.error(f'the plug (Matter node {self.plug_node}) did not '
                            'answer; not shutting the Pi down')
        else:
            self._log.info(f'the plug reads {"ON" if state else "OFF"}')
        return state

    def set_plug(self, on) -> bool:
        word = 'on' if on else 'off'
        done = command_succeeded(self._chip_tool('onoff', word, self.plug_node,
                                                 self.plug_endpoint))
        if done:
            self._log.info(f'plug switched {word}')
        else:
            self._log.error(f'the plug did not confirm switching {word}')
        return done


class CameraPiPower(Node):

    def __init__(self):
        super().__init__('camera_pi_power')
        pi_host = self.declare_parameter('pi_host', '192.168.0.246').value
        pi_user = self.declare_parameter('pi_user', 'orbitalreach').value
        # The Matter node id chip-tool paired the plug as, and its outlet.
        plug_node = self.declare_parameter('plug_node', 1).value
        plug_endpoint = self.declare_parameter('plug_endpoint', 1).value

        self._stop = threading.Event()
        self._requested = threading.Event()
        self._link = PiLink(pi_host, f'{pi_user}@{pi_host}', plug_node,
                            plug_endpoint, self._stop, self.get_logger())
        self._state = None
        self._failed_at = None
        self._lock = threading.Lock()

        self._pub = self.create_publisher(String, '/station/camera_pi/power', LATCHED)
        self.create_subscription(Empty, '/station/camera_pi/restart',
                                 self._on_request, REQUEST)
        self._report(sequence.UNKNOWN)

        # Pings and SSH block for seconds, so they run here rather than in a
        # ROS callback, where they would hold up the executor.
        self._worker = threading.Thread(target=self._run, name='camera_pi_power',
                                        daemon=True)
        self._worker.start()

    def _on_request(self, _msg) -> None:
        if self._state in sequence.BUSY:
            self.get_logger().info('restart already under way; ignoring')
            return
        self._requested.set()

    def _report(self, state) -> None:
        with self._lock:
            if state == self._state:
                return
            self._state = state
            self._failed_at = time.monotonic() if state in sequence.FAILED else None
        self.get_logger().info(f'camera Pi: {state}')
        self._pub.publish(String(data=state))

    def _run(self) -> None:
        while not self._stop.is_set():
            if self._requested.is_set():
                self._requested.clear()
                # stop() sets _requested too, to cut the wait short. Checked
                # again here so that quitting can never start a restart.
                if self._stop.is_set():
                    return
                self.get_logger().info('restart requested')
                try:
                    sequence.restart(self._link, self._report)
                except sequence.Stopped:
                    if self._state in (sequence.STOPPING, sequence.WAKING):
                        self.get_logger().error(
                            'stopped mid-restart; the camera Pi may be left off. '
                            'Turn it on with scripts/pi_wake.sh')
                    return
            else:
                self._monitor()
            self._requested.wait(MONITOR_S)

    def _monitor(self) -> None:
        if (self._failed_at is not None
                and time.monotonic() - self._failed_at < FAILURE_HOLD_S):
            return
        self._report(sequence.UP if self._link.answers() else sequence.OFF)

    def stop(self) -> None:
        self._stop.set()
        self._requested.set()
        self._worker.join(timeout=3.0)


def main():
    rclpy.init()
    node = CameraPiPower()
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
