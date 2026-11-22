"""
The open mission's scene, played by its rules, for Station Lite: twin_scene.py's job. D-069.

On the station, arm_gazebo's `twin_scene.py` hears the open mission's scene
on `/station/sim_scene`, builds it in the twin's Gazebo, and each tick moves
its blocks by the rules in `sim_scenes.py`: picked up by the gripper,
carried, let go, stacked, put back after falling to the floor, and the
goal's done light on once the tower stands. Lite has no Gazebo, so this node
does the same with the same calls, and keeps the world for Lite's drawn
views (sim_cameras.py) instead of sending it to Gazebo:

    sim_scenes.load_scene      the scene, from arm_gazebo's config/sim_scenes
    sim_scenes.SceneWorld      built as the scene goes up; `step` each tick,
                               at twin_scene's TICK_HZ, with the grasp
                               point and the jaws' gap
    sim_scenes.Kinematics      the grasp point, from /joint_states and the
                               TWIN's description, as twin_scene's is
    sim_scenes.JAWS            the jaws' gap from the gripper's joint
    world.hold_position        where the drawn jaws stop on a held block

**How the scene stands goes out as twin_scene's does**: SceneState on its
STATE_TOPIC, built by twin_scene's own `_send_state`, called with this node
as its `self` (it reads `_state_pub`, `_generation`, `_flashlight` and
`_state_sent`, which are set here as twin_scene sets them). So arm_gazebo's
`sim_objects.py` can say the things on `/objects`, where assisted mode
plans to them, and `sim_view_objects.py` outline them in each view, both
run unchanged in Lite's stack. lite/tests/test_scene.py holds the message
against what twin_scene's method gives for the same world.

The topic, the rate and the QoS are twin_scene's, imported from it: its
Gazebo is imported only inside its node, so the module loads in Lite.

Not here, as not in Lite yet: block code's edits and reset (EDIT_SERVICE,
RESET_TOPIC), the look topic, the magnet, the flashlight.
"""

import time

from arm_interfaces.msg import SceneState
from rclpy.node import Node
from sensor_msgs.msg import JointState
import sim_scenes
from std_msgs.msg import String
import twin_scene
from twin_scene import LATCHED, SCENE_TOPIC, STATE_TOPIC, TICK_HZ


class ScenePlayer(Node):
    """Plays the open mission's scene; `snapshot()` is what the views draw."""

    def __init__(self, twin_urdf: str, end_effector: str, scene_dir, clock=time.monotonic):
        super().__init__('twin_scene')
        self._dir = scene_dir
        self._now = clock
        self.kinematics = sim_scenes.Kinematics(twin_urdf)
        self.jaws = sim_scenes.JAWS.get(end_effector)
        if not self.kinematics.has_link('tcp'):
            self.jaws = None
        self.wanted = ''
        self.built = ''
        self.world = None
        self.positions = {}
        self.hold = None
        # Read by twin_scene's _send_state, as its own node's are.
        self._state_pub = self.create_publisher(SceneState, STATE_TOPIC, LATCHED)
        self._generation = 0
        self._flashlight = False
        self._state_sent = None
        self.create_subscription(String, SCENE_TOPIC, self._on_scene, LATCHED)
        self.create_subscription(JointState, '/joint_states', self._on_states, 10)
        self.create_timer(1.0 / TICK_HZ, self.tick)

    def _on_scene(self, msg):
        self.wanted = msg.data

    def _on_states(self, msg):
        self.positions.update(zip(msg.name, msg.position))

    def _build(self, now):
        name = self.wanted
        self.built, self.world, self.hold = name, None, None
        self._generation += 1      # twin_scene counts every build, the default one too
        if not name:
            self.get_logger().info('twin_scene: the default scene')
            return
        try:
            scene = sim_scenes.load_scene(self._dir, name)
        except sim_scenes.SceneError as error:
            self.get_logger().error(f'twin_scene: {error}; showing the default scene')
            return
        self.world = sim_scenes.SceneWorld(scene, now)
        self.get_logger().info(
            f'twin_scene: {scene.label} ({scene.name}): {len(scene.platforms)} platforms, '
            f'{len(scene.blocks)} blocks')

    def tcp_and_gap(self):
        if not self.positions:
            return None, None
        tcp = (self.kinematics.link_pose('tcp', self.positions)
               if self.kinematics.has_link('tcp') else None)
        gap = None
        if self.jaws is not None and self.jaws.joint in self.positions:
            gap = self.jaws.gap(self.positions[self.jaws.joint])
        return tcp, gap

    def tick(self):
        now = self._now()
        if self.wanted != self.built:
            self._build(now)
        world = self.world
        if world is None:
            twin_scene.TwinScene._send_state(self, None, now)
            return
        tcp, gap = self.tcp_and_gap()
        held_before = world.held
        world.step(now, tcp, gap, None)
        if world.held is not held_before:
            if world.held is not None:
                self.get_logger().info(f'twin_scene: picked up {world.held.thing.name}')
            else:
                self.get_logger().info(f'twin_scene: let go of {held_before.thing.name}')
        self.hold = world.hold_position(self.jaws)
        twin_scene.TwinScene._send_state(self, world, now)

    def snapshot(self):
        """(world or None, joint positions): what to draw now, the jaws stopped on a held block."""
        positions = dict(self.positions)
        if self.hold is not None and self.jaws is not None:
            positions[self.jaws.joint] = self.hold
        return self.world, positions
