#!/usr/bin/env python3
"""
The one owner of the flashlight's ESP32: light, magnet, door, vibration, motion (D-056 to D-067).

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
  shake_view <--/station/vibration-- flashlight_driver <-- ESP32 D34 <-- sensor
           (arm_interfaces/Vibration, 20 a second)
  shake_view <--/station/imu-------- flashlight_driver <-- ESP32 D21/D22 <-- BNO055
           (arm_interfaces/ImuSamples, 20 a second)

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

**The vibration sensor streams whenever the board answers** (D-065). The
board says a 10 ms window of its readings a hundred times a second while a
VIB runs; this node asks VIB_ASK_MS at once on each new link, again every
VIB_ASK_S, and again after a restart, so the stream never lapses while the
link lasts and ends by itself within VIB_ASK_MS of it. The windows go out
on /station/vibration once a tick, as many as came. Firmware without VIB
says nothing to it, and nothing is published. Nor is anything with an
arm_interfaces built before Vibration, which is imported softly so the
light, the magnet and the door still work.

**The motion sensor is asked for the same way** (D-067): IMU_ASK_MS at once
on each new link, again every IMU_ASK_S, and after a restart. Its samples,
one every 10 ms, go out on /station/imu once a tick, in SI units, with the
chip's latest orientation and calibration. A board with no chip on its bus
says IMU NONE, which is logged once, and nothing is published; it is asked
again at the next IMU_ASK_S, so a chip plugged in later is found. Firmware
from before D-067 says nothing to IMU. ImuSamples is imported softly too.

**The chip's calibration is the board's**: it keeps a profile in its own
flash and writes it into the chip at each set-up, saying IMUCAL LOADED or
IMUCAL EMPTY, which this node logs. It never saves or clears one:
scripts/imu_calibrate.py does, with the station closed.
"""
import math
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

try:
    from arm_interfaces.msg import Vibration
except ImportError:             # an arm_interfaces built before D-065
    Vibration = None
try:
    from arm_interfaces.msg import ImuSamples
except ImportError:             # an arm_interfaces built before D-067
    ImuSamples = None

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
# The vibration sensor (D-065): each VIB lasts this long, and is asked
# again well before it ends; the board's window is 10 ms.
VIBRATION_TOPIC = '/station/vibration'
VIB_ASK_MS = 20000
VIB_ASK_S = 10.0
VIB_WINDOW_S = 0.01
# The motion sensor (D-067), asked for as the vibration sensor is. The
# board's units are the chip's (Adafruit_BNO055.cpp): 100 to the m/s^2, 16
# to the deg/s, 16384 to a quaternion's 1.
IMU_TOPIC = '/station/imu'
IMU_ASK_MS = 20000
IMU_ASK_S = 10.0
IMU_SAMPLE_S = 0.01
ACCEL_PER_COUNT = 0.01
TURN_PER_COUNT = math.radians(1.0 / 16.0)
QUATERNION_PER_COUNT = 1.0 / 16384.0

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


def parse_vib(line):
    """Read (low, high, mean) in mV from 'VIB <low> <high> <mean> <n> <ms>', else None."""
    words = line.split()
    if (len(words) == 6 and words[0] == 'VIB'
            and all(w.isdigit() for w in words[1:])):
        return float(words[1]), float(words[2]), float(words[3])
    return None


def _integers(words):
    """Return the words as ints, or None if any is not a whole number."""
    try:
        return [int(w) for w in words]
    except ValueError:
        return None


def parse_imu(line):
    """
    Read one sample from 'IMU <ax> <ay> <az> <gx> <gy> <gz> <ms>', else None.

    Return ((ax, ay, az) in m/s^2, (gx, gy, gz) in rad/s, the board's ms).
    """
    words = line.split()
    if len(words) != 8 or words[0] != 'IMU':
        return None
    numbers = _integers(words[1:])
    if numbers is None or numbers[6] < 0:
        return None
    accel = tuple(n * ACCEL_PER_COUNT for n in numbers[0:3])
    turn = tuple(n * TURN_PER_COUNT for n in numbers[3:6])
    return accel, turn, numbers[6]


def parse_imuq(line):
    """
    Read 'IMUQ <w> <x> <y> <z> <sys> <gyro> <accel> <late> <us> <ms>', else None.

    Return a dict: `orientation` (w, x, y, z), `calibration` (system, gyro,
    accel), `late`, `read_us` and `ms`.
    """
    words = line.split()
    if len(words) != 11 or words[0] != 'IMUQ':
        return None
    numbers = _integers(words[1:])
    if numbers is None or any(n < 0 for n in numbers[4:]):
        return None
    return {
        'orientation': tuple(n * QUATERNION_PER_COUNT for n in numbers[0:4]),
        'calibration': tuple(numbers[4:7]),
        'late': numbers[7],
        'read_us': numbers[8],
        'ms': numbers[9],
    }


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
        self.vib_pub = (self.create_publisher(Vibration, VIBRATION_TOPIC, 10)
                        if Vibration is not None else None)
        self.vib_windows = []       # (low, high, mean) since the last publish
        self.vib_asked = None       # when VIB was last sent; None: ask now
        self.imu_pub = (self.create_publisher(ImuSamples, IMU_TOPIC, 10)
                        if ImuSamples is not None else None)
        self.imu_samples = []       # (accel, turn) since the last publish
        self.imu_asked = None       # when IMU was last sent; None: ask now
        self.imu_orientation = None  # (w, x, y, z), the chip's latest
        self.imu_calibration = (0, 0, 0)
        self.imu_found = None       # what was last logged: None, True, False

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
        self.vib_windows = []
        self.vib_asked = None
        self.imu_samples = []
        self.imu_asked = None
        self.imu_orientation = None  # until this link's first IMUQ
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
            self.watch_vibration()
            self.watch_imu()

    def watch_door(self):
        """Ask the board for the door now and then; UNKNOWN once it is quiet."""
        now = time.monotonic()
        if now - self.door_asked >= DOOR_ASK_S:
            self.door_asked = now
            self.link.send('DOOR')
        if now - self.door_heard > DOOR_STALE_S:
            self.set_door(DOOR_UNKNOWN)

    def watch_vibration(self):
        """Keep a VIB running, and publish the windows that came."""
        if self.vib_pub is None:
            return
        now = time.monotonic()
        if self.vib_asked is None or now - self.vib_asked >= VIB_ASK_S:
            if self.link.send(f'VIB {VIB_ASK_MS}'):
                self.vib_asked = now
        if not self.vib_windows:
            return
        msg = Vibration()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.window_s = VIB_WINDOW_S
        msg.low_mv = [w[0] for w in self.vib_windows]
        msg.high_mv = [w[1] for w in self.vib_windows]
        msg.mean_mv = [w[2] for w in self.vib_windows]
        self.vib_windows = []
        self.vib_pub.publish(msg)

    def watch_imu(self):
        """Keep an IMU running, and publish the samples that came."""
        if self.imu_pub is None:
            return
        now = time.monotonic()
        if self.imu_asked is None or now - self.imu_asked >= IMU_ASK_S:
            if self.link.send(f'IMU {IMU_ASK_MS}'):
                self.imu_asked = now
        if not self.imu_samples:
            return
        msg = ImuSamples()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = 'imu'
        msg.sample_s = IMU_SAMPLE_S
        msg.accel_x = [s[0][0] for s in self.imu_samples]
        msg.accel_y = [s[0][1] for s in self.imu_samples]
        msg.accel_z = [s[0][2] for s in self.imu_samples]
        msg.turn_x = [s[1][0] for s in self.imu_samples]
        msg.turn_y = [s[1][1] for s in self.imu_samples]
        msg.turn_z = [s[1][2] for s in self.imu_samples]
        if self.imu_orientation is not None:
            msg.has_orientation = True
            (msg.orientation.w, msg.orientation.x, msg.orientation.y,
             msg.orientation.z) = self.imu_orientation
        (msg.calibration_system, msg.calibration_gyro,
         msg.calibration_accel) = self.imu_calibration
        self.imu_samples = []
        self.imu_pub.publish(msg)

    def on_imu_line(self, line):
        """Take a motion-sensor line; return False if it is not one."""
        words = line.split()
        if len(words) == 3 and words[0] == 'IMUCAL' and words[2].isdigit():
            if words[1] == 'LOADED':
                self.get_logger().info(
                    'imu: the board wrote its saved calibration into the chip')
            elif words[1] == 'EMPTY':
                self.get_logger().info(
                    'imu: the board keeps no calibration for the chip; '
                    'scripts/imu_calibrate.py makes one (docs/flashlight.md '
                    's12)')
            return True
        sample = parse_imu(line)
        if sample is not None:
            self.imu_samples.append(sample[:2])
            return True
        slow = parse_imuq(line)
        if slow is not None:
            self.imu_orientation = slow['orientation']
            if self.imu_found is not True:
                self.imu_found = True
                self.get_logger().info(
                    f'imu: the BNO055 is streaming (a read took up to '
                    f"{slow['read_us']} us)")
            if slow['calibration'] != self.imu_calibration:
                self.imu_calibration = slow['calibration']
                system, gyro, accel = slow['calibration']
                self.get_logger().info(f'imu: calibration system {system}, '
                                       f'gyro {gyro}, accel {accel} (of 3)')
            return True
        if len(words) == 3 and words[0] == 'IMU' and words[2].isdigit():
            if words[1] == 'NONE' and self.imu_found is not False:
                self.imu_found = False
                self.get_logger().warning(
                    'imu: no BNO055 answered on the board (D21 SDA, D22 SCL, '
                    'address 0x28); asking again every '
                    f'{IMU_ASK_S:.0f} s')
            return words[1] in ('NONE', 'END')
        return False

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
            self.vib_asked = None   # it restarted with no VIB running
            self.imu_asked = None   # nor an IMU
            self.imu_orientation = None
            return
        window = parse_vib(line)
        if window is not None:
            self.vib_windows.append(window)
            return
        if self.on_imu_line(line):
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
