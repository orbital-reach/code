#!/usr/bin/env python3
"""
Run the lidar's driver on the camera Pi, from the station, for as long as this runs.

The lidar is plugged into the camera Pi, and the station decides when it is
wanted: with the lidar tool setup (D-030), and not otherwise. So this node,
on the station host, owns the driver's lifetime the way camera_pi_power owns
the Pi's power: the GUI never touches hardware or SSH (contracts invariant 5).

THE DRIVER IS PIPED IN, NOT INSTALLED. arm_hardware's rplidar_c1 needs only
the stdlib, rclpy and sensor_msgs, so its source goes over SSH, as
scripts/jetson_relay.py reaches the arm, and nothing is written on the Pi.
The Pi does not need the station's code at all, which matters while its
checkout lags (docs/lidar.md s4).

ITS LIFE IS THE CONNECTION'S. The remote script starts the driver, then
waits on its stdin. When this node stops - or dies, or the station's host
does - the connection closes, the wait ends, and the driver is sent
SIGTERM, which it handles like Ctrl-C and sends the lidar STOP (measured,
docs/lidar.md s5). Not SIGINT: a background job in a non-interactive bash
ignores it (mycobot-teleop-investigation.md, lesson 33). A cut connection
therefore never leaves the motor spinning; MAX_S bounds it even if that
wait somehow never ends. A driver that stops on its own is started again
after RETRY_S.
"""
import base64
import importlib.util
import os
import shlex
import subprocess
import sys
import threading

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node

# The longest the driver may run on the Pi in one go, whatever happens to the
# connection. A station session longer than this restarts it.
MAX_S = 12 * 3600
# After the driver stops by itself, before it is started again.
RETRY_S = 5.0
# The lidar on the camera Pi's hub, bound by its socket (docs/lidar.md s1).
DEFAULT_PORT = ('/dev/serial/by-path/platform-fd500000.pcie-pci-0000:01:00.0'
                '-usb-0:1.1.4.4:1.0-port0')


def driver_source():
    """Return the installed driver's source, the file that will be piped."""
    spec = importlib.util.find_spec('arm_hardware.rplidar_c1')
    if spec is None or not spec.origin:
        raise RuntimeError('arm_hardware.rplidar_c1 is not installed')
    with open(spec.origin, 'rb') as handle:
        return handle.read()


def remote_script(source, domain_id, serial_port, max_s=MAX_S,
                  python='python3'):
    """
    Return the bash the Pi runs: the driver, until its stdin closes.

    The source travels inside the script, base64, so the script's own stdin
    is free to be the line whose end says "stop".
    """
    code = base64.b64encode(source).decode()
    return '\n'.join([
        # The link's stdin, kept: a background job without job control gets
        # /dev/null instead, and the watch below would see the link close at
        # once (caught by test_lidar_remote.py, 2026-10-12).
        'exec 3<&0',
        'source /opt/ros/jazzy/setup.bash',
        'export ROS_DOMAIN_ID=%d' % int(domain_id),
        # The cameras' own DDS profile, if the Pi has one, so the scans take
        # the wired link the cameras do (docs/camera-pipeline.md s9).
        'P="$HOME/.config/arm_station/fastdds.xml"',
        '[ -f "$P" ] && export FASTRTPS_DEFAULT_PROFILES_FILE="$P"',
        # The driver reads from a pipe, never a file: nothing lands on the Pi.
        'timeout -s INT %d %s <(echo %s | base64 -d) --ros-args '
        '-r __ns:=/lidar -p serial_port:=%s &'
        % (int(max_s), python, code, shlex.quote(serial_port)),
        'DRIVER=$!',
        'echo "driver pid $DRIVER"',
        # Ends when the station closes the connection, or the driver stops.
        # Its output goes nowhere, so it cannot hold the link open once the
        # driver has gone; its cat is ended by parent PID, never by name.
        '( cat <&3 > /dev/null 2>&1; kill -TERM "$DRIVER" 2>/dev/null )'
        ' > /dev/null 2>&1 &',
        'WATCH=$!',
        'wait "$DRIVER"',
        'CODE=$?',
        'pkill -P "$WATCH" 2>/dev/null',
        'kill "$WATCH" 2>/dev/null',
        'echo "driver exited $CODE"',
    ])


def ssh_command(user, host, script):
    """Return the argv that runs `script` on the Pi, with no prompts."""
    return ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
            '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=3',
            '%s@%s' % (user, host), 'bash -c ' + shlex.quote(script)]


class Runner:
    """Keep one remote driver running until stopped. No ROS: tests drive it."""

    def __init__(self, argv, log, retry_s=RETRY_S):
        """Hold the command; start nothing yet."""
        self.argv = argv
        self.log = log
        self.retry_s = retry_s
        self.proc = None
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        """Start keeping the driver up, in the background."""
        self.thread.start()

    def _run(self):
        while not self.stopping.is_set():
            try:
                self.proc = subprocess.Popen(
                    self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True)
            except OSError as e:
                self.log('error', 'could not start the lidar driver: %s' % e)
                self.stopping.wait(self.retry_s)
                continue
            for line in self.proc.stdout:
                self.log('info', 'pi: ' + line.rstrip())
            code = self.proc.wait()
            if self.stopping.is_set():
                return
            self.log('warn', 'the lidar driver on the Pi stopped (%s); '
                     'starting it again in %.0f s' % (code, self.retry_s))
            self.stopping.wait(self.retry_s)

    def stop(self, wait_s=8.0):
        """Close the connection's stdin, which stops the driver; then wait."""
        self.stopping.set()
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=wait_s)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
        self.thread.join(timeout=wait_s)


class LidarRemote(Node):
    """Keeps the lidar's driver running on the camera Pi while it runs."""

    def __init__(self):
        """Read parameters and start the driver."""
        super().__init__('lidar_remote')
        host = self.declare_parameter('pi_host', '192.168.0.246').value
        user = self.declare_parameter('pi_user', 'orbitalreach').value
        port = self.declare_parameter('serial_port', DEFAULT_PORT).value
        domain = int(os.environ.get('ROS_DOMAIN_ID', '0') or 0)
        script = remote_script(driver_source(), domain, port)
        self.runner = Runner(ssh_command(user, host, script), self.log)
        self.get_logger().info('running the lidar driver on %s@%s, domain %d'
                               % (user, host, domain))
        self.runner.start()

    def log(self, level, text):
        """
        Route Runner's lines to the node's logger, or stderr once ROS is down.

        The driver's last line arrives as the node shuts down, after rclpy's
        context is gone; logging it then fails with a rosout error.
        """
        if not rclpy.ok():
            print('[lidar_remote] %s' % text, file=sys.stderr, flush=True)
            return
        logger = self.get_logger()
        {'info': logger.info, 'warn': logger.warning,
         'error': logger.error}[level](text)


def main(args=None):
    """Spin until shut down, then stop the driver on the Pi."""
    rclpy.init(args=args if args is not None else sys.argv)
    node = LidarRemote()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.runner.stop()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
