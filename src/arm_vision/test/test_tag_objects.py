"""
The tag localiser (tag_objects.py): tags' things onto /objects.

The catalog's boxes and placements, the specs, the tracker's choice of
sighting, the gate on the arm's power, and one picture taken all the way:
drawn with a known cube under a known camera, found by the detector,
placed by this, and compared with the cube. No ROS graph: the node is
built bare, with TF stubbed.
"""
import json
import math

from conftest import CAMERA_K, load, picture, PKG
import cv2
import numpy as np
import pytest
import yaml

CAMERAS_YAML = PKG.parents[0] / 'arm_description' / 'config' / 'cameras' / 'cameras.yaml'
ENCLOSURE_YAML = PKG.parents[0] / 'arm_description' / 'config' / 'enclosure.yaml'
# The floor, base_link: 0.070 since 2026-11-30, where joint 1 begins.
FLOOR = yaml.safe_load(ENCLOSURE_YAML.read_text())['enclosure']['ros__parameters'][
    'interior_min'][2]
PLACES_YAML = PKG / 'config' / 'camera_places.yaml'


@pytest.fixture
def tags():
    return load('tags')


@pytest.fixture
def to():
    return load('tag_objects')


@pytest.fixture
def place():
    return load('placement')


def catalog_with(tags, **entry):
    data = {'dictionary': 'DICT_APRILTAG_36h11',
            'tags': [dict({'id': 7, 'size_mm': 20, 'role': 'object', 'name': 'thing'}, **entry)]}
    return tags.parse_catalog(data)


# --- the catalog ---------------------------------------------------------------

def test_the_test_cube_has_its_box(tags):
    cube = tags.load_catalog(PKG / 'config' / 'tags.yaml').get(501)
    assert cube.box_mm == (30.0, 30.0, 30.0) and cube.placement.face == 'top'


def test_a_box_and_where_the_tag_is_on_it_are_read_and_checked(tags):
    tag = catalog_with(tags, box_mm=[30, 40, 50], face='front', up='left',
                       offset_mm=[0, 5]).get(7)
    assert tag.box_mm == (30.0, 40.0, 50.0)
    assert (tag.placement.face, tag.placement.up, tag.placement.offset_mm) == (
        'front', 'left', (0, 5))
    for bad in ({'box_mm': [30, 40]}, {'face': 'lid'}, {'face': 'top', 'up': 'bottom'},
                {'box_mm': [30, 30, 30], 'offset_mm': [20, 0]}, {'offset_mm': 3}):
        with pytest.raises(tags.CatalogError):
            catalog_with(tags, **bad)


def write_object(folder, tag, **fields):
    d = folder / f'{tag:03d}-thing'
    d.mkdir(parents=True)
    data = dict({'tag': tag, 'name': 'Satellite', 'size_mm': 19.5}, **fields)
    (d / 'object.json').write_text(json.dumps(data))
    return d


def test_a_teachers_model_and_placement_come_with_their_object(tags, tmp_path):
    d = write_object(tmp_path, 12, model_file='model.stl', model_units='cm',
                     model_size_mm=[40, 30, 20], model_centre_mm=[0, 0, 10],
                     tag_face='left', tag_up='', tag_offset_mm=[0, 2])
    base = tags.load_catalog(PKG / 'config' / 'tags.yaml')
    catalog, problems = tags.with_objects(base, tmp_path)
    tag = catalog.get(12)
    assert problems == []
    assert tag.box_mm == (40.0, 30.0, 20.0) and tag.placement.face == 'left'
    assert tag.model_path == str(d / 'model.stl') and tag.model_units == 'cm'
    assert tag.model_centre_mm == (0.0, 0.0, 10.0)


def test_a_teachers_object_with_a_bad_placement_is_still_seen_not_placed(tags, tmp_path):
    write_object(tmp_path, 13, model_file='model.stl', model_size_mm=[30, 30, 30],
                 tag_face='top', tag_offset_mm=[40, 0])
    base = tags.load_catalog(PKG / 'config' / 'tags.yaml')
    catalog, problems = tags.with_objects(base, tmp_path)
    assert catalog.get(13).box_mm == () and len(problems) == 1, problems
    assert 'not placed' in problems[0]


# --- what a tag's thing is --------------------------------------------------------

def test_a_tag_with_a_box_is_an_object_and_one_without_a_flat_place(tags, to):
    cube = to.spec_for(tags.load_catalog(PKG / 'config' / 'tags.yaml').get(501))
    assert (cube.name, cube.kind, cube.shape) == ('tag_501', 'object', 'box')
    assert cube.box_m == pytest.approx((0.03, 0.03, 0.03))
    flat = to.spec_for(catalog_with(tags).get(7))
    assert flat.kind == 'place' and flat.box_m == pytest.approx((0.03, 0.03, 0.002))
    assert to.spec_for(tags.load_catalog(PKG / 'config' / 'tags.yaml').get(500)) is None


def test_a_model_is_drawn_as_its_mesh_in_its_own_units(tags, to, tmp_path):
    d = write_object(tmp_path, 12, model_file='model.stl', model_units='cm',
                     model_size_mm=[40, 30, 20], model_centre_mm=[0, 0, 10])
    catalog, _ = tags.with_objects(tags.load_catalog(PKG / 'config' / 'tags.yaml'), tmp_path)
    spec = to.spec_for(catalog.get(12))
    assert (spec.kind, spec.shape) == ('object', 'mesh')
    assert spec.mesh == (d / 'model.stl').resolve().as_uri()
    assert spec.mesh_scale == pytest.approx(0.01) and spec.mesh_centre == (0.0, 0.0, 1.0)


# --- choosing between sightings -----------------------------------------------------

def seen(to, tag_id=501, error=0.004, at=10.0, source='wrist', x=0.2):
    return to.Sighting(tag_id, source, np.eye(3), np.array([x, 0.0, 0.05]), error, at)


def test_a_closer_sighting_wins_and_a_vaguer_recent_one_does_not(to):
    tr = to.Tracker(fresh_s=0.5, keep_s=300.0)
    assert tr.add(seen(to, error=0.004, at=10.0, source='wrist'))
    assert not tr.add(seen(to, error=0.012, at=10.2, source='overhead'))
    assert tr.add(seen(to, error=0.003, at=10.3, source='wrist', x=0.21))
    assert tr.current(10.3)[0].position[0] == 0.21


def test_a_stale_sighting_gives_way_to_its_own_camera_and_an_unseen_thing_stays_a_while(to):
    tr = to.Tracker(fresh_s=0.5, keep_s=300.0)
    tr.add(seen(to, error=0.004, at=10.0))
    assert tr.add(seen(to, error=0.012, at=10.6, x=0.21))
    assert [s.position[0] for s in tr.current(300.0)] == [0.21]
    assert tr.current(311.0) == []


def test_another_cameras_rougher_sighting_must_put_the_thing_somewhere_else(to):
    """
    Hold the arm camera's measurement against a corner camera's rougher one (D-070).

    A corner camera that still sees a block where the arm camera measured
    it leaves that measurement alone, however old it is.
    """
    tr = to.Tracker(fresh_s=0.5, keep_s=300.0)
    tr.add(seen(to, error=0.004, at=10.0, x=0.20))
    # 0.25 m off, by a camera that may be 0.5 m out: it says nothing new.
    assert not tr.add(seen(to, error=0.5, at=60.0, source='front_left', x=0.45))
    assert [(s.source, s.position[0]) for s in tr.current(60.0)] == [('wrist', 0.20)]
    # 0.25 m off, by one good to 0.1 m: the thing has moved.
    assert tr.add(seen(to, error=0.1, at=61.0, source='overhead', x=0.45))
    assert [(s.source, s.position[0]) for s in tr.current(61.0)] == [('overhead', 0.45)]
    # And the arm camera's next look, finer, takes it back.
    assert tr.add(seen(to, error=0.004, at=62.0, x=0.44))


def rough(to, at, x, source='front_left', tag_error=0.01):
    """Return a fixed camera's sighting: half a metre out in all, its tag's share small."""
    return to.Sighting(501, source, np.eye(3), np.array([x, 0.0, 0.05]), 0.5, at,
                       tag_error_m=tag_error)


def test_a_rough_camera_that_watches_a_thing_move_takes_over(to):
    """
    Take a fixed camera's word that a thing moved, from its own two sightings.

    Its place is out by the same amount in both, so their difference is
    good to the tag's own error, though neither is.
    """
    tr = to.Tracker(fresh_s=0.5, keep_s=300.0)
    tr.add(seen(to, error=0.004, at=10.0, x=0.20))
    # Its first look since: 0.25 m from the arm camera's place, which its
    # half metre covers. Nothing new, but where the thing looks to IT is kept.
    assert not tr.add(rough(to, 20.0, 0.45))
    # Still there, to within the tags' own 10 mm each.
    assert not tr.add(rough(to, 30.0, 0.465))
    # 50 mm from where it first saw it: more than 10 + 10. It moved.
    assert tr.add(rough(to, 40.0, 0.50))
    assert [(s.source, s.position[0]) for s in tr.current(40.0)] == [('front_left', 0.50)]


def test_one_rough_camera_cannot_speak_for_what_another_first_saw(to):
    tr = to.Tracker(fresh_s=0.5, keep_s=300.0)
    tr.add(seen(to, error=0.004, at=10.0, x=0.20))
    assert not tr.add(rough(to, 20.0, 0.45, source='front_left'))
    # Another corner's first look puts it 0.3 m from front_left's: the two
    # cameras' places differ, so that says nothing about the thing.
    assert not tr.add(rough(to, 30.0, 0.15, source='back_right'))
    assert [s.source for s in tr.current(30.0)] == ['wrist']


def test_a_thing_another_camera_still_sees_is_not_forgotten(to):
    tr = to.Tracker(fresh_s=0.5, keep_s=300.0)
    tr.add(seen(to, error=0.004, at=10.0))
    assert not tr.add(seen(to, error=0.5, at=305.0, source='front_left', x=0.3))
    # 10 + 300 has passed, but it was seen at 305: kept, at the finer place.
    assert [(s.source, s.at) for s in tr.current(320.0)] == [('wrist', 10.0)]
    assert tr.current(606.0) == []


def test_the_message_carries_the_box_and_how_far_off_it_may_be(tags, to):
    from builtin_interfaces.msg import Time
    specs = to.specs_for(tags.load_catalog(PKG / 'config' / 'tags.yaml'))
    msg = to.objects_msg([seen(to), seen(to, tag_id=999)], specs, 'base_link', Time())
    (o,) = msg.objects
    assert (o.name, o.tag_id, o.source, o.kind, o.shape) == (
        'tag_501', 501, 'wrist', 'object', 'box')
    assert (o.size.x, o.size.z) == pytest.approx((0.03, 0.03))
    assert o.error_m == pytest.approx(0.004) and o.pose.orientation.w == pytest.approx(1.0)
    assert msg.header.frame_id == 'base_link'


def test_the_real_cameras_are_the_usb_and_net_ones():
    to = load('tag_objects')
    assert to.real_cameras(CAMERAS_YAML) == [
        'wrist', 'overhead', 'front_left', 'front_right', 'back_left', 'back_right']


# --- the node, bare ---------------------------------------------------------------

class FakePub:
    def __init__(self):
        self.sent = []

    def publish(self, msg):
        self.sent.append(msg)


class FakeLogger:
    def __init__(self):
        self.lines = []

    def info(self, text, **_):
        self.lines.append(('info', text))

    def warning(self, text, **_):
        self.lines.append(('warning', text))


class FakeClock:
    def __init__(self):
        self.t = 100.0

    def now(self):
        from rclpy.time import Time
        return Time(nanoseconds=int(self.t * 1e9))


class FakeTF:
    """A TF buffer that knows one frame, at any time; or, with only_latest, only now."""

    def __init__(self, frames, only_latest=False):
        self.frames = frames
        self.only_latest = only_latest

    def lookup_transform(self, target, source, when):
        import tf2_ros
        from geometry_msgs.msg import TransformStamped
        if source not in self.frames:
            raise tf2_ros.LookupException(f'no {source}')
        if self.only_latest and when.nanoseconds != 0:
            raise tf2_ros.ExtrapolationException('in the future')
        tags = load('tags')
        r, p = self.frames[source]
        t = TransformStamped()
        t.transform.translation.x, t.transform.translation.y, t.transform.translation.z = p
        (t.transform.rotation.x, t.transform.rotation.y, t.transform.rotation.z,
         t.transform.rotation.w) = tags.quaternion(r)
        return t


def bare_node(to, tags, frames, power='', always=False, only_latest=False):
    node = to.TagObjects.__new__(to.TagObjects)
    node.base_catalog = tags.load_catalog(PKG / 'config' / 'tags.yaml')
    node.specs = to.specs_for(node.base_catalog)
    node.objects_dir = PKG / 'test' / 'no-objects-here'
    node.objects_seen = ()
    node.frame = 'base_link'
    node.always = always
    node.power = power
    node.said = set()
    node.tracker = to.Tracker()
    node.rough = to.Tracker()
    node.cameras = ['wrist']
    node.box, node.places = None, {}
    node.learn, node.learners, node.arm_tags = True, {}, {}
    node.tf = FakeTF(frames, only_latest)
    node.pub, node.vicinity_pub = FakePub(), FakePub()
    logger, clock = FakeLogger(), FakeClock()
    node.get_logger = lambda: logger
    node.get_clock = lambda: clock
    return node


def detections(frame='wrist_optical_frame', **tag):
    from arm_interfaces.msg import TagDetection, TagDetections
    msg = TagDetections()
    msg.header.frame_id = frame
    msg.header.stamp.sec = 99
    d = TagDetection(id=tag.get('id', 501), has_pose=True, side_px=tag.get('side_px', 80.0))
    d.pose.position.x, d.pose.position.y, d.pose.position.z = tag.get('at', (0.0, 0.0, 0.2))
    # Facing the lens: half a turn about x, as conftest.facing() draws it.
    d.pose.orientation.x, d.pose.orientation.w = 1.0, 0.0
    msg.tags = [d]
    return msg


LOOKING_DOWN = (np.diag([1.0, -1.0, -1.0]), np.array([0.2, 0.0, 0.3]))   # optical z down


def test_on_the_real_arm_a_seen_tag_becomes_a_thing_under_the_camera(to, tags):
    node = bare_node(to, tags, {'wrist_optical_frame': LOOKING_DOWN}, power='ON')
    node.on_tags('wrist', detections())
    node.publish()
    (o,) = node.pub.sent[-1].objects
    # The tag 0.2 m below the lens, at z 0.1; the cube's centre half a cube lower.
    assert (o.pose.position.x, o.pose.position.y, o.pose.position.z) == pytest.approx(
        (0.2, 0.0, 0.085))
    assert o.source == 'wrist' and o.seen.sec == 99


def test_on_the_screen_arm_nothing_is_published(to, tags):
    node = bare_node(to, tags, {'wrist_optical_frame': LOOKING_DOWN}, power='OFF')
    node.on_tags('wrist', detections())
    node.publish()
    assert node.pub.sent == []
    from std_msgs.msg import String
    node.on_power(String(data='ON_PARKED'))
    assert len(node.pub.sent) == 1 and len(node.pub.sent[0].objects) == 1


def test_the_real_arm_states_are_arm_powers_own():
    to = load('tag_objects')
    import sys
    station = PKG.parents[0] / 'arm_station'
    if str(station) not in sys.path:
        sys.path.insert(0, str(station))
    from arm_station.power import arm_sequence
    assert str(station) in arm_sequence.__file__, arm_sequence.__file__
    assert to.REAL_ARM_STATES == (arm_sequence.ON, arm_sequence.ON_PARKED)


def test_a_camera_tf_does_not_know_is_said_once_and_its_tags_left_out(to, tags):
    node = bare_node(to, tags, {}, always=True)
    node.on_tags('overhead', detections('overhead_optical_frame'))
    node.on_tags('overhead', detections('overhead_optical_frame'))
    node.publish()
    assert node.pub.sent[-1].objects == []
    warnings = [t for k, t in node.get_logger().lines if k == 'warning']
    assert len(warnings) == 1 and "'overhead_optical_frame'" in warnings[0]


def test_a_camera_found_later_is_said_to_be_placed_after_all(to, tags):
    node = bare_node(to, tags, {}, always=True)
    node.on_tags('wrist', detections())
    node.tf.frames['wrist_optical_frame'] = LOOKING_DOWN
    node.on_tags('wrist', detections())
    node.publish()
    assert len(node.pub.sent[-1].objects) == 1
    assert [k for k, t in node.get_logger().lines] == ['warning', 'info']
    assert 'placed now' in node.get_logger().lines[-1][1]


def test_with_no_transform_at_the_pictures_time_the_latest_is_used_and_said(to, tags):
    node = bare_node(to, tags, {'wrist_optical_frame': LOOKING_DOWN}, always=True,
                     only_latest=True)
    node.on_tags('wrist', detections())
    node.publish()
    assert len(node.pub.sent[-1].objects) == 1
    assert any('using the latest' in t for _, t in node.get_logger().lines)


def test_a_tag_on_nothing_or_without_a_pose_is_left_out(to, tags):
    node = bare_node(to, tags, {'wrist_optical_frame': LOOKING_DOWN}, always=True)
    node.on_tags('wrist', detections(id=503))            # the size test's
    msg = detections()
    msg.tags[0].has_pose = False
    node.on_tags('wrist', msg)
    node.publish()
    assert node.pub.sent[-1].objects == []


# --- all the way, from a picture ------------------------------------------------------

def test_a_cube_drawn_under_a_camera_is_found_where_it_was(to, tags, place):
    """
    A 30 mm cube with tag 501 on top, turned 25 degrees, under a camera 0.25 m above.

    The picture is drawn from the cube's true pose (conftest.picture), found and
    located by the detector's own code, and placed by this; the cube must come
    back where it was, within the error the tag's size predicts.
    """
    catalog = tags.load_catalog(PKG / 'config' / 'tags.yaml')
    cube = catalog.get(501)
    yaw = math.radians(25.0)
    r_box = np.array([[math.cos(yaw), -math.sin(yaw), 0.0], [math.sin(yaw), math.cos(yaw), 0.0],
                      [0.0, 0.0, 1.0]])
    p_box = np.array([0.215, 0.03, 0.05])
    r_bt, p_bt = place.tag_in_box(cube.placement, (0.03, 0.03, 0.03))
    r_cam = np.array([[0.0, -1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, -1.0]])   # optical, down
    p_cam = np.array([0.2, 0.0, 0.315])
    r_tag_cam = r_cam.T @ (r_box @ r_bt)
    p_tag_cam = r_cam.T @ (r_box @ p_bt + p_box - p_cam)
    img, _ = picture(tags, 501, cube.size_m, cv2.Rodrigues(r_tag_cam)[0].ravel(), p_tag_cam)

    seen_ = tags.Finder(catalog.dictionary).find(img)
    (s,) = [s for s in seen_ if s.id == 501]
    placed = tags.locate(s.corners, cube.size_m, CAMERA_K, [0.0] * 5)
    from arm_interfaces.msg import TagDetection
    d = TagDetection(id=501, has_pose=True, side_px=s.side_px)
    d.pose.position.x, d.pose.position.y, d.pose.position.z = placed.position
    (d.pose.orientation.x, d.pose.orientation.y, d.pose.orientation.z,
     d.pose.orientation.w) = placed.orientation

    spec = to.spec_for(cube)
    got = to.sighting(spec, d, (r_cam, p_cam), 'overhead', 0.0)
    assert np.linalg.norm(got.position - p_box) < max(got.error_m, 0.002), (
        got.position, p_box, got.error_m)
    heading = math.atan2(got.rotation[1, 0], got.rotation[0, 0])
    assert math.degrees(heading) == pytest.approx(25.0, abs=1.5)
    assert got.rotation[2, 2] == pytest.approx(1.0)


# --- fixed cameras: a rough place from where each hangs (D-070) -------------------

def fixed_node(to, tags, power='ON'):
    """Return a bare node with the shipped fixed cameras, and TF that knows only the arm's."""
    node = bare_node(to, tags, {'wrist_optical_frame': LOOKING_DOWN}, power=power)
    node.box, node.places, problem = to.fixed_places(PLACES_YAML, ENCLOSURE_YAML)
    assert problem == ''
    node.cameras = ['wrist'] + sorted(node.places)
    return node


def seen_from(node, camera, spot, **tag):
    """Return tag 501 at `spot` (base_link), as `camera`'s nominal place sees it."""
    here = node.places[camera]
    in_camera = here.rotation.T @ (np.asarray(spot, dtype=float) - here.position)
    return detections(frame=f'{camera}_optical_frame', at=tuple(in_camera), **tag)


def last(pub):
    return {o.name: o for o in pub.sent[-1].objects}


def test_the_shipped_fixed_cameras_load_and_a_broken_file_only_costs_them(to, tmp_path):
    box, places, problem = to.fixed_places(PLACES_YAML, ENCLOSURE_YAML)
    assert problem == '' and len(places) == 5 and box[0][2] == pytest.approx(FLOOR)
    # The ceiling the cameras hang from, 0.787 m over the floor.
    assert box[1][2] - box[0][2] == pytest.approx(0.787)
    broken = tmp_path / 'camera_places.yaml'
    broken.write_text('cameras: {overhead: {corner: [0, 7]}}')
    box, places, problem = to.fixed_places(broken, ENCLOSURE_YAML)
    assert (box, places) == (None, {}) and 'corner' in problem


def test_a_fixed_cameras_tag_is_placed_roughly_and_kept_off_objects(to, tags):
    node = fixed_node(to, tags)
    node.on_tags('front_left', seen_from(node, 'front_left', (0.10, -0.05, FLOOR + 0.03),
                                         side_px=40.0))
    node.publish()
    assert node.pub.sent[-1].objects == []            # nothing the arm may act on
    o = last(node.vicinity_pub)['tag_501']
    # The tag's centre where it was seen; the cube's, half a cube under it.
    assert (o.pose.position.x, o.pose.position.y, o.pose.position.z) == pytest.approx(
        (0.10, -0.05, FLOOR + 0.015), abs=1e-6)
    assert o.source == 'front_left'
    # From the front-left ceiling corner the tag is 0.92 m off: the place's
    # 0.18 m and 20 degrees alone leave it half a metre out.
    assert 0.5 < o.error_m < 0.65
    # No TF was asked for, so nothing was said about a camera without a place.
    assert [t for level, t in node.get_logger().lines if level == 'warning'] == []


def test_the_overhead_cameras_tag_lands_under_it(to, tags):
    """Its picture's top is taken to be the front wall, as the file says."""
    node = fixed_node(to, tags)
    here = node.places['overhead']
    # 0.2 m up the picture and 0.1 m to its right, 0.6 m from the lens: above
    # the floor, which is 0.787 m under it.
    msg = detections(frame='overhead_optical_frame', at=(0.1, -0.2, 0.6))
    node.on_tags('overhead', msg)
    node.publish()
    o = last(node.vicinity_pub)['tag_501']
    assert (o.pose.position.x, o.pose.position.y) == pytest.approx((0.2, -0.1), abs=1e-6)
    assert o.pose.position.z == pytest.approx(here.position[2] - 0.6 - 0.015, abs=1e-6)
    # The place alone, 0.15 m and 15 deg swung out 0.64 m, is 0.32 m.
    assert o.error_m > 0.32


def test_a_rough_place_outside_the_walls_is_moved_inside_them(to, tags):
    node = fixed_node(to, tags)
    low, high = node.box
    node.on_tags('back_right', seen_from(node, 'back_right', (high[0] + 0.3, 0.0, -0.2)))
    node.publish()
    o = last(node.vicinity_pub)['tag_501']
    # At the front wall, and standing on the floor: the cube's centre half
    # a cube above it.
    assert o.pose.position.x == pytest.approx(high[0])
    assert o.pose.position.y == pytest.approx(0.0)
    assert o.pose.position.z == pytest.approx(low[2] + 0.015)


def test_the_arm_cameras_measurement_stands_while_a_fixed_camera_sees_the_thing(to, tags):
    """The operator, 2026-11-12: rough from the corners, exact once the arm sees it."""
    node = fixed_node(to, tags)
    clock = node.get_clock()
    node.on_tags('front_left', seen_from(node, 'front_left', (0.30, 0.10, 0.10)))
    node.publish()
    assert node.pub.sent[-1].objects == []
    assert last(node.vicinity_pub)['tag_501'].source == 'front_left'

    clock.t += 5.0
    node.on_tags('wrist', detections())               # under the arm camera: (0.2, 0, 0.1)
    node.publish()
    for pub in (node.pub, node.vicinity_pub):
        o = last(pub)['tag_501']
        assert o.source == 'wrist' and o.error_m < 0.01
        assert (o.pose.position.x, o.pose.position.y) == pytest.approx((0.2, 0.0))

    # The arm looks away; the corner camera goes on seeing it 0.14 m off,
    # well inside its own half metre: both topics keep the arm camera's.
    clock.t += 30.0
    node.on_tags('front_left', seen_from(node, 'front_left', (0.30, 0.10, 0.10)))
    node.publish()
    for pub in (node.pub, node.vicinity_pub):
        assert last(pub)['tag_501'].source == 'wrist'

    # The block is carried right across the enclosure, out of the arm
    # camera's view. /objects still has only what can be acted on; the
    # vicinity says where it went.
    clock.t += 30.0
    far = (-0.36, -0.36, 0.10)
    node.on_tags('front_left', seen_from(node, 'front_left', far, side_px=30.0))
    node.on_tags('front_left', seen_from(node, 'front_left', far, side_px=30.0))
    node.publish()
    assert last(node.pub)['tag_501'].source == 'wrist'
    moved = last(node.vicinity_pub)['tag_501']
    assert moved.source == 'front_left'
    assert (moved.pose.position.x, moved.pose.position.y) == pytest.approx(
        (-0.36, -0.36), abs=1e-6)


def test_the_report_says_which_things_are_only_roughly_placed(to, tags):
    node = fixed_node(to, tags)
    node.on_tags('front_left', seen_from(node, 'front_left', (0.1, 0.0, 0.03)))
    node.report()
    (line,) = [t for level, t in node.get_logger().lines if level == 'info']
    assert 'tag_501 from front_left (nominal place)' in line
    assert line.endswith('/objects/vicinity only')
    node.on_tags('wrist', detections())
    node.report()
    line = [t for level, t in node.get_logger().lines if level == 'info'][-1]
    assert 'tag_501 from wrist ' in line and 'vicinity' not in line and 'nominal' not in line


def test_a_fixed_cameras_place_is_said_in_words(to):
    box, places, _ = to.fixed_places(PLACES_YAML, ENCLOSURE_YAML)
    line = to.place_line(places['back_left'], box)
    assert 'the back-left ceiling corner' in line and '180 mm and 20 deg' in line
    assert 'the middle of the ceiling' in to.place_line(places['overhead'], box)


def test_on_the_screen_arm_the_vicinity_is_quiet_too(to, tags):
    node = fixed_node(to, tags, power='ON_SCREEN')
    node.on_tags('front_left', seen_from(node, 'front_left', (0.1, 0.0, 0.03)))
    node.publish()
    assert node.pub.sent == [] and node.vicinity_pub.sent == []


# --- a fixed camera learns its place (D-074) ---------------------------------

def hung_off(to, nominal):
    """front_left's true place in these tests: 0.15 m and 10 degrees off its nominal one."""
    axis = np.array([0.3, -0.5, 0.8]) / np.linalg.norm([0.3, -0.5, 0.8])
    return (to.cp._exp(axis * math.radians(10.0)) @ nominal.rotation,
            nominal.position + np.array([-0.12, -0.08, -0.05]))


def both_see(node, true, b, moving=False):
    """Show tag 501 at `b` to the arm camera twice, 0.1 s apart, then to front_left."""
    clock, (wrist_r, wrist_t) = node.get_clock(), LOOKING_DOWN
    b = np.asarray(b, dtype=float)
    for i in range(2):
        clock.t += 0.1
        here = b + (np.array([0.0, 0.02, 0.0]) * i if moving else 0.0)
        node.on_tags('wrist', detections(at=tuple(wrist_r.T @ (here - wrist_t))))
    clock.t += 0.1
    node.on_tags('front_left', detections(frame='front_left_optical_frame', side_px=40.0,
                                          at=tuple(true[0].T @ (b - true[1]))))


SPREAD = ((0.25, 0.10, 0.03), (0.10, -0.15, 0.03), (0.30, -0.10, 0.03), (0.12, 0.15, 0.03))


def test_a_fixed_camera_learns_its_place_from_tags_the_arm_camera_sees_with_it(to, tags):
    """The operator, 2026-11-18: no anchors; the arm camera's tags teach the corners."""
    node = fixed_node(to, tags)
    nominal = node.places['front_left']
    true = hung_off(to, nominal)
    # Carried while the arm camera looked (2 cm between its two sightings): nothing learned.
    both_see(node, true, SPREAD[0], moving=True)
    assert node.fixed_place('front_left') is nominal
    for b in SPREAD:
        both_see(node, true, b)
        node.get_clock().t += 6.0
    here = node.fixed_place('front_left')
    assert here.source == to.cp.LEARNED and len(node.learners['front_left'].spots) == 4
    lines = [t for level, t in node.get_logger().lines if level == 'info']
    assert any(t.startswith('front_left: learned from 4 spots shared with the arm camera')
               for t in lines), lines
    # Past keep_s the arm camera's sighting is gone: what front_left alone says now.
    node.get_clock().t += 400.0
    b = np.array([0.2, 0.0, FLOOR + 0.03])
    node.on_tags('front_left', detections(frame='front_left_optical_frame', side_px=40.0,
                                          at=tuple(true[0].T @ (b - true[1]))))
    node.publish()
    assert node.pub.sent[-1].objects == []                # still never on /objects
    o = last(node.vicinity_pub)['tag_501']
    assert o.source == 'front_left'
    assert (o.pose.position.x, o.pose.position.y, o.pose.position.z) == pytest.approx(
        (0.2, 0.0, FLOOR + 0.015), abs=0.01)
    nominal_error = to.cp.reach_error(nominal, float(np.linalg.norm(true[1] - b)))
    assert o.error_m < nominal_error / 4
    node.report()
    assert '(learned place)' in [t for level, t in node.get_logger().lines if level == 'info'][-1]


def test_on_the_screen_arm_a_fixed_camera_learns_nothing(to, tags):
    """The arm camera's TF is then the screen arm's: it would teach the real camera wrong."""
    node = fixed_node(to, tags, power='ON_SCREEN')
    nominal = node.places['front_left']
    true = hung_off(to, nominal)
    for b in SPREAD:
        both_see(node, true, b)
    assert node.fixed_place('front_left') is nominal
    node.learn, node.power = False, 'ON'
    for b in SPREAD:
        both_see(node, true, b)
    assert node.fixed_place('front_left') is nominal      # learn_places false
