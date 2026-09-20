"""rclpy on its own thread, re-emitted as Qt signals.

The only module that touches both rclpy and Qt. Two rules keep it safe: nothing
here touches a Qt widget, and nothing in ui/ calls rclpy except through this
object. Qt keeps the main thread because X11 requires it, and the executor runs
beside it so ROS latency never blocks a repaint.
"""

import threading

import rclpy
from diagnostic_msgs.msg import DiagnosticArray
from PyQt5.QtCore import QObject, pyqtSignal
from rclpy.executors import ExternalShutdownException, SingleThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool

from arm_station.health import codes
from arm_station.health.assessment import Finding

DIAGNOSTIC_LEVELS = {0: codes.OK, 1: codes.WARN, 2: codes.ERROR, 3: codes.STALE}


def _level_name(raw) -> str:
    """DiagnosticStatus.level is a byte, which rclpy hands over as bytes."""
    if isinstance(raw, (bytes, bytearray)):
        raw = raw[0] if raw else 0
    return DIAGNOSTIC_LEVELS.get(int(raw), codes.STALE)


def findings_from_diagnostics(msg) -> list:
    """Translate at the boundary, so nothing in ui/ imports a message type.

    The same reason rclpy stops here: the widgets are easier to test, and
    easier to reason about, when the only thing crossing this line is a plain
    frozen dataclass.
    """
    return [Finding(subsystem=status.name,
                    level=_level_name(status.level),
                    code=status.message,
                    values={kv.key: kv.value for kv in status.values})
            for status in msg.status]


LATCHED = QoSProfile(
    depth=1,
    durability=DurabilityPolicy.TRANSIENT_LOCAL,
    reliability=ReliabilityPolicy.RELIABLE,
)


class StationBridge(QObject):

    ready_changed = pyqtSignal(bool)
    diagnostics_received = pyqtSignal(object)

    def __init__(self, node_name: str = 'station_gui'):
        super().__init__()
        self._node_name = node_name
        self._node = None
        self._executor = None
        self._thread = None
        self._owns_context = False

    def start(self) -> None:
        if not rclpy.ok():
            rclpy.init()
            self._owns_context = True

        self._node = Node(self._node_name)
        self._node.create_subscription(Bool, '/station/ready', self._on_ready, LATCHED)
        self._node.create_subscription(
            DiagnosticArray, '/station/diagnostics', self._on_diagnostics, 10)

        self._executor = SingleThreadedExecutor()
        self._executor.add_node(self._node)
        self._thread = threading.Thread(target=self._spin, name='station_ros', daemon=True)
        self._thread.start()

    def _spin(self) -> None:
        try:
            self._executor.spin()
        except (ExternalShutdownException, RuntimeError):
            pass

    def _on_ready(self, msg) -> None:
        self.ready_changed.emit(bool(msg.data))

    def _on_diagnostics(self, msg) -> None:
        self.diagnostics_received.emit(findings_from_diagnostics(msg))

    def stop(self) -> None:
        if self._executor is not None:
            self._executor.shutdown()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        if self._node is not None:
            self._node.destroy_node()
        if self._owns_context and rclpy.ok():
            rclpy.shutdown()
        self._node = self._executor = self._thread = None
