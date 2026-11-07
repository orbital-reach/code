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
HOLD_TOPIC for the jaws.

**On the ROS graph it says how the scene stands** (D-050), for block code:
`arm_interfaces/SceneState` on STATE_TOPIC - every thing's place, what is
held, the goal, the sky, ground, light and flashlight - whenever that
changes and once a second besides, and an empty one while the twin shows
its default world. It puts the blocks back where they started on an
`std_msgs/Empty` on RESET_TOPIC, by building the scene again - as block code
has edited it. And it takes `arm_interfaces/SimEdit` on EDIT_SERVICE: add,
remove, move and recolour things, change the sky, ground and light, turn
the gripper's flashlight on and off, start the scene over from its file.
With no mission open, the first thing added starts a scene of its own.
"""

import dataclasses
import math
from pathlib import Path
import sys
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from geometry_msgs.msg import Point, Vector3
from sensor_msgs.msg import JointState
import sim_scenes
from std_msgs.msg import Bool, ColorRGBA, Empty, Float32, String

# Optional: an arm_interfaces built before SceneState (D-050) still plays the
# scene, it just cannot say how it stands. arm_gazebo is symlink-installed,
# so this file goes live the moment it is saved, before arm_interfaces is
# rebuilt (CLAUDE.md, "A symlink-installed file goes live before what it
# needs is built").
try:
    from arm_interfaces.msg import SceneState
except ImportError:
    SceneState = None
try:
    from arm_interfaces.srv import SimEdit
except ImportError:
    SimEdit = None
# The look fields came after the first SceneState: one built between the two
# still says where everything is.
LOOK_FIELDS = SceneState is not None and 'flashlight' in SceneState.get_fields_and_field_types()
# And a thing's printed tag (D-062) after those.
TAG_FIELD = SceneState is not None and 'tags' in SceneState.get_fields_and_field_types()
# And SceneLook after those: without it block code's stage draws the things
# but none of the scenery, grid or walls.
try:
    from arm_interfaces.msg import SceneLook, ScenePart
except ImportError:
    SceneLook = ScenePart = None

from twin_description import ENCLOSURE_MODEL, HOLD_TOPIC, enclosure_sdf

SCENE_TOPIC = '/station/sim_scene'
# The scene as it stands, and the request to start it again (D-050).
STATE_TOPIC = '/station/sim_scene/state'
LOOK_TOPIC = '/station/sim_scene/look'
RESET_TOPIC = '/station/sim_scene/reset'
EDIT_SERVICE = '/station/sim_scene/edit'
MAGNET_STATE_TOPIC = '/magnet/state'
# The scene block code builds when no mission's is open.
OWN_SCENE = sim_scenes.Scene(name='own', label='Your own scene')
# BLOCK CODE on or off (latched, from the GUI). While on, a scene built
# anew starts as sim_scenes.block_code_look has it: the grid on, the walls
# not drawn (D-050).
CODE_ENABLED_TOPIC = '/station/code/enabled'
# The station's flashlight slider (D-056): Float32, 0 dark to 1 full,
# latched, from the GUI; the real light's driver follows the same topic.
FLASHLIGHT_LEVEL_TOPIC = '/station/flashlight/level'
# s. A slider being dragged is followed this often, not on every tick: each
# change is a Gazebo request.
BEAM_EVERY_S = 0.2
# s. The state is sent at least this often, so a reader can tell a twin
# that is running from one that has gone.
STATE_EVERY_S = 1.0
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
        # The magnet (D-057): on the flange instead of a gripper, its tcp at
        # its face. Its state is /magnet/state, magnet_driver's latched
        # answer: on the arm on the screen the stand-in's echo of the
        # command, on the real arm the ESP32's. Unknown counts as off.
        magnet_mount = self.declare_parameter('magnet_mount', 'none').value
        directory = self.declare_parameter('scene_dir', '').value
        self._dir = directory or sim_scenes.scene_dir()
        self._kinematics = sim_scenes.Kinematics(description)
        self._jaws = sim_scenes.JAWS.get(end_effector)
        if not self._kinematics.has_link('tcp'):
            self._jaws = None
        self._has_magnet = (magnet_mount not in ('', 'none')
                            and self._kinematics.has_link('tcp'))
        self._magnet_on = False

        # Imported here, as in twin_follower: the one import that only works
        # where Gazebo is installed.
        from gz.msgs10.boolean_pb2 import Boolean
        from gz.msgs10.double_pb2 import Double
        from gz.msgs10.entity_factory_pb2 import EntityFactory
        from gz.msgs10.entity_pb2 import Entity
        from gz.msgs10.light_pb2 import Light
        from gz.msgs10.pose_v_pb2 import Pose_V
        from gz.transport13 import Node as GzNode
        self._msgs = {'Boolean': Boolean, 'Double': Double, 'EntityFactory': EntityFactory,
                      'Entity': Entity, 'Light': Light, 'Pose_V': Pose_V}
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
        self._generation = 0         # scenes built, for SceneState
        self._state_sent = None      # (what, when) the state was last sent
        self._rebuild = False        # build the edited scene again (a reset)
        self._gz_names = {}          # thing or decor -> its Gazebo model, if remade
        self._remakes = 0
        self._light = None           # the (sun, fill) levels Gazebo has
        self._flashlight = False     # the spotlight's model is in the world
        # How bright the spotlight should be and is, 0 to 1: the slider's
        # level, or block code's on (full) or off, whichever came last.
        self._slider_level = 0.0
        self._beam_wanted = 0.0
        self._beam_shown = 0.0
        self._beam_next_try = 0.0
        # The walls: in the world as it starts, taken away and put back as
        # a scene or a program asks (D-050), from the world file's own model.
        self._walls = True
        self._walls_model = ENCLOSURE_MODEL
        world_file = Path(self._dir).parent.parent / 'worlds' / 'arm_world_twin.sdf'
        try:
            self._enclosure = enclosure_sdf(world_file.read_text(encoding='utf-8'))
        except OSError:
            self._enclosure = ''

        self.create_subscription(String, SCENE_TOPIC, self._on_scene, LATCHED)
        self._code_on = False
        self._code_changed = False   # BLOCK CODE switched, not yet shown
        self._walls_before_code = None   # the scene's walls, to put back
        self.create_subscription(Bool, CODE_ENABLED_TOPIC, self._on_code, LATCHED)
        self.create_subscription(Empty, RESET_TOPIC, self._on_reset, 10)
        self.create_subscription(Float32, FLASHLIGHT_LEVEL_TOPIC,
                                 self._on_flashlight_level, LATCHED)
        self._state_pub = (self.create_publisher(SceneState, STATE_TOPIC, LATCHED)
                           if SceneState is not None else None)
        self._look_pub = (self.create_publisher(SceneLook, LOOK_TOPIC, LATCHED)
                          if SceneLook is not None else None)
        self._look_sent = None       # the look last published
        if self._state_pub is None:
            self.get_logger().warn(
                'twin_scene: this arm_interfaces has no SceneState; block code '
                'will not see the scene until it is rebuilt')
        if SimEdit is not None:
            self.create_service(SimEdit, EDIT_SERVICE, self._on_edit)
        else:
            self.get_logger().warn(
                'twin_scene: this arm_interfaces has no SimEdit; block code '
                'cannot change the scene until it is rebuilt')
        self.create_subscription(JointState, '/joint_states', self._on_states, 10)
        if self._has_magnet:
            self.create_subscription(Bool, MAGNET_STATE_TOPIC, self._on_magnet,
                                     LATCHED)
        self.create_timer(1.0 / TICK_HZ, self._tick)
        self.get_logger().info(
            f'twin_scene: scenes from {self._dir}; '
            + (f'{end_effector} picks blocks up' if self._jaws
               else 'the magnet picks blocks up' if self._has_magnet
               else f'{end_effector} cannot pick anything up'))

    # --- input --------------------------------------------------------------

    def _on_scene(self, msg) -> None:
        wanted = msg.data.strip()
        if wanted != self._wanted:
            # Another mission: a flashlight block code lent it goes back to
            # the station's slider (D-056), dark unless that says otherwise.
            self._beam_wanted = self._slider_level
        self._wanted = wanted
        self._next_try = 0.0

    def _on_code(self, msg) -> None:
        if bool(msg.data) != self._code_on:
            self._code_on = bool(msg.data)
            self._code_changed = True

    def _on_flashlight_level(self, msg) -> None:
        """The station's flashlight slider moved (D-056): the spotlight follows."""
        self._slider_level = max(0.0, min(1.0, float(msg.data)))
        self._beam_wanted = self._slider_level

    def _on_reset(self, _msg) -> None:
        # Built again at the next tick, as edited: the blocks go back where
        # they began, and what block code added comes back too.
        self._rebuild = True
        self._next_try = 0.0
        self.get_logger().info('twin_scene: reset asked for')

    def _on_magnet(self, msg) -> None:
        self._magnet_on = bool(msg.data)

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
            pose.name = self._gz_name(name)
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
        # Built now, the scene shows whether block code is on: nothing left
        # for _show_code_look, which would otherwise take block code's own
        # look for the scene's walls to put back.
        self._code_changed = False
        if not name and self._code_on:
            # No mission's scene, and block code controls the simulation:
            # its own scene, with the grid to place things by.
            self._walls_before_code = True
            if self._put_up(sim_scenes.block_code_look(OWN_SCENE), now):
                self._built = ''
            return
        if not name:
            self._take_down(now)
            self._built = ''
            # A build too: "start the scene over" with no mission open waits
            # for the count to go up (it did not, and the block said the
            # simulation had not put the blocks back, 2026-10-29).
            self._generation += 1
            self._apply_light(sim_scenes.LIGHTS['day'])
            self._set_walls(True)
            self.get_logger().info('twin_scene: the default scene')
            return
        try:
            scene = sim_scenes.load_scene(self._dir, name)
        except sim_scenes.SceneError as error:
            # Shown as the default, and not tried again until the name changes.
            self._take_down(now)
            self._built = name
            self._apply_light(sim_scenes.LIGHTS['day'])
            self._set_walls(True)
            self.get_logger().error(f'twin_scene: {error}; showing the default scene')
            return
        if self._code_on:
            self._walls_before_code = scene.walls
            scene = sim_scenes.block_code_look(scene)
        if self._put_up(scene, now):
            self._built = name

    def _take_down(self, now) -> None:
        for model in list(self._spawned):
            if model != self._flashlight_model():
                self._remove(model)
        self._world, self._beacon_on = None, False
        self._gz_names = {}
        self._set_hold(None, now)

    def _put_up(self, scene, now, added=()) -> bool:
        """Put up a scene - from its file, or as block code edited it. False
        on a world that is not up yet, to be tried again."""
        spawned_before = set(self._spawned)
        self._take_down(now)
        # Gazebo is still taking those away, and refuses a model by a name
        # in use (below, _gz_name): anything of the new scene named as one
        # just taken down gets a fresh name. Every space scene has a sky and
        # a ground, and going straight from Moon base builder to Space
        # station resupply left the Moon's grey ground up and no stars
        # (2026-10-30, seen in a private twin).
        for name in ([d.name for d in scene.decor] + [p.name for p in scene.platforms]
                     + [b.name for b in scene.blocks]):
            if sim_scenes.MODEL_PREFIX + name in spawned_before:
                self._fresh(name)
        world = sim_scenes.SceneWorld(scene, now, added)
        # The scenery first, so the things are drawn in front of their sky.
        for decor in scene.decor:
            if not self._spawn_decor(decor):
                self._next_try = now + RETRY_S
                return False
        things = [(p, True) for p in scene.platforms]
        for block in world.blocks.values():
            x, y, z = block.pose[:3, 3]
            # replace, not a new Thing: its parts and visible go with it.
            things.append((dataclasses.replace(
                block.thing, xy=(x, y), yaw=sim_scenes.yaw_of(block.pose),
                z=z - block.thing.height / 2.0), False))
        for thing, static in things:
            if not self._create(self._gz_name(thing.name), thing, static):
                self._next_try = now + RETRY_S
                return False
        self._world = world
        self._generation += 1
        self._apply_light(sim_scenes.light_levels(scene))
        self._set_walls(scene.walls)
        self.get_logger().info(
            f'twin_scene: {scene.label} ({scene.name}): {len(scene.platforms)} platforms, '
            f'{len(scene.blocks)} blocks')
        return True

    # Gazebo removes a model a moment after it is asked to, and refuses a new
    # model by a name still in use: a sky taken away and put back under the
    # same name was refused, every other background (2026-10-29). So a thing
    # or decor made again gets a fresh name, and this says which it has.

    def _gz_name(self, name) -> str:
        """The Gazebo model a thing or decor of the scene is now."""
        return self._gz_names.get(name, sim_scenes.MODEL_PREFIX + name)

    def _fresh(self, name) -> str:
        self._remakes += 1
        self._gz_names[name] = f'{sim_scenes.MODEL_PREFIX}{name}__{self._remakes}'
        return self._gz_names[name]

    def _spawn_decor(self, decor, fresh=False) -> bool:
        name = self._fresh(decor.name) if fresh else self._gz_name(decor.name)
        return self._spawn(name, sim_scenes.decor_sdf(name, decor), *decor.xyz, decor.yaw)

    def _replace_decor(self, which, decor) -> bool:
        """Take away the decor called `which`, and put up `decor` if not None."""
        self._remove(self._gz_name(which))
        self._gz_names.pop(which, None)
        return decor is None or self._spawn_decor(decor, fresh=True)

    def _make_thing(self, thing, fresh=False) -> bool:
        """A thing's model, where the world has it now."""
        name = self._fresh(thing.name) if fresh else self._gz_name(thing.name)
        block = self._world.blocks.get(thing.name)
        if block is None:
            return self._create(name, thing, static=True)
        x, y, z = block.pose[:3, 3]
        return self._create(name, dataclasses.replace(
            thing, xy=(x, y), yaw=sim_scenes.yaw_of(block.pose),
            z=z - thing.height / 2.0), static=False)

    # --- light and the flashlight -------------------------------------------------

    def _apply_light(self, levels) -> None:
        """The twin's sun and fill light at (sun rgb, fill rgb)."""
        if levels == self._light:
            return
        m = self._msgs
        ok = True
        for (name, direction), rgb in zip(
                ((sim_scenes.SUN_NAME, sim_scenes.SUN_DIRECTION),
                 (sim_scenes.FILL_NAME, sim_scenes.FILL_DIRECTION)), levels):
            # The whole light: Gazebo replaces it with what is sent.
            light = m['Light'](name=name, type=m['Light'].DIRECTIONAL,
                               cast_shadows=False, intensity=1.0)
            light.pose.position.z = 10.0
            light.diffuse.r, light.diffuse.g, light.diffuse.b = rgb
            light.diffuse.a = 1.0
            light.specular.r = light.specular.g = light.specular.b = 0.25 * max(rgb)
            light.specular.a = 1.0
            light.direction.x, light.direction.y, light.direction.z = direction
            ok = self._request('light_config', light, m['Light'], m['Boolean']) and ok
        if ok:
            self._light = levels

    def _set_walls(self, on) -> bool:
        """The enclosure's walls in the twin, or not. The arm's invisible walls
        (teleop's bounds) are not these, and stand either way."""
        if on == self._walls:
            return True
        m = self._msgs
        if on:
            if not self._enclosure:
                return False
            self._remakes += 1
            name = f'{ENCLOSURE_MODEL}__{self._remakes}'
            sdf = self._enclosure.replace(f'<model name="{ENCLOSURE_MODEL}">',
                                          f'<model name="{name}">', 1)
            ok = self._request('create', m['EntityFactory'](sdf=sdf),
                               m['EntityFactory'], m['Boolean'])
            if ok:
                self._walls_model = name
        else:
            ok = self._request('remove', m['Entity'](name=self._walls_model,
                                                     type=m['Entity'].MODEL),
                               m['Entity'], m['Boolean'])
        if ok:
            self._walls = on
        return ok

    def _flashlight_model(self) -> str:
        return sim_scenes.MODEL_PREFIX + sim_scenes.FLASHLIGHT_NAME

    def _set_flashlight(self, on, level=1.0) -> bool:
        if on == self._flashlight:
            return True
        name = self._flashlight_model()
        if on:
            if not self._spawn(name, sim_scenes.flashlight_sdf(name, level),
                               0.0, 0.0, -1.0, 0.0):
                return False
        else:
            self._remove(name)
        self._flashlight = on
        return True

    def _dim_flashlight(self, level) -> bool:
        """The spotlight's brightness changed in place, as the sun's is: the
        whole light, since Gazebo replaces it with what it is sent."""
        m = self._msgs
        s = sim_scenes.FLASHLIGHT_SPOT
        diffuse, specular = sim_scenes.flashlight_colours(level)
        light = m['Light'](name=sim_scenes.FLASHLIGHT_LIGHT, type=m['Light'].SPOT,
                           cast_shadows=True, intensity=1.0, range=s['range'],
                           attenuation_constant=s['constant'],
                           attenuation_linear=s['linear'],
                           attenuation_quadratic=s['quadratic'],
                           spot_inner_angle=s['inner_angle'],
                           spot_outer_angle=s['outer_angle'],
                           spot_falloff=s['falloff'])
        light.direction.z = 1.0
        light.diffuse.r, light.diffuse.g, light.diffuse.b = diffuse
        light.diffuse.a = 1.0
        light.specular.r, light.specular.g, light.specular.b = specular
        light.specular.a = 1.0
        return self._request('light_config', light, m['Light'], m['Boolean'])

    def _show_beam(self, now) -> bool:
        """The spotlight as last asked for: put up, dimmed or taken away.
        True once it shows that, or while it waits to try again."""
        level = self._beam_wanted
        if level == self._beam_shown:
            return True
        if now < self._beam_next_try:
            return True
        on = level > 0.0
        if on != self._flashlight:
            ok = self._set_flashlight(on, level)
        else:
            ok = self._dim_flashlight(level)
        if ok:
            self._beam_shown = level
        # A world that is not up yet is tried as a scene is.
        self._beam_next_try = now + (BEAM_EVERY_S if ok else RETRY_S)
        return ok

    def _carry_flashlight(self, tcp) -> None:
        """The flashlight at the grasp point, shining along the tool's +z."""
        if not self._flashlight or tcp is None:
            return
        m = self._msgs
        poses = m['Pose_V']()
        pose = poses.pose.add()
        pose.name = self._flashlight_model()
        pose.position.x, pose.position.y, pose.position.z = (float(v) for v in tcp[:3, 3])
        qx, qy, qz, qw = sim_scenes.quaternion(tcp[:3, :3])
        pose.orientation.x, pose.orientation.y = qx, qy
        pose.orientation.z, pose.orientation.w = qz, qw
        self._request('set_pose_vector', poses, m['Pose_V'], m['Boolean'])

    # --- block code's changes (D-050) ------------------------------------------------

    def _on_edit(self, request, response):
        try:
            ok, said, name = self._edit(request)
        except sim_scenes.EditError as error:
            ok, said, name = False, str(error), ''
        except Exception as error:                     # noqa: BLE001
            # An edit never takes the node down with it: the mission's scene
            # goes on. A missing catalogue once killed it (2026-10-29).
            self.get_logger().error(f'twin_scene: edit {request.action} failed: {error!r}')
            ok, said, name = False, "The simulation couldn't do that.", ''
        response.ok, response.said, response.name = ok, said, name
        self.get_logger().info(f'twin_scene: edit {request.action} {request.name}: {said}')
        return response

    def _edit(self, r):
        rgba = (r.color.r, r.color.g, r.color.b, r.color.a)
        if r.action == 'flashlight':
            # Block code's on (full) or off, at once. The slider's next move,
            # or the next mission, takes it back (D-056).
            self._beam_wanted = 1.0 if r.on else 0.0
            self._beam_next_try = 0.0
            if not self._show_beam(time.monotonic()):
                return False, "The simulation isn't ready yet.", ''
            return True, f'The flashlight is {"on" if r.on else "off"}.', ''
        if r.action == 'restart':
            self._built = None
            self._next_try = 0.0
            return True, 'Starting the scene over.', ''
        if self._world is None:
            if self._wanted != self._built:
                return False, "The simulation is still starting. Try again.", ''
            # No mission's scene: block code starts one of its own.
            if not self._put_up(OWN_SCENE, time.monotonic()):
                return False, "The simulation isn't ready yet.", ''
        world = self._world
        if r.action == 'add':
            # The catalogue is read at each add: an edit to config/things.yaml
            # counts at once. A colour with alpha 0: the thing's own colours.
            try:
                kinds = sim_scenes.load_catalogue(sim_scenes.catalogue_file(
                    Path(self._dir).parent.parent))
            except (OSError, sim_scenes.SceneError) as error:
                self.get_logger().error(f'twin_scene: no catalogue of things: {error}')
                raise sim_scenes.EditError("The simulation's list of things to add "
                                           'is missing.') from error
            kind = kinds.get(r.name)
            if kind is None:
                offered = sim_scenes.kinds_for(kinds, world.scene.name)
                raise sim_scenes.EditError(
                    'The simulation can add: ' + ', '.join(k.label for k in offered) + '.')
            thing = world.add(kind, rgba if r.color.a > 0 else None, (r.x, r.y),
                              r.colour_name, z=float(getattr(r, 'z', 0.0)))
            if not self._make_thing(thing):
                world.remove(thing.name)
                return False, "The simulation couldn't add it.", ''
            # On the floor too: the grab reaches it (sim_scenes.GRAB_TOLERANCE_Z).
            said = f'Added the {sim_scenes.label(thing.name)}.'
            return True, said, thing.name
        if r.action == 'remove':
            thing = world.remove(r.name)
            self._remove(self._gz_name(thing.name))
            self._gz_names.pop(thing.name, None)
            return True, f'Removed the {sim_scenes.label(thing.name)}.', ''
        if r.action == 'move':
            thing, carried = world.move(r.name, (r.x, r.y))
            if thing.name in world.blocks:
                self._send_poses([thing.name])
            else:
                self._remove(self._gz_name(thing.name))
                self._make_thing(thing, fresh=True)
                if carried:
                    self._send_poses(carried)
            return True, f'Moved the {sim_scenes.label(thing.name)}.', ''
        if r.action == 'colour':
            thing = world.recolour(r.name, rgba)
            self._remove(self._gz_name(thing.name))
            self._make_thing(thing, fresh=True)
            return True, f'The {sim_scenes.label(thing.name)} has a new colour.', ''
        if r.action == 'walls':
            world.set_walls(r.on)
            if not self._set_walls(r.on):
                return False, "The simulation couldn't change its walls.", ''
            return True, ('The walls are up.' if r.on else
                          'The walls are gone. The invisible walls still stop the arm.'), ''
        if r.action == 'grid':
            grid = world.set_grid(r.on)
            if not self._replace_decor(sim_scenes.GRID_NAME, grid):
                return False, "The simulation couldn't draw the grid.", ''
            return True, 'The floor grid is on.' if r.on else 'The floor grid is off.', ''
        if r.action in ('background', 'sky', 'ground'):
            if r.action == 'background':
                changed = world.set_background(r.name)
                self._set_walls(world.scene.walls)
                said = f'The background is {r.name}.'
            else:
                which = sim_scenes.SKY_NAME if r.action == 'sky' else sim_scenes.GROUND_NAME
                settings = (rgba, 0, 1) if r.color.a > 0 else None
                changed = [(which, world.set_decor(which, settings))]
                said = f'The {r.action} has a new colour.'
            for which, decor in changed:
                self._replace_decor(which, decor)
            return True, said, ''
        if r.action == 'light':
            if r.name == 'colour':
                self._apply_light(world.set_light(colour=rgba))
                return True, 'The light has a new colour.', ''
            self._apply_light(world.set_light(r.name))
            return True, f'The light is {r.name}.', ''
        return False, 'The simulation cannot do that.', ''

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

    def _show_code_look(self) -> None:
        """BLOCK CODE switched on or off with a scene up: the grid and the
        walls' drawing as block_code_look has them, or as they were. The rest
        of the scene, and what a program added, stays as it is."""
        self._code_changed = False
        world = self._world
        if world is None:
            if self._code_on:
                self._built = None          # the default world: build block code's own
                self._next_try = 0.0
            return
        if self._code_on:
            self._walls_before_code = world.scene.walls
            grid = world.set_grid(True)
            world.set_walls(False)
        else:
            grid = world.set_grid(False)
            world.set_walls(True if self._walls_before_code is None
                            else self._walls_before_code)
        self._replace_decor(sim_scenes.GRID_NAME, grid)
        self._set_walls(world.scene.walls)
        self.get_logger().info(
            f'twin_scene: block code {"on" if self._code_on else "off"}: grid '
            f'{"on" if grid else "off"}, walls {"drawn" if world.scene.walls else "not drawn"}')

    def _tick(self) -> None:
        now = time.monotonic()
        if self._code_changed and self._wanted == self._built:
            self._show_code_look()
        if self._wanted != self._built and now >= self._next_try:
            self._build(self._wanted, now)
        elif self._rebuild and now >= self._next_try:
            if self._world is None:
                self._rebuild = False
            elif self._put_up(self._world.scene, now, self._world.added):
                self._rebuild = False
        self._show_beam(now)
        tcp, gap = self._tcp_and_gap()
        self._carry_flashlight(tcp)
        world = self._world
        if world is None:
            self._send_state(None, now)
            self._send_look(None)
            return
        held_before = world.held
        moved = world.step(now, tcp, gap,
                           self._magnet_on if self._has_magnet else None)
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
        self._send_state(world, now)
        self._send_look(world)

    def _send_look(self, world) -> None:
        """SceneLook, when it changed: latched, so it is sent once."""
        if self._look_pub is None:
            return
        found = world.look() if world is not None else {
            'background': '', 'walls': self._walls, 'groups': [], 'parts': []}
        # Frozen dataclasses: equal unless something really changed, and fast
        # to compare, as nearly every part is the same object as last time.
        if found == self._look_sent:
            return
        self._look_sent = found
        msg = SceneLook()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = 'base_link'
        msg.background = found['background']
        msg.walls = bool(found['walls'])
        for name, (x, y, z), yaw in found['groups']:
            msg.groups.append(name)
            msg.group_xyz.append(Point(x=float(x), y=float(y), z=float(z)))
            msg.group_yaws.append(float(yaw))
        for owner, part in found['parts']:
            r, g, b, a = (float(v) for v in part.rgba)
            size = tuple(float(v) for v in part.size) + (0.0, 0.0, 0.0)
            msg.parts.append(ScenePart(
                owner=owner, shape=part.shape,
                size=Vector3(x=size[0], y=size[1], z=size[2]),
                xyz=Point(x=float(part.xyz[0]), y=float(part.xyz[1]), z=float(part.xyz[2])),
                rpy=Vector3(x=float(part.rpy[0]), y=float(part.rpy[1]), z=float(part.rpy[2])),
                rgba=ColorRGBA(r=r, g=g, b=b, a=a), glow=bool(part.glow)))
        self._look_pub.publish(msg)

    def _send_state(self, world, now) -> None:
        """SceneState, when it changed or STATE_EVERY_S has gone by."""
        if self._state_pub is None:
            return
        found = world.snapshot() if world is not None else None
        # Millimetres and centiradians: finer is jitter, and a still scene
        # must compare equal from tick to tick.
        key = (self._generation, self._flashlight, None if found is None else (
            tuple((t['name'], tuple(round(v, 3) for v in t['centre']),
                   round(t['yaw'], 2), t['rgba']) for t in found['things']),
            found['held'], found['goal_met'], found['sky'], found['ground'],
            found['light'], found['light_colour']))
        if self._state_sent is not None and self._state_sent[0] == key \
                and now - self._state_sent[1] < STATE_EVERY_S:
            return
        self._state_sent = (key, now)
        msg = SceneState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = 'base_link'
        msg.generation = self._generation
        if LOOK_FIELDS:
            msg.flashlight = self._flashlight
            msg.light = 'day'
        if found is not None:
            msg.scene = world.scene.name
            msg.label = world.scene.label
            for thing in found['things']:
                msg.names.append(thing['name'])
                msg.kinds.append(thing['kind'])
                msg.shapes.append(thing['shape'])
                msg.centres.append(Point(x=float(thing['centre'][0]),
                                         y=float(thing['centre'][1]),
                                         z=float(thing['centre'][2])))
                msg.yaws.append(float(thing['yaw']))
                msg.sizes.append(Vector3(x=float(thing['size'][0]),
                                         y=float(thing['size'][1]),
                                         z=float(thing['size'][2])))
                r, g, b, a = (float(v) for v in thing['rgba'])
                msg.colors.append(ColorRGBA(r=r, g=g, b=b, a=a))
                msg.visible.append(bool(thing['visible']))
                if TAG_FIELD:
                    msg.tags.append(int(thing.get('tag', -1)))
            msg.held = found['held']
            msg.has_goal = found['has_goal']
            msg.goal_met = found['goal_met']
            msg.goal_platform = found['goal_platform']
            msg.goal_count = int(found['goal_count'])
            msg.tower = list(found['tower'])
            if LOOK_FIELDS:
                for field, rgba in (('sky', found['sky']), ('ground', found['ground']),
                                    ('light_colour', found['light_colour'])):
                    if rgba is not None:
                        r, g, b = (float(v) for v in rgba[:3])
                        setattr(msg, field, ColorRGBA(r=r, g=g, b=b, a=1.0))
                msg.light = found['light']
        self._state_pub.publish(msg)

    def _show_beacon(self, on) -> None:
        # One light for a tower, one per place for a goal of places.
        scene = self._world.scene
        lights = [(sim_scenes.MODEL_PREFIX + name, thing, lift)
                  for name, thing, lift in sim_scenes.beacons(scene)]
        if on:
            for name, thing, lift in lights:
                if name in self._spawned:
                    continue
                if not self._create(name, thing, static=True,
                                    sdf=sim_scenes.beacon_sdf(name, thing, lift)):
                    return
            done = self._world.tower()
            said = (', '.join(done) + ' in place' if scene.goal.places
                    else ' on '.join(reversed(done)))
            self.get_logger().info(f'twin_scene: goal - {said}')
        else:
            for name, _, _ in lights:
                if name in self._spawned:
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
