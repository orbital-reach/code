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
    """The overhead camera and the four corners (2026-11-05), all real."""
    real = {c.id for c in cameras
            if c.group == reg.GROUP_CAMERAS and c.source == reg.SOURCE_USB}
    assert {'overhead', 'front_left', 'front_right', 'back_left',
            'back_right'} <= real


def test_the_exhibits_cameras_are_all_real(cameras):
    """Every CAMERAS-side camera is mounted; the Gazebo stand-ins are gone.

    Beside them only drawings (D-064: the radar and the sound finder; D-065:
    the arm's shake), which stand in for no lens.
    """
    for camera in cameras:
        if camera.group == reg.GROUP_CAMERAS:
            assert camera.source in (reg.SOURCE_USB, reg.SOURCE_RENDER), camera.id
    drawn = {c.id for c in cameras
             if c.group == reg.GROUP_CAMERAS and c.source == reg.SOURCE_RENDER}
    assert drawn == {'radar', 'sound_finder', 'shake'}, drawn


def test_no_two_cameras_share_a_hub_port(cameras):
    """
    One port, one camera.

    The port path is the camera's identity, so two entries on one port would
    put one module's pictures on two topics and leave the other dark.
    """
    ports = [c.port_path for c in cameras if c.port_path]
    assert len(ports) == len(set(ports)), ports


def test_the_corner_cameras_run_at_their_whole_view(cameras):
    """
    The Innomaker corner cameras run at 1024x576, their own size.

    They have no 1600x1200, which the Pi's ros.env gives every camera, and
    their 4:3 modes are crops of the middle 75% of the width: every 16:9 mode
    shows the whole view (measured 2026-11-05, docs/camera-pipeline.md s7).
    1024x576 is the one whole-view mode that reserves little USB bandwidth
    (alternate setting 3, against 5 at 1920x1080 and 1280x720, read
    2026-11-16), chosen for four to share the Pi's one USB 2.0 connection
    (s7, "Six at once").
    """
    for camera in cameras:
        if camera.id in ('front_left', 'front_right', 'back_left', 'back_right'):
            assert (camera.image_width, camera.image_height) == (1024, 576), camera.id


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


# --- a camera's own picture size --------------------------------------------

def usb_with(**size):
    return dict({'id': 'front_left', 'source': 'usb',
                 'port_path': 'usb-0:1.1.3:1.0-video-index0'}, **size)


def test_a_camera_without_a_size_takes_the_launchs():
    camera, = reg.from_dict({'cameras': [usb_with()]})
    assert (camera.image_width, camera.image_height) == (0, 0)


def test_a_usb_camera_may_give_its_own_size():
    camera, = reg.from_dict({'cameras': [
        usb_with(image_width=1920, image_height=1080)]})
    assert (camera.image_width, camera.image_height) == (1920, 1080)


@pytest.mark.parametrize('size', [
    {'image_width': 1920},
    {'image_height': 1080},
    {'image_width': '1920', 'image_height': 1080},
    {'image_width': 1920.0, 'image_height': 1080},
    {'image_width': True, 'image_height': 1080},
    {'image_width': 0, 'image_height': 1080},
    {'image_width': 1920, 'image_height': -1080},
])
def test_half_a_size_or_a_bad_one_is_refused(size):
    with pytest.raises(reg.RegistryError) as caught:
        reg.from_dict({'cameras': [usb_with(**size)]})
    assert 'whole numbers above 0' in str(caught.value)


def test_a_size_on_a_camera_that_is_not_usb_is_refused():
    """Only the capture Pi's launch reads it; anywhere else it says nothing."""
    with pytest.raises(reg.RegistryError) as caught:
        reg.from_dict({'cameras': [
            {'id': 'sim_x', 'source': 'sim', 'image_width': 640,
             'image_height': 480}]})
    assert 'only a usb camera' in str(caught.value)


# --- which machine a usb camera is plugged into (D-071) --------------------

def test_a_usb_camera_is_on_the_camera_pi_unless_it_says_otherwise():
    camera, = reg.from_dict({'cameras': [usb_with()]})
    assert camera.host == reg.HOST_PI


def test_a_usb_camera_may_be_on_the_jetson_with_its_own_size():
    camera, = reg.from_dict({'cameras': [
        usb_with(host='jetson', image_width=1600, image_height=1200)]})
    assert camera.host == reg.HOST_JETSON
    assert (camera.image_width, camera.image_height) == (1600, 1200)


def test_a_camera_on_the_jetson_without_its_own_size_is_refused():
    """Its relay has no launch arguments and no ros.env to take a size from."""
    with pytest.raises(reg.RegistryError) as caught:
        reg.from_dict({'cameras': [usb_with(host='jetson')]})
    assert 'needs its own image_width and image_height' in str(caught.value)


def test_a_usb_camera_may_be_on_the_second_camera_pi_without_its_own_size():
    """D-077: its service takes ros.env's size, as the first Pi's does."""
    camera, = reg.from_dict({'cameras': [usb_with(host='pi3')]})
    assert camera.host == reg.HOST_PI3
    assert (camera.image_width, camera.image_height) == (0, 0)


def test_a_sim_camera_cannot_be_on_the_second_camera_pi():
    with pytest.raises(reg.RegistryError) as caught:
        reg.from_dict({'cameras': [{'id': 'sim_x', 'source': 'sim', 'host': 'pi3'}]})
    assert 'only a usb camera takes a host' in str(caught.value)


def test_an_unknown_host_is_refused():
    with pytest.raises(reg.RegistryError) as caught:
        reg.from_dict({'cameras': [
            usb_with(host='jetsn', image_width=8, image_height=6)]})
    assert "unknown host 'jetsn'" in str(caught.value)


def test_a_host_on_a_camera_that_is_not_usb_is_refused():
    with pytest.raises(reg.RegistryError) as caught:
        reg.from_dict({'cameras': [{'id': 'sim_x', 'source': 'sim', 'host': 'jetson'}]})
    assert 'only a usb camera takes a host' in str(caught.value)


def test_the_overhead_and_wrist_cameras_are_on_the_jetson(cameras):
    """Where the hardware is since 2026-11-16 (docs/camera-pipeline.md s7)."""
    by_id = {c.id: c for c in cameras}
    for camera_id, size in (('wrist', (1600, 1200)), ('overhead', (1920, 1080))):
        camera = by_id[camera_id]
        assert camera.host == reg.HOST_JETSON, camera_id
        assert (camera.image_width, camera.image_height) == size, camera_id
        assert camera.port_path.startswith('platform-70090000.xusb-'), camera.port_path
    for camera_id in ('front_left', 'front_right', 'back_left', 'back_right'):
        assert by_id[camera_id].host == reg.HOST_PI, camera_id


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


def test_a_render_camera_needs_no_port_and_gets_the_same_topics():
    """A picture drawn by a node is a camera like any other downstream."""
    (camera,) = reg.from_dict({'cameras': [
        {'id': 'lidar', 'label': 'Lidar', 'source': 'render'}]})
    assert camera.source == reg.SOURCE_RENDER
    assert camera.device == ''
    assert camera.image_topic == '/cameras/lidar/image_raw'
    assert camera.frame_id == 'lidar_optical_frame'


def test_the_lidar_view_is_on_the_lidars_own_side(cameras):
    """arm_lidar's slice_view publishes raw rgb8 on /cameras/lidar/*; since
    D-054 on the LIDAR side, alone there since D-078."""
    (lidar,) = [c for c in cameras if c.id == 'lidar']
    assert lidar.source == reg.SOURCE_RENDER
    assert lidar.transport == reg.TRANSPORT_RAW
    assert lidar.group == reg.GROUP_LIDAR


def test_the_lidar_side_is_drawings_only(cameras):
    # The slice alone since D-078: the cloud's five views are kept in
    # cameras.yaml commented out (arm_lidar's test_cloud_views.py).
    lidar = [c for c in cameras if c.group == reg.GROUP_LIDAR]
    assert [c.id for c in lidar] == ['lidar']
    assert {c.source for c in lidar} == {reg.SOURCE_RENDER}


def test_a_lens_on_the_lidar_side_is_refused():
    with pytest.raises(reg.RegistryError, match='must be source render'):
        reg.from_dict({'cameras': [{'id': 'oops', 'source': 'sim',
                                    'group': 'lidar'}]})


def test_the_shipped_registry_declares_a_transport_we_understand(cameras):
    for camera in cameras:
        assert camera.transport in reg.TRANSPORTS


# --- the two sides of the cameras window's switch --------------------------

def test_a_camera_is_one_of_the_exhibits_unless_it_says_otherwise():
    cameras = reg.from_dict({'cameras': [{'id': 'a', 'label': 'A'}]})
    assert cameras[0].group == reg.GROUP_CAMERAS


def test_an_unknown_group_is_refused():
    with pytest.raises(reg.RegistryError) as caught:
        reg.from_dict({'cameras': [{'id': 'a', 'label': 'A', 'group': 'sims'}]})
    assert 'group' in str(caught.value)


@pytest.mark.parametrize('source', [reg.SOURCE_USB, reg.SOURCE_NET])
def test_a_simulation_view_cannot_be_hardware(source):
    """It would vanish from the window whenever no simulator was running."""
    with pytest.raises(reg.RegistryError) as caught:
        reg.from_dict({'cameras': [{
            'id': 'a', 'label': 'A', 'source': source, 'group': 'simulation',
            'port_path': 'usb-0:1.1.1:1.0-video-index0'}]})
    assert 'must be source sim' in str(caught.value)


def test_the_shipped_simulation_views_are_the_ones_asked_for(cameras):
    """Four top corners, straight down, and the arm's own camera, Gazebo's;
    beside them the radar's two drawings (D-064)."""
    views = {c.id for c in cameras if c.group == reg.GROUP_SIMULATION}
    lenses = {c.id for c in cameras
              if c.group == reg.GROUP_SIMULATION and c.source == reg.SOURCE_SIM}
    assert lenses == {'sim_front_left', 'sim_front_right', 'sim_back_left',
                      'sim_back_right', 'sim_overhead', 'sim_wrist'}
    assert views - lenses == {'sim_radar', 'sim_sound_finder'}, views - lenses


def test_every_simulation_view_says_so_in_its_topic(cameras):
    """The sim shares a ROS domain with the camera Pi, so `ros2 topic list`
    shows both fleets at once. /cameras/sim_* is how a person reading it
    tells the views that exist nowhere but Gazebo from real cameras."""
    for camera in cameras:
        if camera.group == reg.GROUP_SIMULATION:
            assert camera.id.startswith('sim_'), camera.id


def test_both_sides_of_the_switch_have_cameras(cameras):
    """With an empty side the switch would lead to nothing."""
    groups = {c.group for c in cameras}
    assert groups == set(reg.GROUPS)
