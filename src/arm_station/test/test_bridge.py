"""A ROS message has to cross a thread boundary and arrive as a Qt signal.

This is the one mechanism the whole GUI rests on, and it is the one most likely
to break silently: a signal emitted from the executor thread that never reaches
the main thread looks exactly like a stack that never became ready. So it is
tested against a real publisher rather than a mock.
"""

import time

import pytest
import rclpy
from rclpy.node import Node
from std_msgs.msg import Bool

from arm_station.ros.bridge import LATCHED, StationBridge


@pytest.fixture
def ros_context():
    rclpy.init()
    yield
    if rclpy.ok():
        rclpy.shutdown()


def test_ready_message_arrives_as_a_qt_signal(qapp, ros_context):
    received = []
    bridge = StationBridge(node_name='station_gui_under_test')
    bridge.ready_changed.connect(received.append)
    bridge.start()

    publisher_node = Node('station_ready_test_publisher')
    publisher = publisher_node.create_publisher(Bool, '/station/ready', LATCHED)

    deadline = time.time() + 10.0
    while time.time() < deadline and not received:
        publisher.publish(Bool(data=True))
        rclpy.spin_once(publisher_node, timeout_sec=0.05)
        qapp.processEvents()

    publisher_node.destroy_node()
    bridge.stop()

    assert received, 'no ready signal reached the Qt thread within 10 s'
    assert received[0] is True


def test_stop_is_safe_before_start(qapp, ros_context):
    StationBridge(node_name='never_started').stop()


def _pump(qapp, node, predicate, send=None, timeout=10.0):
    """Spin ROS and Qt together until `predicate` holds, or give up."""
    deadline = time.time() + timeout
    while time.time() < deadline and not predicate():
        if send is not None:
            send()
        rclpy.spin_once(node, timeout_sec=0.05)
        qapp.processEvents()
    return predicate()


# --- P3: the control panel's two directions -------------------------------

def test_the_panel_reaches_the_arm_on_joy(qapp, ros_context):
    """Invariant 4: the panel is a /joy publisher like any other."""
    from sensor_msgs.msg import Joy
    from rclpy.qos import qos_profile_sensor_data

    received = []
    bridge = StationBridge(node_name='station_gui_joy_test')
    bridge.start()

    listener = Node('joy_listener_test')
    listener.create_subscription(Joy, '/joy', received.append,
                                 qos_profile_sensor_data)

    axes = [0.0] * 10
    axes[0] = 0.5
    buttons = [0] * 15
    buttons[6] = 1
    arrived = _pump(qapp, listener, lambda: bool(received),
                    send=lambda: bridge.publish_joy(axes, buttons))

    listener.destroy_node()
    bridge.stop()

    assert arrived, 'no /joy message left the station within 10 s'
    assert received[0].axes[0] == pytest.approx(0.5)
    assert received[0].buttons[6] == 1


def test_a_joy_message_is_stamped(qapp, ros_context):
    """An unstamped Joy reads as time zero, which is always stale."""
    from sensor_msgs.msg import Joy
    from rclpy.qos import qos_profile_sensor_data

    received = []
    bridge = StationBridge(node_name='station_gui_stamp_test')
    bridge.start()
    listener = Node('joy_stamp_listener_test')
    listener.create_subscription(Joy, '/joy', received.append,
                                 qos_profile_sensor_data)

    _pump(qapp, listener, lambda: bool(received),
          send=lambda: bridge.publish_joy([0.0] * 10, [0] * 15))

    listener.destroy_node()
    bridge.stop()

    assert received, 'nothing arrived'
    stamp = received[0].header.stamp
    assert stamp.sec or stamp.nanosec, 'the message went out unstamped'


def test_the_arms_mode_arrives_as_a_qt_signal(qapp, ros_context):
    """The panel is drawn from this, never from what the dropdown asked for."""
    from std_msgs.msg import String

    received = []
    bridge = StationBridge(node_name='station_gui_mode_test')
    bridge.mode_changed.connect(received.append)
    bridge.start()

    publisher_node = Node('mode_test_publisher')
    publisher = publisher_node.create_publisher(
        String, '/arm_teleop/mode', LATCHED)

    arrived = _pump(qapp, publisher_node, lambda: bool(received),
                    send=lambda: publisher.publish(String(data='HEAD')))

    publisher_node.destroy_node()
    bridge.stop()

    assert arrived, 'no mode signal reached the Qt thread within 10 s'
    assert received[0] == 'HEAD'


def test_asking_for_a_mode_publishes_set_mode(qapp, ros_context):
    from std_msgs.msg import String

    received = []
    bridge = StationBridge(node_name='station_gui_setmode_test')
    bridge.start()

    listener = Node('set_mode_listener_test')
    listener.create_subscription(String, '/arm_teleop/set_mode',
                                 received.append, 10)

    arrived = _pump(qapp, listener, lambda: bool(received),
                    send=lambda: bridge.request_mode('JOINT_EDIT'))

    listener.destroy_node()
    bridge.stop()

    assert arrived, 'set_mode never left the station'
    assert received[0].data == 'JOINT_EDIT'


def test_the_latched_state_topics_arrive(qapp, ros_context):
    """halted and enclosure light the switches, and only they do."""
    halted, enclosure = [], []
    bridge = StationBridge(node_name='station_gui_state_test')
    bridge.halted_changed.connect(halted.append)
    bridge.enclosure_changed.connect(enclosure.append)
    bridge.start()

    publisher_node = Node('state_test_publisher')
    halt_pub = publisher_node.create_publisher(
        Bool, '/arm_teleop/halted', LATCHED)
    wall_pub = publisher_node.create_publisher(
        Bool, '/arm_teleop/enclosure', LATCHED)

    def send():
        halt_pub.publish(Bool(data=True))
        wall_pub.publish(Bool(data=False))

    arrived = _pump(qapp, publisher_node,
                    lambda: bool(halted) and bool(enclosure), send=send)

    publisher_node.destroy_node()
    bridge.stop()

    assert arrived, 'the latched state topics never reached the Qt thread'
    assert halted[0] is True
    assert enclosure[0] is False


def test_the_arms_speed_arrives_as_a_qt_signal(qapp, ros_context):
    """The speed row is lit from this, never from the click."""
    from std_msgs.msg import String

    received = []
    bridge = StationBridge(node_name='station_gui_speed_test')
    bridge.speed_changed.connect(received.append)
    bridge.start()

    publisher_node = Node('speed_test_publisher')
    publisher = publisher_node.create_publisher(
        String, '/arm_teleop/speed', LATCHED)

    arrived = _pump(qapp, publisher_node, lambda: bool(received),
                    send=lambda: publisher.publish(String(data='fast')))

    publisher_node.destroy_node()
    bridge.stop()

    assert arrived, 'no speed signal reached the Qt thread within 10 s'
    assert received[0] == 'fast'


def test_the_grippers_state_arrives_though_sent_before_the_station_opened(
        qapp, ros_context):
    """OPEN and CLOSE are lit from it; latched, so a later station hears it."""
    from arm_teleop.gripper_teleop import GRIPPER_CLOSING, GRIPPER_STATE_TOPIC
    from rclpy.qos import DurabilityPolicy, QoSProfile
    from std_msgs.msg import String

    publisher_node = Node('gripper_state_test_publisher')
    # gripper_teleop's own QoS, as its __init__ builds it.
    publisher = publisher_node.create_publisher(
        String, GRIPPER_STATE_TOPIC,
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    publisher.publish(String(data=GRIPPER_CLOSING))     # once, and never again

    received = []
    bridge = StationBridge(node_name='station_gui_gripper_test')
    bridge.gripper_state_changed.connect(received.append)
    bridge.start()

    arrived = _pump(qapp, publisher_node, lambda: bool(received))

    publisher_node.destroy_node()
    bridge.stop()

    assert arrived, 'the latched gripper state never reached the Qt thread'
    assert received == [GRIPPER_CLOSING]


def test_publishing_before_start_is_safe(qapp, ros_context):
    """station_app --no-ros never starts the bridge, but the timer may tick."""
    bridge = StationBridge(node_name='never_started_joy')
    bridge.publish_joy([0.0] * 10, [0] * 15)
    bridge.request_mode('CARTESIAN')


# --- P4: camera feeds ------------------------------------------------------

def _rgb8_message(width=4, height=3, fill=200):
    from sensor_msgs.msg import Image
    msg = Image()
    msg.width, msg.height = width, height
    msg.encoding = 'rgb8'
    msg.step = width * 3
    msg.data = bytes([fill]) * (msg.step * height)
    return msg


def test_a_camera_frame_arrives_as_a_qimage(qapp, ros_context):
    """Converted at the boundary: nothing in ui/ imports a message type."""
    from sensor_msgs.msg import Image
    from rclpy.qos import qos_profile_sensor_data

    from arm_station.cameras.registry import Camera

    camera = Camera(id='overhead', label='Overhead')
    received = []
    bridge = StationBridge(node_name='station_gui_cam_test', cameras=[camera])
    bridge.camera_frame.connect(lambda cid, img: received.append((cid, img)))
    bridge.start()

    publisher_node = Node('camera_test_publisher')
    publisher = publisher_node.create_publisher(
        Image, camera.image_topic, qos_profile_sensor_data)

    arrived = _pump(qapp, publisher_node, lambda: bool(received),
                    send=lambda: publisher.publish(_rgb8_message()))

    publisher_node.destroy_node()
    bridge.stop()

    assert arrived, 'no camera frame reached the Qt thread within 10 s'
    camera_id, image = received[0]
    assert camera_id == 'overhead'
    assert image.width() == 4 and image.height() == 3


def test_camera_info_is_what_reports_liveness(qapp, ros_context):
    """Contracts section 5: liveness from info, never from images."""
    from sensor_msgs.msg import CameraInfo
    from rclpy.qos import qos_profile_sensor_data

    from arm_station.cameras.registry import Camera

    camera = Camera(id='overhead', label='Overhead')
    seen = []
    bridge = StationBridge(node_name='station_gui_info_test', cameras=[camera])
    bridge.camera_info.connect(seen.append)
    bridge.start()

    publisher_node = Node('camera_info_test_publisher')
    publisher = publisher_node.create_publisher(
        CameraInfo, camera.info_topic, qos_profile_sensor_data)

    arrived = _pump(qapp, publisher_node, lambda: bool(seen),
                    send=lambda: publisher.publish(CameraInfo()))

    publisher_node.destroy_node()
    bridge.stop()

    assert arrived, 'no camera_info reached the Qt thread'
    assert seen[0] == 'overhead'


def test_a_simulation_view_is_subscribed_only_while_watched(qapp, ros_context):
    """An unshown group must hold no subscription at all.

    Gazebo's cameras are always_on 0 behind lazy bridges, so a subscriber is
    the only thing that makes one render. Counted from a second node, which
    sees the graph the way the bridge's lazy side does.
    """
    from arm_station.cameras.registry import GROUP_SIMULATION, Camera

    real = Camera(id='watch_test_real', label='Real')
    sim = Camera(id='watch_test_sim', label='Sim', group=GROUP_SIMULATION)
    bridge = StationBridge(node_name='station_gui_watch_test',
                           cameras=[real, sim])
    bridge.start()
    observer = Node('camera_watch_observer')

    def subscribers(camera):
        return (observer.count_subscribers(camera.image_topic),
                observer.count_subscribers(camera.info_topic))

    try:
        assert _pump(qapp, observer, lambda: subscribers(real) == (1, 1)), \
            'the exhibit cameras were never subscribed'
        assert subscribers(sim) == (0, 0), \
            'a simulation view was subscribed before anything showed it'

        bridge.watch_group(GROUP_SIMULATION, True)
        assert _pump(qapp, observer, lambda: subscribers(sim) == (1, 1)), \
            f'showing the simulation views did not subscribe them: {subscribers(sim)}'

        bridge.watch_group(GROUP_SIMULATION, False)
        assert _pump(qapp, observer, lambda: subscribers(sim) == (0, 0)), \
            f'hiding the simulation views left subscriptions: {subscribers(sim)}'
        assert subscribers(real) == (1, 1), 'the switch took the real cameras with it'
    finally:
        observer.destroy_node()
        bridge.stop()


def test_watching_before_start_is_remembered(qapp, ros_context):
    """station_app may flip the switch before the bridge's node exists."""
    from arm_station.cameras.registry import GROUP_SIMULATION, Camera

    sim = Camera(id='watch_early_sim', label='Sim', group=GROUP_SIMULATION)
    bridge = StationBridge(node_name='station_gui_watch_early', cameras=[sim])
    bridge.watch_group(GROUP_SIMULATION, True)
    bridge.start()
    observer = Node('camera_watch_early_observer')
    try:
        assert _pump(qapp, observer,
                     lambda: observer.count_subscribers(sim.info_topic) == 1)
    finally:
        observer.destroy_node()
        bridge.stop()


def test_an_encoding_we_cannot_draw_emits_nothing(qapp):
    """A tile then ages out to STANDBY, which is the honest answer."""
    from arm_station.ui.camera_view import frame_from_ros

    msg = _rgb8_message()
    msg.encoding = 'bayer_rggb8'
    assert frame_from_ros(msg) is None


def test_a_bgr_frame_is_not_shown_with_swapped_colours(qapp):
    from arm_station.ui.camera_view import frame_from_ros

    msg = _rgb8_message()
    msg.encoding = 'bgr8'
    # One pure-red pixel, written in BGR byte order.
    msg.width = msg.height = 1
    msg.step = 3
    msg.data = bytes([0, 0, 255])
    image = frame_from_ros(msg)
    assert image is not None
    assert image.pixelColor(0, 0).red() == 255, 'blue and red came out swapped'


# --- MJPEG: the compressed path (D-016) ------------------------------------

def _jpeg_message(width=24, height=18):
    """A real JPEG in a real CompressedImage, encoded in-process."""
    from PyQt5.QtCore import QBuffer, QByteArray
    from PyQt5.QtGui import QImage
    from sensor_msgs.msg import CompressedImage

    source = QImage(width, height, QImage.Format_RGB888)
    source.fill(0x3366cc)
    store = QByteArray()
    buffer = QBuffer(store)
    buffer.open(QBuffer.WriteOnly)
    assert source.save(buffer, 'JPEG'), 'this Qt cannot write JPEG'
    buffer.close()

    msg = CompressedImage()
    msg.format = 'jpeg'
    msg.data = bytes(store)
    return msg


def test_a_compressed_frame_arrives_as_a_qimage(qapp, ros_context):
    """
    The whole MJPEG path, end to end, with no camera attached.

    usb_cam in raw_mjpeg publishes CompressedImage and no raw topic at all,
    so this is the only subscription that would ever see a picture from the
    capture Pi.
    """
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import CompressedImage

    from arm_station.cameras.registry import Camera, TRANSPORT_COMPRESSED

    camera = Camera(id='overhead', label='Overhead',
                    transport=TRANSPORT_COMPRESSED)
    received = []
    bridge = StationBridge(node_name='station_gui_jpeg_test', cameras=[camera])
    bridge.camera_frame.connect(lambda cid, img: received.append((cid, img)))
    bridge.start()

    publisher_node = Node('jpeg_test_publisher')
    publisher = publisher_node.create_publisher(
        CompressedImage, camera.compressed_topic, qos_profile_sensor_data)

    arrived = _pump(qapp, publisher_node, lambda: bool(received),
                    send=lambda: publisher.publish(_jpeg_message()))

    publisher_node.destroy_node()
    bridge.stop()

    assert arrived, 'no compressed frame reached the Qt thread within 10 s'
    camera_id, image = received[0]
    assert camera_id == 'overhead'
    assert (image.width(), image.height()) == (24, 18)


def test_a_raw_camera_does_not_listen_on_the_compressed_topic(qapp,
                                                              ros_context):
    """
    The regression that would read as WAITING forever.

    If the station subscribed raw while the Pi published only compressed,
    camera_info would still arrive, so is_live stays true, is_stalled returns
    true, and every tile says WAITING - "coming back on its own" - about a
    feed that never will. Transport has to actually pick the topic.
    """
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import CompressedImage

    from arm_station.cameras.registry import Camera

    camera = Camera(id='overhead', label='Overhead')      # default: raw
    assert camera.subscribe_topic == camera.image_topic

    received = []
    bridge = StationBridge(node_name='station_gui_mismatch_test',
                           cameras=[camera])
    bridge.camera_frame.connect(lambda cid, img: received.append((cid, img)))
    bridge.start()

    publisher_node = Node('mismatch_test_publisher')
    publisher = publisher_node.create_publisher(
        CompressedImage, camera.compressed_topic, qos_profile_sensor_data)

    _pump(qapp, publisher_node, lambda: bool(received),
          send=lambda: publisher.publish(_jpeg_message()), timeout=2.0)

    publisher_node.destroy_node()
    bridge.stop()

    assert not received, ('a raw-transport camera took pictures off the '
                          'compressed topic')


def test_the_starfield_waits_for_an_rviz_started_later(qapp, ros_context):
    """station_arm.rviz's sky. The station's RViz starts after the bridge, and
    the stars are sent once, so they have to be latched: a subscriber that
    turns up afterwards still gets them."""
    from visualization_msgs.msg import MarkerArray

    from arm_station.ros.starfield import STARFIELD_TOPIC

    bridge = StationBridge(node_name='station_gui_starfield_test')
    bridge.start()

    received = []
    listener = Node('starfield_listener_test')
    listener.create_subscription(MarkerArray, STARFIELD_TOPIC,
                                 received.append, LATCHED)

    arrived = _pump(qapp, listener, lambda: bool(received))

    listener.destroy_node()
    bridge.stop()

    assert arrived, 'no starfield reached a late subscriber within 10 s'
    assert all(m.ns == 'starfield' and m.points for m in received[0].markers)


class _Ticker:
    """A stand-in for the time module: monotonic() reads a settable clock."""

    def __init__(self, now=100.0):
        self.now = now

    def monotonic(self):
        return self.now


def _counting_decoder(monkeypatch):
    """Patch the JPEG decode and return the list of calls it has taken."""
    from arm_station.ui import camera_view

    decodes = []
    monkeypatch.setattr(camera_view, 'frame_from_compressed',
                        lambda msg: (decodes.append(msg), object())[1])
    return decodes


def test_frames_over_the_draw_rate_go_undecoded(qapp, monkeypatch):
    """
    The 2026-11-16 lag: a frame over CAMERA_DRAW_HZ must cost nothing.

    Six feeds decoded at their full rate held the bridge's spin thread at
    ~75% of one core, and the operator saw the GUI lag. Over the rate, per
    camera, a frame is not drawn, and not decoded either.
    """
    from arm_station.ros import bridge as bridge_mod

    ticker = _Ticker()
    monkeypatch.setattr(bridge_mod, 'time', ticker)
    decodes = _counting_decoder(monkeypatch)
    bridge = StationBridge(node_name='draw_rate_test')
    received = []
    bridge.camera_frame.connect(lambda cid, img: received.append(cid))

    message = _jpeg_message()
    bridge._on_camera_frame('overhead', message, True)
    bridge._on_camera_frame('overhead', message, True)          # same instant
    ticker.now += bridge_mod.CAMERA_DRAW_PERIOD_S * 0.9         # still inside
    bridge._on_camera_frame('overhead', message, True)
    assert received == ['overhead'], received
    assert len(decodes) == 1, 'a dropped frame was still decoded'

    ticker.now += bridge_mod.CAMERA_DRAW_PERIOD_S * 0.2         # past it now
    bridge._on_camera_frame('overhead', message, True)
    assert received == ['overhead', 'overhead'], received


def test_each_camera_spends_its_own_draw_budget(qapp, monkeypatch):
    """One camera's burst must not steal another's tile updates."""
    from arm_station.ros import bridge as bridge_mod

    monkeypatch.setattr(bridge_mod, 'time', _Ticker())
    _counting_decoder(monkeypatch)
    bridge = StationBridge(node_name='draw_budget_test')
    received = []
    bridge.camera_frame.connect(lambda cid, img: received.append(cid))

    message = _jpeg_message()
    bridge._on_camera_frame('overhead', message, True)
    bridge._on_camera_frame('wrist', message, True)             # same instant
    assert received == ['overhead', 'wrist'], received


def test_a_feed_at_or_under_the_draw_rate_keeps_every_frame(qapp, monkeypatch):
    """A camera already slower than CAMERA_DRAW_HZ loses nothing."""
    from arm_station.ros import bridge as bridge_mod

    ticker = _Ticker()
    monkeypatch.setattr(bridge_mod, 'time', ticker)
    _counting_decoder(monkeypatch)
    bridge = StationBridge(node_name='slow_feed_test')
    received = []
    bridge.camera_frame.connect(lambda cid, img: received.append(cid))

    message = _jpeg_message()
    for _ in range(5):
        bridge._on_camera_frame('overhead', message, True)
        ticker.now += bridge_mod.CAMERA_DRAW_PERIOD_S * 1.5     # a 10 fps feed
    assert received == ['overhead'] * 5, received


def test_a_feed_a_little_over_the_draw_rate_is_drawn_at_the_rate(
        qapp, monkeypatch):
    """
    The corners' 18.2 fps, under a 15 Hz cap, is drawn about 15 a second.

    The gap rule drew it at every other frame, 9.1 a second (measured
    2026-11-20, the comment over CAMERA_DRAW_HZ): the frame after a drawn
    one came 55 ms later, inside the 67 ms gap.
    """
    from arm_station.ros import bridge as bridge_mod

    ticker = _Ticker()
    monkeypatch.setattr(bridge_mod, 'time', ticker)
    _counting_decoder(monkeypatch)
    bridge = StationBridge(node_name='near_rate_feed_test')
    received = []
    bridge.camera_frame.connect(lambda cid, img: received.append(cid))

    message = _jpeg_message()
    seconds, fps = 4.0, 18.2
    for _ in range(int(seconds * fps)):
        bridge._on_camera_frame('front_left', message, True)
        ticker.now += 1.0 / fps
    drawn_hz = len(received) / seconds
    # The precondition: a gap rule would give half the feed here.
    assert fps / 2 < 0.7 * bridge_mod.CAMERA_DRAW_HZ, fps
    assert 0.95 * bridge_mod.CAMERA_DRAW_HZ <= drawn_hz \
        <= bridge_mod.CAMERA_DRAW_HZ + 0.5, drawn_hz


def test_a_feed_that_stalled_is_not_made_up_with_a_burst():
    """After a gap, the next two frames are a whole period apart again."""
    from arm_station.ros.bridge import CAMERA_DRAW_PERIOD_S as period
    from arm_station.ros.bridge import next_due

    due = next_due(None, 0.0, period)
    assert due == period
    due = next_due(due, due + 0.001, period)                    # on time
    assert due == 2 * period
    due = next_due(due, 10.0, period)                           # 10 s gap
    assert due == 10.0 + period, due


# --- a GUI thread behind: the newest of each, never a queue (2026-11-30) -----

def _from_another_thread(work):
    """Run `work` on a thread of its own, as ROS's spin thread runs the callbacks."""
    import threading
    worker = threading.Thread(target=work)
    worker.start()
    worker.join()


def test_a_gui_thread_behind_is_handed_one_frame_per_camera(qapp, monkeypatch):
    """
    The Sound Hunt lag: frames must not queue behind a busy GUI thread.

    One queued signal per frame let a GUI thread that fell behind hold every
    picture it had not drawn, and the station grew to 9.0 GB. Thirty frames
    sent from another thread while Qt's thread does nothing reach it as one,
    and the ones behind the first are not decoded.
    """
    from arm_station.ros import bridge as bridge_mod

    ticker = _Ticker()
    monkeypatch.setattr(bridge_mod, 'time', ticker)
    decodes = _counting_decoder(monkeypatch)
    bridge = StationBridge(node_name='busy_gui_frames_test')
    received = []
    bridge.camera_frame.connect(lambda cid, img: received.append(cid))
    message = _jpeg_message()

    def thirty_frames():
        for _ in range(30):
            bridge._on_camera_frame('overhead', message, True)
            bridge._on_camera_frame('wrist', message, True)
            ticker.now += bridge_mod.CAMERA_DRAW_PERIOD_S * 1.5   # every one due

    _from_another_thread(thirty_frames)
    # The precondition: nothing yet, so the frames crossed threads queued.
    assert received == [], received
    qapp.processEvents()
    assert received == ['overhead', 'wrist'], received
    assert len(decodes) == 2, len(decodes)

    # Handed over, the next frame goes through.
    _from_another_thread(lambda: bridge._on_camera_frame('overhead', message, True))
    qapp.processEvents()
    assert received == ['overhead', 'wrist', 'overhead'], received
    assert len(decodes) == 3, len(decodes)


def test_tags_and_outlines_behind_a_busy_gui_arrive_as_the_newest(qapp):
    """Twenty tag views and twenty outline views for one camera: the last of each, once."""
    bridge = StationBridge(node_name='busy_gui_views_test')
    tags, things = [], []
    bridge.camera_tags.connect(lambda cid, view: tags.append((cid, view)))
    bridge.camera_things.connect(lambda cid, view: things.append((cid, view)))

    def views():
        for n in range(20):
            bridge._post('camera_tags', 'sim_wrist', n)
            bridge._post('camera_things', 'sim_wrist', n)
        bridge._post('camera_tags', 'sim_overhead', 'other')

    _from_another_thread(views)
    assert (tags, things) == ([], []), (tags, things)
    qapp.processEvents()
    assert tags == [('sim_wrist', 19), ('sim_overhead', 'other')], tags
    assert things == [('sim_wrist', 19)], things


def test_tags_and_outlines_reach_the_qt_thread(qapp, ros_context):
    """A simulated view's TagDetections and ObjectsInView, through the subscriptions."""
    from rclpy.qos import qos_profile_sensor_data

    from arm_interfaces.msg import ObjectInView, ObjectsInView, TagDetection, TagDetections
    from arm_station.cameras import tags as tag_views
    from arm_station.cameras import things as thing_views
    from arm_station.cameras.registry import Camera

    camera = Camera(id='overhead', label='Overhead')
    tags, things = [], []
    bridge = StationBridge(node_name='station_gui_views_test', cameras=[camera])
    bridge.camera_tags.connect(lambda cid, view: tags.append((cid, view)))
    bridge.camera_things.connect(lambda cid, view: things.append((cid, view)))
    bridge.start()

    publisher_node = Node('views_test_publisher')
    tag_pub = publisher_node.create_publisher(
        TagDetections, tag_views.tags_topic(camera), qos_profile_sensor_data)
    thing_pub = publisher_node.create_publisher(
        ObjectsInView, thing_views.objects_topic(camera), qos_profile_sensor_data)
    found = TagDetections()
    found.width, found.height = 320, 240
    tag = TagDetection()
    tag.id = 497
    tag.corners_x, tag.corners_y = [1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0]
    found.tags = [tag]
    seen = ObjectsInView()
    seen.width, seen.height = 320, 240
    thing = ObjectInView()
    thing.name, thing.kind = 'lost_satellite', 'object'
    thing.xs, thing.ys = [1.0, 2.0, 2.0], [1.0, 1.0, 2.0]
    seen.objects = [thing]

    def send():
        tag_pub.publish(found)
        thing_pub.publish(seen)

    arrived = _pump(qapp, publisher_node, lambda: bool(tags) and bool(things), send=send)
    publisher_node.destroy_node()
    bridge.stop()

    assert arrived, (tags, things)
    assert tags[0][0] == 'overhead' and [t.id for t in tags[0][1].tags] == [497], tags[0]
    assert things[0][0] == 'overhead', things[0]
    assert [t.name for t in things[0][1].things] == ['lost_satellite'], things[0]
