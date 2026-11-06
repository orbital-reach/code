#!/usr/bin/env python3
"""
The one owner of the flashlight's ESP32: its light, magnet and door (D-056, D-058, D-061).

  the GUI --/station/flashlight/real_level--> flashlight_driver --> flashlight_relay
           (Float32, 0 dark to 1 full,               |              here, or on the
            latched; dark unless the real            |              Jetson over ssh
            arm is flown)                            |                    |
          <--/station/flashlight/state---------------+               USB serial
             (String ONLINE / OFFLINE, latched)                      |
                                                       ESP32 -> 2N3904 -> LED
                                                         and -> L298N -> magnet
  magnet_driver --/magnet/board/command--> flashlight_driver, as above:
   (backend board;  (Bool, True = on)        MAGNET ON / OFF to the ESP32
    the real arm's <--/magnet/board/state----
    stack only)      (Bool, latched; what the ESP32 said)
  the GUI <--/station/door/state-- flashlight_driver <-- ESP32 D33 <-- reed
           (String OPEN / CLOSED / UNKNOWN, latched)                  switch

The GUI never touches the device (station invariant): this node is the only
thing that talks to the ESP32. ONLINE is published only once the ESP32 has
answered, OFFLINE when a link fails or is lost, and nothing before the first
try has ended, so the MISSION LOG does not say "disconnected" at every start.

backend:
  local    the ESP32 is on this machine's USB; the relay runs here.
  jetson   the ESP32 is on the arm's Jetson. flashlight_relay.py is sent over
           ssh as an argument and runs there in memory; nothing is copied or
           written (docs/mycobot-hardware.md section 1). With the arm off,
           every try fails, and it is OFFLINE until the arm is on.

`config` names ~/.config/arm_station/flashlight.toml, which run_station.sh
passes where it exists: `board` (local or jetson) and `device` from it win
over the parameters.

**The level is state, not a command, so it is kept.** The magnet drops a
command sent while its link is down, because a magnet that switches on when
a link comes back would surprise whatever is under it. A light coming back
to where its slider is surprises nobody: the level the GUI last asked for
is sent again whenever the board comes back, after a lost link or a
restart. And the light goes out when the relay ends, which this node's
stopping does: flashlight_relay's docstring.

**The magnet is the other way round, as D-037 has it.** A magnet command
sent while the link is down is dropped, never kept; one is never sent again
after a lost link or a restart (the board comes back OFF, and says so); and
the magnet is left as it is when this node stops. Only magnet_driver on its
board backend sends these, and only the real arm's stack runs that, so the
arm on the screen never reaches the real magnet.

**But the station starts with it OFF** (the user, 2026-11-05: "when station
boots up, magnet should always start in off state"): the first time this
node reaches the board, it sends MAGNET OFF. Only the first: a link lost
and found again mid-mission leaves it as it is, so a held part is not
dropped by a network blip. A reverse (D-059) comes on
/magnet/board/reverse, in seconds, and the board ends it by itself.

**The door is what the board said within the last few seconds, or
UNKNOWN** (D-061). The board says the door at each change, unasked, and
this node asks it again every DOOR_ASK_S as well: on 2026-11-06 a door shut
while a reader had the port open never reached it as a line of its own, and
the board's next STATE said CLOSED (docs/flashlight.md). With no answer for
DOOR_STALE_S, from firmware with no door or a link gone quiet, and whenever
the link is lost, it is UNKNOWN. Nothing is published before the first try
ends, as for ONLINE.
"""
import os
import queue
import time

from arm_hardware import flashlight_relay
from arm_hardware.flashlight_relay import MAX_REVERSE_MS
from arm_hardware.magnet_driver import (BOARD_COMMAND_TOPIC,
                                        BOARD_REVERSE_TOPIC, BOARD_STATE_TOPIC,
                                        jetson_argv, local_argv, parse_state,
                                        RelayLink)
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import Bool, Float32, String
import tomllib

BACKENDS = ('local', 'jetson')
LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)

# The real light's level, which the GUI keeps dark unless the real arm is
# flown; the slider's own, which the twin follows, is another topic.
LEVEL_TOPIC = '/station/flashlight/real_level'
STATE_TOPIC = '/station/flashlight/state'
ONLINE = 'ONLINE'
OFFLINE = 'OFFLINE'
# The enclosure door's switch, on the same board (D-061).
DOOR_TOPIC = '/station/door/state'
DOOR_OPEN = 'OPEN'
DOOR_CLOSED = 'CLOSED'
DOOR_UNKNOWN = 'UNKNOWN'
DOOR_ASK_S = 1.0
DOOR_STALE_S = 3.0

# The slider is how bright the light LOOKS; the ESP32 takes a PWM duty. An
# LED's duty looks brighter than it is at the low end, so the duty is the
# level to this power. ESTIMATED: the usual display gamma, not measured on
# this LED.
GAMMA = 2.2
FULL_DUTY = 255
TICK_S = 0.05


def duty_for(level):
    """Return the PWM duty (0-255) for a level from 0 to 1; above 0 glows."""
    level = max(0.0, min(1.0, float(level)))
    if level <= 0.0:
        return 0
    return max(1, round(FULL_DUTY * level ** GAMMA))


def parse_light(line):
    """Read the duty from 'LIGHT <n> <ms>', else None."""
    words = line.split()
    if len(words) >= 2 and words[0] == 'LIGHT' and words[1].isdigit():
        return int(words[1])
    return None


def parse_door(line):
    """Read DOOR_OPEN or DOOR_CLOSED from 'DOOR OPEN|CLOSED <ms>', else None."""
    words = line.split()
    if len(words) == 3 and words[0] == 'DOOR' and words[2].isdigit():
        return {'OPEN': DOOR_OPEN, 'CLOSED': DOOR_CLOSED}.get(words[1])
    return None


def read_config(path):
    """`board` and `device` from flashlight.toml, checked."""
    with open(path, 'rb') as f:
        data = tomllib.load(f)
    board = data.get('board', 'local')
    if board not in BACKENDS:
        raise RuntimeError(f'{path}: board {board!r} is not one of {BACKENDS}')
    device = data.get('device', 'auto')
    if not isinstance(device, str) or not device:
        raise RuntimeError(f'{path}: device must be a port, or "auto"')
    return {'backend': board, 'device': device}


class FlashlightDriver(Node):
    """Carry the GUI's level to the ESP32, and say whether it answers."""

    def __init__(self, **kwargs):
        super().__init__('flashlight_driver', **kwargs)
        self.declare_parameter('backend', 'local')
        self.declare_parameter('host', os.environ.get('MYCOBOT_HOST', ''))
        self.declare_parameter('user', 'er')
        self.declare_parameter('device', 'auto')
        self.declare_parameter('retry_period', 5.0)
        self.declare_parameter('config', '')

        self.backend = self.get_parameter('backend').value
        self.device = self.get_parameter('device').value
        config = self.get_parameter('config').value
        if config:
            settings = read_config(config)
            self.backend, self.device = settings['backend'], settings['device']
        if self.backend not in BACKENDS:
            raise RuntimeError(f'backend {self.backend!r} is not one of '
                               f'{BACKENDS}')
        if self.backend == 'jetson' and not self.get_parameter('host').value:
            raise RuntimeError('backend jetson needs host (or MYCOBOT_HOST): '
                               "the arm's address")

        self.state_pub = self.create_publisher(String, STATE_TOPIC, LATCHED)
        self.create_subscription(Float32, LEVEL_TOPIC, self.on_level, LATCHED)
        self.magnet_pub = self.create_publisher(Bool, BOARD_STATE_TOPIC,
                                                LATCHED)
        self.create_subscription(Bool, BOARD_COMMAND_TOPIC,
                                 self.on_magnet_command, 10)
        self.create_subscription(Float32, BOARD_REVERSE_TOPIC,
                                 self.on_magnet_reverse, 10)
        # Whether the start's MAGNET OFF has gone (see the docstring).
        self.magnet_started_off = False
        self.door_pub = self.create_publisher(String, DOOR_TOPIC, LATCHED)
        self.door = None            # what was last published, None for nothing
        self.door_heard = 0.0       # when the board last said the door
        self.door_asked = 0.0       # when it was last asked

        self.link = None
        self.ready = False
        self.online = None          # what was last published, None for nothing
        self.last_error = None
        self.retry_ticks = 0
        self.wanted = None          # the duty the GUI asked for, None for nothing
        self.sent = None            # the duty the board has, as far as is known
        self.create_timer(TICK_S, self.tick)
        self.start_link()
        self.get_logger().info(f'flashlight_driver: backend {self.backend}, '
                               f'device {self.device}')

    # -- the link ---------------------------------------------------------

    def argv(self):
        if self.backend == 'jetson':
            return jetson_argv(self.get_parameter('user').value,
                               self.get_parameter('host').value, self.device,
                               relay=flashlight_relay)
        return local_argv(self.device, relay=flashlight_relay)

    def start_link(self):
        self.ready = False
        self.sent = None
        try:
            self.link = RelayLink(self.argv())
        except OSError as exc:
            self.report_error(f'cannot start the relay: {exc}')
            self.link = None

    def report_error(self, text):
        """Log a link failure once, not on every retry."""
        if text != self.last_error:
            self.get_logger().warning(f'flashlight: {text}')
            self.last_error = text

    def set_online(self, online):
        if online == self.online:
            return
        self.online = online
        self.state_pub.publish(String(data=ONLINE if online else OFFLINE))
        self.get_logger().info(f'flashlight: {ONLINE if online else OFFLINE}')

    def set_door(self, word):
        if word == self.door:
            return
        self.door = word
        self.door_pub.publish(String(data=word))
        self.get_logger().info(f'door: {word}')

    def tick(self):
        """Drain the relay; send a new level; restart a link that ended."""
        if self.link is None or not self.link.alive():
            self.drain()
            if self.ready:
                self.report_error('lost the link to the ESP32; retrying')
            self.ready = False
            self.set_online(False)
            self.set_door(DOOR_UNKNOWN)
            self.retry_ticks += 1
            period = self.get_parameter('retry_period').value
            if self.retry_ticks * TICK_S >= period:
                self.retry_ticks = 0
                if self.link is not None:
                    self.link.close()
                self.start_link()
            return
        self.drain()
        # Only the latest level goes: a slider dragged across sends dozens a
        # second, and the board needs only where it stopped.
        if (self.ready and self.wanted is not None and self.sent is not None
                and self.wanted != self.sent):
            if self.link.send(f'LIGHT {self.wanted}'):
                self.sent = self.wanted
        if self.ready:
            self.watch_door()

    def watch_door(self):
        """Ask the board for the door now and then; UNKNOWN once it is quiet."""
        now = time.monotonic()
        if now - self.door_asked >= DOOR_ASK_S:
            self.door_asked = now
            self.link.send('DOOR')
        if now - self.door_heard > DOOR_STALE_S:
            self.set_door(DOOR_UNKNOWN)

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
            # The door's line comes with the answer READY waited for, so the
            # clock starts here and the first ask waits its turn.
            self.door_heard = self.door_asked = time.monotonic()
            self.last_error = None
            self.get_logger().info(f'flashlight: {line}')
            self.set_online(True)
            if not self.magnet_started_off and self.link.send('MAGNET OFF'):
                self.magnet_started_off = True
                self.get_logger().info('magnet: OFF, as the station starts')
            return
        if line.startswith('RELAY ERROR'):
            self.report_error(line[len('RELAY ERROR '):])
            return
        if line == 'FLASHLIGHT BOOT':
            # It restarted dark; the level is sent again on the next tick.
            self.get_logger().warning('flashlight: the ESP32 restarted')
            self.sent = 0
            return
        magnet = parse_state(line)
        if magnet is not None:
            self.magnet_pub.publish(Bool(data=magnet))
            return
        door = parse_door(line)
        if door is not None:
            self.door_heard = time.monotonic()
            self.set_door(door)
            return
        duty = parse_light(line)
        if duty is not None and self.sent is None:
            # The first answer on a new link: what the board has now.
            self.sent = duty

    # -- the level ----------------------------------------------------------

    def on_level(self, msg):
        self.wanted = duty_for(msg.data)

    # -- the magnet ---------------------------------------------------------

    def on_magnet_command(self, msg):
        """Send MAGNET ON or OFF at once; drop it if the link is down."""
        self.send_magnet('MAGNET ON' if msg.data else 'MAGNET OFF')

    def on_magnet_reverse(self, msg):
        """Send MAGNET REVERSE for msg.data seconds, at most the board's 5."""
        ms = round(float(msg.data) * 1000.0)
        if ms < 1:
            return
        self.send_magnet(f'MAGNET REVERSE {min(ms, MAX_REVERSE_MS)}')

    def send_magnet(self, command):
        if not self.ready or self.link is None or not self.link.send(command):
            self.get_logger().warning(
                f'magnet: {command} dropped - no link to the ESP32 '
                f'({self.last_error or "starting"})')

    def destroy_node(self):
        if self.link is not None:
            # Closing its stdin ends the relay, which puts the light out and
            # leaves the magnet as it is.
            self.link.close()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = FlashlightDriver()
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
