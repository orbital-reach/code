#!/usr/bin/env python3
"""
Exit when a camera that WAS working stops, so a supervisor can restart it.

WHY THIS EXISTS, in one measured fact: `gscam` does not exit when its camera
fails. Pointed at a device that is not there it logs

    [FATAL] [gscam_publisher]: Failed to initialize gscam stream!

and then sits there forever, publishing nothing (measured on the camera Pi,
2026-09-29). `ros2 launch` does not exit either when one of its nodes dies. So
a service supervisor watching the PROCESS sees a healthy unit while the screen
shows nothing, which is the worst failure available: silent, and reported as
fine. Nothing short of watching for actual frames catches it.

WHAT IT WATCHES: `camera_info`, not images. Same publisher, same rate, ~200
bytes, and no JPEG decode - the reasoning is in cameras.yaml and
docs/station-contracts.md section 5, and this is the same signal the station
GUI judges liveness with, so the watchdog and the tile can never disagree
about which camera is up.

IT COUNTS MESSAGES, NOT TOPICS, and that distinction is load-bearing. An
earlier version of this comment claimed a failed gscam advertises no topics at
all. That was measured once and is WRONG: on 2026-09-29 both cameras failed on
a permission error and `ros2 topic list` showed

    /cameras/overhead/camera_info
    /cameras/overhead/image_raw/compressed

the whole time, while nothing was ever published on either. gscam creates its
publishers before it opens the device, so the node advertises and then fails.
**A topic in `ros2 topic list` proves a publisher exists, never that it has
sent anything** - which is why this subscribes and waits rather than asking
the graph what exists.

THE RESTART POLICY, and why it is asymmetric:

  - A camera that was publishing and STOPS  -> exit 1. Something transient
    happened: a USB reset, a yanked cable, a node that died. Restarting is
    the right remedy and usually works.

  - A camera that NEVER publishes -> log it, loudly and repeatedly, but keep
    running. A restart does not fix a camera that has never worked, and
    exiting would take the WORKING cameras down with it every few seconds.
    On an exhibit, one dead tile beats every tile flickering. The journal
    says which camera and for how long; the station shows it as STANDBY.

So this never restarts anything on its own. It exits, and whatever started it
decides - systemd's Restart=always in the usual case.

WITH --camera IT WATCHES ONE CAMERA, and that is how the service runs it since
2026-10-28. run_cameras.sh starts one launch and one watchdog per camera, so an
exit here retries that camera alone, and the asymmetry above stops mattering:
there are no working cameras to take down. So in that mode a camera that never
publishes is a failure too, retried after its grace. The change was asked for
because switching one camera off at the hub restarted the whole stack and
blacked out every tile; RESTART CAMERAS is the button for a full reset.
"""

import argparse
import os
import signal
import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rclpy.signals import SignalHandlerOptions

from sensor_msgs.msg import CameraInfo

import yaml

# cameras.yaml is the single source of truth for the camera list; this reads
# it rather than being told. The parse is deliberately the same shape as
# cameras.launch.py's usb_cameras(), and test_camera_service.py holds the two
# against each other so they cannot drift - the same two-way check
# test_camera_launch.py already makes against the station's registry.
REGISTRY_PACKAGE = 'arm_description'
REGISTRY_RELATIVE = os.path.join('config', 'cameras', 'cameras.yaml')
SOURCE_USB = 'usb'
# A usb camera is on the first camera Pi unless its `host` says otherwise
# (D-071). This board's own host comes from ARM_CAMERA_HOST, as in
# cameras.launch.py (D-077): `pi` when unset, `pi3` on the second Pi
# (retired 2026-12-08).
HOST_PI = 'pi'
HOST_ENV = 'ARM_CAMERA_HOST'


def this_host():
    """Return this board's `host` in cameras.yaml: ARM_CAMERA_HOST, or `pi`."""
    return (os.environ.get(HOST_ENV) or '').strip() or HOST_PI


# Long enough that a slow boot is not called a failure: the cameras take about
# 3 s from launch to "Started stream." on this board, and a cold boot with two
# of them is slower.
DEFAULT_GRACE_S = 45.0

# Five seconds of silence at ~18 fps is 90 missing frames. The station calls a
# tile stale after 1.5 s; this is deliberately looser, because the station is
# deciding what to DRAW and this is deciding whether to TEAR THE STACK DOWN.
DEFAULT_STALE_S = 8.0

# How often to repeat the complaint about a camera that has never appeared.
NAG_EVERY_S = 60.0

# The three things a camera can be. Named rather than booleans because the
# whole point of this file is that "never worked" and "stopped working" get
# DIFFERENT treatment, and a bool would flatten them back together.
VERDICT_OK = 'ok'
VERDICT_NEVER = 'never'
VERDICT_DEAD = 'dead'


def verdict(last, now, started, grace_s, stale_s):
    """
    Rule on one camera. Pure, so the policy is testable without a ROS graph.

    `last` is when it last published, or None if it never has.

      VERDICT_OK     nothing to say: publishing, or still inside its grace.
      VERDICT_NEVER  never published, and the grace period is over.
      VERDICT_DEAD   published once, then went silent for `stale_s`.

    Only DEAD justifies bringing the stack down - see the module docstring for
    why NEVER deliberately does not.
    """
    if last is None:
        return VERDICT_NEVER if now - started >= grace_s else VERDICT_OK
    return VERDICT_DEAD if now - last >= stale_s else VERDICT_OK


def registry_path(share_dir=None):
    """Where cameras.yaml lives, in arm_description's share directory."""
    if share_dir is None:
        from ament_index_python.packages import get_package_share_directory
        share_dir = get_package_share_directory(REGISTRY_PACKAGE)
    return os.path.join(share_dir, REGISTRY_RELATIVE)


def usb_camera_ids(path=None, host=None):
    """Return the id of every `source: usb` camera on this Pi, in declaration order."""
    path = path or registry_path()
    host = host or this_host()
    with open(path, encoding='utf-8') as handle:
        data = yaml.safe_load(handle) or {}

    ids = []
    for entry in data.get('cameras') or ():
        entry = entry or {}
        if entry.get('source') != SOURCE_USB:
            continue
        # One on the arm's Jetson (D-071), or on the other camera Pi
        # (D-077), is not launched on this board, so there is nothing here
        # to watch: arm_hardware's jetson_cameras, on the station host, and
        # the other Pi's own service retry those.
        if entry.get('host', HOST_PI) != host:
            continue
        camera_id = entry.get('id', '')
        # A usb camera with no port_path is skipped by cameras.launch.py and so
        # is never launched; watching for it would report a failure that is
        # really a configuration the launch file already declined to act on.
        if camera_id and (entry.get('port_path') or '').strip():
            ids.append(camera_id)
    return ids


def info_topic(camera_id):
    """The camera_info topic for a camera, per station-contracts.md section 5."""
    return f'/cameras/{camera_id}/camera_info'


class Watchdog(Node):
    """Tracks when each camera last published, and rules on it."""

    def __init__(self, camera_ids, grace_s, stale_s, exit_on_never=False):
        # One node name per camera when watching one: two watchdogs on one
        # graph with the same name would make every `ros2 node` answer ambiguous.
        name = 'camera_watchdog'
        if exit_on_never and len(camera_ids) == 1:
            name = f'camera_watchdog_{camera_ids[0]}'
        super().__init__(name)
        self._grace_s = grace_s
        self._stale_s = stale_s
        self._exit_on_never = exit_on_never
        self._started = time.monotonic()
        self._last = {camera_id: None for camera_id in camera_ids}
        self._nagged = {camera_id: 0.0 for camera_id in camera_ids}
        self.dead = None

        for camera_id in camera_ids:
            # Sensor-data QoS because that is what the station subscribes with
            # (bridge.py CAMERA_QOS) and what the drivers publish with. A
            # mismatch here would report every healthy camera as dead.
            self.create_subscription(
                CameraInfo,
                info_topic(camera_id),
                self._make_handler(camera_id),
                qos_profile_sensor_data,
            )
        self.get_logger().info(
            f'watching {len(camera_ids)} camera(s): {", ".join(camera_ids)}')

    def _make_handler(self, camera_id):
        def handler(_msg):
            first = self._last[camera_id] is None
            self._last[camera_id] = time.monotonic()
            if first:
                self.get_logger().info(f'{camera_id}: publishing')
        return handler

    def check(self):
        """Return True to keep going, False to exit. Sets self.dead."""
        now = time.monotonic()
        for camera_id, last in self._last.items():
            ruling = verdict(last, now, self._started,
                             self._grace_s, self._stale_s)
            if ruling == VERDICT_NEVER and self._exit_on_never:
                self.dead = camera_id
                self.get_logger().error(
                    f'{camera_id}: no camera_info after '
                    f'{now - self._started:.0f}s - it has never published. '
                    'Exiting so this camera alone is retried. Check the cable, '
                    'and journalctl for the driver error.')
                return False
            if ruling == VERDICT_NEVER:
                # Complain, but do NOT take the working cameras down with it.
                if now - self._nagged[camera_id] >= NAG_EVERY_S:
                    self._nagged[camera_id] = now
                    self.get_logger().error(
                        f'{camera_id}: no camera_info after '
                        f'{now - self._started:.0f}s - it has never '
                        'published. Not restarting: a restart does not fix a '
                        'camera that never worked, and would take the working '
                        'ones down with it. Check the cable, and journalctl '
                        'for the driver error.')
            elif ruling == VERDICT_DEAD:
                self.dead = camera_id
                what = ('this camera alone is retried' if self._exit_on_never
                        else 'the supervisor restarts the stack')
                self.get_logger().error(
                    f'{camera_id}: was publishing, silent for '
                    f'{now - last:.1f}s. Exiting so {what}.')
                return False
        return True


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument('--registry', default=None,
                        help='cameras.yaml to read (default: the installed one)')
    parser.add_argument('--grace', type=float, default=DEFAULT_GRACE_S,
                        help='seconds to allow for a camera to first publish')
    parser.add_argument('--stale', type=float, default=DEFAULT_STALE_S,
                        help='seconds of silence that counts as dead')
    parser.add_argument('--camera', default=None,
                        help='watch this camera only, and exit if it never '
                             'publishes as well as if it stops')
    parser.add_argument('--once', action='store_true',
                        help='check and exit, for tests')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv if argv is not None else sys.argv[1:])

    camera_ids = usb_camera_ids(args.registry)
    if not camera_ids:
        print('camera_watchdog: no usb cameras declared, nothing to watch',
              flush=True)
        return 0
    if args.camera is not None:
        if args.camera not in camera_ids:
            print(f'camera_watchdog: {args.camera} is not a usb camera in '
                  'cameras.yaml', flush=True)
            return 2
        camera_ids = [args.camera]

    # SIGTERM is how systemd stops this. Exit 0 for it: a deliberate stop is
    # not a failure, and Restart=always would otherwise fight `systemctl stop`.
    stopping = {'now': False}

    def on_term(_signum, _frame):
        stopping['now'] = True

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)

    # rclpy's own handlers would replace on_term above and shut the context
    # down under spin_once, which raised ExternalShutdownException into the
    # journal at every stop of the service (seen 2026-10-28).
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = Watchdog(camera_ids, args.grace, args.stale,
                    exit_on_never=args.camera is not None)
    healthy = True
    try:
        while rclpy.ok() and not stopping['now']:
            rclpy.spin_once(node, timeout_sec=0.5)
            healthy = node.check()
            if not healthy or args.once:
                break
    finally:
        node.destroy_node()
        rclpy.try_shutdown()

    return 0 if healthy else 1


if __name__ == '__main__':
    sys.exit(main())
