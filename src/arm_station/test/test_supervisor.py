"""The supervisor's one piece of real machinery: polling list_controllers.

Everything about what a reading MEANS is in test_assessment.py. What is left
here is the part that talks to ROS, and specifically the failure that a pure
test cannot reach - a service call that never comes back.
"""

import pytest
import rclpy
from controller_manager_msgs.msg import ControllerState
from controller_manager_msgs.srv import ListControllers

from arm_station.health.assessment import assess, is_ready
from arm_station.health.supervisor import CONTROLLER_CALL_TIMEOUT_S, Supervisor

ACTIVE = {'joint_state_broadcaster': 'active', 'arm_trajectory_controller': 'active'}


class HangingFuture:
    """A call the server never answers, which is what a dead server leaves."""

    def __init__(self):
        self.cancelled = False

    def done(self):
        return False

    def cancel(self):
        self.cancelled = True


class DoneFuture:

    def __init__(self, response):
        self._response = response

    def done(self):
        return True

    def result(self):
        return self._response


class StubClient:

    def __init__(self, future, ready=True):
        self.future = future
        self.ready = ready
        self.calls = 0

    def service_is_ready(self):
        return self.ready

    def call_async(self, _request):
        self.calls += 1
        return self.future

    def remove_pending_request(self, _future):
        pass


def response_with(states):
    response = ListControllers.Response()
    response.controller = [ControllerState(name=name, state=state)
                           for name, state in states.items()]
    return response


@pytest.fixture
def node():
    rclpy.init()
    supervisor = Supervisor()
    yield supervisor
    supervisor.destroy_node()
    if rclpy.ok():
        rclpy.shutdown()


def test_a_completed_call_updates_the_controller_states(node):
    node._controllers_client = StubClient(DoneFuture(response_with(ACTIVE)))
    node._poll_controllers()   # issues the call
    node._poll_controllers()   # collects it
    assert node._controller_states == ACTIVE
    assert is_ready(assess(node._observe()))


def test_an_unanswered_call_stops_being_believed(node):
    """The bug this test exists for, measured on the Pi 2026-09-19.

    rclpy leaves the future of a request whose server died pending forever:
    it never resolves and never raises. The poll used to return early on that
    every tick, so the last good answer - CONTROLLERS_READY - was believed for
    the rest of the session and the splash never returned over a dead stack.
    """
    node._controller_states = dict(ACTIVE)
    hanging = HangingFuture()
    node._controllers_client = StubClient(hanging)

    node._poll_controllers()
    assert node._pending is hanging

    # Inside the timeout the last good answer legitimately still stands.
    node._poll_controllers()
    assert node._controller_states == ACTIVE

    # Past it, the supervisor must admit it no longer knows.
    node._pending_since -= CONTROLLER_CALL_TIMEOUT_S + 1.0
    node._poll_controllers()

    assert hanging.cancelled, 'the dangling request was never cancelled'
    assert node._controller_states is None
    assert not is_ready(assess(node._observe())), 'the splash would not have returned'


def test_the_supervisor_recovers_after_a_hung_call(node):
    node._controllers_client = StubClient(HangingFuture())
    node._poll_controllers()
    node._pending_since -= CONTROLLER_CALL_TIMEOUT_S + 1.0
    node._poll_controllers()
    assert node._controller_states is None

    # controller_manager comes back. Recovery costs one MORE timeout cycle,
    # and that is not a defect: having timed out, the supervisor immediately
    # re-issued a request, and that one went to the server that was still
    # dead. It cannot learn about the new server until that stale request is
    # flushed too. What matters is that it does recover, rather than staying
    # wedged on the first failure forever.
    node._controllers_client = StubClient(DoneFuture(response_with(ACTIVE)))
    node._pending_since -= CONTROLLER_CALL_TIMEOUT_S + 1.0
    node._poll_controllers()   # flush the stale request, ask the new server
    node._poll_controllers()   # collect the answer
    assert node._controller_states == ACTIVE


def test_an_absent_service_clears_the_controller_states(node):
    node._controller_states = dict(ACTIVE)
    node._controllers_client = StubClient(HangingFuture(), ready=False)
    node._poll_controllers()
    assert node._controller_states is None
    assert node._controllers_client.calls == 0


def test_contact_and_park_reach_the_observation(node):
    """/arm/contact and /arm_teleop/mode, as the callbacks receive them."""
    from arm_interfaces.msg import ArmContact
    from std_msgs.msg import String
    assert node._observe().contact is None
    node._on_contact(ArmContact(level='HARD'))
    node._on_mode(String(data='PARK'))
    obs = node._observe()
    assert (obs.contact, obs.parking) == ('HARD', True)
    node._on_mode(String(data='CARTESIAN'))
    assert not node._observe().parking
