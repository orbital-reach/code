#!/usr/bin/env python3
"""Owns the camera Pi's power: restarts it on request, and says whether it is up.

    ros2 run arm_station camera_pi_power
    ros2 run arm_station camera_pi_power --ros-args -p wake_on_start:=true

Runs on the station host, beside the supervisor. The GUI never touches
hardware (contracts invariant 5), so the RESTART CAMERAS button publishes a
request and this node does the SSH and switches the plug. The station's SHUT
DOWN button asks it to turn the Pi off and leave it off, and run_station.sh
starts it with `wake_on_start`, which switches the Pi back on if its plug is
off (D-025).

    /station/camera_pi/restart   std_msgs/Empty   in   volatile, never latched
    /station/camera_pi/shutdown  std_msgs/Empty   in   volatile, never latched
    /station/camera_pi/force_off std_msgs/Empty   in   SHUT DOWN's forced off
                                                        (D-051); volatile too
    /station/camera_pi/wake      std_msgs/Empty   in   RESTART EVERYTHING after a
                                                        power cut (D-080): what
                                                        wake_on_start does;
                                                        volatile too
    /station/camera_pi/power     std_msgs/String  out  transient-local; a code
                                                        from power/sequence.py

**The request topics must never be latched.** A latched request would be
replayed to every new subscriber, so restarting this node would restart the
Pi, or turn it off. A request that arrives while one is running is ignored,
except the forced off, which interrupts it at its next wait (D-051): a call
already blocking - an ssh, a chip-tool run - finishes first.

What the restart does and why is in power/sequence.py. What it needs outside
this repo, once per machine, is in docs/remote-power.md sections 14 and 15:
an SSH key on the Pi, a sudoers line letting that key run exactly
`shutdown -h now`, and the plug paired to this host's `chip-tool`.
"""

import subprocess
import threading
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Empty, String

from arm_station.power import sequence
from arm_station.power import uptime
# read_on_off and command_succeeded are re-exported: test_camera_pi_power.py
# reads them from here.
from arm_station.power.plug import (command_succeeded, MatterPlug,  # noqa: F401
                                    read_on_off)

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

class PiLink:
    """The real ping, SSH and plug calls that sequence.restart() is given."""

    def __init__(self, pi_host, ssh_target, plug_node, plug_endpoint,
                 stop_event, log):
        self.pi_host = pi_host
        self.ssh_target = ssh_target
        self.plug = MatterPlug(plug_node, plug_endpoint, log)
        self._stop = stop_event
        self._log = log

    # --- time, interruptible so the node can quit, or force the Pi off,
    # mid-restart (`stop_event` is the node's interrupt, D-051) -------------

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

    # --- the plug (power/plug.py) ---------------------------------------------

    def plug_is_on(self):
        """The plug's state: True, False, or None when it cannot be read."""
        state = self.plug.is_on()
        if state is None:
            self._log.error('not shutting the camera Pi down without its plug')
        return state

    def set_plug(self, on) -> bool:
        return self.plug.switch(on)

    def plug_up_s(self):
        return self.plug.up_s()

    def computer_up_s(self):
        return uptime.over_ssh(self.ssh_target, self._log)


class CameraPiPower(Node):

    def __init__(self):
        super().__init__('camera_pi_power')
        pi_host = self.declare_parameter('pi_host', '192.168.0.246').value
        pi_user = self.declare_parameter('pi_user', 'orbitalreach').value
        # The Matter node id chip-tool paired the plug as, and its outlet.
        plug_node = self.declare_parameter('plug_node', 1).value
        plug_endpoint = self.declare_parameter('plug_endpoint', 1).value
        # Off unless asked: only the station's launcher switches a Pi on.
        self._wake_on_start = bool(
            self.declare_parameter('wake_on_start', False).value)

        self._stop = threading.Event()
        # Set by stop() and by a forced off: the sequence running stops at
        # its next wait (PiLink.sleep raises Stopped).
        self._interrupt = threading.Event()
        self._requested = threading.Event()
        # SHUT DOWN's forced off (D-051): asked, and running.
        self._force_wanted = False
        self._forcing = False
        # What the last request asked for: sequence.restart, shut_down or wake.
        self._wanted = sequence.restart
        self._link = PiLink(pi_host, f'{pi_user}@{pi_host}', plug_node,
                            plug_endpoint, self._interrupt, self.get_logger())
        self._state = None
        self._failed_at = None
        self._lock = threading.Lock()

        self._pub = self.create_publisher(String, '/station/camera_pi/power', LATCHED)
        self.create_subscription(Empty, '/station/camera_pi/restart',
                                 lambda msg: self._on_request(sequence.restart),
                                 REQUEST)
        self.create_subscription(Empty, '/station/camera_pi/shutdown',
                                 lambda msg: self._on_request(sequence.shut_down),
                                 REQUEST)
        self.create_subscription(Empty, '/station/camera_pi/force_off',
                                 lambda msg: self._on_force_off(), REQUEST)
        # RESTART EVERYTHING (D-080). The Pi's plug comes back on by itself
        # after a cut, so this is usually nothing: wake leaves a silent Pi on
        # a live plug to boot.
        self.create_subscription(Empty, '/station/camera_pi/wake',
                                 lambda msg: self._on_request(sequence.wake),
                                 REQUEST)
        self._report(sequence.UNKNOWN)

        # Pings and SSH block for seconds, so they run here rather than in a
        # ROS callback, where they would hold up the executor.
        self._worker = threading.Thread(target=self._run, name='camera_pi_power',
                                        daemon=True)
        self._worker.start()

    def _on_request(self, run) -> None:
        if self._state in sequence.BUSY:
            self.get_logger().info('already under way; ignoring a request')
            return
        self._wanted = run
        self._requested.set()

    def _on_force_off(self) -> None:
        if self._forcing:
            self.get_logger().info('already forcing the camera Pi off')
            return
        self.get_logger().warning('camera Pi: FORCED OFF requested')
        self._force_wanted = True
        self._interrupt.set()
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
        if self._wake_on_start and not self._sequence(sequence.wake):
            return
        while not self._stop.is_set():
            if self._requested.is_set():
                self._requested.clear()
                # stop() sets _requested too, to cut the wait short. Checked
                # again here so that quitting can never start a restart.
                if self._stop.is_set():
                    return
                if self._force_wanted:
                    if not self._force_off():
                        return
                elif not self._sequence(self._wanted):
                    return
            else:
                self._monitor()
            self._requested.wait(MONITOR_S)

    def _force_off(self) -> bool:
        """SHUT DOWN's forced off (D-051). False if the node is quitting."""
        self._forcing = True
        self._force_wanted = False
        self._interrupt.clear()
        try:
            return self._sequence(sequence.force_off)
        finally:
            self._forcing = False

    def _sequence(self, run) -> bool:
        """Run one of power/sequence.py's sequences. False if the node is quitting."""
        self.get_logger().info(f'{run.__name__} requested')
        try:
            run(self._link, self._report)
        except sequence.Stopped:
            if not self._stop.is_set():
                # A forced off interrupted it; _run starts that next.
                self.get_logger().warning(
                    f'interrupted during {self._state} for a forced off')
                return True
            if self._state in (sequence.STOPPING, sequence.WAKING):
                self.get_logger().error(
                    f'stopped during {run.__name__}; the camera Pi may be left '
                    'off. Turn it on with scripts/pi_wake.sh')
            return False
        return True

    def _monitor(self) -> None:
        if (self._failed_at is not None
                and time.monotonic() - self._failed_at < FAILURE_HOLD_S):
            return
        self._report(sequence.UP if self._link.answers() else sequence.OFF)

    def stop(self) -> None:
        self._stop.set()
        self._interrupt.set()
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
