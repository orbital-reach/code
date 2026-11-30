"""
Every object in scene_objects.yaml can actually be reached and gripped.

The objects exist to be reached for, so the numbers that make that possible
are checked here rather than trusted: a block too short sits below the tcp's
floor, one too wide will not fit between the jaws, one outside the teleop
bounds can be seen but never got over. None of those fail loudly in the sim -
the object just sits there, forever out of reach.

Also that the RViz markers draw the same objects Gazebo simulates, in the
place Gazebo actually has them.

Pure YAML, xacro and arithmetic: no Gazebo, no ROS graph.
"""
import importlib.util
import math
import pathlib
import xml.etree.ElementTree as ET

import pytest
import xacro
import yaml

PKG = pathlib.Path(__file__).resolve().parents[1]
SRC = PKG.parent
SCENE = yaml.safe_load((PKG / 'config' / 'scene_objects.yaml').read_text())[
    'scene_objects']
# enclosure.yaml lives in arm_description - it describes a physical box the
# real arm stands in too, not just a simulated one.
ENCLOSURE = yaml.safe_load(
    (SRC / 'arm_description' / 'config' / 'enclosure.yaml').read_text())
INTERIOR_MIN = ENCLOSURE['enclosure']['ros__parameters']['interior_min']
INTERIOR_MAX = ENCLOSURE['enclosure']['ros__parameters']['interior_max']
EE_MIN = ENCLOSURE['cartesian_teleop']['ros__parameters']['ee_bounds_min']
EE_MAX = ENCLOSURE['cartesian_teleop']['ros__parameters']['ee_bounds_max']
# The floor the objects stand on, base_link (0.070 since 2026-11-30).
FLOOR = INTERIOR_MIN[2]

# PUBLISHED clamp range of the Elephant Robotics adaptive gripper, 20-45 mm.
JAW_RANGE = (0.020, 0.045)

# The pads span roughly +/-13 mm about the tcp (adaptive_gripper.yaml: pads
# z 94.5..120.5 mm, tcp 107.5 mm). With the tcp held 50 mm off the floor, an
# object has to reach at least this far up for the pads to get a grip on it.
PAD_HALF_SPAN = 0.013

# Keep clear of the arm's own base and of the walls.
BASE_CLEARANCE = 0.12
WALL_CLEARANCE = 0.02

OBJECTS = SCENE['objects']
IDS = [o['name'] for o in OBJECTS]

_spec = importlib.util.spec_from_file_location(
    'scene_object_markers', PKG / 'scripts' / 'scene_object_markers.py')
markers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(markers)


def _generated_sdf():
    doc = xacro.process_file(
        str(PKG / 'models' / 'scene_objects.sdf.xacro'),
        mappings={'scene_config': str(PKG / 'config' / 'scene_objects.yaml'),
                  'enclosure_config': str(SRC / 'arm_description' / 'config'
                                          / 'enclosure.yaml')})
    return ET.fromstring(doc.toxml()).find('model')


def _footprint_radius(o):
    if o['shape'] == 'box':
        return math.hypot(o['size'][0], o['size'][1]) / 2.0
    return o['radius']


def _height(o):
    return o['size'][2] if o['shape'] == 'box' else o['length']


def _grip_width(o):
    """Narrowest way across - the way the jaws would close on it."""
    if o['shape'] == 'box':
        return min(o['size'][0], o['size'][1])
    return 2.0 * o['radius']


def test_there_is_something_to_look_at():
    assert OBJECTS, 'scene_objects.yaml lists no objects'
    assert len(set(IDS)) == len(IDS), 'object names must be unique: %s' % IDS


@pytest.mark.parametrize('o', OBJECTS, ids=IDS)
def test_the_object_fits_between_the_jaws(o):
    w = _grip_width(o)
    assert JAW_RANGE[0] <= w <= JAW_RANGE[1], (
        '%s is %.1f mm across; the jaws clamp %.0f-%.0f mm' %
        (o['name'], w * 1000, JAW_RANGE[0] * 1000, JAW_RANGE[1] * 1000))


@pytest.mark.parametrize('o', OBJECTS, ids=IDS)
def test_the_object_is_tall_enough_to_grip_above_the_tcp_floor(o):
    need = EE_MIN[2] - FLOOR + PAD_HALF_SPAN
    values = (o['name'], _height(o) * 1000, EE_MIN[2] * 1000, need * 1000)
    assert _height(o) >= need, (
        '%s is %.0f mm tall; the tcp stops %.0f mm off the floor, so it needs '
        'at least %.0f mm' % values)


@pytest.mark.parametrize('o', OBJECTS, ids=IDS)
def test_the_tcp_can_get_over_the_object(o):
    x, y = o['xy']
    assert EE_MIN[0] <= x <= EE_MAX[0] and EE_MIN[1] <= y <= EE_MAX[1], (
        '%s at (%.2f, %.2f) is outside the teleop x/y bounds' % (o['name'], x, y))


@pytest.mark.parametrize('o', OBJECTS, ids=IDS)
def test_the_object_is_inside_the_enclosure_and_clear_of_the_walls(o):
    x, y = o['xy']
    r = _footprint_radius(o) + WALL_CLEARANCE
    assert INTERIOR_MIN[0] + r <= x <= INTERIOR_MAX[0] - r
    assert INTERIOR_MIN[1] + r <= y <= INTERIOR_MAX[1] - r
    assert _height(o) < INTERIOR_MAX[2] - INTERIOR_MIN[2]


@pytest.mark.parametrize('o', OBJECTS, ids=IDS)
def test_the_object_is_clear_of_the_arm_base(o):
    assert math.hypot(*o['xy']) >= BASE_CLEARANCE, (
        '%s is %.0f mm from the base axis' %
        (o['name'], math.hypot(*o['xy']) * 1000))


def test_no_two_objects_overlap():
    for i, a in enumerate(OBJECTS):
        for b in OBJECTS[i + 1:]:
            gap = (math.dist(a['xy'], b['xy'])
                   - _footprint_radius(a) - _footprint_radius(b))
            assert gap > 0.01, '%s and %s are %.0f mm apart' % (
                a['name'], b['name'], gap * 1000)


def test_the_generated_model_has_every_object_resting_on_the_floor(tmp_path):
    """
    Build the real SDF the launch file spawns, and read it back.

    One nested model per YAML entry, under a single root - create spawns only
    one root model - and each sitting at its half-height, not buried in the
    floor or hovering above it.
    """
    root = _generated_sdf()
    assert root.get('name') == 'scene_objects'
    nested = {m.get('name'): m for m in root.findall('model')}
    assert list(nested) == IDS

    for o in OBJECTS:
        pose = [float(v) for v in nested[o['name']].find('pose').text.split()]
        assert pose[0:2] == pytest.approx(o['xy'])
        assert pose[2] == pytest.approx(FLOOR + _height(o) / 2.0, abs=0.001)
        assert nested[o['name']].find('link/inertial/mass') is not None


# ------------------------------------------------------------ the RViz markers

def test_gazebo_publishes_the_nested_object_poses_the_markers_need():
    """
    Without this plugin config the markers never appear, and nothing errors.

    PosePublisher publishes links by default and nested models not at all; the
    markers need the nested models, as one Pose_V message.
    """
    plugin = _generated_sdf().find('plugin')
    assert plugin is not None and 'pose-publisher' in plugin.get('filename')
    assert plugin.find('publish_nested_model_pose').text == 'true'
    assert plugin.find('publish_link_pose').text == 'false'
    assert plugin.find('use_pose_vector_msg').text == 'true'


@pytest.mark.parametrize('o', OBJECTS, ids=IDS)
def test_the_marker_is_the_shape_gazebo_simulates(o):
    """Marker type and size agree with the generated SDF's collision geometry."""
    model = {m.get('name'): m for m in _generated_sdf().findall('model')}[o['name']]
    geom = model.find('link/collision/geometry')
    kind, scale = markers.marker_shape(o)

    if o['shape'] == 'box':
        assert kind == markers.Marker.CUBE
        size = [float(v) for v in geom.find('box/size').text.split()]
        assert scale == pytest.approx(size)
    else:
        assert kind == markers.Marker.CYLINDER
        r = float(geom.find('cylinder/radius').text)
        h = float(geom.find('cylinder/length').text)
        assert scale == pytest.approx((2 * r, 2 * r, h))


def _pose(x, y, z, qx=0.0, qy=0.0, qz=0.0, qw=1.0):
    return ((x, y, z), (qx, qy, qz, qw))


def test_a_knocked_block_is_drawn_where_it_went_not_where_it_started():
    """
    Replays what Gazebo actually published after red_block was knocked over.

    MEASURED 2026-09-16, bridged exactly as below: a ball knocked red_block
    115 mm along -y. The root model has no link of its own and moves with its
    first nested model, so the RELATIVE poses said red_block had not moved and
    the other two had jumped +115 mm. The world poses must say the opposite.
    """
    world = markers.world_poses([
        ('arm_world', 'scene_objects', _pose(0.0, -0.115, -0.0005)),
        ('scene_objects', 'scene_objects/red_block',
         _pose(0.23, -0.17, 0.0355)),
        ('scene_objects', 'scene_objects/blue_cylinder',
         _pose(0.23, 0.4386, 0.0155, qx=-0.7071068, qw=0.7071068)),
        ('scene_objects', 'scene_objects/green_block',
         _pose(0.12, 0.315, 0.0355, qz=0.2955202, qw=0.9553365)),
    ])

    red = world[markers.object_frame('red_block')]
    green = world[markers.object_frame('green_block')]
    blue = world[markers.object_frame('blue_cylinder')]
    assert red[0] == pytest.approx((0.23, -0.285, 0.035), abs=1e-6)
    assert green[0] == pytest.approx((0.12, 0.20, 0.035), abs=1e-6)
    assert blue[0] == pytest.approx((0.23, 0.3236, 0.015), abs=1e-6)
    # Orientation passes through an unrotated root untouched: blue still lies
    # on its side, green keeps its yaw.
    assert blue[1] == pytest.approx((-0.7071068, 0, 0, 0.7071068), abs=1e-6)
    assert green[1] == pytest.approx((0, 0, 0.2955202, 0.9553365), abs=1e-6)


def test_a_rotated_root_rotates_its_children_positions_and_orientations():
    """
    Composing carries rotation through, not just offsets.

    If the first object tips over, the root tips with it.
    """
    half = math.sqrt(0.5)
    world = markers.world_poses([
        ('arm_world', 'scene_objects', _pose(1.0, 0.0, 0.0, qz=half, qw=half)),
        ('scene_objects', 'scene_objects/a', _pose(0.1, 0.0, 0.0)),
    ])
    pos, quat = world['scene_objects/a']
    assert pos == pytest.approx((1.0, 0.1, 0.0), abs=1e-12)
    assert quat == pytest.approx((0, 0, half, half), abs=1e-12)


def test_every_yaml_object_arrives_under_the_frame_the_markers_look_for():
    """
    Frame names match what the bridge actually emits.

    The bridge turns Gazebo's scoped name scene_objects::red_block into the
    frame scene_objects/red_block. Measured on the live bridge, 2026-09-16.
    """
    assert markers.object_frame('red_block') == 'scene_objects/red_block'
    root = _generated_sdf()
    assert root.get('name') == markers.ROOT
