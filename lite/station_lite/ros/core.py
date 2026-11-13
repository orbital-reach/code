"""
rclpy for Station Lite: nodes, topics, timers and parameters in one process. D-069.

The station is a dozen ROS nodes in a dozen processes, talking over DDS. Lite
runs the same node classes in ONE process, and this module is what they find
when they `import rclpy` (the packages under lite/standins re-export it). A
message published here is handed to the subscribers' queues directly. Nothing
is serialized, no socket is opened, and nothing outside the process can hear
or be heard: that is the whole of how Lite stays apart from the station.

WHAT IS KEPT OF ROS, because the station's code leans on it:

- **A callback runs only when its node is spun**, on the thread that spins
  it, one at a time. Publishing never calls a subscriber directly, so a
  node's state is touched by one thread, as in rclpy.
- **A subscriber gets a copy**, with float32 values as they would have come
  off the wire (`Message.received`).
- **Latched topics.** A publisher with TRANSIENT_LOCAL durability keeps its
  last `depth` messages for subscribers that join later and ask for
  TRANSIENT_LOCAL too.
- **QoS that does not match does not connect**, silently, as in DDS: a
  RELIABLE subscriber hears nothing from a BEST_EFFORT publisher, and a
  TRANSIENT_LOCAL subscriber nothing from a VOLATILE one.
- **A full queue drops its oldest message** (KEEP_LAST, the `depth`).
- **Parameters are typed by their default**, an override of another type is
  refused, and one declared by type alone raises until it is given a value.

WHAT IS NOT HERE: services, actions, sim time, namespaces and remapping,
lifecycle nodes, callback groups, multi-threaded executors. Asking for one is
an AttributeError at the line that asks.

NOT YET COMPARED WITH rclpy. The message classes and PyKDL's stand-in are
each held against the real thing (lite/tests_against_real). This module's
rules above are written from how ROS 2 is documented to behave and tested
only against themselves (lite/tests/test_ros_core.py).
"""

import collections
import enum
import sys
import threading
import time as _time

from station_lite.ros import messages

_lock = threading.RLock()
_wake = threading.Condition(_lock)


class _Graph:
    """Every node and topic there is. One a process; `reset()` starts it over."""

    def __init__(self):
        self.ok = False
        self.nodes = []
        self.topics = {}
        # {node name: {parameter: value}}: what a launch file would have set.
        self.parameters = {}


_graph = _Graph()

# Where log lines go: a function of (level, node name, text). Tests replace it.
log_sink = None


def reset():
    """Forget every node, topic and parameter: a fresh process, for tests."""
    global _graph
    with _lock:
        _graph = _Graph()
        _wake.notify_all()


def set_parameters(node_name: str, values: dict) -> None:
    """Give a node, by name, the parameters a launch file would: before it is made."""
    with _lock:
        _graph.parameters.setdefault(node_name, {}).update(values)


# --- init, ok, shutdown -----------------------------------------------------

class SignalHandlerOptions(enum.Enum):
    """rclpy.signals.SignalHandlerOptions. Lite installs no handler, whichever."""

    NO = 0
    SIGINT = 1
    SIGTERM = 2
    ALL = 3


def init(*, args=None, context=None, domain_id=None, signal_handler_options=None):
    """Start: nodes may be made from here on."""
    with _lock:
        if _graph.ok:
            raise RuntimeError('Context.init() must only be called once')
        _graph.ok = True


def ok(*, context=None):
    return _graph.ok


def shutdown(*, context=None):
    """Stop: every spin returns."""
    with _lock:
        if not _graph.ok:
            raise RuntimeError('Context must be initialized before it can be shutdown')
        _graph.ok = False
        _wake.notify_all()


def try_shutdown(*, context=None):
    with _lock:
        _graph.ok = False
        _wake.notify_all()


# --- exceptions ---------------------------------------------------------------

class ExternalShutdownException(Exception):
    """rclpy.executors.ExternalShutdownException."""


class ParameterException(Exception):
    """The base of the parameter refusals."""


class ParameterNotDeclaredException(ParameterException):
    def __init__(self, name):
        super().__init__(f"Invalid access to undeclared parameter(s): ['{name}']")


class ParameterAlreadyDeclaredException(ParameterException):
    def __init__(self, name):
        super().__init__(f"Parameter(s) already declared: ['{name}']")


class ParameterUninitializedException(ParameterException):
    def __init__(self, name):
        super().__init__(f"The parameter '{name}' is not initialized")


class InvalidParameterTypeException(ParameterException):
    def __init__(self, name, expected, got):
        super().__init__(f"Trying to set parameter '{name}' to '{got!r}', "
                         f"which is not of the expected type '{expected.name}'")


class InvalidParameterValueException(ParameterException):
    def __init__(self, name, value, reason):
        super().__init__(f"Invalid parameter value ({value!r}) for parameter '{name}'. "
                         f'Reason: {reason}')


# --- time ---------------------------------------------------------------------

class Duration:
    """A length of time, in nanoseconds."""

    def __init__(self, *, seconds=0.0, nanoseconds=0):
        self.nanoseconds = int(seconds * 1e9) + int(nanoseconds)

    def to_msg(self):
        return messages.message_class('builtin_interfaces', 'Duration')(
            sec=self.nanoseconds // 10 ** 9, nanosec=self.nanoseconds % 10 ** 9)

    def __eq__(self, other):
        return isinstance(other, Duration) and self.nanoseconds == other.nanoseconds

    def __hash__(self):
        return hash(self.nanoseconds)


class Time:
    """A moment, in nanoseconds since 1970."""

    def __init__(self, *, seconds=0, nanoseconds=0, clock_type=None):
        self.nanoseconds = int(seconds * 1e9) + int(nanoseconds)

    def seconds_nanoseconds(self):
        return (self.nanoseconds // 10 ** 9, self.nanoseconds % 10 ** 9)

    def to_msg(self):
        sec, nanosec = self.seconds_nanoseconds()
        return messages.message_class('builtin_interfaces', 'Time')(sec=sec, nanosec=nanosec)

    @classmethod
    def from_msg(cls, msg, clock_type=None):
        return cls(seconds=msg.sec, nanoseconds=msg.nanosec)

    def __sub__(self, other):
        if isinstance(other, Time):
            return Duration(nanoseconds=self.nanoseconds - other.nanoseconds)
        if isinstance(other, Duration):
            return Time(nanoseconds=self.nanoseconds - other.nanoseconds)
        return NotImplemented

    def __add__(self, other):
        if isinstance(other, Duration):
            return Time(nanoseconds=self.nanoseconds + other.nanoseconds)
        return NotImplemented

    def __eq__(self, other):
        return isinstance(other, Time) and self.nanoseconds == other.nanoseconds

    def __lt__(self, other):
        return self.nanoseconds < other.nanoseconds

    def __le__(self, other):
        return self.nanoseconds <= other.nanoseconds

    def __gt__(self, other):
        return self.nanoseconds > other.nanoseconds

    def __ge__(self, other):
        return self.nanoseconds >= other.nanoseconds

    def __hash__(self):
        return hash(self.nanoseconds)


class Clock:
    """The computer's own clock. Lite has no simulated time."""

    def now(self):
        return Time(nanoseconds=_time.time_ns())


# --- QoS ----------------------------------------------------------------------

class ReliabilityPolicy(enum.IntEnum):
    SYSTEM_DEFAULT = 0
    RELIABLE = 1
    BEST_EFFORT = 2


class DurabilityPolicy(enum.IntEnum):
    SYSTEM_DEFAULT = 0
    TRANSIENT_LOCAL = 1
    VOLATILE = 2


class HistoryPolicy(enum.IntEnum):
    SYSTEM_DEFAULT = 0
    KEEP_LAST = 1
    KEEP_ALL = 2


class QoSProfile:
    """How a publisher or subscriber wants its messages kept and delivered."""

    def __init__(self, *, depth=None, history=None,
                 reliability=ReliabilityPolicy.RELIABLE,
                 durability=DurabilityPolicy.VOLATILE, **_others):
        if depth is None and history != HistoryPolicy.KEEP_ALL:
            raise TypeError("QoSProfile needs a 'depth' or 'history' setting")
        self.history = history or HistoryPolicy.KEEP_LAST
        self.depth = int(depth) if depth is not None else 0
        self.reliability = ReliabilityPolicy(reliability)
        self.durability = DurabilityPolicy(durability)

    def _limit(self):
        """Return the queue's length, or None for one with no end."""
        if self.history == HistoryPolicy.KEEP_ALL:
            return None
        return max(self.depth, 1)

    def _reliable(self):
        return self.reliability != ReliabilityPolicy.BEST_EFFORT

    def _latched(self):
        return self.durability == DurabilityPolicy.TRANSIENT_LOCAL


qos_profile_sensor_data = QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT)
qos_profile_system_default = QoSProfile(depth=10)


def _as_profile(qos):
    if isinstance(qos, QoSProfile):
        return qos
    if isinstance(qos, int):
        return QoSProfile(depth=qos)
    raise TypeError('a QoS is a QoSProfile or a queue depth')


def _connects(publisher_qos, subscriber_qos):
    """Whether DDS would join the two: an asker may not want more than is offered."""
    if subscriber_qos._reliable() and not publisher_qos._reliable():
        return False
    if subscriber_qos._latched() and not publisher_qos._latched():
        return False
    return True


# --- topics -------------------------------------------------------------------

class _Topic:
    def __init__(self, name):
        self.name = name
        self.publishers = []
        self.subscriptions = []


def _topic(name):
    topic = _graph.topics.get(name)
    if topic is None:
        topic = _graph.topics[name] = _Topic(name)
    return topic


class Publisher:
    """One end of a topic that sends."""

    def __init__(self, node, msg_type, topic, qos):
        self._node = node
        self.msg_type = msg_type
        self.topic_name = topic
        self.topic = topic
        self.qos_profile = qos
        self._kept = collections.deque(maxlen=qos._limit()) if qos._latched() else None
        self._alive = True

    def publish(self, msg):
        if not isinstance(msg, self.msg_type):
            raise TypeError(f'Expected a {self.msg_type.__name__} on {self.topic_name}, '
                            f'got a {type(msg).__name__}')
        with _lock:
            if not self._alive:
                raise RuntimeError('the publisher has been destroyed')
            if self._kept is not None:
                self._kept.append(msg.received())
            for subscription in _topic(self.topic_name).subscriptions:
                if _connects(self.qos_profile, subscription.qos_profile):
                    subscription._queue.append(msg.received())
            _wake.notify_all()

    def get_subscription_count(self):
        with _lock:
            return sum(1 for s in _topic(self.topic_name).subscriptions
                       if _connects(self.qos_profile, s.qos_profile))

    def destroy(self):
        self._node.destroy_publisher(self)


class Subscription:
    """One end of a topic that hears: its callback runs when its node is spun."""

    def __init__(self, node, msg_type, topic, callback, qos):
        self._node = node
        self.msg_type = msg_type
        self.topic_name = topic
        self.topic = topic
        self.callback = callback
        self.qos_profile = qos
        self._queue = collections.deque(maxlen=qos._limit())
        self._alive = True

    def destroy(self):
        self._node.destroy_subscription(self)


class Timer:
    """A callback every so often, while its node is spun."""

    def __init__(self, node, period, callback):
        self._node = node
        self.timer_period_ns = int(float(period) * 1e9)
        self.callback = callback
        self._due = _time.monotonic_ns() + self.timer_period_ns
        self._canceled = False
        self._alive = True

    def cancel(self):
        self._canceled = True

    def reset(self):
        with _lock:
            self._canceled = False
            self._due = _time.monotonic_ns() + self.timer_period_ns
            _wake.notify_all()

    def is_canceled(self):
        return self._canceled

    def is_ready(self):
        return not self._canceled and _time.monotonic_ns() >= self._due

    def time_until_next_call(self):
        return None if self._canceled else max(0, self._due - _time.monotonic_ns())

    def destroy(self):
        self._node.destroy_timer(self)


# --- parameters ---------------------------------------------------------------

class ParameterType(enum.IntEnum):
    """rclpy.Parameter.Type, with its numbers."""

    NOT_SET = 0
    BOOL = 1
    INTEGER = 2
    DOUBLE = 3
    STRING = 4
    BYTE_ARRAY = 5
    BOOL_ARRAY = 6
    INTEGER_ARRAY = 7
    DOUBLE_ARRAY = 8
    STRING_ARRAY = 9

    @classmethod
    def from_parameter_value(cls, value):
        """Say which type a Python value is, as rclpy reads it."""
        if value is None:
            return cls.NOT_SET
        if isinstance(value, bool):
            return cls.BOOL
        if isinstance(value, int):
            return cls.INTEGER
        if isinstance(value, float):
            return cls.DOUBLE
        if isinstance(value, str):
            return cls.STRING
        if isinstance(value, (list, tuple)) or type(value).__name__ in ('array', 'ndarray'):
            items = list(value)
            if all(isinstance(v, bytes) for v in items) and items:
                return cls.BYTE_ARRAY
            if all(isinstance(v, bool) for v in items) and items:
                return cls.BOOL_ARRAY
            if all(isinstance(v, int) and not isinstance(v, bool) for v in items) and items:
                return cls.INTEGER_ARRAY
            if all(isinstance(v, float) for v in items) and items:
                return cls.DOUBLE_ARRAY
            if all(isinstance(v, str) for v in items):
                # An empty list too: rclpy calls it a string array.
                return cls.STRING_ARRAY
            raise TypeError('a parameter array holds one kind of value')
        raise TypeError(f'a parameter cannot be a {type(value).__name__}')


class Parameter:
    """A parameter's name and value."""

    Type = ParameterType

    def __init__(self, name, type_=None, value=None):
        if type_ is None:
            type_ = ParameterType.from_parameter_value(value)
        self.name = name
        self.type_ = ParameterType(type_)
        self.value = value

    def get_parameter_value(self):
        raise AttributeError('Station Lite has no ParameterValue messages')

    def __repr__(self):
        return f'Parameter(name={self.name!r}, type_={self.type_.name}, value={self.value!r})'


class _Declared:
    __slots__ = ('type_', 'value')

    def __init__(self, type_, value):
        self.type_, self.value = type_, value


# --- logging ------------------------------------------------------------------

def _write_log(level, name, text):
    if log_sink is not None:
        log_sink(level, name, text)
        return
    print(f'[{level}] [{_time.time():.9f}] [{name}]: {text}', file=sys.stderr, flush=True)


class Logger:
    """A node's logger: info, warn, error and the rest, with rclpy's throttle and once."""

    def __init__(self, name):
        self.name = name
        self._seen = {}

    def _log(self, level, text, throttle_duration_sec=None, once=False,
             skip_first=False, **_others):
        frame = sys._getframe(2)
        place = (frame.f_code.co_filename, frame.f_lineno)
        last = self._seen.get(place)
        now = _time.monotonic()
        if once and last is not None:
            return False
        if skip_first and last is None:
            self._seen[place] = -float('inf') if throttle_duration_sec else now
            return False
        if (throttle_duration_sec is not None and last is not None
                and now - last < throttle_duration_sec):
            return False
        self._seen[place] = now
        _write_log(level, self.name, text)
        return True

    def debug(self, text, **kwargs):
        return False

    def info(self, text, **kwargs):
        return self._log('INFO', text, **kwargs)

    def warning(self, text, **kwargs):
        return self._log('WARN', text, **kwargs)

    def warn(self, text, **kwargs):
        return self._log('WARN', text, **kwargs)

    def error(self, text, **kwargs):
        return self._log('ERROR', text, **kwargs)

    def fatal(self, text, **kwargs):
        return self._log('FATAL', text, **kwargs)

    def get_child(self, name):
        return Logger(f'{self.name}.{name}')


# --- the node -----------------------------------------------------------------

class Node:
    """rclpy.node.Node: publishers, subscriptions, timers and parameters under one name."""

    def __init__(self, node_name, *, parameter_overrides=None, **_others):
        with _lock:
            if not _graph.ok:
                raise RuntimeError('rclpy.init() has not been called')
            self._name = node_name
            self._publishers = []
            self._subscriptions = []
            self._timers = []
            self._parameters = {}
            self._on_set = []
            self._overrides = dict(_graph.parameters.get(node_name, {}))
            for parameter in parameter_overrides or ():
                self._overrides[parameter.name] = parameter.value
            self._logger = Logger(node_name)
            self._clock = Clock()
            self._alive = True
            _graph.nodes.append(self)

    # names

    def get_name(self):
        return self._name

    def get_namespace(self):
        return '/'

    def get_logger(self):
        return self._logger

    def get_clock(self):
        return self._clock

    def _resolve(self, topic):
        if not isinstance(topic, str) or not topic:
            raise ValueError('a topic needs a name')
        if topic.startswith('~/'):
            return f'/{self._name}/{topic[2:]}'
        if topic == '~':
            return f'/{self._name}'
        return topic if topic.startswith('/') else '/' + topic

    # topics

    def create_publisher(self, msg_type, topic, qos_profile, **_others):
        qos = _as_profile(qos_profile)
        with _lock:
            publisher = Publisher(self, msg_type, self._resolve(topic), qos)
            self._publishers.append(publisher)
            _topic(publisher.topic_name).publishers.append(publisher)
            return publisher

    def create_subscription(self, msg_type, topic, callback, qos_profile, **_others):
        qos = _as_profile(qos_profile)
        with _lock:
            subscription = Subscription(self, msg_type, self._resolve(topic), callback, qos)
            self._subscriptions.append(subscription)
            topic_ = _topic(subscription.topic_name)
            topic_.subscriptions.append(subscription)
            if qos._latched():
                # What each latched publisher has kept, oldest first.
                for publisher in topic_.publishers:
                    if publisher._kept and _connects(publisher.qos_profile, qos):
                        for message in publisher._kept:
                            subscription._queue.append(message.received())
            _wake.notify_all()
            return subscription

    def create_timer(self, timer_period_sec, callback, **_others):
        with _lock:
            timer = Timer(self, timer_period_sec, callback)
            self._timers.append(timer)
            _wake.notify_all()
            return timer

    def destroy_publisher(self, publisher):
        with _lock:
            if publisher in self._publishers:
                self._publishers.remove(publisher)
                _topic(publisher.topic_name).publishers.remove(publisher)
                publisher._alive = False
                return True
            return False

    def destroy_subscription(self, subscription):
        with _lock:
            if subscription in self._subscriptions:
                self._subscriptions.remove(subscription)
                _topic(subscription.topic_name).subscriptions.remove(subscription)
                subscription._alive = False
                subscription._queue.clear()
                return True
            return False

    def destroy_timer(self, timer):
        with _lock:
            if timer in self._timers:
                self._timers.remove(timer)
                timer._alive = False
                return True
            return False

    def destroy_node(self):
        with _lock:
            for publisher in list(self._publishers):
                self.destroy_publisher(publisher)
            for subscription in list(self._subscriptions):
                self.destroy_subscription(subscription)
            for timer in list(self._timers):
                self.destroy_timer(timer)
            if self in _graph.nodes:
                _graph.nodes.remove(self)
            self._alive = False
            _wake.notify_all()

    def count_publishers(self, topic):
        with _lock:
            found = _graph.topics.get(self._resolve(topic))
            return len(found.publishers) if found else 0

    def count_subscribers(self, topic):
        with _lock:
            found = _graph.topics.get(self._resolve(topic))
            return len(found.subscriptions) if found else 0

    def get_topic_names_and_types(self, no_demangle=False):
        with _lock:
            out = []
            for name, topic in sorted(_graph.topics.items()):
                kinds = sorted({end.msg_type._TYPE_NAME
                                for end in topic.publishers + topic.subscriptions})
                if kinds:
                    out.append((name, kinds))
            return out

    # parameters

    def declare_parameter(self, name, value=None, descriptor=None, ignore_override=False):
        if name in self._parameters:
            raise ParameterAlreadyDeclaredException(name)
        if isinstance(value, ParameterType):
            type_, value = value, None
        else:
            type_ = ParameterType.from_parameter_value(value)
        if not ignore_override and name in self._overrides:
            given = self._overrides[name]
            got = ParameterType.from_parameter_value(given)
            if type_ != ParameterType.NOT_SET and got != type_:
                raise InvalidParameterTypeException(name, type_, given)
            if type_ == ParameterType.NOT_SET:
                type_ = got
            value = given
        self._parameters[name] = _Declared(type_, value)
        return Parameter(name, type_, value)

    def declare_parameters(self, namespace, parameters, ignore_override=False):
        prefix = f'{namespace}.' if namespace else ''
        return [self.declare_parameter(prefix + entry[0], *entry[1:],
                                       ignore_override=ignore_override)
                for entry in parameters]

    def has_parameter(self, name):
        return name in self._parameters

    def get_parameter(self, name):
        declared = self._parameters.get(name)
        if declared is None:
            raise ParameterNotDeclaredException(name)
        if declared.value is None and declared.type_ != ParameterType.NOT_SET:
            raise ParameterUninitializedException(name)
        return Parameter(name, declared.type_, declared.value)

    def get_parameter_or(self, name, alternative_value=None):
        declared = self._parameters.get(name)
        if declared is None or declared.value is None:
            return alternative_value
        return Parameter(name, declared.type_, declared.value)

    def add_on_set_parameters_callback(self, callback):
        self._on_set.insert(0, callback)

    def remove_on_set_parameters_callback(self, callback):
        self._on_set.remove(callback)

    def set_parameters(self, parameter_list):
        return [self._set_parameter(parameter) for parameter in parameter_list]

    def _set_parameter(self, parameter):
        result_type = messages.message_class('rcl_interfaces', 'SetParametersResult')
        declared = self._parameters.get(parameter.name)
        if declared is None:
            raise ParameterNotDeclaredException(parameter.name)
        if declared.type_ != ParameterType.NOT_SET and parameter.type_ != declared.type_:
            return result_type(successful=False, reason=(
                f"Wrong parameter type, expected '{declared.type_.name}' "
                f"got '{parameter.type_.name}'"))
        for callback in self._on_set:
            result = callback([parameter])
            if not result.successful:
                return result
        declared.value = parameter.value
        return result_type(successful=True)

    # being spun

    def _work(self):
        """Return one thing ready to run, a function of nothing, or None."""
        for timer in self._timers:
            if timer.is_ready():
                # From when it was due, not from now, so a late tick does
                # not make every later one late. Periods missed altogether
                # are skipped, keeping the beat, as rcl's timer does: a long
                # stall is not made up in a burst.
                now = _time.monotonic_ns()
                period = timer.timer_period_ns
                timer._due += period
                if timer._due <= now and period > 0:
                    timer._due = now + period - (now - timer._due) % period
                return timer.callback
        for subscription in self._subscriptions:
            if subscription._queue:
                message = subscription._queue.popleft()
                callback = subscription.callback
                return lambda: callback(message)
        return None

    def _work_ready(self):
        """Whether anything is ready to run now."""
        return (any(t.is_ready() for t in self._timers)
                or any(s._queue for s in self._subscriptions))

    def _next_timer_ns(self):
        waits = [t.time_until_next_call() for t in self._timers if not t._canceled]
        return min(waits) if waits else None


def create_node(node_name, **kwargs):
    return Node(node_name, **kwargs)


# --- executors ----------------------------------------------------------------

class SingleThreadedExecutor:
    """Runs the ready callbacks of its nodes, one at a time, on the spinning thread."""

    def __init__(self, *, context=None):
        self._nodes = []
        self._shutdown = False
        self._turn = 0

    def add_node(self, node):
        with _lock:
            if node in self._nodes:
                return False
            self._nodes.append(node)
            _wake.notify_all()
            return True

    def remove_node(self, node):
        with _lock:
            if node in self._nodes:
                self._nodes.remove(node)

    def get_nodes(self):
        return list(self._nodes)

    def shutdown(self, timeout_sec=None):
        with _lock:
            self._shutdown = True
            _wake.notify_all()
        return True

    def _take(self, deadline):
        """Wait for one ready callback until `deadline` (monotonic s, or None)."""
        with _lock:
            while True:
                if self._shutdown or not _graph.ok:
                    return None
                nodes = [n for n in self._nodes if n._alive]
                # Each node in turn first, so one busy node starves no other.
                self._turn += 1
                for i in range(len(nodes)):
                    work = nodes[(self._turn + i) % len(nodes)]._work()
                    if work is not None:
                        return work
                waits = [w for w in (n._next_timer_ns() for n in nodes) if w is not None]
                wait = min(waits) / 1e9 if waits else None
                if deadline is not None:
                    left = deadline - _time.monotonic()
                    if left <= 0:
                        return None
                    wait = left if wait is None else min(wait, left)
                _wake.wait(wait)

    def spin_once(self, timeout_sec=None):
        deadline = None if timeout_sec is None else _time.monotonic() + max(timeout_sec, 0)
        work = self._take(deadline)
        if work is not None:
            work()

    def spin(self):
        while not self._shutdown and _graph.ok:
            self.spin_once()

    def spin_until(self, done, timeout_sec=None):
        """Spin until `done()` is true or the time is up: a help for tests and Lite."""
        deadline = None if timeout_sec is None else _time.monotonic() + timeout_sec
        while not done() and not self._shutdown and _graph.ok:
            if deadline is not None and _time.monotonic() >= deadline:
                break
            self.spin_once(0.05 if deadline is None else
                           min(0.05, max(deadline - _time.monotonic(), 0)))
        return done()


def spin(node, executor=None):
    executor = executor or SingleThreadedExecutor()
    executor.add_node(node)
    try:
        while not executor._shutdown and _graph.ok and node._alive:
            executor.spin_once()
    finally:
        executor.remove_node(node)


def spin_once(node, *, executor=None, timeout_sec=None):
    executor = executor or SingleThreadedExecutor()
    executor.add_node(node)
    try:
        executor.spin_once(timeout_sec)
    finally:
        executor.remove_node(node)


# --- tf2_ros ------------------------------------------------------------------

class TransformBroadcaster:
    """tf2_ros.TransformBroadcaster: transforms out on /tf."""

    _TOPIC = '/tf'

    def __init__(self, node, qos=None):
        self._publisher = node.create_publisher(
            messages.message_class('tf2_msgs', 'TFMessage'), self._TOPIC,
            qos or self._qos())

    @staticmethod
    def _qos():
        return QoSProfile(depth=100)

    def sendTransform(self, transform):  # noqa: N802 - tf2_ros's own name
        transforms = list(transform) if isinstance(transform, (list, tuple)) else [transform]
        self._publisher.publish(
            messages.message_class('tf2_msgs', 'TFMessage')(transforms=transforms))


class StaticTransformBroadcaster(TransformBroadcaster):
    """tf2_ros.StaticTransformBroadcaster: transforms that hold, latched on /tf_static."""

    _TOPIC = '/tf_static'

    @staticmethod
    def _qos():
        return QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
