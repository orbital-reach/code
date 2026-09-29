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
capture Pi so a launch file can read a YAML file. The three fields used here
(id, source, port_path) are held against the registry's own view by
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
TRANSPORT_RAW = 'raw'
TRANSPORT_COMPRESSED = 'compressed'


def registry_path(share_dir=None):
    """Where cameras.yaml lives, in arm_description's share directory."""
    if share_dir is None:
        share_dir = get_package_share_directory(REGISTRY_PACKAGE)
    return os.path.join(share_dir, REGISTRY_RELATIVE)


def usb_cameras(path=None):
    """
    Return every `source: usb` camera, in declaration order.

    Returns dicts with `id` and `device`. A camera with no port_path is
    skipped with a warning rather than launched against the wrong device:
    the registry rejects that combination outright, so reaching it here means
    the file was edited past its own validation.
    """
    path = path or registry_path()
    with open(path, encoding='utf-8') as handle:
        data = yaml.safe_load(handle) or {}

    cameras = []
    for entry in data.get('cameras') or ():
        if (entry or {}).get('source') != SOURCE_USB:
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
        cameras.append({
            'id': camera_id,
            'device': device,
            'transport': (entry.get('transport') or TRANSPORT_RAW).strip(),
        })
    return cameras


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
        'camera_info_url': options['camera_info_url'],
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


def compressed_params(camera, options):
    """
    Build usb_cam's parameters, for a compressed-transport camera.

    THIS IS D-016's PASS-THROUGH. pixel_format raw_mjpeg hands the camera's
    own JPEG straight out as sensor_msgs/CompressedImage with no decode on
    the capture board, which is the rule the whole camera architecture rests
    on: a decode-and-re-encode pipeline will not carry five streams on four
    ARM cores, and on this Pi it is a POWER problem before a throughput one -
    the board browned out twice under OpenCV MJPEG decode (section 6a) and
    once more under v4l2_camera's YUYV->rgb8 conversion.

    Note the parameter names differ from v4l2_camera's on purpose; they are
    usb_cam's. `frame_id`, not `camera_frame_id`. Separate `image_width` and
    `image_height`, not an `image_size` pair. And usb_cam HAS a framerate
    parameter, which v4l2_camera does not - so this is the only branch where
    frame rate is a bandwidth lever rather than whatever the driver settles
    on.

    camera_name is what usb_cam uses to look up a calibration file, so it is
    the camera's id: two cameras sharing one name would share one
    calibration, and these modules all report SerialNumber SN0001 already.
    """
    return {
        'video_device': device_for(camera),
        'pixel_format': options['compressed_pixel_format'],
        'image_width': options['image_width'],
        'image_height': options['image_height'],
        'framerate': float(options['framerate']),
        'frame_id': f'{camera["id"]}_optical_frame',
        'camera_name': camera['id'],
        'camera_info_url': options['camera_info_url'],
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
        return 'usb_cam', 'usb_cam_node_exe'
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
        'compressed_pixel_format': value('compressed_pixel_format'),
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
    return [camera_node(camera, options) for camera in cameras]


def generate_launch_description():
    return LaunchDescription([
        # 4:3 to match the simulated camera's framing. The IMX219's native
        # aspect is 4:3 and its 1080p mode is a 16:9 CROP with a different
        # field of view, so a 16:9 choice here would quietly stop sim and
        # hardware agreeing about what is in frame.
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
        # usb_cam's pass-through mode. NOT mjpeg2rgb, which decodes on the
        # capture board - the one thing D-016 forbids.
        DeclareLaunchArgument('compressed_pixel_format',
                              default_value='raw_mjpeg'),
        # Only usb_cam honours this; v4l2_camera has no frame-rate parameter.
        DeclareLaunchArgument('framerate', default_value='30.0'),
        DeclareLaunchArgument('auto_exposure', default_value='3'),
        DeclareLaunchArgument('exposure_time_absolute', default_value='157'),
        DeclareLaunchArgument('exposure_dynamic_framerate',
                              default_value='false'),
        OpaqueFunction(function=_spawn),
    ])
