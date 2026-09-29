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
from rclpy.qos import (DurabilityPolicy, QoSProfile, ReliabilityPolicy,
                       qos_profile_sensor_data)
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import CameraInfo, CompressedImage, Image, Joy
from std_msgs.msg import Bool, Empty, String

from arm_station.cameras import registry as camera_registry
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

# The station is a /joy publisher like any other - invariant 4: keyboard,
# on-screen panel and Arduino are peers, and no input source gets a private
# channel. Sensor-data QoS to match what cartesian_teleop subscribes with;
# reliable would retransmit a stale stick, which is worse than dropping it.
JOY_QOS = qos_profile_sensor_data

# Camera feeds, same reasoning: the newest frame is the only one worth
# having, and a retransmitted stale one costs a decode for nothing.
CAMERA_QOS = qos_profile_sensor_data


class StationBridge(QObject):

    ready_changed = pyqtSignal(bool)
    diagnostics_received = pyqtSignal(object)
    # The arm's own reports, which are what the control panel is drawn from.
    # Never what the panel asked for - see control_panel's docstring.
    mode_changed = pyqtSignal(str)
    halted_changed = pyqtSignal(bool)
    enclosure_changed = pyqtSignal(bool)
    # (camera id, QImage) and (camera id,). Liveness is judged from the
    # second, never the first - contracts section 5.
    camera_frame = pyqtSignal(str, object)
    camera_info = pyqtSignal(str)
    # A code from power/sequence.py, as camera_pi_power reports it.
    camera_pi_power_changed = pyqtSignal(str)

    def __init__(self, node_name: str = 'station_gui', cameras=()):
        super().__init__()
        self._node_name = node_name
        self._cameras = tuple(cameras)
        # Cameras already complained about, so a feed we cannot draw says so
        # once instead of once per frame at 30 Hz.
        self._undrawable = set()
        self._node = None
        self._executor = None
        self._thread = None
        self._owns_context = False

    def start(self) -> None:
        if not rclpy.ok():
            # No signal handlers from rclpy. Its defaults catch SIGINT and
            # SIGTERM and only shut ROS down, which left the window up with a
            # dead bridge after a Ctrl+C. station_app owns those signals: they
            # quit the event loop, and stop() below takes ROS down in order.
            rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
            self._owns_context = True

        self._node = Node(self._node_name)
        self._node.create_subscription(Bool, '/station/ready', self._on_ready, LATCHED)
        self._node.create_subscription(
            DiagnosticArray, '/station/diagnostics', self._on_diagnostics, 10)

        # The arm's latched state. All three are transient-local, so the panel
        # learns where the arm already is the moment it connects rather than
        # waiting for the next change - which matters because the station is
        # routinely started after the stack.
        self._node.create_subscription(
            String, '/arm_teleop/mode', self._on_mode, LATCHED)
        self._node.create_subscription(
            Bool, '/arm_teleop/halted', self._on_halted, LATCHED)
        self._node.create_subscription(
            Bool, '/arm_teleop/enclosure', self._on_enclosure, LATCHED)

        for camera in self._cameras:
            # Bound per camera rather than parsed out of the topic name at
            # callback time: the id is known here, and doing it later would
            # put topic-name parsing in the hot path of every frame.
            #
            # The message type follows the camera's declared transport, not a
            # global setting, because a fleet is mixed: a Gazebo-bridged raw
            # camera and an MJPEG one from the capture Pi coexist, and the
            # cameras themselves are expected to change. registry.Camera
            # owns which topic that means.
            compressed = camera.transport == camera_registry.TRANSPORT_COMPRESSED
            self._node.create_subscription(
                CompressedImage if compressed else Image,
                camera.subscribe_topic,
                lambda msg, cid=camera.id, comp=compressed:
                    self._on_camera_frame(cid, msg, comp),
                CAMERA_QOS)
            self._node.create_subscription(
                CameraInfo, camera.info_topic,
                lambda msg, cid=camera.id: self.camera_info.emit(cid),
                CAMERA_QOS)

        # Latched, so a station started after the node still learns the
        # Pi's state straight away rather than showing an unpressable button.
        self._node.create_subscription(
            String, '/station/camera_pi/power',
            lambda msg: self.camera_pi_power_changed.emit(str(msg.data)), LATCHED)

        self._joy_pub = self._node.create_publisher(Joy, '/joy', JOY_QOS)
        # Volatile, never latched: a latched request would be replayed to a
        # restarted camera_pi_power, which would then restart the Pi.
        self._restart_pub = self._node.create_publisher(
            Empty, '/station/camera_pi/restart',
            QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        self._set_mode_pub = self._node.create_publisher(
            String, '/arm_teleop/set_mode', 10)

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

    def _on_camera_frame(self, camera_id: str, msg, compressed=False) -> None:
        """Convert at the boundary, so nothing in ui/ imports a message type.

        A frame this build cannot draw emits nothing at all rather than a
        null image: the tile then goes to STANDBY on its own when the info
        ages out, which is the honest answer for a feed we cannot show.

        It says WHICH frame it could not draw, once per camera. Silence here
        was the worst part of the old behaviour - a tile that never shows a
        picture looks identical whether the encoding is wrong, the JPEG is
        truncated or the cable is out. rclpy's own once=True is per call
        site, so with six cameras only the first would ever speak; this keeps
        its own set.
        """
        from arm_station.ui.camera_view import (frame_from_compressed,
                                                frame_from_ros)
        image = (frame_from_compressed(msg) if compressed
                 else frame_from_ros(msg))
        if image is not None:
            self.camera_frame.emit(camera_id, image)
            return
        if camera_id not in self._undrawable:
            self._undrawable.add(camera_id)
            what = (f'compressed format {getattr(msg, "format", "?")!r}'
                    if compressed else f'encoding {getattr(msg, "encoding", "?")!r}')
            self._node.get_logger().warn(
                f'{camera_id}: cannot draw {what}; this camera will stay blank')

    def _on_mode(self, msg) -> None:
        self.mode_changed.emit(str(msg.data))

    def _on_halted(self, msg) -> None:
        self.halted_changed.emit(bool(msg.data))

    def _on_enclosure(self, msg) -> None:
        self.enclosure_changed.emit(bool(msg.data))

    # --- the panel talking to the arm --------------------------------------

    def publish_joy(self, axes, buttons) -> None:
        """Send one /joy frame. Called at the panel's send rate.

        Stamped, because cartesian_teleop drops input older than its stale
        timeout and an unstamped message would be read as time zero - which
        is always stale, so the arm would ignore the panel entirely.
        """
        if self._node is None:
            return
        msg = Joy()
        msg.header.stamp = self._node.get_clock().now().to_msg()
        msg.axes = [float(v) for v in axes]
        msg.buttons = [int(v) for v in buttons]
        self._joy_pub.publish(msg)

    def request_mode(self, mode: str) -> None:
        """Ask the arm for a mode. It answers on /arm_teleop/mode, or not."""
        if self._node is None:
            return
        self._set_mode_pub.publish(String(data=str(mode)))

    def request_camera_pi_restart(self) -> None:
        """Ask camera_pi_power to restart the camera Pi. It answers on
        /station/camera_pi/power, or not."""
        if self._node is None:
            return
        self._restart_pub.publish(Empty())

    # --- what kind of graph this is ------------------------------------------

    def clock_published(self) -> bool:
        """True when something publishes /clock - that is, a simulator.

        The arm view's RViz needs use_sim_time on the simulator and must not
        have it on the real arm, and the launch files that know which is which
        do not start it. Asked once the stack reports ready, because by then
        the sim's /clock bridge is certainly up: readiness waits for the
        controllers, and those are loaded by gzserver itself.
        """
        if self._node is None:
            return False
        return self._node.count_publishers('/clock') > 0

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
