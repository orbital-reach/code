"""
The enclosure cameras: that they exist, where they point, and who agrees.

arducam_static_macro.xacro places cameras the station will show, and three
separate files have to agree about them before a single tile lights up:

  - cameras.yaml says WHICH cameras exist. It is the single source of truth
    and neither the URDF nor the launch file may re-decide it.
  - arm.urdf.xacro says where each one is bolted and which way it looks.
  - sim.launch.xml bridges each one out of Gazebo, written longhand because
    XML launch cannot iterate.

A camera missing from any one of the three fails in the same way - a tile that
sits on STANDBY forever - and the three failures are indistinguishable from the
GUI. So this file holds them against each other rather than against a comment.

It also pins the REP-103 optical rotation against the WRIST macro's copy of it.
The two are written out separately on purpose (an enclosure camera wants none
of the wrist bracket's geometry), and that duplication is only safe if
something checks it: getting the rotation wrong is a silent 90-degree error in
anything projecting a pixel into 3D, not a crash.

Nothing here starts Gazebo. The xacro is expanded in-process and the result is
parsed as XML.
"""
import pathlib
import re
import xml.etree.ElementTree as ET

import pytest

import xacro

import yaml

SRC = pathlib.Path(__file__).resolve().parents[2]
DESCRIPTION = SRC / 'arm_description'
URDF = DESCRIPTION / 'urdf' / 'arm.urdf.xacro'
REGISTRY = DESCRIPTION / 'config' / 'cameras' / 'cameras.yaml'
ENCLOSURE = DESCRIPTION / 'config' / 'enclosure.yaml'
WRIST_MACRO = DESCRIPTION / 'urdf' / 'camera_mounts' / 'arducam_wrist_macro.xacro'
STATIC_MACRO = DESCRIPTION / 'urdf' / 'camera_mounts' / 'arducam_static_macro.xacro'
SIM_LAUNCH = SRC / 'arm_gazebo' / 'launch' / 'sim.launch.xml'

GZ_PLUGIN = 'gz_ros2_control/GazeboSimSystem'

# The wrist camera is a camera_mount, not an enclosure camera: it rides on
# link6 and has its own macro and its own geometry. It is excluded here rather
# than in cameras.yaml because the registry is about what the STATION shows,
# and the station does not care what a camera is bolted to.
#
# sim_wrist is the same kind of thing: a simulation view that rides on the
# wrist camera's link, so it has its own tests at the bottom of this file.
NOT_AN_ENCLOSURE_CAMERA = ('wrist', 'sim_wrist')

# The one camera outside the box on purpose: sim_overhead looks down through
# the translucent ceiling, from high enough to see all of it. Its own test is
# test_the_overhead_view_looks_through_a_ceiling_it_can_see_through.
LOOKS_THROUGH_THE_CEILING = ('sim_overhead',)

# Plain assertions, never pytest.skip - a wrong parents[N] that skipped would
# stand the whole file down silently, which has happened in this repo before.
for path in (URDF, REGISTRY, ENCLOSURE, WRIST_MACRO, STATIC_MACRO, SIM_LAUNCH):
    assert path.is_file(), f'not found: {path}'


def build(**mappings):
    """Expand arm.urdf.xacro and return the parsed root element."""
    mappings = {key: str(value) for key, value in mappings.items()}
    doc = xacro.process_file(str(URDF), mappings=mappings)
    return ET.fromstring(doc.toprettyxml())


@pytest.fixture(scope='module')
def sim_robot():
    return build(hardware_plugin=GZ_PLUGIN, sim_cameras='enclosure')


@pytest.fixture(scope='module')
def expected_ids():
    """Every `source: sim` camera the enclosure is responsible for."""
    data = yaml.safe_load(REGISTRY.read_text(encoding='utf-8'))
    return [entry['id'] for entry in data['cameras']
            if entry.get('source') == 'sim'
            and entry['id'] not in NOT_AN_ENCLOSURE_CAMERA]


def sensors(root):
    """{sensor name: element} for every camera sensor in the description."""
    return {sensor.get('name'): sensor
            for sensor in root.iter('sensor')
            if sensor.get('type') == 'camera'}


def link_names(root):
    return {link.get('name') for link in root.iter('link')}


# --- the three files agree ---------------------------------------------------

def test_every_sim_camera_in_the_registry_is_built(sim_robot, expected_ids):
    """
    The registry decides which cameras exist; the URDF must follow.

    A camera added to cameras.yaml as `source: sim` and never placed here
    would show STANDBY forever with nothing anywhere saying why.
    """
    built = sensors(sim_robot)
    for camera_id in expected_ids:
        assert camera_id in built, (
            f'cameras.yaml declares {camera_id} as a sim camera, but '
            'arm.urdf.xacro does not place it')


def test_no_camera_is_built_that_the_registry_does_not_declare(sim_robot,
                                                               expected_ids):
    """
    Nothing is built that the registry does not declare.

    The other direction: a camera nothing is listening for is wasted render
    time, and its topic would confuse anyone reading the graph.
    """
    built = set(sensors(sim_robot)) - {'wrist_camera'}
    assert built == set(expected_ids)


def test_there_are_sim_cameras_to_check(expected_ids):
    """
    Guard against the two agreement tests passing on empty sets.

    Two empty collections are equal, so without this the pair above would
    stay green if every camera left the registry.
    """
    assert expected_ids


def test_every_camera_is_bridged_out_of_gazebo(expected_ids):
    """
    Every camera has a bridge, because XML launch cannot iterate.

    The longhand list in sim.launch.xml is only safe if something checks it against the registry -
    an unbridged camera renders in Gazebo and never reaches ROS, which looks
    exactly like a camera that is not rendering at all.
    """
    launch = SIM_LAUNCH.read_text(encoding='utf-8')
    for camera_id in expected_ids:
        assert f'/cameras/{camera_id}/image_raw' in launch, (
            f'{camera_id} has no bridge in sim.launch.xml')
        assert f'/cameras/{camera_id}/camera_info' in launch, (
            f'{camera_id} has no camera_info bridge in sim.launch.xml')


def test_each_bridge_has_its_own_node_name():
    """Two nodes with one name both start, and the graph then has two."""
    names = re.findall(r'bridge_name"\s+value="([^"]+)"', SIM_LAUNCH.read_text(
        encoding='utf-8'))
    assert names, 'no bridge_name values found - has the include changed?'
    assert len(names) == len(set(names)), f'duplicate bridge names: {names}'


# --- the topic contract ------------------------------------------------------

def test_the_topics_follow_the_contract(sim_robot, expected_ids):
    """docs/station-contracts.md section 5, which the station subscribes by."""
    built = sensors(sim_robot)
    for camera_id in expected_ids:
        sensor = built[camera_id]
        assert sensor.find('topic').text == f'cameras/{camera_id}/image_raw'
        camera = sensor.find('camera')
        assert (camera.find('camera_info_topic').text
                == f'cameras/{camera_id}/camera_info')


def test_each_camera_stamps_its_own_optical_frame(sim_robot, expected_ids):
    """
    Each camera stamps its own optical frame.

    Anything projecting a pixel into 3D needs this, and a wrong one is a
    silent 90-degree error rather than a crash.
    """
    built = sensors(sim_robot)
    for camera_id in expected_ids:
        optical = built[camera_id].find('camera').find('optical_frame_id')
        assert optical.text == f'{camera_id}_optical_frame'


def test_each_camera_has_its_links(sim_robot, expected_ids):
    links = link_names(sim_robot)
    for camera_id in expected_ids:
        assert f'{camera_id}_camera_link' in links
        assert f'{camera_id}_optical_frame' in links


def test_cameras_render_only_while_watched(sim_robot, expected_ids):
    """
    always_on must be 0.

    Three cameras rendering into nowhere costs the sim's real-time factor for
    the whole session, and Gazebo renders on the CPU here unless gpu_render is
    set. The consequence to remember: the topic is advertised but no frames
    flow until something subscribes.
    """
    built = sensors(sim_robot)
    for camera_id in expected_ids:
        assert built[camera_id].find('always_on').text == '0'


# --- the rotation the two macros share ---------------------------------------

def test_the_optical_rotation_matches_the_wrist_macro():
    """
    The REP-103 rotation is written out in both macros, and must agree.

    They are separate macros on purpose - an enclosure camera wants none of
    the wrist bracket's geometry - but this one piece is not a design choice
    and must never be "tuned" in one place only.
    """
    pattern = r'rpy="\$\{-pi/2\}\s+0\s+\$\{-pi/2\}"'
    wrist = re.search(pattern, WRIST_MACRO.read_text(encoding='utf-8'))
    static = re.search(pattern, STATIC_MACRO.read_text(encoding='utf-8'))
    assert wrist, 'the wrist macro no longer carries the REP-103 rotation'
    assert static, 'the static macro no longer carries the REP-103 rotation'


# --- where the cameras actually are ------------------------------------------

def test_every_camera_is_inside_the_enclosure(sim_robot, expected_ids):
    """
    A camera in a wall sees the wall.

    Both the poses and the box are in base_link, so this is a direct
    comparison rather than a transform - see the FRAME note in enclosure.yaml.
    """
    enclosure = yaml.safe_load(ENCLOSURE.read_text(
        encoding='utf-8'))['enclosure']['ros__parameters']
    low = enclosure['interior_min']
    high = enclosure['interior_max']

    joints = {joint.get('name'): joint for joint in sim_robot.iter('joint')}
    for camera_id in expected_ids:
        if camera_id in LOOKS_THROUGH_THE_CEILING:
            continue
        joint = joints[f'{camera_id}_camera_joint']
        assert joint.find('parent').get('link') == 'base_link'
        xyz = [float(value)
               for value in joint.find('origin').get('xyz').split()]
        for axis, value in enumerate(xyz):
            assert low[axis] <= value <= high[axis], (
                f'{camera_id} sits at {xyz}, outside the enclosure interior '
                f'{low}..{high} on axis {axis}')


# --- the default stays conservative ------------------------------------------

def test_the_default_description_has_no_enclosure_cameras(expected_ids):
    """
    The default description carries no enclosure cameras.

    MoveIt builds this description with no xacro mappings at all, so whatever
    arm.urdf.xacro defaults to silently becomes MoveIt's robot,
    and it should not be planning around camera links that only exist in
    simulation. This is the guard that lets the sim launch default it ON.
    """
    links = link_names(build())
    for camera_id in expected_ids:
        assert f'{camera_id}_camera_link' not in links


def test_enclosure_cameras_without_gazebo_are_refused():
    """
    They are Gazebo sensors and nothing else.

    Outside the sim they would add links and inertia and render nothing, which
    is a confusing thing to hand MoveIt or a real arm - so the description
    refuses rather than building it quietly.
    """
    with pytest.raises(Exception):
        build(sim_cameras='enclosure')


def test_a_typo_is_refused():
    """
    A misspelt value is refused.

    It would otherwise build a robot with no cameras and no complaint, which
    looks exactly like a dead bridge.
    """
    with pytest.raises(Exception):
        build(hardware_plugin=GZ_PLUGIN, sim_cameras='enclosur')


# --- the wrist camera, which migrated late ----------------------------------

def test_the_wrist_camera_publishes_the_contract_topics():
    """
    The wrist camera is on /cameras/wrist/*, like every other camera.

    It published /wrist_camera/* until 2026-09-29, because its launch file
    predated cameras.yaml. While that lasted the station showed its tile as
    STANDBY however well the sim was running - the registry was listening on
    the contract name and nothing was ever going to arrive there.
    """
    robot = build(hardware_plugin=GZ_PLUGIN, camera_mount='arducam_wrist')
    wrist = sensors(robot)['wrist_camera']
    assert wrist.find('topic').text == 'cameras/wrist/image_raw'
    assert (wrist.find('camera').find('camera_info_topic').text
            == 'cameras/wrist/camera_info')


def test_the_wrist_camera_stamps_the_contract_frame():
    """
    The wrist camera's frame follows its id, like every other camera's.

    It stamped `camera_optical_frame` until 2026-09-29, where contracts
    section 5 says `<id>_optical_frame` - so it was the one camera whose
    frame could not be derived from its id, and the one whose camera_info
    disagreed with what registry.Camera.frame_id said would arrive. Nothing
    consumed frame_id at the time, which is exactly why it could sit there.
    """
    robot = build(hardware_plugin=GZ_PLUGIN, camera_mount='arducam_wrist')
    wrist = sensors(robot)['wrist_camera']
    assert (wrist.find('camera').find('optical_frame_id').text
            == 'wrist_optical_frame')
    assert 'wrist_optical_frame' in link_names(robot)
    assert 'camera_optical_frame' not in link_names(robot)


def test_the_wrist_bridge_carries_the_contract_topics():
    """
    The bridge's defaults are the wrist camera's topics.

    camera_bridge.launch.xml is included with no topic arguments for the
    wrist, so its defaults ARE the wrist camera's names - and they have to
    match the URDF exactly or frames are rendered and never reach ROS.
    """
    bridge = (SRC / 'arm_gazebo' / 'launch' / 'camera_bridge.launch.xml').read_text(
        encoding='utf-8')
    assert 'default="/cameras/wrist/image_raw"' in bridge
    assert 'default="/cameras/wrist/camera_info"' in bridge


def test_no_launch_file_still_names_the_old_wrist_topics():
    """
    Nothing anywhere subscribes to /wrist_camera/* any more.

    A leftover subscriber is the expensive kind of miss: it keeps working, on
    a topic nobody publishes, and shows an empty panel rather than an error.
    """
    stale = []
    for path in sorted(SRC.glob('*/launch/*.xml')):
        if '/wrist_camera/' in path.read_text(encoding='utf-8'):
            stale.append(path.name)
    rviz = SRC / 'arm_description' / 'rviz' / 'view_arm.rviz'
    if '/wrist_camera/' in rviz.read_text(encoding='utf-8'):
        stale.append(rviz.name)
    assert not stale, f'still naming the old wrist topics: {stale}'


# --- the simulation views (cameras.yaml `group: simulation`) ----------------

def _axis(rpy):
    """Where a camera link's +x points, in its parent - gz renders along it."""
    import math
    roll, pitch, yaw = rpy
    return (math.cos(yaw) * math.cos(pitch),
            math.sin(yaw) * math.cos(pitch),
            -math.sin(pitch))


@pytest.mark.parametrize('camera_id', ['sim_front_left', 'sim_front_right',
                                       'sim_back_left', 'sim_back_right',
                                       'sim_overhead'])
def test_each_simulation_view_is_aimed_at_the_arm(sim_robot, camera_id):
    """
    Each view's line of sight passes over the arm's base.

    A sign slip in a yaw is a camera staring into its own corner, which
    renders perfectly well and shows two walls - so the aim is checked by
    where it lands, not by the angles themselves. Followed down to 0.10 m
    above the base, the height the corners are aimed at.
    """
    joints = {joint.get('name'): joint for joint in sim_robot.iter('joint')}
    origin = joints[f'{camera_id}_camera_joint'].find('origin')
    x, y, z = (float(v) for v in origin.get('xyz').split())
    dx, dy, dz = _axis([float(v) for v in origin.get('rpy').split()])
    assert dz < 0, f'{camera_id} looks up'
    travel = (z - 0.10) / -dz
    landing = (x + dx * travel, y + dy * travel)
    assert abs(landing[0]) < 0.02 and abs(landing[1]) < 0.02, (
        f'{camera_id} is aimed at {landing}, not the arm at (0, 0)')


def test_the_corner_views_are_in_the_four_top_corners(sim_robot):
    joints = {joint.get('name'): joint for joint in sim_robot.iter('joint')}
    corners = set()
    for camera_id in ('sim_front_left', 'sim_front_right',
                      'sim_back_left', 'sim_back_right'):
        xyz = [float(v) for v in joints[f'{camera_id}_camera_joint']
               .find('origin').get('xyz').split()]
        corners.add((xyz[0] > 0, xyz[1] > 0))
        assert xyz[2] >= 0.40, f'{camera_id} is not up by the ceiling'
    assert len(corners) == 4, 'two corner views share a corner'


def test_front_left_is_front_and_left(sim_robot):
    """Front is +x (where `front` stands) and left is +y (REP-103)."""
    joints = {joint.get('name'): joint for joint in sim_robot.iter('joint')}
    x, y, _ = (float(v) for v in joints['sim_front_left_camera_joint']
               .find('origin').get('xyz').split())
    assert x > 0 and y > 0


@pytest.fixture(scope='module')
def robot_with_wrist():
    return build(hardware_plugin=GZ_PLUGIN, sim_cameras='enclosure',
                 camera_mount='arducam_wrist')


def test_the_sim_wrist_view_rides_with_the_wrist_camera(robot_with_wrist):
    """Same place, same lens - it is the wrist camera's view, in the sim."""
    joints = {joint.get('name'): joint for joint in robot_with_wrist.iter('joint')}
    joint = joints['sim_wrist_camera_joint']
    assert joint.find('parent').get('link') == 'wrist_camera_link'
    assert joint.find('origin').get('xyz') == '0 0 0'
    assert joint.find('origin').get('rpy') == '0 0 0'

    built = sensors(robot_with_wrist)
    ours, theirs = built['sim_wrist'].find('camera'), built['wrist_camera'].find('camera')
    for path in ('horizontal_fov', 'image/width', 'image/height', 'clip/near'):
        assert float(ours.find(path).text) == float(theirs.find(path).text), path


def test_the_sim_wrist_view_follows_the_contract(robot_with_wrist):
    sensor = sensors(robot_with_wrist)['sim_wrist']
    assert sensor.find('topic').text == 'cameras/sim_wrist/image_raw'
    assert (sensor.find('camera').find('optical_frame_id').text
            == 'sim_wrist_optical_frame')
    assert sensor.find('always_on').text == '0'


def test_no_wrist_camera_no_sim_wrist_view():
    """Nothing to ride on - and a dangling parent would fail the build."""
    robot = build(hardware_plugin=GZ_PLUGIN, sim_cameras='enclosure')
    assert 'sim_wrist' not in sensors(robot)
    assert 'sim_front_left' in sensors(robot)


def test_the_sim_wrist_view_is_bridged():
    launch = SIM_LAUNCH.read_text(encoding='utf-8')
    assert '/cameras/sim_wrist/image_raw' in launch
    assert '/cameras/sim_wrist/camera_info' in launch


def test_the_overhead_view_is_high_enough_and_sees_through_any_ceiling(sim_robot):
    """
    Over the base, 0.55 m up or more, and any ceiling under it translucent.

    It was at 0.42 m, where the upright arm filled the picture; 0.55 was
    chosen against 0.42, 0.44 and 0.65 (2026-09-30). That was above the old
    0.45 m ceiling, and an opaque ceiling would turn this view into a blue
    slab with no error anywhere, so while the camera is above the ceiling
    the alpha is part of what is asserted. Since 2026-11-10 the ceiling is
    higher (0.787 m since 2026-11-18, enclosure.yaml) and the camera under it.
    """
    enclosure = yaml.safe_load(ENCLOSURE.read_text(
        encoding='utf-8'))['enclosure']['ros__parameters']
    joints = {joint.get('name'): joint for joint in sim_robot.iter('joint')}
    joint = joints['sim_overhead_camera_joint']
    assert joint.find('parent').get('link') == 'base_link'
    x, y, z = (float(v) for v in joint.find('origin').get('xyz').split())
    assert z >= 0.55, 'so low that the upright arm fills the picture'
    assert abs(x) < 1e-9 and abs(y) < 1e-9, 'not straight over the base'
    ceiling_top = enclosure['interior_max'][2] + enclosure['wall_thickness']
    if z > ceiling_top and enclosure['include_ceiling']:
        assert enclosure['visual_rgba'][3] < 0.5, (
            'the ceiling is not see-through enough to look down through')
