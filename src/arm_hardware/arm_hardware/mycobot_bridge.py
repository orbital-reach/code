#!/usr/bin/env python3
"""
The full bridge: ros2_control's topics on one side, the myCobot 280 on the other.

This is the command half of D-020, and it CAN move the arm. Its read-only
sibling, mycobot_state_bridge, still exists and is still the right thing to run
for inspection or for the conventions check - a node that provably cannot
command a servo is worth keeping around.

THEY CANNOT RUN AT THE SAME TIME, and neither can this and
scripts/mycobot_jog.py. The vendor relay accepts ONE client, and a second
connection is accepted by the kernel's backlog then never serviced, so it looks
connected and reads nothing. verify_readable catches that at startup and says
so. The single client is also why read and write live in one node here instead
of two: they share the socket.

WHICH WAY THE TOPICS POINT. The plugin is the hardware interface, so from its
point of view it WRITES commands and READS state:

    plugin  --publishes-->  joint_commands_topic  --we subscribe
    plugin  <-subscribes--  joint_states_topic    <--we publish

Defaults in the plugin itself are /robot_joint_commands and
/robot_joint_states, read out of its .so rather than its documentation.

THE SLEW LIMITER IS THE SAFETY FEATURE, and it earns its place three times
over. Every command is approached at no more than max_slew_degps, never jumped
to:

  1. It defuses the startup lunge. arm.ros2_control.xacro seeds the position
     COMMAND interface with the URDF's home pose, which it must, or the plugin
     streams NaN for the whole activation window - it has no on_activate. But
     that seed is the model's home, not wherever the arm is actually standing,
     so the first controller command can be a 76-degree jump on joint3. Slew
     limiting turns that into a ramp.
  2. It stops the commanded pose outrunning the real one. Commanding faster
     than the arm moves means a released key does not stop the arm, because it
     is still working through the gap. The ceiling is 21 deg/s, and every
     joint does 28.8-31.2 deg/s at speed 20 - all six timed on 2026-10-07;
     the 21 was an earlier joint1 measurement that read low - so the ceiling
     sits safely under each of them, and above the 20.6 deg/s that teleop's
     Fastest speed commands (Fast: 17.2), so it never trims a teleop stream.
  3. It was the standing hypothesis for the jitter the operator reported: with
     the step matched to what the servo covers in one period, the arm should
     neither finish early and wait nor fall behind. It is NOT matched now - at
     21 against a real 30 deg/s, the servo finishes each step early and waits
     - yet the operator could not tell teleop's steps from a single command
     (docs/mycobot-teleop-investigation.md, the judder demo), and kept this
     speed on purpose on 2026-10-01.

WHAT IS NOT HERE. No Cartesian anything: joint2 to joint5 conventions are
still unverified, so a wrong mapping must stay visible as a wrong joint moving
rather than as an end effector going somewhere nobody asked. Joint-space first
is a safety ordering, not a scheduling accident.
"""
import math
import os
import signal
import socket
import sys
import threading
import time

from arm_hardware.contact_detector import CONTACT, HARD, NONE, RestCheck
from arm_hardware.contact_watch import (BUS_PORT, BusWatcher, CHANGE,
                                        CONNECTED, LOST)
# Imported rather than copied, and deliberately NOT refactored into a shared
# module yet: mycobot_state_bridge is verified against the physical arm, and
# moving its code while the arm was powered down would have meant shipping an
# unverifiable change. Rename when there is hardware to re-verify against.
from arm_hardware.mycobot_state_bridge import (
    BAD_READ_COMPLAINT,
    DEFAULT_JOINTS,
    import_pymycobot,
    JOINT_COUNT,
    STARTUP_READ_GAP,
    to_radians,
)
from arm_interfaces.msg import ArmContact
import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from rclpy.qos import (DurabilityPolicy, qos_profile_sensor_data, QoSProfile,
                       ReliabilityPolicy)
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import JointState

# The speed every command is sent at, and the slew ceiling that goes with it.
# MEASURED_DEGPS got its name when 21 deg/s was believed to be speed 20's
# measured rate (2026-09-30). Re-measured on 2026-10-01 without polling during
# motion, joint1 does about 30 deg/s at speed 20 (scripts/mycobot_speed.py,
# docs/mycobot-hardware.md section 0), and on 2026-10-07 every joint did
# 28.8-31.2. The value stays 21 on purpose. The operator's speed is chosen in
# cartesian_teleop (SPEED_SHARES: slow, normal, fast, fastest), whose Fastest
# level commands a joint at most 20.6 deg/s (since 2026-10-28; Fast is 17.2),
# so this ceiling never trims teleop and
# only shapes the startup ramp. Teleop past 21 deg/s would need this raised
# too, and joint_velocity in mycobot_280_macro.xacro with it.
MEASURED_SPEED = 20
MEASURED_DEGPS = 21.0

# Relay budget. It sustained 55.6 Hz of round trips and takes one client, so
# reads plus writes must stay under that with room to spare. 25 + 15 = 40.
DEFAULT_WRITE_HZ = 25.0
DEFAULT_READ_HZ = 15.0
RELAY_CEILING_HZ = 55.0

# Degrees clear of the firmware's own stops. The firmware's limits, not the
# URDF's: the URDF was looser than the firmware on four of six joints until
# 2026-09-30, and the firmware is what actually stops the joint.
LIMIT_MARGIN = 5.0

# The firmware's own limits, read off this arm on 2026-09-30
# (docs/mycobot-hardware.md section 6). Startup still reads them, so a
# reconfigured arm is noticed, but a read further than LIMIT_TRUST_DEG from
# this table is not believed.
#
# Why: pymycobot returns -1 for a failed read, and -1 is a perfectly
# plausible-looking number. Before this, one failed read of joint1's minimum
# became a limit of +4 degrees (-1 plus the margin), and the bridge would have
# silently refused to move joint1 below +4 - indistinguishable from "not
# responding", with no error anywhere. On 2026-10-01 about half of all reads
# came back empty - the vendor relay's parser was losing the board's replies,
# since fixed in scripts/jetson_relay.py - so this was a matter of time, and
# any read can still fail.
KNOWN_LIMITS_DEG = [(-168.0, 168.0), (-140.0, 140.0), (-150.0, 150.0),
                    (-150.0, 150.0), (-155.0, 160.0), (-180.0, 180.0)]
LIMIT_TRUST_DEG = 10.0
LIMIT_READ_TRIES = 3

# Startup reads before giving up. Its own constant rather than the state
# bridge's STARTUP_READ_TRIES (5), which stays as it was: that node is
# read-only and is never the one the operator is waiting on.
BRIDGE_STARTUP_TRIES = 8

# Refresh mode: tries for each read of it, and for setting it. FACTORY is what
# this arm shipped with and what is put back if the mode at startup cannot be
# read - never pymycobot's -1, which would go out as a mode.
FRESH_TRIES = 3
FACTORY_FRESH_MODE = 0

# How long connect() waits for the relay to take the connection. pymycobot
# connects with no timeout at all, and a relay that cannot take another client
# does not refuse it: the attempt just hangs until the kernel gives up, which
# with this station's tcp_syn_retries=6 is ESTIMATED at 127 s - computed, not
# timed. Seen on 2026-10-01, when nine launches queued behind a bridge that had
# not exited: two were let in and never answered, and the other seven hung
# inside connect until they were killed.
CONNECT_TIMEOUT_S = 5.0

# How often the main loop looks up from ROS work to check STOP.
STOP_POLL_S = 0.1

# Set by SIGINT or SIGTERM - see _request_stop. Read by the main loop, and by
# the startup loops so that a stop during startup does not wait for them.
STOP = threading.Event()

# A command this far from the arm's MEASURED pose is refused outright.
#
# This exists because the slew limiter alone was not enough, proved on the
# first real bring-up on 2026-10-01. The plugin's state interface carries
# initial_value from the URDF, which mock hardware needs and a real arm does
# not: for the ~2.5 s the bridge takes to connect, the plugin reports the
# URDF's home pose as though it were measured. arm_trajectory_controller
# activates inside that window, reads the home pose, latches it as its hold
# target, and publishes it. The bridge then drove the arm 75 degrees to get
# there - slew limited into a gentle ramp, which is why nothing broke, but
# nobody asked for it.
#
# The insight is that initial_value on a STATE interface is a lie with a
# lifetime, and a controller believes it and acts on it. Seeding the COMMAND
# interface, which is what D-020's trap names, prevents NaN and does nothing
# about this.
#
# ARMED AT STARTUP ONLY, and the reason is a bug this guard caused.
#
# The first version refused any divergent command, forever. On the first real
# teleop session on 2026-10-01 that froze the arm a second in: cartesian_teleop
# commanded faster than the arm could follow (the URDF's velocity limit was an
# estimate 2.7x too high), the gap crossed this threshold, and every command
# after was refused. With closed_loop false, cartesian_teleop never pulls its
# target back toward measurement, so the gap never closed and no key could
# clear it. The operator saw "very jerky, then it stopped responding".
#
# cartesian_teleop's own _yield_if_diverged documents this exact design as a
# bug it already fixed - "the hold was permanent ... no key could clear it" -
# and this guard rebuilt it one layer down.
#
# The fix follows from what the guard is actually FOR. Divergence before the
# first accepted command means the controller is acting on the URDF's
# initial_value instead of on measurement, and refusing is right: the arm has
# not moved and the cause is unambiguous. Once a command within range HAS been
# accepted, the controller provably has real state, so later divergence only
# means the arm is lagging a fast command - which the slew limiter already
# bounds, and which closes on its own when the operator lets go.
MAX_COMMAND_DIVERGENCE_DEG = 15.0

# NO READS WHILE THE ARM IS BEING DRIVEN - zero, not "fewer".
#
# Measured on 2026-10-01 with scripts/mycobot_stream_timing.py, streams shaped
# like this node's: joint1 ramped 10 degrees at 25 Hz ticks.
#
#                                  commands/s   worst stall
#   serial, writes only               25.6        10.8 ms
#   serial, a read every 5th tick      4.9       557 ms
#   relay, writes only                25.3        30.7 ms
#   relay, a read every 5th tick      18.8       558 ms
#
# A get_angles issued while the arm is executing a move has roughly even odds
# of freezing the link for ~550 ms - pymycobot's 0.5 s read timeout firing -
# and it does so over direct serial as well as through the relay, so it is
# the board's behaviour and not the transport's. Streaming writes alone runs
# at the full rate with every command back in ~25 ms through the relay.
#
# The previous version cut reads to 2 Hz while driving. That was the right
# direction and the wrong amount: two coin-flips a second at half a second
# each is the "still super laggy and still kinda freezes" the operator
# reported after it. Elephant's own slider_control.py streams send_angles and
# never reads back at all - their code worked because of the thing ours did.
#
# So: from the first write until SETTLE_S after the last one, this node does
# not read. Unstalled 8 degree moves land within 1.5 deg in 0.38-0.61 s, so
# 0.6 s lets the final move finish before the first read is risked.
SETTLE_S = 0.6

# CONTACT (D-036). The relay passes the servo bus on (scripts/jetson_relay.py,
# port 9001) and contact_watch reads it on a thread of its own, so noticing
# the arm pushing on something costs this node no read and no relay budget.
# Each change of level goes out latched on CONTACT_TOPIC: OFF when nothing
# watches, NONE while something watches and sees nothing, CONTACT and HARD
# as contact_detector decides. HARD carries the pose to hold, for
# cartesian_teleop to command so the servos stop pushing; it then stops
# until STOP is pressed. Over serial, on the arm's own Jetson, there is no
# stream.
#
# Two things watch (D-066): the servo bus while the arm moves (joints 1, 2,
# 3 and 6, joint 2 only while its replies arrive; 4 and 5 as last sent in a
# hold), and RestCheck once it has stopped, from this node's own reads at
# rest (all six; see SETTLE_S). What goes out is the higher of the two. A
# rest HARD's hold is all six as read.
CONTACT_TOPIC = '/arm/contact'
OFF = 'OFF'
CONTACT_RANK = {OFF: -1, NONE: 0, CONTACT: 1, HARD: 2}
CONTACT_HZ = 20.0
LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)

# Seconds between repeats of the refusal message. Announcing once let it
# scroll away under the launch's other output; announcing every tick buries
# everything else at 100 Hz.
REFUSAL_REPEAT_S = 5.0

# STICTION LEAD: degrees each joint's goal is aimed AHEAD of where it should
# be, in the direction it is moving, while it moves.
#
# Measured on 2026-10-07 from the servo bus itself (scripts/mycobot_bus_probe.py,
# which records the board's own position polls during motion, with no
# get_angles to stall): fed a smooth 25 Hz stream, every joint sits still
# until its goal is ~1.2 deg away, then tracks it that far BEHIND for the
# whole move, and stops that far short. Reversing costs 0.2-0.4 s of standing
# still at 7 deg/s and 1.4 s at 1.5 deg/s. It is the servos' factory tuning
# (low P, zero I), and it is what an operator sees as lag and a stall at
# every change of direction.
#
# Aiming ahead by about that lag puts the joint ON the path instead. On
# joint1, same streams, lead 1.2: reversal 369 -> 125 ms, lag 1.27 -> 0.1
# deg, end error 1.3 -> 0.2 deg at 7 deg/s, and 1.2 -> 0.05 at 1.5 deg/s.
# docs/mycobot-teleop-investigation.md, 2026-10-07.
#
# Per joint, the mean lag measured at 7 deg/s, rounded down: joint1 1.27,
# joint2 0.76-1.00, joint3 0.67-0.87, joint6 0.88-0.96. joints 4 and 5 are
# ESTIMATED - their status packets arrive corrupt on the Jetson's copy of the
# bus - from the 0.49-0.74 deg it took to wake joint4 on 2026-10-02.
# All zeros switches the lead off (the lead_deg parameter).
LEAD_DEG = [1.2, 0.9, 0.8, 0.6, 0.6, 0.9]
LEAD_MAX_DEG = 2.0
#
# HOW THE LEAD IS SWITCHED - the second version, and why the first failed.
# The first decided per write: a joint moving more than 0.01 deg a write took
# the lead at once, either way, and 8 writes under that dropped it, all in
# one step. Scripted holds looked fine. The operator's own driving, recorded
# on 2026-10-07 through the relay's tap, did not: in multi-joint moves slow
# joints hover at 0.25 deg/s, right on that threshold, and the lead switched
# on, off or round 219 times in 121 s - a sudden ~1 deg goal jump on some joint
# every 0.55 s, each one a lurch for a servo sitting in its dead zone. Replaying
# that drive through this code reproduced it (154 jumps in the recorded part).
#
# So now: direction comes from how far the path moved over the last
# LEAD_WINDOW_WRITES writes, not one; at least LEAD_ENGAGE_DEG to take or
# reverse the lead (~0.4 deg/s), at most LEAD_RELEASE_DEG to drop it; in
# between, nothing changes. And the lead itself moves at most LEAD_RAMP_DEG a
# write, in, out or across, so it can never jump the goal.
LEAD_WINDOW_WRITES = 10
LEAD_ENGAGE_DEG = 0.15
LEAD_RELEASE_DEG = 0.04
LEAD_RAMP_DEG = 0.3

# Commands closer than this to what was last sent are not worth a round trip
# on a single-client relay. Well under the arm's own 0.77-1.05 deg
# steady-state error, so it cannot mask anything the arm could act on.
SEND_EPSILON_DEG = 0.05

# THE GRIPPER (docs/gripper-handoff.md). The end effectors this bridge can
# drive, by the end_effector name the description uses: pymycobot's
# gripper_type, and the gripper_joint range in radians that maps onto
# pymycobot's 0-100 value. closed and open are the joint's URDF limits;
# test_mycobot_bridge holds them against the description's own YAML, so a
# re-measured gripper cannot drift from what this sends. Type 4 is
# pymycobot 4.0.7's "Flexible gripper" in MyCobot280Socket. THIS arm's end
# firmware answers it, reads included (2026-10-13, docs/gripper-handoff.md):
# see gripper_reading for why the reads once looked like nonsense. Type 1 is
# its "Adaptive gripper", and its default type (D-063,
# docs/adaptive-gripper.md): NOT YET RUN, the gripper had not arrived on
# 2026-11-06.
#   servo         the gripper's id on the Atom's servo bus, for the
#                 acceleration writes. 7 for both: Elephant's own example
#                 for the adaptive gripper moves it with set_encoder(7, ...).
#   followers     its URDF <mimic> joints, reported beside gripper_joint at
#                 multiplier times its angle, so that nothing reading this
#                 node's topic sees one jaw move and the rest stay put. The
#                 hardware plugin itself ignores them: JointStateTopicSystem
#                 1.1.0 skips a mimic joint's state and works it out from
#                 gripper_joint (its source, read 2026-11-06).
#   acceleration  what the parameter gripper_acceleration stands for when it
#                 is left at -1: 100 on the flexible gripper, MEASURED
#                 (GRIPPER_ACCELERATION); 0, the firmware's own 20, on the
#                 adaptive gripper until it has been seen on it.
GRIPPER_JOINT = 'gripper_joint'
# The flexible gripper's other jaw, a URDF <mimic> of gripper_joint.
GRIPPER_MIRROR_JOINT = 'gripper_mirror_joint'
GRIPPERS = {
    'flexible_gripper': {'type': 4, 'closed': 0.0, 'open': 0.7854, 'servo': 7,
                         'followers': ((GRIPPER_MIRROR_JOINT, -1.0),),
                         'acceleration': 100},
    'adaptive_gripper': {'type': 1, 'closed': -0.74, 'open': 0.15, 'servo': 7,
                         'followers': (('gripper_left_rocker_joint', 1.0),
                                       ('gripper_left_finger_joint', -1.0),
                                       ('gripper_right_crank_joint', -1.0),
                                       ('gripper_right_rocker_joint', -1.0),
                                       ('gripper_right_finger_joint', 1.0)),
                         'acceleration': 0},
}
# The least time between two sends of a STREAMING gripper command (the
# parameter gripper_send_gap). gripper_teleop streams a target at 50 Hz while
# a control is held, and each send is a ~5-10 ms round trip on the
# single-client relay, so a stream is thinned; the moment it stops, its last
# target goes out at once (write_gripper). 0.07 s is every second tick of the
# 25 Hz write timer, 12.5 sends a second: with the arm's writes (25) that is
# 37.5 of the relay's 55.6, and reads pause while the arm is driven. It was
# 0.2 s (5 Hz, ESTIMATED) until 2026-10-13, when a rehearsal with the jaws'
# measured motion (scripts/gripper_lag_probe.py against
# scripts/fake_mycobot_relay.py) showed the jaws running on ~0.36 s after a
# 0.3 s tap: the final target waited for its slot.
GRIPPER_SEND_GAP_S = 0.07
# Value steps (of 100) not worth a round trip: 2 is 1.6 deg of jaw.
GRIPPER_DEADBAND = 2
# ESTIMATED: pymycobot's 0-100 gripper speed. Mid-range, until it is seen.
GRIPPER_SPEED = 50
# A gripper call slower than this needed pymycobot to send it again. MEASURED
# 2026-10-12 against scripts/fake_mycobot_relay.py: pymycobot 4.0.7 answers a
# gripper call in ~9 ms when the board replies, and gives up after ~900 ms
# when it never does - three tries, its socket waiting 0.3 s for each - and
# says -1. This node is single threaded, so a slow call holds the ARM's
# commands that long too. A slow call is NOT an unanswered one: on 2026-10-16
# the board dropped a gripper command's first try, answered the second, and
# the call took 0.53 s (the relay log; docs/gripper-handoff.md). Judged by
# its time, that switched a working gripper off for the run, twice in one
# morning. So a command is judged by its reply (write_gripper); reads and
# acceleration writes, which the operator does not steer by, still by time.
GRIPPER_STALL_S = 0.5
# How long after a gripper send the jaws are still moving, so are reported as
# SENT rather than read. MEASURED 2026-10-13 (scripts/mycobot_gripper_check.py,
# its moving flag): a full stroke takes 1.1-1.2 s, at speed 50 and 100 alike.
GRIPPER_SETTLE_S = 1.5
# ESTIMATED: how often settled jaws are read. Each read is ~10-14 ms on the
# single-client relay (MEASURED 2026-10-13), so 2 Hz costs ~3% of its time.
GRIPPER_READ_S = 0.5
# The gripper servo's acceleration (register 41), written after every gripper
# command: the parameter gripper_acceleration, 0 to leave it alone, -1 (its
# default) for the gripper's own in GRIPPERS. This is the flexible gripper's.
# Elephant's firmware writes 20 with each command, and at 20 the jaws barely move for
# ~0.12 s and take ~0.95 s to close. MEASURED 2026-10-13 (docs/gripper-handoff.md,
# undo row 19 of mycobot-hardware.md s1): 100, written after the command, held
# for that move - 3 units moved in 0.14 s instead of 0.20, a full close in 0.48
# s. Written once it does not stick; the next command puts 20 back.
GRIPPER_ACCELERATION = 100
GRIPPER_ACC_REGISTER = 41
# After a gripper command's reply, nothing else is asked of the board for this
# long: the acceleration write waits for it, the arm's read is skipped, and the
# gripper command goes LAST in its tick so the arm's own command is not in it.
# MEASURED 2026-10-13: requests 3, 5 and 7 ms after a gripper command's reply
# went unanswered, each holding this single-threaded node ~0.5 s (twice in 136
# station-path commands that evening); 20 ms and later, never (77 of 77).
# The other way round too: a gripper command waits this long after the ARM's
# command's reply (wait_after_arm). MEASURED 2026-10-16, the relay log of one
# station session: the one request in ~7300 left unanswered was a gripper
# command 3 ms after an arm command's reply; one 5 ms after, and four 20 ms
# or more after, were answered, and so were 19 of 19 within 4 ms of an arm
# READ's reply. Only six such pairs, so that this direction needs the same
# 20 ms is ESTIMATED, carried over from the measured one.
GRIPPER_QUIET_S = 0.02


def gripper_reading(raw):
    """
    Turn get_gripper_value's answer into a 0-100 position, or None.

    The board answers with ONE byte, which pymycobot hands over unsigned, but
    it is signed: jaws past the firmware's "closed" read below zero. MEASURED
    2026-10-13 with the gripper limp and held shut by hand: 250, i.e. -6.
    So the 251 and 255 this arm answered at startup on 2026-10-12 and -13,
    first taken for "not a position", were -5 and -1: closed jaws. -1 itself
    is pymycobot's own "nothing came back", a different thing from 255.
    """
    if isinstance(raw, bool) or not isinstance(raw, int) or raw == -1:
        return None
    if raw > 127:
        raw -= 256
    return max(0, min(100, raw))


def to_degrees(radians):
    """Inverse of mycobot_state_bridge.to_radians, for the command path."""
    return [math.degrees(r) for r in radians]


def match_by_name(msg, joint_names):
    """
    Pull our joints out of a JointState by NAME, never by index.

    D-020's first trap. The plugin's command message is RAGGED once a gripper
    is fitted - twelve names against seven positions - so zip(name, position)
    silently pairs the wrong numbers with the wrong joints. Worse, it does it
    without erroring, and the arm moves. Returning a dict keyed by name and
    looking up only what we own is immune to that, and to reordering, and to
    extra joints we do not drive.

    Returns {joint_name: position} for the joints present with a usable
    position, which may be fewer than all six.
    """
    out = {}
    names = list(getattr(msg, 'name', []) or [])
    positions = list(getattr(msg, 'position', []) or [])
    for name, position in zip(names, positions):
        if name not in joint_names:
            continue
        try:
            value = float(position)
        except (TypeError, ValueError):
            continue
        if math.isnan(value) or math.isinf(value):
            continue
        out[name] = value
    return out


def slew(current, target, max_step):
    """Step from current toward target by at most max_step. Degrees."""
    delta = target - current
    if abs(delta) <= max_step:
        return target
    return current + (max_step if delta > 0 else -max_step)


class MycobotBridge(Node):
    """Own the socket to the arm; publish its state and apply its commands."""

    def __init__(self):
        """Declare parameters, connect, set refresh mode, start the timers."""
        super().__init__('mycobot_bridge')

        self.declare_parameter('host', '')
        self.declare_parameter('port', 0)
        self.declare_parameter('device', '/dev/ttyTHS1')
        self.declare_parameter('baud', 1000000)
        self.declare_parameter('joint_names', DEFAULT_JOINTS)
        self.declare_parameter('joint_commands_topic', '/robot_joint_commands')
        self.declare_parameter('joint_states_topic', '/robot_joint_states')
        self.declare_parameter('write_rate', DEFAULT_WRITE_HZ)
        self.declare_parameter('read_rate', DEFAULT_READ_HZ)
        self.declare_parameter('speed', MEASURED_SPEED)
        self.declare_parameter('max_slew_degps', MEASURED_DEGPS)
        self.declare_parameter('signs', [1.0] * JOINT_COUNT)
        self.declare_parameter('offsets_deg', [0.0] * JOINT_COUNT)
        # Off by default. The arm's own servos hold position, so a bridge that
        # keeps re-sending a target it has already reached only spends relay
        # budget it has little of.
        self.declare_parameter('resend_held_target', False)
        self.declare_parameter('max_command_divergence_deg',
                               MAX_COMMAND_DIVERGENCE_DEG)
        self.declare_parameter('settle', SETTLE_S)
        # See LEAD_DEG. All zeros is the bridge as it was before 2026-10-07.
        self.declare_parameter('lead_deg', LEAD_DEG)
        # Off by default. A path here gets one CSV row per command received,
        # write attempted and read attempted, with monotonic timestamps and
        # durations - added on 2026-10-01 because the five-second counters
        # said "6 writes a second" and could not say WHY.
        self.declare_parameter('trace_file', '')
        # Only ever carries what was READ from the arm, never what was sent.
        # The state topic carries the sent pose while commanding (see
        # publish_sent), so this is where the truth stays available - for
        # diagnosis, and for the RViz-against-the-arm check at rest.
        self.declare_parameter('measured_topic',
                               '/mycobot/measured_joint_states')
        # What is fitted to the flange, as the description names it; a key
        # of GRIPPERS, or none. Anything else is not driven, and says so.
        self.declare_parameter('end_effector', 'none')
        self.declare_parameter('gripper_speed', GRIPPER_SPEED)
        # Read on every send, so it can be changed on a running bridge.
        self.declare_parameter('gripper_send_gap', GRIPPER_SEND_GAP_S)
        # Likewise read on every write; 0 leaves the firmware's 20, and -1
        # is the gripper's own (GRIPPERS' acceleration).
        self.declare_parameter('gripper_acceleration', -1)
        # Which end of pymycobot's 0-100 scale is OPEN. 100 is what
        # gripper_teleop's percent_open assumes; flip it here if the arm
        # turns out to run the other way, rather than in teleop.
        self.declare_parameter('gripper_open_value', 100)
        # The relay's servo-bus port, for contact detection while the arm
        # moves; 0 switches it off. See CONTACT_TOPIC. Off from 2026-10-13
        # (D-036: joint 2 cannot be read while the arm moves) and on again
        # since D-066 (2026-11-10), with the rest check beside it.
        self.declare_parameter('contact_port', BUS_PORT)
        # The rest check (D-066): each joint's angle read at rest against
        # where it was sent. False switches it off.
        self.declare_parameter('rest_check', True)

        self.joint_names = list(
            self.get_parameter('joint_names').value or DEFAULT_JOINTS)
        if len(self.joint_names) != JOINT_COUNT:
            raise ValueError(
                'joint_names must name exactly %d joints, got %d'
                % (JOINT_COUNT, len(self.joint_names)))
        self.signs = [float(s) for s in self.get_parameter('signs').value]
        self.offsets = [float(o)
                        for o in self.get_parameter('offsets_deg').value]

        self.speed = min(int(self.get_parameter('speed').value), 50)
        if self.speed != MEASURED_SPEED:
            self.get_logger().warning(
                'speed %d has never been measured on this arm; the slew '
                'ceiling is derived from speed %d at %.0f deg/s and does not '
                'apply to it' % (self.speed, MEASURED_SPEED, MEASURED_DEGPS))

        self.write_hz = float(self.get_parameter('write_rate').value)
        self.read_hz = float(self.get_parameter('read_rate').value)
        if self.write_hz + self.read_hz > RELAY_CEILING_HZ:
            self.get_logger().warning(
                "write %.0f + read %.0f Hz exceeds the relay's measured "
                '%.0f Hz ceiling on a single client; expect both to lag'
                % (self.write_hz, self.read_hz, RELAY_CEILING_HZ))

        self.max_step = \
            float(self.get_parameter('max_slew_degps').value) / self.write_hz
        self.get_logger().info(
            'slew ceiling %.1f deg/s at %.0f Hz = %.2f deg per command'
            % (float(self.get_parameter('max_slew_degps').value),
               self.write_hz, self.max_step))

        self.relay_host = None              # connect() sets it for a relay
        self.arm = self.connect()
        # Seeded from the pose verify_readable() already read - NOT from a
        # second read. That second read used to be here, unguarded, and
        # through the vendor relay about half of all get_angles came back
        # empty, even with the arm idle - its parser was losing the replies,
        # since fixed in scripts/jetson_relay.py. On 2026-10-01 that read
        # returned None on both of the operator's launches,
        # list(None) killed the node, and teleop, controllers and RViz stayed
        # up so the keys looked live while nothing reached the arm. Replayed
        # ten times, 4 of 10 startups crashed.
        #
        # Seeded from the arm, not from the URDF. Until a command arrives the
        # bridge's idea of where the arm should be is where the arm IS, so an
        # activation with no command cannot produce motion.
        measured = self.verify_readable()
        self.limits = self.read_limits()
        self.sent_deg = list(measured)
        self.target_deg = list(measured)
        self.measured_deg = list(measured)
        lead = self.get_parameter('lead_deg').value
        # The environment wins, as with MYCOBOT_TRACE_FILE below, so an A/B
        # run can switch the lead off through robot.launch.xml without a
        # launch arg threaded through two includes: MYCOBOT_LEAD_DEG=0,0,0,0,0,0
        if os.environ.get('MYCOBOT_LEAD_DEG'):
            lead = os.environ['MYCOBOT_LEAD_DEG'].split(',')
        self.lead = [min(max(float(v), 0.0), LEAD_MAX_DEG) for v in lead]
        if len(self.lead) != JOINT_COUNT:
            raise ValueError('lead_deg must have %d values' % JOINT_COUNT)
        self.reset_lead(measured)
        self.setup_gripper()
        self.get_logger().info(
            'stiction lead %s deg' % ' '.join('%.1f' % v for v in self.lead))
        self.have_command = False
        self.refused = 0
        self.last_refusal_log = None
        self.get_logger().info(
            'seeded from the arm at %s'
            % ' '.join('%.2f' % d for d in measured))

        self.old_fresh = self.take_refresh_mode()

        self.pub = self.create_publisher(
            JointState, self.get_parameter('joint_states_topic').value,
            qos_profile_sensor_data)
        self.measured_pub = self.create_publisher(
            JointState, self.get_parameter('measured_topic').value,
            qos_profile_sensor_data)
        self.sub = self.create_subscription(
            JointState, self.get_parameter('joint_commands_topic').value,
            self.on_command, qos_profile_sensor_data)

        self.contact_pub = self.create_publisher(ArmContact, CONTACT_TOPIC,
                                                 LATCHED)
        self.rest = (RestCheck() if self.get_parameter('rest_check').value
                     else None)
        # What each watcher says now, (level, change, measured), and what
        # went out last; see set_contact.
        self.contact_from = {'bus': (OFF, None, None),
                             'rest': (OFF if self.rest is None else NONE,
                                      None, None)}
        self.contact_shown = None
        self.show_contact()
        self.watcher = None
        contact_port = int(self.get_parameter('contact_port').value)
        if self.relay_host and contact_port:
            self.watcher = BusWatcher(self.relay_host, contact_port,
                                      log=self.get_logger().info,
                                      warn=self.get_logger().warning)
            self.create_timer(1.0 / CONTACT_HZ, self.on_contact)
        else:
            self.get_logger().warning(
                'contact detection is OFF: %s' % (
                    'contact_port is 0' if self.relay_host
                    else 'over serial there is no servo-bus stream'))

        self.reads = 0
        self.writes = 0
        self.skipped_reads = 0
        self.sent_published = 0
        self.trace = None
        # The environment variable lets a diagnosis switch tracing on through
        # robot.launch.xml without threading a launch arg through two
        # includes for something that is off in every real use.
        path = (self.get_parameter('trace_file').value
                or os.environ.get('MYCOBOT_TRACE_FILE', ''))
        if path:
            self.trace = open(path, 'w', buffering=1)
            self.trace.write('t,event,ms,detail,j1_a,j1_b\n')
            self.get_logger().info('tracing to %s' % path)
        self.last_write_time = None
        self.last_read_time = None
        self.bad_reads = 0
        self.consecutive_bad = 0
        self.complained = False
        self.clamped = 0
        self.last_report = time.monotonic()

        # ONE timer group, default executor, single threaded on purpose.
        # pymycobot's socket is not thread safe and these callbacks share it;
        # a MultiThreadedExecutor would interleave a read into a write's reply.
        self.create_timer(1.0 / self.read_hz, self.on_read)
        self.create_timer(1.0 / self.write_hz, self.on_write)
        self.get_logger().info(
            'bridging %s -> arm -> %s at %.0f/%.0f Hz'
            % (self.get_parameter('joint_commands_topic').value,
               self.get_parameter('joint_states_topic').value,
               self.write_hz, self.read_hz))

    # ----------------------------------------------------------- the device

    def connect(self):
        """Open the relay, or serial if running on the arm's own Jetson."""
        host = self.get_parameter('host').value \
            or os.environ.get('MYCOBOT_HOST')
        port = self.get_parameter('port').value \
            or int(os.environ.get('MYCOBOT_PORT', 9000))
        # Where the servo-bus stream is too, when there is a relay.
        self.relay_host = host or None
        if host:
            socket_cls = import_pymycobot('MyCobot280Socket',
                                          self.get_logger().info)
            # Bounds the connect - see CONNECT_TIMEOUT_S. A socket takes the
            # default timeout when it is created, and pymycobot creates its
            # socket inside this constructor, so this reaches it without
            # reaching into the library. pymycobot sets its own timeout before
            # every read, so only the connect and the first send see this one.
            previous_timeout = socket.getdefaulttimeout()
            socket.setdefaulttimeout(CONNECT_TIMEOUT_S)
            try:
                arm = socket_cls(host, port)
            except ConnectionRefusedError:
                sys.exit(
                    'Nothing is listening on %s:%d, so nothing was '
                    'commanded.\nStart the relay:\n'
                    "    ssh er@%s '/usr/bin/python3 -' "
                    '< scripts/jetson_relay.py' % (host, port, host))
            except TimeoutError:
                sys.exit(
                    'The relay at %s:%d did not take the connection within '
                    '%.0f s, so nothing was commanded.\n'
                    'It serves one client and lets two more wait unanswered, '
                    'so this usually means earlier connections still hold it '
                    '- a bridge that never exited, or a jog script. Check '
                    'with:\n'
                    '    ssh er@%s "ss -tnp | grep :9000"\n'
                    'If nothing is there, check the network path to the arm.'
                    % (host, port, CONNECT_TIMEOUT_S, host))
            except OSError as exc:
                sys.exit('Cannot reach %s:%d - %s. Nothing was commanded.'
                         % (host, port, exc))
            finally:
                socket.setdefaulttimeout(previous_timeout)
            self.get_logger().info('connected to the relay at %s:%d'
                                   % (host, port))
        else:
            device = self.get_parameter('device').value
            if not os.path.exists(device):
                sys.exit('No %s here and no MYCOBOT_HOST set.' % device)
            serial_cls = import_pymycobot('MyCobot280',
                                          self.get_logger().info)
            arm = serial_cls(device, self.get_parameter('baud').value)
            self.get_logger().info('connected over serial on %s' % device)
        time.sleep(0.5)
        return arm

    def verify_readable(self):
        """
        Return the arm's pose once it answers; exit if it never does.

        Returns the pose rather than just True so the caller seeds from it,
        instead of risking one more read. Any single read can fail - through
        the vendor relay's own parser about half did, on 2026-10-01 - so it
        tries several. At that rate eight failures in a row is about 0.4%,
        while a genuinely occupied relay fails all of them.
        """
        for _ in range(BRIDGE_STARTUP_TRIES):
            exit_if_stopped()
            pose = self.read_pose()
            if pose is not None:
                return pose
            time.sleep(STARTUP_READ_GAP)
        sys.exit(
            'Connected to the arm but it did not answer %d reads, so nothing '
            'was commanded. Two causes are known:\n'
            '1. SOMETHING ELSE IS ALREADY CONNECTED. The relay is '
            'single-client and single-threaded, so a second connection is '
            'accepted and never serviced. Usual culprits: '
            'mycobot_state_bridge, scripts/mycobot_jog.py, or another copy of '
            'this node. Check with:\n'
            '    ssh er@$MYCOBOT_HOST "ss -tnp | grep :9000"\n'
            "2. The relay is losing the board's replies. Elephant's own "
            'read() does that at some poses, and scripts/jetson_relay.py '
            'replaces it unless started with --vendor-parser '
            '(docs/mycobot-teleop-investigation.md). If the relay is ours, '
            'the board did not answer %d reads - try power-cycling the arm.'
            % (BRIDGE_STARTUP_TRIES, BRIDGE_STARTUP_TRIES))

    def read_fresh_mode(self):
        """Return the arm's refresh mode, 0 or 1, or None if never read."""
        for _ in range(FRESH_TRIES):
            try:
                mode = self.arm.get_fresh_mode()
            except (OSError, ValueError, TypeError):
                continue
            if mode in (0, 1) and not isinstance(mode, bool):
                return mode
        return None

    def take_refresh_mode(self):
        """
        Switch the arm to refresh mode, prove it, and return the mode to restore.

        In queue mode (0) the board works through every command in turn. A 25 Hz
        stream then falls further behind for as long as it runs, and the arm
        keeps moving through queued steps after a key is released - lag and
        catch-up motion, with no error anywhere. set_fresh_mode's own answer
        proves nothing (the vendor relay's parser used to throw it away, see
        docs/mycobot-teleop-investigation.md), so the mode is read back. If it
        never takes, the old mode is put back and the bridge refuses to start.
        """
        old = self.read_fresh_mode()
        if old is None:
            old = FACTORY_FRESH_MODE
            self.get_logger().warning(
                'could not read refresh mode at startup; %d, the factory '
                'setting, will be put back on exit.' % old)
        self.get_logger().info(
            'get_fresh_mode() was %r; setting 1 (refresh mode). Mode 0 is a '
            'sequential queue and a command stream falls behind it forever.'
            % old)
        for _ in range(FRESH_TRIES):
            self.arm.set_fresh_mode(1)
            if self.read_fresh_mode() == 1:
                return old
        try:
            self.arm.set_fresh_mode(old)
        except Exception:                          # noqa: BLE001 - exiting
            pass
        sys.exit(
            'Refresh mode did not take: after %d tries the arm does not report '
            'mode 1, so nothing was commanded. In queue mode the arm works '
            'through every queued step, so it would fall further behind the '
            'keys and keep moving after they are released. Try again; if it '
            'repeats, power-cycle the arm.' % FRESH_TRIES)

    def read_limit(self, getter, joint, known):
        """
        One firmware limit, read with retries and checked against the table.

        Returns None if no read in LIMIT_READ_TRIES is both a number and
        within LIMIT_TRUST_DEG of what this arm is known to report - which
        rules out pymycobot's -1 failure code, None, and garbage alike.
        """
        for _ in range(LIMIT_READ_TRIES):
            exit_if_stopped()
            try:
                value = getter(joint)
            except (OSError, ValueError, TypeError):
                continue
            if isinstance(value, bool) \
                    or not isinstance(value, (int, float)):
                continue
            if abs(float(value) - known) <= LIMIT_TRUST_DEG:
                return float(value)
        return None

    def read_limits(self):
        """Read the firmware's own limits once, never trusting a bad read."""
        limits, fell_back = [], []
        for j in range(1, JOINT_COUNT + 1):
            known_lo, known_hi = KNOWN_LIMITS_DEG[j - 1]
            lo = self.read_limit(self.arm.get_joint_min_angle, j, known_lo)
            hi = self.read_limit(self.arm.get_joint_max_angle, j, known_hi)
            if lo is None:
                lo = known_lo
                fell_back.append('joint%d min' % j)
            if hi is None:
                hi = known_hi
                fell_back.append('joint%d max' % j)
            limits.append((lo + LIMIT_MARGIN, hi - LIMIT_MARGIN))
        if fell_back:
            self.get_logger().warning(
                'could not read a believable firmware limit for %s; using the '
                'table measured on 2026-09-30 instead. If this arm has been '
                'reconfigured, KNOWN_LIMITS_DEG needs updating.'
                % ', '.join(fell_back))
        self.get_logger().info(
            'command range, %0.f deg inside the firmware stops: %s'
            % (LIMIT_MARGIN,
               ' '.join('%.0f..%.0f' % lh for lh in limits)))
        return limits

    # ---------------------------------------------------------- the gripper

    def setup_gripper(self):
        """
        Decide whether a gripper is driven, and where it starts.

        Its starting state is READ from the arm when the arm answers, and
        what is sent is seeded from the same number. That matters for the
        same reason the arm is seeded from its measured pose: the gripper
        controller holds whatever state it sees at activation and commands
        it, and a bridge that had assumed "open" would then drive a closed
        gripper open with nobody asking.
        """
        ee = str(self.get_parameter('end_effector').value or 'none')
        self.gripper = GRIPPERS.get(ee)
        self.gripper_sent = None
        self.gripper_target = None
        self.gripper_prev_target = None
        self.gripper_last_send = None
        self.gripper_sends = 0
        self.gripper_last_read = None
        self.gripper_reads = 0
        # When the acceleration is next due (write_gripper_acc), or None.
        self.gripper_acc_due = None
        # Until when the board is left alone after a gripper command.
        self.gripper_quiet_until = None
        self.gripper_quiet_skips = 0
        self.gripper_acc_writes = 0
        # Commands answered only on pymycobot's second or third try.
        self.gripper_retried = 0
        # False: no more acceleration writes this run (one went unanswered).
        self.gripper_acc_on = True
        # False: reported, never commanded. See GRIPPER_STALL_S.
        self.gripper_live = False
        # False: no more reads this run (one went unanswered).
        self.gripper_reading_on = False
        if self.gripper is None:
            if ee != 'none':
                self.get_logger().warning(
                    'end_effector %s is not a gripper this bridge can drive '
                    '(it knows %s); its joint is not reported or commanded'
                    % (ee, ', '.join(sorted(GRIPPERS))))
            return
        self.gripper_speed = max(
            1, min(100, int(self.get_parameter('gripper_speed').value)))
        self.gripper_open_value = int(
            self.get_parameter('gripper_open_value').value)
        raw = self.read_gripper_raw(self.gripper['type'])
        # The adaptive gripper's form of the same read (no type), logged only:
        # a clue to which protocol an end firmware expects. A read moves
        # nothing.
        untyped = self.read_gripper_raw(None)
        value = gripper_reading(raw)
        if value is None:
            value = self.gripper_value(self.gripper['open'] - 0.005)
            self.get_logger().error(
                'the %s did not answer a read (gripper_type %d), so it will '
                'NOT be commanded: each unanswered gripper call stalls the '
                "arm's link for ~0.9 s. Reported at %d. Is it plugged in? "
                '(untyped read: %r)'
                % (ee, self.gripper['type'], value, untyped))
        else:
            self.gripper_live = True
            self.gripper_reading_on = True
            self.get_logger().info(
                'the %s reads %d (answered %r; gripper_type %d, %d is open; '
                'untyped read: %r)' % (ee, value, raw, self.gripper['type'],
                                       self.gripper_open_value, untyped))
        self.gripper_sent = value
        self.gripper_target = value
        # What /joint_states says: the last send while the jaws move, the
        # last read once they have settled (read_gripper).
        self.gripper_shown = value

    def read_gripper_raw(self, gripper_type):
        """
        Return what get_gripper_value answered, or None for no answer.

        pymycobot says -1 when nothing came back, after blocking ~0.9 s.
        Anything else is an answer, in range or not.
        """
        try:
            if gripper_type is None:
                value = self.arm.get_gripper_value()
            else:
                value = self.arm.get_gripper_value(gripper_type)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            self.get_logger().warning('gripper read failed: %s' % exc)
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value == -1:
            return None
        return value

    def gripper_value(self, radians):
        """gripper_joint radians to pymycobot's 0-100, clamped."""
        g = self.gripper
        frac = (radians - g['closed']) / (g['open'] - g['closed'])
        frac = min(1.0, max(0.0, frac))
        if self.gripper_open_value == 0:
            frac = 1.0 - frac
        return int(round(100.0 * frac))

    def gripper_radians(self, value):
        """Convert pymycobot's 0-100 back to gripper_joint radians."""
        g = self.gripper
        frac = value / 100.0
        if self.gripper_open_value == 0:
            frac = 1.0 - frac
        return g['closed'] + frac * (g['open'] - g['closed'])

    def write_gripper(self, now):
        """
        Send the newest gripper target, if it moved and the rate allows.

        One send per call at most, and none at all until a command has
        differed from what was last sent by GRIPPER_DEADBAND. While the
        target is still changing (streaming), at most one send per
        gripper_send_gap; once it holds still for a tick - the control was
        released, or a toggle's stroke ended - it goes out at once.
        """
        if getattr(self, 'gripper', None) is None \
                or self.gripper_target is None or not self.gripper_live:
            return
        streaming = self.gripper_target != self.gripper_prev_target
        self.gripper_prev_target = self.gripper_target
        if abs(self.gripper_target - self.gripper_sent) < GRIPPER_DEADBAND \
                and not (self.gripper_target in (0, 100)
                         and self.gripper_target != self.gripper_sent):
            return
        gap = float(self.get_parameter('gripper_send_gap').value)
        if (streaming and self.gripper_last_send is not None
                and now - self.gripper_last_send < gap):
            return
        value = self.gripper_target
        self.wait_after_arm()
        sent_at = time.monotonic()
        try:
            reply = self.arm.set_gripper_value(value, self.gripper_speed,
                                               self.gripper['type'])
        except (OSError, ValueError, TypeError) as exc:
            self.get_logger().warning('gripper send failed: %s' % exc)
            return
        took = time.monotonic() - sent_at
        if self.gripper_sends == 0:
            self.get_logger().info(
                'first gripper command, %d: answered %r in %.0f ms'
                % (value, reply, took * 1000.0))
        if reply == -1:
            # pymycobot's "nothing came back" after all three tries.
            self.gripper_live = False
            self.get_logger().error(
                'a gripper command went unanswered (%.2f s, three tries), so '
                'the gripper is no longer commanded this run, to keep the arm '
                'responsive' % took)
        elif took > GRIPPER_STALL_S:
            self.gripper_retried += 1
            self.get_logger().warning(
                'a gripper command was answered %r only after %.2f s (sent '
                'again by pymycobot): it got through, and the gripper is '
                'still commanded' % (reply, took))
        self.gripper_sent = value
        self.gripper_shown = value
        self.gripper_last_send = now
        self.gripper_sends += 1
        self.gripper_quiet_until = time.monotonic() + GRIPPER_QUIET_S
        self.gripper_acc_due = self.gripper_quiet_until
        self.tr('gripper', now, 'sent', float(value), float(value))

    def wait_after_arm(self):
        """
        Leave the board GRIPPER_QUIET_S after the arm's command's reply.

        The arm's command goes first in a tick (on_write), so the gripper's
        would otherwise follow it by ~3 ms, and on 2026-10-16 one that did
        went unanswered. At most GRIPPER_QUIET_S, and only on a tick that
        commands both: the tick is 1 / write_hz, 40 ms at 25 Hz.
        """
        last = getattr(self, 'last_write_time', None)
        if last is None:
            return
        wait = last + GRIPPER_QUIET_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)

    def gripper_quiet(self, now):
        """Report whether a gripper command's reply came under GRIPPER_QUIET_S ago."""
        until = getattr(self, 'gripper_quiet_until', None)
        return until is not None and now < until

    def write_gripper_acc(self, now):
        """
        Put the gripper servo's acceleration back up after a command.

        Due GRIPPER_QUIET_S after each send's reply; one write, then not
        again until the next send. Called from both timers, so it goes out
        on whichever tick comes first. An unanswered write would hold this
        single-threaded node for ~0.9 s, so after one the writes stop for
        the run and the gripper carries on at the firmware's 20.
        """
        if getattr(self, 'gripper', None) is None or not self.gripper_live \
                or not self.gripper_acc_on or self.gripper_acc_due is None \
                or now < self.gripper_acc_due:
            return
        self.gripper_acc_due = None
        acc = int(self.get_parameter('gripper_acceleration').value)
        if acc < 0:
            acc = int(self.gripper.get('acceleration', 0))
        if acc <= 0:
            return
        acc = min(254, acc)
        try:
            reply = self.arm.set_servo_data(self.gripper['servo'],
                                            GRIPPER_ACC_REGISTER, acc)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            reply, took = exc, float('inf')
        else:
            took = time.monotonic() - now
        if took > GRIPPER_STALL_S or reply in (-1, None):
            self.gripper_acc_on = False
            self.get_logger().error(
                'the gripper acceleration write answered %r in %.2f s, so it '
                'is not written again this run: the gripper moves at the '
                "firmware's 20" % (reply, took))
            return
        self.gripper_acc_writes += 1
        self.tr('gripper', now, 'acc', float(acc), float(acc))

    def read_gripper(self, now):
        """
        Show where the jaws ARE, once they have settled.

        Only GRIPPER_SETTLE_S after the last send, for the reason the arm
        publishes what it sent while driven: gripper_controller plans each
        step from the reported position, so a measurement trailing a moving
        gripper would drag its commands back toward the jaws. Settled, the
        read is the truth RViz should show: jaws stopped short on an object,
        or short of the command. At most every GRIPPER_READ_S, never while the
        arm settles (on_read's caller checks), and never again this run once
        a read goes unanswered: that costs the arm's link ~0.9 s each time.
        """
        if getattr(self, 'gripper', None) is None \
                or not self.gripper_reading_on:
            return
        if (self.gripper_last_send is not None
                and now - self.gripper_last_send < GRIPPER_SETTLE_S):
            return
        if (self.gripper_last_read is not None
                and now - self.gripper_last_read < GRIPPER_READ_S):
            return
        self.gripper_last_read = now
        raw = self.read_gripper_raw(self.gripper['type'])
        took = time.monotonic() - now
        value = gripper_reading(raw)
        if value is None or took > GRIPPER_STALL_S:
            self.gripper_reading_on = False
            self.get_logger().error(
                'a gripper read answered %r in %.2f s, so the gripper is not '
                'read again this run: it shows as last sent'
                % (raw, took))
            return
        self.gripper_shown = value
        self.gripper_reads += 1
        self.tr('gripper', now, 'read', float(value), float(raw))

    def read_pose(self):
        """Six floats in degrees, or None. Never a short list."""
        try:
            angles = self.arm.get_angles()
        except (OSError, ValueError, TypeError) as exc:
            self.get_logger().warning('read failed: %s' % exc)
            return None
        # isinstance before len: pymycobot signals failure with a bare int,
        # and -1 is truthy, so a falsy check lets it reach len() and raise.
        if not isinstance(angles, (list, tuple)):
            return None
        if len(angles) != JOINT_COUNT:
            return None
        try:
            return [float(a) for a in angles]
        except (TypeError, ValueError):
            return None

    # ------------------------------------------------------------ the loops

    def diverges(self, wanted):
        """
        Report whether this command asks for somewhere the arm is not.

        See MAX_COMMAND_DIVERGENCE_DEG. Refusing is safe - the arm simply
        holds - and it is the only thing that catches a controller acting on
        the URDF's initial_value instead of on measurement, which is a
        failure with no other symptom than the arm travelling.
        """
        if self.have_command:
            # Disarmed: see MAX_COMMAND_DIVERGENCE_DEG for why a runtime
            # refusal is a latch and a startup refusal is not.
            return False
        limit = float(self.get_parameter('max_command_divergence_deg').value)
        worst_name, worst_gap = None, 0.0
        for i, name in enumerate(self.joint_names):
            if name not in wanted:
                continue
            degrees = math.degrees(wanted[name])
            degrees = (degrees - self.offsets[i]) / (self.signs[i] or 1.0)
            gap = abs(degrees - self.measured_deg[i])
            if gap > worst_gap:
                worst_name, worst_gap = name, gap
        if worst_gap <= limit:
            return False
        self.refused += 1
        now = time.monotonic()
        if self.last_refusal_log is None \
                or now - self.last_refusal_log >= REFUSAL_REPEAT_S:
            self.last_refusal_log = now
            self.get_logger().error(
                'REFUSING a command that asks %s to move %.1f deg from where '
                'the arm actually is, which is more than the %.1f deg '
                'allowed. Nothing will be commanded while this continues.\n'
                'The usual cause is a controller that activated BEFORE this '
                "bridge published any state, so it latched the URDF's "
                'initial_value as though it were measured. Start the '
                'controller spawners after the bridge is publishing - '
                'joint_control.launch.xml delays them for exactly this.'
                % (worst_name, worst_gap, limit))
        return True

    def on_command(self, msg):
        """Latch the newest target. Never commands the arm directly."""
        if getattr(self, 'gripper', None) is not None:
            grip = match_by_name(msg, [GRIPPER_JOINT]).get(GRIPPER_JOINT)
            if grip is not None:
                self.gripper_target = self.gripper_value(grip)
        wanted = match_by_name(msg, self.joint_names)
        if not wanted:
            return
        if self.diverges(wanted):
            return
        for i, name in enumerate(self.joint_names):
            if name not in wanted:
                continue
            # Undo the firmware mapping the state path applies, so a sign or
            # offset correction is expressed once and holds in both
            # directions. Identity until the conventions check says otherwise.
            degrees = math.degrees(wanted[name])
            degrees = (degrees - self.offsets[i]) / (self.signs[i] or 1.0)
            lo, hi = self.limits[i]
            if degrees < lo or degrees > hi:
                self.clamped += 1
                degrees = max(lo, min(hi, degrees))
            self.target_deg[i] = degrees
        self.have_command = True
        self.tr('cmd', time.monotonic(), '', self.target_deg[0])

    def on_write(self):
        """
        Step the arm toward its target, then the gripper toward its own.

        In that order: the board drops a request that follows a gripper
        command too closely (GRIPPER_QUIET_S), so the gripper goes last -
        and waits that long after the arm's command, which it drops too
        (wait_after_arm).
        """
        started = time.monotonic()
        self.write_gripper_acc(started)
        if not self.gripper_quiet(started):
            self.write_arm(started)
        self.write_gripper(time.monotonic())

    def write_arm(self, started):
        """Step the arm toward the latched target, never jump to it."""
        if not self.have_command:
            return
        stepped = [slew(cur, tgt, self.max_step)
                   for cur, tgt in zip(self.sent_deg, self.target_deg)]
        aimed = self.aim(stepped)
        if all(abs(a - b) < SEND_EPSILON_DEG
               for a, b in zip(aimed, self.aimed_deg)) \
                and not self.get_parameter('resend_held_target').value:
            self.tr('write', started, 'held', self.aimed_deg[0],
                    self.target_deg[0])
            return
        try:
            self.arm.send_angles(list(aimed), self.speed)
        except (OSError, ValueError, TypeError) as exc:
            self.get_logger().warning('send failed: %s' % exc)
            return
        self.sent_deg = stepped
        self.aimed_deg = aimed
        self.writes += 1
        self.last_write_time = time.monotonic()
        if getattr(self, 'rest', None) is not None:
            change = self.rest.moved(self.last_write_time * 1000.0)
            if change is not None:
                self.set_contact('rest', NONE, change)
        self.tr('write', started, 'sent', aimed[0], self.target_deg[0])
        # The path, not the led goal: RViz and the controller see where the
        # arm should be, which with the lead is also where it is.
        self.publish_sent(stepped)

    def reset_lead(self, degrees):
        """Start every joint at rest, unled, at `degrees`."""
        self.aimed_deg = list(degrees)
        self.path_hist = [list(degrees)]
        self.lead_dir = [0] * JOINT_COUNT
        self.lead_now = [0.0] * JOINT_COUNT

    def aim(self, path):
        """
        Return the goals to send for this write: the path, plus each lead.

        See LEAD_DEG for what the lead is and how it is switched. A joint's
        lead points the way its path moved over the last LEAD_WINDOW_WRITES
        writes, and slides there at most LEAD_RAMP_DEG a write. When the
        joint has stopped it slides to zero, and the exact target goes out.
        Never past the command limits.
        """
        self.path_hist.append(list(path))
        if len(self.path_hist) > LEAD_WINDOW_WRITES + 1:
            self.path_hist.pop(0)
        oldest = self.path_hist[0]
        aimed = []
        for i, p in enumerate(path):
            moved = p - oldest[i]
            if abs(moved) >= LEAD_ENGAGE_DEG:
                self.lead_dir[i] = 1 if moved > 0 else -1
            elif abs(moved) <= LEAD_RELEASE_DEG:
                self.lead_dir[i] = 0
            want = self.lead[i] * self.lead_dir[i]
            step = max(-LEAD_RAMP_DEG,
                       min(LEAD_RAMP_DEG, want - self.lead_now[i]))
            self.lead_now[i] += step
            lo, hi = self.limits[i]
            aimed.append(max(lo, min(hi, p + self.lead_now[i])))
        return aimed

    def tr(self, event, start, detail='', a=float('nan'), b=float('nan')):
        """Append one trace row, if tracing. Never raises."""
        if self.trace is None:
            return
        try:
            now = time.monotonic()
            self.trace.write('%.4f,%s,%.2f,%s,%.3f,%.3f\n'
                             % (start, event, (now - start) * 1000.0,
                                detail, a, b))
        except Exception:                          # noqa: BLE001 - diagnostic
            pass

    def settling(self, now):
        """Report whether a write went out within the settle window."""
        settle = float(self.get_parameter('settle').value)
        return (self.last_write_time is not None
                and now - self.last_write_time < settle)

    def joint_state(self, degrees):
        """Build a JointState in this node's joint order, mapped to radians."""
        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.name = list(self.joint_names)
        msg.position = to_radians(degrees, self.signs, self.offsets)
        # The gripper as last SENT while its jaws move and as last READ once
        # they have settled (read_gripper) - and in every message, so the
        # names never change length under the plugin (D-020's out_of_range).
        if getattr(self, 'gripper', None) is not None:
            grip = self.gripper_radians(self.gripper_shown)
            followers = self.gripper['followers']
            msg.name += [GRIPPER_JOINT] + [name for name, _ in followers]
            msg.position = (list(msg.position) + [grip]
                            + [m * grip for _, m in followers])
        return msg

    def publish_sent(self, degrees):
        """
        Publish the pose just SENT as state, while commanding.

        Not a measurement, and it is said so here because it matters: while
        the arm is being driven this node does not read (see SETTLE_S), so
        the only pose it has is the one it commanded. Publishing it keeps
        RViz and the controller moving at the write rate instead of freezing
        until the arm stops. The arm itself trails it by its dead time and
        undershoots by about a degree; the first read after settling
        replaces it with the truth, which also lands on measured_topic.
        """
        self.pub.publish(self.joint_state(degrees))
        self.sent_published += 1

    def on_read(self):
        """Publish the arm's measured pose - but only once it has settled."""
        started = time.monotonic()
        self.write_gripper_acc(started)
        if self.gripper_quiet(started):
            # See GRIPPER_QUIET_S: a read now risks ~0.5 s with no answer.
            self.gripper_quiet_skips += 1
            return
        if self.settling(started):
            # See SETTLE_S: a read now risks freezing the link for ~550 ms.
            self.skipped_reads += 1
            self.tr('read', started, 'skip')
            return
        self.last_read_time = started
        self.read_gripper(started)
        degrees = self.read_pose()
        self.tr('read', started, 'ok' if degrees else 'bad',
                degrees[0] if degrees else float('nan'))
        if degrees is None:
            self.bad_reads += 1
            self.consecutive_bad += 1
            if self.consecutive_bad >= BAD_READ_COMPLAINT \
                    and not self.complained:
                self.complained = True
                self.get_logger().error(
                    '%d reads in a row returned nothing usable. Publishing '
                    'nothing rather than a short message, which would throw '
                    "std::out_of_range inside controller_manager's read."
                    % self.consecutive_bad)
            return
        self.consecutive_bad = 0
        self.complained = False
        self.measured_deg = list(degrees)
        msg = self.joint_state(degrees)
        self.pub.publish(msg)
        self.check_rest(degrees)
        self.measured_pub.publish(msg)
        self.reads += 1
        self.report()

    def report(self):
        """Say what the two paths achieved, every five seconds."""
        now = time.monotonic()
        if now - self.last_report < 5.0:
            return
        window = now - self.last_report
        self.get_logger().info(
            'read %.1f Hz (asked %.0f), write %.1f Hz (asked %.0f), '
            '%d bad reads, %d clamped, %d REFUSED, %d reads skipped '
            'while driving, %d sent poses published as state'
            % (self.reads / window, self.read_hz,
               self.writes / window, self.write_hz,
               self.bad_reads, self.clamped, self.refused,
               self.skipped_reads, self.sent_published)
            + ('' if getattr(self, 'gripper', None) is None
               else ', %d gripper sends, %d gripper reads, %d acceleration '
               'writes, %d reads skipped after a gripper command, %d gripper '
               'commands answered on a retry, gripper %s, sent %d, shown %d'
               % (self.gripper_sends, self.gripper_reads,
                  self.gripper_acc_writes, self.gripper_quiet_skips,
                  self.gripper_retried,
                  'commanded' if self.gripper_live else 'NOT COMMANDED',
                  self.gripper_sent, self.gripper_shown)))
        if getattr(self, 'rest', None) is not None:
            gap, joint = self.rest.take_largest()
            if joint is not None:
                self.get_logger().info(
                    'rest check: furthest from where it usually rests, %s by '
                    '%.2f deg' % (self.joint_names[joint - 1], gap))
        self.reads = self.writes = 0
        self.last_report = now

    def check_rest(self, degrees):
        """Feed one read at rest to the rest check (D-066), and say what it saw."""
        if getattr(self, 'rest', None) is None or not self.have_command:
            return
        change = self.rest.feed(time.monotonic() * 1000.0, degrees,
                                self.sent_deg)
        if change is None:
            return
        self.set_contact('rest', change.level, change,
                         {i + 1: d for i, d in enumerate(degrees)})
        if change.level == NONE:
            self.get_logger().info('the arm rests where it usually does again '
                                   '(the rest check)')
            return
        what = '%s %.1f deg from where it usually rests' % (
            self.joint_names[change.servo - 1], change.gap_deg)
        if change.level == CONTACT:
            self.get_logger().error(
                'CONTACT - the arm has stopped short and is pushing on '
                'something (%s, the rest check). It keeps going.' % what)
        else:
            self.get_logger().error(
                'HARD CONTACT - the arm has stopped short and is pushing hard '
                '(%s, the rest check). Teleop holds it where it is and stops '
                'until STOP is pressed.' % what)

    def set_contact(self, source, level, change=None, measured=None):
        """Note what one watcher says, and publish if what goes out changes."""
        self.contact_from[source] = (level, change, measured)
        self.show_contact()

    def show_contact(self):
        """Publish the higher of the two watchers' levels, once per change."""
        level, change, measured = max(
            self.contact_from.values(), key=lambda s: CONTACT_RANK[s[0]])
        if (level, change) == self.contact_shown:
            return
        self.contact_shown = (level, change)
        self.publish_contact(level, change, measured)

    def publish_contact(self, level, change=None, measured=None):
        """Publish one ArmContact on CONTACT_TOPIC, latched."""
        msg = ArmContact(level=level)
        if change is not None and level != NONE:
            msg.joint = self.joint_names[change.servo - 1]
            msg.why = change.why
            msg.current = float(change.current)
            if change.gap_deg is not None:
                msg.gap = math.radians(change.gap_deg)
        if level == HARD and measured is not None:
            degrees = [measured.get(i + 1, self.sent_deg[i])
                       for i in range(JOINT_COUNT)]
            msg.hold_name = list(self.joint_names)
            msg.hold_position = list(
                to_radians(degrees, self.signs, self.offsets))
        self.contact_pub.publish(msg)

    def on_contact(self):
        """Publish what the servo-bus watcher saw, and say it in the log."""
        for event in self.watcher.take():
            if event.kind == CONNECTED:
                self.set_contact('bus', NONE)
            elif event.kind == LOST:
                self.set_contact('bus', OFF)
            elif event.kind == CHANGE:
                c = event.change
                self.set_contact('bus', c.level, c, event.measured)
                what = '%s: current %d, %s' % (
                    self.joint_names[c.servo - 1], c.current,
                    'gap -' if c.gap_deg is None
                    else 'gap %.2f deg' % c.gap_deg)
                if c.level == CONTACT:
                    self.get_logger().error(
                        'CONTACT - the arm is pushing on something (%s, '
                        'over the %s limit). It keeps going.' % (what, c.why))
                elif c.level == HARD:
                    self.get_logger().error(
                        'HARD CONTACT - the arm is pushing hard (%s, over '
                        'the %s limit). Teleop holds it where it is and '
                        'stops until STOP is pressed.' % (what, c.why))
                else:
                    self.get_logger().info('contact over (%s)' % what)

    def shutdown(self):
        """Put refresh mode back. The arm holds wherever it was commanded."""
        if getattr(self, 'watcher', None) is not None:
            self.watcher.close()
        if self.trace is not None:
            try:
                self.trace.close()
            except Exception:                      # noqa: BLE001
                pass
        try:
            self.arm.set_fresh_mode(self.old_fresh)
            self.get_logger().info('fresh mode put back to %r'
                                   % self.old_fresh)
        except Exception as exc:                   # noqa: BLE001
            self.get_logger().warning(
                'could not restore fresh mode (%s); it is still 1' % exc)


def _request_stop(signum, frame):
    """
    Ask the bridge to stop. Deliberately never raises.

    pymycobot's socket read wraps recv() in a bare except:, so an exception
    raised from a signal handler while a read is waiting is caught there as a
    failed read, and the node carries on. With about half the reads going
    unanswered - the vendor relay's parser was losing them - a read was
    waiting most of the time. The handler this replaced
    raised KeyboardInterrupt, and on 2026-10-01 a bridge ignored SIGTERM,
    outlived the ros2 run that started it, and held the single-client relay
    through nine relaunches. A flag cannot be caught; the main loop and the
    startup loops read it.
    """
    STOP.set()


def exit_if_stopped():
    """Leave during startup if a stop came in. Nothing is commanded yet."""
    if STOP.is_set():
        sys.exit('Stopped during startup, before anything was commanded.')


def main(argv=None):
    """Spin the bridge until asked to stop, then restore the arm's settings."""
    # rclpy's own signal handlers are off and both signals go to
    # _request_stop. Under rclpy's defaults SIGTERM ended the process without
    # running the finally below, leaving the arm in refresh mode. SIGINT did
    # get out on 2026-10-01, but only because rclpy had also shut the context
    # down so the next publish failed: a traceback and exit code 1, which a
    # launch log shows as a crash.
    rclpy.init(args=argv, signal_handler_options=SignalHandlerOptions.NO)
    signal.signal(signal.SIGINT, _request_stop)
    signal.signal(signal.SIGTERM, _request_stop)
    executor = SingleThreadedExecutor()
    node = None
    try:
        node = MycobotBridge()
        executor.add_node(node)
        # spin_once in a loop rather than spin(), so STOP is looked at between
        # callbacks. The longest wait is one callback, and an unanswered read
        # can hold one for a second or more.
        while rclpy.ok() and not STOP.is_set():
            executor.spin_once(timeout_sec=STOP_POLL_S)
    finally:
        if node is not None:
            node.shutdown()
            executor.remove_node(node)
            node.destroy_node()
        executor.shutdown()
        if rclpy.ok():
            rclpy.shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
