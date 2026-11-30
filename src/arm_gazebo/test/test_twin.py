"""The twin: the render-only Gazebo behind the station's SIMULATION views.

What it must never do is as important as what it does. It must not put a
/clock on the ROS graph (the station and its RViz would think the real arm is
a simulator), must not start a second controller_manager, and must not be able
to jam in its own ceiling - which is what happened while its arm still had
collisions. Each of those is held here, without starting Gazebo.
"""
import importlib.util
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

import pytest
import xacro
import yaml

PKG = pathlib.Path(__file__).resolve().parents[1]
SRC = PKG.parent
SCRIPTS = PKG / 'scripts'
LAUNCH = PKG / 'launch' / 'twin.launch.xml'
CMAKE = PKG / 'CMakeLists.txt'
URDF = SRC / 'arm_description' / 'urdf' / 'arm.urdf.xacro'
WORLD_XACRO = PKG / 'worlds' / 'arm_world.sdf.xacro'
ENCLOSURE = SRC / 'arm_description' / 'config' / 'enclosure.yaml'
REGISTRY = SRC / 'arm_description' / 'config' / 'cameras' / 'cameras.yaml'

for path in (SCRIPTS / 'twin_description.py', SCRIPTS / 'twin_follower.py',
             LAUNCH, CMAKE, URDF, WORLD_XACRO, REGISTRY):
    assert path.is_file(), f'not found: {path}'

# twin_follower imports twin_description as a sibling, the way it runs once
# installed into lib/arm_gazebo.
sys.path.insert(0, str(SCRIPTS))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


twin = _load('twin_description')
ss = _load('sim_scenes')
follower = _load('twin_follower')


def sim_urdf(**mappings):
    """Return the sim's description as the twin asks for it: the real plate, no bracket."""
    base = {'hardware_plugin': 'gz_ros2_control/GazeboSimSystem',
            'end_effector': 'adaptive_gripper', 'camera_mount': 'none',
            'wrist_camera': 'arducam_flange', 'sim_cameras': 'enclosure'}
    base.update(mappings)
    return xacro.process_file(str(URDF), mappings=base).toxml()


@pytest.fixture(scope='module')
def robot():
    return ET.fromstring(twin.twin_urdf(sim_urdf()))


@pytest.fixture(scope='module')
def world():
    doc = xacro.process_file(str(WORLD_XACRO),
                             mappings={'enclosure_config': str(ENCLOSURE)})
    return twin.twin_world(doc.toxml())


@pytest.fixture(scope='module')
def simulation_views():
    """The simulation group's lenses, `source: sim`: the drawings there are
    arm_station's object_radar's, not Gazebo's (D-064)."""
    data = yaml.safe_load(REGISTRY.read_text(encoding='utf-8'))
    return [c['id'] for c in data['cameras'] if c.get('group') == 'simulation'
            and c.get('source', 'sim') == 'sim']


@pytest.fixture(scope='module')
def simulation_drawings():
    data = yaml.safe_load(REGISTRY.read_text(encoding='utf-8'))
    return {c['id'] for c in data['cameras'] if c.get('group') == 'simulation'
            and c.get('source') == 'render'}


# --- the twin's robot ---------------------------------------------------------

def test_the_arm_has_nothing_to_collide_with(robot):
    """At zero this arm stands through the ceiling; with collisions it stuck
    there and no joint reached its target (measured 2026-09-30)."""
    assert not list(robot.iter('collision'))


def test_the_twin_wears_the_real_plate_drawn_and_sim_wrist_rides_its_camera(robot):
    """
    The real arm's printed plate, drawn, as the station's arm has it (2026-11-28).

    Until then the twin wore the sim bracket for its sim_wrist view, hidden.
    """
    links = {link.get('name'): link for link in robot.findall('link')}
    for name in twin.HIDDEN_LINKS:
        assert links[name].findall('visual'), name
        assert not twin._is_the_bracket(links[name]), name
    parent = {j.find('child').get('link'): j.find('parent').get('link')
              for j in robot.findall('joint')}
    assert parent['sim_wrist_camera_link'] == 'wrist_camera_link'
    assert 'wrist_camera_link' not in {g.get('reference') for g in robot.findall('gazebo')
                                       if g.find('sensor') is not None}


def test_a_twin_asked_for_the_bracket_still_hides_it():
    """The real arm has no bracket: drawn, a green board would sit beside the jaws."""
    robot = ET.fromstring(twin.twin_urdf(sim_urdf(camera_mount='arducam_wrist',
                                                  wrist_camera='none')))
    links = {link.get('name'): link for link in robot.findall('link')}
    for name in twin.HIDDEN_LINKS:
        assert name in links, name
        assert not links[name].findall('visual'), name
    assert links['gripper_base'].findall('visual'), 'the gripper went too'


def test_the_twin_launch_wears_what_the_station_arm_does():
    """twin.launch.xml's defaults, and the script's, are scripts/arm_stack.sh's."""
    launch = ET.parse(str(SRC / 'arm_gazebo' / 'launch' / 'twin.launch.xml')).getroot()
    defaults = {a.get('name'): a.get('default') for a in launch.iter('arg')}
    assert defaults['wrist_camera'] == 'arducam_flange'
    assert defaults['camera_mount'] == 'none'
    stack = (SRC.parent / 'scripts' / 'arm_stack.sh').read_text(encoding='utf-8')
    assert 'wrist_camera:="${ARM_WRIST_CAMERA:-arducam_flange}"' in stack
    assert stack.count('camera_mount:=none') == 3
    script = (SRC / 'arm_gazebo' / 'scripts' / 'twin_description.py').read_text(
        encoding='utf-8')
    assert "add_argument('--wrist-camera', default='arducam_flange')" in script
    assert "add_argument('--camera-mount', default='none')" in script


def test_there_is_no_second_controller_manager(robot):
    assert not robot.findall('ros2_control')
    for plugin in robot.iter('plugin'):
        assert 'gz_ros2_control' not in (plugin.get('filename') or '')


def test_every_moving_joint_has_a_controller_on_the_followers_topic(robot):
    joints = twin.movable_joints(robot)
    assert len(joints) >= 7, 'six arm joints and a gripper, at least'
    controlled = {}
    for plugin in robot.iter('plugin'):
        if plugin.get('filename') == twin.CONTROLLER:
            controlled[plugin.find('joint_name').text] = plugin.find('topic').text
            assert plugin.find('use_velocity_commands').text == 'true'
    assert controlled == {j: twin.command_topic(j) for j in joints}


def test_the_twin_carries_every_simulation_view(robot, simulation_views):
    sensors = {s.get('name') for s in robot.iter('sensor')}
    missing = set(simulation_views) - sensors
    assert not missing, f'the twin cannot show {missing}'


# --- the twin's world ---------------------------------------------------------

def test_the_world_has_no_gravity_and_a_coarse_step(world):
    assert '<gravity>0 0 0</gravity>' in world
    assert f'<max_step_size>{twin.TWIN_STEP_S}</max_step_size>' in world
    # Elements, not text: the world's own comments name the contact system.
    root = ET.fromstring(world)
    plugins = {p.get('filename') for p in root.iter('plugin')}
    assert 'gz-sim-contact-system' not in plugins
    # Still the same enclosure: its walls, and the system that renders.
    assert 'gz-sim-sensors-system' in plugins
    assert any(m.get('name') == 'enclosure' for m in root.iter('model'))


def test_the_world_is_lit_so_block_code_can_make_it_dark(world):
    # D-050: almost no ambient light, and a fill light beside the sun, so
    # turning the two lights down makes a night.
    root = ET.fromstring(world)
    scene = root.find('.//world/scene')
    ambient = [float(v) for v in scene.find('ambient').text.split()]
    assert ambient[:3] == [twin.TWIN_AMBIENT] * 3
    lights = {light.get('name'): light for light in root.iter('light')}
    assert set(lights) == {'sun', 'fill'}
    fill = lights['fill']
    assert [float(v) for v in fill.find('diffuse').text.split()][:3] == [twin.FILL_LEVEL] * 3
    assert tuple(float(v) for v in fill.find('direction').text.split()) == twin.FILL_DIRECTION
    # sim_scenes' day is these two lights as the world has them.
    sun = lights['sun']
    day_sun, day_fill = ss.LIGHTS['day']
    assert tuple(float(v) for v in sun.find('diffuse').text.split()[:3]) == day_sun
    assert day_fill == (twin.FILL_LEVEL,) * 3
    assert tuple(float(v) for v in sun.find('direction').text.split()) == ss.SUN_DIRECTION
    assert ss.FILL_DIRECTION == twin.FILL_DIRECTION


def test_a_world_that_changed_shape_is_refused():
    with pytest.raises(ValueError):
        twin.twin_world('<sdf><world name="w"></world></sdf>')


def test_cmake_builds_and_installs_the_twin_world_and_scripts():
    text = CMAKE.read_text(encoding='utf-8')
    assert 'arm_world_twin.sdf' in text
    assert 'scripts/twin_description.py' in text
    assert 'scripts/twin_follower.py' in text


# --- what the twin puts on the ROS graph ----------------------------------------

def _bridged(text):
    return re.findall(r'ros_topic_name="([^"]+)"', text)


def test_the_twin_never_bridges_a_clock():
    """A /clock from the twin would put the arm view on sim time with the
    real arm - /clock is how the station decides it is on a simulator."""
    text = LAUNCH.read_text(encoding='utf-8')
    assert '/clock' not in _bridged(text)
    assert 'gz.msgs.Clock' not in text


# The simulated lidar's topic (D-054): its own, never the real lidar's.
SIM_SCAN_TOPIC = '/lidar/sim/scan'


def test_the_twin_bridges_only_simulation_views_and_its_lidar(simulation_views):
    topics = _bridged(LAUNCH.read_text(encoding='utf-8'))
    assert topics, 'no bridged topics found - has the launch file changed?'
    expected = {f'/cameras/{c}/{t}' for c in simulation_views
                for t in ('image_raw', 'camera_info')}
    assert set(topics) == expected | {SIM_SCAN_TOPIC}


def test_the_twin_neither_renders_nor_bridges_a_drawing(robot, simulation_drawings):
    """sim_radar and sim_sound_finder have one publisher, object_radar (D-064)."""
    assert {'sim_radar', 'sim_sound_finder'} <= simulation_drawings
    sensors = {s.get('name') for s in robot.iter('sensor')}
    assert not simulation_drawings & sensors
    bridged = _bridged(LAUNCH.read_text(encoding='utf-8'))
    assert not [t for t in bridged
                if any(t.startswith(f'/cameras/{c}/') for c in simulation_drawings)]


def test_the_twin_never_publishes_the_real_lidars_topic():
    """The twin shares the station's graph with the real lidar: a second
    /lidar/scan would build one cloud out of two rooms (D-054)."""
    assert '/lidar/scan' not in _bridged(LAUNCH.read_text(encoding='utf-8'))


def _lidar_sensor(root):
    found = [g for g in root.findall('gazebo')
             if g.find('sensor') is not None
             and g.find('sensor').get('type') == 'gpu_lidar']
    return found


def test_a_lidar_twin_carries_a_simulated_lidar_on_lidar_link():
    root = ET.fromstring(twin.twin_urdf(sim_urdf(
        end_effector='none', lidar_mount='rplidar_c1')))
    found = _lidar_sensor(root)
    assert len(found) == 1, len(found)
    gazebo = found[0]
    assert gazebo.get('reference') == 'lidar_link'
    sensor = gazebo.find('sensor')
    assert sensor.findtext('topic') == SIM_SCAN_TOPIC.lstrip('/')
    assert int(sensor.findtext('lidar/scan/horizontal/samples')) == 360
    # Lumped, lidar_link would be gone and the sensor never made, silently.
    kept = {g.get('reference') for g in root.findall('gazebo')
            if g.findtext('preserveFixedJoint') == 'true'}
    assert {'lidar_mount_joint', 'lidar_scan_joint'} <= kept


def test_a_twin_without_the_lidar_has_no_lidar_sensor(robot):
    assert _lidar_sensor(robot) == []


def _in_link6(urdf, link):
    """`link`'s pose in link6, through the fixed joints between them (4x4)."""
    import numpy as np
    joints = {j.find('child').get('link'): j
              for j in ET.fromstring(urdf).findall('joint')}
    pose = np.eye(4)
    while link != 'link6':
        joint = joints[link]
        assert joint.get('type') == 'fixed', joint.get('name')
        origin = joint.find('origin')
        attrs = origin.attrib if origin is not None else {}
        x, y, z = (float(v) for v in attrs.get('xyz', '0 0 0').split())
        r, p, w = (float(v) for v in attrs.get('rpy', '0 0 0').split())
        cr, sr, cp, sp = np.cos(r), np.sin(r), np.cos(p), np.sin(p)
        cw, sw = np.cos(w), np.sin(w)
        step = np.eye(4)
        step[:3, :3] = [[cw * cp, cw * sp * sr - sw * cr, cw * sp * cr + sw * sr],
                        [sw * cp, sw * sp * sr + cw * cr, sw * sp * cr - cw * sr],
                        [-sp, cp * sr, cp * cr]]
        step[:3, 3] = (x, y, z)
        pose = step @ pose
        link = joint.find('parent').get('link')
    return pose


# Each tool as the station draws it (scripts/arm_stack.sh's tool_args, the
# real plate) and as the twin does (arm_station's TWIN_TOOL_ARGS, the same
# plate since 2026-11-28; the sim bracket before).
TWIN_TOOLS = [
    ({'end_effector': 'flexible_gripper'}, ('gripper_base', 'tcp')),
    ({'end_effector': 'none', 'lidar_mount': 'rplidar_c1'},
     ('lidar_body', 'lidar_link')),
    ({'end_effector': 'none', 'magnet_mount': 'adafruit_3872'},
     ('magnet_body', 'tcp')),
]


@pytest.mark.parametrize('tool, links', TWIN_TOOLS,
                         ids=[t[0].get('lidar_mount', t[0].get('magnet_mount',
                              t[0]['end_effector'])) for t in TWIN_TOOLS])
def test_the_twins_tool_is_turned_as_the_station_draws_it(tool, links):
    """
    The twin's tool is where the station's is, turned as it is.

    The station's arm has no bracket; the twin wears one only for its wrist
    view, and the bracket's tool_flange is turned half a turn on link6.
    Every tool's turn is measured on link6 of the real arm, so on the bracket
    it has to go on less that half turn. The flexible gripper has done so
    since 2026-10-20. The lidar and the magnet did not, and the twin's lidar
    scanned turned 180 deg from where the station placed its scans: on the
    station, 2026-11-02, 48% of the simulated returns landed outside the
    enclosure (docs/lidar.md s15).

    Since 2026-11-28 both wear the operator's printed plate, so the tool is
    where the station's is, not the bracket's plate further out. On the sim
    bracket, which a twin can still be asked for, it is out by that plate
    less the printed plate's pin seat for a gripper, or the whole plate for
    the lidar and the magnet; that is held too.
    """
    import numpy as np
    station = xacro.process_file(str(URDF), mappings={
        'camera_mount': 'none', 'wrist_camera': 'arducam_flange',
        **tool}).toxml()
    plate = yaml.safe_load((SRC / 'arm_description' / 'config' / 'camera_mounts'
                            / 'arducam_wrist.yaml').read_text(encoding='utf-8')
                           )['arducam_wrist']['plate_thickness']
    seat = yaml.safe_load((SRC / 'arm_description' / 'config' / 'camera_mounts'
                           / 'arducam_flange.yaml').read_text(encoding='utf-8')
                          )['arducam_flange']['tool_seat']
    on_bracket = plate - (seat if tool['end_effector'] != 'none' else 0.0)
    for twin_robot, out in (
            (twin.twin_urdf(sim_urdf(**tool)), 0.0),
            (twin.twin_urdf(sim_urdf(camera_mount='arducam_wrist', wrist_camera='none',
                                     **tool)), on_bracket)):
        for link in links:
            here, there = _in_link6(station, link), _in_link6(twin_robot, link)
            turn = here[:3, :3].T @ there[:3, :3]
            off = np.degrees(np.arctan2(turn[1, 0], turn[0, 0]))
            assert np.allclose(turn, np.eye(3), atol=1e-9), (
                f'{link}: the twin has it turned {off:.1f} deg from the station')
            assert np.allclose(there[:3, 3], here[:3, 3] + (0, 0, out),
                               atol=1e-9), (link, out, here[:3, 3], there[:3, 3])


def test_the_twin_bridges_lazily():
    text = LAUNCH.read_text(encoding='utf-8')
    assert text.count('lazy="True"') == len(_bridged(text))


def test_the_twin_has_a_partition_of_its_own():
    text = LAUNCH.read_text(encoding='utf-8')
    assert '<set_env name="GZ_PARTITION"' in text


# --- the follower -------------------------------------------------------------

def test_a_mimic_joint_follows_its_leader(robot):
    mimic_of = twin.mimics(robot)
    assert mimic_of, 'the gripper linkage should be mimic joints'
    joints = twin.movable_joints(robot)
    follower_joint, (leader, multiplier, offset) = next(iter(mimic_of.items()))
    out = follower.targets({leader: 0.4}, joints, mimic_of)
    assert out[leader] == 0.4
    assert out[follower_joint] == pytest.approx(multiplier * 0.4 + offset)


def test_a_joint_nobody_reported_is_left_where_it_is(robot):
    """Better held than snapped to zero - zero is through the ceiling."""
    out = follower.targets({'joint1': 0.5}, twin.movable_joints(robot),
                           twin.mimics(robot))
    assert out == {'joint1': 0.5}


def test_every_installed_program_is_executable():
    """A program installed without its x bit is not found, and its launch
    fails: on 2026-11-02 an edit written through a temporary file dropped
    twin_scene.py's, and the station retried the twin every 5 s, starting a
    Gazebo each time, until the machine crawled (docs/flashlight.md s9).
    With --symlink-install the installed file IS this one."""
    import os
    cmake = (PKG / 'CMakeLists.txt').read_text()
    block = re.search(r'install\(PROGRAMS(.*?)DESTINATION', cmake, re.S)
    assert block, 'CMakeLists.txt has lost its install(PROGRAMS ...)'
    programs = block.group(1).split()
    assert 'scripts/twin_scene.py' in programs, programs
    stuck = [name for name in programs if not os.access(PKG / name, os.X_OK)]
    assert not stuck, stuck


def test_the_twins_scene_is_told_when_the_tool_is_the_magnet():
    """twin_scene picks blocks up with the magnet (D-057) only if the launch
    passes the twin's magnet mount on, as it passes the end effector."""
    root = ET.parse(LAUNCH).getroot()
    scene = next(n for n in root.iter('node') if n.get('exec') == 'twin_scene.py')
    params = {p.get('name'): p.get('value') for p in scene.iter('param')}
    assert params['magnet_mount'] == '$(var magnet_mount)'
    assert params['end_effector'] == '$(var end_effector)'
    text = (SCRIPTS / 'twin_scene.py').read_text()
    assert "declare_parameter('magnet_mount', 'none')" in text


def test_no_twin_scene_method_is_hidden_by_an_attribute():
    """A method named like an attribute the node sets is never called: the
    attribute wins. `_gz`, a helper beside the Gazebo node `self._gz`, broke
    every edit and then the node's tick (2026-10-29)."""
    import ast
    tree = ast.parse((SCRIPTS / 'twin_scene.py').read_text())
    node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'TwinScene')
    methods = {f.name for f in node.body if isinstance(f, ast.FunctionDef)}
    attributes = {t.attr for n in ast.walk(node) if isinstance(n, ast.Assign)
                  for t in n.targets
                  if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
                  and t.value.id == 'self'}
    assert not methods & attributes, methods & attributes


# --- the spotlight follows the station's flashlight slider (D-056) ---------

ts = _load('twin_scene')


class Beam:
    """A TwinScene with only the spotlight's parts: its real methods, and
    Gazebo's put up, dim and take away recorded instead of sent."""

    _show_beam = ts.TwinScene._show_beam
    _on_flashlight_level = ts.TwinScene._on_flashlight_level
    _on_scene = ts.TwinScene._on_scene

    def __init__(self):
        self._flashlight = False
        self._slider_level = 0.0
        self._beam_wanted = 0.0
        self._beam_shown = 0.0
        self._beam_next_try = 0.0
        self._wanted = ''
        self._next_try = 0.0
        self.calls = []

    def _set_flashlight(self, on, level=1.0):
        self.calls.append(('put up', level) if on else ('take away',))
        self._flashlight = on
        return True

    def _dim_flashlight(self, level):
        self.calls.append(('dim', level))
        return True

    def slide(self, level):
        from std_msgs.msg import Float32
        self._on_flashlight_level(Float32(data=level))


def test_the_slider_puts_the_spotlight_up_dims_it_and_takes_it_away():
    beam = Beam()
    beam.slide(0.4)
    beam._show_beam(0.0)
    beam.slide(0.6)
    beam._show_beam(1.0)
    beam.slide(0.0)
    beam._show_beam(2.0)
    assert beam.calls == [('put up', pytest.approx(0.4)), ('dim', pytest.approx(0.6)),
                          ('take away',)]


def test_a_dragged_slider_is_followed_a_few_times_a_second_to_where_it_stops():
    beam = Beam()
    beam.slide(0.2)
    beam._show_beam(0.0)
    for i, level in enumerate((0.3, 0.4, 0.5, 0.6)):
        beam.slide(level)
        beam._show_beam(0.01 * (i + 1))      # all inside BEAM_EVERY_S
    beam._show_beam(ts.BEAM_EVERY_S)
    assert beam.calls == [('put up', pytest.approx(0.2)), ('dim', pytest.approx(0.6))]


def test_another_mission_gives_the_spotlight_back_to_the_slider():
    """Block code's on is full; leaving its mission goes back to the slider."""
    from std_msgs.msg import String
    beam = Beam()
    beam.slide(0.3)
    beam._beam_wanted = 1.0                  # what block code's on sets
    beam._show_beam(0.0)
    beam._on_scene(String(data='another_mission'))
    beam._show_beam(1.0)
    assert beam.calls == [('put up', 1.0), ('dim', pytest.approx(0.3))]


def test_the_spotlight_is_dimmed_as_the_light_it_was_put_up_as():
    """light_config replaces the whole light, so what twin_scene sends must
    be the spawned SDF's light at the new level, its name and shape too."""
    from gz.msgs10.light_pb2 import Light
    sent = []

    class Stand:
        _msgs = {'Light': Light, 'Boolean': None}

        def _request(self, service, message, request_type, response_type):
            sent.append((service, message))
            return True

    assert ts.TwinScene._dim_flashlight(Stand(), 0.5)
    service, light = sent[0]
    assert service == 'light_config'
    sdf = ET.fromstring(ts.sim_scenes.flashlight_sdf('m', 0.5)).find('model/link/light')

    def numbers(element):
        return [float(v) for v in element.text.split()]

    assert light.name == sdf.get('name')
    assert light.type == Light.SPOT and sdf.get('type') == 'spot'
    assert light.cast_shadows == (sdf.find('cast_shadows').text == 'true')
    assert [light.diffuse.r, light.diffuse.g, light.diffuse.b,
            light.diffuse.a] == pytest.approx(numbers(sdf.find('diffuse')))
    assert [light.specular.r, light.specular.g, light.specular.b,
            light.specular.a] == pytest.approx(numbers(sdf.find('specular')))
    assert [light.direction.x, light.direction.y,
            light.direction.z] == pytest.approx(numbers(sdf.find('direction')))
    att, spot = sdf.find('attenuation'), sdf.find('spot')
    assert [light.range, light.attenuation_constant, light.attenuation_linear,
            light.attenuation_quadratic] == pytest.approx(
        [float(att.find(k).text) for k in ('range', 'constant', 'linear', 'quadratic')])
    assert [light.spot_inner_angle, light.spot_outer_angle,
            light.spot_falloff] == pytest.approx(
        [float(spot.find(k).text) for k in ('inner_angle', 'outer_angle', 'falloff')])
    assert light.intensity == pytest.approx(float(sdf.find('intensity').text))
