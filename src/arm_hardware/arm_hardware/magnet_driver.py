#!/usr/bin/env python3
"""
The electromagnet end effector's one owner (D-037).

  magnet_teleop --/magnet/command--> magnet_driver --ssh--> magnet_relay
      (Bool, True = on)                    |                  on the Jetson
                                           |                      |
                <--/magnet/state-----------+                 USB serial
                  (Bool, latched; what the                        |
                   ESP32 itself last said)                ESP32 -> L298N -> magnet

The GUI never touches the device (station invariant): this node is the only
thing that talks to the ESP32, and /magnet/state is published only from the
ESP32's own answers, never from what was asked for. Until it has answered,
nothing is published, so a station can tell "unknown" from "off".

backend:
  fake     no hardware: the state is the last command. Mock and Gazebo.
  board    the magnet shares the flashlight's ESP32 (D-058), whose one
           owner is flashlight_driver, running beside the station. This
           node passes /magnet/command to it on /magnet/board/command and
           its answers from /magnet/board/state on to /magnet/state. The
           real arm's, since 2026-11-05.
  jetson   the ESP32 is the magnet's own, on the arm's Jetson.
           magnet_relay.py is sent over ssh as an argument and runs there
           in memory; nothing is copied or written
           (docs/mycobot-hardware.md section 1). The real arm's until D-058.
  local    the magnet's own ESP32 on this machine's USB; the relay runs here.

**On the board backend this node is what makes the magnet the real arm's.**
It runs in robot.launch.xml, so only while a stack with the magnet is up,
and only the real arm's stack runs it on this backend: the arm on the
screen gets the fake one. So nothing done on the screen arm reaches the
real magnet, as nothing done there lights the real flashlight (D-056).

**A reverse** (D-059): /magnet/reverse, a Float32 of seconds, reverses
the magnet for that long and then leaves it off. Only the shared board's
firmware can (backend board); the stand-in shows it as on for that long,
which is what a reversed magnet does to plain steel; the magnet's own
board refuses it, so the jetson and local backends drop it and say so.

When the link fails - the arm switched off, the ESP32 unplugged, ssh timing
out - it says why once and retries every retry_period seconds. A command
sent while it is down is dropped with a warning, never saved for later: a
magnet that switches itself on when a link comes back would be a surprise
with something under it.
"""
import base64
import os
import queue
import shlex
import subprocess
import sys
import threading

from arm_hardware import magnet_relay
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import Bool, Float32

BACKENDS = ('fake', 'board', 'jetson', 'local')
LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)

# The magnet on the flashlight's board (D-058): flashlight_driver takes
# commands here and says what the board answered, latched.
BOARD_COMMAND_TOPIC = '/magnet/board/command'
BOARD_STATE_TOPIC = '/magnet/board/state'
# A reverse, in seconds (D-059): magnet_teleop's double-clicked close asks
# for one here, and the board backend passes it on below.
REVERSE_TOPIC = '/magnet/reverse'
BOARD_REVERSE_TOPIC = '/magnet/board/reverse'


def relay_source(relay=magnet_relay):
    """Return a relay's own text, as sent to the Jetson; the magnet's unless named."""
    with open(relay.__file__, 'rb') as f:
        return f.read()


def jetson_argv(user, host, device, connect_timeout=5, relay=magnet_relay):
    """Return the ssh command that runs the relay on the Jetson, writing nothing."""
    code = base64.b64encode(relay_source(relay)).decode('ascii')
    remote = ("/usr/bin/python3 -u -c 'import base64,sys;"
              "exec(base64.b64decode(sys.argv.pop(1)))' "
              f'{code} --device {shlex.quote(device)}')
    return ['ssh', '-o', 'BatchMode=yes',
            '-o', f'ConnectTimeout={connect_timeout}',
            # A link that dies without closing (the arm's power cut) is
            # noticed in about 6 s rather than never.
            '-o', 'ServerAliveInterval=2', '-o', 'ServerAliveCountMax=3',
            f'{user}@{host}', remote]


def local_argv(device, relay=magnet_relay):
    """Return the command that runs the relay on this machine."""
    return [sys.executable, '-u', relay.__file__, '--device', device]


def parse_state(line):
    """
    Read True or False from 'MAGNET ON|OFF|REVERSE <ms>', else None.

    REVERSE is True: the magnet is powered, and holds plain steel as it does
    when on (D-059).
    """
    words = line.split()
    if (len(words) >= 2 and words[0] == 'MAGNET'
            and words[1] in ('ON', 'OFF', 'REVERSE')):
        return words[1] != 'OFF'
    return None


class RelayLink:
    """One run of the relay, its output read on threads into a queue."""

    def __init__(self, argv):
        self.lines = queue.Queue()
        self.proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1)
        for stream, tag in ((self.proc.stdout, 'out'),
                            (self.proc.stderr, 'err')):
            threading.Thread(target=self._read, args=(stream, tag),
                             daemon=True).start()

    def _read(self, stream, tag):
        for line in stream:
            self.lines.put((tag, line.rstrip('\n')))
        stream.close()          # here, at its end, so no other thread races it

    def send(self, command):
        """Write one command line; False if the relay is gone."""
        try:
            self.proc.stdin.write(command + '\n')
            self.proc.stdin.flush()
            return True
        except (BrokenPipeError, OSError, ValueError):
            return False

    def alive(self):
        return self.proc.poll() is None

    def close(self):
        """Close stdin, which ends the relay; make sure of it after 1 s."""
        try:
            self.proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        try:
            self.proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            self.proc.terminate()


class MagnetDriver(Node):
    """Carry /magnet/command to the ESP32 and its answers to /magnet/state."""

    def __init__(self, **kwargs):
        super().__init__('magnet_driver', **kwargs)
        self.declare_parameter('backend', 'fake')
        self.declare_parameter('host', os.environ.get('MYCOBOT_HOST', ''))
        self.declare_parameter('user', 'er')
        self.declare_parameter('device', 'auto')
        self.declare_parameter('retry_period', 5.0)

        self.backend = self.get_parameter('backend').value
        if self.backend not in BACKENDS:
            raise RuntimeError(f'backend {self.backend!r} is not one of '
                               f'{BACKENDS}')
        if self.backend == 'jetson' and not self.get_parameter('host').value:
            raise RuntimeError('backend jetson needs host (or MYCOBOT_HOST): '
                               "the arm's address")

        self.state_pub = self.create_publisher(Bool, '/magnet/state', LATCHED)
        self.create_subscription(Bool, '/magnet/command', self.on_command, 10)
        self.create_subscription(Float32, REVERSE_TOPIC, self.on_reverse, 10)
        self.fake_reverse_timer = None

        self.link = None
        self.ready = False
        self.last_error = None
        self.retry_ticks = 0
        if self.backend == 'board':
            self.board_pub = self.create_publisher(Bool, BOARD_COMMAND_TOPIC,
                                                   10)
            self.board_reverse_pub = self.create_publisher(
                Float32, BOARD_REVERSE_TOPIC, 10)
            self.create_subscription(Bool, BOARD_STATE_TOPIC,
                                     self.on_board_state, LATCHED)
        elif self.backend != 'fake':
            self.create_timer(0.05, self.tick)
            self.start_link()
        self.get_logger().info(f'magnet_driver: backend {self.backend}')

    # -- the link ---------------------------------------------------------

    def argv(self):
        device = self.get_parameter('device').value
        if self.backend == 'jetson':
            return jetson_argv(self.get_parameter('user').value,
                               self.get_parameter('host').value, device)
        return local_argv(device)

    def start_link(self):
        self.ready = False
        try:
            self.link = RelayLink(self.argv())
        except OSError as exc:
            self.report_error(f'cannot start the relay: {exc}')
            self.link = None

    def report_error(self, text):
        """Log a link failure once, not on every retry."""
        if text != self.last_error:
            self.get_logger().warning(f'magnet: {text}')
            self.last_error = text

    def tick(self):
        """Drain the relay's lines; restart it retry_period after it ends."""
        if self.link is None or not self.link.alive():
            self.drain()
            if self.ready:
                self.report_error('lost the link to the ESP32; retrying')
            self.ready = False
            self.retry_ticks += 1
            period = self.get_parameter('retry_period').value
            if self.retry_ticks * 0.05 >= period:
                self.retry_ticks = 0
                if self.link is not None:
                    self.link.close()
                self.start_link()
            return
        self.drain()

    def drain(self):
        if self.link is None:
            return
        while True:
            try:
                tag, line = self.link.lines.get_nowait()
            except queue.Empty:
                return
            self.on_relay_line(tag, line)

    def on_relay_line(self, tag, line):
        if tag == 'err':
            if line.strip():
                self.report_error(f'ssh: {line.strip()}')
            return
        if line.startswith('RELAY READY'):
            self.ready = True
            self.last_error = None
            self.get_logger().info(f'magnet: {line}')
            return
        if line.startswith('RELAY ERROR'):
            self.report_error(line[len('RELAY ERROR '):])
            return
        state = parse_state(line)
        if state is not None:
            self.publish_state(state)

    def publish_state(self, on):
        self.state_pub.publish(Bool(data=on))

    def on_board_state(self, msg):
        """Pass on what the shared board said, from flashlight_driver (D-058)."""
        self.publish_state(bool(msg.data))

    # -- commands -----------------------------------------------------------

    def on_command(self, msg):
        command = 'ON' if msg.data else 'OFF'
        if self.backend == 'fake':
            self.end_fake_reverse()
            self.publish_state(msg.data)
            return
        if self.backend == 'board':
            # flashlight_driver drops it if its link is down, and says so.
            if self.board_pub.get_subscription_count() == 0:
                self.get_logger().warning(
                    f'magnet: {command} dropped - no flashlight_driver owns '
                    "the magnet's board (is ~/.config/arm_station/"
                    'flashlight.toml there? docs/flashlight.md section 0)')
                return
            self.board_pub.publish(Bool(data=bool(msg.data)))
            return
        if not self.ready or self.link is None or not self.link.send(command):
            self.get_logger().warning(
                f'magnet: {command} dropped - no link to the ESP32 '
                f'({self.last_error or "starting"})')

    def on_reverse(self, msg):
        """Reverse it for msg.data seconds, then off (D-059)."""
        seconds = float(msg.data)
        if not seconds > 0.0:
            return
        if self.backend == 'fake':
            # As a reversed magnet holds plain steel: on, then off.
            self.end_fake_reverse()
            self.publish_state(True)
            self.fake_reverse_timer = self.create_timer(
                seconds, self.finish_fake_reverse)
            return
        if self.backend == 'board':
            if self.board_reverse_pub.get_subscription_count() == 0:
                self.get_logger().warning(
                    'magnet: REVERSE dropped - no flashlight_driver owns the '
                    "magnet's board")
                return
            self.board_reverse_pub.publish(Float32(data=seconds))
            return
        self.get_logger().warning(
            f'magnet: REVERSE dropped - the {self.backend} backend is the '
            "magnet's own board, whose firmware cannot reverse (D-059)")

    def end_fake_reverse(self):
        if self.fake_reverse_timer is not None:
            self.destroy_timer(self.fake_reverse_timer)
            self.fake_reverse_timer = None

    def finish_fake_reverse(self):
        self.end_fake_reverse()
        self.publish_state(False)

    def destroy_node(self):
        if self.link is not None:
            self.link.close()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = MagnetDriver()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
