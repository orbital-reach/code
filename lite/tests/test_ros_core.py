"""
Station Lite's rclpy: what its docstring says it keeps of ROS, each rule tested.

Against itself only. Nothing here has been compared with rclpy (core.py says
so too); these hold the stand-in to its own word.
"""

import threading
import time

import pytest
import rclpy
from rclpy.exceptions import (InvalidParameterTypeException, ParameterNotDeclaredException,
                              ParameterUninitializedException)
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, qos_profile_sensor_data, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Joy
from station_lite.ros import core
from std_msgs.msg import Bool, String
from tf2_ros import TransformBroadcaster

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)


@pytest.fixture
def ros():
    core.reset()
    lines = []
    core.log_sink = lambda level, name, text: lines.append((level, name, text))
    rclpy.init()
    yield lines
    core.log_sink = None
    core.reset()


def spin_all(*nodes, seconds=0.0):
    """Run everything ready on these nodes, and whatever comes due within `seconds`."""
    executor = SingleThreadedExecutor()
    for node in nodes:
        executor.add_node(node)
    end = time.monotonic() + seconds
    while True:
        executor.spin_once(timeout_sec=max(end - time.monotonic(), 0))
        if time.monotonic() >= end and not any(n._work_ready() for n in nodes):
            break


def test_rclpy_here_is_the_stand_in():
    assert rclpy.__file__.endswith('lite/standins/rclpy/__init__.py'), rclpy.__file__
    assert Node is core.Node


def test_a_message_reaches_a_subscriber_only_when_its_node_is_spun(ros):
    talker, listener = Node('talker'), Node('listener')
    heard = []
    listener.create_subscription(String, '/words', heard.append, 10)
    publisher = talker.create_publisher(String, '/words', 10)
    publisher.publish(String(data='one'))
    assert heard == []
    rclpy.spin_once(talker, timeout_sec=0)
    assert heard == []
    rclpy.spin_once(listener, timeout_sec=0)
    assert [m.data for m in heard] == ['one']


def test_the_callback_runs_on_the_thread_that_spins(ros):
    node = Node('n')
    threads = []
    node.create_subscription(Bool, '/t', lambda _m: threads.append(threading.current_thread()), 1)
    node.create_publisher(Bool, '/t', 1).publish(Bool(data=True))
    worker = threading.Thread(target=lambda: rclpy.spin_once(node, timeout_sec=1))
    worker.start()
    worker.join()
    assert threads == [worker]


def test_a_subscriber_gets_a_copy_as_off_the_wire(ros):
    node = Node('n')
    heard = []
    node.create_subscription(Joy, '/joy', heard.append, 10)
    sent = Joy(axes=[0.1], buttons=[1])
    node.create_publisher(Joy, '/joy', 10).publish(sent)
    sent.buttons[0] = 0
    rclpy.spin_once(node, timeout_sec=0)
    assert heard[0] is not sent
    assert list(heard[0].buttons) == [1]
    assert heard[0].axes[0] == pytest.approx(0.1) and heard[0].axes[0] != 0.1


def test_a_message_of_another_type_is_refused(ros):
    node = Node('n')
    with pytest.raises(TypeError):
        node.create_publisher(String, '/words', 10).publish(Bool(data=True))


def test_a_latched_message_reaches_a_late_subscriber_that_asks_for_it(ros):
    node = Node('n')
    publisher = node.create_publisher(String, '/mode', LATCHED)
    publisher.publish(String(data='old'))
    publisher.publish(String(data='HEAD'))
    asked, plain = [], []
    node.create_subscription(String, '/mode', asked.append, LATCHED)
    node.create_subscription(String, '/mode', plain.append, 10)
    spin_all(node)
    assert [m.data for m in asked] == ['HEAD']
    assert plain == []
    publisher.publish(String(data='JOINT'))
    spin_all(node)
    assert [m.data for m in asked] == ['HEAD', 'JOINT']
    assert [m.data for m in plain] == ['JOINT']


def test_an_unlatched_publisher_gives_a_latched_subscriber_nothing_at_all(ros):
    node = Node('n')
    publisher = node.create_publisher(String, '/x', 10)
    heard = []
    node.create_subscription(String, '/x', heard.append, LATCHED)
    publisher.publish(String(data='now'))
    spin_all(node)
    assert heard == []
    assert publisher.get_subscription_count() == 0


def test_reliable_does_not_hear_best_effort_and_the_other_way_does(ros):
    node = Node('n')
    best_effort = node.create_publisher(String, '/a', qos_profile_sensor_data)
    reliable = node.create_publisher(String, '/b', 10)
    wants_reliable, takes_any = [], []
    node.create_subscription(String, '/a', wants_reliable.append,
                             QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE))
    node.create_subscription(String, '/b', takes_any.append, qos_profile_sensor_data)
    best_effort.publish(String(data='a'))
    reliable.publish(String(data='b'))
    spin_all(node)
    assert wants_reliable == []
    assert [m.data for m in takes_any] == ['b']


def test_a_full_queue_drops_its_oldest(ros):
    node = Node('n')
    heard = []
    node.create_subscription(String, '/x', heard.append, 2)
    publisher = node.create_publisher(String, '/x', 10)
    for word in 'abcd':
        publisher.publish(String(data=word))
    spin_all(node)
    assert [m.data for m in heard] == ['c', 'd']


def test_topic_names_are_made_whole(ros):
    node = Node('arm_teleop')
    node.create_publisher(String, 'plain', 1)
    node.create_publisher(String, '~/own', 1)
    assert node.count_publishers('/plain') == 1
    assert node.count_publishers('/arm_teleop/own') == 1
    assert node.count_publishers('/nobody') == 0
    assert node.count_subscribers('/plain') == 0


def test_a_timer_ticks_at_its_rate_and_stops_when_cancelled(ros):
    node = Node('n')
    ticks = []
    timer = node.create_timer(0.02, lambda: ticks.append(time.monotonic()))
    spin_all(node, seconds=0.21)
    assert 8 <= len(ticks) <= 11, len(ticks)
    timer.cancel()
    count = len(ticks)
    spin_all(node, seconds=0.06)
    assert len(ticks) == count
    timer.reset()
    spin_all(node, seconds=0.05)
    assert len(ticks) > count


def test_a_stalled_timer_does_not_fire_in_a_burst_afterwards(ros):
    node = Node('n')
    ticks = []
    node.create_timer(0.01, lambda: ticks.append(1))
    time.sleep(0.2)
    spin_all(node, seconds=0.0)
    assert len(ticks) == 1, len(ticks)


def test_spin_returns_on_shutdown_from_another_thread(ros):
    node = Node('n')
    worker = threading.Thread(target=lambda: rclpy.spin(node))
    worker.start()
    time.sleep(0.05)
    assert worker.is_alive()
    rclpy.shutdown()
    worker.join(timeout=2)
    assert not worker.is_alive()
    assert not rclpy.ok()


def test_an_executor_shut_down_stops_spinning_and_a_destroyed_node_hears_nothing(ros):
    node = Node('n')
    heard = []
    node.create_subscription(String, '/x', heard.append, 10)
    publisher = Node('other').create_publisher(String, '/x', 10)
    executor = SingleThreadedExecutor()
    executor.add_node(node)
    worker = threading.Thread(target=executor.spin)
    worker.start()
    publisher.publish(String(data='a'))
    for _ in range(100):
        if heard:
            break
        time.sleep(0.01)
    executor.shutdown()
    worker.join(timeout=2)
    assert not worker.is_alive()
    assert [m.data for m in heard] == ['a']
    node.destroy_node()
    publisher.publish(String(data='b'))
    assert publisher.get_subscription_count() == 0


def test_a_callbacks_error_comes_out_of_spin(ros):
    node = Node('n')

    def broken(_message):
        raise ValueError('in the callback')
    node.create_subscription(String, '/x', broken, 10)
    node.create_publisher(String, '/x', 10).publish(String())
    with pytest.raises(ValueError, match='in the callback'):
        rclpy.spin_once(node, timeout_sec=0)


def test_parameters_defaults_overrides_and_refusals(ros):
    core.set_parameters('n', {'speed': 2.5, 'from_launch': 'yes'})
    node = Node('n', parameter_overrides=[rclpy.Parameter('name', value='given')])
    assert node.declare_parameter('speed', 1.0).value == 2.5
    assert node.declare_parameter('name', 'default').value == 'given'
    assert node.declare_parameter('untouched', 7).value == 7
    assert node.get_parameter('speed').value == 2.5
    with pytest.raises(ParameterNotDeclaredException):
        node.get_parameter('never')
    # Typed by its default: an int will not do for a float.
    core.set_parameters('m', {'gain': 2})
    with pytest.raises(InvalidParameterTypeException):
        Node('m').declare_parameter('gain', 1.0)


def test_a_parameter_declared_by_type_alone_raises_until_given(ros):
    node = Node('n', parameter_overrides=[rclpy.Parameter('given', value=[1.0, 2.0])])
    node.declare_parameter('given', rclpy.Parameter.Type.DOUBLE_ARRAY)
    node.declare_parameter('absent', rclpy.Parameter.Type.DOUBLE_ARRAY)
    assert node.get_parameter('given').value == [1.0, 2.0]
    with pytest.raises(ParameterUninitializedException):
        node.get_parameter('absent')


def test_setting_a_parameter_asks_the_nodes_callback(ros):
    from rcl_interfaces.msg import SetParametersResult
    node = Node('n')
    node.declare_parameter('level', 1.0)
    node.add_on_set_parameters_callback(
        lambda params: SetParametersResult(successful=params[0].value < 5.0, reason='too high'))
    assert node.set_parameters([rclpy.Parameter('level', value=3.0)])[0].successful
    assert node.get_parameter('level').value == 3.0
    refused = node.set_parameters([rclpy.Parameter('level', value=9.0)])[0]
    assert (refused.successful, refused.reason) == (False, 'too high')
    assert node.get_parameter('level').value == 3.0


def test_the_logger_throttles_and_says_once(ros):
    node = Node('n')
    for _ in range(3):
        node.get_logger().warn('again', throttle_duration_sec=60)
        node.get_logger().info('first only', once=True)
        node.get_logger().error('every time')
    assert [(level, text) for level, _name, text in ros] == [
        ('WARN', 'again'), ('INFO', 'first only'), ('ERROR', 'every time'),
        ('ERROR', 'every time'), ('ERROR', 'every time')]


def test_the_clock_is_the_computers_and_stamps_messages(ros):
    node = Node('n')
    stamp = node.get_clock().now().to_msg()
    assert abs(stamp.sec - time.time()) < 2
    assert 0 <= stamp.nanosec < 10 ** 9


def test_transforms_go_out_on_tf(ros):
    from geometry_msgs.msg import TransformStamped
    from tf2_msgs.msg import TFMessage
    node = Node('n')
    heard = []
    node.create_subscription(TFMessage, '/tf', heard.append, 10)
    transform = TransformStamped()
    transform.child_frame_id = 'control_frame'
    TransformBroadcaster(node).sendTransform(transform)
    spin_all(node)
    assert heard[0].transforms[0].child_frame_id == 'control_frame'


def test_nothing_here_opens_a_socket(ros, monkeypatch):
    """The whole of how Lite stays apart from the station: there is no network in it."""
    import socket

    def refuse(*_args, **_kwargs):
        raise AssertionError('a socket was opened')
    monkeypatch.setattr(socket, 'socket', refuse)
    node = Node('n')
    heard = []
    node.create_subscription(String, '/x', heard.append, LATCHED)
    node.create_publisher(String, '/x', LATCHED).publish(String(data='in process'))
    spin_all(node)
    assert heard[0].data == 'in process'
    assert 'socket' not in vars(core)
