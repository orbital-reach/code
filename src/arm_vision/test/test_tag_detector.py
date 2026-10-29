"""
Hold up the tag detector node: what it publishes for a picture, and when.

The node runs here with stand-in publishers and logger, built with __new__,
so nothing joins a ROS graph (the way arm_lidar's tests run cloud_builder).
Pictures come from conftest: a tag warped to where a camera with CAMERA_K
would see it, so its true distance is known.
"""
from conftest import CAMERA_K, facing, HEIGHT, load, picture, PKG, WIDTH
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
    node.catalog = tags.load_catalog(PKG / 'config' / 'tags.yaml')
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


def info_msg(k=CAMERA_K, width=WIDTH, height=HEIGHT, model='plumb_bob'):
    from sensor_msgs.msg import CameraInfo
    msg = CameraInfo()
    msg.width, msg.height = width, height
    msg.k = list(k)
    msg.d = [0.0] * 5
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


def test_a_fisheye_calibration_is_not_used(det, tags):
    node = bare_node(det, tags)
    node.on_info(info_msg(model='equidistant'))
    node.on_image(image_msg(tag_503(tags)))
    assert not node.pub.sent[0].tags[0].has_pose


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


# --- which topic -----------------------------------------------------------------

def test_the_transport_comes_from_cameras_yaml(det):
    assert det.camera_transport(CAMERAS_YAML, 'overhead') == 'compressed'
    assert det.camera_transport(CAMERAS_YAML, 'sim_overhead') == 'raw'
    with pytest.raises(ValueError, match='no camera'):
        det.camera_transport(CAMERAS_YAML, 'nowhere')
