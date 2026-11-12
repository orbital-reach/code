"""
mycobot_bridge's half of contact detection (D-036): /arm/contact and the log.

What contact_watch queues, the bridge publishes latched on /arm/contact and
says in the log, red for CONTACT and HARD; HARD carries the pose to hold.
Tested the way test_mycobot_bridge.py tests its command path, on an object
built without an arm. Named to run after the lint tests, as that file does:
it imports rclpy, which starts native threads, and their forks then warn.
"""
import importlib
import math
import pathlib
import sys
import types

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1]
JOINTS = ['joint%d' % i for i in range(1, 7)]
SENT = [0.5, -20.0, -50.0, -21.0, 1.0, 3.0]


@pytest.fixture(scope='module')
def cw():
    """Import arm_hardware.contact_watch from the source tree."""
    sys.path.insert(0, str(PKG))
    m = importlib.import_module('arm_hardware.contact_watch')
    assert str(PKG) in m.__file__
    return m


@pytest.fixture
def mod():
    """Import the bridge. rclpy and arm_interfaces are real and installed."""
    sys.path.insert(0, str(PKG))
    return importlib.reload(
        importlib.import_module('arm_hardware.mycobot_bridge'))


class Recorder:
    """A publisher, and a logger, that keep what they are given."""

    def __init__(self):
        """Start empty."""
        self.msgs = []
        self.lines = []

    def publish(self, msg):
        """Keep the message."""
        self.msgs.append(msg)

    def logger(self):
        """Return a logger whose every level appends (level, text)."""
        return types.SimpleNamespace(
            info=lambda m: self.lines.append(('info', m)),
            warning=lambda m: self.lines.append(('warning', m)),
            error=lambda m: self.lines.append(('error', m)))


def _bridge(mod, events):
    rec = Recorder()
    node = object.__new__(mod.MycobotBridge)
    node.joint_names = list(JOINTS)
    node.signs = [1.0] * 6
    node.offsets = [0.0] * 6
    node.sent_deg = list(SENT)
    node.contact_pub = rec
    node.get_logger = rec.logger
    node.watcher = types.SimpleNamespace(take=lambda: list(events))
    node.rest = None
    node.contact_from = {'bus': ('OFF', None, None),
                         'rest': ('OFF', None, None)}
    node.contact_shown = None
    return node, rec


def _rest_bridge(mod, events=()):
    """Build a bridge with the rest check on, a command sent, at SENT."""
    from arm_hardware.contact_detector import RestCheck
    node, rec = _bridge(mod, events)
    node.rest = RestCheck()
    node.contact_from['rest'] = ('NONE', None, None)
    node.have_command = True
    node.show_contact()
    rec.msgs.clear()
    return node, rec


def _off(joint, by):
    read = list(SENT)
    read[joint - 1] += by
    return read


def _change(mod, level, servo=1, why='current', current=9, gap_deg=1.5):
    from arm_hardware.contact_detector import Change
    return Change(1000.0, level, servo, why, current, gap_deg)


def test_connected_and_lost_publish_none_and_off(mod, cw):
    """NONE means watching and nothing seen; OFF means not watching."""
    node, rec = _bridge(mod, [cw.Event(cw.CONNECTED, None, None),
                              cw.Event(cw.LOST, None, None)])
    node.on_contact()
    assert [m.level for m in rec.msgs] == ['NONE', 'OFF']
    assert all(m.joint == '' and not m.hold_name for m in rec.msgs)


def test_contact_is_published_and_said_in_red(mod, cw):
    """CONTACT names the joint and its numbers, holds nothing, logs error."""
    event = cw.Event(cw.CHANGE, _change(mod, 'CONTACT'), {1: 2.0})
    node, rec = _bridge(mod, [event])
    node.on_contact()
    (msg,) = rec.msgs
    assert (msg.level, msg.joint, msg.why, msg.current) == \
        ('CONTACT', 'joint1', 'current', 9.0)
    assert msg.gap == pytest.approx(math.radians(1.5))
    assert list(msg.hold_name) == [] and list(msg.hold_position) == []
    assert [lvl for lvl, _ in rec.lines] == ['error']
    assert 'CONTACT' in rec.lines[0][1] and 'keeps going' in rec.lines[0][1]


def test_hard_carries_the_measured_pose_to_hold(mod, cw):
    """Readable joints as measured, joints 4 and 5 as last sent, radians."""
    measured = {1: 10.0, 2: -18.0, 3: -48.0, 6: 4.0}
    event = cw.Event(cw.CHANGE, _change(mod, 'HARD', current=17), measured)
    node, rec = _bridge(mod, [event])
    node.on_contact()
    (msg,) = rec.msgs
    assert msg.level == 'HARD'
    assert list(msg.hold_name) == JOINTS
    want = [10.0, -18.0, -48.0, SENT[3], SENT[4], 4.0]
    assert list(msg.hold_position) == \
        pytest.approx([math.radians(d) for d in want])
    assert rec.lines[0][0] == 'error' and 'STOP' in rec.lines[0][1]


def test_the_hold_goes_through_the_bridges_sign_and_offset(mod, cw):
    """A corrected joint is held where the state path would report it."""
    event = cw.Event(cw.CHANGE, _change(mod, 'HARD'), {1: 10.0})
    node, rec = _bridge(mod, [event])
    node.signs[0] = -1.0
    node.offsets[0] = 2.0
    node.on_contact()
    assert rec.msgs[0].hold_position[0] == \
        pytest.approx(math.radians(-10.0 + 2.0))


def test_contact_detection_is_on_by_default():
    """
    Both watchers are on unless switched off (D-066).

    Off from 2026-10-13 (D-036), when joint 2 could not be read while the
    arm moved; on again with the rest check beside the bus.
    test_jetson_relay_bus.py pins the relay's half, --bus-port 9001.
    """
    source = (PKG / 'arm_hardware' / 'mycobot_bridge.py').read_text()
    assert "self.declare_parameter('contact_port', BUS_PORT)" in source
    assert "self.declare_parameter('rest_check', True)" in source


def test_a_rest_contact_is_published_and_said_in_red(mod):
    """Two reads with joint 2 held 2 deg up: CONTACT, why rest, no hold."""
    from arm_hardware.contact_detector import REST_SAG_DEG
    node, rec = _rest_bridge(mod)
    node.check_rest(_off(2, 2.0))
    assert rec.msgs == []
    node.check_rest(_off(2, 2.0))
    (msg,) = rec.msgs
    assert (msg.level, msg.joint, msg.why) == ('CONTACT', 'joint2', 'rest')
    assert msg.gap == pytest.approx(math.radians(2.0 - REST_SAG_DEG[2]))
    assert list(msg.hold_name) == []
    assert rec.lines[-1][0] == 'error' and 'rest check' in rec.lines[-1][1]


def test_a_rest_hard_holds_all_six_as_read(mod):
    """The rest check reads every joint, 4 and 5 too: all six as read."""
    node, rec = _rest_bridge(mod)
    read = _off(4, 9.0)
    node.check_rest(read)
    node.check_rest(read)
    (msg,) = rec.msgs
    assert msg.level == 'HARD' and msg.joint == 'joint4'
    assert list(msg.hold_name) == JOINTS
    assert list(msg.hold_position) == \
        pytest.approx([math.radians(d) for d in read])


def test_nothing_is_checked_before_a_command(mod):
    """Before anything is sent, where it was sent means nothing."""
    node, rec = _rest_bridge(mod)
    node.have_command = False
    for _ in range(5):
        node.check_rest(_off(2, -20.0))
    assert rec.msgs == []


def test_the_higher_of_the_two_watchers_goes_out(mod, cw):
    """
    The bus says CONTACT, then the rest check HARD, then the rest check NONE.

    Out go CONTACT, HARD, and CONTACT again: what the bus still says.
    """
    bus = cw.Event(cw.CHANGE, _change(mod, 'CONTACT'), {1: 2.0})
    node, rec = _rest_bridge(mod, [bus])
    node.on_contact()
    node.check_rest(_off(3, 8.0))
    node.check_rest(_off(3, 8.0))
    node.check_rest(SENT)
    node.check_rest(SENT)
    assert [(m.level, m.why) for m in rec.msgs] == [
        ('CONTACT', 'current'), ('HARD', 'rest'), ('CONTACT', 'current')]


def test_a_lost_stream_does_not_hide_the_rest_check(mod, cw):
    """With the rest check on, a dropped bus stream leaves NONE, not OFF."""
    node, rec = _rest_bridge(mod, [cw.Event(cw.CONNECTED, None, None),
                                   cw.Event(cw.LOST, None, None)])
    node.on_contact()
    assert [m.level for m in rec.msgs] == []
