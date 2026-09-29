"""The camera registry, and the topic names it hands out.

`station-contracts.md` section 5 freezes the shape: every camera, from every
source, publishes `/cameras/<id>/image_raw` and `/cameras/<id>/camera_info`
with `frame_id: <id>_optical_frame`, and downstream cannot tell which source
produced a frame. Nothing in `ui/` should ever spell one of those out, so
this file holds the one place that does.

The registry lives in `arm_description`'s share directory - the fourth thing
the station reads out of another package - so it is asserted against the real
file rather than a fixture.
"""

from pathlib import Path

import pytest
import yaml

from arm_station.cameras import registry as reg

REAL_REGISTRY = (Path(__file__).resolve().parents[2]
                 / 'arm_description' / 'config' / 'cameras' / 'cameras.yaml')


def test_the_registry_is_where_this_suite_thinks_it_is():
    """Guards the tests below from skipping into silence."""
    assert REAL_REGISTRY.is_file(), f'{REAL_REGISTRY} is missing'


@pytest.fixture(scope='module')
def cameras():
    return reg.from_dict(yaml.safe_load(REAL_REGISTRY.read_text(encoding='utf-8')))


def one(source=reg.SOURCE_SIM, camera_id='overhead', port_path=''):
    return reg.Camera(id=camera_id, label='X', source=source, port_path=port_path)


# --- the shipped registry --------------------------------------------------

def test_the_shipped_registry_parses(cameras):
    assert cameras


def test_the_wrist_camera_is_still_declared(cameras):
    """It exists in hardware terms already; P4 only renames its topics."""
    assert 'wrist' in [c.id for c in cameras]


def test_there_are_static_cameras_to_watch_the_work(cameras):
    assert len({'overhead', 'side_left'} & {c.id for c in cameras}) == 2


def test_every_camera_has_words_a_child_can_read(cameras):
    for camera in cameras:
        assert camera.label.strip(), camera.id


def test_no_shipped_camera_binds_a_device_number(cameras):
    """/dev/videoN is not stable across boots. Port path or nothing."""
    for camera in cameras:
        assert '/dev/video' not in camera.port_path, camera.id


# --- the topic contract ----------------------------------------------------

def test_the_topics_follow_the_contract():
    camera = one(camera_id='overhead')
    assert camera.image_topic == '/cameras/overhead/image_raw'
    assert camera.compressed_topic == '/cameras/overhead/image_raw/compressed'
    assert camera.info_topic == '/cameras/overhead/camera_info'
    assert camera.frame_id == 'overhead_optical_frame'


def test_the_topics_do_not_depend_on_the_source():
    """The whole point of the seam: downstream cannot tell them apart."""
    topics = {c.image_topic for c in
              (one(source=s) for s in reg.SOURCES)}
    assert len(topics) == 1


def test_every_shipped_camera_gets_contract_topics(cameras):
    for camera in cameras:
        assert camera.image_topic == f'/cameras/{camera.id}/image_raw'
        assert camera.frame_id == f'{camera.id}_optical_frame'


# --- usb binding -----------------------------------------------------------

def test_a_usb_camera_needs_a_port_path():
    with pytest.raises(reg.RegistryError):
        reg.from_dict({'cameras': [
            {'id': 'overhead', 'source': 'usb', 'port_path': ''}]})


def test_a_device_number_is_refused():
    with pytest.raises(reg.RegistryError) as caught:
        reg.from_dict({'cameras': [
            {'id': 'overhead', 'source': 'usb', 'port_path': '/dev/video0'}]})
    assert 'not stable' in str(caught.value)


def test_a_bare_port_path_is_expanded():
    camera = one(source=reg.SOURCE_USB, port_path='platform-fd500000-usb-0:1:1.0-video-index0')
    assert camera.device.startswith(reg.PORT_PATH_PREFIX)


def test_a_sim_camera_has_no_device():
    assert one(source=reg.SOURCE_SIM).device == ''


# --- malformed registries --------------------------------------------------

def test_a_duplicate_id_is_refused():
    with pytest.raises(reg.RegistryError):
        reg.from_dict({'cameras': [{'id': 'overhead'}, {'id': 'overhead'}]})


def test_an_id_that_would_not_make_a_topic_is_refused():
    for bad in ('Overhead', 'side left', 'side/left', ''):
        with pytest.raises(reg.RegistryError):
            reg.from_dict({'cameras': [{'id': bad}]})


def test_an_unknown_source_is_refused():
    with pytest.raises(reg.RegistryError):
        reg.from_dict({'cameras': [{'id': 'overhead', 'source': 'telepathy'}]})


def test_an_empty_registry_is_refused():
    with pytest.raises(reg.RegistryError):
        reg.from_dict({'cameras': []})


def test_a_missing_file_says_something_useful(tmp_path):
    with pytest.raises(reg.RegistryError) as caught:
        reg.load(share_dir=tmp_path)
    assert 'missing' in str(caught.value)


# --- liveness, judged from camera_info ------------------------------------

class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture
def liveness():
    clock = Clock()
    live = reg.Liveness([one(camera_id='overhead'), one(camera_id='wrist')],
                        clock=clock)
    return live, clock


def test_a_camera_nobody_has_heard_from_is_not_live(liveness):
    live, _ = liveness
    assert live.is_live('overhead') is False
    assert live.age('overhead') is None


def test_info_makes_a_camera_live(liveness):
    live, _ = liveness
    live.saw_info('overhead')
    assert live.is_live('overhead')


def test_a_camera_goes_stale_once_info_stops(liveness):
    live, clock = liveness
    live.saw_info('overhead')
    clock.advance(reg.STALE_AFTER_S + 0.1)
    assert live.is_live('overhead') is False


def test_images_alone_do_not_make_a_camera_live(liveness):
    """Liveness is judged from info. Images are the expensive thing."""
    live, _ = liveness
    live.saw_image('overhead')
    assert live.is_live('overhead') is False


def test_info_without_images_is_stalled_not_dead(liveness):
    """A rendering problem, which comes back on its own. Not STANDBY."""
    live, clock = liveness
    live.saw_info('overhead')
    live.saw_image('overhead')
    clock.advance(reg.STALE_AFTER_S + 0.1)
    live.saw_info('overhead')
    assert live.is_live('overhead')
    assert live.is_stalled('overhead')


def test_a_healthy_camera_is_neither_stale_nor_stalled(liveness):
    live, _ = liveness
    live.saw_info('overhead')
    live.saw_image('overhead')
    assert live.is_live('overhead')
    assert not live.is_stalled('overhead')


def test_a_dead_camera_is_not_reported_as_stalled(liveness):
    live, clock = liveness
    live.saw_info('overhead')
    clock.advance(reg.STALE_AFTER_S + 0.1)
    assert not live.is_stalled('overhead')


def test_cameras_are_judged_independently(liveness):
    live, _ = liveness
    live.saw_info('overhead')
    assert live.live_ids() == ['overhead']


# --- transport: which topic actually carries the pictures ------------------

def test_a_camera_is_raw_unless_it_says_otherwise():
    """The default has to be the old behaviour, or every existing entry moves."""
    assert one().transport == reg.TRANSPORT_RAW
    assert one().subscribe_topic == one().image_topic


def test_a_compressed_camera_is_read_from_the_compressed_topic():
    cam = reg.Camera(id='overhead', label='O',
                     transport=reg.TRANSPORT_COMPRESSED)
    assert cam.subscribe_topic == cam.compressed_topic
    assert cam.subscribe_topic == '/cameras/overhead/image_raw/compressed'


def test_both_image_topics_still_follow_the_contract():
    """Transport picks which one is read; it does not rename either."""
    cam = reg.Camera(id='wide', label='W', transport=reg.TRANSPORT_COMPRESSED)
    assert cam.image_topic == '/cameras/wide/image_raw'
    assert cam.compressed_topic == '/cameras/wide/image_raw/compressed'
    assert cam.info_topic == '/cameras/wide/camera_info'


def test_an_unknown_transport_is_refused():
    with pytest.raises(reg.RegistryError) as caught:
        reg.from_dict({'cameras': [{'id': 'a', 'label': 'A',
                                    'transport': 'magic'}]})
    assert 'transport' in str(caught.value)


def test_a_sim_camera_cannot_be_compressed():
    """
    Gazebo has no compressed camera, so this can never produce a picture.

    Failing at parse beats failing in front of children: the symptom would
    otherwise be a tile reading WAITING forever, which says the feed is
    coming back on its own.
    """
    with pytest.raises(reg.RegistryError) as caught:
        reg.from_dict({'cameras': [{'id': 'a', 'label': 'A',
                                    'source': 'sim',
                                    'transport': 'compressed'}]})
    assert 'sim camera cannot be' in str(caught.value)


def test_a_usb_camera_may_be_compressed():
    cameras = reg.from_dict({'cameras': [
        {'id': 'a', 'label': 'A', 'source': 'usb',
         'port_path': 'usb-0:1.1.1:1.0-video-index0',
         'transport': 'compressed'}]})
    assert cameras[0].transport == reg.TRANSPORT_COMPRESSED
    assert cameras[0].subscribe_topic.endswith('/compressed')


def test_a_net_camera_may_be_compressed():
    """Transport is orthogonal to source - a networked camera is not usb."""
    cameras = reg.from_dict({'cameras': [
        {'id': 'a', 'label': 'A', 'source': 'net',
         'transport': 'compressed'}]})
    assert cameras[0].transport == reg.TRANSPORT_COMPRESSED
    assert cameras[0].device == ''


def test_the_shipped_registry_declares_a_transport_we_understand(cameras):
    for camera in cameras:
        assert camera.transport in reg.TRANSPORTS
