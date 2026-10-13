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
    return node, rec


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


def test_contact_detection_is_off_by_default():
    """
    Contact detection stays off unless asked for.

    The operator switched it off on 2026-10-13 (D-036): joint 2 cannot be
    read while the arm moves, so a push it carries would go unseen.
    contact_port 9001 turns it back on, with the relay's --bus-port 9001;
    test_jetson_relay_bus.py pins the relay's half.
    """
    source = (PKG / 'arm_hardware' / 'mycobot_bridge.py').read_text()
    assert "self.declare_parameter('contact_port', 0)" in source
