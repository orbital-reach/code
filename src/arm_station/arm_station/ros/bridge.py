"""rclpy on its own thread, re-emitted as Qt signals.

The only module that touches both rclpy and Qt. Two rules keep it safe: nothing
here touches a Qt widget, and nothing in ui/ calls rclpy except through this
object. Qt keeps the main thread because X11 requires it, and the executor runs
beside it so ROS latency never blocks a repaint.
"""

import threading
import time

import rclpy
from diagnostic_msgs.msg import DiagnosticArray
from PyQt5.QtCore import QObject, pyqtSignal
from rclpy.executors import ExternalShutdownException, SingleThreadedExecutor
from rclpy.node import Node
from rclpy.qos import (DurabilityPolicy, QoSProfile, ReliabilityPolicy,
                       qos_profile_sensor_data)
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import CameraInfo, CompressedImage, Image, JointState, Joy
from std_msgs.msg import Bool, Empty, Float32, Int32, String
from visualization_msgs.msg import MarkerArray

from arm_interfaces.msg import (ArmContact, AssistPlan, AssistState, AssistWaypoint,
                                LightScene, ObjectsInView, SceneObjects, TagDetections)
from arm_station.cameras import registry as camera_registry
from arm_station.assist import waypoints as assist_plan
from arm_station.panel import displays as panel_displays
from arm_station.panel import startup as panel_startup
try:
    from arm_interfaces.msg import PanelLights
except ImportError:
    # An arm_interfaces built before D-072 (2026-11-18): the panel's lights
    # go dark, and the rest of the station runs. colcon build it.
    PanelLights = None
try:
    from arm_interfaces.msg import MissionClock
except ImportError:
    # An arm_interfaces built before the panel's displays (2026-12-04): the
    # mission display stays blank, and the rest runs. colcon build it.
    MissionClock = None
from arm_station.cameras import tags as tag_views
from arm_station.cameras import things as thing_views
from arm_station.cameras.scene import SIM_SCENE_TOPIC
from arm_station.control import joints as arm_joints
from arm_station import contact_stop
from arm_station.blocks import words as block_words
from arm_station import door
from arm_station import flashlight
from arm_station import lidar_state
from arm_station.health import codes
from arm_station.health.assessment import Finding
from arm_station.lights.node import POWER_TOPIC, scene_from, SCENE_TOPIC, STATE_TOPIC
from arm_station.ros import object_markers
from arm_station.ros.starfield import STARFIELD_TOPIC, starfield_markers
from arm_station.sound.node import (MUSIC_MUTED_TOPIC, MUSIC_TOPIC, NO_CARD,
                                    OBJECT_CARD_TOPIC, OBJECTS_MUTED_TOPIC,
                                    OBJECTS_RESET_TOPIC, SAY_TOPIC,
                                    STATE_TOPIC as SOUND_STATE_TOPIC,
                                    STOP_TOPIC as SOUND_STOP_TOPIC,
                                    VOLUME_TOPIC as SOUND_VOLUME_TOPIC)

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

# Where run_station.sh's game_controller_node publishes the gamepad (D-027).
GAMEPAD_TOPIC = '/station/gamepad/joy'
# Where panel_driver publishes the physical control panel (D-047).
PANEL_TOPIC = '/station/panel/joy'
# Where block_bridge publishes a Scratch program's feed, and BLOCK CODE on
# or off, which the bridge waits for before a program may drive (D-050).
# LATCHED: it is state, and a bridge restarted after the GUI must find it.
CODE_TOPIC = '/station/code/joy'
CODE_ENABLED_TOPIC = '/station/code/enabled'

# Camera feeds, same reasoning: the newest frame is the only one worth
# having, and a retransmitted stale one costs a decode for nothing.
CAMERA_QOS = qos_profile_sensor_data
# Each camera's tile is drawn from at most this many of its frames a second;
# the frames between are dropped BEFORE the JPEG decode. Measured 2026-11-16,
# six cameras streaming into the station: decoding every frame held the
# bridge's spin thread at ~75% of one core (3 s /proc sample; the Qt thread
# had ~12%), while the operator saw the GUI lag - that the busy spin thread
# starved the Qt loop through the GIL is inferred, not measured. The real
# feeds ran 18-30 fps that day, so the frame after a dropped one is at most
# about a 1/18 s older picture.
#
# The cap keeps a schedule, not a gap since the last frame drawn. The gap
# rule let an 18 fps feed through at every other frame: the frame after a
# drawn one came 55 ms later, inside the 67 ms gap. Measured 2026-11-20 by
# replaying 15 s of the four corners' real arrival times (18.2-18.3 a
# second) through both rules: 9.1-9.2 drawn a second with the gap rule,
# 14.9-15.1 with this one.
CAMERA_DRAW_HZ = 15.0
CAMERA_DRAW_PERIOD_S = 1.0 / CAMERA_DRAW_HZ
# StationBridge._deliver's "nothing waiting": None is a value a slot may get.
_NOTHING = object()


def next_due(due, now, period):
    """
    When the frame after one let through `now` may be let through.

    On schedule (this frame came less than a period after it was due), the
    next is due one period after this one was, so an 18 fps feed under a 15
    Hz cap keeps 15 a second. A feed that fell a whole period behind starts
    a new schedule from now, so a gap is not made up with a burst.
    """
    if due is None or now - due >= period:
        return now + period
    return due + period


# The lidar's point cloud, and the request that starts it over. arm_lidar's
# cloud_builder owns both (docs/lidar.md section 10).
LIDAR_CLOUD_TOPIC = '/lidar/cloud'
LIDAR_CLEAR_TOPIC = '/station/lidar/clear'
# How many sweeps the cloud remembers, 0 for all (D-078). LATCHED: it is
# state, and the cloud_builder each TOOL change starts must find it.
LIDAR_KEEP_SWEEPS_TOPIC = '/station/lidar/keep_sweeps'
# How far the lidar's automatic scan has got, 0 to 1 (D-054): teleop's,
# latched, for the STOP SCAN button. D-031's /station/lidar/step_mode is gone:
# every scanning mode keeps still scans only, so the GUI has nothing to say.
SCAN_PROGRESS_TOPIC = '/arm_teleop/scan/progress'

# True while a finished mission wants the teacher (D-034). LATCHED: it is
# state, and the teacher's light, whatever node ends up owning it, has to
# find it on starting up after the GUI.
ATTENTION_TOPIC = '/station/attention'


# Latched state signals the bridge keeps the last value of, for
# StationBridge.connect_latched. State only: a report that is an event (a
# rest_result, a home_result) must never be handed over twice.
KEPT_SIGNALS = ('arm_power_changed', 'tool_changed', 'fitted_tool_changed',
                'tool_open_changed', 'camera_pi_power_changed', 'rest_pose_known')


class StationBridge(QObject):

    ready_changed = pyqtSignal(bool)
    diagnostics_received = pyqtSignal(object)
    # The arm's own reports, which are what the control panel is drawn from.
    # Never what the panel asked for - see control_panel's docstring.
    mode_changed = pyqtSignal(str)
    # How far a lidar SCAN has got, 0 to 1 (D-054).
    scan_progress = pyqtSignal(float)
    # What a press of SCAN came to (lidar_state.py): an answer, so never
    # kept and handed over again.
    scan_result = pyqtSignal(str)
    # Whether the real lidar's scans arrive: ONLINE / OFFLINE, from
    # lidar_remote (lidar_state.py). Nothing where it does not run, which is
    # wherever the lidar is not on the real arm.
    lidar_state_changed = pyqtSignal(str)
    halted_changed = pyqtSignal(bool)
    enclosure_changed = pyqtSignal(bool)
    # The arm's joints in chain order, from /robot_description, and which
    # one JOINT_EDIT is driving, from /arm_teleop/selected_joint.
    joints_changed = pyqtSignal(list)
    selected_joint_changed = pyqtSignal(str)
    # 'none', 'ground-parallel' or 'ground-facing', from the arm.
    heading_lock_changed = pyqtSignal(str)
    # 'slow', 'normal', 'fast' or 'fastest', from the arm.
    speed_changed = pyqtSignal(str)
    # (camera id, QImage) and (camera id,). Liveness is judged from the
    # second, never the first - contracts section 5.
    camera_frame = pyqtSignal(str, object)
    camera_info = pyqtSignal(str)
    # (camera id, cameras.tags.TagView): what tag_detector found in one of
    # that camera's pictures (D-052). Empty views too: they clear the boxes.
    camera_tags = pyqtSignal(str, object)
    # Assisted mode (D-053): ((name, kind), ...) from /objects, and teleop's
    # AssistState as an assist.waypoints.PlanState.
    objects_changed = pyqtSignal(object)
    assist_state = pyqtSignal(object)
    # (camera id, cameras.things.ThingsView): the things a SIMULATION view
    # shows, and where, from sim_view_objects (D-053, stage 3).
    camera_things = pyqtSignal(str, object)
    # (signal name, camera id): a camera_frame, camera_tags or camera_things
    # value is waiting for Qt's thread (_post). Private: connected to _deliver.
    _mail_waiting = pyqtSignal(str, str)
    # A code from power/sequence.py, as camera_pi_power reports it.
    camera_pi_power_changed = pyqtSignal(str)
    # A code from power/arm_sequence.py, as arm_power reports it.
    arm_power_changed = pyqtSignal(str)
    # The tool the station flies with now, a word from power/tool.py, as
    # arm_power reports it (D-031): the screen arm's own while block code
    # has given it one (D-057).
    tool_changed = pyqtSignal(str)
    # The tool on the real arm's flange, the TOOL dropdown's (D-057).
    fitted_tool_changed = pyqtSignal(str)
    # Whether arm_power takes a tool request now: the dropdown greys from
    # it, not from the power state (2026-12-02).
    tool_open_changed = pyqtSignal(bool)
    # What the magnet's driver says it is (/magnet/state), and whether the
    # lidar's cloud is recording: what lights CLOSE for each (D-059).
    magnet_changed = pyqtSignal(bool)
    lidar_recording_changed = pyqtSignal(bool)
    # What gripper_teleop is doing to the jaws, OPENING, CLOSING or IDLE
    # (/arm_teleop/gripper_state): what lights OPEN and CLOSE for a gripper.
    gripper_state_changed = pyqtSignal(str)
    # (axes, buttons) from the gamepad's reader (D-027). Raw: what each
    # index means is the gamepad layout's business, not the bridge's.
    gamepad_received = pyqtSignal(list, list)
    # The same from panel_driver, for the physical control panel (D-047).
    panel_received = pyqtSignal(list, list)
    # The same from block_bridge, for a Scratch program (D-050).
    code_received = pyqtSignal(list, list)
    # The lights node's state: NOT_CONFIGURED / OFFLINE / ONLINE (D-030).
    lights_state_changed = pyqtSignal(str)
    # The sound node's state, a sound/state.py code (D-033).
    sound_state_changed = pyqtSignal(str)
    # flashlight_driver's: ONLINE / OFFLINE (D-056). Nothing where it does
    # not run, which is wherever there is no flashlight.toml.
    flashlight_state_changed = pyqtSignal(str)
    # The enclosure door, from the same driver: OPEN / CLOSED / UNKNOWN
    # (D-061). Nothing where it does not run.
    door_state_changed = pyqtSignal(str)
    # Whether the door holds the real arm (D-061, amended 2026-11-30), from
    # cartesian_teleop. Only the real arm's ever says True.
    door_frozen_changed = pyqtSignal(bool)
    # The arm pushing on something, mycobot_bridge's /arm/contact level
    # (D-036): NONE, CONTACT, HARD or OFF. For the panel's light C (D-072).
    arm_contact_changed = pyqtSignal(str)
    # The rest pose (D-035): whether teleop has a park pose for what is
    # fitted, and what it answered SET REST POSE (cartesian_teleop's
    # PARK_RESULTS).
    rest_pose_known = pyqtSignal(bool)
    rest_result = pyqtSignal(str)
    # What teleop answered SET HOME (D-044; cartesian_teleop's HOME_RESULTS).
    home_result = pyqtSignal(str)

    def __init__(self, node_name: str = 'station_gui', cameras=()):
        super().__init__()
        self._node_name = node_name
        self._cameras = tuple(cameras)
        # Which registry groups have their feeds subscribed, and the
        # subscriptions each camera holds while its group is. Only the
        # exhibit's own cameras to begin with: the simulation views are
        # subscribed when the cameras window shows them - see watch_group.
        self._watched = {camera_registry.GROUP_CAMERAS}
        self._camera_subs = {}
        # Cameras already complained about, so a feed we cannot draw says so
        # once instead of once per frame at 30 Hz.
        self._undrawable = set()
        # When each camera's next frame may be drawn (CAMERA_DRAW_HZ).
        self._camera_next_draw = {}
        # The newest camera_frame, camera_tags and camera_things value for
        # each camera, not yet handed to Qt's thread: one each at most (_post).
        self._mailbox = {}
        self._mailbox_lock = threading.Lock()
        self._mail_waiting.connect(self._deliver)
        # Assisted mode (D-053): the things last on /objects and PATH's plan,
        # for the ARM VIEW's markers. Here, not in start(): a plan may be sent
        # before the bridge is up.
        self._object_names = None
        self._last_objects = None
        self._plan = ()
        self._node = None
        self._executor = None
        self._panel_lights_pub = None
        self._mission_clock_pub = None
        # The arm's joints and its rest pose, by name, for at_rest() (D-072).
        # Written on ROS's thread, read on Qt's: each is replaced whole.
        self._joints = {}
        self._rest_pose = {}
        self._thread = None
        self._owns_context = False
        # The last value each latched state signal carried (KEPT_SIGNALS),
        # for connect_latched. Written on ROS's thread, read on Qt's.
        self._latest = {}

    def _keep(self, name, value) -> None:
        """Note `value` as the latest of signal `name`, then emit it."""
        self._latest[name] = value
        getattr(self, name).emit(value)

    def connect_latched(self, name, slot) -> None:
        """Connect `slot` to latched state signal `name`, and hand it the value already heard.

        A latched message can arrive the moment start() subscribes, and an
        emit reaches only the slots connected at that moment
        (station-gui-testing.md s4, 2026-10-31). station_app connects
        several slots after start(), and on 2026-11-20 the station opened
        with arm_power saying ON_SCREEN and neither SWITCH TO REAL ARM nor
        TOOL showing, the two drawn by slots connected there. Connected
        first and handed the value after, a slot misses nothing; a value
        landing in between may reach it twice, which a state setter takes
        as one.
        """
        if name not in KEPT_SIGNALS:
            raise ValueError(f'{name} is not a kept latched signal: {KEPT_SIGNALS}')
        getattr(self, name).connect(slot)
        if name in self._latest:
            slot(self._latest[name])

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
            Float32, SCAN_PROGRESS_TOPIC,
            lambda msg: self.scan_progress.emit(float(msg.data)), LATCHED)
        self._node.create_subscription(
            String, lidar_state.SCAN_RESULT_TOPIC,
            lambda msg: self.scan_result.emit(str(msg.data)), 10)
        self._node.create_subscription(
            String, lidar_state.STATE_TOPIC,
            lambda msg: self.lidar_state_changed.emit(str(msg.data)), LATCHED)
        self._node.create_subscription(
            Bool, '/arm_teleop/halted', self._on_halted, LATCHED)
        self._node.create_subscription(
            Bool, '/arm_teleop/enclosure', self._on_enclosure, LATCHED)
        self._node.create_subscription(
            String, '/arm_teleop/selected_joint',
            lambda msg: self.selected_joint_changed.emit(str(msg.data)),
            LATCHED)
        self._node.create_subscription(
            String, '/arm_teleop/heading_lock',
            lambda msg: self.heading_lock_changed.emit(str(msg.data)),
            LATCHED)
        self._node.create_subscription(
            String, '/arm_teleop/speed',
            lambda msg: self.speed_changed.emit(str(msg.data)),
            LATCHED)
        # robot_state_publisher latches it, which is also where RViz gets
        # the arm from - so the buttons and the ARM VIEW describe one robot.
        self._node.create_subscription(
            String, '/robot_description', self._on_description, LATCHED)

        self._subscribe_watched_cameras()

        # Latched, so a station started after the node still learns the
        # Pi's state straight away rather than showing an unpressable button.
        self._node.create_subscription(
            String, '/station/camera_pi/power',
            lambda msg: self._keep('camera_pi_power_changed', str(msg.data)), LATCHED)
        # Latched for the same reason. The panel never ACTS on a first,
        # latched report - see ControlPanel.set_arm_power.
        self._node.create_subscription(
            String, '/station/arm/power',
            lambda msg: self._keep('arm_power_changed', str(msg.data)), LATCHED)
        # What is on the flange, latched by arm_power (D-031), and what the
        # real arm has when the screen arm has something else (D-057).
        self._node.create_subscription(
            String, '/station/arm/tool',
            lambda msg: self._keep('tool_changed', str(msg.data)), LATCHED)
        self._node.create_subscription(
            String, '/station/arm/fitted_tool',
            lambda msg: self._keep('fitted_tool_changed', str(msg.data)), LATCHED)
        self._node.create_subscription(
            Bool, '/station/arm/tool_open',
            lambda msg: self._keep('tool_open_changed', bool(msg.data)), LATCHED)
        # Both latched by their nodes, the arm flown's (D-059).
        self._node.create_subscription(
            Bool, '/magnet/state',
            lambda msg: self.magnet_changed.emit(bool(msg.data)), LATCHED)
        self._node.create_subscription(
            Bool, '/lidar/cloud/recording',
            lambda msg: self.lidar_recording_changed.emit(bool(msg.data)),
            LATCHED)
        # Latched by gripper_teleop, which says IDLE as it starts.
        self._node.create_subscription(
            String, '/arm_teleop/gripper_state',
            lambda msg: self.gripper_state_changed.emit(str(msg.data)),
            LATCHED)

        # The gamepad, as game_controller_node reads it - on its own topic,
        # never /joy: the panel is the one /joy publisher and the gamepad
        # drives the panel (D-027). Sensor QoS, as for /joy itself.
        self._node.create_subscription(
            Joy, GAMEPAD_TOPIC,
            lambda msg: self.gamepad_received.emit(
                [float(v) for v in msg.axes], [int(v) for v in msg.buttons]),
            JOY_QOS)
        # The physical control panel, the same way round (D-047).
        self._node.create_subscription(
            Joy, PANEL_TOPIC,
            lambda msg: self.panel_received.emit(
                [float(v) for v in msg.axes], [int(v) for v in msg.buttons]),
            JOY_QOS)
        # A Scratch program, the same way round again (D-050).
        self._node.create_subscription(
            Joy, CODE_TOPIC,
            lambda msg: self.code_received.emit(
                [float(v) for v in msg.axes], [int(v) for v in msg.buttons]),
            JOY_QOS)
        self._code_enabled_pub = self._node.create_publisher(
            Bool, CODE_ENABLED_TOPIC, LATCHED)
        self._code_enabled_pub.publish(Bool(data=False))

        self._joy_pub = self._node.create_publisher(Joy, '/joy', JOY_QOS)
        # Volatile, never latched: a latched request would be replayed to a
        # restarted camera_pi_power, which would then restart the Pi.
        self._restart_pub = self._node.create_publisher(
            Empty, '/station/camera_pi/restart',
            QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        # SHUT DOWN's half for the cameras (D-025). Volatile for the same
        # reason: a replayed request would turn the Pi off.
        self._camera_off_pub = self._node.create_publisher(
            Empty, '/station/camera_pi/shutdown',
            QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        # Volatile, never latched, for the same reason: a replayed request
        # would switch the arm when arm_power restarted.
        self._arm_power_pub = self._node.create_publisher(
            Bool, '/station/arm/power_request',
            QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        # SHUT DOWN's forced offs (D-051), volatile for the same reason: a
        # replay would cut a plug whenever its node restarted.
        self._arm_force_pub = self._node.create_publisher(
            Empty, '/station/arm/force_off',
            QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        self._camera_force_pub = self._node.create_publisher(
            Empty, '/station/camera_pi/force_off',
            QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        # RESTART EVERYTHING after a power cut (D-080), volatile for the same
        # reason: a replay would switch the arm on, or wake the camera Pi,
        # whenever their node restarted.
        self._arm_restart_pub = self._node.create_publisher(
            Empty, '/station/arm/restart_request',
            QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        self._camera_wake_pub = self._node.create_publisher(
            Empty, '/station/camera_pi/wake',
            QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        # The arm on the screen while the real one stays on (D-028). Volatile
        # for the same reason: a replay would move the real arm to rest.
        self._screen_pub = self._node.create_publisher(
            Bool, '/station/arm/screen_request',
            QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        # CLEAR SCAN. Volatile, never latched, for the same reason: a
        # replayed request would empty a restarted cloud_builder's cloud.
        # The tool request (D-031). Volatile, never latched: a replay would
        # restart a restarted arm_power's stack with it.
        self._tool_pub = self._node.create_publisher(
            String, '/station/arm/tool_request',
            QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        self._lidar_clear_pub = self._node.create_publisher(
            Empty, LIDAR_CLEAR_TOPIC,
            QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        self._lidar_keep_sweeps_pub = self._node.create_publisher(
            Int32, LIDAR_KEEP_SWEEPS_TOPIC, LATCHED)
        self._set_mode_pub = self._node.create_publisher(
            String, '/arm_teleop/set_mode', 10)
        # SCREEN MODE's freeze (D-079): absolute, where /joy's STOP toggles.
        # Reliable and queued, as teleop subscribes: "halt on" is not a
        # sample to drop. Teleop answers on /arm_teleop/halted.
        self._set_halted_pub = self._node.create_publisher(
            Bool, '/arm_teleop/set_halted', 10)
        # A REQUEST: cartesian_teleop owns the selection and answers on
        # /arm_teleop/selected_joint. The same topic joint_edit_markers'
        # RViz column asks on.
        self._select_joint_pub = self._node.create_publisher(
            String, '/arm_teleop/select_joint', 10)
        # The room's lighting (D-030). LATCHED, unlike the requests above: a
        # scene is state, sending it twice changes nothing, and a lights node
        # that restarts must find the room's lighting waiting for it.
        self._lights_pub = self._node.create_publisher(LightScene, SCENE_TOPIC, LATCHED)
        # The lights' plug, for SHUT DOWN. Volatile, never latched, for the
        # arm's reason: a replayed "off" would darken a restarted node's room.
        self._lights_power_pub = self._node.create_publisher(
            Bool, POWER_TOPIC, QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        self._node.create_subscription(
            String, STATE_TOPIC,
            lambda msg: self.lights_state_changed.emit(str(msg.data)), LATCHED)
        # Sound (D-033). The song is LATCHED, for the lights' reason: it is
        # state, and a restarted sound node must find it. A page to read and
        # STOP are requests, never latched: replayed to a restarted node, a
        # page nobody asked for would be read out.
        self._music_pub = self._node.create_publisher(String, MUSIC_TOPIC, LATCHED)
        self._say_pub = self._node.create_publisher(
            String, SAY_TOPIC, QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        self._say_stop_pub = self._node.create_publisher(
            Empty, SOUND_STOP_TOPIC, QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        self._node.create_subscription(
            String, SOUND_STATE_TOPIC,
            lambda msg: self.sound_state_changed.emit(str(msg.data)), LATCHED)
        # The CONTROLS panel's Volume slider (2026-11-11), LATCHED like the
        # song: it is state, and a restarted sound node must find it.
        self._volume_pub = self._node.create_publisher(Float32, SOUND_VOLUME_TOPIC, LATCHED)
        # Options' mute for the music (2026-11-18), LATCHED for the same reason.
        self._music_muted_pub = self._node.create_publisher(Bool, MUSIC_MUTED_TOPIC, LATCHED)
        self._attention_pub = self._node.create_publisher(Bool, ATTENTION_TOPIC, LATCHED)
        # The objects' sounds (D-062): which card is open and whether Options
        # muted them are state, LATCHED; a mission opening or closing is a
        # request, as a page to read is.
        self._object_card_pub = self._node.create_publisher(Int32, OBJECT_CARD_TOPIC, LATCHED)
        self._objects_muted_pub = self._node.create_publisher(
            Bool, OBJECTS_MUTED_TOPIC, LATCHED)
        self._objects_reset_pub = self._node.create_publisher(
            Empty, OBJECTS_RESET_TOPIC, QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        # Whether the arm stops itself on a hard hit (D-066, amended
        # 2026-11-11). LATCHED: every SWITCH TO REAL ARM starts a new
        # teleop, which must still find the grown-up's choice.
        self._contact_stop_pub = self._node.create_publisher(
            Bool, contact_stop.SET_TOPIC, LATCHED)
        # DOOR SENSOR OFF (D-061, amended 2026-11-30), LATCHED for the same
        # reason: the real arm's teleop starts at every SWITCH TO REAL ARM.
        self._door_stop_pub = self._node.create_publisher(
            Bool, door.SET_TOPIC, LATCHED)
        # Whether block code may say typed words (D-068). LATCHED, so a
        # block_bridge that starts after the GUI still hears it.
        self._code_typing_pub = self._node.create_publisher(
            Bool, block_words.TYPING_TOPIC, LATCHED)
        # The flashlight (D-056). Both levels are LATCHED, for the lights'
        # reason: they are state, and a driver or twin started later must
        # find them. The slider's goes to the twin's spotlight; the real
        # light's, dark unless the real arm is flown, to flashlight_driver.
        self._flashlight_pub = self._node.create_publisher(
            Float32, flashlight.LEVEL_TOPIC, LATCHED)
        self._flashlight_real_pub = self._node.create_publisher(
            Float32, flashlight.REAL_LEVEL_TOPIC, LATCHED)
        self._node.create_subscription(
            String, flashlight.STATE_TOPIC,
            lambda msg: self.flashlight_state_changed.emit(str(msg.data)), LATCHED)
        self._node.create_subscription(
            String, door.STATE_TOPIC,
            lambda msg: self.door_state_changed.emit(str(msg.data)), LATCHED)
        self._node.create_subscription(
            Bool, door.FROZEN_TOPIC,
            lambda msg: self.door_frozen_changed.emit(bool(msg.data)), LATCHED)
        self._node.create_subscription(
            ArmContact, '/arm/contact',
            lambda msg: self.arm_contact_changed.emit(str(msg.level)), LATCHED)
        # The control panel's lights (D-072): latched, so a panel_driver
        # started after the GUI still has them.
        if PanelLights is not None:
            self._panel_lights_pub = self._node.create_publisher(
                PanelLights, panel_startup.LIGHTS_TOPIC, LATCHED)
        else:
            print('station: arm_interfaces has no PanelLights; build it, or the '
                  'control panel\'s lights stay dark')
        # The mission display's clock (control-panel.md s24), latched too.
        if MissionClock is not None:
            self._mission_clock_pub = self._node.create_publisher(
                MissionClock, panel_displays.MISSION_CLOCK_TOPIC, LATCHED)
        # The open mission's simulation scene (D-038). LATCHED, like the
        # song: it is state, and a twin started later has to find it.
        self._sim_scene_pub = self._node.create_publisher(String, SIM_SCENE_TOPIC, LATCHED)
        # SET REST POSE (D-035): a request, never latched - replayed to a
        # restarted teleop it would make wherever the arm then is the rest
        # pose. The pose in force is latched state; the answer is not.
        self._set_rest_pub = self._node.create_publisher(
            Empty, '/arm_teleop/set_park', QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        self._node.create_subscription(
            JointState, '/arm_teleop/park', self._on_rest_pose, LATCHED)
        # The joints, kept and never signalled: asked for by at_rest() when
        # the control panel's switch 1 or 2 asks for SHUT DOWN (D-072).
        self._node.create_subscription(
            JointState, '/joint_states',
            lambda msg: setattr(self, '_joints', dict(zip(msg.name, msg.position))), 1)
        self._node.create_subscription(
            String, '/arm_teleop/park_result',
            lambda msg: self.rest_result.emit(str(msg.data)),
            QoSProfile(depth=10, reliability=ReliabilityPolicy.RELIABLE))
        # SET HOME (D-044): the same request and answer, for HOME's pose.
        self._set_home_pub = self._node.create_publisher(
            Empty, '/arm_teleop/set_home', QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
        self._node.create_subscription(
            String, '/arm_teleop/home_result',
            lambda msg: self.home_result.emit(str(msg.data)),
            QoSProfile(depth=10, reliability=ReliabilityPolicy.RELIABLE))
        # The ARM VIEW's sky: station_arm.rviz shows the arm floating in space
        # (user request, 2026-10-13). LATCHED and sent once: the stars never
        # change, and the station's RViz starts after the bridge.
        self._starfield_pub = self._node.create_publisher(
            MarkerArray, STARFIELD_TOPIC, LATCHED)
        self._starfield_pub.publish(starfield_markers())
        # The objects assisted mode knows of (D-053), drawn in the ARM VIEW:
        # /objects as markers, cleared when it falls quiet (object_markers).
        self._objects_pub = self._node.create_publisher(
            MarkerArray, object_markers.OBJECTS_MARKERS_TOPIC, 1)
        self._objects_watch = object_markers.ObjectsWatch()
        self._node.create_subscription(
            SceneObjects, object_markers.OBJECTS_TOPIC, self._on_objects, 1)
        self._node.create_timer(0.5, self._check_objects)
        # Assisted mode's plan (D-053): the station's list, whole, latched so
        # a teleop started after the GUI still has it; teleop's state back.
        self._assist_plan_pub = self._node.create_publisher(
            AssistPlan, '/arm_teleop/assist/plan', LATCHED)
        self._node.create_subscription(
            AssistState, '/arm_teleop/assist/state',
            lambda msg: self.assist_state.emit(assist_plan.state_from_msg(msg)), LATCHED)

        self._executor = SingleThreadedExecutor()
        self._executor.add_node(self._node)
        self._thread = threading.Thread(target=self._spin, name='station_ros', daemon=True)
        self._thread.start()

    # --- camera feeds ---------------------------------------------------------

    def watch_group(self, group: str, watched: bool) -> None:
        """Subscribe to a camera group's feeds, or drop them.

        Unsubscribing is what makes an unshown group free. Every Gazebo camera
        is always_on 0 behind a lazy bridge, so a sensor renders only while
        something subscribes - and the image AND camera_info subscriptions
        each count. Hidden tiles that stayed subscribed would keep Gazebo
        rendering six views nobody can see.

        Safe from the Qt thread: rclpy wakes the executor when a subscription
        is created or destroyed, and defers a destroy until the executor is
        done with it.
        """
        if watched:
            self._watched.add(group)
        else:
            self._watched.discard(group)
        if self._node is not None:
            self._subscribe_watched_cameras()

    def _subscribe_watched_cameras(self) -> None:
        for camera in self._cameras:
            wanted = camera.group in self._watched
            if wanted and camera.id not in self._camera_subs:
                self._camera_subs[camera.id] = self._subscribe_camera(camera)
            elif not wanted and camera.id in self._camera_subs:
                for sub in self._camera_subs.pop(camera.id):
                    self._node.destroy_subscription(sub)

    def _subscribe_camera(self, camera) -> tuple:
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
        image = self._node.create_subscription(
            CompressedImage if compressed else Image,
            camera.subscribe_topic,
            lambda msg, cid=camera.id, comp=compressed:
                self._on_camera_frame(cid, msg, comp),
            CAMERA_QOS)
        info = self._node.create_subscription(
            CameraInfo, camera.info_topic,
            lambda msg, cid=camera.id: self.camera_info.emit(cid),
            CAMERA_QOS)
        # tag_detector's findings (D-052). Subscribed and dropped with the
        # camera's group like its pictures; a tags subscription costs Gazebo
        # nothing, since no sensor is behind it.
        found = self._node.create_subscription(
            TagDetections, tag_views.tags_topic(camera),
            lambda msg, cid=camera.id:
                self._post('camera_tags', cid, tag_views.view_from_msg(msg)),
            CAMERA_QOS)
        # What things the view shows (D-053), for right-clicking them. Only
        # the sim's views have it; a tags-like topic, and no sensor behind it.
        seen = self._node.create_subscription(
            ObjectsInView, thing_views.objects_topic(camera),
            lambda msg, cid=camera.id:
                self._post('camera_things', cid, thing_views.view_from_msg(msg)),
            CAMERA_QOS)
        return image, info, found, seen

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

        Frames over CAMERA_DRAW_HZ per camera are dropped here, before the
        decode, which is what made this thread expensive (the constant's
        comment has the measurement). So is a frame that comes while the
        camera's last one is still waiting for Qt's thread: it would only
        replace that one unseen (_post).
        """
        if self._frame_waiting(camera_id):
            return
        now = time.monotonic()
        due = self._camera_next_draw.get(camera_id)
        if due is not None and now < due:
            return
        self._camera_next_draw[camera_id] = next_due(due, now,
                                                     CAMERA_DRAW_PERIOD_S)
        from arm_station.ui.camera_view import (frame_from_compressed,
                                                frame_from_ros)
        image = (frame_from_compressed(msg) if compressed
                 else frame_from_ros(msg))
        if image is not None:
            self._post('camera_frame', camera_id, image)
            return
        if camera_id not in self._undrawable:
            self._undrawable.add(camera_id)
            what = (f'compressed format {getattr(msg, "format", "?")!r}'
                    if compressed else f'encoding {getattr(msg, "encoding", "?")!r}')
            self._node.get_logger().warn(
                f'{camera_id}: cannot draw {what}; this camera will stay blank')

    def _post(self, signal: str, camera_id: str, value) -> None:
        """
        Hand `value` to Qt's thread as `signal`, the newest only.

        Each camera's pictures, tags and outlines used to cross as one queued
        signal per message, and Qt's queue keeps everything it is given. On
        2026-11-30, in Sound Hunt, the GUI thread fell behind and the station
        grew to 9.0 GB in 2 min 18 s, until the kernel killed it; in a second
        run a probe counted 730 QImages alive, where the tiles draw one each
        (station-gui-testing.md s4, "Lessons from Sound Hunt's lag").
        Now a value still waiting is replaced, never queued behind: at most
        one per signal and camera, whatever the GUI thread's pace.

        From Qt's own thread the wake-up is a direct call, delivered at once.
        """
        key = (signal, camera_id)
        with self._mailbox_lock:
            waiting = key in self._mailbox
            self._mailbox[key] = value
        if not waiting:
            self._mail_waiting.emit(signal, camera_id)

    def _deliver(self, signal: str, camera_id: str) -> None:
        """On Qt's thread: emit the newest value posted for this camera."""
        with self._mailbox_lock:
            value = self._mailbox.pop((signal, camera_id), _NOTHING)
        if value is not _NOTHING:
            getattr(self, signal).emit(camera_id, value)

    def _frame_waiting(self, camera_id: str) -> bool:
        with self._mailbox_lock:
            return ('camera_frame', camera_id) in self._mailbox

    def _on_objects(self, msg) -> None:
        self._objects_watch.saw(time.monotonic())
        self._last_objects = msg
        self._draw_objects()
        names = tuple((o.name, o.kind) for o in msg.objects)
        if names != self._object_names:
            self._object_names = names
            self.objects_changed.emit(names)

    def _draw_objects(self) -> None:
        """The ARM VIEW's things and PATH's waypoints over them, from the last /objects."""
        msg = self._last_objects
        if msg is None:
            return
        markers = object_markers.object_markers(msg)
        markers.markers += object_markers.waypoint_markers(msg, self._plan)
        self._objects_pub.publish(markers)

    def publish_assist_plan(self, waypoints) -> None:
        """Send the waypoint list (assist.waypoints.Waypoint) to teleop, whole."""
        self._plan = tuple(waypoints)
        if self._node is None:
            return
        self._draw_objects()
        msg = AssistPlan()
        msg.header.stamp = self._node.get_clock().now().to_msg()
        msg.waypoints = [AssistWaypoint(id=int(w.id), object=w.object, action=w.action)
                         for w in waypoints]
        self._assist_plan_pub.publish(msg)

    def _check_objects(self) -> None:
        if self._objects_watch.due_clear(time.monotonic()):
            self._objects_pub.publish(object_markers.cleared())
            self._last_objects = None
            self._object_names = ()
            self.objects_changed.emit(())

    def _on_mode(self, msg) -> None:
        self.mode_changed.emit(str(msg.data))

    def _on_halted(self, msg) -> None:
        self.halted_changed.emit(bool(msg.data))

    def _on_enclosure(self, msg) -> None:
        self.enclosure_changed.emit(bool(msg.data))

    def _on_description(self, msg) -> None:
        """Turn the URDF into joint names here, so ui/ never sees XML.

        A description this build cannot walk says so once in the log and
        leaves the buttons waiting, rather than drawing a guess.
        """
        try:
            names = arm_joints.arm_joints(str(msg.data))
        except arm_joints.JointsError as error:
            self._node.get_logger().warn(
                f'no joint buttons: {error}', once=True)
            return
        self.joints_changed.emit(names)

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

    def request_halted(self, halted: bool) -> None:
        """Freeze the arm, or let it go (D-079). It answers on halted, or not."""
        if self._node is None:
            return
        self._set_halted_pub.publish(Bool(data=bool(halted)))

    def request_joint(self, name: str) -> None:
        """Ask the arm to select a joint. It answers on selected_joint, or not."""
        if self._node is None:
            return
        self._select_joint_pub.publish(String(data=str(name)))

    def request_arm_power(self, on: bool) -> None:
        """Ask arm_power to turn the real arm on or off. It answers on
        /station/arm/power, or not."""
        if self._node is None:
            return
        self._arm_power_pub.publish(Bool(data=bool(on)))

    def request_arm_force_off(self) -> None:
        """Ask arm_power to force the real arm off (D-051): it interrupts
        what it is doing and cuts the plug. It answers on /station/arm/power."""
        if self._node is None:
            return
        self._arm_force_pub.publish(Empty())

    def request_camera_pi_force_off(self) -> None:
        """Ask camera_pi_power to force the camera Pi off (D-051). It answers
        on /station/camera_pi/power, or not."""
        if self._node is None:
            return
        self._camera_force_pub.publish(Empty())

    def request_arm_restart(self) -> None:
        """Ask arm_power for the arm back on after a power cut, flown on the
        screen (D-080). It answers on /station/arm/power, or not."""
        if self._node is None:
            return
        self._arm_restart_pub.publish(Empty())

    def request_camera_pi_wake(self) -> None:
        """Ask camera_pi_power to switch the camera Pi on if its plug is off
        (D-080). It answers on /station/camera_pi/power, or not."""
        if self._node is None:
            return
        self._camera_wake_pub.publish(Empty())

    def request_screen(self, to_screen: bool) -> None:
        """Ask arm_power for the arm on the screen (True) or the real arm
        (False). It answers on /station/arm/power, or not."""
        if self._node is None:
            return
        self._screen_pub.publish(Bool(data=bool(to_screen)))

    def request_camera_pi_restart(self) -> None:
        """Ask camera_pi_power to restart the camera Pi. It answers on
        /station/camera_pi/power, or not."""
        if self._node is None:
            return
        self._restart_pub.publish(Empty())

    def request_camera_pi_shutdown(self) -> None:
        """Ask camera_pi_power to turn the camera Pi off and leave it off. It
        answers on /station/camera_pi/power, or not."""
        if self._node is None:
            return
        self._camera_off_pub.publish(Empty())

    def publish_lighting(self, requests) -> None:
        """The lighting the room should show: lights/plan.py StripRequests."""
        if self._node is None:
            return
        self._lights_pub.publish(scene_from(requests))

    def request_tool(self, tool: str) -> None:
        """Ask arm_power to restart with `tool` on the flange (D-031)."""
        if self._node is None:
            return
        self._tool_pub.publish(String(data=str(tool)))

    def request_lights_power(self, on: bool) -> None:
        """Ask the lights node to switch its plug. It answers on
        /station/lights/state, or not."""
        if self._node is None:
            return
        self._lights_power_pub.publish(Bool(data=bool(on)))

    def publish_music(self, path: str) -> None:
        """The song that should play now, as a path; '' for silence."""
        if self._node is None:
            return
        self._music_pub.publish(String(data=str(path)))

    def publish_music_muted(self, muted: bool) -> None:
        """Options' switch: every song silent, or playing (D-033, amended 2026-11-18)."""
        if self._node is None:
            return
        self._music_muted_pub.publish(Bool(data=bool(muted)))

    def publish_volume(self, level: float) -> None:
        """The Volume slider's level, 0 silent to 1 the station's normal levels."""
        if self._node is None:
            return
        self._volume_pub.publish(Float32(data=float(level)))

    def request_speech(self, text: str) -> None:
        """Ask the sound node to read `text` aloud. It answers on
        /station/sound/state, or not."""
        if self._node is None:
            return
        self._say_pub.publish(String(data=str(text)))

    def request_speech_stop(self) -> None:
        """Ask the sound node to stop reading."""
        if self._node is None:
            return
        self._say_stop_pub.publish(Empty())

    def publish_object_card(self, tag: int) -> None:
        """A scan opened tag `tag`'s card (D-062): its sound plays in full."""
        if self._node is None:
            return
        self._object_card_pub.publish(Int32(data=int(tag)))

    def publish_object_card_closed(self) -> None:
        """The card closed: that object is quiet until it is scanned again."""
        self.publish_object_card(NO_CARD)

    def publish_objects_muted(self, muted: bool) -> None:
        """Options' switch: every object's sound off, or on (D-062)."""
        if self._node is None:
            return
        self._objects_muted_pub.publish(Bool(data=bool(muted)))

    def publish_contact_stop(self, on: bool) -> None:
        """Options' switch: the arm stops itself on a hard hit, or not."""
        if self._node is None:
            return
        self._contact_stop_pub.publish(Bool(data=bool(on)))

    def publish_door_stop(self, on: bool) -> None:
        """Options' DOOR SENSOR OFF: the door holds the real arm, or not."""
        if self._node is None:
            return
        self._door_stop_pub.publish(Bool(data=bool(on)))

    def publish_code_typing(self, on: bool) -> None:
        """Options' switch: block code may say typed words, or only its phrases."""
        if self._node is None:
            return
        self._code_typing_pub.publish(Bool(data=bool(on)))

    def request_objects_reset(self) -> None:
        """A mission opened or closed: no object has been heard yet."""
        if self._node is None:
            return
        self._objects_reset_pub.publish(Empty())

    def _on_rest_pose(self, msg) -> None:
        self._rest_pose = dict(zip(msg.name, msg.position))
        self._keep('rest_pose_known', len(msg.position) > 0)

    def at_rest(self, tolerance_rad):
        """Whether the arm flown is at the rest pose for its tool, every
        joint within `tolerance_rad`, as arm_power judges it; None with no
        rest pose or no joints to judge by."""
        rest, joints = self._rest_pose, self._joints
        if not rest or any(name not in joints for name in rest):
            return None
        return all(abs(joints[name] - value) <= tolerance_rad
                   for name, value in rest.items())

    def publish_panel_lights(self, lights: dict) -> None:
        """The control panel's lights, by name, as panel/startup.py's words."""
        if self._node is None or self._panel_lights_pub is None:
            return
        names = sorted(lights)
        msg = PanelLights()
        msg.name = names
        msg.pattern = [panel_startup.PATTERN_CODES.get(lights[n], 0) for n in names]
        self._panel_lights_pub.publish(msg)

    def publish_mission_clock(self, running: bool, seconds: float, stamp: float) -> None:
        """The mission display's clock (panel/displays.py's MissionTimer):
        `seconds` was the mission's time at `stamp`, by the wall clock."""
        if self._node is None or self._mission_clock_pub is None:
            return
        msg = MissionClock()
        whole = int(stamp)
        msg.stamp.sec = whole
        msg.stamp.nanosec = min(int((stamp - whole) * 1e9), 999_999_999)
        msg.running = bool(running)
        msg.seconds = float(seconds)
        self._mission_clock_pub.publish(msg)

    def publish_attention(self, wanted: bool) -> None:
        """Whether a finished mission is calling the teacher (D-034)."""
        if self._node is None:
            return
        self._attention_pub.publish(Bool(data=bool(wanted)))

    def publish_flashlight_level(self, level: float) -> None:
        """The flashlight slider's level, 0 dark to 1 full (D-056)."""
        if self._node is None:
            return
        self._flashlight_pub.publish(Float32(data=float(level)))

    def publish_real_flashlight_level(self, level: float) -> None:
        """What the real flashlight should show, 0 dark to 1 full (D-056)."""
        if self._node is None:
            return
        self._flashlight_real_pub.publish(Float32(data=float(level)))

    def publish_code_enabled(self, on: bool) -> None:
        """BLOCK CODE on or off (D-050), latched for block_bridge."""
        if self._node is None:
            return
        self._code_enabled_pub.publish(Bool(data=bool(on)))

    def publish_sim_scene(self, name: str) -> None:
        """The open mission's simulation scene, by name; '' for none (D-038)."""
        if self._node is None:
            return
        self._sim_scene_pub.publish(String(data=str(name)))

    def request_set_rest(self) -> None:
        """Ask teleop to make where the arm is now its rest pose (D-035).
        It answers on /arm_teleop/park_result, or not."""
        if self._node is None:
            return
        self._set_rest_pub.publish(Empty())

    def request_set_home(self) -> None:
        """Ask teleop to make where the arm is now its home (D-044).
        It answers on /arm_teleop/home_result, or not."""
        if self._node is None:
            return
        self._set_home_pub.publish(Empty())

    def request_lidar_clear(self) -> None:
        """Ask the lidar's cloud_builder to start its cloud over."""
        if self._node is None:
            return
        self._lidar_clear_pub.publish(Empty())

    def publish_lidar_keep_sweeps(self, sweeps: int) -> None:
        """How many sweeps the lidar's cloud remembers, 0 for all (D-078)."""
        if self._node is None:
            return
        self._lidar_keep_sweeps_pub.publish(Int32(data=int(sweeps)))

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

    def lidar_cloud_published(self) -> bool:
        """True when something publishes the lidar's cloud: CLEAR SCAN applies."""
        if self._node is None:
            return False
        return self._node.count_publishers(LIDAR_CLOUD_TOPIC) > 0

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
