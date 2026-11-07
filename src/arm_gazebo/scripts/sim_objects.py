#!/usr/bin/env python3
"""The twin's scene, as the object-pose topic assisted mode reads (D-053).

twin_scene publishes how the open mission's scene stands
(`arm_interfaces/SceneState` on /station/sim_scene/state, D-038, D-050):
every platform and block, its centre, turn and size, and which is held.
This turns each of those into `arm_interfaces/SceneObjects` on /objects,
the topic the assisted planner reads, which the real arm's cameras fill
from printed tags instead (arm_vision's tag_objects). So the planner is written and tried against
the simulation's own truth first, with no camera error in it, and does not
change when the feeder does.

A separate node rather than a few more lines in twin_scene, so the two can
change apart. Started with every twin (twin.launch.xml). Publishes only
when a SceneState comes, so a quiet /objects means no twin, as it does for
SceneState.

Blocks become kind 'object' (can be picked up), platforms 'place'. Their
error is 0 and their source 'sim': this is the truth, not a measurement.

**QUIET WHILE THE REAL ARM IS FLOWN.** The twin may run then too (the
cameras window's SIMULATION side), and its blocks are not on the real
table: while /station/arm/power (arm_power, latched) is ON or ON_PARKED,
arm_vision's tag_objects fills /objects from the cameras instead, and this
publishes nothing. With no arm_power at all (run_sim.sh, a test rig) it
publishes as before.
"""

import math
import signal
import sys

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions

STATE_TOPIC = '/station/sim_scene/state'
OBJECTS_TOPIC = '/objects'
FRAME = 'base_link'
KINDS = {'block': 'object', 'platform': 'place'}
POWER_TOPIC = '/station/arm/power'
# arm_station/power/arm_sequence.py's ON and ON_PARKED, as arm_vision's
# tag_objects has them; a test there holds both to arm_sequence.
REAL_ARM_STATES = ('ON', 'ON_PARKED')


def publishes(power):
    """Whether the twin's truth goes on /objects while the arm's power reads `power`."""
    return power not in REAL_ARM_STATES


def objects_from_state(state, msgs):
    """The SceneObjects a SceneState describes. `msgs` gives the message types.

    Passed in, not imported here, so the mapping is testable with stand-ins.
    """
    out = msgs.SceneObjects()
    out.header.frame_id = FRAME
    out.header.stamp = state.header.stamp
    count = len(state.names)
    for i in range(count):
        o = msgs.SceneObject()
        o.name = state.names[i]
        # The printed tag it stands for (D-062), as the tag localiser
        # gives a real one; -1 for none, and from a twin built before it.
        o.tag_id = int(state.tags[i]) if i < len(getattr(state, 'tags', ())) else -1
        o.source = 'sim'
        o.kind = KINDS.get(state.kinds[i], 'place')
        o.pose.position.x = state.centres[i].x
        o.pose.position.y = state.centres[i].y
        o.pose.position.z = state.centres[i].z
        yaw = state.yaws[i] if i < len(state.yaws) else 0.0
        o.pose.orientation.z = math.sin(yaw / 2.0)
        o.pose.orientation.w = math.cos(yaw / 2.0)
        o.size = state.sizes[i]
        o.shape = state.shapes[i] if state.shapes[i] in ('box', 'cylinder') else 'box'
        o.mesh = ''
        o.mesh_scale = 1.0
        if i < len(state.colors):
            o.color = state.colors[i]
        o.held = bool(state.held) and state.held == o.name
        o.seen = state.header.stamp
        o.error_m = 0.0
        out.objects.append(o)
    out.objects.sort(key=lambda obj: obj.name)
    return out


class SimObjects(Node):

    def __init__(self):
        super().__init__('sim_objects')
        import arm_interfaces.msg as msgs
        self._msgs = msgs
        self._pub = self.create_publisher(msgs.SceneObjects, OBJECTS_TOPIC, QoSProfile(depth=1))
        self.create_subscription(msgs.SceneState, STATE_TOPIC, self._on_state, 10)
        from std_msgs.msg import String
        self._power = ''
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                             reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(String, POWER_TOPIC, self._on_power, latched)
        self.get_logger().info(f'{STATE_TOPIC} -> {OBJECTS_TOPIC}, but not while '
                               f'{POWER_TOPIC} is {" or ".join(REAL_ARM_STATES)}')

    def _on_power(self, msg):
        if publishes(msg.data) != publishes(self._power):
            self.get_logger().info(f'arm {msg.data}: ' + (
                'the twin fills /objects again' if publishes(msg.data)
                else 'leaving /objects to the real arm\'s cameras'))
        self._power = msg.data

    def _on_state(self, state):
        if publishes(self._power):
            self._pub.publish(objects_from_state(state, self._msgs))


def main(args=None):
    # A signal only stops the loop: under rclpy's own handlers a stop while
    # publishing raised "publisher's context is invalid" (CLAUDE.md's table).
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)
    stopping = []
    signal.signal(signal.SIGINT, lambda *_: stopping.append(1))
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    node = SimObjects()
    try:
        while not stopping and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.2)
    except ExternalShutdownException:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    sys.exit(main())
