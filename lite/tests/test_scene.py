"""
Lite's twin: the scene played by the station's own rules, and its views drawn.

Step 2 of docs/station-lite.md s7 is "Block Tower Training can be finished":
here the tower is built, block by block, through Lite's scene player and
the twin's own kinematics, and the goal's light comes on. lite_drive.py does
it again through the GUI, as a child would, in test_lite_runs.py.
"""

import xml.etree.ElementTree as ET

import numpy as np
import pytest
from PyQt5.QtWidgets import QApplication
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from sensor_msgs.msg import Image

from station_lite import robot_view, screen_arm, stack
from station_lite.paths import get_package_share_directory
from station_lite.scene_player import ScenePlayer
from station_lite.sim_cameras import MAX_PER_TICK, RESEND_S, SimCameras

import tower

TOOL = 'adaptive_gripper'
ENCLOSURE = get_package_share_directory('arm_description') + '/config/enclosure.yaml'


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def player(ros):
    made = ScenePlayer(stack.twin_description(TOOL), stack.park_tool(TOOL), stack.scene_dir())
    made._now = lambda: 100.0
    made.wanted = 'block_stacking'
    made.tick()
    return made


def builder(player):
    twin = stack.twin_description(TOOL)
    limits = {j.get('name'): (float(j.find('limit').get('lower')),
                              float(j.find('limit').get('upper')))
              for j in ET.fromstring(twin).findall('joint') if j.find('limit') is not None}
    start = {j.name: j.position for j in screen_arm.read_description(stack.description(TOOL))}
    return tower.Builder(player, limits, start)


def test_the_twins_tools_are_the_stations():
    import importlib.util
    from arm_station.cameras.twin import TWIN_TOOL_ARGS
    spec = importlib.util.spec_from_file_location(
        'expand_urdf', stack.LITE / 'tools' / 'expand_urdf.py')
    expand = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(expand)
    for tool, args in expand.TWIN_TOOL_ARGS.items():
        assert ('--end-effector',) + tuple(TWIN_TOOL_ARGS[tool][0].split(':=')[1:]) == args


def test_every_mesh_a_description_names_is_carried():
    for urdf in sorted(stack.URDF_DIR.glob('*.urdf')):
        for mesh in ET.parse(urdf).getroot().iter('mesh'):
            assert robot_view.mesh_file(mesh.get('filename')).is_file(), mesh.get('filename')


def test_block_tower_trainings_tower_can_be_built_and_its_light_comes_on(player):
    world = player.world
    pad = next(p for p in world.scene.platforms if p.name == 'pad')
    build = builder(player)
    for level, block in enumerate(('red_block', 'green_block', 'blue_block')):
        assert not world.goal_met
        held, miss = build.stack(block, pad, 0.03 * level + 0.015 + 0.012)
        # How near the scripted child got: well inside the rules' 20 mm
        # (sim_scenes.GRAB_TOLERANCE_XY), so a pick-up is the rules' doing.
        assert held == block and miss < 0.005, (block, held, miss)
        assert world.blocks[block].state == 'resting'
    assert [world.blocks[b].support for b in ('red_block', 'green_block', 'blue_block')] == \
        ['pad', 'red_block', 'green_block']
    assert world.goal_met


def test_the_scene_goes_out_as_the_twins_and_its_things_on_objects(ros, player):
    from arm_interfaces.msg import SceneObjects, SceneState
    from sim_objects import SimObjects
    from station_lite.scene_player import LATCHED, STATE_TOPIC
    states, objects = [], []
    listener = Node('listener')
    listener.create_subscription(SceneState, STATE_TOPIC, states.append, LATCHED)
    listener.create_subscription(SceneObjects, '/objects', objects.append, 1)
    sim_objects = SimObjects()
    executor = SingleThreadedExecutor()
    for node in (listener, sim_objects):
        executor.add_node(node)
    # sim_objects came after the state was sent; twin_scene sends it again
    # each STATE_EVERY_S (1 s) even when nothing changed.
    player._now = lambda: 101.5
    player.tick()
    for _ in range(20):
        executor.spin_once(timeout_sec=0.01)
    assert states and states[-1].scene == 'block_stacking'
    assert sorted(states[-1].names) == sorted(
        ['pedestal_red', 'pedestal_green', 'pedestal_blue', 'pad',
         'red_block', 'green_block', 'blue_block'])
    assert objects and 'red_block' in [o.name for o in objects[-1].objects]


def colours(image):
    out = set()
    for y in range(0, image.height(), 2):
        for x in range(0, image.width(), 2):
            c = image.pixelColor(x, y)
            r, g, b = c.red(), c.green(), c.blue()
            if r > 120 and g < 80 and b < 80:
                out.add('red')
            if g > 120 and r < 80 and b < 100:
                out.add('green')
            if b > 140 and r < 80 and g < 120:
                out.add('blue')
            if r > 150 and g > 110 and b < 60:
                out.add('gold')
    return out


def test_the_overhead_view_shows_the_blocks_and_the_pad(qapp, player):
    cameras = SimCameras(player, stack.twin_description(TOOL), ENCLOSURE)
    assert sorted(cameras.cameras) == ['sim_back_left', 'sim_back_right', 'sim_front_left',
                                       'sim_front_right', 'sim_overhead', 'sim_wrist']
    image = cameras.picture('sim_overhead')
    assert (image.width(), image.height()) == (320, 240)
    assert colours(image) >= {'red', 'green', 'blue', 'gold'}


def test_views_are_drawn_when_they_change_resent_when_not(qapp, ros, player):
    cameras = SimCameras(player, stack.twin_description(TOOL), ENCLOSURE)
    clock = [0.0]
    cameras._timing = lambda: clock[0]
    heard = {c: [] for c in cameras.cameras}
    listener = Node('listener')
    for c in cameras.cameras:
        listener.create_subscription(Image, f'/cameras/{c}/image_raw', heard[c].append, 10)
    cameras.running = True
    cameras.tick()
    assert cameras.drawn == MAX_PER_TICK               # the budget, not all six at once
    for _ in range(3):
        clock[0] += 0.1
        cameras.tick()
    assert cameras.drawn == len(cameras.cameras)       # each in turn
    drawn = cameras.drawn
    clock[0] += RESEND_S
    cameras.tick()
    assert cameras.drawn == drawn                      # nothing moved: nothing drawn
    executor = SingleThreadedExecutor()
    executor.add_node(listener)
    for _ in range(40):
        executor.spin_once(timeout_sec=0)
    assert all(len(h) >= 2 for h in heard.values()), {c: len(h) for c, h in heard.items()}
    player.positions['joint1'] = player.positions.get('joint1', 0.0) + 0.3
    clock[0] += 0.1
    cameras.tick()
    assert cameras.drawn == drawn + MAX_PER_TICK       # moved: drawn again


def test_the_twin_holds_the_jaws_on_a_held_block(player):
    build = builder(player)
    centre = player.world.blocks['red_block'].pose[:3, 3].copy()
    build.move(centre, player.jaws.opened)
    build.move(centre, player.jaws.closed, 0.5)
    _world, positions = player.snapshot()
    hold = player.jaws.position_for(player.world.blocks['red_block'].thing.grip_width)
    assert np.isclose(positions[player.jaws.joint], hold)
    assert positions[player.jaws.joint] > player.jaws.closed
