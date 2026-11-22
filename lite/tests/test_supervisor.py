"""
Lite's supervisor: it gathers what the station's supervisor gathers, and judges by its rules.

The station's `health/supervisor.py` cannot run in Lite (supervisor.py says
why), but it can be loaded here, with its service type and its pinger stood
in for, so that its subscriptions and its Observation can be read off it and
held against Lite's: a reading the station adds fails these tests until Lite
gathers it too.
"""

import ast
import dataclasses
import inspect
import sys
import time
import types

from diagnostic_msgs.msg import DiagnosticArray
import pytest
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from sensor_msgs.msg import JointState
from std_msgs.msg import Bool, String

from arm_station.health.assessment import Observation
from station_lite import supervisor as lite
from station_lite.ros import core

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)


@pytest.fixture
def station(ros, monkeypatch):
    """The station's own supervisor module, loaded on the stand-ins."""
    srv = types.ModuleType('controller_manager_msgs.srv')
    srv.ListControllers = type('ListControllers', (), {'Request': object})
    monkeypatch.setitem(sys.modules, 'controller_manager_msgs.srv', srv)
    monkeypatch.delitem(sys.modules, 'arm_station.health.supervisor', raising=False)
    from arm_station.health import supervisor
    # Never a ping, never a client: only its wiring is wanted.
    monkeypatch.setattr(supervisor, 'Reachability',
                        lambda targets: types.SimpleNamespace(start=lambda: None,
                                                              snapshot=lambda: {}))
    monkeypatch.setattr(core.Node, 'create_client', lambda self, *a, **k: None, raising=False)
    return supervisor


def wiring(node):
    return sorted((s.topic_name, s.msg_type.__name__, s.qos_profile.reliability,
                   s.qos_profile.durability, s.qos_profile.depth)
                  for s in node._subscriptions)


def keywords(function):
    tree = ast.parse(inspect.getsource(function).strip().replace('\n    ', '\n'))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and getattr(n.func, 'id', None) == 'Observation']
    assert len(calls) == 1, calls
    return {k.arg for k in calls[0].keywords}


def test_it_hears_what_the_stations_supervisor_hears_with_its_qos(station):
    theirs = station.Supervisor(parameter_overrides=[
        core.Parameter('camera_pi_host', value='')])
    ours = lite.LiteSupervisor(lambda: {})
    assert wiring(ours) == wiring(theirs)


def test_it_fills_every_field_the_station_fills_but_the_devices(station):
    theirs = keywords(station.Supervisor._observe)
    ours = keywords(lite.LiteSupervisor.observe)
    assert theirs - ours == {'devices'}
    assert ours <= theirs
    every = {f.name for f in dataclasses.fields(Observation)}
    assert every - ours <= set(lite.LEFT_AT_DEFAULT), every - ours
    assert 'devices' in lite.LEFT_AT_DEFAULT


def test_its_constants_are_the_stations(station):
    assert lite.RATE_HZ == station.DEFAULT_RATE_HZ
    assert lite.LEVEL_TO_DIAGNOSTIC == station.LEVEL_TO_DIAGNOSTIC
    for name in ('LATCHED', 'SENSOR'):
        a, b = getattr(lite, name), getattr(station, name)
        assert (a.depth, a.reliability, a.durability) == (b.depth, b.reliability, b.durability)


def spin_for(seconds, *nodes):
    executor = SingleThreadedExecutor()
    for node in nodes:
        executor.add_node(node)
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        executor.spin_once(timeout_sec=end - time.monotonic())


def test_ready_follows_the_controllers_alone_as_the_stations_rule_says(ros):
    """assessment.is_ready: the splash means the stack is not up, nothing else."""
    states = {}
    node = lite.LiteSupervisor(lambda: states)
    said, codes_heard = [], []
    gui = Node('gui')
    gui.create_subscription(Bool, '/station/ready', lambda m: said.append(m.data), LATCHED)
    gui.create_subscription(DiagnosticArray, '/station/diagnostics',
                            lambda m: codes_heard.append({s.message for s in m.status}), 10)
    arm = Node('arm')
    joints = arm.create_publisher(JointState, '/joint_states', 10)
    mode = arm.create_publisher(String, '/arm_teleop/mode', LATCHED)
    spin_for(0.6, node, gui)
    assert said == [False]
    states.update(joint_state_broadcaster='active', arm_trajectory_controller='active')
    mode.publish(String(data='HEAD'))
    joints.publish(JointState(name=['joint1'], position=[0.0]))
    spin_for(0.6, node, gui, arm)
    assert said == [False, True]
    assert 'ARM_READY' in codes_heard[-1]
    # The joints go quiet past the station's 1 s: a finding, still ready.
    spin_for(1.6, node, gui)
    assert said == [False, True]
    assert 'ARM_FEEDBACK_LOST' in codes_heard[-1]
    states.clear()
    spin_for(0.6, node, gui)
    assert said == [False, True, False]
