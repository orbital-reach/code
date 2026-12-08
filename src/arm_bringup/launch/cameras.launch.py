"""
One camera driver node per USB camera declared in cameras.yaml.

WHY THIS FILE IS PYTHON, when every other hand-written launch file here is
XML (CLAUDE.md prefers XML): XML launch has no iteration construct, so it
cannot spawn N nodes from a config file. D-009 makes this the one deliberate
exception and intends it to stay the only one. camera.launch.xml is a thin
wrapper around it.

THE CAMERA LIST IS NOT DUPLICATED HERE. arm_description's cameras.yaml is the
single source of truth (docs/station-contracts.md section 5); this file reads
it and turns each `source: usb` entry into a node. Adding a camera is an edit
to that file, not to this one.

WHY IT PARSES THE YAML INSTEAD OF IMPORTING arm_station.cameras.registry,
which already has a tested parser: that import would make arm_bringup depend
on arm_station, which exec_depends on python3-pyqt5 - installing Qt on the
capture Pi so a launch file can read a YAML file. The fields used here
(id, source, host, port_path, transport, and a camera's own image_width and
image_height) are held against the registry's own view by
test/test_camera_launch.py, in both directions, the way arm_teleop's
test_joy_contract.py holds the joy contract. That test is what makes the
duplication safe; do not drop it.

Topic names come out as docs/station-contracts.md section 5 requires:

    /cameras/<id>/image_raw         /cameras/<id>/camera_info
    frame_id: <id>_optical_frame

Measured end to end 2026-09-28: two Arducam 8MP modules on a powered hub on
the camera Pi, published from here, drawn by the station on the OptiPlex over
the wired link. 9.26 fps, 0.92 MB/frame, ~74 Mbps per camera at 640x480 rgb8.
See docs/camera-pipeline.md section 6a and section 9.
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

import yaml

# Mirrors arm_station.cameras.registry. test_camera_launch.py asserts these
# against it rather than trusting the comment.
REGISTRY_PACKAGE = 'arm_description'
REGISTRY_RELATIVE = os.path.join('config', 'cameras', 'cameras.yaml')
PORT_PATH_PREFIX = '/dev/v4l/by-path/'
SOURCE_USB = 'usb'
HOST_PI = 'pi'
TRANSPORT_RAW = 'raw'
TRANSPORT_COMPRESSED = 'compressed'

# Which `host` in cameras.yaml this board is (D-077): the camera Pi's
# ros.env names it, and station_env.sh exports it before this file is read.
# Unset or empty is the first camera Pi, `pi`. camera_watchdog.py reads the
# same variable, and test_camera_service.py holds the two together.
HOST_ENV = 'ARM_CAMERA_HOST'


def this_host():
    """Return this board's `host` in cameras.yaml: ARM_CAMERA_HOST, or `pi`."""
    return (os.environ.get(HOST_ENV) or '').strip() or HOST_PI


def registry_path(share_dir=None):
    """Where cameras.yaml lives, in arm_description's share directory."""
    if share_dir is None:
        share_dir = get_package_share_directory(REGISTRY_PACKAGE)
    return os.path.join(share_dir, REGISTRY_RELATIVE)


CALIBRATION_RELATIVE = os.path.join('config', 'cameras', 'calibration')


def camera_info_url(camera, options, share_dir=None):
    """
    Return the calibration a camera's driver should load, as a file:// URL.

    One camera_info_url given on the command line is the override and goes to
    every camera, as it always has. Otherwise each camera gets its own file,
    `<id>_<width>x<height>.yaml` in arm_description's config/cameras/
    calibration, if there is one: named by size because a lens calibration
    only holds at the size it was made at, so a camera run at another size
    gets none rather than a wrong one. None means K is zeros, and
    tag_detector then numbers tags without placing them.
    """
    if options['camera_info_url']:
        return options['camera_info_url']
    if share_dir is None:
        share_dir = get_package_share_directory(REGISTRY_PACKAGE)
    name = f'{camera["id"]}_{options["image_width"]}x{options["image_height"]}.yaml'
    path = os.path.join(share_dir, CALIBRATION_RELATIVE, name)
    return f'file://{path}' if os.path.isfile(path) else ''


def usb_cameras(path=None, host=None):
    """
    Return every `source: usb` camera on this camera Pi, in declaration order.

    That is every one whose `host` is this board's, `host` if given, else
    this_host(): `pi`, the default, on the first camera Pi, `pi3` on the
    second (D-077; that board retired 2026-12-08). One on the other Pi,
    or on the arm's Jetson (`host:
    jetson`, D-071), is skipped, since this board cannot open it.

    Returns dicts with `id`, `device` and `transport`, and `image_width` and
    `image_height` for a camera that gives its own size. A camera with no
    port_path, or half a size, is skipped with a warning rather than launched
    against the wrong device or at the wrong size: the registry rejects both
    outright, so reaching them here means the file was edited past its own
    validation.
    """
    path = path or registry_path()
    host = host or this_host()
    with open(path, encoding='utf-8') as handle:
        data = yaml.safe_load(handle) or {}

    cameras = []
    for entry in data.get('cameras') or ():
        if (entry or {}).get('source') != SOURCE_USB:
            continue
        # Plugged into another machine, not this board: the arm's Jetson
        # (D-071), whose cameras arm_hardware's jetson_cameras relays from
        # the station host, or the other camera Pi (D-077), whose own
        # service starts them. Waiting here for a port path that names
        # another machine's hub would wait forever.
        if entry.get('host', HOST_PI) != host:
            continue
        camera_id = entry.get('id', '')
        port_path = (entry.get('port_path') or '').strip()
        if not camera_id or not port_path:
            print(f'cameras.launch.py: skipping {camera_id or "<no id>"}: '
                  'a usb camera needs a port_path')
            continue
        # Bind by hub port path, never /dev/videoN: the numbering is not
        # stable across boots, and these Arducams all report SerialNumber
        # SN0001 so by-id holds only one of them (camera-pipeline.md 6a).
        device = port_path if port_path.startswith('/') \
            else PORT_PATH_PREFIX + port_path
        camera = {
            'id': camera_id,
            'device': device,
            'transport': (entry.get('transport') or TRANSPORT_RAW).strip(),
        }
        width, height = entry.get('image_width'), entry.get('image_height')
        if width is not None or height is not None:
            if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0
                       for v in (width, height)):
                print(f'cameras.launch.py: skipping {camera_id}: image_width '
                      'and image_height must both be whole numbers above 0')
                continue
            camera['image_width'], camera['image_height'] = width, height
        cameras.append(camera)
    return cameras


def camera_options(camera, options):
    """
    Return the options one camera runs with: its own size, if it has one.

    THE CAMERA'S OWN SIZE BEATS THE LAUNCH'S, because it is a fact about the
    module and the launch's is one number for every camera. The Pi's ros.env
    gives every camera 1600x1200, which the Innomaker corner cameras do not
    have at all (gst-launch-1.0 with these caps stops "not-negotiated"), and
    their 4:3 modes are crops of a 16:9 view, the reverse of the Arducam
    (docs/camera-pipeline.md s7).
    So the size reaches the caps filter and the calibration lookup alike.
    """
    if camera.get('image_width') and camera.get('image_height'):
        return dict(options, image_width=camera['image_width'],
                    image_height=camera['image_height'])
    return options


def raw_params(camera, options):
    """
    Build v4l2_camera's parameters, for a raw-transport camera.

    v4l2_camera CANNOT publish JPEG - its output_encoding accepts only
    rgb8/mono8/yuv422 variants and there is no MJPG anywhere in its library -
    so it is only ever the raw half. It is kept because YUYV -> rgb8 lands on
    the encoding the station already draws, which is what let the wire be
    proved before any decode path existed.

    output_encoding is pinned rather than left at the driver's default
    because it is what guarantees the published encoding is one the station's
    frame_from_ros can draw. Left unpinned, the driver's default becomes an
    untested dependency of the rendering path, and the failure is silent: a
    tile that never shows a picture and eventually reads STANDBY.

    It has NO frame-rate parameter, so the only bandwidth lever here is
    image_size. Measured 2026-09-28: 640x480 rgb8 cost ~74 Mbps per camera
    for 9.26 fps. compressed_params is roughly six times cheaper for three
    times the frame rate - see docs/camera-pipeline.md section 6a.
    """
    return {
        'video_device': device_for(camera),
        'output_encoding': options['output_encoding'],
        'pixel_format': options['pixel_format'],
        'image_size': [options['image_width'], options['image_height']],
        'camera_frame_id': f'{camera["id"]}_optical_frame',
        'camera_info_url': camera_info_url(camera, options),
        # Exposure. Defaults are what was measured working on 2026-09-28,
        # NOT what camera-pipeline.md section 6a recommends: 6a pins
        # auto_exposure to 1 (manual) to stop the sensor trading frame rate
        # for exposure, but exposure_dynamic_framerate already reads 0 on
        # these modules under this driver, and manual at 157 looked no better
        # than auto in the room it was tested in. Tune these to the
        # enclosure's lighting once it exists - 6a is right that enough light
        # is a hardware requirement, not a setting.
        'auto_exposure': options['auto_exposure'],
        'exposure_time_absolute': options['exposure_time_absolute'],
        'exposure_dynamic_framerate': options['exposure_dynamic_framerate'],
    }


def gst_pipeline(camera, options):
    """
    Build the GStreamer pipeline that carries one camera's native MJPEG.

    NO DECODE AND NO ENCODE ANYWHERE IN IT, which is the whole point: v4l2src
    hands over the camera's own JPEG, the caps filter pins the mode so the
    driver cannot quietly negotiate something else, and jpegparse only frames
    it. That is D-016's pass-through rule expressed as a pipeline.

    Do NOT add `jpegenc` here. gscam's shipped examples/v4ljpeg.launch.xml
    does `video/x-raw ! jpegenc`, which captures UNCOMPRESSED video and
    compresses it on the capture board - the opposite of what this is for,
    and the thing that browns the Pi out.

    The caps are explicit rather than left to negotiation because these
    modules offer YUYV at the same resolutions and only 10 fps there
    (camera-pipeline.md 6a); without `image/jpeg` the pipeline can come up
    raw and slow while looking like it worked.
    """
    return (f'v4l2src device={device_for(camera)} do-timestamp=true'
            f' ! image/jpeg,width={options["image_width"]}'
            f',height={options["image_height"]}'
            f',framerate={int(options["framerate"])}/1'
            f' ! jpegparse')


def compressed_params(camera, options):
    """
    Build gscam's parameters, for a compressed-transport camera.

    THIS IS D-016's PASS-THROUGH, and gscam is the second driver tried.
    usb_cam has a raw_mjpeg mode that looked right and produced frames which
    decode to ~95% solid green on these modules, with its decoding mode
    aborting outright; camera-pipeline.md section 4 has the elimination
    table. GStreamer reads the same camera and the same mode correctly.

    `image_encoding: jpeg` is what makes gscam publish CompressedImage and
    nothing else - it emits no raw image topic at all in this mode, so there
    is no second topic that could quietly put a decode back on the Pi.

    camera_name is the camera's id because it is what gscam uses to look up a
    calibration file. Two cameras sharing a name would share one calibration,
    which is a live risk here: these modules all report SerialNumber SN0001.
    """
    return {
        'gscam_config': gst_pipeline(camera, options),
        'image_encoding': 'jpeg',
        'camera_name': camera['id'],
        'camera_info_url': camera_info_url(camera, options),
        'frame_id': f'{camera["id"]}_optical_frame',
        'sync_sink': True,
        'use_gst_timestamps': True,
    }


def camera_params(camera, options):
    """
    Build the parameter dict for one camera's driver node.

    Split out from camera_node so it can be asserted on without launching
    anything or reaching into launch_ros internals: a Node does not expose
    its parameters, so a test that wanted them would be testing private
    attributes. This is the half worth pinning - every contract rule
    (namespace, frame_id, device binding, encoding) is visible here.
    """
    options = camera_options(camera, options)
    if camera.get('transport') == TRANSPORT_COMPRESSED:
        return compressed_params(camera, options)
    return raw_params(camera, options)


def camera_driver(camera):
    """
    Return (package, executable) for a camera, chosen by its transport.

    THIS AND camera_params ARE THE DRIVER SEAM. The transport field in
    cameras.yaml decides, per camera, so the fleet can be mixed and the
    cameras themselves can be swapped later without touching code here.
    """
    if camera.get('transport') == TRANSPORT_COMPRESSED:
        return 'gscam', 'gscam_node'
    return 'v4l2_camera', 'v4l2_camera_node'


def device_for(camera):
    """
    Resolve a camera's by-path binding to the device node a driver can open.

    THE PORT PATH STAYS THE SOURCE OF TRUTH - this only resolves it, at launch,
    for drivers that cannot. cameras.yaml still binds by hub port, which is the
    rule that matters: /dev/videoN is not stable across boots, and these
    Arducams all report SerialNumber SN0001 so /dev/v4l/by-id/ holds an entry
    for only one of them.

    WHY IT IS NEEDED: usb_cam does not follow these symlinks. /dev/v4l/by-path/
    entries point at a RELATIVE target (`../../video0`), and usb_cam prefixes
    /dev/ to it rather than resolving it, so it tries to open
    `/dev/../../video0` - which is `/video0` - and reports:

        Device specified is not available or is not a vaild V4L2 device

    v4l2_camera resolves them correctly, which is exactly why this went
    unnoticed until the driver changed. Resolving for BOTH drivers on purpose:
    a difference that exists only on one branch is a trap for whoever touches
    the other one next.

    Resolving at launch is safe because the driver holds the fd afterwards -
    renumbering later cannot move a camera that is already open, and a camera
    that is unplugged needs its node restarted regardless. On a machine where
    the device is absent, realpath returns the path unchanged and the driver
    fails with a clear "no such device" rather than silently opening another
    camera.
    """
    return os.path.realpath(camera['device'])


def camera_namespace(camera_id):
    """Contract namespace for a camera - docs/station-contracts.md section 5."""
    return f'/cameras/{camera_id}'


def camera_remappings(camera):
    """
    Return the remappings that put a driver on the contract topic names.

    gscam publishes under a `camera/` sub-namespace of its own -
    `<ns>/camera/image_raw/compressed` and `<ns>/camera/camera_info` - which
    is not what docs/station-contracts.md section 5 says, so it is remapped
    rather than the contract being bent around one driver.

    THE COMPRESSED TOPIC MUST BE REMAPPED BY ITS FULL NAME. Remapping the
    base `camera/image_raw` moves camera_info but NOT the compressed topic,
    because image_transport's plugin builds its own name from the resolved
    base and the remap never reaches it. Measured 2026-09-29: remapping the
    base alone left `/cameras/overhead/camera/image_raw/compressed` in place.

    v4l2_camera already publishes on the right names and needs none of this.
    """
    if camera.get('transport') != TRANSPORT_COMPRESSED:
        return []
    return [('camera/image_raw/compressed', 'image_raw/compressed'),
            ('camera/camera_info', 'camera_info')]


def camera_node(camera, options):
    """
    Build the driver node for one camera.

    THIS FUNCTION IS THE DRIVER SEAM. It is the whole surface that changes if
    v4l2_camera is swapped for an MJPEG pass-through driver (D-016), so keep
    everything driver-specific inside it.

    v4l2_camera is deliberate but temporary. It cannot publish JPEG at all -
    its output_encoding accepts only rgb8/mono8/yuv422_yuy2/yuv422 - so it
    decodes on the Pi, which is exactly what D-016 forbids at five cameras.
    It is here because YUYV -> rgb8 lands on the encoding the station already
    draws, so the wire was proved with no new station code. Measured cost:
    ~74 Mbps per camera for 9.26 fps at 640x480, against ~12.5 Mbps for
    27.3 fps at 1600x1200 for MJPEG in section 6a. That gap is the argument
    for the swap, not a reason to trust these numbers as final.

    output_encoding is pinned rather than left at the driver's default
    because it is what guarantees the published encoding is one the station's
    frame_from_ros can draw. Left unpinned, the driver's default becomes an
    untested dependency of the rendering path, and the failure is silent: a
    tile that never shows a picture and eventually reads STANDBY.
    """
    package, executable = camera_driver(camera)
    return Node(
        package=package,
        executable=executable,
        name=camera['id'],
        namespace=camera_namespace(camera['id']),
        output='screen',
        parameters=[camera_params(camera, options)],
        remappings=camera_remappings(camera),
    )


def _spawn(context, *_args, **_kwargs):
    def value(name):
        return LaunchConfiguration(name).perform(context)

    options = {
        'output_encoding': value('output_encoding'),
        'pixel_format': value('pixel_format'),
        'image_width': int(value('image_width')),
        'image_height': int(value('image_height')),
        'camera_info_url': value('camera_info_url'),
        'framerate': float(value('framerate')),
        'auto_exposure': int(value('auto_exposure')),
        'exposure_time_absolute': int(value('exposure_time_absolute')),
        'exposure_dynamic_framerate':
            value('exposure_dynamic_framerate').lower() in ('1', 'true', 'yes'),
    }

    cameras = usb_cameras()
    if not cameras:
        print('cameras.launch.py: no camera in cameras.yaml has source: usb, '
              'so nothing is started. This is not an error - it is what the '
              'shipped registry says until real cameras are bound to ports.')
    wanted = value('camera')
    if wanted:
        cameras = only_camera(cameras, wanted)
    return [camera_node(camera, options) for camera in cameras]


def only_camera(cameras, camera_id):
    """
    Keep just one camera, for run_cameras.sh's one-launch-per-camera loop.

    ONE LAUNCH PER CAMERA IS WHAT KEEPS A DROPPED CAMERA FROM TAKING THE OTHERS
    DOWN. The service used to run every camera in one launch and restart all of
    it when any one stopped, so switching one off at the hub blacked out every
    tile (2026-10-28). An id that is not a usb camera starts nothing, loudly,
    rather than falling back to all of them.
    """
    kept = [camera for camera in cameras if camera['id'] == camera_id]
    if not kept:
        print(f'cameras.launch.py: camera:={camera_id} is not a usb camera in '
              'cameras.yaml, so nothing is started.')
    return kept


def generate_launch_description():
    return LaunchDescription([
        # 4:3 to match the simulated camera's framing. The IMX219's native
        # aspect is 4:3 and its 1080p mode is a 16:9 CROP with a different
        # field of view, so a 16:9 choice here would quietly stop sim and
        # hardware agreeing about what is in frame. A camera that gives its
        # own image_width and image_height in cameras.yaml runs at those
        # instead (camera_options): the Innomaker corner cameras do.
        DeclareLaunchArgument('image_width', default_value='640'),
        DeclareLaunchArgument('image_height', default_value='480'),
        # YUYV is all v4l2_camera can capture; see camera_node's docstring.
        DeclareLaunchArgument('pixel_format', default_value='YUYV'),
        DeclareLaunchArgument('output_encoding', default_value='rgb8'),
        # Empty until someone runs camera_calibration against the real lens,
        # at which point v4l2_camera warns once and publishes a guess. The
        # calibration belongs in arm_description/config, never under install/,
        # which colcon build wipes.
        DeclareLaunchArgument('camera_info_url', default_value=''),
        # Only the compressed branch honours this - v4l2_camera has no
        # frame-rate parameter at all, so on the raw branch image_width and
        # image_height are the only bandwidth levers.
        DeclareLaunchArgument('framerate', default_value='30.0'),
        DeclareLaunchArgument('auto_exposure', default_value='3'),
        DeclareLaunchArgument('exposure_time_absolute', default_value='157'),
        DeclareLaunchArgument('exposure_dynamic_framerate',
                              default_value='false'),
        # Empty starts every usb camera; an id starts that one only.
        DeclareLaunchArgument('camera', default_value=''),
        OpaqueFunction(function=_spawn),
    ])
