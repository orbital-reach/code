#!/usr/bin/env python3
"""Watches the stack and says whether a child may start flying.

    ros2 run arm_station station_supervisor

Publishes /station/ready (latched) and /station/diagnostics. It is the only
thing that answers "is the arm up?", and the GUI does nothing but believe it -
which is what keeps readiness logic out of the widgets.

Readiness is judged from **controller state**, not from processes being alive.
A spawner that exited zero proves nothing: the controller it loaded can still
be inactive, and a process that is running can be wedged. list_controllers is
the only source that actually knows, so this node asks it and nothing else.

Every rule about what a reading MEANS lives in assessment.py, with no ROS in
sight. This file gathers a snapshot and publishes the verdict; if you are
looking for why something is a warning rather than an error, it is there.
"""

import time

import rclpy
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from controller_manager_msgs.srv import ListControllers
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Joy, JointState
from std_msgs.msg import Bool, String

from arm_interfaces.msg import ArmContact

from arm_station.health import codes
from arm_station.health.assessment import (
    DEFAULT_REQUIRED_CONTROLLERS,
    JOINT_STATES_TIMEOUT_S,
    JOY_TIMEOUT_S,
    Observation,
    assess,
    is_ready,
)
from arm_station.health.power_cut import on_purpose, PowerCutWatch
from arm_station.health.reachability import Reachability
from arm_station.lights.settings import load_settings

LATCHED = QoSProfile(depth=1,
                     durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)

SENSOR = QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT)

LEVEL_TO_DIAGNOSTIC = {
    codes.OK: DiagnosticStatus.OK,
    codes.WARN: DiagnosticStatus.WARN,
    codes.ERROR: DiagnosticStatus.ERROR,
    codes.STALE: DiagnosticStatus.STALE,
}

DEFAULT_RATE_HZ = 2.0

# How long an unanswered list_controllers call is tolerated before the
# controller_manager is presumed gone. See _poll_controllers: this is not
# belt-and-braces, it is load-bearing.
CONTROLLER_CALL_TIMEOUT_S = 2.0

# What each power node reports, by the device name the pings use: the
# power-cut watch must know when the station itself is switching one off
# (D-080). All latched.
POWER_TOPICS = {
    'arm': '/station/arm/power',
    'camera_pi': '/station/camera_pi/power',
    'lights': '/station/lights/state',
}

# The camera computer's address, the same default camera_pi_power uses for
# its pi_host. Keep the two equal: the device line and the RESTART CAMERAS
# button must be asking the same machine.
DEFAULT_CAMERA_PI_HOST = '192.168.0.246'


def _lights_host() -> str:
    """The LED controller's address, from the lights node's own lights.toml.

    '' on a machine with no lights, which means there is nothing to ping.
    """
    settings, _problems = load_settings()
    return settings.host if settings else ''


class Supervisor(Node):

    def __init__(self, **kwargs):
        super().__init__('station_supervisor', **kwargs)

        self.declare_parameter('required_controllers',
                               list(DEFAULT_REQUIRED_CONTROLLERS))
        self.declare_parameter('rate_hz', DEFAULT_RATE_HZ)
        self.declare_parameter('joint_states_timeout_s', JOINT_STATES_TIMEOUT_S)
        self.declare_parameter('joy_timeout_s', JOY_TIMEOUT_S)
        # Empty means "do not ping it" (D-046). run_station.sh passes the arm's
        # address only where the real arm is configured; the mock arm has no
        # address to ping, and a mock station must not say NO CONTACT.
        self.declare_parameter('arm_host', '')
        self.declare_parameter('camera_pi_host', DEFAULT_CAMERA_PI_HOST)

        self._required = tuple(
            self.get_parameter('required_controllers').value)
        self._joint_states_timeout = float(
            self.get_parameter('joint_states_timeout_s').value)
        self._joy_timeout = float(self.get_parameter('joy_timeout_s').value)

        self._reachability = Reachability({
            name: host for name, host in (
                ('arm', self.get_parameter('arm_host').value),
                ('camera_pi', self.get_parameter('camera_pi_host').value),
                ('lights', _lights_host()),
            ) if host
        })
        self._reachability.start()
        # D-080: the devices going silent together, which is the emergency
        # stop's cut, and what each power node last said.
        self._power_cut = PowerCutWatch()
        self._power_states = {name: None for name in POWER_TOPICS}
        self._cut_logged = None

        # Wall-clock, not the node clock: this measures whether messages are
        # still arriving, which stays a real-time question even when a
        # simulator's clock is paused or scaled.
        self._last_joint_states = None
        self._last_joy = None
        self._halted = False
        self._blocked = False
        self._blocked_by_self = False
        self._contact = None
        self._contact_stop = True
        self._parking = False
        self._controller_states = None
        self._pending = None
        self._pending_since = None
        self._last_ready = None

        self.create_subscription(JointState, '/joint_states',
                                 self._on_joint_states, SENSOR)
        self.create_subscription(Joy, '/joy', self._on_joy, SENSOR)
        self.create_subscription(Bool, '/arm_teleop/halted',
                                 self._on_halted, LATCHED)
        self.create_subscription(Bool, '/arm_teleop/blocked',
                                 self._on_blocked, LATCHED)
        self.create_subscription(Bool, '/arm_teleop/blocked_by_self',
                                 self._on_blocked_by_self, LATCHED)
        # D-036: latched by mycobot_bridge; silent on mock and in Gazebo.
        self.create_subscription(ArmContact, '/arm/contact',
                                 self._on_contact, LATCHED)
        # Whether teleop stops the arm on HARD (D-066, amended 2026-11-11).
        self.create_subscription(Bool, '/arm_teleop/contact_stop',
                                 self._on_contact_stop, LATCHED)
        self.create_subscription(String, '/arm_teleop/mode',
                                 self._on_mode, LATCHED)
        for name, topic in POWER_TOPICS.items():
            self.create_subscription(
                String, topic,
                lambda msg, name=name: self._on_power(name, msg), LATCHED)

        self._controllers_client = self.create_client(
            ListControllers, '/controller_manager/list_controllers')

        self.diagnostics_pub = self.create_publisher(
            DiagnosticArray, '/station/diagnostics', 10)
        self.ready_pub = self.create_publisher(Bool, '/station/ready', LATCHED)

        # Say "not ready" immediately. The topic is latched, so a GUI started
        # at any later point still learns the splash should be up, rather than
        # waiting on the first tick to hear anything at all.
        self._publish_ready(False)

        rate = float(self.get_parameter('rate_hz').value)
        self.create_timer(1.0 / rate, self._tick)

        self.get_logger().info(
            f'Supervisor up. Required controllers: {", ".join(self._required)}')

    # --- inputs -----------------------------------------------------------

    def _on_joint_states(self, _msg):
        self._last_joint_states = time.monotonic()

    def _on_joy(self, _msg):
        self._last_joy = time.monotonic()

    def _on_halted(self, msg):
        self._halted = bool(msg.data)

    def _on_blocked(self, msg):
        self._blocked = bool(msg.data)

    def _on_blocked_by_self(self, msg):
        self._blocked_by_self = bool(msg.data)

    def _on_contact(self, msg):
        self._contact = msg.level

    def _on_contact_stop(self, msg):
        self._contact_stop = bool(msg.data)

    def _on_mode(self, msg):
        self._parking = msg.data == 'PARK'

    def _on_power(self, name, msg):
        self._power_states[name] = msg.data

    def _poll_controllers(self):
        """Ask list_controllers, without ever blocking the executor.

        A synchronous call from inside a timer callback deadlocks a
        single-threaded executor: the response can only be processed by the
        spin this call is sitting inside. So the future is carried across
        ticks instead, and at most one is ever in flight.
        """
        now = time.monotonic()

        if self._pending is not None:
            if self._pending.done():
                try:
                    response = self._pending.result()
                    self._controller_states = {
                        c.name: c.state for c in response.controller}
                except Exception as exc:                  # noqa: BLE001
                    self.get_logger().warn(f'list_controllers failed: {exc}')
                    self._controller_states = None
                self._clear_pending()
            elif now - self._pending_since > CONTROLLER_CALL_TIMEOUT_S:
                # A server that dies holding our request leaves this future
                # pending forever - it never resolves and never raises. Without
                # this branch the poll returns early every tick from then on,
                # the last good answer is believed for the rest of the session,
                # and the splash never comes back over a stack that is gone.
                # Measured on the Pi, 2026-09-19: killing the control stack left
                # the station reporting CONTROLLERS_READY indefinitely.
                if self._controller_states is not None:
                    # Only on the way from "known" to "unknown". A station
                    # left sitting with no stack would otherwise write this
                    # line every tick, all day, into the Pi's journal.
                    self.get_logger().warn(
                        'list_controllers unanswered - presuming controller_manager is gone')
                self._pending.cancel()
                self._controllers_client.remove_pending_request(self._pending)
                self._controller_states = None
                self._clear_pending()
            else:
                return

        if not self._controllers_client.service_is_ready():
            # No controller_manager yet, or it went away. Either way we no
            # longer know anything about the controllers - which is not the
            # same as knowing they are stopped.
            self._controller_states = None
            return

        self._pending = self._controllers_client.call_async(
            ListControllers.Request())
        self._pending_since = now

    def _clear_pending(self):
        self._pending = None
        self._pending_since = None

    def _watch_power(self, now, devices):
        """Fold this look into the power-cut watch, and log what changed."""
        cut = self._power_cut.update(now, devices, on_purpose(self._power_states))
        if cut is not None and self._cut_logged != cut.at:
            self.get_logger().warning(
                f'power cut: {", ".join(cut.devices)} went silent together')
        elif cut is None and self._cut_logged is not None:
            self.get_logger().info('power back: every device in the cut answers again')
        self._cut_logged = None if cut is None else cut.at
        return cut

    def _observe(self) -> Observation:
        now = time.monotonic()
        devices = self._reachability.snapshot()
        power_cut = self._watch_power(now, devices)
        return Observation(
            controller_states=self._controller_states,
            joint_states_age_s=(None if self._last_joint_states is None
                                else now - self._last_joint_states),
            joy_age_s=(None if self._last_joy is None
                       else now - self._last_joy),
            devices=devices,
            power_cut=power_cut,
            power_back=self._power_cut.back,
            teleop_publishers=self.count_publishers('/arm_teleop/mode'),
            halted=self._halted,
            blocked=self._blocked,
            blocked_by_self=self._blocked_by_self,
            contact=self._contact,
            contact_stop=self._contact_stop,
            parking=self._parking,
            required_controllers=self._required,
            joint_states_timeout_s=self._joint_states_timeout,
            joy_timeout_s=self._joy_timeout,
        )

    # --- outputs ----------------------------------------------------------

    def _tick(self):
        self._poll_controllers()
        findings = assess(self._observe())
        self._publish_diagnostics(findings)

        ready = is_ready(findings)
        if ready != self._last_ready:
            self._publish_ready(ready)

    def _publish_diagnostics(self, findings):
        msg = DiagnosticArray()
        msg.header.stamp = self.get_clock().now().to_msg()
        for finding in findings:
            status = DiagnosticStatus()
            status.name = finding.subsystem
            status.level = LEVEL_TO_DIAGNOSTIC[finding.level]
            # A stable code, never kid-facing words. contracts section 3.
            status.message = finding.code
            status.values = [KeyValue(key=k, value=str(v))
                             for k, v in finding.values.items()]
            msg.status.append(status)
        self.diagnostics_pub.publish(msg)

    def _publish_ready(self, ready: bool):
        self._last_ready = ready
        self.ready_pub.publish(Bool(data=ready))
        self.get_logger().info(
            'Stack READY - releasing the splash' if ready
            else 'Stack NOT ready - splash held')


def main():
    rclpy.init()
    node = Supervisor()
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
