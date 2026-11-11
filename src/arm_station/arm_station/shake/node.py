"""The arm's shake, published as a camera (D-065).

    ros2 run arm_station shake_view

Keeps the last TRACE_S of the vibration sensor's windows, from
flashlight_driver's /station/vibration (arm_interfaces/Vibration), and
publishes shake/draw.py's picture of them on the camera contract
(station-contracts.md section 5), as object_radar does: the cameras window
needs nothing new, only the `shake` entry in cameras.yaml, `source: render`,
among the CAMERAS. Not among the SIMULATION views: the sensor is on the real
arm, and the twin has none.

**LIVE ONLY WHILE THE SENSOR'S WINDOWS ARRIVE.** camera_info, which liveness
is judged from, goes out only while /station/vibration has come within
STALE_S: the flashlight's board answering, with firmware that streams VIB.
Otherwise the tile reads STANDBY like an unplugged camera. A board with no
sensor on it still streams, and the picture then says so.

**DRAWN ONLY WHILE WATCHED**: a picture is made only while some tile
subscribes to it.

**THE MOTION SENSOR FIRST** (D-067): while the BNO055's samples arrive on
/station/imu (arm_interfaces/ImuSamples, from the same driver), the
picture is draw.imu_picture's, from them; otherwise the piezo's, as
before. Either arriving keeps the tile live. An arm_interfaces built before
ImuSamples leaves the piezo alone.
"""

from collections import deque
import signal
import sys
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import CameraInfo, Image

from arm_station.radar.node import image_msg
from arm_station.shake import draw

CAMERA_ID = 'shake'
# flashlight_driver's (arm_hardware), named here so arm_station needs no
# import of it: test_shake.py holds the two together.
VIBRATION_TOPIC = '/station/vibration'
IMU_TOPIC = '/station/imu'
RATE_HZ = 10.0
STALE_S = 1.0


class ShakeView(Node):

    def __init__(self, clock=time.monotonic):
        super().__init__('shake_view')
        from arm_interfaces.msg import Vibration
        self._now = clock
        self._window_s = draw.WINDOW_S
        keep = int(round(draw.TRACE_S / draw.WINDOW_S))
        self._low, self._high, self._mean = (deque(maxlen=keep) for _ in range(3))
        self._heard_at = None
        self._sample_s = draw.IMU_SAMPLE_S
        self._ax, self._ay, self._az = self._imu_lists(self._sample_s)
        self._imu_heard_at = None
        base = f'/cameras/{CAMERA_ID}/'
        self._image = self.create_publisher(Image, base + 'image_raw', 5)
        self._info = self.create_publisher(CameraInfo, base + 'camera_info', 5)
        self.create_subscription(Vibration, VIBRATION_TOPIC, self._on_vibration, 10)
        try:
            from arm_interfaces.msg import ImuSamples
        except ImportError:                 # an arm_interfaces built before D-067
            ImuSamples = None
        if ImuSamples is not None:
            self.create_subscription(ImuSamples, IMU_TOPIC, self._on_imu, 10)
        self.create_timer(1.0 / RATE_HZ, self.tick)
        self.get_logger().info(f'shake view: {CAMERA_ID}, from {VIBRATION_TOPIC}')

    def _on_vibration(self, msg) -> None:
        if msg.window_s > 0 and abs(msg.window_s - self._window_s) > 1e-6:
            # The board's window changed: what is kept no longer lines up.
            self._window_s = float(msg.window_s)
            keep = max(1, int(round(draw.TRACE_S / self._window_s)))
            self._low, self._high, self._mean = (deque(maxlen=keep) for _ in range(3))
        self._low.extend(msg.low_mv)
        self._high.extend(msg.high_mv)
        self._mean.extend(msg.mean_mv)
        self._heard_at = self._now()

    @staticmethod
    def _imu_lists(sample_s):
        keep = max(1, int(round(draw.TRACE_S / sample_s)))
        return tuple(deque(maxlen=keep) for _ in range(3))

    def _on_imu(self, msg) -> None:
        if msg.sample_s > 0 and abs(msg.sample_s - self._sample_s) > 1e-6:
            # The board's step changed: what is kept no longer lines up.
            self._sample_s = float(msg.sample_s)
            self._ax, self._ay, self._az = self._imu_lists(self._sample_s)
        self._ax.extend(msg.accel_x)
        self._ay.extend(msg.accel_y)
        self._az.extend(msg.accel_z)
        self._imu_heard_at = self._now()

    def _fresh(self, heard_at) -> bool:
        return heard_at is not None and self._now() - heard_at < STALE_S

    @property
    def imu_live(self) -> bool:
        return self._fresh(self._imu_heard_at)

    @property
    def live(self) -> bool:
        return self._fresh(self._heard_at) or self.imu_live

    def picture(self):
        if self.imu_live:
            return draw.imu_picture(list(self._ax), list(self._ay), list(self._az),
                                    self._sample_s)
        return draw.picture(list(self._low), list(self._high), list(self._mean),
                            self._window_s)

    def tick(self) -> None:
        if not self.live:
            return
        info = CameraInfo()
        info.header.stamp = self.get_clock().now().to_msg()
        info.header.frame_id = f'{CAMERA_ID}_optical_frame'
        info.width, info.height = draw.WIDTH, draw.HEIGHT
        self._info.publish(info)
        if self._image.get_subscription_count() == 0:
            return
        self._image.publish(image_msg(self.picture(), info.header))


def main(args=None):
    try:
        from arm_interfaces.msg import Vibration  # noqa: F401 - checked here
    except ImportError:
        print('shake_view: this arm_interfaces has no Vibration (D-065); '
              'build arm_interfaces', file=sys.stderr)
        return 1
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)
    stopping = []
    signal.signal(signal.SIGINT, lambda *_: stopping.append(1))
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    node = ShakeView()
    try:
        while not stopping and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.1)
    except ExternalShutdownException:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
