"""
Hold up the tag detector node: what it publishes for a picture, and when.

The node runs here with stand-in publishers and logger, built with __new__,
so nothing joins a ROS graph (the way arm_lidar's tests run cloud_builder).
Pictures come from conftest: a tag warped to where a camera with CAMERA_K
would see it, so its true distance is known.
"""
import os
import random
import signal
import subprocess
import sys
import time

from conftest import (CAMERA_K, facing, FISHEYE_D, FISHEYE_HEIGHT, FISHEYE_K, fisheye_picture,
                      FISHEYE_WIDTH, HEIGHT, load, picture, PKG, WIDTH)
import cv2
import numpy as np
import pytest

CAMERAS_YAML = PKG.parents[0] / 'arm_description' / 'config' / 'cameras' / 'cameras.yaml'


@pytest.fixture
def det():
    return load('tag_detector')


class FakePub:
    def __init__(self, subscribers=0):
        self.sent = []
        self.subscribers = subscribers

    def publish(self, msg):
        self.sent.append(msg)

    def get_subscription_count(self):
        return self.subscribers


class FakeLogger:
    def __init__(self):
        self.lines = []

    def info(self, text, **_):
        self.lines.append(('info', text))

    def warning(self, text, **_):
        self.lines.append(('warning', text))


def bare_node(det, tags, watched=False):
    node = det.TagDetector.__new__(det.TagDetector)
    node.catalog = node.base_catalog = tags.load_catalog(PKG / 'config' / 'tags.yaml')
    # No teachers' objects, and already looked for, so report() logs nothing more.
    node.objects_dir = PKG / 'test' / 'no-objects-here'
    node.objects_seen = ()
    node.finder = tags.Finder(node.catalog.dictionary)
    node.min_period_s = 0.0
    node.last_look = None
    node.info = None
    node.said = set()
    node.tally = det.Tally()
    node.size = (0, 0)
    node.report_period_s = 5.0
    node.pub, node.image_pub = FakePub(), FakePub(1 if watched else 0)
    logger = FakeLogger()
    node.get_logger = lambda: logger
    return node


def image_msg(gray, encoding='rgb8', pad=0):
    from sensor_msgs.msg import Image
    if encoding == 'mono8':
        pixels = gray
    else:
        pixels = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
    h, w = gray.shape
    rows = pixels.reshape(h, -1)
    if pad:
        rows = np.pad(rows, ((0, 0), (0, pad)))
    msg = Image()
    msg.header.frame_id = 'overhead_optical_frame'
    msg.height, msg.width, msg.encoding = h, w, encoding
    msg.step = rows.shape[1]
    msg.data = rows.tobytes()
    return msg


def info_msg(k=CAMERA_K, width=WIDTH, height=HEIGHT, model='plumb_bob', d=(0.0,) * 5):
    from sensor_msgs.msg import CameraInfo
    msg = CameraInfo()
    msg.width, msg.height = width, height
    msg.k = list(k)
    msg.d = list(d)
    msg.distortion_model = model
    return msg


# 503 is the 30 mm size-test tag; at 0.5 m this camera sees it 72 px across.
def tag_503(tags, z=0.5):
    img, _ = picture(tags, 503, 0.030, facing(), [0.0, 0.0, z])
    return img


def test_a_tag_is_published_with_its_corners_and_no_pose_without_calibration(det, tags):
    node = bare_node(det, tags)
    node.on_image(image_msg(tag_503(tags)))
    (out,) = node.pub.sent
    assert out.header.frame_id == 'overhead_optical_frame'
    assert (out.width, out.height) == (WIDTH, HEIGHT)
    (d,) = out.tags
    assert d.id == 503 and d.size_m == pytest.approx(0.030)
    assert d.side_px == pytest.approx(72, abs=1)
    assert not d.has_pose
    assert len(d.corners_x) == 4 and min(d.corners_x) > 700


def test_with_a_calibration_it_is_placed(det, tags):
    node = bare_node(det, tags)
    node.on_info(info_msg())
    node.on_image(image_msg(tag_503(tags)))
    (d,) = node.pub.sent[0].tags
    assert d.has_pose
    assert d.pose.position.z == pytest.approx(0.5, abs=0.005)
    assert d.reproj_px < 0.5
    assert any('is calibrated' in text for _, text in node.get_logger().lines)


def test_zeros_for_a_calibration_are_said_once_and_place_nothing(det, tags):
    node = bare_node(det, tags)
    node.on_info(info_msg(k=[0.0] * 9))
    node.on_info(info_msg(k=[0.0] * 9))
    node.on_image(image_msg(tag_503(tags)))
    assert not node.pub.sent[0].tags[0].has_pose
    said = [text for _, text in node.get_logger().lines if 'no calibration' in text]
    assert len(said) == 1


def test_a_calibration_for_another_picture_size_is_not_used(det, tags):
    node = bare_node(det, tags)
    node.on_info(info_msg(width=640, height=480))
    node.on_image(image_msg(tag_503(tags)))
    node.on_image(image_msg(tag_503(tags)))
    assert not node.pub.sent[0].tags[0].has_pose
    warnings = [t for level, t in node.get_logger().lines if level == 'warning']
    assert len(warnings) == 1 and '640x480' in warnings[0]


def test_a_calibration_for_a_lens_it_does_not_know_is_not_used(det, tags):
    node = bare_node(det, tags)
    node.on_info(info_msg(model='mei'))
    node.on_image(image_msg(tag_503(tags)))
    node.on_image(image_msg(tag_503(tags)))
    assert not node.pub.sent[0].tags[0].has_pose
    warnings = [t for level, t in node.get_logger().lines if level == 'warning']
    assert len(warnings) == 1 and "'mei'" in warnings[0]


def test_a_fisheye_calibration_places_a_tag_in_a_fisheyes_picture(det, tags):
    """D-070: off the picture's middle, where the bend matters."""
    where = (0.15, 0.08, 0.35)
    img, _ = fisheye_picture(tags, 503, 0.030, facing(), where)
    node = bare_node(det, tags)
    node.on_info(info_msg(k=FISHEYE_K, width=FISHEYE_WIDTH, height=FISHEYE_HEIGHT,
                          model='equidistant', d=FISHEYE_D))
    node.on_image(image_msg(img))
    (d,) = node.pub.sent[0].tags
    assert d.id == 503 and d.has_pose
    assert (d.pose.position.x, d.pose.position.y, d.pose.position.z) == pytest.approx(
        where, abs=0.004)
    assert any('equidistant' in text for _, text in node.get_logger().lines)


def test_a_tag_the_catalog_does_not_list_is_named_but_not_placed(det, tags):
    node = bare_node(det, tags)
    node.on_info(info_msg())
    img, _ = picture(tags, 7, 0.030, facing(), [0.0, 0.0, 0.5])
    node.on_image(image_msg(img))
    (d,) = node.pub.sent[0].tags
    assert d.id == 7 and d.size_m == 0.0 and not d.has_pose


def test_a_picture_with_no_tags_still_publishes_an_empty_message(det, tags):
    node = bare_node(det, tags)
    node.on_image(image_msg(np.full((HEIGHT, WIDTH), 255, np.uint8)))
    (out,) = node.pub.sent
    assert list(out.tags) == []


def test_a_jpeg_picture_is_read_too(det, tags):
    from sensor_msgs.msg import CompressedImage
    node = bare_node(det, tags)
    _, buf = cv2.imencode('.jpg', cv2.cvtColor(tag_503(tags), cv2.COLOR_GRAY2BGR))
    msg = CompressedImage()
    msg.format = 'jpeg'
    msg.data = buf.tobytes()
    node.on_compressed(msg)
    assert [d.id for d in node.pub.sent[0].tags] == [503]


def test_an_unreadable_jpeg_is_said_once_and_skipped(det, tags):
    from sensor_msgs.msg import CompressedImage
    node = bare_node(det, tags)
    msg = CompressedImage()
    msg.format = 'jpeg'
    msg.data = b'not a picture'
    node.on_compressed(msg)
    node.on_compressed(msg)
    assert node.pub.sent == []
    assert len(node.get_logger().lines) == 1


@pytest.mark.parametrize('encoding', ['mono8', 'rgb8'])
def test_rows_padded_past_the_width_are_read_right(det, tags, encoding):
    node = bare_node(det, tags)
    node.on_image(image_msg(tag_503(tags), encoding=encoding, pad=64))
    assert [d.id for d in node.pub.sent[0].tags] == [503]


def test_an_encoding_it_cannot_read_is_said_once(det, tags):
    node = bare_node(det, tags)
    msg = image_msg(tag_503(tags))
    msg.encoding = 'yuv422'
    node.on_image(msg)
    node.on_image(msg)
    assert node.pub.sent == []
    assert len(node.get_logger().lines) == 1


def test_pictures_closer_together_than_the_rate_allows_are_dropped(det, tags):
    node = bare_node(det, tags)
    node.min_period_s = 60.0
    msg = image_msg(tag_503(tags))
    node.on_image(msg)
    node.on_image(msg)
    assert len(node.pub.sent) == 1


def test_the_outlined_picture_is_drawn_only_while_watched(det, tags):
    quiet, watched = bare_node(det, tags), bare_node(det, tags, watched=True)
    for node in (quiet, watched):
        node.on_image(image_msg(tag_503(tags)))
    assert quiet.image_pub.sent == []
    (img,) = watched.image_pub.sent
    assert (img.width, img.height, img.encoding) == (WIDTH, HEIGHT, 'rgb8')
    assert len(img.data) == WIDTH * HEIGHT * 3


# --- the log line the size test reads ------------------------------------------

def test_the_report_lists_every_size_test_tag_even_unseen(det, tags):
    node = bare_node(det, tags)
    for _ in range(4):
        node.on_image(image_msg(tag_503(tags)))
    node.on_image(image_msg(np.full((HEIGHT, WIDTH), 255, np.uint8)))
    node.report()
    (_, line), = node.get_logger().lines
    assert '1600x1200' in line
    assert '#503 30 mm: 80%, 72 px' in line
    assert '#500 15 mm: 0%' in line
    assert node.tally.pictures == 0


def test_with_a_calibration_the_report_says_how_far_each_tag_is(det, tags):
    # What a tape-measure check of a calibration reads (docs/fiducial-tags.md).
    node = bare_node(det, tags)
    node.on_info(info_msg())
    node.on_image(image_msg(tag_503(tags, z=0.4)))
    node.get_logger().lines.clear()
    node.report()
    (_, line), = node.get_logger().lines
    # Measured 401 here: the drawn picture puts it a millimetre out.
    assert '#503 30 mm: 100%, 90 px, ' in line, line
    mm = int(line.split('90 px, ')[1].split(' mm from the lens')[0])
    assert mm == pytest.approx(400, abs=3), line


def test_without_a_calibration_the_report_gives_no_distance(det, tags):
    node = bare_node(det, tags)
    node.on_image(image_msg(tag_503(tags)))
    node.report()
    (_, line), = node.get_logger().lines
    assert 'from the lens' not in line, line


def test_a_quiet_camera_is_reported_once_until_pictures_come_back(det, tags):
    node = bare_node(det, tags)
    node.report()
    node.report()
    node.on_image(image_msg(tag_503(tags)))
    node.report()
    node.report()
    lines = [text for _, text in node.get_logger().lines]
    assert len(lines) == 3, lines
    assert 'no pictures' in lines[0] and '#503' in lines[1] and 'no pictures' in lines[2]


# --- teachers' objects (D-052) ---------------------------------------------------

def write_object(folder, tag_id, size_mm, name='satellite', **extra):
    import json
    path = folder / f'tag_{tag_id:03d}'
    path.mkdir(parents=True, exist_ok=True)
    (path / 'object.json').write_text(json.dumps(
        dict(tag=tag_id, size_mm=size_mm, name=name, **extra)))
    return path / 'object.json'


def test_teachers_objects_are_added_with_their_measured_size(tags, tmp_path):
    base = tags.load_catalog(PKG / 'config' / 'tags.yaml')
    write_object(tmp_path, 12, 18.98, kind='weather satellite')
    catalog, problems = tags.with_objects(base, tmp_path)
    assert problems == []
    added = catalog.get(12)
    assert (added.name, added.size_mm, added.role) == ('satellite', 18.98, 'object')
    assert catalog.get(501) == base.get(501)


def test_a_bad_or_clashing_object_costs_only_itself(tags, tmp_path):
    base = tags.load_catalog(PKG / 'config' / 'tags.yaml')
    write_object(tmp_path, 12, 20.0)
    write_object(tmp_path, 503, 20.0)                  # tags.yaml's size test
    write_object(tmp_path, 13, 0)
    (tmp_path / 'tag_014').mkdir()
    (tmp_path / 'tag_014' / 'object.json').write_text('{not json')
    (tmp_path / '.staging-tag_015-ab12').mkdir()        # the store's scratch
    write_object(tmp_path / '.staging-tag_015-ab12', 15, 20.0)
    catalog, problems = tags.with_objects(base, tmp_path)
    assert catalog.get(12) is not None and catalog.get(13) is None
    assert catalog.get(503) == base.get(503) and catalog.get(15) is None
    assert len(problems) == 3, problems
    assert any('already listed' in p for p in problems)


def test_the_test_cube_takes_a_teachers_name_and_keeps_its_measured_size(tags, tmp_path):
    """#501's paper is printed: an object gives it a name, never a new size."""
    base = tags.load_catalog(PKG / 'config' / 'tags.yaml')
    write_object(tmp_path, 501, 20.0, name='mystery box')
    catalog, problems = tags.with_objects(base, tmp_path)
    assert problems == []
    cube, station = catalog.get(501), base.get(501)
    assert (cube.name, cube.size_mm, cube.role) == ('mystery box', station.size_mm, 'object')
    assert (cube.box_mm, cube.placement) == (station.box_mm, station.placement)
    assert [t.id for t in catalog.tags].count(501) == 1
    assert len(catalog.tags) == len(base.tags)


def test_no_objects_folder_is_no_objects(tags, tmp_path):
    base = tags.load_catalog(PKG / 'config' / 'tags.yaml')
    assert tags.with_objects(base, tmp_path / 'nowhere') == (base, [])


def test_a_new_object_is_picked_up_at_the_next_report(det, tags, tmp_path):
    node = bare_node(det, tags)
    node.objects_dir, node.objects_seen = tmp_path, None
    node.report()
    assert node.catalog.get(12) is None
    write_object(tmp_path, 12, 30.0)
    node.report()
    assert node.catalog.get(12).size_mm == 30.0
    said = [t for _, t in node.get_logger().lines if "teachers' objects" in t]
    assert said == [f"0 teachers' objects from {tmp_path}", f"1 teachers' objects from {tmp_path}"]
    node.report()                                         # unchanged: not reloaded
    assert len([t for _, t in node.get_logger().lines if "teachers' objects" in t]) == 2


def test_an_objects_size_places_its_tag(det, tags, tmp_path):
    node = bare_node(det, tags)
    write_object(tmp_path, 12, 30.0)
    node.objects_dir, node.objects_seen = tmp_path, None
    node.load_objects()
    node.on_info(info_msg())
    img, _ = picture(tags, 12, 0.030, facing(), [0.0, 0.0, 0.5])
    node.on_image(image_msg(img))
    (d,) = node.pub.sent[0].tags
    assert d.id == 12 and d.has_pose
    assert d.pose.position.z == pytest.approx(0.5, abs=0.005)


# --- which topic -----------------------------------------------------------------

def test_the_transport_comes_from_cameras_yaml(det):
    assert det.camera_transport(CAMERAS_YAML, 'overhead') == 'compressed'
    assert det.camera_transport(CAMERAS_YAML, 'sim_overhead') == 'raw'
    with pytest.raises(ValueError, match='no camera'):
        det.camera_transport(CAMERAS_YAML, 'nowhere')


# --- stopping ----------------------------------------------------------------

FEEDER = """
import sys, time
import numpy as np
import rclpy
from sensor_msgs.msg import Image
rclpy.init()
node = rclpy.create_node('fake_sim_overhead')
pub = node.create_publisher(Image, '/cameras/sim_overhead/image_raw', 1)
img = np.load(sys.argv[1])
msg = Image()
msg.height, msg.width = img.shape
msg.encoding, msg.step, msg.data = 'mono8', img.shape[1], img.tobytes()
while True:
    pub.publish(msg)
    time.sleep(0.005)
"""


@pytest.mark.parametrize('signum', ['SIGINT', 'SIGTERM'])
def test_the_detector_stops_cleanly_while_pictures_arrive(tmp_path, tags, signum):
    """A real tag_detector from src/, looking at pictures, then signalled.

    Under rclpy's own handlers the signal shut the context down mid-picture
    and its publish() raised "publisher's context is invalid": a traceback
    and exit 1. Seen once with SIGINT on the real overhead camera
    (2026-10-29); against that code this test's SIGTERM case, the signal the
    station stops its detectors with (D-052), failed in 6 runs of 7 and its
    SIGINT case passed in all 7. A race, so a pass here is likely, not
    certain, proof. Private domain, localhost only.
    """
    img, _ = picture(tags, 503, 0.030, facing(), [0.0, 0.0, 0.5])
    np.save(tmp_path / 'pic.npy', img)
    (tmp_path / 'feeder.py').write_text(FEEDER)
    env = dict(os.environ, ROS_DOMAIN_ID=str(random.randint(150, 200)),
               ROS_AUTOMATIC_DISCOVERY_RANGE='LOCALHOST',
               PYTHONPATH=f'{PKG}:{os.environ.get("PYTHONPATH", "")}')
    env.pop('FASTRTPS_DEFAULT_PROFILES_FILE', None)
    feeder = subprocess.Popen([sys.executable, str(tmp_path / 'feeder.py'),
                               str(tmp_path / 'pic.npy')], env=env)
    log = tmp_path / 'detector.log'
    try:
        with open(log, 'w') as out:
            detector = subprocess.Popen(
                [sys.executable, '-c',
                 'import arm_vision.tag_detector as d; '
                 f'assert {str(PKG)!r} in d.__file__, d.__file__; d.main()',
                 '--ros-args', '-p', 'camera:=sim_overhead', '-p', 'report_period_s:=1.0',
                 # No rate cap, and pictures faster than it can look: always
                 # mid-picture when the signal lands, where the race was.
                 '-p', 'max_rate_hz:=0.0'],
                env=env, stdout=out, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 30
        while '#503 30 mm: 1' not in log.read_text() and time.monotonic() < deadline:
            time.sleep(0.2)
        assert '#503 30 mm: 1' in log.read_text(), log.read_text()
        detector.send_signal(getattr(signal, signum))
        code = detector.wait(timeout=10)
    finally:
        feeder.kill()
        feeder.wait()
    text = log.read_text()
    assert code == 0, text
    assert 'Traceback' not in text, text
