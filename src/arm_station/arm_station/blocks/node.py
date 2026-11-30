"""block_bridge: Scratch blocks in TurboWarp to the station's controls (D-050).

    ros2 run arm_station block_bridge

TurboWarp Desktop, with the station's extension (`resources/blocks/
arm_blocks.js`), opens a WebSocket to this node on localhost and sends one
JSON request per block. The node turns each into a feed of axes and buttons
(`blocks/runner.py`) and publishes it on /station/code/joy, **never /joy**:
the GUI moves its own on-screen controls from it through
`resources/gamepads/code.yaml`, as it does for the F310 and the panel, and
stays the one /joy publisher (contracts invariant 4).

**The gate.** The feed's `running` button is held - so the GUI lets the
program drive - only while all of these are true, and a running block is
stopped the moment one is not:

- a program is connected (one at a time: a new connection replaces the old);
- BLOCK CODE is on in the GUI, latched on /station/code/enabled. The GUI's
  button is the only way in;
- the station is on the screen arm, where `real_arm_possible` is true
  (run_station.sh sets it with ARM_HARDWARE=mycobot): /station/arm/power
  must say ON_SCREEN. Block code is screen-arm only until the user decides
  otherwise (docs/block-coding.md s8);
- teleop is running: /arm_teleop/mode has been heard.

**Lets go of everything** when TurboWarp disconnects, its stop sign is
pressed (the extension sends `stop`), the gate closes, or this node stops.
Messages keep being read while a block runs - the WebSocket test showed a
stop queued behind a move (docs/block-coding.md s6.2) - so a stop cancels
the move it interrupts.

Listens on localhost only, and accepts only TurboWarp's Origin
(`tw-editor://.`, measured s6.1), so a web page in a browser on this machine
cannot drive the arm.

**It also serves the blocks**, on the same port, to a plain GET of
`/arm_blocks.js` - and what the stage's 3D picture needs: three.js from
`resources/blocks/vendor/` at `/vendor/<name>`, and the arm's models at
`/mesh/<package>/<path>`, the robot description's `package://` files (only
models and pictures, only from inside that package's share folder). TurboWarp loads an extension from `http://localhost:8000/`
without asking and without its sandbox (its rule for extension developers,
read from TurboWarp 1.17.0's own code, docs/block-coding.md s9.6), so a
project that names that address opens with the arm's blocks already there:
the starter project (`blocks/starter.py`), and any project saved from it.
They always get the installed blocks, never a copy saved inside the project.

**And it sends the arm's picture** to the connected program, for the stage
(`blocks/picture.py`): the models RViz draws, from /robot_description, when
they change; and each link's pose, whenever it changes, at most at the
tick's rate.

The protocol, one JSON object per WebSocket text message:

    -> {"id": 7, "do": "move", "direction": "forward", "squares": 1}
    -> {"id": 8, "do": "gripper", "to": "open"}
    -> {"id": 9, "do": "home"}
    -> {"do": "stop"}
    <- {"id": 7, "ok": true, "said": "Moved 5.0 cm.", "moved_cm": 5.0}
    <- {"status": {"ready": false, "said": "Switch on BLOCK CODE on the station.",
                   "tool": "flexible_gripper", "magnet": null,
                   "typing": false, "phrases": ["Hello!", ...]}}
    -> {"id": 10, "do": "to", "x": 3, "y": 0, "z": 4}     in grid squares
    -> {"id": 11, "do": "above", "thing": "red_block"}
    -> {"id": 12, "do": "down_until"}, {"do": "speed", "to": "slow"},
       {"do": "point", "to": "down"}, {"do": "say", "text": "Hello"},
       {"do": "reset"}
    -> {"id": 14, "do": "tool", "to": "magnet"}    gripper, magnet or nothing:
       the arm on the screen's own tool, through arm_power (D-057); the
       gripper is the one flown, else the real arm's, else the flexible
       one (D-063); and
       {"do": "magnet", "to": "on"}
    -> {"id": 13, "do": "sim", "action": "add", "kind": "block", "colour": "red",
        "x": 3, "y": 1, "z": 0}         in grid squares; and remove, move, colour, background,
       sky, ground, light, flashlight, restart: blocks/node.py's _sim
    <- {"id": 13, "ok": true, "said": "Added the red block.", "name": "red_block"}
    <- {"model": {"visuals": [...]}}
    <- {"scene": {...} or null}     blocks/scene.py's message(), when it changes
    <- {"look": {...}}              blocks/scene.py's look_message(), when it changes
    <- {"picture": {"chain": [...], "jaws": [...], "tool": [...], "box": ...,
                    "links": {...}}}

A status is sent on connecting, whenever the gate opens or closes, and
whenever the tool flown, the magnet's state, or `typing` changes.

**"say" says only the station's phrases** (D-068, blocks/words.py), the
ones the status lists, unless a grown-up has let block code say typed
words in Options (latched on words.TYPING_TOPIC; `typing` in the status).
Then typed words are said only if the filter passes them. This node is the
gate: the blocks run in TurboWarp, where a student can put any text in.
"""

import asyncio
from http import HTTPStatus
import json
import math
import os
from pathlib import Path
import signal
import sys
import threading
import time

import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from rclpy.qos import (DurabilityPolicy, QoSProfile, ReliabilityPolicy,
                       qos_profile_sensor_data)
from rclpy.signals import SignalHandlerOptions
from rclpy.time import Time
from sensor_msgs.msg import JointState, Joy
from std_msgs.msg import Bool, ColorRGBA, Empty, String
import tf2_ros
import websockets

from arm_station.blocks import picture
from arm_station.blocks import runner as br
from arm_station.blocks import scene
from arm_station.blocks import words
from arm_station.blocks.launcher import EXTENSION

TOPIC = '/station/code/joy'
ENABLED_TOPIC = '/station/code/enabled'
# Not any port: TurboWarp loads extensions from http://localhost:8000/
# unsandboxed and without a prompt (docs/block-coding.md s9.6). It was 9300,
# for the WebSocket alone, until the starter project.
DEFAULT_PORT = 8000
# The blocks, served over plain HTTP at /<its name>.
EXTENSION_PATH = '/' + EXTENSION.name
# three.js, for the 3D picture (resources/blocks/vendor/README.md).
VENDOR_DIR = EXTENSION.parent / 'vendor'
VENDOR_FILES = ('three.min.js', 'ColladaLoader.js', 'STLLoader.js')
# What /mesh/ serves, by suffix: the arm's models and their pictures.
MESH_TYPES = {'.dae': 'model/vnd.collada+xml', '.stl': 'model/stl',
              '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg'}
# TurboWarp Desktop's Origin, measured 2026-10-28 (docs/block-coding.md s6.1).
TURBOWARP_ORIGIN = 'tw-editor://.'
TICK_HZ = 20.0
# After the gate opens, the feed is held at rest this long before a block may
# drive. The GUI's layout engine ignores an input already pushed when a feed
# switches on, until it is let go (control/gamepad.py, "A held input waits"),
# so a block sent the moment TurboWarp connected was a stick that never
# counted: the first e2e move went nowhere (docs/block-coding.md s9).
SETTLE_S = 0.3
# teleop's frame for HEAD's Move axes (arm_teleop/control_frame.py).
CONTROL_FRAME = 'control_frame'
# Matched to what the arm's nodes publish them with: latched state.
LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)
# How often the picture's chain is worked out again from TF's tree: a TOOL
# change swaps the frames under the flange.
CHAIN_EVERY_S = 2.0
# Each gripper's jaw frames, and where the jaws' lines end along each one's
# z. The flexible gripper's tips are at 0.140 in gripper_base and its pivots
# at about 0.033 (arm_description/config/end_effectors/flexible_gripper.yaml).
# The adaptive gripper's (D-063) are its fingers, which ride their cranks
# parallel to gripper_base, and whose tips are 0.053 past their frames
# (box_max z in adaptive_gripper.yaml: 0.05322 and 0.05359).
JAW_LENGTH_M = 0.107
ADAPTIVE_JAW_LENGTH_M = 0.053
JAWS = {'gripper_finger_left': JAW_LENGTH_M, 'gripper_finger_right': JAW_LENGTH_M,
        'gripper_left_finger': ADAPTIVE_JAW_LENGTH_M,
        'gripper_right_finger': ADAPTIVE_JAW_LENGTH_M}
# arm_power's word for "the controls fly the arm on the screen"
# (power/arm_sequence.py; not imported, to keep this node off the GUI's).
ON_SCREEN = 'ON_SCREEN'
CHANGING_TOOL = 'CHANGING_TOOL'
FAILED_TOOL = 'FAILED_TOOL'

SAID_READY = 'Ready.'
SAID_NO_CODE_MODE = 'Switch on BLOCK CODE on the station.'
SAID_REAL_ARM = ('Block code controls the arm on the screen only. '
                 'Switch the station to the simulation first.')
SAID_NO_TELEOP = "The arm's controls are not running on the station."
SAID_GATE_CLOSED = 'Block code was switched off on the station.'
SAID_REPLACED = 'Another program connected to the arm.'
SAID_DISCONNECTED = 'The program disconnected.'
SAID_NO_SOUND = "The station's sound is not running."
SAID_NO_VOICE = 'The station has no voice.'
SAID_SAID = 'Said it.'
SAID_RESET = 'The blocks are back where they started.'
SAID_NO_RESET = "The simulation didn't put the blocks back."

# Block code's tool for the arm on the screen (D-057): the blocks' words for
# power/tool.py's, asked of arm_power, which answers on TOOL_TOPIC and with
# its state. The real arm's is the TOOL dropdown's, never a program's.
TOOL_TOPIC = '/station/arm/tool'
# The real arm's tool, which "use the gripper" picks when it is a gripper.
FITTED_TOOL_TOPIC = '/station/arm/fitted_tool'
SCREEN_TOOL_TOPIC = '/station/arm/screen_tool_request'
MAGNET_STATE_TOPIC = '/magnet/state'
TOOL_WORDS = {'gripper': 'flexible_gripper', 'magnet': 'magnet', 'nothing': 'none'}
# Either is "the gripper" to a program (D-063): the one the screen arm has,
# else the real arm's, else TOOL_WORDS' flexible gripper.
GRIPPER_TOOLS = ('flexible_gripper', 'adaptive_gripper')
SAID_TOOL = {'flexible_gripper': 'The arm has the gripper now.',
             'adaptive_gripper': 'The arm has the gripper now.',
             'magnet': 'The arm has the magnet now.',
             'none': 'The arm has nothing on it now.'}
SAID_TOOL_WORDS = 'The arm can have the gripper, the magnet or nothing.'
SAID_NO_TOOLS = "This station can't change the arm's tool."
SAID_CHANGING_TOOL = 'The arm is changing its tool. Wait for it.'
SAID_TOOL_REFUSED = "The station didn't change the tool."
SAID_TOOL_FAILED = "The arm couldn't change its tool."
SAID_TOOL_SLOW = 'Changing the tool took too long.'
SAID_SCENE_AGAIN = ' The simulation started over with it.'
# s. arm_power takes a request at its next check, within a few seconds, and
# a stack restart takes tens of seconds; the twin starts again beside it,
# 4-20 s (D-038). ESTIMATED: generous, never measured end to end.
TOOL_START_S = 10.0
TOOL_TIMEOUT_S = 120.0
SCENE_AGAIN_S = 45.0

# The simulation scene (blocks/scene.py) and its reset; arm_gazebo's
# twin_scene owns both.
SCENE_STATE_TOPIC = '/station/sim_scene/state'
SCENE_LOOK_TOPIC = '/station/sim_scene/look'
SET_ENCLOSURE_TOPIC = '/arm_teleop/set_enclosure'
SCENE_RESET_TOPIC = '/station/sim_scene/reset'
SCENE_EDIT_SERVICE = '/station/sim_scene/edit'
RESET_TIMEOUT_S = 10.0
# s. A change to the scene answers in well under this: a model or two made.
EDIT_TIMEOUT_S = 5.0
SIM_ACTIONS = ('add', 'remove', 'move', 'colour', 'background', 'sky', 'ground',
               'light', 'flashlight', 'walls', 'grid', 'restart')
# The station's voice (sound/node.py): what to say, its state, and quiet.
SAY_TOPIC = '/station/sound/say'
SOUND_STATE_TOPIC = '/station/sound/state'
SOUND_STOP_TOPIC = '/station/sound/stop'
MAX_SAY_CHARS = 200
# s. How long the voice may take to start, and the most it may take to
# finish: sound/node.py's own SPEECH_LIMIT_S and its per-character time.
SAY_START_S = 2.0
SAY_LIMIT_S = 10.0
SAY_PER_CHAR_S = 0.15
# Volatile, depth 1: a request, not a state (station-contracts.md).
REQUEST = QoSProfile(depth=1, durability=DurabilityPolicy.VOLATILE,
                     reliability=ReliabilityPolicy.RELIABLE)

# Optional, as in twin_scene: an arm_interfaces built before SceneState
# leaves the scene blocks saying there is no simulation, nothing worse.
try:
    from arm_interfaces.msg import SceneState
    from arm_interfaces.srv import SimEdit
except ImportError:
    SceneState = SimEdit = None
# And SceneLook, newer still: without it the stage draws no scenery.
try:
    from arm_interfaces.msg import SceneLook
except ImportError:
    SceneLook = None


class ArmState:
    """What the ROS side has heard, read by the asyncio side under a lock."""

    def __init__(self, gripper_joint):
        self.lock = threading.Lock()
        self.gripper_joint = gripper_joint
        self.mode = None
        self.halted = False
        self.blocked = False
        self.gripper = None
        self.enabled = False
        self.power = None
        self.walls = None           # /arm_teleop/enclosure; None until heard
        self.homes = 0
        self.description = None     # the URDF text, and how often it changed
        self.descriptions = 0
        self.heading_lock = None
        self.speed = None
        self.scene = None           # scene.View, the last SceneState heard
        self.look = None            # the last SceneLook, as the text to send
        self.sound = None           # /station/sound/state
        self.typing = False         # words.TYPING_TOPIC: typed words may be said (D-068)
        self.end_effector = None    # /station/arm/tool: the tool flown (D-057)
        self.fitted = None          # /station/arm/fitted_tool: the real arm's
        self.magnet = None          # /magnet/state; None until heard
        self.changings = 0          # times arm_power has begun CHANGING_TOOL

    def on_power(self, msg):
        with self.lock:
            if msg.data == CHANGING_TOOL and self.power != CHANGING_TOOL:
                self.changings += 1
            self.power = str(msg.data)

    def on_tool(self, msg):
        with self.lock:
            if msg.data != self.end_effector:
                # Another tool: the old one's answers are not this one's.
                self.magnet = None
                self.gripper = None
            self.end_effector = str(msg.data)

    def on_fitted(self, msg):
        with self.lock:
            self.fitted = str(msg.data)

    def on_scene(self, msg):
        view = scene.from_msg(msg, time.monotonic())
        with self.lock:
            self.scene = view

    def on_look(self, msg):
        text = json.dumps(scene.look_message(msg))
        with self.lock:
            self.look = text

    def on_description(self, msg):
        with self.lock:
            if msg.data != self.description:
                self.description = msg.data
                self.descriptions += 1

    def on_mode(self, msg):
        with self.lock:
            if msg.data == br.HOME and self.mode != br.HOME:
                self.homes += 1
            self.mode = str(msg.data)

    def on_joints(self, msg):
        try:
            value = msg.position[list(msg.name).index(self.gripper_joint)]
        except (ValueError, IndexError):
            if 'joint1' in msg.name:
                # The whole arm, and no gripper in it: a tool change took it.
                with self.lock:
                    self.gripper = None
            return
        with self.lock:
            self.gripper = float(value)

    def setter(self, name, cast):
        def set_it(msg):
            with self.lock:
                setattr(self, name, cast(msg.data))
        return set_it


def rotation_rows(x, y, z, w):
    """A unit quaternion's rotation matrix, as three rows."""
    return ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
            (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
            (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))


def gate(state: ArmState, connected: bool, real_arm_possible: bool):
    """(ready, sentence) for the program, from what the station reports."""
    with state.lock:
        enabled, power, mode = state.enabled, state.power, state.mode
    if not enabled:
        return False, SAID_NO_CODE_MODE
    if real_arm_possible and power == CHANGING_TOOL:
        return False, SAID_CHANGING_TOOL
    if real_arm_possible and power != ON_SCREEN:
        return False, SAID_REAL_ARM
    if mode is None:
        return False, SAID_NO_TELEOP
    if not connected:
        return False, SAID_DISCONNECTED
    return True, SAID_READY


class BlockBridge:
    """The node, the server and the tick, on one asyncio loop."""

    def __init__(self, node: Node):
        self.node = node
        self.log = node.get_logger()
        self.port = node.declare_parameter('port', DEFAULT_PORT).value
        self.origins = list(node.declare_parameter(
            'origins', [TURBOWARP_ORIGIN]).value)
        self.real_arm_possible = node.declare_parameter(
            'real_arm_possible', True).value
        self.base_frame = node.declare_parameter('base_frame', 'base_link').value
        self.tip_frame = node.declare_parameter('tip_frame', 'tcp').value
        self.state = ArmState(node.declare_parameter(
            'gripper_joint', 'gripper_joint').value)
        # Every gripper's jaws (JAWS); only the frames the arm has are drawn.
        self.jaws = dict(zip(
            node.declare_parameter('jaw_frames', list(JAWS)).value,
            node.declare_parameter('jaw_lengths', list(JAWS.values())).value))
        self.box = picture.read_enclosure(node.declare_parameter(
            'enclosure_file', default_enclosure_file()).value)
        # m, base_link: the floor a program's z counts up from (runner.SQUARE_M),
        # and the picture's floor with its walls hidden. The enclosure's
        # interior_min z: 0.070 since 2026-11-30, where joint 1 begins.
        self.floor = self.box[0][2] if self.box is not None else 0.0
        self.kinds_file = node.declare_parameter('things_file', default_things_file()).value
        self.words = words.load(node.declare_parameter(
            'words_file', str(words.DEFAULT_FILE)).value)

        node.create_subscription(String, '/arm_teleop/mode',
                                 self.state.on_mode, LATCHED)
        node.create_subscription(Bool, '/arm_teleop/halted',
                                 self.state.setter('halted', bool), LATCHED)
        node.create_subscription(Bool, '/arm_teleop/blocked',
                                 self.state.setter('blocked', bool), LATCHED)
        node.create_subscription(Bool, ENABLED_TOPIC,
                                 self.state.setter('enabled', bool), LATCHED)
        node.create_subscription(String, '/station/arm/power',
                                 self.state.on_power, LATCHED)
        node.create_subscription(String, TOOL_TOPIC, self.state.on_tool, LATCHED)
        node.create_subscription(String, FITTED_TOOL_TOPIC, self.state.on_fitted, LATCHED)
        node.create_subscription(Bool, MAGNET_STATE_TOPIC,
                                 self.state.setter('magnet', bool), LATCHED)
        self.tool_pub = node.create_publisher(String, SCREEN_TOOL_TOPIC, REQUEST)
        node.create_subscription(Bool, '/arm_teleop/enclosure',
                                 self.state.setter('walls', bool), LATCHED)
        node.create_subscription(String, '/robot_description',
                                 self.state.on_description, LATCHED)
        node.create_subscription(JointState, '/joint_states',
                                 self.state.on_joints, qos_profile_sensor_data)
        self.tf = tf2_ros.Buffer()
        self.tf_listener = tf2_ros.TransformListener(self.tf, node)
        self.pub = node.create_publisher(Joy, TOPIC, qos_profile_sensor_data)
        node.create_subscription(String, '/arm_teleop/heading_lock',
                                 self.state.setter('heading_lock', str), LATCHED)
        node.create_subscription(String, '/arm_teleop/speed',
                                 self.state.setter('speed', str), LATCHED)
        node.create_subscription(String, SOUND_STATE_TOPIC,
                                 self.state.setter('sound', str), LATCHED)
        node.create_subscription(Bool, words.TYPING_TOPIC,
                                 self.state.setter('typing', bool), LATCHED)
        self.edit_client = None
        if SceneState is not None:
            node.create_subscription(SceneState, SCENE_STATE_TOPIC,
                                     self.state.on_scene, LATCHED)
            self.edit_client = node.create_client(SimEdit, SCENE_EDIT_SERVICE)
        if SceneLook is not None:
            node.create_subscription(SceneLook, SCENE_LOOK_TOPIC,
                                     self.state.on_look, LATCHED)
        self.reset_pub = node.create_publisher(Empty, SCENE_RESET_TOPIC, REQUEST)
        self.say_pub = node.create_publisher(String, SAY_TOPIC, REQUEST)
        self.quiet_pub = node.create_publisher(Empty, SOUND_STOP_TOPIC, REQUEST)
        # The invisible walls back on when the program that turned them off
        # goes: the next program, or person, expects them. A request topic
        # teleop already takes (station-contracts.md s4), as the /joy button
        # may not be pressed once the gate has closed.
        self.enclosure_pub = node.create_publisher(Bool, SET_ENCLOSURE_TOPIC, 10)
        self.walls_off_by_program = False

        self.runner = br.BlockRunner()
        self.client = None          # the one connected WebSocket
        self.pending = None         # (client, request id) of the running block
        self.last_status = None
        self.ready_since = None
        self.stopping = asyncio.Event()
        self.side = set()           # the running say and reset blocks (tasks)
        self.last_scene = None      # the scene text last sent
        self.last_scene_view = ()      # never a view: the catalogue is read at once
        self.look_sent = None       # (client, look text) last sent
        self.kinds = []
        self.chain = None           # (drawn frames, jaw frames found)
        self.chain_at = None
        self.last_picture = None    # the text last sent
        self.visuals = []           # picture.urdf_visuals() of the description
        self.visuals_from = 0       # which description they came from
        self.model_sent = None      # (client, description) last sent the model

    # --- the world, as the runner sees it ------------------------------------

    def world(self) -> br.World:
        tool = basis = None
        try:
            t = self.tf.lookup_transform(self.base_frame, self.tip_frame, Time())
            p = t.transform.translation
            tool = (p.x, p.y, p.z)
            q = self.tf.lookup_transform(self.base_frame, CONTROL_FRAME,
                                         Time()).transform.rotation
            basis = rotation_rows(q.x, q.y, q.z, q.w)
        except tf2_ros.TransformException:
            pass
        with self.state.lock:
            return br.World(now=time.monotonic(), tool=tool, move_basis=basis,
                            mode=self.state.mode, halted=self.state.halted,
                            blocked=self.state.blocked, gripper=self.state.gripper,
                            homes=self.state.homes,
                            heading_lock=self.state.heading_lock,
                            speed=self.state.speed, walls=self.state.walls,
                            end_effector=self.state.end_effector,
                            magnet=self.state.magnet, held=self._held(),
                            floor=self.floor)

    def _held(self):
        """What the simulation says is held, while it is sending. Under the lock."""
        view = scene.current(self.state.scene, time.monotonic())
        return view.held if view is not None and view.held else None

    # --- the picture, for the stage --------------------------------------------

    def _frames(self, now):
        if self.chain_at is not None and now - self.chain_at < CHAIN_EVERY_S:
            return self.chain
        self.chain_at = now
        parents = picture.parents_from_yaml(self.tf.all_frames_as_yaml())
        chain = picture.chain_to(parents, self.base_frame, self.tip_frame)
        if chain is None:
            self.chain = None
        else:
            jaws = [j for j in self.jaws if j in parents]
            self.chain = (picture.drawn_chain(chain, parents, jaws), jaws)
        return self.chain

    def _where(self, frame):
        t = self.tf.lookup_transform(self.base_frame, frame, Time()).transform
        p, q = t.translation, t.rotation
        return [p.x, p.y, p.z], rotation_rows(q.x, q.y, q.z, q.w)

    def picture(self):
        """The picture message, or None until TF has the arm."""
        frames = self._frames(time.monotonic())
        if frames is None:
            return None
        chain, jaws = frames
        try:
            points = [self._where(frame)[0] for frame in chain]
            lines = []
            for jaw in jaws:
                pivot, rows = self._where(jaw)
                lines.append(picture.jaw_line(pivot, [r[2] for r in rows],
                                              self.jaws[jaw]))
            tool = self._where(self.tip_frame)[0]
        except tf2_ros.TransformException:
            return None
        with self.state.lock:
            walls = self.state.walls
        links = {}
        for link in {v['link'] for v in self.visuals}:
            try:
                t = self.tf.lookup_transform(self.base_frame, link, Time()).transform
            except tf2_ros.TransformException:
                continue
            p, q = t.translation, t.rotation
            links[link] = picture.link_pose((p.x, p.y, p.z), (q.x, q.y, q.z, q.w))
        try:
            axis = [row[2] for row in self._where(self.tip_frame)[1]]
        except tf2_ros.TransformException:
            axis = None
        return picture.message(points, lines, tool, self.box if walls else None,
                               links, axis, self.floor)

    def _model(self):
        """The visuals, parsed again whenever the description changed."""
        with self.state.lock:
            text, version = self.state.description, self.state.descriptions
        if version != self.visuals_from and text is not None:
            self.visuals = picture.urdf_visuals(text)
            self.visuals_from = version
        return self.visuals_from

    async def _send_picture(self, force=False) -> None:
        if self.client is None:
            return
        version = self._model()
        if version and self.model_sent != (self.client, version):
            self.model_sent = (self.client, version)
            try:
                await self.client.send(json.dumps({'model': {'visuals': self.visuals}}))
            except websockets.ConnectionClosed:
                return
        found = self.picture()
        if found is None:
            return
        text = json.dumps(found)
        if text == self.last_picture and not force:
            return
        self.last_picture = text
        try:
            await self.client.send(text)
        except websockets.ConnectionClosed:
            pass

    # --- the feed ------------------------------------------------------------

    def publish(self, feed: br.Feed, running: bool) -> None:
        msg = Joy()
        msg.header.stamp = self.node.get_clock().now().to_msg()
        msg.header.frame_id = 'block_code'
        msg.axes = [float(feed.levels.get(a, 0.0)) if running else 0.0
                    for a in br.AXES]
        msg.buttons = [int(running)] + [int(running and b in feed.buttons)
                                        for b in br.BUTTONS[1:]]
        self.pub.publish(msg)

    async def tick(self) -> None:
        period = 1.0 / TICK_HZ
        while not self.stopping.is_set():
            ready, said = gate(self.state, self.client is not None,
                               self.real_arm_possible)
            await self._status(ready, said)
            feed = br.Feed()
            now = time.monotonic()
            if not ready:
                self.ready_since = None
                # BLOCK CODE switched off, or the real arm switched in.
                self.walls_back()
                if self.runner.busy:
                    await self._answer(self.runner.cancel(
                        SAID_GATE_CLOSED if self.client is not None else said))
            elif self.ready_since is None or now - self.ready_since < SETTLE_S:
                if self.ready_since is None:
                    self.ready_since = now
            else:
                feed, result = self.runner.step(self.world())
                if result is not None:
                    await self._answer(result)
            self.publish(feed, ready)
            await self._send_picture()
            await self._send_scene()
            await asyncio.sleep(period)
        # Let go, once, before going.
        self.publish(br.Feed(), False)

    # --- the program ---------------------------------------------------------

    async def _send(self, client, message: dict) -> None:
        if client is None:
            return
        try:
            await client.send(json.dumps(message))
        except websockets.ConnectionClosed:
            pass

    async def _answer(self, result) -> None:
        if result is None or self.pending is None:
            return
        client, request_id = self.pending
        self.pending = None
        self.log.info(f'block {request_id}: {result.said}')
        reply = {'id': request_id, 'ok': result.ok, 'said': result.said}
        if result.moved_cm is not None:
            reply['moved_cm'] = round(result.moved_cm, 2)
        await self._send(client, reply)

    async def _status(self, ready, said, force=False) -> None:
        # With the tool flown and the magnet's state, for the "tool on the
        # arm" and "magnet on?" blocks (D-057).
        # And whether typed words may be said, and the phrases (D-068).
        with self.state.lock:
            tool, magnet = self.state.end_effector, self.state.magnet
            typing = self.state.typing
        status = (ready, said, tool, magnet, typing)
        if status == self.last_status and not force:
            return
        if self.last_status is None or self.last_status[:2] != (ready, said) or force:
            self.log.info(f'program {"may" if ready else "may not"} drive: {said}')
        self.last_status = status
        await self._send(self.client, {'status': {
            'ready': ready, 'said': said, 'tool': tool, 'magnet': magnet,
            'typing': typing, 'phrases': list(self.words.phrases)}})

    async def handle(self, client, path=None) -> None:
        old = self.client
        if old is not None:
            await self._answer(self.runner.cancel(SAID_REPLACED))
            await old.close(1000, 'replaced')
        self.client = client
        self.log.info(f'program connected from {client.remote_address}, '
                      f'origin {client.request_headers.get("Origin")}')
        ready, said = gate(self.state, True, self.real_arm_possible)
        await self._status(ready, said, force=True)
        await self._send_picture(force=True)
        await self._send_scene(force=True)
        try:
            async for text in client:
                await self._on_message(client, text)
        except websockets.ConnectionClosed:
            pass
        finally:
            if self.client is client:
                self.client = None
                if self.pending is not None and self.pending[0] is client:
                    self.runner.cancel()
                    self.pending = None
                self.log.info('program disconnected')
                self.walls_back()

    def walls_back(self) -> None:
        """The invisible walls on again, if a program turned them off."""
        if not self.walls_off_by_program:
            return
        self.walls_off_by_program = False
        self.enclosure_pub.publish(Bool(data=True))
        self.log.info('the program that turned the invisible walls off has gone: '
                      'they are on again')

    async def _on_message(self, client, text) -> None:
        try:
            request = json.loads(text)
        except (TypeError, ValueError):
            await self._send(client, {'ok': False, 'said': 'That is not a block the arm knows.'})
            return
        if not isinstance(request, dict):
            request = {}
        if request.get('do') == 'stop':
            # The stop sign: let go now. The block it stopped is answered,
            # though Scratch has already given up on it.
            await self._answer(self.runner.cancel())
            for task in list(self.side):
                task.cancel()
            return
        request_id = request.get('id')
        if request.get('do') in ('say', 'reset', 'sim', 'tool'):
            # Not the arm's: these run beside a move, and the bridge answers
            # them itself once they are done.
            ready, said = gate(self.state, True, self.real_arm_possible)
            if not ready:
                await self._send(client, {'id': request_id, 'ok': False, 'said': said})
                return
            job = {'say': lambda: self._say(request.get('text')),
                   'reset': self._reset,
                   'sim': lambda: self._sim(request),
                   'tool': lambda: self._use_tool(request.get('to'))}[request.get('do')]()
            task = asyncio.ensure_future(self._side(client, request_id, job))
            self.side.add(task)
            task.add_done_callback(self.side.discard)
            return
        if self.runner.busy:
            await self._send(client, {'id': request_id, 'ok': False,
                                      'said': br.SAID_BUSY_MODE})
            return
        ready, said = gate(self.state, True, self.real_arm_possible)
        if not ready:
            await self._send(client, {'id': request_id, 'ok': False, 'said': said})
            return
        try:
            kind, args = br.parse(request, self.floor)
            if kind == 'above':
                with self.state.lock:
                    view = self.state.scene
                kind, args = 'to', scene.above(scene.usable(view, time.monotonic()), args)
        except (br.CommandError, scene.SceneError) as error:
            await self._send(client, {'id': request_id, 'ok': False, 'said': str(error)})
            return
        if kind == 'walls':
            self.walls_off_by_program = not args
        self.pending = (client, request_id)
        self.log.info(f'block {request_id}: {kind} {args}')
        await self._answer(self.runner.start(kind, args, self.world()))

    # --- the blocks the bridge answers itself -----------------------------------

    async def _side(self, client, request_id, job) -> None:
        extra = {}
        try:
            answer = await job
            ok, said = answer[0], answer[1]
            if len(answer) > 2:
                extra = answer[2]
        except asyncio.CancelledError:
            ok, said = False, br.SAID_CANCELLED
        self.log.info(f'block {request_id}: {said}')
        await self._send(client, {'id': request_id, 'ok': ok, 'said': said, **extra})

    async def _sim(self, request):
        """A change to the simulation's scene: twin_scene's SimEdit."""
        action = request.get('action')
        if action not in SIM_ACTIONS:
            return False, 'The simulation cannot do that.'
        if self.edit_client is None:
            # An arm_interfaces built before SimEdit.
            return False, scene.SAID_NO_TWIN
        with self.state.lock:
            view = self.state.scene
        now = time.monotonic()
        try:
            found = scene.running(view, now)
            edit = SimEdit.Request(action=action)
            if action in ('add', 'move'):
                # In grid squares (runner.SQUARE_M); a height only for add,
                # and 0, on the floor, when the block has none.
                axes = ('x', 'y', 'z') if action == 'add' else ('x', 'y')
                for axis in axes:
                    n = request.get(axis, 0 if axis == 'z' else None)
                    if isinstance(n, bool) or not isinstance(n, (int, float)) \
                            or not math.isfinite(n):
                        return False, f'Where? Put a number of squares in "{axis}".'
                    if axis == 'z' and not hasattr(edit, 'z'):
                        if n:
                            return False, ('This station cannot put things at a '
                                           'height yet: it needs rebuilding.')
                        continue
                    setattr(edit, axis, n * br.SQUARE_M)
            if action == 'add':
                edit.name = str(request.get('kind', ''))
            elif action in ('remove', 'move', 'colour'):
                edit.name = scene.find(found, str(request.get('thing', ''))).name
            elif action in ('background', 'light'):
                edit.name = str(request.get('to', ''))
            if action == 'add' and str(request.get('colour', '')).strip().lower() \
                    == scene.NORMAL:
                pass        # its own colours: alpha 0
            elif action in ('add', 'colour', 'sky', 'ground') or (
                    action == 'light' and edit.name == 'colour'):
                rgba, word = scene.colour(request.get('colour', ''))
                edit.color = ColorRGBA(r=rgba[0], g=rgba[1], b=rgba[2], a=rgba[3])
                edit.colour_name = word
            edit.on = bool(request.get('on', False))
        except scene.SceneError as error:
            return False, str(error)
        if self.edit_client is None or not self.edit_client.service_is_ready():
            return False, scene.SAID_NO_TWIN
        future = self.edit_client.call_async(edit)
        started = time.monotonic()
        while not future.done():
            if time.monotonic() - started > EDIT_TIMEOUT_S:
                future.cancel()
                return False, "The simulation didn't answer."
            await asyncio.sleep(0.02)
        answer = future.result()
        if action == 'restart' and answer.ok:
            # Done once the twin has built it again.
            before = found.generation
            while time.monotonic() - started < RESET_TIMEOUT_S:
                await asyncio.sleep(0.1)
                with self.state.lock:
                    view = self.state.scene
                if view is not None and view.generation > before:
                    return True, 'The scene is back as it began.'
            return False, SAID_NO_RESET
        return answer.ok, answer.said, ({'name': answer.name} if answer.name else {})

    async def _use_tool(self, word):
        """Block code's tool for the arm on the screen (D-057): asked of
        arm_power, which restarts the screen arm's stack with it. Done once
        arm_power has changed it and is back on the screen arm - and, if the
        simulation was showing, once the twin, restarted with the new tool,
        is sending again."""
        wanted = TOOL_WORDS.get(str(word))
        if wanted is None:
            return False, SAID_TOOL_WORDS
        if not self.real_arm_possible:
            # No arm_power here: nothing can restart the stack with a tool.
            return False, SAID_NO_TOOLS
        with self.state.lock:
            if wanted in GRIPPER_TOOLS:
                for gripper in (self.state.end_effector, self.state.fitted):
                    if gripper in GRIPPER_TOOLS:
                        wanted = gripper
                        break
            if self.state.end_effector == wanted:
                return True, SAID_TOOL[wanted]
            before = self.state.changings
            showing = scene.current(self.state.scene, time.monotonic()) is not None
        self.tool_pub.publish(String(data=wanted))
        self.log.info(f'asked arm_power for the {wanted} on the screen arm')
        started = time.monotonic()
        while True:
            await asyncio.sleep(0.1)
            now = time.monotonic()
            with self.state.lock:
                power, tool = self.state.power, self.state.end_effector
                begun = self.state.changings > before
            if begun and power == FAILED_TOOL:
                return False, SAID_TOOL_FAILED
            if begun and power == ON_SCREEN and tool == wanted:
                break
            if not begun and now - started > TOOL_START_S:
                return False, SAID_TOOL_REFUSED
            if now - started > TOOL_TIMEOUT_S:
                return False, SAID_TOOL_SLOW
        if not showing:
            return True, SAID_TOOL[wanted]
        back = time.monotonic()
        while time.monotonic() - back < SCENE_AGAIN_S:
            with self.state.lock:
                view = self.state.scene
            if view is not None and view.heard_at > back \
                    and scene.current(view, time.monotonic()) is not None:
                break
            await asyncio.sleep(0.2)
        return True, SAID_TOOL[wanted] + SAID_SCENE_AGAIN

    async def _say(self, text):
        """The station's voice reads it out; done when it has finished."""
        text = ' '.join(str(text if text is not None else '').split())[:MAX_SAY_CHARS]
        if not text:
            return True, SAID_SAID
        with self.state.lock:
            sound, typing = self.state.sound, self.state.typing
        # Only the phrases, or typed words the filter passes (D-068). The
        # words go in the node's log, never back to the program. In a
        # thread: 40 starred words took 159 ms to check (2026-11-11), and
        # the tick runs on this loop at 20 Hz.
        may, why = await asyncio.to_thread(self.words.verdict, text, typing)
        if not may:
            self.log.info(f'say refused ({"typed, filtered" if typing else "not a phrase"}): '
                          f'{text!r}')
            return False, why
        if sound is None:
            return False, SAID_NO_SOUND
        if sound == 'NO_VOICE':
            return False, SAID_NO_VOICE
        self.say_pub.publish(String(data=text))
        started = time.monotonic()
        limit = SAY_LIMIT_S + SAY_PER_CHAR_S * len(text) + SAY_START_S
        speaking = False
        try:
            while True:
                await asyncio.sleep(0.05)
                with self.state.lock:
                    sound = self.state.sound
                waited = time.monotonic() - started
                if sound == 'SPEAKING':
                    speaking = True
                elif speaking or waited > SAY_START_S:
                    # Finished; or never heard to start, and it cannot be
                    # told apart from words too short to see.
                    return True, SAID_SAID
                if waited > limit:
                    return True, SAID_SAID
        except asyncio.CancelledError:
            self.quiet_pub.publish(Empty())
            raise

    async def _reset(self):
        """The scene's blocks back where they started; done once rebuilt."""
        with self.state.lock:
            view = self.state.scene
        try:
            before = scene.usable(view, time.monotonic()).generation
        except scene.SceneError as error:
            return False, str(error)
        self.reset_pub.publish(Empty())
        started = time.monotonic()
        while time.monotonic() - started < RESET_TIMEOUT_S:
            await asyncio.sleep(0.1)
            with self.state.lock:
                view = self.state.scene
            if view is not None and view.generation > before:
                return True, SAID_RESET
        return False, SAID_NO_RESET

    async def _send_scene(self, force=False) -> None:
        if self.client is None:
            return
        with self.state.lock:
            view = self.state.scene
        # Read each time: an edit to things.yaml shows in the list at once,
        # and it is a small file, read only when the scene changed or a
        # second went by (twin_scene's state).
        if self.last_scene_view is not view:
            self.last_scene_view = view
            self.kinds = scene.read_kinds(self.kinds_file)
        text = json.dumps(scene.message(view, time.monotonic(), self.kinds))
        with self.state.lock:
            look = self.state.look
        if look is not None and self.look_sent != (self.client, look):
            # Before the scene that may name its things: the stage hangs
            # each thing's parts on it as it makes it.
            self.look_sent = (self.client, look)
            try:
                await self.client.send(look)
            except websockets.ConnectionClosed:
                return
        if text == self.last_scene and not force:
            return
        self.last_scene = text
        try:
            await self.client.send(text)
        except websockets.ConnectionClosed:
            pass

    async def serve(self) -> None:
        # 'localhost', not the IPv4 loopback alone: TurboWarp's address for
        # the blocks is http://localhost:8000/, which may resolve to ::1 first.
        async with websockets.serve(self.handle, 'localhost', self.port,
                                    origins=self.origins,
                                    process_request=serve_file,
                                    ping_interval=1.0, ping_timeout=2.0,
                                    close_timeout=1.0) as server:
            self.log.info(f'listening on localhost:{self.port} for TurboWarp, '
                          f'serving {EXTENSION_PATH}, /vendor/ and /mesh/, '
                          f'publishing {TOPIC}')
            await self.tick()
            # Close every connection before the server goes. websockets 10.4
            # waits for the listening server to finish before it closes the
            # connections itself, and Python 3.12's wait_closed() waits for
            # the connections: with TurboWarp connected, the bridge never
            # exited (measured 2026-10-28, docs/block-coding.md s9.5).
            for connection in list(server.websockets):
                await connection.close(1001, 'the station is closing')


def share_dir(package):
    """A package's share folder, or None where there is no such package."""
    from ament_index_python.packages import (PackageNotFoundError,
                                             get_package_share_directory)
    try:
        return get_package_share_directory(package)
    except (PackageNotFoundError, ValueError):
        return None


def mesh_file(path, share=share_dir):
    """The file /mesh/<package>/<path> names, or None if it may not be served.

    Only a model or a picture (MESH_TYPES), and only inside the package's
    share folder as the path is written: no '..'. Links in it are followed,
    since colcon makes them: a package built with --symlink-install, as
    arm_description is here, installs every model as a link into src/, and a
    first version that refused links outside the share folder served none
    (2026-10-28).
    """
    parts = path[len('/mesh/'):].split('/', 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return None
    if '..' in parts[1].split('/') or parts[1].startswith('/'):
        return None
    if Path(parts[1]).suffix.lower() not in MESH_TYPES:
        return None
    root = share(parts[0])
    if root is None:
        return None
    root = os.path.normpath(root)
    found = os.path.normpath(os.path.join(root, parts[1]))
    if not found.startswith(root + os.sep) or not os.path.isfile(found):
        return None
    return Path(found)


def serve_file(path, request_headers, share=share_dir):
    """A plain GET of the blocks, three.js or a model gets the installed file;
    anything else is left to the WebSocket handshake (which refuses it unless
    it is TurboWarp).

    Read at each request, so a rebuilt station serves its new blocks.
    """
    path = path.split('?', 1)[0]
    if path == EXTENSION_PATH:
        found, kind = EXTENSION, 'application/javascript; charset=utf-8'
    elif path.startswith('/vendor/') and path[len('/vendor/'):] in VENDOR_FILES:
        found = VENDOR_DIR / path[len('/vendor/'):]
        kind = 'application/javascript; charset=utf-8'
    elif path.startswith('/mesh/'):
        found = mesh_file(path, share)
        if found is None:
            return HTTPStatus.NOT_FOUND, [], b''
        kind = MESH_TYPES[found.suffix.lower()]
    else:
        return None
    try:
        body = found.read_bytes()
    except OSError:
        return HTTPStatus.NOT_FOUND, [], b''
    # Any origin may read them: published files, and reading one moves
    # nothing. Never cached, so TurboWarp always gets this build's.
    return HTTPStatus.OK, [('Content-Type', kind),
                           ('Access-Control-Allow-Origin', '*'),
                           ('Cache-Control', 'no-store')], body


def default_things_file() -> str:
    """arm_gazebo's config/things.yaml, or '' where it is not installed."""
    try:
        from ament_index_python.packages import (PackageNotFoundError,
                                                 get_package_share_directory)
    except ImportError:
        return ''
    try:
        return get_package_share_directory('arm_gazebo') + '/config/things.yaml'
    except PackageNotFoundError:
        return ''


def default_enclosure_file() -> str:
    """arm_description's enclosure.yaml, or '' where it is not installed."""
    try:
        from ament_index_python.packages import (PackageNotFoundError,
                                                 get_package_share_directory)
    except ImportError:
        return ''
    try:
        return get_package_share_directory('arm_description') + '/config/enclosure.yaml'
    except PackageNotFoundError:
        return ''


def main(args=None):
    # A signal only asks the loop to stop: rclpy's own handlers would shut
    # the context down first, and the last publish() would raise (CLAUDE.md,
    # panel_driver's 2026-10-23 traceback).
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)
    node = Node('block_bridge')
    executor = SingleThreadedExecutor()
    executor.add_node(node)
    spinner = threading.Thread(target=executor.spin, daemon=True)
    bridge = BlockBridge(node)
    spinner.start()

    loop = asyncio.new_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, bridge.stopping.set)
    try:
        loop.run_until_complete(bridge.serve())
    except OSError as error:
        node.get_logger().error(f'cannot listen on localhost:{bridge.port}: {error}')
        return 1
    finally:
        loop.close()
        # Join the spin thread before anything goes: a thread still inside
        # the executor's wait as Python exits ends the process in
        # "terminate called without an active exception" (2026-10-28).
        executor.shutdown()
        spinner.join(timeout=2.0)
        node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
