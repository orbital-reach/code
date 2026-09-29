#!/usr/bin/env python3
"""Owns the camera Pi's power: restarts it on request, and says whether it is up.

    ros2 run arm_station camera_pi_power

Runs on the station host, beside the supervisor. The GUI never touches
hardware (contracts invariant 5), so the RESTART CAMERAS button publishes a
request and this node does the SSH and the relay.

    /station/camera_pi/restart  std_msgs/Empty   in   volatile, never latched
    /station/camera_pi/power    std_msgs/String  out  transient-local; a code
                                                       from power/sequence.py

**The request topic must never be latched.** A latched request would be
replayed to every new subscriber, so restarting this node would restart the
Pi. A request that arrives while one is running is ignored.

What the restart does and why is in power/sequence.py. What it needs outside
this repo, once per machine, is in docs/remote-power.md section 14: an SSH
key on the Pi, and a sudoers line letting that key run exactly
`shutdown -h now`.
"""

import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import rclpy
import yaml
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

WAKE_BUTTON = '/button/Wake%20Pi'


class PiLink:
    """The real ping, SSH and ESP32 calls that sequence.restart() is given."""

    def __init__(self, pi_host, ssh_target, esp_host, password, stop_event, log):
        self.pi_host = pi_host
        self.ssh_target = ssh_target
        self.esp_host = esp_host
        self._password = password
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

    # --- the ESP32 ---------------------------------------------------------

    def _request(self, path, press) -> int:
        if self._password is None:
            return 0
        url = f'http://{self.esp_host}{path}'
        passwords = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        passwords.add_password(None, url, 'admin', self._password)
        opener = urllib.request.build_opener(
            urllib.request.HTTPDigestAuthHandler(passwords))
        # An empty body, not none: without Content-Length the ESP32 answers
        # 411 before it checks the password (docs/remote-power.md section 11).
        body = b'' if press else None
        try:
            with opener.open(urllib.request.Request(url, data=body), timeout=5) as reply:
                return reply.status
        except urllib.error.HTTPError as error:
            return error.code
        except (urllib.error.URLError, OSError) as error:
            self._log.warn(f'{self.esp_host}: {error}')
            return 0

    def waker_ready(self) -> bool:
        """A read-only GET of the button: 200 means a press would work."""
        code = self._request(WAKE_BUTTON, press=False)
        if code != 200:
            self._log.error(f'{self.esp_host} is not ready to wake the Pi '
                            f'(HTTP {code or "unreachable"}); not shutting it down')
        return code == 200

    def press(self) -> bool:
        code = self._request(WAKE_BUTTON + '/press', press=True)
        if code != 200:
            self._log.error(f'{self.esp_host} did not press (HTTP {code or "unreachable"})')
        return code == 200


def read_web_password(path):
    """The ESP32's web password, from the git-ignored secrets file, or None."""
    try:
        data = yaml.safe_load(Path(path).expanduser().read_text(encoding='utf-8'))
    except (OSError, yaml.YAMLError):
        return None
    value = data.get('web_password') if isinstance(data, dict) else None
    return str(value) if value else None


class CameraPiPower(Node):

    def __init__(self):
        super().__init__('camera_pi_power')
        pi_host = self.declare_parameter('pi_host', '192.168.0.246').value
        pi_user = self.declare_parameter('pi_user', 'orbitalreach').value
        esp_host = self.declare_parameter('esp_host', 'remote-power.local').value
        secrets = self.declare_parameter(
            'secrets_file',
            str(Path.home() / 'arm_ws/firmware/remote_power/secrets.yaml')).value

        password = read_web_password(secrets)
        if password is None:
            self.get_logger().warn(
                f'no web_password in {secrets}: restarts will refuse to start, '
                'because nothing could wake the Pi afterwards')

        self._stop = threading.Event()
        self._requested = threading.Event()
        self._link = PiLink(pi_host, f'{pi_user}@{pi_host}', esp_host,
                            password, self._stop, self.get_logger())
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
                            'Wake it with scripts/pi_wake.sh')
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
