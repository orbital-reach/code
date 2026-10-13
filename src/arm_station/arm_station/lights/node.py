"""The lights node: makes the LED strips show the scene the station asks for.

    ros2 run arm_station lights

The GUI never touches hardware (contracts invariant 5), so it publishes the
lighting it wants on /station/lights/scene and this node owns the ESP32.
D-030 in docs/station-decisions.md has the reasoning; docs/led-strips/ the
hardware; ~/.config/arm_station/lights.toml says which strips this machine has.

**The scene topic is latched, unlike the power requests.** A scene is state,
not a request: "the room should look like this" stays true until replaced,
and a lights node that restarts must pick it up again. Sending it twice
changes nothing, which is what makes latching it safe.

/station/lights/state is one code from lights/plan.py: NOT_CONFIGURED,
OFFLINE or ONLINE, and with a plug POWERING_ON / POWERING_OFF / OFF /
FAILED_ON / FAILED_OFF.

**The plug** (lights.toml's plug_node) powers the decoder, and later the
ESP32. With `power_on_start`, which only run_station.sh passes, it is
switched on at start if it reads off, as the arm and camera Pi are (D-026).
/station/lights/power_request asks for on (true) or off (false); like the
arm's it is **never latched**, because a replayed "off" would put the room
dark each time this node restarted. lights/power.py has the switching.
"""

from pathlib import Path
import threading

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool, String

from arm_interfaces.msg import Blink, LightScene, StripLight
from arm_station.lights import plan
from arm_station.lights.esp32 import Esp32, read_web_password
from arm_station.lights.power import LightsPower
from arm_station.lights.settings import lights_path, load_settings
from arm_station.lights.sync import Lights
from arm_station.power.plug import MatterPlug

LATCHED = QoSProfile(depth=1,
                     durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)

# Requests are volatile, never latched: see the module docstring.
REQUEST = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)

SCENE_TOPIC = '/station/lights/scene'
STATE_TOPIC = '/station/lights/state'
POWER_TOPIC = '/station/lights/power_request'

# How often an idle node checks the ESP32 is there. A restart is noticed and
# healed within this, plus the time to resend the scene.
CHECK_S = 5.0


def requests_from(msg: LightScene) -> list[plan.StripRequest]:
    return [plan.StripRequest(
        strip=s.strip, rgb=(s.red, s.green, s.blue), brightness=s.brightness,
        blink=s.blink.enabled, interval_s=s.blink.interval_s, fade=s.blink.fade)
        for s in msg.strips]


def scene_from(requests) -> LightScene:
    """The message for a list of StripRequests: requests_from() turned round."""
    def byte(value):
        return min(max(int(value), 0), 255)
    return LightScene(strips=[StripLight(
        strip=r.strip, red=byte(r.rgb[0]), green=byte(r.rgb[1]), blue=byte(r.rgb[2]),
        brightness=float(r.brightness),
        blink=Blink(enabled=bool(r.blink), interval_s=float(r.interval_s), fade=bool(r.fade)))
        for r in requests])


class LightsNode(Node):

    def __init__(self):
        super().__init__('lights')
        path = self.declare_parameter('settings', str(lights_path())).value
        # Off unless asked: only the station's launcher switches the lights on.
        self._power_on_start = bool(self.declare_parameter('power_on_start', False).value)
        self._pub = self.create_publisher(String, STATE_TOPIC, LATCHED)
        self._state = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._lights = None
        self._power = None
        self._power_wanted = None   # the latest unhandled request: True, False or None
        self._worker = None

        settings, problems = load_settings(Path(path).expanduser())
        for problem in problems:
            self.get_logger().warning(f'lights.toml: {problem}')
        password = read_web_password(settings.secrets) if settings else None
        if settings is None or password is None:
            why = ('no lights settings at ' + path) if settings is None else (
                f'no web_password in {settings.secrets}')
            self.get_logger().info(f'{why}; this machine has no lights')
            self._report(plan.NOT_CONFIGURED)
            return

        self._lights = Lights(settings, Esp32(settings.host, password),
                              log=lambda text: self.get_logger().info(text))
        self.get_logger().info(
            f'LED strips at {settings.host}: '
            + ', '.join(f'{s.id} = output {s.output}' for s in settings.strips))
        if settings.plug_node is not None:
            plug = MatterPlug(settings.plug_node, 1, self.get_logger(), name='the lights plug')
            self._power = LightsPower(plug, self._report,
                                      log=lambda text: self.get_logger().info(text))
            self.create_subscription(Bool, POWER_TOPIC, self._on_power, REQUEST)
            self.get_logger().info(f'lights plug: Matter node {settings.plug_node}')
        self._report(plan.UNKNOWN)
        self.create_subscription(LightScene, SCENE_TOPIC, self._on_scene, LATCHED)
        # HTTP calls block for up to a few seconds each, so they run here
        # rather than in a ROS callback, where they would hold up the executor.
        self._worker = threading.Thread(target=self._run, name='lights', daemon=True)
        self._worker.start()

    def _on_scene(self, msg: LightScene) -> None:
        for problem in self._lights.want(requests_from(msg)):
            self.get_logger().warning(problem)
        self._wake.set()

    def _on_power(self, msg) -> None:
        self._power_wanted = bool(msg.data)
        self._wake.set()

    def _report(self, state: str) -> None:
        if state == self._state:
            return
        self._state = state
        self.get_logger().info(f'lights: {state}')
        self._pub.publish(String(data=state))

    def _run(self) -> None:
        if self._power is not None and self._power_on_start:
            self._power.turn_on(only_if_off=True)
            self._lights.forget()
        while not self._stop.is_set():
            self._wake.clear()
            wanted, self._power_wanted = self._power_wanted, None
            if wanted is not None and self._power is not None:
                if wanted:
                    self._power.turn_on()
                else:
                    self._power.turn_off()
                # Its plug was switched: the ESP32 is booting or gone. Seen
                # 2026-10-13: without this, the first miss after power-on was
                # taken for a blip and ONLINE stood for 5 s while it booted.
                self._lights.forget()
            # Switched off on request: the ESP32 may have gone with the plug,
            # and OFF must stand rather than turn into OFFLINE.
            if self._power is None or not self._power.off:
                self._report(self._lights.step())
            self._wake.wait(CHECK_S)

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._worker is not None:
            self._worker.join(timeout=5.0)


def main():
    rclpy.init()
    node = LightsNode()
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
