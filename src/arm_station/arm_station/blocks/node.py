"""block_bridge: Scratch blocks in TurboWarp to the station's controls (D-050).

    ros2 run arm_station block_bridge

TurboWarp Desktop, with the station's extension (`resources/blocks/
arm_blocks.js`), opens a WebSocket to this node on 127.0.0.1 and sends one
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

Listens on 127.0.0.1 only, and accepts only TurboWarp's Origin
(`tw-editor://.`, measured s6.1), so a web page in a browser on this machine
cannot drive the arm.

The protocol, one JSON object per WebSocket text message:

    -> {"id": 7, "do": "move", "direction": "forward", "cm": 5}
    -> {"id": 8, "do": "gripper", "to": "open"}
    -> {"id": 9, "do": "home"}
    -> {"do": "stop"}
    <- {"id": 7, "ok": true, "said": "Moved 5.0 cm.", "moved_cm": 5.0}
    <- {"status": {"ready": false, "said": "Switch on BLOCK CODE on the station."}}

A status is sent on connecting and whenever the gate opens or closes.
"""

import asyncio
import json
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
from std_msgs.msg import Bool, String
import tf2_ros
import websockets

from arm_station.blocks import runner as br

TOPIC = '/station/code/joy'
ENABLED_TOPIC = '/station/code/enabled'
DEFAULT_PORT = 9300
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
# arm_power's word for "the controls fly the arm on the screen"
# (power/arm_sequence.py; not imported, to keep this node off the GUI's).
ON_SCREEN = 'ON_SCREEN'

SAID_READY = 'Ready.'
SAID_NO_CODE_MODE = 'Switch on BLOCK CODE on the station.'
SAID_REAL_ARM = ('Block code flies the arm on the screen only. '
                 'Switch the station to the simulation first.')
SAID_NO_TELEOP = "The arm's controls are not running on the station."
SAID_GATE_CLOSED = 'Block code was switched off on the station.'
SAID_REPLACED = 'Another program connected to the arm.'
SAID_DISCONNECTED = 'The program disconnected.'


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

    def on_joints(self, msg):
        try:
            value = msg.position[list(msg.name).index(self.gripper_joint)]
        except (ValueError, IndexError):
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

        node.create_subscription(String, '/arm_teleop/mode',
                                 self.state.setter('mode', str), LATCHED)
        node.create_subscription(Bool, '/arm_teleop/halted',
                                 self.state.setter('halted', bool), LATCHED)
        node.create_subscription(Bool, '/arm_teleop/blocked',
                                 self.state.setter('blocked', bool), LATCHED)
        node.create_subscription(Bool, ENABLED_TOPIC,
                                 self.state.setter('enabled', bool), LATCHED)
        node.create_subscription(String, '/station/arm/power',
                                 self.state.setter('power', str), LATCHED)
        node.create_subscription(JointState, '/joint_states',
                                 self.state.on_joints, qos_profile_sensor_data)
        self.tf = tf2_ros.Buffer()
        self.tf_listener = tf2_ros.TransformListener(self.tf, node)
        self.pub = node.create_publisher(Joy, TOPIC, qos_profile_sensor_data)

        self.runner = br.BlockRunner()
        self.client = None          # the one connected WebSocket
        self.pending = None         # (client, request id) of the running block
        self.last_status = None
        self.ready_since = None
        self.stopping = asyncio.Event()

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
                            blocked=self.state.blocked, gripper=self.state.gripper)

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
        if (ready, said) == self.last_status and not force:
            return
        self.last_status = (ready, said)
        self.log.info(f'program {"may" if ready else "may not"} drive: {said}')
        await self._send(self.client, {'status': {'ready': ready, 'said': said}})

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
            return
        request_id = request.get('id')
        if self.runner.busy:
            await self._send(client, {'id': request_id, 'ok': False,
                                      'said': br.SAID_BUSY_MODE})
            return
        ready, said = gate(self.state, True, self.real_arm_possible)
        if not ready:
            await self._send(client, {'id': request_id, 'ok': False, 'said': said})
            return
        try:
            kind, args = br.parse(request)
        except br.CommandError as error:
            await self._send(client, {'id': request_id, 'ok': False, 'said': str(error)})
            return
        self.pending = (client, request_id)
        self.log.info(f'block {request_id}: {kind} {args}')
        await self._answer(self.runner.start(kind, args, self.world()))

    async def serve(self) -> None:
        async with websockets.serve(self.handle, '127.0.0.1', self.port,
                                    origins=self.origins,
                                    ping_interval=1.0, ping_timeout=2.0):
            self.log.info(f'listening on 127.0.0.1:{self.port} for TurboWarp, '
                          f'publishing {TOPIC}')
            await self.tick()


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
        node.get_logger().error(f'cannot listen on 127.0.0.1:{bridge.port}: {error}')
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
