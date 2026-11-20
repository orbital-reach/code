"""
cameras.launch.py against the registry it reads, in both directions.

WHY THIS FILE EXISTS. cameras.launch.py parses cameras.yaml itself rather
than importing arm_station.cameras.registry, because that import would make
arm_bringup depend on arm_station and so on python3-pyqt5 - Qt on the capture
Pi to read a YAML file. That duplication is only safe if something holds the
two parsers against each other, which is what this file does. It is the same
shape as arm_teleop's test_joy_contract.py, and for the same reason.

Nothing here launches anything: camera_params() and usb_cameras() are plain
functions, so every contract rule is a one-line assertion with no ROS graph,
no display and no camera attached.

Before this file, NOTHING tested any launch file's camera content at all.
"""
import pathlib

import sys
import types

import pytest

HERE = pathlib.Path(__file__).resolve()
SRC = HERE.parents[2]                        # src/
LAUNCH = SRC / 'arm_bringup' / 'launch' / 'cameras.launch.py'
STATION = SRC / 'arm_station'
REAL_REGISTRY = SRC / 'arm_description' / 'config' / 'cameras' / 'cameras.yaml'

# Plain assertions, never pytest.skip. A wrong parents[N] that skipped would
# stand the whole file down silently - which has happened in this repo before
# (station-roadmap.md P3, "8 of its 21 tests silently stood down").
assert LAUNCH.is_file(), f'cameras.launch.py not found at {LAUNCH}'
assert STATION.is_dir(), f'arm_station not found at {STATION}'
assert REAL_REGISTRY.is_file(), f'cameras.yaml not found at {REAL_REGISTRY}'

if str(STATION) not in sys.path:
    sys.path.insert(0, str(STATION))
from arm_station.cameras import registry as reg  # noqa: E402,I100


def _load_launch():
    """
    Compile cameras.launch.py from source, every time.

    NOT importlib.util.spec_from_file_location + exec_module, which consults
    __pycache__ and will happily hand back a STALE compile of the launch file
    when the source is rewritten inside one mtime tick. That was not
    hypothetical: it made this file pass against the previous version of
    cameras.launch.py while the real one said something else - the same
    "green tests, wrong thing tested" shape the seed-mission and
    joy_contract packaging bugs had. Reading the text costs nothing here.
    """
    module = types.ModuleType('cameras_launch')

    module.__file__ = str(LAUNCH)
    code = compile(LAUNCH.read_text(encoding='utf-8'), str(LAUNCH), 'exec')
    exec(code, module.__dict__)  # noqa: S102 - our own file, read above
    return module


cams_launch = _load_launch()

OPTIONS = {
    'output_encoding': 'rgb8', 'pixel_format': 'YUYV',
    'image_width': 640, 'image_height': 480, 'camera_info_url': '',
    'framerate': 30.0,
    'auto_exposure': 3, 'exposure_time_absolute': 157,
    'exposure_dynamic_framerate': False,
}


def raw(camera_id='a'):
    return {'id': camera_id, 'device': '/d', 'transport': 'raw'}


def compressed(camera_id='a'):
    return {'id': camera_id, 'device': '/d', 'transport': 'compressed'}


@pytest.fixture(autouse=True, scope='module')
def _the_first_camera_pi():
    """Run as the first camera Pi, whatever this shell's ros.env says (D-077)."""
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv(cams_launch.HOST_ENV, raising=False)
        yield


@pytest.fixture(scope='module')
def declared():
    """Every camera in the shipped registry, through arm_station's parser."""
    import yaml
    return reg.from_dict(yaml.safe_load(REAL_REGISTRY.read_text('utf-8')))


@pytest.fixture(scope='module')
def spawned():
    """Every camera cameras.launch.py would start, from the same file."""
    return cams_launch.usb_cameras(str(REAL_REGISTRY))


# --- the constants the launch file mirrors -----------------------------

def test_the_port_path_prefix_matches_the_registry():
    assert cams_launch.PORT_PATH_PREFIX == reg.PORT_PATH_PREFIX


def test_the_usb_source_name_matches_the_registry():
    assert cams_launch.SOURCE_USB == reg.SOURCE_USB


def test_the_camera_pis_host_name_matches_the_registry():
    assert cams_launch.HOST_PI == reg.HOST_PI


def test_the_registry_is_looked_for_in_the_same_place():
    assert cams_launch.REGISTRY_PACKAGE == reg.REGISTRY_PACKAGE
    assert pathlib.PurePath(cams_launch.REGISTRY_RELATIVE) == \
        pathlib.PurePath(reg.REGISTRY_RELATIVE)


# --- which cameras get started -----------------------------------------

def test_exactly_the_usb_cameras_on_the_pi_are_started(declared, spawned):
    expected = [c.id for c in declared
                if c.source == reg.SOURCE_USB and c.host == reg.HOST_PI]
    assert [c['id'] for c in spawned] == expected


def test_no_camera_on_the_jetson_is_started_here(declared, spawned):
    """arm_hardware's jetson_cameras relays those (D-071); this board cannot open them."""
    on_jetson = {c.id for c in declared if c.host == reg.HOST_JETSON}
    assert on_jetson, 'no camera on the Jetson in cameras.yaml - this proves nothing'
    assert not on_jetson & {c['id'] for c in spawned}


def test_a_usb_camera_with_host_jetson_is_skipped(tmp_path):
    path = tmp_path / 'cameras.yaml'
    path.write_text(
        'cameras:\n'
        '  - id: here\n    source: usb\n    port_path: a\n'
        '  - id: there\n    source: usb\n    host: jetson\n    port_path: b\n'
        '    image_width: 8\n    image_height: 6\n'
        '  - id: here_too\n    source: usb\n    host: pi\n    port_path: c\n')
    assert [c['id'] for c in cams_launch.usb_cameras(str(path))] == ['here', 'here_too']


# --- two camera Pis (D-077) --------------------------------------------

TWO_PIS = (
    'cameras:\n'
    '  - id: first\n    source: usb\n    port_path: a\n'
    '  - id: second\n    source: usb\n    host: pi3\n    port_path: b\n'
    '  - id: arm\n    source: usb\n    host: jetson\n    port_path: c\n'
    '    image_width: 8\n    image_height: 6\n'
    '  - id: first_too\n    source: usb\n    host: pi\n    port_path: d\n')


def ids_on(path, **kwargs):
    return [c['id'] for c in cams_launch.usb_cameras(str(path), **kwargs)]


def test_each_camera_pi_starts_only_its_own_cameras(tmp_path, monkeypatch):
    """The second Pi names itself in its ros.env; the first need not."""
    path = tmp_path / 'cameras.yaml'
    path.write_text(TWO_PIS)
    assert ids_on(path) == ['first', 'first_too']
    monkeypatch.setenv(cams_launch.HOST_ENV, 'pi3')
    assert ids_on(path) == ['second']
    monkeypatch.setenv(cams_launch.HOST_ENV, 'pi')
    assert ids_on(path) == ['first', 'first_too']


def test_a_host_given_outright_wins_over_the_environment(tmp_path, monkeypatch):
    path = tmp_path / 'cameras.yaml'
    path.write_text(TWO_PIS)
    monkeypatch.setenv(cams_launch.HOST_ENV, 'pi3')
    assert ids_on(path, host='pi') == ['first', 'first_too']


@pytest.mark.parametrize('value', ['', '   '])
def test_an_empty_host_setting_is_the_first_camera_pi(monkeypatch, value):
    monkeypatch.setenv(cams_launch.HOST_ENV, value)
    assert cams_launch.this_host() == reg.HOST_PI


def test_the_host_setting_is_read_without_its_spaces(monkeypatch):
    monkeypatch.setenv(cams_launch.HOST_ENV, ' pi3 \n')
    assert cams_launch.this_host() == reg.HOST_PI3


def test_no_sim_camera_is_started(declared, spawned):
    started = {c['id'] for c in spawned}
    for camera in declared:
        if camera.source == reg.SOURCE_SIM:
            assert camera.id not in started


def test_the_shipped_registry_really_has_usb_cameras(spawned):
    """Otherwise every test above passes against an empty list."""
    assert spawned, 'no usb camera in cameras.yaml - these tests prove nothing'


def test_no_two_nodes_share_a_name(spawned):
    """
    The bug that made including camera.launch.xml twice impossible.

    Its node was name="wrist_camera" namespace="wrist_camera", both literal,
    so a second include collided. That is what forced D-009.
    """
    names = [c['id'] for c in spawned]

    assert len(names) == len(set(names))
    spaces = [cams_launch.camera_namespace(n) for n in names]
    assert len(spaces) == len(set(spaces))


# --- the two-way check against the registry's own view -----------------

def test_every_device_matches_what_the_registry_computes(declared, spawned):
    by_id = {c.id: c for c in declared}
    for started in spawned:
        assert started['device'] == by_id[started['id']].device


def test_every_cameras_own_size_matches_the_registry(declared, spawned):
    """A camera's own size reaches the launch exactly as the registry reads it."""
    by_id = {c.id: c for c in declared}
    for started in spawned:
        camera = by_id[started['id']]
        assert (started.get('image_width', 0), started.get('image_height', 0)) \
            == (camera.image_width, camera.image_height), camera.id


def test_no_camera_binds_a_device_number(spawned):
    """
    Bind by port path or not at all.

    /dev/videoN is not stable across boots, and these Arducams all report
    SerialNumber SN0001, so /dev/v4l/by-id/ holds one entry pair for
    whichever enumerated last and the other camera is silently absent.
    """
    for started in spawned:
        assert '/dev/video' not in started['device']
        assert started['device'].startswith(reg.PORT_PATH_PREFIX)


def test_namespace_and_frame_id_match_the_contract(declared, spawned):
    """
    Every started camera lands on its contract namespace and optical frame.

    The two drivers spell the frame parameter differently - v4l2_camera says
    camera_frame_id, gscam says frame_id - so this reads whichever the
    camera's transport produces rather than assuming one of them.
    """
    key = {cams_launch.TRANSPORT_COMPRESSED: 'frame_id'}
    by_id = {c.id: c for c in declared}
    for started in spawned:
        camera = by_id[started['id']]
        params = cams_launch.camera_params(started, OPTIONS)
        assert cams_launch.camera_namespace(camera.id) == camera.namespace
        assert params[key.get(started.get('transport'), 'camera_frame_id')] \
            == camera.frame_id


# --- the parameters that decide whether a picture can be drawn ---------

def test_the_output_encoding_is_one_the_station_can_draw():
    """
    Pin the encoding to one the station can actually draw.

    This is the quietest failure available: the driver runs, the topic
    publishes, frame_from_ros returns None for an encoding it does not
    know, and the tile ages to STANDBY with nothing saying why.
    """
    from arm_station.ui.camera_view import frame_from_ros  # noqa: F401
    import inspect
    source = inspect.getsource(frame_from_ros)
    params = cams_launch.camera_params({'id': 'x', 'device': '/d'}, OPTIONS)
    assert f"'{params['output_encoding']}'" in source


def test_the_capture_size_stays_four_three():
    """
    Keep the capture size 4:3.

    The IMX219's native aspect is 4:3 and its 1080p mode is a 16:9 CROP with
    a different field of view, so a 16:9 choice here silently stops sim and
    hardware agreeing about what is in frame.
    """
    description = cams_launch.generate_launch_description()
    defaults = {}
    for action in description.entities:
        name = getattr(action, 'name', None)
        if name in ('image_width', 'image_height'):
            defaults[name] = int(action.default_value[0].perform(None))
    assert defaults == {'image_width': 640, 'image_height': 480}
    width, height = defaults['image_width'], defaults['image_height']
    assert abs(width / height - 4 / 3) < 1e-9


def test_image_size_reaches_the_driver_as_two_integers():
    params = cams_launch.camera_params({'id': 'x', 'device': '/d'}, OPTIONS)
    assert params['image_size'] == [640, 480]
    assert all(isinstance(v, int) for v in params['image_size'])


# --- a camera's own size -----------------------------------------------------

def sized(camera_id='front_left'):
    return dict(compressed(camera_id), image_width=1920, image_height=1080)


def test_a_cameras_own_size_beats_the_launchs():
    """
    The Innomaker corners have no 1600x1200, which ros.env gives every camera.

    A pipeline with these caps, asking for a mode the camera lacks, stops
    "not-negotiated" (gst-launch-1.0 on the Pi, 2026-11-05), so the
    camera's own size must reach the caps.
    """
    big = dict(OPTIONS, image_width=1600, image_height=1200)
    config = cams_launch.camera_params(sized(), big)['gscam_config']
    assert 'image/jpeg,width=1920,height=1080,' in config


def test_a_camera_without_its_own_size_keeps_the_launchs():
    big = dict(OPTIONS, image_width=1600, image_height=1200)
    config = cams_launch.camera_params(compressed('overhead'), big)['gscam_config']
    assert 'image/jpeg,width=1600,height=1200,' in config


def test_a_raw_camera_gets_its_own_size_too():
    params = cams_launch.camera_params(
        dict(raw('x'), image_width=1280, image_height=720), OPTIONS)
    assert params['image_size'] == [1280, 720]


def test_a_cameras_own_size_picks_its_calibration(tmp_path):
    """A calibration holds at one size, so the lookup must use the one it runs at."""
    share = _share_with(tmp_path, 'front_left_1920x1080.yaml')
    options = cams_launch.camera_options(sized(), OPTIONS)
    assert cams_launch.camera_info_url(sized(), options, share).endswith(
        '/front_left_1920x1080.yaml')


def test_the_registry_size_reaches_the_launch_file(tmp_path):
    path = tmp_path / 'cameras.yaml'
    path.write_text('version: 1\ncameras:\n'
                    '  - id: a\n    source: usb\n    port_path: xyz\n'
                    '    image_width: 1920\n    image_height: 1080\n')
    started, = cams_launch.usb_cameras(str(path))
    assert (started['image_width'], started['image_height']) == (1920, 1080)


@pytest.mark.parametrize('size', [
    '    image_width: 1920\n',
    '    image_width: 1920\n    image_height: wide\n',
    '    image_width: 0\n    image_height: 1080\n',
])
def test_half_a_size_or_a_bad_one_is_skipped(tmp_path, size):
    """The registry refuses these; reaching them here means a hand edit past it."""
    path = tmp_path / 'cameras.yaml'
    path.write_text('version: 1\ncameras:\n'
                    '  - id: a\n    source: usb\n    port_path: xyz\n' + size)
    assert cams_launch.usb_cameras(str(path)) == []


# --- the skipping rule --------------------------------------------------

def test_a_usb_camera_with_no_port_path_is_skipped(tmp_path):
    """
    Skip a usb camera that names no port.

    The registry rejects that combination outright, so reaching it means the
    file was hand-edited past its own validation. Starting the node anyway
    would open whatever /dev/video0 happens to be.
    """
    bad = tmp_path / 'cameras.yaml'
    bad.write_text('version: 1\ncameras:\n'
                   '  - id: a\n    label: A\n    source: usb\n'
                   "    port_path: ''\n    description: d\n")
    assert cams_launch.usb_cameras(str(bad)) == []


def test_an_absolute_port_path_is_left_alone(tmp_path):
    bad = tmp_path / 'cameras.yaml'
    bad.write_text('version: 1\ncameras:\n'
                   '  - id: a\n    label: A\n    source: usb\n'
                   "    port_path: '/dev/v4l/by-path/xyz'\n    description: d\n")
    assert cams_launch.usb_cameras(str(bad))[0]['device'] == \
        '/dev/v4l/by-path/xyz'


def test_a_bare_port_path_gets_the_prefix(tmp_path):
    bad = tmp_path / 'cameras.yaml'
    bad.write_text('version: 1\ncameras:\n'
                   '  - id: a\n    label: A\n    source: usb\n'
                   "    port_path: 'xyz'\n    description: d\n")
    assert cams_launch.usb_cameras(str(bad))[0]['device'] == \
        '/dev/v4l/by-path/xyz'


# --- the driver seam: transport picks the driver, per camera ---------------

def test_the_transport_names_match_the_registry():
    assert cams_launch.TRANSPORT_RAW == reg.TRANSPORT_RAW
    assert cams_launch.TRANSPORT_COMPRESSED == reg.TRANSPORT_COMPRESSED


def test_a_raw_camera_gets_v4l2_camera():
    assert cams_launch.camera_driver(raw()) == ('v4l2_camera',
                                                'v4l2_camera_node')


def test_a_compressed_camera_gets_gscam():
    """
    gscam, not usb_cam, and not v4l2_camera.

    v4l2_camera cannot publish JPEG at all. usb_cam has a raw_mjpeg mode that
    looked right and produced ~95% green frames on these modules - see
    docs/camera-pipeline.md section 4.
    """
    assert cams_launch.camera_driver(compressed()) == ('gscam', 'gscam_node')


def test_a_camera_with_no_transport_is_raw():
    """The default has to be the old behaviour, or every entry moves at once."""
    assert cams_launch.camera_driver({'id': 'a', 'device': '/d'}) == \
        ('v4l2_camera', 'v4l2_camera_node')


def test_the_pipeline_neither_decodes_nor_encodes():
    """
    D-016's rule, as an assertion on the pipeline string.

    jpegenc would capture uncompressed video and compress it on the capture
    board - which is what gscam's own shipped example does, and the thing
    that browns this Pi out. jpegdec would decode it there.
    """
    pipeline = cams_launch.gst_pipeline(compressed(), OPTIONS)
    for forbidden in ('jpegenc', 'jpegdec', 'videoconvert', 'video/x-raw',
                      'avdec', 'decodebin'):
        assert forbidden not in pipeline, f'{forbidden} decodes or encodes'
    assert 'v4l2src' in pipeline and 'jpegparse' in pipeline


def test_the_pipeline_pins_the_capture_mode():
    """
    Caps are explicit so the driver cannot negotiate something else.

    These modules offer YUYV at the same resolutions and only 10 fps there,
    so without image/jpeg the pipeline can come up raw and slow while looking
    like it worked.
    """
    pipeline = cams_launch.gst_pipeline(compressed(), OPTIONS)
    assert 'image/jpeg' in pipeline
    assert 'width=640' in pipeline and 'height=480' in pipeline
    assert 'framerate=30/1' in pipeline


def test_the_pipeline_opens_the_resolved_device(tmp_path):
    node = tmp_path / 'video4'
    node.write_text('')
    link = tmp_path / 'by-path-entry'
    link.symlink_to('video4')
    pipeline = cams_launch.gst_pipeline(
        {'id': 'a', 'device': str(link), 'transport': 'compressed'}, OPTIONS)
    assert f'device={node}' in pipeline


def test_compressed_publishes_only_jpeg():
    """
    image_encoding jpeg is what stops gscam emitting a raw topic as well.

    A second, raw topic is not free: anything that subscribed to it would put
    a decode back on the capture board without saying so.
    """
    assert cams_launch.compressed_params(compressed(), OPTIONS)[
        'image_encoding'] == 'jpeg'


def test_every_compressed_camera_calibrates_under_its_own_name():
    """
    camera_name is how gscam finds a calibration file.

    Two cameras sharing one name would share one calibration, which is a live
    risk here: these modules all report SerialNumber SN0001.
    """
    params = cams_launch.compressed_params(compressed('side_left'), OPTIONS)
    assert params['camera_name'] == 'side_left'
    assert params['frame_id'] == 'side_left_optical_frame'


def test_the_compressed_topic_is_remapped_by_its_full_name():
    """
    The remap that only works one way.

    gscam publishes under a `camera/` sub-namespace. Remapping the base
    `camera/image_raw` moves camera_info but NOT the compressed topic, because
    image_transport's plugin builds its own name from the resolved base and
    the remap never reaches it - measured 2026-09-29.
    """
    remaps = dict(cams_launch.camera_remappings(compressed()))
    assert remaps['camera/image_raw/compressed'] == 'image_raw/compressed'
    assert remaps['camera/camera_info'] == 'camera_info'
    assert 'camera/image_raw' not in remaps


def test_a_raw_camera_needs_no_remapping():
    """v4l2_camera already publishes on the contract names."""
    assert cams_launch.camera_remappings(raw()) == []


def test_the_registry_transport_reaches_the_launch_file(tmp_path):
    bad = tmp_path / 'cameras.yaml'
    bad.write_text('version: 1\ncameras:\n'
                   '  - id: a\n    label: A\n    source: usb\n'
                   "    port_path: 'xyz'\n    transport: compressed\n"
                   '    description: d\n')
    started = cams_launch.usb_cameras(str(bad))
    assert started[0]['transport'] == 'compressed'
    assert cams_launch.camera_driver(started[0])[0] == 'gscam'


# --- by-path resolution: usb_cam cannot follow these symlinks --------------

def test_an_unresolvable_device_is_passed_through_unchanged():
    """
    A missing device must not become something else.

    realpath leaves a path that does not exist alone, so the driver fails with
    a clear "no such device" instead of quietly opening another camera.
    """
    camera = {'id': 'a', 'device': '/dev/v4l/by-path/not-a-real-camera',
              'transport': 'raw'}
    assert cams_launch.device_for(camera) == \
        '/dev/v4l/by-path/not-a-real-camera'


def test_a_by_path_symlink_is_resolved(tmp_path):
    """
    Follow a relative by-path symlink to the real device node.

    usb_cam prefixes /dev/ to the symlink's RELATIVE target instead of
    resolving it, so it opens `/dev/../../video0` and fails. v4l2_camera does
    resolve them, which is why this only appeared when the driver changed.
    """
    node = tmp_path / 'video0'
    node.write_text('')
    link_dir = tmp_path / 'by-path'
    link_dir.mkdir()
    link = link_dir / 'platform-usb-0:1.1.1:1.0-video-index0'
    link.symlink_to('../video0')            # relative, as the real ones are

    assert cams_launch.device_for({'id': 'a', 'device': str(link)}) == str(node)


def test_both_drivers_are_given_the_resolved_node(tmp_path):
    """
    Whichever driver runs, it is handed something it can actually open.

    They carry it differently - v4l2_camera takes a video_device parameter,
    gscam takes a GStreamer pipeline with the device inside it - so this
    checks the resolved node reaches both, not that they look alike.
    """
    node = tmp_path / 'video2'
    node.write_text('')
    link = tmp_path / 'by-path-entry'
    link.symlink_to('video2')

    cam_raw = {'id': 'a', 'device': str(link), 'transport': 'raw'}
    cam_jpeg = {'id': 'a', 'device': str(link), 'transport': 'compressed'}

    assert cams_launch.raw_params(cam_raw, OPTIONS)['video_device'] == str(node)
    assert f'device={node}' in \
        cams_launch.compressed_params(cam_jpeg, OPTIONS)['gscam_config']


def test_the_registry_entry_still_binds_by_port_path(spawned):
    """
    Resolution is a launch-time detail; the declared binding is unchanged.

    If this ever starts holding a /dev/videoN, the stable binding has been
    lost and a reboot can silently swap two cameras.
    """
    for started in spawned:
        assert started['device'].startswith(reg.PORT_PATH_PREFIX)
        assert '/dev/video' not in started['device']


# --- each camera's own calibration ------------------------------------------

def _share_with(tmp_path, *names):
    folder = tmp_path / 'config' / 'cameras' / 'calibration'
    folder.mkdir(parents=True)
    for name in names:
        (folder / name).write_text('image_width: 1\n', encoding='utf-8')
    return str(tmp_path)


def test_a_camera_gets_its_own_calibration_at_its_size(tmp_path):
    share = _share_with(tmp_path, 'overhead_1600x1200.yaml')
    big = dict(OPTIONS, image_width=1600, image_height=1200)
    url = cams_launch.camera_info_url({'id': 'overhead'}, big, share)
    assert url == f'file://{share}/config/cameras/calibration/overhead_1600x1200.yaml'


def test_a_calibration_made_at_another_size_is_not_used(tmp_path):
    """A lens calibration only holds at its own size: none beats a wrong one."""
    share = _share_with(tmp_path, 'overhead_1600x1200.yaml')
    assert cams_launch.camera_info_url({'id': 'overhead'}, OPTIONS, share) == ''


def test_another_cameras_calibration_is_not_used(tmp_path):
    share = _share_with(tmp_path, 'overhead_1600x1200.yaml')
    big = dict(OPTIONS, image_width=1600, image_height=1200)
    assert cams_launch.camera_info_url({'id': 'side_left'}, big, share) == ''


def test_a_camera_info_url_on_the_command_line_still_wins(tmp_path):
    share = _share_with(tmp_path, 'overhead_640x480.yaml')
    given = dict(OPTIONS, camera_info_url='file:///elsewhere.yaml')
    assert cams_launch.camera_info_url({'id': 'overhead'}, given, share) == \
        'file:///elsewhere.yaml'


def test_the_shipped_overhead_calibration_is_for_the_size_in_its_name():
    """The tag detector refuses a calibration whose size is not the picture's."""
    import yaml
    folder = SRC / 'arm_description' / 'config' / 'cameras' / 'calibration'
    files = sorted(folder.glob('*.yaml'))
    assert files, folder
    for path in files:
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
        camera_id, size = path.stem.rsplit('_', 1)
        assert data['camera_name'] == camera_id, path
        assert f'{data["image_width"]}x{data["image_height"]}' == size, path
        assert len(data['camera_matrix']['data']) == 9, path
