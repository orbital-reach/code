#!/usr/bin/env python3
"""
Run the lidar's driver, wherever the lidar is plugged in, for as long as this runs.

`where` says where that is (docs/lidar.md s18):

    jetson  the arm's Jetson, since 2026-11-06, beside the flashlight's
            ESP32. The Jetson has no ROS, so the driver runs HERE, in this
            process, on a pty that arm_hardware's lidar_link joins to the
            lidar's port over ssh. The lidar has power only while the arm
            does. Everything below is about the Pi.
    pi      the camera Pi's hub, where it was from 2026-10-12.

The lidar was plugged into the camera Pi, and the station decides when it is
wanted: with the lidar tool setup (D-031), and not otherwise. So this node,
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

import time

import rclpy
from rclpy.executors import ExternalShutdownException, SingleThreadedExecutor
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import DurabilityPolicy, qos_profile_sensor_data, QoSProfile
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String

# Where the lidar can be plugged in (docs/lidar.md s18).
WHERE = ('jetson', 'pi')

# The longest the driver may run on the Pi in one go, whatever happens to the
# connection. A station session longer than this restarts it.
MAX_S = 12 * 3600
# After the driver stops by itself, before it is started again.
RETRY_S = 5.0
# The lidar on the camera Pi's hub, bound by its socket (docs/lidar.md s1).
DEFAULT_PORT = ('/dev/serial/by-path/platform-fd500000.pcie-pci-0000:01:00.0'
                '-usb-0:1.1.4.4:1.0-port0')

# Whether the lidar's scans are arriving, for the station's MISSION LOG
# (docs/lidar.md s22): std_msgs/String, latched. On 2026-12-04 the lidar's
# cord came out of its socket ten seconds into a scan, and the operator saw
# only a 3D view that stopped; the reason was in this node's log alone.
# arm_station's lidar_state.py has the same topic and words.
STATE_TOPIC = '/lidar/state'
ONLINE = 'ONLINE'
OFFLINE = 'OFFLINE'
# OFFLINE once no scan has come for this long. The driver itself gives a
# revolution 2 s before it starts the lidar again.
QUIET_S = 2.0
# Or, from the start, once the first scan has not come in this long. That
# day the relay said READY 0.8 s after the node's first line, and the lidar
# its health 0.3 s after that; when the first scan came was not logged.
# ESTIMATED: room for a slower link.
FIRST_SCAN_S = 15.0
# How often the watch looks.
WATCH_S = 0.5


class ScanWatch:
    """Says ONLINE while scans keep coming, OFFLINE when they stop; no ROS, for tests."""

    def __init__(self, now, quiet_s=QUIET_S, first_s=FIRST_SCAN_S):
        """Start watching at `now`, a time.monotonic() reading."""
        self.started = now
        self.last = None
        self.quiet_s = quiet_s
        self.first_s = first_s
        self.said = None

    def seen(self, now):
        """Note a scan arriving at `now`."""
        self.last = now

    def news(self, now):
        """
        Return ONLINE or OFFLINE if that has changed by `now`, else None.

        Nothing before the first scan, until FIRST_SCAN_S: a station start
        is not a lidar lost.
        """
        if self.last is None:
            state = OFFLINE if now - self.started > self.first_s else None
        else:
            state = ONLINE if now - self.last <= self.quiet_s else OFFLINE
        if state is None or state == self.said:
            return None
        self.said = state
        return state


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
    """Keeps the lidar's driver running while it runs, for either place."""

    def __init__(self):
        """Read parameters and start the driver."""
        super().__init__('lidar_remote')
        where = self.declare_parameter('where', 'pi').value
        if where not in WHERE:
            raise ValueError('where must be one of %s, not %r'
                             % (', '.join(WHERE), where))
        # Empty: the lidar's usual port for `where`.
        port = self.declare_parameter('serial_port', '').value
        # The driver, when it runs in this process (where jetson).
        self.driver = None
        # Whether its scans are arriving, wherever it runs (STATE_TOPIC).
        self.watch = ScanWatch(time.monotonic())
        self.state_pub = self.create_publisher(
            String, STATE_TOPIC,
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.create_subscription(LaserScan, '/lidar/scan',
                                 lambda _msg: self.watch.seen(time.monotonic()),
                                 qos_profile_sensor_data)
        self.create_timer(WATCH_S, self._watch_scans)
        if where == 'jetson':
            self._start_on_jetson(port or 'auto')
            return
        host = self.declare_parameter('pi_host', '192.168.0.246').value
        user = self.declare_parameter('pi_user', 'orbitalreach').value
        domain = int(os.environ.get('ROS_DOMAIN_ID', '0') or 0)
        script = remote_script(driver_source(), domain, port or DEFAULT_PORT)
        self.runner = Runner(ssh_command(user, host, script), self.log)
        self.get_logger().info('running the lidar driver on %s@%s, domain %d'
                               % (user, host, domain))
        self.runner.start()

    def _start_on_jetson(self, device):
        """Join the Jetson's lidar to a pty; run the driver once it answers."""
        from arm_hardware.lidar_link import JetsonLink, relay_argv
        host = self.declare_parameter(
            'jetson_host', os.environ.get('MYCOBOT_HOST', '')).value
        user = self.declare_parameter('jetson_user', 'er').value
        if not host:
            raise RuntimeError('no MYCOBOT_HOST (ros.env) says where the '
                               "arm's Jetson is")
        self.runner = JetsonLink(relay_argv(user, host, device), self.log)
        self.get_logger().info('the lidar on %s@%s (%s), its driver here on %s'
                               % (user, host, device, self.runner.path))
        self.runner.start()
        # Not before: a driver started first asked a link that was not up
        # yet, and logged "no reply" at every start (2026-11-07).
        self.ready_timer = self.create_timer(0.2, self._start_driver)

    def _watch_scans(self):
        """Say ONLINE or OFFLINE on STATE_TOPIC when the scans start or stop."""
        state = self.watch.news(time.monotonic())
        if state is None:
            return
        self.state_pub.publish(String(data=state))
        if state == ONLINE:
            self.log('info', "the lidar's scans are arriving: ONLINE")
        else:
            self.log('warn', 'no scan from the lidar for %g s: OFFLINE (is its '
                             'cord in?)' % (self.watch.quiet_s if self.watch.last
                                            else self.watch.first_s))

    def _start_driver(self):
        """Start the driver, on the link's pty, once its relay is ready."""
        if not self.runner.ready.is_set() or self.driver is not None:
            return
        from arm_hardware.rplidar_c1 import RplidarC1
        self.ready_timer.cancel()
        self.driver = RplidarC1(
            namespace='lidar',
            parameter_overrides=[Parameter('serial_port', value=self.runner.path)])
        if self.executor is not None:
            self.executor.add_node(self.driver)

    def log(self, level, text):
        """
        Route Runner's lines to the node's logger, or stderr once ROS is down.

        The driver's last line arrives as the node shuts down, after rclpy's
        context is gone; logging it then fails with a rosout error.
        """
        if not rclpy.ok():
            print('[lidar_remote] %s' % text, file=sys.stderr, flush=True)
            return
        # One call per level, each on its own line: rclpy lets a call site
        # log at one severity only, and raises ValueError on another. With
        # one shared line, a warning first (the lidar not plugged in yet)
        # made the relay's READY, an info, raise in the link's thread, and
        # the driver never started (2026-11-20, docs/lidar.md s19).
        logger = self.get_logger()
        if level == 'info':
            logger.info(text)
        elif level == 'warn':
            logger.warning(text)
        else:
            logger.error(text)


def main(args=None):
    """Spin until shut down, then stop the driver, wherever it runs."""
    rclpy.init(args=args if args is not None else sys.argv)
    node = LidarRemote()
    # With where jetson, the driver joins this executor once its link is up.
    executor = SingleThreadedExecutor()
    executor.add_node(node)
    try:
        executor.spin()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        # The driver first: it sends the lidar STOP on its way out, and
        # needs the link for that. Then the link, whose relay sends STOP too.
        if node.driver is not None:
            node.driver.shut()
            node.driver.destroy_node()
        node.runner.stop()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
