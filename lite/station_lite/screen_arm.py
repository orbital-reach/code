"""
The arm on the screen, for Station Lite: what ros2_control's mock arm does. D-069.

On the station the screen arm is four programs (arm_bringup's
control.launch.xml): robot_state_publisher, and a controller_manager running
mock_components/GenericSystem with two joint_trajectory_controllers
(`arm_trajectory_controller`, and `gripper_controller` where the tool has
jaws) and the joint_state_broadcaster. Lite has this one node in their place.
Which controllers, their joints and the update rate are read from the
station's own `arm_bringup/config/ros2_controllers.yaml`; the joints, their
starting values and the mimic joints from the tool's description.

WHAT IS KEPT, because teleop and the GUI lean on it:

- **Each controller listens on `/<controller>/joint_trajectory`**, RELIABLE
  and VOLATILE as joint_trajectory_controller's own subscription is, and
  takes a trajectory only for exactly its joints, in any order.
- **A trajectory is followed from where the joints were commanded as it
  arrived** (`interpolate_from_desired_state`). It starts at its stamp, or
  as it arrives when the stamp is zero, as teleop's always is, and goes in
  straight lines to each point at its `time_from_start`, which is how the
  controller interpolates points that carry positions only, and holds the
  last. A new trajectory replaces the one before.
- **One update read, one sampled ahead.** Each update reads the joints as
  the last update commanded them, says them on `/joint_states`, then lets
  the controllers command the trajectory where it will be one period on:
  so what is said is where the trajectory is now, no later.
- **`/joint_states` every update, 100 a second**, every joint with a state
  interface, SORTED BY NAME as the joint_state_broadcaster sends them
  (`gripper_joint`, its mimic joints, then `joint1` to `joint6`); a mimic
  joint follows its joint by the description's multiplier and offset;
  velocity 0 (-0 on a mimic with a negative multiplier), effort 0 where
  the joint has the interface and NaN where not.
- **`/robot_description`, latched**, as robot_state_publisher says it: the
  GUI's joint buttons are made from it.

COMPARED with the real mock stack on 2026-11-22, with the user's leave
(lite/tests_against_real/test_mock_arm.py, mock_arm_drive.py): the same
four programs control.launch.xml starts, on a private domain, and Lite's,
put through one set of trajectories. The first run found the names in
another order and Lite about 10 ms behind (half of a 0.5 s step at 265.6
ms against 254.2; 12.5 mrad behind a teleop-like stream against 5.3).
What is above is what it found. Not compared: the refusals' exact words.

NOT HERE: /tf and /tf_static (nothing in Lite reads them yet; Lite's drawn
view works the arm out from /joint_states), the controllers' state topics,
goal tolerances, the controller manager's services, joint limits
(`enforce_command_limits: false` on the station too).
"""

import math
import time
import xml.etree.ElementTree as ET

from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from trajectory_msgs.msg import JointTrajectory

from station_lite import params

TRAJECTORY_CONTROLLER = 'joint_trajectory_controller/JointTrajectoryController'
STATE_BROADCASTER = 'joint_state_broadcaster/JointStateBroadcaster'

# joint_trajectory_controller's subscription: rclcpp::SystemDefaultsQoS(),
# which on the station's Fast DDS is reliable and volatile, depth 10.
TRAJECTORY_QOS = QoSProfile(depth=10)
# joint_state_broadcaster's publisher, the same.
JOINT_STATES_QOS = QoSProfile(depth=10)
# robot_state_publisher's /robot_description.
DESCRIPTION_QOS = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                             reliability=ReliabilityPolicy.RELIABLE)


class DescriptionError(ValueError):
    """A description or controllers file the screen arm cannot run."""


def _seconds(duration) -> float:
    return duration.sec + duration.nanosec * 1e-9


class Joint:
    """One joint the mock arm has: where it starts, and what it says."""

    def __init__(self, name, start, interfaces, commanded):
        self.name = name
        self.position = start
        self.interfaces = interfaces
        self.commanded = commanded
        self.mimic = None          # (joint name, multiplier, offset)


def read_description(urdf: str) -> list:
    """Return the ros2_control block's joints, in its order, as Joints."""
    root = ET.fromstring(urdf)
    blocks = root.findall('ros2_control')
    if len(blocks) != 1:
        raise DescriptionError(f'a description with one <ros2_control>, not {len(blocks)}')
    plugin = blocks[0].findtext('hardware/plugin', '').strip()
    if plugin != 'mock_components/GenericSystem':
        raise DescriptionError(f'the screen arm stands in for mock hardware, not {plugin!r}')
    joints = []
    for element in blocks[0].findall('joint'):
        start = None
        interfaces = []
        for state in element.findall('state_interface'):
            interfaces.append(state.get('name'))
            if state.get('name') == 'position':
                for param in state.findall('param'):
                    if param.get('name') == 'initial_value':
                        start = float(param.text)
        if 'position' not in interfaces:
            raise DescriptionError(f'{element.get("name")} has no position to say')
        commanded = [c.get('name') for c in element.findall('command_interface')]
        if commanded not in ([], ['position']):
            raise DescriptionError(f'{element.get("name")}: commanded by {commanded}; '
                                   f'the screen arm takes positions only')
        joints.append(Joint(element.get('name'), 0.0 if start is None else start,
                            interfaces, bool(commanded)))
    by_name = {j.name: j for j in joints}
    for element in root.findall('joint'):
        mimic = element.find('mimic')
        if mimic is not None and element.get('name') in by_name:
            by_name[element.get('name')].mimic = (
                mimic.get('joint'), float(mimic.get('multiplier', 1.0)),
                float(mimic.get('offset', 0.0)))
    for joint in joints:
        if joint.mimic and joint.mimic[0] not in by_name:
            raise DescriptionError(f'{joint.name} mimics {joint.mimic[0]}, which it has not')
    return joints


class Follower:
    """One joint_trajectory_controller: the trajectory it follows, and its command."""

    def __init__(self, name, joints):
        self.name = name
        self.joints = list(joints)
        self._plan = None        # (start s, [(t s, [positions])]), positions in self.joints order
        self._before = None      # (t s, [positions]) where the joints were as it began
        self.received = 0

    def take(self, msg, now: float, desired: list):
        """Take a trajectory, or return why the controller would refuse it.

        `desired` is where the joints are commanded as it arrives: its start.
        """
        names = list(msg.joint_names)
        if not names:
            return 'Empty joint names.'
        if sorted(names) != sorted(self.joints) or len(set(names)) != len(names):
            return (f"Joints on incoming trajectory don't match the controller joints: "
                    f'{names} for {self.joints}')
        if not msg.points:
            return 'Empty trajectory received.'
        order = [names.index(j) for j in self.joints]
        points, last = [], None
        for i, point in enumerate(msg.points):
            if len(point.positions) != len(names):
                return f'Point {i} has {len(point.positions)} positions for {len(names)} joints.'
            t = _seconds(point.time_from_start)
            if last is not None and t <= last:
                return f'Time between points {i - 1} and {i} is not strictly increasing.'
            last = t
            points.append((t, [float(point.positions[k]) for k in order]))
        stamp = _seconds(msg.header.stamp)
        start = now if stamp == 0.0 else stamp - time.time() + now
        if stamp != 0.0 and start + points[-1][0] < now:
            return 'Received trajectory with non-zero start time that ends in the past.'
        self._plan = (start, points)
        self._before = (now, [float(v) for v in desired])
        self.received += 1
        return None

    def command(self, now: float, positions: list) -> list:
        """Return where the joints are commanded to at `now`, given where they are."""
        if self._plan is None:
            return positions
        start, points = self._plan
        t = now - start
        if t >= points[-1][0]:
            return list(points[-1][1])
        # Where the joints were commanded as the trajectory arrived is its
        # first point, at the time it arrived.
        knots = [(self._before[0] - start, self._before[1])] + points
        for (ta, qa), (tb, qb) in zip(knots, knots[1:]):
            if t <= tb:
                if tb <= ta:
                    return list(qb)
                share = max(0.0, (t - ta) / (tb - ta))
                return [a + (b - a) * share for a, b in zip(qa, qb)]
        return list(points[-1][1])


def read_controllers(path, active):
    """Return {controller: joints} for the trajectory controllers in `active`, and the rate."""
    text = open(path, encoding='utf-8').read()
    manager = params.read(text, 'controller_manager')
    rate = float(manager.get('update_rate', 100))
    followers = {}
    for name in active:
        kind = manager.get(f'{name}.type')
        if kind == STATE_BROADCASTER:
            continue
        if kind != TRAJECTORY_CONTROLLER:
            raise DescriptionError(f'{name}: a {kind!r}, which the screen arm cannot run')
        settings = params.read(text, name)
        if settings.get('command_interfaces') != ['position']:
            raise DescriptionError(f'{name}: commands {settings.get("command_interfaces")}')
        followers[name] = settings['joints']
    return followers, rate


class ScreenArm(Node):
    """The mock arm, its trajectory controllers and its joint-state broadcaster, as one node."""

    def __init__(self, urdf: str, controllers_file, active, clock=time.monotonic):
        """Run the controllers named in `active`: which, is the launch file's to say (stack.py)."""
        super().__init__('controller_manager')
        self._now = clock
        self._joints = read_description(urdf)
        self._by_name = {j.name: j for j in self._joints}
        commanded = [j.name for j in self._joints if j.commanded]
        self.active = list(active)
        joints_of, rate = read_controllers(controllers_file, self.active)
        self.followers = {}
        for name, joints in joints_of.items():
            missing = [j for j in joints if j not in commanded]
            if missing:
                raise DescriptionError(f'{name} drives {missing}, which this tool has not')
            self.followers[name] = Follower(name, joints)
            self.create_subscription(
                JointTrajectory, f'/{name}/joint_trajectory',
                lambda msg, f=self.followers[name]: self._on_trajectory(f, msg),
                TRAJECTORY_QOS)
        # What the controllers commanded last update: read back as the state
        # at the next, as the mock arm does.
        self._command = {j.name: j.position for j in self._joints if j.commanded}
        self.states_pub = self.create_publisher(JointState, '/joint_states', JOINT_STATES_QOS)
        description = self.create_publisher(String, '/robot_description', DESCRIPTION_QOS)
        description.publish(String(data=urdf))
        self.period = 1.0 / rate
        self.create_timer(self.period, self.update)
        self.get_logger().info(
            f'Screen arm up: {", ".join(self.active)} at {rate:g} Hz, '
            f'{len(self._joints)} joints')

    def controller_states(self) -> dict:
        """{controller: 'active'}, what list_controllers would answer: all, while it runs."""
        return {name: 'active' for name in self.active}

    def positions(self) -> dict:
        """{joint: position}, as the last update said them."""
        return {j.name: j.position for j in self._joints}

    def _on_trajectory(self, follower, msg):
        why = follower.take(msg, self._now(), [self._command[j] for j in follower.joints])
        if why is not None:
            self.get_logger().error(f'{follower.name}: {why}', throttle_duration_sec=5.0)

    def update(self):
        """One controller-manager cycle: read, broadcast, then the controllers command."""
        now = self._now()
        for name, value in self._command.items():
            self._by_name[name].position = value
        for joint in self._joints:
            if joint.mimic:
                source, multiplier, offset = joint.mimic
                joint.position = self._by_name[source].position * multiplier + offset
        self._broadcast()
        for follower in self.followers.values():
            where = [self._by_name[j].position for j in follower.joints]
            ahead = follower.command(now + self.period, where)
            for name, value in zip(follower.joints, ahead):
                self._command[name] = value

    def _broadcast(self):
        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        joints = sorted(self._joints, key=lambda j: j.name)
        msg.name = [j.name for j in joints]
        msg.position = [j.position for j in joints]
        msg.velocity = [(0.0 * j.mimic[1] if j.mimic else 0.0)
                        if 'velocity' in j.interfaces else math.nan for j in joints]
        msg.effort = [0.0 if 'effort' in j.interfaces else math.nan for j in joints]
        self.states_pub.publish(msg)
