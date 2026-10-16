#!/usr/bin/env python3
"""Build the open mission's scene in the twin, and play it. D-038.

The station names the scene on `/station/sim_scene` (latched; '' for none),
from the moment a mission that has one opens until it closes. This node adds
the scene's platforms and blocks to the twin's Gazebo, takes them away again
when the name changes, and each tick moves the blocks by the rules in
`sim_scenes.py`: picked up by the gripper, carried, let go, stacked.

Started by `twin.launch.xml` with every twin, so a scene is there whichever
way the twin came up - a SIMULATION flip with a mission already open, or a
mission opened while the views are showing. A twin started again gets the
scene again, from the latched name, with the blocks back where they began.

**Where the gripper is comes from `/joint_states` and the twin's own URDF**,
the same two things the twin's arm is drawn from (`sim_scenes.Kinematics`),
so a block sits in the jaws the cameras show. The jaws' width comes from the
gripper's joint through `sim_scenes.JAWS`. A tool with no jaws - the lidar,
the magnet, a bare flange - picks nothing up; its scene is still shown.

Talks to Gazebo over its own transport, as twin_follower does: the
`/world/arm_world/create`, `remove` and `set_pose_vector` services, and
HOLD_TOPIC for the jaws. Puts nothing on the ROS graph.
"""

import dataclasses
import math
import sys
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import JointState
import sim_scenes
from std_msgs.msg import String

from twin_description import HOLD_TOPIC

SCENE_TOPIC = '/station/sim_scene'
WORLD = '/world/arm_world'

# Fast enough that a carried block keeps up with the jaws on the twin's
# 10 Hz cameras with time to spare; each tick is a little numpy and, while
# something moves, one Gazebo request (0.2 ms, measured 2026-10-15).
TICK_HZ = 30.0
# A world that is not up yet - the twin's Gazebo takes a few seconds - is
# tried again this often.
RETRY_S = 1.0
# ms. A request to a Gazebo that is up answers in well under this; the
# first model it creates took 100 ms (measured 2026-10-15).
REQUEST_TIMEOUT_MS = 1000
# The jaws' hold is sent on every change, and again this often: Gazebo
# topics keep nothing for a follower that starts late.
HOLD_RESEND_S = 1.0

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)


class TwinScene(Node):

    def __init__(self):
        super().__init__('twin_scene')
        description = self.declare_parameter('robot_description', '').value
        if not description:
            raise RuntimeError('twin_scene needs the twin robot_description')
        end_effector = self.declare_parameter('end_effector', 'none').value
        directory = self.declare_parameter('scene_dir', '').value
        self._dir = directory or sim_scenes.scene_dir()
        self._kinematics = sim_scenes.Kinematics(description)
        self._jaws = sim_scenes.JAWS.get(end_effector)
        if not self._kinematics.has_link('tcp'):
            self._jaws = None

        # Imported here, as in twin_follower: the one import that only works
        # where Gazebo is installed.
        from gz.msgs10.boolean_pb2 import Boolean
        from gz.msgs10.double_pb2 import Double
        from gz.msgs10.entity_factory_pb2 import EntityFactory
        from gz.msgs10.entity_pb2 import Entity
        from gz.msgs10.pose_v_pb2 import Pose_V
        from gz.transport13 import Node as GzNode
        self._msgs = {'Boolean': Boolean, 'Double': Double, 'EntityFactory': EntityFactory,
                      'Entity': Entity, 'Pose_V': Pose_V}
        self._gz = GzNode()
        self._hold_pub = self._gz.advertise(HOLD_TOPIC, Double)

        self._wanted = ''            # the scene asked for
        self._built = ''             # the scene the world has; '' is the default
        self._spawned = []           # model names this node added
        self._world = None           # sim_scenes.SceneWorld while a scene is up
        self._beacon_on = False
        self._next_try = 0.0
        self._positions = {}
        self._hold = None
        self._hold_sent_at = -math.inf
        self._missed = None          # the world's last miss, once logged

        self.create_subscription(String, SCENE_TOPIC, self._on_scene, LATCHED)
        self.create_subscription(JointState, '/joint_states', self._on_states, 10)
        self.create_timer(1.0 / TICK_HZ, self._tick)
        self.get_logger().info(
            f'twin_scene: scenes from {self._dir}; '
            + (f'{end_effector} picks blocks up' if self._jaws
               else f'{end_effector} cannot pick anything up'))

    # --- input --------------------------------------------------------------

    def _on_scene(self, msg) -> None:
        self._wanted = msg.data.strip()
        self._next_try = 0.0

    def _on_states(self, msg) -> None:
        self._positions.update(zip(msg.name, msg.position))

    # --- Gazebo ---------------------------------------------------------------

    def _request(self, service, message, request_type, response_type) -> bool:
        ok, response = self._gz.request(f'{WORLD}/{service}', message, request_type,
                                        response_type, REQUEST_TIMEOUT_MS)
        return bool(ok and response.data)

    def _create(self, name, thing, static, sdf=None) -> bool:
        return self._spawn(name, sdf or sim_scenes.model_sdf(name, thing, static),
                           thing.xy[0], thing.xy[1], thing.z + thing.height / 2.0,
                           thing.yaw)

    def _spawn(self, name, sdf, x, y, z, yaw) -> bool:
        m = self._msgs
        request = m['EntityFactory'](sdf=sdf)
        request.pose.position.x, request.pose.position.y = x, y
        request.pose.position.z = z
        qx, qy, qz, qw = sim_scenes.quaternion(sim_scenes.upright(0, 0, 0, yaw)[:3, :3])
        request.pose.orientation.x, request.pose.orientation.y = qx, qy
        request.pose.orientation.z, request.pose.orientation.w = qz, qw
        if not self._request('create', request, m['EntityFactory'], m['Boolean']):
            return False
        self._spawned.append(name)
        return True

    def _remove(self, name) -> None:
        m = self._msgs
        self._request('remove', m['Entity'](name=name, type=m['Entity'].MODEL),
                      m['Entity'], m['Boolean'])
        if name in self._spawned:
            self._spawned.remove(name)

    def _send_poses(self, names) -> None:
        m = self._msgs
        poses = m['Pose_V']()
        for name in names:
            block = self._world.blocks[name]
            pose = poses.pose.add()
            pose.name = sim_scenes.MODEL_PREFIX + name
            x, y, z = block.pose[:3, 3]
            pose.position.x, pose.position.y, pose.position.z = x, y, z
            qx, qy, qz, qw = sim_scenes.quaternion(block.pose[:3, :3])
            pose.orientation.x, pose.orientation.y = qx, qy
            pose.orientation.z, pose.orientation.w = qz, qw
        self._request('set_pose_vector', poses, m['Pose_V'], m['Boolean'])

    # --- building a scene -------------------------------------------------------

    def _build(self, name, now) -> None:
        """
        Take away the last scene and put up `name`'s.

        On a world that is not up yet, leave `_built` alone, so the next try
        starts over.
        """
        for model in list(self._spawned):
            self._remove(model)
        self._world, self._beacon_on = None, False
        self._set_hold(None, now)
        if not name:
            self._built = ''
            self.get_logger().info('twin_scene: the default scene')
            return
        try:
            scene = sim_scenes.load_scene(self._dir, name)
        except sim_scenes.SceneError as error:
            # Shown as the default, and not tried again until the name changes.
            self._built = name
            self.get_logger().error(f'twin_scene: {error}; showing the default scene')
            return
        world = sim_scenes.SceneWorld(scene, now)
        # The scenery first, so the things are drawn in front of their sky.
        for decor in scene.decor:
            name_in_gz = sim_scenes.MODEL_PREFIX + decor.name
            if not self._spawn(name_in_gz, sim_scenes.decor_sdf(name_in_gz, decor),
                               *decor.xyz, decor.yaw):
                self._next_try = now + RETRY_S
                return
        things = [(p, True) for p in scene.platforms]
        for block in world.blocks.values():
            x, y, z = block.pose[:3, 3]
            # replace, not a new Thing: its parts and visible go with it.
            things.append((dataclasses.replace(
                block.thing, xy=(x, y), yaw=sim_scenes.yaw_of(block.pose),
                z=z - block.thing.height / 2.0), False))
        for thing, static in things:
            if not self._create(sim_scenes.MODEL_PREFIX + thing.name, thing, static):
                self._next_try = now + RETRY_S
                return
        self._world, self._built = world, name
        self.get_logger().info(
            f'twin_scene: {scene.label} ({name}): {len(scene.platforms)} platforms, '
            f'{len(scene.blocks)} blocks')

    # --- each tick ----------------------------------------------------------------

    def _tcp_and_gap(self):
        if not self._positions:
            return None, None
        tcp = self._kinematics.link_pose('tcp', self._positions) \
            if self._kinematics.has_link('tcp') else None
        gap = None
        if self._jaws is not None and self._jaws.joint in self._positions:
            gap = self._jaws.gap(self._positions[self._jaws.joint])
        return tcp, gap

    def _set_hold(self, hold, now) -> None:
        if hold != self._hold or now - self._hold_sent_at >= HOLD_RESEND_S:
            self._hold, self._hold_sent_at = hold, now
            value = math.nan if hold is None else float(hold)
            self._hold_pub.publish(self._msgs['Double'](data=value))

    def _tick(self) -> None:
        now = time.monotonic()
        if self._wanted != self._built and now >= self._next_try:
            self._build(self._wanted, now)
        world = self._world
        if world is None:
            return
        tcp, gap = self._tcp_and_gap()
        held_before = world.held
        moved = world.step(now, tcp, gap)
        held = world.held
        if held is not held_before:
            if held is not None:
                self.get_logger().info(f'twin_scene: picked up {held.thing.name}')
            else:
                self.get_logger().info(f'twin_scene: let go of {held_before.thing.name}')
        if world.missed is not None and world.missed is not self._missed:
            # A close on nothing, said once, in mm: where the nearest block
            # was from the grasp point, along the jaws' line (x), across it
            # (y) and along the tool (z), and how wide the jaws had opened.
            self._missed = world.missed
            name, (x, y, z), opened = world.missed
            opened = f'{opened * 1000:.0f} mm' if opened is not None else 'unknown'
            self.get_logger().info(
                f'twin_scene: closed on nothing; nearest {name} at '
                f'x {x * 1000:+.0f}, y {y * 1000:+.0f}, z {z * 1000:+.0f} mm '
                f'from the grasp point, jaws opened {opened}')
        if moved:
            self._send_poses(moved)
        self._set_hold(world.hold_position(self._jaws), now)
        if world.goal_met != self._beacon_on:
            self._show_beacon(world.goal_met)

    def _show_beacon(self, on) -> None:
        name = sim_scenes.MODEL_PREFIX + sim_scenes.BEACON_NAME
        if on:
            thing = sim_scenes.beacon(self._world.scene)
            if not self._create(name, thing, static=True,
                                sdf=sim_scenes.beacon_sdf(
                                    name, thing,
                                    sim_scenes.beacon_ring_lift(self._world.scene))):
                return
            self.get_logger().info(
                f'twin_scene: goal - {" on ".join(reversed(self._world.tower()))}')
        else:
            self._remove(name)
        self._beacon_on = on


def main(argv=None) -> int:
    rclpy.init(args=argv)
    node = TwinScene()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
