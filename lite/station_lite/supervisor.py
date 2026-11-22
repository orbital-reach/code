"""
Whether a child may start flying, for Station Lite, by the station's own rules. D-069.

On the station, arm_station's `health/supervisor.py` says `/station/ready` and
`/station/diagnostics`, and the GUI holds its splash until ready. It cannot
run in Lite as it is: it asks controller_manager's `list_controllers`
service, which Lite's rclpy has not, and it pings the arm, the camera Pi
(`192.168.0.246` unless told otherwise) and the lights over the network,
which Lite must never do (docs/station-lite.md s2).

So this node gathers the same `Observation` in the process, with the
controllers' states asked of the screen arm directly and no devices, and
hands it to the station's own `assess()` and `is_ready()`. What counts as
ready, and every finding's code, stay the station's. What is copied is only
the gathering: the topics heard, with the station supervisor's QoS, and how
each sets its field. lite/tests/test_supervisor.py holds the two together,
topic for topic and field for field, so that a reading the station adds
fails there until Lite gathers it too.
"""

import time

from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import JointState, Joy
from std_msgs.msg import Bool, String

from arm_interfaces.msg import ArmContact
from arm_station.health import codes
from arm_station.health.assessment import (DEFAULT_REQUIRED_CONTROLLERS,
                                           JOINT_STATES_TIMEOUT_S, JOY_TIMEOUT_S,
                                           Observation, assess, is_ready)

# The station supervisor's, word for word (test_supervisor.py checks).
LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)
SENSOR = QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT)
RATE_HZ = 2.0
LEVEL_TO_DIAGNOSTIC = {
    codes.OK: DiagnosticStatus.OK,
    codes.WARN: DiagnosticStatus.WARN,
    codes.ERROR: DiagnosticStatus.ERROR,
    codes.STALE: DiagnosticStatus.STALE,
}

# Observation's fields this node leaves at their defaults, and why.
LEFT_AT_DEFAULT = {
    'devices': 'Lite has no devices to ping',
    'required_controllers': "the station's default, which its launch does not change",
    'joint_states_timeout_s': "the station's default",
    'joy_timeout_s': "the station's default",
}


class LiteSupervisor(Node):
    """Says /station/ready and /station/diagnostics, from the station's assess()."""

    def __init__(self, controller_states):
        """`controller_states` answers as list_controllers would: {name: state}."""
        super().__init__('station_supervisor')
        self._controller_states = controller_states
        self._last_joint_states = None
        self._last_joy = None
        self._halted = False
        self._blocked = False
        self._contact = None
        self._contact_stop = True
        self._parking = False
        self._last_ready = None

        self.create_subscription(JointState, '/joint_states', self._on_joint_states, SENSOR)
        self.create_subscription(Joy, '/joy', self._on_joy, SENSOR)
        self.create_subscription(Bool, '/arm_teleop/halted', self._on_halted, LATCHED)
        self.create_subscription(Bool, '/arm_teleop/blocked', self._on_blocked, LATCHED)
        self.create_subscription(ArmContact, '/arm/contact', self._on_contact, LATCHED)
        self.create_subscription(Bool, '/arm_teleop/contact_stop',
                                 self._on_contact_stop, LATCHED)
        self.create_subscription(String, '/arm_teleop/mode', self._on_mode, LATCHED)

        self.diagnostics_pub = self.create_publisher(DiagnosticArray, '/station/diagnostics', 10)
        self.ready_pub = self.create_publisher(Bool, '/station/ready', LATCHED)
        self._publish_ready(False)
        self.create_timer(1.0 / RATE_HZ, self.tick)

    def _on_joint_states(self, _msg):
        self._last_joint_states = time.monotonic()

    def _on_joy(self, _msg):
        self._last_joy = time.monotonic()

    def _on_halted(self, msg):
        self._halted = bool(msg.data)

    def _on_blocked(self, msg):
        self._blocked = bool(msg.data)

    def _on_contact(self, msg):
        self._contact = msg.level

    def _on_contact_stop(self, msg):
        self._contact_stop = bool(msg.data)

    def _on_mode(self, msg):
        self._parking = msg.data == 'PARK'

    def observe(self) -> Observation:
        """What the station supervisor's _observe would see here."""
        now = time.monotonic()
        return Observation(
            controller_states=dict(self._controller_states()),
            joint_states_age_s=(None if self._last_joint_states is None
                                else now - self._last_joint_states),
            joy_age_s=None if self._last_joy is None else now - self._last_joy,
            teleop_publishers=self.count_publishers('/arm_teleop/mode'),
            halted=self._halted,
            blocked=self._blocked,
            contact=self._contact,
            contact_stop=self._contact_stop,
            parking=self._parking,
            required_controllers=DEFAULT_REQUIRED_CONTROLLERS,
            joint_states_timeout_s=JOINT_STATES_TIMEOUT_S,
            joy_timeout_s=JOY_TIMEOUT_S,
        )

    def tick(self):
        findings = assess(self.observe())
        msg = DiagnosticArray()
        msg.header.stamp = self.get_clock().now().to_msg()
        for finding in findings:
            status = DiagnosticStatus()
            status.name = finding.subsystem
            status.level = LEVEL_TO_DIAGNOSTIC[finding.level]
            status.message = finding.code
            status.values = [KeyValue(key=k, value=str(v)) for k, v in finding.values.items()]
            msg.status.append(status)
        self.diagnostics_pub.publish(msg)
        ready = is_ready(findings)
        if ready != self._last_ready:
            self._publish_ready(ready)

    def _publish_ready(self, ready: bool):
        self._last_ready = ready
        self.ready_pub.publish(Bool(data=ready))
        self.get_logger().info('Stack READY - releasing the splash' if ready
                               else 'Stack NOT ready - splash held')
