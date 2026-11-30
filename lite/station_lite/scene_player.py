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

**Block code's changes** (2026-11-28, D-069's BLOCK CODE): what twin_scene
does for its EDIT_SERVICE and RESET_TOPIC, done here by `edit` and
`reset`, which block_engine.py calls on the robot side (Lite's rclpy has no
services): the same SceneWorld calls, with no Gazebo to tell. And as
twin_scene does, with BLOCK CODE on (CODE_ENABLED_TOPIC) a scene shows
`block_code_look`: the floor grid, the walls not drawn; with no mission
open, block code's own scene (OWN_SCENE). Each change counts on the world
(`lite_edits`), so a view that made its still parts once makes them again
(scene_view.SceneItems).

Not here, as not in Lite yet: the look topic, the magnet, the flashlight.
"""

import copy
from pathlib import Path
import time

from arm_interfaces.msg import SceneState
from rclpy.node import Node
from sensor_msgs.msg import JointState
import sim_scenes
from std_msgs.msg import Bool, String
import twin_scene
from twin_scene import CODE_ENABLED_TOPIC, LATCHED, OWN_SCENE, SCENE_TOPIC, STATE_TOPIC, TICK_HZ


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
        self.code_on = False
        self._walls_before_code = None
        self.create_subscription(String, SCENE_TOPIC, self._on_scene, LATCHED)
        self.create_subscription(Bool, CODE_ENABLED_TOPIC, self._on_code, LATCHED)
        self.create_subscription(JointState, '/joint_states', self._on_states, 10)
        self.create_timer(1.0 / TICK_HZ, self.tick)

    def _on_scene(self, msg):
        self.wanted = msg.data

    def _on_code(self, msg):
        on = bool(msg.data)
        if on == self.code_on:
            return
        self.code_on = on
        world = self.world
        if world is None:
            self.built = None            # block code's own scene, or none: built again
            return
        if on:
            self._walls_before_code = world.scene.walls
            world.set_grid(True)
            world.set_walls(False)
        else:
            world.set_grid(False)
            world.set_walls(True if self._walls_before_code is None else self._walls_before_code)
        self._changed(world)

    def _on_states(self, msg):
        self.positions.update(zip(msg.name, msg.position))

    def _build(self, now):
        name = self.wanted
        self.built, self.world, self.hold = name, None, None
        self._generation += 1      # twin_scene counts every build, the default one too
        if not name and self.code_on:
            # As twin_scene: no mission's scene, and block code is on: its own,
            # with the grid to place things by. A copy: edits change a scene.
            self._walls_before_code = True
            self.world = sim_scenes.SceneWorld(
                sim_scenes.block_code_look(copy.deepcopy(OWN_SCENE)), now)
            self.get_logger().info('twin_scene: block code\'s own scene')
            return
        if not name:
            self.get_logger().info('twin_scene: the default scene')
            return
        try:
            scene = sim_scenes.load_scene(self._dir, name)
        except sim_scenes.SceneError as error:
            self.get_logger().error(f'twin_scene: {error}; showing the default scene')
            return
        if self.code_on:
            self._walls_before_code = scene.walls
            scene = sim_scenes.block_code_look(scene)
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

    # --- block code's changes (twin_scene's _edit and _on_reset, with no Gazebo) ---

    def edit(self, action, name='', rgba=None, colour_name='', x=0.0, y=0.0, z=0.0, on=False):
        """(ok, said, name of a thing added): twin_scene's SimEdit, done on this world."""
        try:
            return self._edit(action, name, rgba, colour_name, x, y, z, on)
        except sim_scenes.EditError as error:
            return False, str(error), ''

    def _edit(self, action, name, rgba, colour_name, x, y, z, on):
        if action == 'restart':
            self.built = None               # from its file again, at the next tick
            return True, 'Starting the scene over.', ''
        world = self.world
        if world is None:
            return False, "The simulation is still starting. Try again.", ''
        label = sim_scenes.label
        if action == 'add':
            share = Path(self._dir).parent.parent
            kinds = sim_scenes.load_catalogue(sim_scenes.catalogue_file(share))
            kind = kinds.get(name)
            if kind is None:
                offered = sim_scenes.kinds_for(kinds, world.scene.name)
                raise sim_scenes.EditError(
                    'The simulation can add: ' + ', '.join(k.label for k in offered) + '.')
            thing = world.add(kind, rgba, (x, y), colour_name, z=z)
            said, made = f'Added the {label(thing.name)}.', thing.name
        elif action == 'remove':
            said, made = f'Removed the {label(world.remove(name).name)}.', ''
        elif action == 'move':
            thing, _carried = world.move(name, (x, y))
            said, made = f'Moved the {label(thing.name)}.', ''
        elif action == 'colour':
            thing = world.recolour(name, rgba)
            said, made = f'The {label(thing.name)} has a new colour.', ''
        elif action == 'walls':
            world.set_walls(on)
            said, made = ('The walls are up.' if on else
                          'The walls are gone. The invisible walls still stop the arm.'), ''
        elif action == 'grid':
            world.set_grid(on)
            said, made = ('The floor grid is on.' if on else 'The floor grid is off.'), ''
        elif action == 'background':
            world.set_background(name)
            said, made = f'The background is {name}.', ''
        elif action in ('sky', 'ground'):
            which = sim_scenes.SKY_NAME if action == 'sky' else sim_scenes.GROUND_NAME
            world.set_decor(which, (rgba, 0, 1) if rgba is not None else None)
            said, made = f'The {action} has a new colour.', ''
        elif action == 'light':
            if name == 'colour':
                world.set_light(colour=rgba)
                said = 'The light has a new colour.'
            else:
                world.set_light(name)
                said = f'The light is {name}.'
            made = ''
        else:
            return False, 'The simulation cannot do that.', ''
        self._changed(world)
        return True, said, made

    def reset(self):
        """twin_scene's RESET_TOPIC: the scene again, as edited, its blocks where they began."""
        world = self.world
        if world is None:
            return False
        self.world = sim_scenes.SceneWorld(world.scene, self._now(), world.added)
        self.hold = None
        self._generation += 1
        self._changed(self.world)
        return True

    @staticmethod
    def _changed(world):
        world.lite_edits = getattr(world, 'lite_edits', 0) + 1

    def snapshot(self):
        """(world or None, joint positions): what to draw now, the jaws stopped on a held block."""
        positions = dict(self.positions)
        if self.hold is not None and self.jaws is not None:
            positions[self.jaws.joint] = self.hold
        return self.world, positions
