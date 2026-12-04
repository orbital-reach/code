#!/usr/bin/env python3
"""
Turn /joy into end-effector motion via per-tick position IK.

Integrates joystick axes into a target EE pose and solves IK for it each
tick:

  keyboard_teleop --/joy--> cartesian_teleop --JointTrajectory--> arm_trajectory_controller

Why position IK rather than MoveIt Servo: mostly that CLAUDE.md prefers
Python, and this loop measures exactly - a 3 s +X jog tracks the commanded
straight line to within 0.001 mm, and a pure rotation command holds EE
position to within 0.0002 mm. Servo is a viable fallback rather than an
impossible one: this arm's Jacobian condition number bottoms out around
9.9, and the default "ready" pose sits at ~10.8, so Servo would need only
modestly raised singularity thresholds.

(An earlier version of this docstring claimed Servo was unusable because
the arm's best achievable condition number was ~26.7 against a hard-stop
of 30. That measurement was taken against a mis-built KDL chain - see
build_chain() - and described a robot this URDF does not describe.)

Why the arm stops dead mid-workspace: a translate command holds the EE
orientation fixed, and every 6R arm this package serves has three PARALLEL
pitch joints whose angles sum to the EE's rotation about that shared axis.
Holding orientation therefore pins the third of them to
(EE rotation - the other two), and reaching anywhere changes the other two,
so that joint is dragged toward its stop and motion walls up.

WHICH joint depends on the robot, so do not go looking for joint5 on
hardware that does not have the wall there:

    test_arm      joint2 + joint3 + joint5   (wall: joint5, +/-1.57)
    mycobot_280   joint2 + joint3 + joint4   (wall: joint4, +/-2.88)

_tick() falls back to progressively looser orientation weights before it
gives up, trading wrist angle for continued motion along the commanded line.
Measured by scripts/measure_jog_limits.py, summed over the six linear
directions from each arm's home pose:

    test_arm      1.883 m exact -> 2.597 m with the ladder
    mycobot_280   1.262 m exact -> 1.829 m with the ladder

with straight-line tracking unchanged - off-axis drift stays under 0.01 mm
on the myCobot. See ORIENTATION_RELAXATION.

Seeding: by default /joint_states seeds the target pose once at startup
and the loop then chains its own commands, which suits mock hardware and
a trajectory controller that interpolates cleanly. Set closed_loop:=true
to re-seed the IK from measured joint state every tick instead; that is
what you want once real servos lag behind their commands, and it avoids
the failure mode of treating your own last command as ground truth.

FOUR MODES, ONE NODE
--------------------

    CARTESIAN    EE jogging through the IK ladder above. The node's own
                 default, but the station's launches start in HEAD and
                 switch this mode off with `fly_the_hand` (D-041): retired
                 for now, kept so it can come back.
    JOINT_EDIT   one joint at a time, no IK. The way out of a tangle.
    HOME         take the arm back to the pose it started in: up first, across
                 no lower than both ends, and straight down into HOME, round
                 whatever stands in the enclosure (home_route, D-076).
                 /arm_teleop/set_home makes where the arm is now the home
                 pose (D-044): _set_home_here.
    PARK         the tool to rest first (jaws closed, magnet off, the
                 lidar's cloud paused: TOOL_REST_TOPIC), then HOME, then one
                 slow straight line into park_positions, a resting pose
                 that survives a power cut. Only that line runs without the
                 body guard. Unset park_positions: PARK does nothing. See
                 _tick_park. /arm_teleop/set_park makes where the arm is now
                 the park pose (D-035): _set_park_here.
    SCAN         the lidar's automatic scan (D-054): stand the arm up, then
                 turn joint 5 in steps, holding still at each so the lidar
                 gets its scans. Only with the lidar on the flange. See
                 _tick_scan.
    HEAD         the same EE jogging, but along the axes of a frame carried
                 by where the tool is LOOKING rather than the fixed base
                 axes, plus direct controls for aiming that look. See
                 control_frame.py, and _tick_head below.

CARTESIAN and HEAD differ only in which basis a key means. CARTESIAN's is
base_link and never moves; HEAD's swivels with the tool, so "forward" means
forward from where the gripper is pointing. Both run the identical IK
ladder underneath, because the wall the ladder exists for is a property of
the arm, not of the basis anyone commands it in.

Every mode keeps every link inside the enclosure (body_bounds, LinkHull),
not just the end effector - see _body_ok.

JOINT_EDIT exists because of the wall described above. The arm can be
driven into poses it cannot be driven out of, and _tick_cartesian()'s own
failure message says so - "this arm has a single IK branch, so it cannot
unwind itself". Joint space has no such problem: there is no IK, so there
is nothing to fail, and every joint can always move. Turning one joint
leaves every other joint's angle relative to its own parent link exactly
unchanged - that is not a feature this code implements, it is what joint
space IS, and it is the whole reason this mode untangles things.

Why all three live in one node rather than three: this node is the only
writer of q_cmd and the only publisher on the trajectory topic. That makes
a mode switch a local state change. Split across nodes, whichever node is
idle holds a q_cmd that went stale the moment another node wrote, and
every handover has to re-seed from /joint_states before it may command
anything - the same bug, spread over a topic boundary where it is harder
to see. Input modularity is not what pays for that: the input devices
(keyboard_teleop, joint_edit_markers) stay dumb and swappable either way.

The load-bearing detail is _reseed_target(). A Cartesian target is a POSE,
and it goes stale the instant a joint moves underneath it. Returning to
CARTESIAN without re-seeding snaps the arm back to whatever it was aiming
at before the edit, undoing the untangle.
"""
from collections import deque
import dataclasses
import math
import os
from pathlib import Path
import random
import time
from xml.etree import ElementTree

from arm_interfaces.msg import ArmContact, AssistPlan, AssistState, SceneObjects
from arm_teleop import assist
from arm_teleop import control_frame as cf
from arm_teleop import home_route
from control_msgs.msg import JointJog
from geometry_msgs.msg import TransformStamped
import numpy as np
import PyKDL as kdl
import rclpy
from rclpy.exceptions import ParameterUninitializedException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, qos_profile_sensor_data, QoSProfile
from sensor_msgs.msg import JointState, Joy
from std_msgs.msg import Bool, Empty, Float32, String
from tf2_ros import TransformBroadcaster
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint
from urdf_parser_py.urdf import URDF
from visualization_msgs.msg import MarkerArray
import yaml

# /joy axis indices - see the contract table in arm_teleop_README.md.
# Every input device in this package agrees on this layout.
AXIS_LINEAR = (0, 1, 2)   # x, y, z
AXIS_ANGULAR = (3, 4, 5)  # roll, pitch, yaw

# In JOINT_EDIT the same stick that means "forward" in Cartesian mode drives
# the selected joint instead. Reusing axis 0 rather than claiming another
# one is the rule wherever a mode can manage it: a mode changes what the
# sticks MEAN, not how many there are.
AXIS_JOINT_JOG = 0

# HEAD mode is where that rule runs out, and it is worth being honest about
# why rather than quietly overloading something. HEAD needs three
# translations, three orientation controls AND three aim controls live at
# the same time - nine, because aiming the head is a separate act from
# moving it, and an operator lining a grasp up wants both hands on the
# controls at once. Nothing legitimate is left to overload, so these three
# are APPENDED, exactly as buttons 7-10 were: every read is bounds-checked
# (see _on_joy's padding and _pressed), so a six-axis device keeps working
# untouched and simply never asks the head to turn.
#
# A real two-stick pad has eight (two sticks, two triggers, a hat), so one
# of these pairs will land on a shift layer when a physical controller
# arrives. Better to record that now than to discover it at integration.
AXIS_HEAD_TURN = 6    # the base swivel - a pure azimuth turn of the heading
AXIS_HEAD_NOD = 7     # the wrist pitch - the only reliably horizontal axis
AXIS_HEAD_SWING = 8   # the wrist yaw - turns the head 1:1, plane varies
NUM_AXES = 9

# What axes 3-5 mean in HEAD mode. Translation keeps axes 0-2 (reinterpreted
# into the control frame), but the orientation trio is re-cut: the request
# is explicit that the end effector should not ROLL, it should ROTATE, and
# on this arm those are different things. Rolling about the control frame's
# forward axis is what the last joint already does mechanically - it spins
# about the heading, moving the EE 0.0 mm - so axis 3 drives that joint
# directly instead of asking IK for a roll it would have to solve for.
AXIS_HEAD_SPIN = 3    # gripper spin, straight onto the last joint
AXIS_HEAD_TILT = 4    # about the control frame's LEFT axis
AXIS_HEAD_YAW = 5     # about the control frame's UP axis

MODE_CARTESIAN = 'CARTESIAN'
MODE_JOINT_EDIT = 'JOINT_EDIT'
MODE_HOME = 'HOME'
MODE_HEAD = 'HEAD'
MODE_PARK = 'PARK'
# Along a planned leg to the station's waypoints, the stick saying how far
# (D-053, docs/assisted-mode.md). Reached by button 3, from a driving mode,
# or by set_mode, the station's mode list (2026-10-30), with or without
# waypoints yet.
MODE_ASSIST = 'ASSIST'
# The lidar's automatic scan (D-054): the arm stands up, then turns the wrist
# in steps and holds still at each, so the lidar's flat slice, standing on
# edge, sweeps the room. Reached by its own button, only with the lidar on
# the flange; a second press stops it, as HOME's does.
MODE_SCAN = 'SCAN'

# The level of /arm/contact (arm_interfaces/ArmContact, D-036) on which this
# node stops the arm: the hardware says it is pushing hard on something.
CONTACT_HARD = 'HARD'
# The furthest, rad, a HARD contact's hold pose may be from the command on any
# joint and still be commanded. The hold is where the arm measured, which in
# the 2026-10-13 recordings never trailed its goal by more than 4 deg; one
# further away is a wrong reading, and commanding it would swing the arm. The
# rehearsal against a recording did exactly that, 86 deg on joint 1, before
# this existed. Past it the halt still happens; only the hold is not sent.
CONTACT_HOLD_MAX_JUMP = math.radians(10.0)
# The enclosure's door (D-061, amended 2026-11-30): flashlight_driver says
# OPEN, CLOSED or UNKNOWN on DOOR_STATE_TOPIC, latched. With door_freeze on
# (the real arm's launch, where a board reads the door), anything but CLOSED
# holds the arm still: an open door, a cut wire (which reads OPEN) and a board
# not answering alike. The station's DOOR SENSOR OFF, behind the PIN, sends
# False on DOOR_SET_TOPIC for a broken sensor. DOOR_FROZEN_TOPIC says whether
# the door holds the arm now; gripper_teleop obeys it as it obeys halted.
DOOR_STATE_TOPIC = '/station/door/state'
DOOR_CLOSED = 'CLOSED'
DOOR_SET_TOPIC = '/arm_teleop/set_door_stop'
DOOR_STOP_TOPIC = '/arm_teleop/door_stop'
DOOR_FROZEN_TOPIC = '/arm_teleop/door_frozen'
# The moves that go on with no stick held. The door cancels them as it shuts
# the arm down, and refuses them while it is open, so shutting the door never
# sets the arm off on its own.
DOOR_CANCELS = (MODE_HOME, MODE_PARK, MODE_SCAN)
# The `why` of a contact from mycobot_bridge's rest check (D-066), whose hold
# is all six joints as the arm itself read them once stopped. That is where
# the arm is, however far teleop's goal ran on past it, so the limit above
# is not for it: a goal driven 20 deg into a wall is exactly the case.
CONTACT_REST = 'rest'

# Heading-lock states, and the target heading ELEVATION each asks for. These
# are CLAUDE.md's GROUND_PARALLEL and GROUND_PERP presets, finally wired up.
#
# Not to be confused with the gravity lock, which is a different thing
# wearing a similar word: the gravity lock changes only how the translation
# keys are INTERPRETED (see control_frame.control_basis), while a heading
# lock constrains the arm's actual commanded orientation. One is a lens, the
# other is a constraint, and conflating them in the UI would be cruel.
#
# On the station the three are one three-way switch (user, 2026-10-15):
# Stay upright (ground-parallel, which also levels the moves - see
# _update_control_frame), Point down (ground-facing) and Free aim (none). A
# lock HOLDS until another is chosen: nothing the operator pushes tips the
# head off it. It lets go on its own only when the pose cannot take it, or
# when the arm leaves HEAD. The gravity lock is no longer on the station.
HEADING_LOCK_NONE = 'none'
HEADING_LOCK_HORIZONTAL = 'ground-parallel'
HEADING_LOCK_DOWN = 'ground-facing'
HEADING_LOCK_ELEVATION = {
    HEADING_LOCK_HORIZONTAL: cf.LOCK_HORIZONTAL,
    HEADING_LOCK_DOWN: cf.LOCK_DOWN,
}

# rad - how close the heading must be to its lock before the lock counts as
# reached and stops commanding. Without it the slew would publish a
# vanishingly small "move" every tick forever, which is exactly the
# duplicate stream _tick_cartesian refuses to send.
LOCK_SETTLED = 1e-6

# rad - the most a relaxed IK rung may tip a locked head off its elevation.
# Without it a solve at the edge of reach gives up to MAX_ORIENTATION_SLIP
# (20 deg) of head angle in one tick and the lock only slews it back after,
# so a locked head visibly dips whenever the arm is stretched. A judgement,
# not a measurement: twice cf.LOCK_ACQUIRE_TOL, and the slew trims it next
# tick. The price is that a locked arm stops at the edge of reach instead.
LOCK_HOLD_TOL = math.radians(1.0)

# m - where the tool tip may settle when the whole arm takes a lock, as
# offsets from where it is, along the heading's compass direction and up or
# down. Tried nearest first, and only when the aim joints alone cannot take
# the lock by a clear path (_plan_lock). A judgement, sized on 2026-10-15 to
# the case that needed it: the flexible gripper in the station's enclosure.
# Levelling the head on the wrist swings it into a wall from both the screen
# arm's start pose and the real arm's HOME; turning it about its own tip
# wants joint4 past its stop (3.85 rad of 2.61); from the real arm's HOME,
# which points the head straight down 12 cm above the table near the +x
# wall, no level pose fits until the tip rises 12 cm, and pointing down
# again from there needs the tip forward and down.
LOCK_TIP_SHIFTS = (-0.16, -0.12, -0.08, -0.04, 0.0, 0.04, 0.08, 0.12, 0.16)
# rad - a whole-arm lock goal that turns the base less than this counts as
# keeping it still; _whole_arm_goal takes one of those over one that turns.
LOCK_BASE_STILL = 0.05


# rad - a ring-drag goal or HOME waypoint closer than this is treated as
# reached. Without it, q_cmd + (goal - q_cmd) lands within an ulp of the
# goal rather than on it, and the goal would never be retired - every tick
# would publish a one-ulp "move", exactly the duplicate stream
# _tick_cartesian refuses to send.
GOAL_REACHED = 1e-9

# rad - how close q_cmd must be to home_q for PARK's descent to start. HOME's
# last waypoint lands q_cmd ON home_q (GOAL_REACHED), so anything looser than
# a rounding error means the descent would start somewhere it was never
# rehearsed from, and it refuses instead.
PARK_START_TOLERANCE = 1e-6

# PARK puts the fitted tool to rest before the arm moves (D-035 amended).
# The operator, 2026-11-11: "when the arm goes to its rest pose, can we make
# the claw grippers (flexible and adaptive) close first? the magnet obviously
# should go off, and lidar should stop sending data". So PARK's first live
# tick asks on TOOL_REST_TOPIC, and each tool's own node puts its tool to
# rest: gripper_teleop closes the jaws, magnet_teleop switches the magnet
# off, lidar_teleop pauses the cloud (the operator's choice of "stop
# sending data", the same day). Only the jaws take time, so only with jaws
# fitted (JAWS_JOINT in the description) does the arm wait, for
# gripper_teleop's answer on TOOL_RESTED_TOPIC. Both topics are volatile: a
# request replayed to a restarted node would close jaws nobody asked to.
TOOL_REST_TOPIC = '/arm_teleop/tool_rest'
TOOL_RESTED_TOPIC = '/arm_teleop/tool_rested'
# The joint whose presence means jaws are fitted: gripper_teleop's default
# `joint`, and both claws have it.
JAWS_JOINT = 'gripper_joint'
# s - the longest PARK waits for the jaws before going on without them,
# with a warning. A full stroke's command takes 1.1-1.6 s (each claw's URDF
# velocity at gripper_teleop's speed_share: Gazebo's 0.6, the real arm's
# 0.8; computed 2026-11-11), and gripper_teleop answers REST_SETTLE_S after
# it. No answer in time means no gripper_teleop, no /joint_states for it,
# or the operator's own OPEN or CLOSE holding the jaws.
JAWS_WAIT_S = 3.0
# s - how often the request goes again while the arm waits for the jaws.
# A halt cancels their close, as it cancels any (gripper_teleop), and
# stops these ticks: the first request after it closes them again.
TOOL_REST_RESEND_S = 0.5

# SET REST POSE (D-035, /arm_teleop/set_park): what it answers on
# /arm_teleop/park_result. One word each; the station says them in words.
PARK_SET = 'SET'                       # adopted, and saved in park_store
PARK_NO_STORE = 'NO_STORE'             # no park_store: not the real arm
PARK_MOVING = 'MOVING'                 # HOME or PARK is under way
PARK_NO_POSITION = 'NO_POSITION'       # no fresh /joint_states to take
PARK_NO_HOME = 'NO_HOME'               # PARK descends from HOME; there is none
PARK_OUTSIDE_LIMITS = 'OUTSIDE_LIMITS'  # a joint is past its limit margin
PARK_NOT_SAVED = 'NOT_SAVED'           # park_store could not be written
# Until 2026-11-30 also PATH_TOO_LOW, for a rest pose PARK's straight line
# from HOME dipped too low into. PARK plans its way down instead now
# (_tick_park), so neither SET refuses on its line.
PARK_RESULTS = (PARK_SET, PARK_NO_STORE, PARK_MOVING, PARK_NO_POSITION,
                PARK_NO_HOME, PARK_OUTSIDE_LIMITS, PARK_NOT_SAVED)

# SET HOME (D-044, /arm_teleop/set_home): what it answers on
# /arm_teleop/home_result, in SET REST POSE's words where they mean the same.
HOME_SET = 'SET'                       # adopted, and saved in park_store
HOME_NO_STORE = 'NO_STORE'             # no park_store: not the real arm
HOME_MOVING = 'MOVING'                 # HOME or PARK is under way
HOME_NO_POSITION = 'NO_POSITION'       # no fresh /joint_states to take
HOME_OUTSIDE_LIMITS = 'OUTSIDE_LIMITS'  # a joint is past its limit margin
HOME_OUTSIDE_WALLS = 'OUTSIDE_WALLS'   # a link is outside body_bounds
HOME_INTO_ITSELF = 'INTO_ITSELF'       # two of the arm's parts overlap (check_self)
HOME_NOT_SAVED = 'NOT_SAVED'           # park_store could not be written
# Until 2026-11-30 also PATH_TOO_LOW, as for SET REST POSE above.
HOME_RESULTS = (HOME_SET, HOME_NO_STORE, HOME_MOVING, HOME_NO_POSITION,
                HOME_OUTSIDE_LIMITS, HOME_OUTSIDE_WALLS, HOME_INTO_ITSELF,
                HOME_NOT_SAVED)

# m - how low PARK's straight line from HOME may take any part of the arm
# or its tool, above the floor (floor_z), before it must go no lower than
# the rest pose itself goes. PARK runs that line without the body guard.
# The operator chose the rest pose, and it is wherever the arm physically
# was, so it is allowed; the way there is not, unless it stays above this
# or above the rest pose. A line that does not is not taken: PARK plans its
# way down instead (_tick_park). 10 mm, as test_flexible_gripper.py and
# test_lidar_mount_urdf.py hold the shipped poses; the gripper's own line
# dips 5 mm under its rest, and stays 12.5 mm up.
PARK_TABLE_CLEARANCE = 0.010
# m - how far under the floor (floor_z) a rest pose's lowest corner may be
# before PARK refuses it as a pose the arm cannot be in. The collision boxes
# are bigger than the arm: the bare rest pose, which lay ON the table on
# 2026-10-11, has link5's box corners 33.9 mm under the table. 40 mm keeps
# that much slop. Every rest pose in mycobot_teleop.yaml was set with the
# arm on a table at z = 0, and is 89-104 mm under the enclosure's floor of
# 2026-11-30 (enclosure.yaml): PARK there would drive into it.
PARK_BELOW_FLOOR = 0.040
# Points checked along that line, ends included, as those tests do.
PARK_LINE_SAMPLES = 121
# m - slack in that check. The line's last point is the rest pose only to
# within rounding (HOME + 1.0 * (rest - HOME)), and was found 1e-17 m
# lower than the rest itself, which a strict comparison refused (the
# operator's own lidar pose, test_set_park.py, 2026-10-13).
PARK_LINE_TOLERANCE = 1e-6

# m - slack in the "never further outside the enclosure" comparison. A move
# that leaves the worst link corner exactly as far out as before - sliding
# along a wall, or turning a joint that does not touch the offending link -
# must count as NOT further out. The old EE-only guard compared with a strict
# `<`, and an operator whose EE had reached the boundary found every such
# move refused: 26 s of "0 mm outside the workspace box" in one test run.
BODY_TOLERANCE = 1e-6

# m - how far outside body_bounds a link may simply BE without the guard
# minding. The "not further out" rule above is not enough on its own, and
# this is the second half of the same lesson.
#
# That rule compares to within BODY_TOLERANCE, a micron. A pure ROTATION
# with a link resting on a bound - turning the base, nodding the head -
# sweeps that link's worst corner along an arc, and an arc leaves a flat
# wall by microns immediately. So the move is refused, in roughly half of
# all directions, on a violation far too small to see or to matter.
#
# Measured on the myCobot after driving the EE out to its y bound: the turn
# control published on 20 ticks out of 300 and the nod on 3 out of 300, each
# rejected with "link5 would go 0 mm through the +y wall". Nothing was
# visibly blocking anything, which is exactly how it was reported.
#
# 1 mm is safe because body_bounds is already inset from the real wall by
# body_margin, 20 mm in the shipped enclosure - so this spends 5% of a
# margin that exists for exactly this kind of slack. It cannot be used to
# creep out, either: past this skin the "never further out" rule applies
# again, so the total excursion stays bounded by the skin plus one tick.
BODY_SKIN = 1e-3

# The self check (LinkHull.check_self, 2026-11-30): the arm's own parts
# against each other, as the walls are against the enclosure. The operator
# saw the real arm run into the printed plate on its flange, whose cable
# strain relief hangs 80 mm back down the arm's side; until then nothing
# stopped one part of the arm reaching another. The same BODY_SKIN and
# BODY_TOLERANCE, and the same "never deeper than where it started" rule,
# each test against its own starting depth (_guard_limit).
#
# Poses drawn across the joints' limits to find box pairs that overlap
# whatever the arm does (choose_self_pairs), which are left out. A pair
# that overlaps in 200 of 200 random poses is a box drawn around its joint,
# not a part another can be moved into.
SELF_ALWAYS_SAMPLES = 200

# Boxes the self check tests a URDF cylinder as: a star of thin ones turned
# about its axis (mesh_boxes.star_boxes), which stands at most r (sqrt(1 +
# sin^2(90 deg / n)) - 1) past it, 0.9 mm on the flashlight's 12.7 mm, where
# its square box stood 5.3 mm (2026-12-04). The walls test keeps the
# cylinder's box: the walls are flat, and the box's corners are what reach
# them first.
SELF_CYLINDER_STAR = 4

# m - how far the EE box clamp has to move a candidate target before that
# counts as the enclosure refusing the move, for /arm_teleop/blocked. Not
# zero, because a HEAD-mode step is rotated through the control frame and can
# pick up a floating-point-sized component into a wall (~1e-16 m) while
# sliding along it. Far below anything an operator can command: the smallest
# step the ladder ever tries is linear_scale * dt / 128, about 16 um at the
# default 0.10 m/s.
CLAMP_TOLERANCE = 1e-9

# m - how far the arc between two sampled poses of a swept joint may bulge
# past the samples. LinkHull checks joints that hang OFF the chain (the
# gripper's jaws) at several angles across their range, and a corner travels
# an ARC between two of those angles, which straight-line sampling cuts
# short. Half of BODY_SKIN, so this slack and that one together stay inside
# the millimetre the guard already tolerates.
SWEEP_SAG = BODY_SKIN / 2.0

# HOME path planning - see plan_joint_path().
#
# rad between collision checks along a planned segment. At the myCobot's
# 0.36 m reach, 0.02 rad moves a link at most ~7 mm, well inside
# body_margin's 20 mm, so a wall cannot hide between two checks. It is also
# a little over one tick's worth of motion at the step ceiling, so execution
# is checked about as finely as it moves.
PLAN_RESOLUTION = 0.02
PLAN_STEP = 0.3             # rad, max joint change per RRT extension
PLAN_MAX_ITERS = 3000       # RRT iterations before HOME gives up
PLAN_CHECKS_PER_YIELD = 8   # collision checks between yields, ~1 ms
# s of CPU the planner may use per control tick. Planning runs a slice at a
# time inside the 50 Hz loop rather than blocking it: a multi-second stall
# would starve the /joint_states callback and trip the stale-feedback guard.
# Measured on 60 blocked poses: median 0.6 s of planning, worst 2.4 s (with
# a slower collision check than the one shipped), so at half of each tick
# the arm typically starts home within about a second.
PLAN_BUDGET_S = 0.010

TICK_RATE_HZ = 50.0

# s - dead input must stop the arm, not latch it. 0.5 s was chosen when this
# only ever drove mock hardware; on a real arm it is half a second of motion
# nobody asked for. At the default 0.10 m/s that is 5 cm, on a robot with
# 280 mm of reach. Two dropped 20 Hz Joy messages still ride through.
JOY_STALE_TIMEOUT = 0.2

# s - the other half of the same idea, which was missing. Without it a dead
# servo bus or a crashed controller leaves this loop integrating commands
# into a robot that stopped listening, and the first thing anyone notices is
# that the arm is somewhere unexpected when it comes back.
JOINT_STATE_TIMEOUT = 0.5

# rad - how far the plant may fall behind the command before we give up on
# the command and adopt the measured pose instead (see _yield_if_diverged).
# Sized well above normal tracking lag (a myCobot 280 at full jog speed sits
# around 0.02-0.05 rad behind, most of it the ~20 ms firmware round-trip) and
# well below anything that reads as "the arm is not doing what it was told".
# Only consulted when closed_loop is on, since open-loop has no measurement
# to compare against.
MAX_COMMAND_DIVERGENCE = 0.35

# A joint counts as STALLED - blocked, rather than merely behind - once it
# has moved less than STALL_MOTION rad over the last STALL_WINDOW s. Only a
# stalled arm is let go of (see _yield_if_diverged). Letting go of one that
# is still moving is how a runaway gets chased: the command is reset to
# where the arm is, the arm coasts on past it, the gap trips again, and the
# command follows the arm wherever it goes - measured, 1.2 -> 2.28 rad on
# joint3 with no input at all. 0.01 rad in 0.25 s is 0.04 rad/s, far below
# any deliberate motion and far above sensor noise.
STALL_WINDOW = 0.25
STALL_MOTION = 0.01

# /joy button index that halts the arm. Latching: press once to stop, again
# to resume. A hold-to-run deadman is the safer pattern for a real pendant,
# but on a keyboard it would mean holding a key for every second of every
# jog, and an operator who tapes that key down is worse than no deadman.
BUTTON_HALT = 6

# The rest of the /joy button contract this node consumes. Indices 0-2 were
# reserved for the orientation-lock work described in CLAUDE.md and are now
# claimed by it - they are the heading locks, and they kept their original
# indices and keys exactly as reserved. Indices 3-5 stay reserved for the
# assisted-mode work; button 3 in particular is mode_toggle for the eventual
# manual/assisted split, which is a different axis of "mode" from these and
# must not be conflated with them. New buttons therefore append past halt
# rather than reusing anything.
#
# Appending is safe for older devices because every read goes through
# _pressed(), which treats a short buttons array as all-zero. A joystick
# driver that only ever sends 7 buttons keeps working untouched.
BUTTON_LOCK_HORIZONTAL = 0   # 1 - heading lock, parallel to the ground
BUTTON_LOCK_DOWN = 1         # 2 - heading lock, facing the ground
BUTTON_LOCK_FREE = 2         # 0 - release the heading lock
BUTTON_JOINT_EDIT = 7   # TAB - toggle CARTESIAN <-> JOINT_EDIT
BUTTON_JOINT_PREV = 8   # [   - select the previous joint
BUTTON_JOINT_NEXT = 9   # ]   - select the next joint
BUTTON_GO_HOME = 10     # h   - ramp back to the startup pose
BUTTON_HEAD_MODE = 11   # m   - toggle CARTESIAN <-> HEAD
BUTTON_GRAVITY_LOCK = 12  # g - level the control frame against gravity
BUTTON_ENCLOSURE = 13     # b - enforce the enclosure bounds, or don't
# 14 (gripper_toggle) and axis 9 (the gripper hold) are taken too, by
# gripper_teleop rather than this node. Noted here so nobody hands them to
# anything else - see BUTTON_GRIPPER_TOGGLE there.
# Speed, one button per level, like the heading-lock trio: each press says
# which level it wants rather than "the next one", so a missed edge cannot
# leave the arm a level away from what the station's panel shows. Appended
# past the gripper's 14. See SPEED_SHARES.
BUTTON_SPEED_SLOW = 15    # 7
BUTTON_SPEED_NORMAL = 16  # 8
BUTTON_SPEED_FAST = 17    # 9
BUTTON_PARK = 18          # p - HOME, then the slow line into park_positions
BUTTON_SPEED_FASTEST = 19  # - (minus) - one past Fast, appended after park
# Assisted mode (D-053). 3 and 4 were reserved for it before the station was;
# 5, grasp, stays reserved: here the confirm is the grasp.
BUTTON_ASSIST_TOGGLE = 3   # go along the plan, or pause it and fly by hand
BUTTON_ASSIST_CONFIRM = 4  # the current waypoint is reached, as it should be
BUTTON_ASSIST_PREV = 20    # the previous waypoint becomes the target
BUTTON_ASSIST_NEXT = 21    # the next waypoint becomes the target
# The lidar's automatic scan (D-054): into SCAN, or out of it. Appended.
BUTTON_LIDAR_SCAN = 22
# Assisted mode's LOOK AROUND (D-075): a thing only a fixed camera has seen
# was not where the arm looked for it; look again, a ring further out.
# Appended.
BUTTON_ASSIST_LOOK = 23

# THE SCAN'S POSE, for the myCobot 280 (D-054), checked by forward kinematics
# and teleop's own body guard on 2026-10-31. With joints 2-4 summing to zero
# joint 5's axis is vertical and the flange points sideways, so the lidar's
# scan circle stands on edge and turning joint 5 sweeps it round the room
# (the operator's idea: "the arm moves itself relatively upright and then
# swivels joint 5 around"). Straight up (all zero) puts the lidar's body
# 9 mm through body_bounds' ceiling at the end of the sweep; this zigzag
# keeps the highest point 19 mm under it at every stop (joint 1 turns it
# about the vertical, so not its height) and, with joint 1 at 0, every link
# at least 81 mm off the walls; at 1.5 rad no stop broke the guard either.
# Every stop is checked again from the real joint 1 before a scan starts
# (_scan_search). Joint 1 stays where it is: it changes nothing that is
# scanned, and turning it would only wind the cord. Joint 6 stays too where
# it can (SCAN_TWIST_JOINT, below).
SCAN_JOINT = 'joint5'
SCAN_BEND_JOINTS = ('joint2', 'joint3', 'joint4')
SCAN_BEND = (math.radians(30.0), math.radians(-60.0), math.radians(30.0))
# Joint 5 from, to and by. The slice is a plane 77 mm off joint 5's axis
# (FK, 2026-10-31), always tangent to a circle of that radius, so half a
# turn leaves a wedge unseen; 240 degrees sees everything more than twice
# that, 155 mm, from the axis. 4 degrees a step is 28 mm between slices at
# a wall 0.4 m off. The step and the range are ESTIMATED: chosen, not tuned
# on the arm. The sweep ends back at SCAN_END, the head forward.
SCAN_FROM = math.radians(-120.0)
SCAN_TO = math.radians(120.0)
SCAN_STEP = math.radians(4.0)
SCAN_END = 0.0
# Held still at each stop for this long, after the arm has settled:
# cloud_builder keeps a scan once the arm has held still 0.5 s, and the lidar
# turns ten times a second, so 1.0 s gives it about five. ESTIMATED.
SCAN_HOLD_S = 1.0
# Settled is every measured joint within SCAN_SETTLED of the command. A real
# servo lags its command; past SCAN_SETTLE_S the hold starts anyway, and
# cloud_builder's own stillness check still decides what is kept.
SCAN_SETTLED = 0.02
SCAN_SETTLE_S = 2.0
# Joint 6, which a SCAN keeps where it finds it if every pose of the scan is
# clear there. With the wrist camera's plate on the flange it seldom is: on
# 2026-12-04, from the operator's lidar HOME (joint 6 at -40 deg), link4 met
# the flashlight's box and link3 the plate's, up to 9 mm deep at joint 5
# +120, and every press of SCAN was refused; of joint 6 every 5 deg (joint 1
# at 0.19 rad), only -130 to -105 and +25 to +40 were clear at every stop
# (docs/lidar.md s22). So a SCAN
# tries joint 6 SCAN_TWIST_STEP further each way, nearest first, scans with
# the first that clears, and turns it back once the sweep is done.
SCAN_TWIST_JOINT = 'joint6'
SCAN_TWIST_STEP = math.radians(5.0)
# Where a scan is, on /arm_teleop/scan/progress. CHOOSING is the search for
# its joint 6, a few ticks long, before anything moves.
SCAN_CHOOSING = 'choosing'
SCAN_PLANNING = 'planning'
SCAN_MOVING = 'moving'
SCAN_SETTLING = 'settling'
SCAN_HOLDING = 'holding'
# What a press of SCAN came to, on /arm_teleop/scan_result: STARTED; or why
# it did not start, with nothing moved; or STOPPED, the guard ending one
# partway. An answer, not state: volatile, as home_result is. The station
# puts the ones that are not STARTED in its MISSION LOG.
SCAN_STARTED = 'STARTED'
SCAN_NO_LIDAR = 'NO_LIDAR'
SCAN_NO_POSITION = 'NO_POSITION'
SCAN_OUT_OF_REACH = 'OUT_OF_REACH'
SCAN_OUTSIDE_WALLS = 'OUTSIDE_WALLS'
SCAN_INTO_ITSELF = 'INTO_ITSELF'
SCAN_NO_WAY = 'NO_WAY'
SCAN_STOPPED = 'STOPPED'
SCAN_RESULTS = (SCAN_STARTED, SCAN_NO_LIDAR, SCAN_NO_POSITION,
                SCAN_OUT_OF_REACH, SCAN_OUTSIDE_WALLS, SCAN_INTO_ITSELF,
                SCAN_NO_WAY, SCAN_STOPPED)
# In ASSIST the forward/back axis goes along the leg (+) or back along it (-),
# at up to each joint's step ceiling at full deflection, until the arm gets
# to the step. From there it goes straight forward and back along the tool's
# own axis, as Point the head's Forward and back does. Left/right and
# up/down slide the head as Point the head's Move does, at any time. The
# operator, 2026-11-11: the claw stopped not quite over the block, so
# "do fully assisted when far away, but when close do simple forward/back?
# and then the other joystick always does what the "move" joystick does in
# point the head" (docs/assisted-mode.md s17). Until then a second axis
# (1) went along the tool once there, and nothing slid the head.
AXIS_ASSIST = 0
AXIS_ASSIST_SIDE = AXIS_LINEAR[1]   # left (+) / right, in the camera's picture
AXIS_ASSIST_UP = AXIS_LINEAR[2]     # up (+) / down, likewise
ASSIST_DEADZONE = 0.05
# The arm is off its leg (slid by hand, or a measurement adopted) when the
# command is further than this from the leg's pose, rad on any joint; then
# forward plans the way again from where it is, rather than jump back.
ASSIST_OFF_LEG = 1e-6
# A move by hand the walls leave shorter than this, m, is none.
ASSIST_STILL = 1e-7
# A leg follows its target (the operator, 2026-10-29: "on the real arm,
# marker position might become more accurate the closer the arm gets to
# them, so it's okay for the path to update with better position"). When
# /objects puts the current waypoint's thing more than ASSIST_REPLAN_SHIFT
# from where its leg was planned, the leg is planned again from where the
# arm is, at most once per ASSIST_REPLAN_EVERY_S: a tag's estimate jitters
# by a mm or two (ESTIMATED), and a leg replanned on every message would
# never settle. Not once the tcp is within ASSIST_CLOSE_ENOUGH of where the
# leg ends (the operator's "close enough" sphere, 2026-10-30): on the real
# arm, 2026-11-10, tag_501's leg was planned again 16 times in 41 s, its
# estimate 5-20 mm off, and a new leg starts un-arrived, so Forward and
# back, which waits for arrival, did nothing (docs/assisted-mode.md s16).
# 3 cm is ESTIMATED: above those shifts, small against a leg.
ASSIST_REPLAN_SHIFT = 0.005
ASSIST_REPLAN_EVERY_S = 0.5
ASSIST_CLOSE_ENOUGH = 0.03
# At each spot it looks from (D-075) the arm waits this long for the arm
# camera to put the thing on /objects, before going on to the next spot:
# tag_objects sends five times a second, and a tag can be missed in a
# picture or two. ESTIMATED.
ASSIST_LOOK_WAIT_S = 1.5

# Per-tick joint step ceiling, rad. DERIVED per joint from the URDF's own
# <limit velocity=...> (step = velocity / TICK_RATE_HZ), not hardcoded.
#
# It used to be a flat 0.04 rad, which is 2.0 rad/s at 50 Hz and matched the
# test arm's URDF exactly. That coupling was invisible and unguarded: the
# myCobot 280 limits its joints to 1.0 rad/s, so the same constant would have
# let teleop command twice the speed the description permits, on the arm whose
# servos are the slower of the two.
#
# The ceiling does two jobs: enforcing the speed limit, and catching LMA
# converging onto a different IK branch (an elbow flip), which shows up as a
# large discontinuous step.
DEFAULT_JOINT_VELOCITY = 2.0   # rad/s, only for a joint whose URDF omits one

# Fraction of the URDF velocity limit the command may use. NOT 1.0 - this is
# behind most of the first user test's "the arm moves on its own and gets
# stuck" reports. All measured on the Gazebo myCobot:
#
#   - The limit caps the PLANT too: asked for 3.3 rad/s, a joint does 1.000.
#     A command moving AT the cap leaves the arm no way to catch up, so the
#     lag only grows (0.15 rad climbing past 0.35 over one 5 s move) until
#     it trips MAX_COMMAND_DIVERGENCE with nothing blocking the arm at all.
#
#   - Worse: once the lag passes ~0.08 rad, gz_ros2_control's servo asks
#     for more than the cap (gain x lag x rate = 0.125 x 0.08 x 100 = 1.0
#     rad/s), and a joint pinned at its cap with gravity helping IGNORES
#     its position command. Seen with the trajectory controller holding a
#     steady 1.2 rad reference: joint3 ran on at exactly 1.00 rad/s to past
#     2.0, a full radian of motion nobody commanded, before swinging back.
#     All-or-nothing: overshoot 0.000 at 0.058 rad of lag, 1.079 at 0.108.
#
# Lag is about speed x 0.11 s with the one-tick horizon in _publish, so
# staying under 0.08 rad needs under ~0.7 of the limit. 0.6 leaves margin:
# ~0.066 rad. On real hardware the numbers differ but the rule does not -
# never command so fast that the servo's own tracking saturates.
JOINT_SPEED_HEADROOM = 0.6


def joint_step_ceilings(velocities):
    """Per-tick joint step ceiling, rad, from the URDF velocity limits."""
    return [JOINT_SPEED_HEADROOM * (v if v else DEFAULT_JOINT_VELOCITY)
            / TICK_RATE_HZ for v in velocities]


# The operator's speed levels, as the share of the ceiling above that each may
# use. The ceiling is JOINT_SPEED_HEADROOM x the URDF velocity, which on the
# myCobot is MEASURED, so FAST - the whole ceiling - is the most any joint is
# ever commanded: 0.6 of what its slowest joint was timed at.
#
# NORMAL is the operator's speed of 2026-10-01 ("i like the speed now"), held
# exactly. Until 2026-10-07 the myCobot's joint_velocity sat at 0.37 rad/s,
# below the arm on purpose, to give that speed. That day all six joints were
# timed (slowest 0.503 rad/s, docs/mycobot-hardware.md section 0),
# joint_velocity became 0.50, and NORMAL's 0.74 = 0.37 / 0.50 keeps the same
# 0.222 rad/s ceiling and the same input scales. So joint_velocity and this
# number are coupled: change one and NORMAL moves. test_set_topics.py holds
# NORMAL at 0.222 rad/s on the myCobot so the change cannot go unnoticed.
#
# A level scales the inputs by the same ratio as its ceiling, so a full stick
# keeps the 83% of the ceiling the scales were tuned to (see linear_scale) at
# every level. Scaling the inputs alone would leave FAST no faster: replayed
# through this node on 2026-10-07 from two driving poses, a full stick at
# NORMAL already had a joint at its ceiling in 10 of 12 moves, and 1.5x the
# input changed the tool's speed in only the other two.
#
# SLOW is half of NORMAL and no slower, because below about 2 deg/s the
# servos stick-slip (docs/mycobot-hardware.md section 12): a full stick at
# SLOW still drives its main joint at ~5-6 deg/s. ESTIMATED from the replay,
# not yet watched on the arm.
SPEED_SLOW = 'slow'
SPEED_NORMAL = 'normal'
#
# FASTEST is 1.2x FAST, added 2026-10-28 when the operator asked for "a
# little faster". It is the most this ladder can give without raising
# anything else: 1.2 x 0.6 x 0.50 = 0.36 rad/s, 20.6 deg/s, under
# mycobot_bridge's 21 deg/s slew ceiling (MEASURED_DEGPS), so the bridge
# still never trims a teleop stream, and under the 28.8 deg/s the slowest
# joint was timed at. Anything faster needs that ceiling raised first.
# Whether it is smoother or rougher on the arm than FAST is not yet seen.
SPEED_FAST = 'fast'
SPEED_FASTEST = 'fastest'
SPEED_SHARES = {SPEED_SLOW: 0.37, SPEED_NORMAL: 0.74, SPEED_FAST: 1.0,
                SPEED_FASTEST: 1.2}


# When the full per-tick step doesn't fit under the step ceiling, retry at
# half the Cartesian delta, then a quarter, etc., accepting the largest one
# that does fit - so the arm slows down near a kinematically awkward pose
# instead of freezing at it. With a correctly built chain this rarely
# triggers mid-workspace (a 3 s jog from the home pose needs it on 0 of 150
# ticks); it earns its keep at the edges of the reachable set, where holding
# orientation fixed genuinely costs a lot of joint motion per millimetre.
BISECT_ATTEMPTS = 8  # scales tried: 1, 1/2, 1/4, ..., down to 1/128

# When a step fails ONLY because a joint would exceed its per-tick ceiling,
# the next attempt is not half the step but the step that puts the worst
# joint just under its ceiling: joint motion is close to linear in the
# Cartesian step at these sizes, so dividing by the overshoot lands there in
# one solve. Halving instead quantised the tool's speed to 1, 1/2, 1/4, ...
# and picked a level afresh every tick, so a pose that needed 0.6 of full
# speed got 1/2 and 1 alternately - a 2:1 speed ripple at ~17 Hz. Measured
# on the myCobot on 2026-10-07 (docs/mycobot-teleop-investigation.md): from
# its upright rest pose the commanded speed cycled 1, 1/2, 1/4 ... 1/64, 1
# about four times a second, and the arm and RViz both showed it.
VELOCITY_RESCALE_MARGIN = 0.97

# After the ladder has had to go slow, how much faster the next tick may go,
# as a fraction of the full step. Slowing down is never limited - that is
# the per-joint ceiling doing its job - but speeding back up is. Without it,
# near a singularity a relaxed rung that happens to fit the FULL step lands
# one tick at 0.98 between ticks at 0.1 or less: a one-tick jolt, seen every
# ~20 ticks from the myCobot's upright rest pose (2026-10-07). 0.1 a tick
# takes 0.2 s from a standstill to full speed. A fresh press starts at full
# step as it always did; only the recovery from a forced slow-down ramps.
SCALE_RECOVERY_PER_TICK = 0.1

# Joint-limit slack, rad. LMA converges to a tolerance rather than exactly,
# so the joints it returns scatter by ~1e-3 rad from one solve to the next.
# The old test - reject if any joint is outside its limit at all - therefore
# started rejecting on solver noise as soon as a joint came within that
# scatter of its stop, and because the scatter does not shrink with the
# commanded step, EVERY bisection level failed together. Measured: with
# joint5 0.00042 rad from its stop, all 8 levels were rejected, the smallest
# (a 0.0156 mm step) by 9.75e-5 rad. The arm stopped ~0.02 deg short of the
# real limit. Accept an overshoot smaller than this and clamp it away.
LIMIT_CLAMP_TOL = 2e-3

# rad - how far short of its URDF limit any joint is ever COMMANDED. Not
# cosmetic. Measured in Gazebo (DART 6.13 behind gz_ros2_control's position
# interface): a joint servoed exactly ONTO its limit can freeze there.
# joint6, driven to +3.12414 in JOINT_EDIT, would not come back off it - s
# did nothing, the divergence guard reported "something is blocking it", and
# HOME could not move it either. The gripper's jaw did the same on its lower
# limit ("f closes it but it will not open again"), ignoring every later
# command with no torque on it, until some OTHER joint moved and freed it.
# Commanded 0.001 rad inside the limit instead, it came away every time.
# Applied once, where the node narrows self.limits, so JOINT_EDIT, HOME,
# ring drags, heading locks and the IK all inherit it; gripper_teleop uses the
# same constant. 5 mrad costs no reach anyone could use, and on real servos it
# keeps them off their end stops as well.
JOINT_LIMIT_MARGIN = 0.005

# Orientation-relaxation ladder: extra IK weights tried, in order, only after
# the exact solve has failed at every bisection level.
#
# Why this exists. Translating holds the EE orientation fixed (see
# _candidate_target), and these arms have three PARALLEL pitch joints whose
# angles sum to the EE's rotation about that axis - see the module docstring
# for which three, per robot. Holding orientation pins the third to
# (EE rotation - the other two), and since reaching anywhere changes the
# other two, translating in ANY direction spends that joint's range until it
# hits the stop and motion stops dead.
#
# On the test arm that was the wall in 9 of the 12 jog directions, with no way
# out: a 4000-seed global IK search finds exactly ONE in-limit solution for
# its home EE pose, because joint2 +/-1.57 and joint5 +/-1.57 together rule
# out the elbow-down and wrist-flip branches. The arm cannot unwind itself;
# only the operator can, by re-bending the wrist first.
#
# The myCobot 280 is the same mechanism with far more room - its equivalent
# joint (joint4) has +/-2.88 rather than +/-1.57 - so it more often runs out
# of REACH than out of joint travel. The ladder still earns its place there:
# 1.262 m -> 1.829 m summed over the six linear directions.
#
# Giving up some wrist angle keeps the EE tracking the commanded line instead
# of halting, and costs almost nothing in straight-line accuracy: measured
# off-axis drift is under 0.8 mm on the test arm and under 0.01 mm on the
# myCobot.
ORIENTATION_RELAXATION = (1e-3, 1e-4, 1e-6, 1e-9)

# Cap on how much orientation one relaxed tick may give up. Without it a
# relaxed solve dumps tens of degrees of wrist angle into a single 20 ms
# tick, which reads as the gripper snapping round.
#
# Note the price of this whole mechanism: wrist angle given up at a wall is
# NOT recovered by jogging back, so a there-and-back jog returns the EE
# pointing somewhere else - measured 28.2 deg after +z to the wall and back,
# against 0.3 deg for the old exact-only behaviour. The operator re-aims with
# the rotation keys. If that becomes annoying, the answer is a "restore the
# commanded orientation when there is slack" pass, not a shorter ladder.
# It does not trap the arm: on the test arm, from the worst corner found
# (joint2 and joint5 both at +1.57), 8 of the 12 jog directions still move,
# roll and yaw among them.
MAX_ORIENTATION_SLIP = 0.35  # rad, ~20 deg


def chain_joints(robot, base_link, tip_link):
    """
    List the URDF joints from base_link to tip_link, in base -> tip order.

    Walks tip -> base through the URDF's child->joint map, which is
    unambiguous (a link has exactly one parent joint) unlike walking
    downward from the base.

    Split out of build_chain() because joint_edit_markers needs each
    joint's parent link, origin and axis to place its rings, and MUST take
    them from the same walk the kinematics come from. Two independent walks
    that disagreed about ordering would point the rings at the wrong joints,
    and would do it silently - the rings would still drag, the arm would
    still move, just not the joint under the cursor.
    """
    link_to_joint = {j.child: j for j in robot.joints}
    joints, link = [], tip_link
    while link != base_link:
        if link not in link_to_joint:
            raise RuntimeError(
                f"no path from '{tip_link}' up to '{base_link}': "
                f"link '{link}' has no parent joint")
        joint = link_to_joint[link]
        joints.append(joint)
        link = joint.parent
    joints.reverse()
    return joints


def joint_origin_and_axis(j):
    """
    (kdl.Frame of a URDF joint's <origin>, its axis rotated into the parent).

    Shared so that anything drawing a joint - an RViz rotation ring, say -
    spins about exactly the axis the kinematics turn about. The axis
    rotation is not cosmetic; see the long comment in build_chain().
    """
    xyz = j.origin.xyz if j.origin and j.origin.xyz else [0.0, 0.0, 0.0]
    rpy = j.origin.rpy if j.origin and j.origin.rpy else [0.0, 0.0, 0.0]
    frame = kdl.Frame(kdl.Rotation.RPY(*rpy), kdl.Vector(*xyz))
    axis = frame.M * kdl.Vector(*(j.axis if j.axis else [0.0, 0.0, 1.0]))
    return frame, axis


def fixed_rotation(robot, base_link, tip_link, other_link):
    """
    (kdl.Rotation from tip_link's frame to other_link's, or None, and why).

    Only defined when the two are rigidly attached - the same movable joints
    lie on both paths from the base, so the paths part after the last one
    and differ only by fixed joints. The wrist camera and the tcp are such a
    pair: both hang off link6. Worked out at zero joint angles, which is
    exact for such a pair, because a movable joint's angle rotates both
    paths alike.
    """
    if other_link not in {link.name for link in robot.links}:
        return None, f"there is no link '{other_link}' in this description"
    paths = {}
    for link in (tip_link, other_link):
        joints = chain_joints(robot, base_link, link)
        frame = kdl.Frame()
        for j in joints:
            frame = frame * joint_origin_and_axis(j)[0]
        movable = [j.name for j in joints if j.type != 'fixed']
        paths[link] = (frame, movable)
    if paths[tip_link][1] != paths[other_link][1]:
        return None, (f"'{other_link}' is not rigidly attached to "
                      f"'{tip_link}' - a joint moves one and not the other")
    return (paths[tip_link][0].M.Inverse() * paths[other_link][0].M), None


def clamp_joint_step(q, deltas, limits, max_step):
    """
    Add deltas to q, capped at max_step[i] and clamped into limits[i].

    This is the whole of what JOINT_EDIT and HOME do, which is why it is a
    module-level pure function rather than a method: it should be testable
    without standing up a node, the way build_chain() is.

    It CLAMPS at a joint stop where the IK path REJECTS, and the difference
    is deliberate. A rejected IK solve can be usefully retried at a smaller
    step, so rejecting costs nothing there. Here there is nothing to retry:
    an operator holding a joint against its stop wants that joint to travel
    as far as it can and park there, not to have the whole step refused
    because one joint ran out of room.
    """
    out = []
    for qi, d, (lo, hi), step in zip(q, deltas, limits, max_step):
        d = min(max(d, -step), step)
        out.append(min(max(qi + d, lo), hi))
    return out


def limits_holding(limits, q):
    """
    Return the joint limits, each widened just far enough to hold q.

    For an arm that starts outside its URDF limits, as the real arm did on
    2026-11-20 at rest with joint6 at -144 deg after c1e7d58 narrowed joint6
    to -135 .. +45 deg. Without this, clamp_joint_step pulled the joint to
    its limit on the first JOINT_EDIT or HOME tick, a jump nobody asked
    for, and every IK solve was refused as "at its limit".

    Widened to q and no further, so a joint out of range may stay where it
    is or move back inside, never further out. Fed the last commanded q
    each tick, the widening shrinks as the joint comes back, and is gone
    once it is inside. clamp_not_further_out is the same rule for the
    enclosure box.

    Not for a saved pose (_park_unusable): that is somewhere the arm is
    sent, so it takes base_limits.
    """
    if not q or len(q) != len(limits):
        return list(limits)
    return [(min(lo, v), max(hi, v)) for (lo, hi), v in zip(limits, q)]


def step_toward(q, target, max_step):
    """
    One tick along the STRAIGHT joint-space line from q to target.

    Unlike clamp_joint_step, which caps each joint independently - so a
    joint with little to do finishes early and the path bends - this scales
    the whole move so that every joint arrives together. HOME follows
    planned segments that were collision-checked as straight lines, so it
    has to actually travel them as straight lines. Lands exactly on target
    once it is within one step.
    """
    d = [t - v for t, v in zip(target, q)]
    scale = min([1.0] + [s / abs(di) for di, s in zip(d, max_step)
                         if abs(di) > s])
    if scale >= 1.0:
        return [float(t) for t in target]   # q + (t - q) is not always t
    return [v + di * scale for v, di in zip(q, d)]


def _segment_is_valid(a, b, valid):
    """
    Check the straight segment a->b every PLAN_RESOLUTION rad. Generator.

    Yields None every few checks so the caller can spread the work over
    control ticks; returns the verdict. Use as `ok = yield from ...`.
    """
    d = np.subtract(b, a)
    n = max(1, int(np.ceil(np.max(np.abs(d)) / PLAN_RESOLUTION)))
    for k in range(1, n + 1):
        if not valid(np.add(a, d * (k / n))):
            return False
        if k % PLAN_CHECKS_PER_YIELD == 0:
            yield None
    return True


def _steer(a, b, step):
    """Move from a toward b by at most `step` rad on any joint."""
    d = np.subtract(b, a)
    length = np.max(np.abs(d))
    return np.array(b, dtype=float) if length <= step else a + d * (step / length)


def plan_joint_path(start, goal, limits, valid, rng, max_iters=None):
    """
    Waypoints from start to goal with every point on the way `valid`.

    A generator, so it can run a slice at a time between control ticks:
    it yields None while working and RETURNS the path - a list of joint
    vectors ending at goal, not including start - or None if it gave up
    after max_iters iterations (PLAN_MAX_ITERS if None). Drive it with
    next() and read the result off StopIteration.value.

    Tries the straight line first, which is all most HOME requests need.
    Otherwise RRT-Connect (two trees, one from each end, grown toward
    random samples and toward each other), then a greedy shortcut pass
    that keeps only the waypoints the straight line cannot skip.

    Why a planner at all. On the myCobot inside the enclosure, 38% of
    random in-bounds poses have a straight joint-space line home that goes
    through a wall - mostly the CEILING: a joint3 that has to swing back
    past vertical takes the tip to 0.478 m, and the ceiling is at 0.45 m.
    Getting past means ducking the wrist first, i.e. moving AWAY from home
    for a while, which no step-toward-home rule can do. Measured on 60 such
    poses: the best greedy rule got 22 home; this got all 60. After
    shortcutting, the median path is 3 waypoints and 1.02x the length of
    the straight line, so it reads as a deliberate move rather than a
    random walk. `rng` is seeded by the caller, so the same pose always
    plans the same way.
    """
    start = np.array(start, dtype=float)
    goal = np.array(goal, dtype=float)
    if (yield from _segment_is_valid(start, goal, valid)):
        return [goal]

    lows = np.array([lo for lo, _ in limits])
    span = np.array([hi for _, hi in limits]) - lows
    trees = [[start], [goal]]
    parents = [[-1], [-1]]
    grow = 0
    path = None
    for _ in range(PLAN_MAX_ITERS if max_iters is None else max_iters):
        yield None
        a_nodes, a_par = trees[grow], parents[grow]
        b_nodes, b_par = trees[1 - grow], parents[1 - grow]
        sample = lows + span * np.array([rng.random() for _ in lows])

        i = int(np.argmin(np.max(np.abs(np.array(a_nodes) - sample), axis=1)))
        q_new = _steer(a_nodes[i], sample, PLAN_STEP)
        if (yield from _segment_is_valid(a_nodes[i], q_new, valid)):
            a_nodes.append(q_new)
            a_par.append(i)
            # Connect: march the other tree at q_new until blocked or there.
            j = int(np.argmin(np.max(np.abs(np.array(b_nodes) - q_new), axis=1)))
            while True:
                q_next = _steer(b_nodes[j], q_new, PLAN_STEP)
                if not (yield from _segment_is_valid(b_nodes[j], q_next, valid)):
                    break
                b_nodes.append(q_next)
                b_par.append(j)
                j = len(b_nodes) - 1
                if np.max(np.abs(q_next - q_new)) < 1e-12:
                    path = (_walk_back(a_nodes, a_par, len(a_nodes) - 1)[::-1]
                            + _walk_back(b_nodes, b_par, j)[1:])
                    if grow == 1:
                        path.reverse()
                    break
            if path is not None:
                break
        grow = 1 - grow
    if path is None:
        return None

    # Greedy shortcut: from each kept waypoint, jump to the furthest one the
    # straight line can reach.
    kept, i = [], 0
    while i < len(path) - 1:
        j = len(path) - 1
        while j > i + 1 and not (yield from _segment_is_valid(
                path[i], path[j], valid)):
            j -= 1
        kept.append(path[j])
        i = j
    return kept


def _walk_back(nodes, parents, i):
    """Nodes from index i back up to the root of its tree."""
    out = []
    while i != -1:
        out.append(nodes[i])
        i = parents[i]
    return out


def clamp_not_further_out(p, current, lo, hi):
    """
    Clip point p into [lo, hi], except never pull it in past `current`.

    An ordinary clamp assumes the point starts inside. The Cartesian target
    no longer always does: JOINT_EDIT, HOME and _yield_if_diverged can each
    leave the EE outside the soft EE box (they guard the arm BODY against
    the real walls, which sit ee_margin further out). A plain clip would then
    teleport the target back inside on the first key press - a jump the
    per-tick step ceiling rejects at every bisection level, so the arm
    would refuse to move at all. Widening the box to include `current`
    means it can move along or back in, never further out.
    """
    lo = np.minimum(lo, current)
    hi = np.maximum(hi, current)
    return np.clip(p, lo, hi)


def load_park_pose(path, key):
    """
    Return the pose saved under `key` in the park store at `path`, or None.

    The store is a ROS parameter file, the same shape as mycobot_teleop.yaml,
    so arm_power reads it with the code it reads that file with. It keeps
    the homes SET HOME sets too (D-044), under home_positions*. Anything
    unreadable is None: a bad file must cost the saved pose, never the stack.
    """
    try:
        data = yaml.safe_load(Path(path).read_text(encoding='utf-8'))
        pose = data['cartesian_teleop']['ros__parameters'][key]
        return [float(v) for v in pose]
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError):
        return None


def save_park_pose(path, key, q):
    """
    Save `q` under `key` in the park store, keeping every other key.

    All at once (a temporary file renamed over it), so arm_power and the
    next stack never read half a file.
    """
    path = Path(path)
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
    except (OSError, yaml.YAMLError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    section = data.setdefault('cartesian_teleop', {})
    if not isinstance(section, dict):
        section = data['cartesian_teleop'] = {}
    params = section.setdefault('ros__parameters', {})
    if not isinstance(params, dict):
        params = section['ros__parameters'] = {}
    params[key] = [float(v) for v in q]
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text('# Rest poses and homes set with SET REST POSE and SET HOME\n'
                    '# in the station (D-035, D-044). Radians, joint1 to joint6. They override\n'
                    '# arm_hardware/config/mycobot_teleop.yaml for the real arm.\n'
                    + yaml.safe_dump(data, default_flow_style=None), encoding='utf-8')
    os.replace(temp, path)


# Each axis's two others, in turn: for the separating-axis test's edge axes.
_NEXT, _AFTER = [1, 2, 0], [2, 0, 1]


def default_mesh_boxes_file():
    """Locate this package's installed self_collision_boxes.yaml."""
    from ament_index_python.packages import get_package_share_directory
    return (Path(get_package_share_directory('arm_teleop'))
            / 'config' / 'self_collision_boxes.yaml')


def load_mesh_boxes(path):
    """
    {mesh URI: [(lo, hi, rpy), ...]} from a self_collision_boxes.yaml (mesh_boxes.py).

    A box with no rpy is square to the mesh's axes; one with it, a star's
    (mesh_boxes.star_boxes), holds the points p with R(rpy)^T p between
    its min and max.
    """
    data = yaml.safe_load(Path(path).read_text(encoding='utf-8'))
    return {uri: [(list(box['min']), list(box['max']), tuple(box.get('rpy', (0.0, 0.0, 0.0))))
                  for box in boxes]
            for uri, boxes in data['self_collision_boxes'].items()}


def collision_names(urdf_xml):
    """
    {link: [name or None, per <collision>, in order]} from a URDF's text.

    urdf_parser_py reads no <collision name> (it says "Unknown attribute"
    and drops it), so the names are read here from the XML itself.
    """
    out = {}
    for link in ElementTree.fromstring(urdf_xml).iter('link'):
        out[link.get('name')] = [c.get('name') for c in link.findall('collision')]
    return out


class LinkHull:
    """
    Corners of every moving link's collision geometry, packed for one FK check.

    Boxes give their 8 corners; cylinders and spheres their bounding box's
    8. A mesh is skipped, since there is no cheap exact hull for one, and
    listed in `skipped` so the gap is not silent. Every shipped link uses
    primitives.

    Corners are enough because what they are tested against is a box. The
    enclosure interior is convex, so if all 8 corners of a link's box are
    inside it, every point of that box is.

    Segment order comes from chain_joints(), the same walk build_chain()
    uses, so the corners of the link a segment moves go through that
    segment's FK frame.

    Links that hang OFF the chain count too, attached to the segment they
    hang from. Without that a gripper is invisible to the guard: the IK
    chain runs base -> tcp and the jaws are not on it, so they could be
    driven through the floor while every checked link sat comfortably
    inside. An off-chain FIXED joint simply rides along. An off-chain MOVING
    joint - a jaw - is not driven by this node and could be anywhere in its
    range, so it is checked across ALL of it, at enough angles that the path
    between two samples bulges less than SWEEP_SAG. An open gripper beside a
    wall is then already accounted for, whatever the gripper node does next.

    A URDF <mimic> joint is swept WITH the joint it mimics, not on its own.
    The adaptive gripper's fingers ride on cranks and counter-rotate to stay
    parallel. Swept independently, each finger would also be checked at every
    tilt its own limits allow - poses the linkage can never reach, making the
    guard looser than the real gripper by centimetres. So each driving joint's
    range is sampled once, and every joint it drives is placed at
    multiplier * q + offset of that same sample.

    The chain's first link is left out of the FLOOR test (FLOOR_EXEMPT)
    when its joint turns about the base's own vertical: then no joint can
    change its corners' heights, so its depth under the floor is the same in
    every pose and says nothing about a move. On the myCobot that is link1,
    joint 1's turning part, which since 2026-11-30 stands at the enclosure's
    floor (enclosure.yaml) and would otherwise read 10 mm under body_bounds
    for good - and, being the worst corner every time, hide any other link
    going under it by as much. Its corners still count against the walls.
    """

    def __init__(self, robot, base_link, tip_link, names=None, mesh_boxes=None):
        # {link: [each collision element's name, or None]} - collision_names().
        # Only for what the self check calls its boxes.
        self._names = names or {}
        # {mesh URI: [(lo, hi), ...]} - load_mesh_boxes(). A link whose every
        # mesh has boxes is tested by the self check as those, not as its
        # collision boxes; the wall test always uses the collision boxes.
        self._mesh_boxes = mesh_boxes or {}
        self.mesh_box_links = []
        self._links = {link.name: link for link in robot.links}
        self._joints = {j.name: j for j in robot.joints}
        chain = chain_joints(robot, base_link, tip_link)
        self._on_chain = {j.name for j in chain}
        self._hanging = {}     # link name -> the off-chain joints below it
        for j in robot.joints:
            if j.name not in self._on_chain:
                self._hanging.setdefault(j.parent, []).append(j)
        self._local = {}       # link name -> its corners in its own frame
        self._driver = {}      # off-chain moving joint -> (driver, multiplier, offset)
        self._values = {}      # driving joint -> the values it is checked at
        self._plan_sweeps()

        self.names = []        # link name, per group of corners
        self.segments = []     # the FK segment (1-based) that moves it
        self.skipped = []      # (link name, geometry type) not checked
        self._corner_list, self._owner_list = [], []
        # The self check's boxes (check_self): one per collision element,
        # (label, link, segment, rotation, centre, half extents), in the
        # segment's frame. Segment 0 is the base frame itself: base_link and
        # whatever hangs fixed from it, which the wall test leaves out (the
        # base stands sunk in the floor) but a wrist can fold down onto.
        self._box_list = []
        # The moving joint each segment rides on, counted from the base: two
        # boxes on the same one never move apart, and two on neighbouring ones
        # meet at the joint between them in every pose.
        self._body = {0: 0}
        moving = 0
        for seg, j in enumerate(chain, start=1):
            if j.type != 'fixed':
                moving += 1
            self._body[seg] = moving
        self._add_boxes(base_link, [kdl.Frame()], 0)
        self._add_fixed_boxes(base_link, kdl.Frame())
        for seg, j in enumerate(chain, start=1):
            self._add(j.child, [kdl.Frame()], seg)
            self._add_hanging(j.child, [(kdl.Frame(), {})], seg)

        self.corners = np.array(self._corner_list, dtype=float).reshape(-1, 3)
        self.owner = np.array(self._owner_list, dtype=int)
        self.box_labels = [b[0] for b in self._box_list]
        self._box_links = [b[1] for b in self._box_list]
        self._box_seg = [b[2] for b in self._box_list]
        self._box_rot = np.array([b[3] for b in self._box_list], dtype=float).reshape(-1, 3, 3)
        self._box_centre = np.array([b[4] for b in self._box_list], dtype=float).reshape(-1, 3)
        self._box_half = np.array([b[5] for b in self._box_list], dtype=float).reshape(-1, 3)
        # Pairs the self check tests, set by choose_self_pairs; none until then.
        self.self_pairs = np.zeros((0, 2), dtype=int)
        self.self_margin = 0.0
        # The links whose height no joint changes (class docstring).
        self.floor_exempt = []
        if chain and chain[0].type in ('revolute', 'continuous'):
            _, axis = joint_origin_and_axis(chain[0])
            axis.Normalize()
            if abs(abs(axis[2]) - 1.0) < 1e-9:
                self.floor_exempt = [chain[0].child]
        exempt = np.array([name in self.floor_exempt for name in self.names], dtype=bool)
        self._floor_counts = ~exempt[self.owner] if len(self.owner) else exempt
        # One FK per SEGMENT rather than per group: the gripper puts four
        # groups (housing, both jaws, ee_mount) on the one segment. The base
        # frame (0) needs none, and is there only for the base's boxes.
        self._fk_segments = sorted(set(self.segments) | set(self._box_seg))
        group_fk = np.array([self._fk_segments.index(s) for s in self.segments],
                            dtype=int)
        self._corner_fk = group_fk[self.owner] if len(self.owner) else self.owner
        self._box_fk = np.array([self._fk_segments.index(s) for s in self._box_seg],
                                dtype=int)
        self._frame = kdl.Frame()

    def _local_boxes(self, link_name):
        """
        Return a link's collision elements as (label, origin, half extents).

        A cylinder or a sphere stands as its bounding box. The label is the
        link's name, or with several elements the element's own name after
        it ("wrist_camera_mount_base:cable_relief"), or its place in the
        link when it has none.
        """
        return [(label, origin, half) for label, origin, half, _ in self._local_shapes(link_name)]

    def _local_shapes(self, link_name):
        """_local_boxes, each with its URDF geometry after it. Cached per link."""
        if link_name in self._local:
            return self._local[link_name]
        mine = []
        collisions = self._links[link_name].collisions
        for i, c in enumerate(collisions):
            g = c.geometry
            if hasattr(g, 'size'):                     # box
                half = [s / 2.0 for s in g.size]
            elif hasattr(g, 'length'):                 # cylinder, axis z
                half = [g.radius, g.radius, g.length / 2.0]
            elif hasattr(g, 'radius'):                 # sphere
                half = [g.radius] * 3
            else:
                self.skipped.append((link_name, type(g).__name__))
                continue
            xyz = c.origin.xyz if c.origin and c.origin.xyz else [0.0] * 3
            rpy = c.origin.rpy if c.origin and c.origin.rpy else [0.0] * 3
            origin = kdl.Frame(kdl.Rotation.RPY(*rpy), kdl.Vector(*xyz))
            given = self._names.get(link_name, [])
            if len(collisions) == 1:
                label = link_name
            else:
                label = f'{link_name}:{(given[i] if i < len(given) else None) or i}'
            mine.append((label, origin, half, g))
        self._local[link_name] = mine
        return mine

    def _self_local_boxes(self, link_name):
        """
        Return the link's boxes for the self check, as _local_boxes gives them.

        Its meshes' boxes (mesh_boxes) placed by each <visual>'s origin and
        scale, when every mesh it draws has one; its collision boxes when
        not. Each mesh box is labelled with the link's name.
        """
        meshes = [v for v in self._links[link_name].visuals
                  if getattr(v.geometry, 'filename', None)]
        if not meshes or any(v.geometry.filename not in self._mesh_boxes for v in meshes):
            out = []
            for label, origin, half, g in self._local_shapes(link_name):
                if hasattr(g, 'length'):            # a cylinder: a star (SELF_CYLINDER_STAR)
                    n = SELF_CYLINDER_STAR
                    star = [g.radius, g.radius * math.sin(math.pi / (2 * n)), g.length / 2.0]
                    turns = (kdl.Frame(kdl.Rotation.RotZ(m * math.pi / n)) for m in range(n))
                    out.extend((label, origin * turn, star) for turn in turns)
                else:
                    out.append((label, origin, half))
            return out
        out = []
        for v in meshes:
            scale = np.asarray(getattr(v.geometry, 'scale', None) or [1.0, 1.0, 1.0])
            xyz = v.origin.xyz if v.origin and v.origin.xyz else [0.0] * 3
            rpy = v.origin.rpy if v.origin and v.origin.rpy else [0.0] * 3
            visual = kdl.Frame(kdl.Rotation.RPY(*rpy), kdl.Vector(*xyz))
            for lo, hi, turn in self._mesh_boxes[v.geometry.filename]:
                if any(turn) and len(set(scale)) > 1:
                    raise ValueError(
                        f'{link_name}: a turned mesh box cannot follow the '
                        f'uneven scale {list(scale)} of {v.geometry.filename}')
                lo, hi = np.asarray(lo, dtype=float) * scale, np.asarray(hi, dtype=float) * scale
                lo, hi = np.minimum(lo, hi), np.maximum(lo, hi)
                centre = (lo + hi) / 2.0
                out.append((link_name, visual * kdl.Frame(kdl.Rotation.RPY(*turn))
                            * kdl.Frame(kdl.Vector(*centre)), list((hi - lo) / 2.0)))
        if link_name not in self.mesh_box_links:
            self.mesh_box_links.append(link_name)
        return out

    @staticmethod
    def _box_corners(origin, half):
        return [origin * kdl.Vector(sx * half[0], sy * half[1], sz * half[2])
                for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]

    def _local_corners(self, link_name):
        """Return a link's collision corners in its own frame."""
        return [corner for _, origin, half in self._local_boxes(link_name)
                for corner in self._box_corners(origin, half)]

    def _add(self, link_name, frames, seg):
        """Record a link's corners at every pose in `frames` (segment frame)."""
        local = self._local_corners(link_name)
        if not local:
            return
        group = len(self.names)
        for frame in frames:
            for corner in local:
                p = frame * corner
                self._corner_list.append((p[0], p[1], p[2]))
                self._owner_list.append(group)
        self.names.append(link_name)
        self.segments.append(seg)
        self._add_boxes(link_name, frames, seg)

    def _add_boxes(self, link_name, frames, seg):
        """
        Record each of a link's boxes (_self_local_boxes) for check_self.

        At one pose, the box itself. At several - a jaw, swept across its
        range - the box in the segment's frame around every corner it reaches,
        as the wall test checks every corner it reaches.
        """
        for label, origin, half in self._self_local_boxes(link_name):
            if len(frames) == 1:
                f = frames[0] * origin
                m = f.M
                rot = ((m[0, 0], m[0, 1], m[0, 2]),
                       (m[1, 0], m[1, 1], m[1, 2]),
                       (m[2, 0], m[2, 1], m[2, 2]))
                centre = (f.p[0], f.p[1], f.p[2])
                ext = list(half)
            else:
                pts = np.array([(p[0], p[1], p[2]) for frame in frames
                                for p in (frame * c for c in self._box_corners(origin, half))])
                lo, hi = pts.min(axis=0), pts.max(axis=0)
                rot = np.eye(3)
                centre = (lo + hi) / 2.0
                ext = (hi - lo) / 2.0
            self._box_list.append((label, link_name, seg, rot, centre, ext))

    def _add_fixed_boxes(self, link_name, frame):
        """Add the boxes of what hangs FIXED off the base, for check_self."""
        for j in self._hanging.get(link_name, []):
            if j.type != 'fixed':
                continue
            origin, _ = joint_origin_and_axis(j)
            below = frame * origin
            self._add_boxes(j.child, [below], 0)
            self._add_fixed_boxes(j.child, below)

    def _add_hanging(self, link_name, samples, seg):
        """
        Recurse into the off-chain joints below a link.

        `samples` are (pose of link_name in the segment frame, {driving joint:
        value}) pairs. A joint whose driver already has a value in a sample
        takes its pose from that value - which is what keeps a mimic on the
        same sample as the joint it follows.
        """
        for j in self._hanging.get(link_name, []):
            below = [(frame * pose, values)
                     for frame, fixed in samples
                     for pose, values in self._child_poses(j, fixed)]
            self._add(j.child, [frame for frame, _ in below], seg)
            self._add_hanging(j.child, below, seg)

    def _child_poses(self, j, fixed):
        """(child pose in the parent's frame, values so far) for each value j takes."""
        origin, _ = joint_origin_and_axis(j)
        if j.name not in self._driver:
            return [(origin, fixed)]
        driver, multiplier, offset = self._driver[j.name]
        if driver in fixed:
            choices = [(fixed[driver], fixed)]
        else:
            choices = [(v, {**fixed, driver: v}) for v in self._values[driver]]
        axis = kdl.Vector(*(j.axis if j.axis else [0.0, 0.0, 1.0]))
        axis.Normalize()
        poses = []
        for v, values in choices:
            q = multiplier * v + offset
            motion = (kdl.Frame(axis * q) if j.type == 'prismatic'
                      else kdl.Frame(kdl.Rotation.Rot(axis, q)))
            poses.append((origin * motion, values))
        return poses

    def _resolve_driver(self, j):
        """
        (driving joint, multiplier, offset), with j = multiplier * driver + offset.

        A mimic of a mimic is followed to the end. A mimic of an ON-chain
        joint - one the IK sets - drives itself: its value is unknown here, so
        it is swept over its own range like any other joint.
        """
        name, multiplier, offset = j.name, 1.0, 0.0
        seen = set()
        while True:
            mimic = self._joints[name].mimic
            if (mimic is None or mimic.joint not in self._joints
                    or mimic.joint in self._on_chain or name in seen):
                return name, multiplier, offset
            seen.add(name)
            m = 1.0 if mimic.multiplier is None else mimic.multiplier
            o = 0.0 if mimic.offset is None else mimic.offset
            multiplier, offset = multiplier * m, multiplier * o + offset
            name = mimic.joint

    def _range(self, name):
        j = self._joints[name]
        if j.type == 'continuous' or not j.limit:
            return -np.pi, np.pi
        return j.limit.lower, j.limit.upper

    def _coupling(self, link_name, driver):
        """(largest sum of |multiplier|, most joints) `driver` moves on a path below a link."""
        speed, depth = 0.0, 0
        for j in self._hanging.get(link_name, []):
            s, d = self._coupling(j.child, driver)
            if self._driver.get(j.name, (None,))[0] == driver:
                s, d = s + abs(self._driver[j.name][1]), d + 1
            speed, depth = max(speed, s), max(depth, d)
        return speed, depth

    def _plan_sweeps(self):
        """
        Choose the values each driving joint is checked at.

        Enough of them that no corner's path bulges more than SWEEP_SAG past
        the chord between two samples. A corner at radius r turned through
        `step` rad bulges r(1 - cos(step/2)) - exact for one joint turning at
        rate |multiplier|, with r * multiplier^2 standing in for r. Where a
        driver turns SEVERAL joints on one path (a crank and the finger riding
        on it), a corner's acceleration is bounded by 2 * r * (sum of
        |multiplier|)^2, with r the reach from the topmost of them: every
        lower joint sits within r of it, and every corner within r of that.
        Loose, but the adaptive gripper still needs only about a dozen samples.

        Corners of prismatic joints move in straight lines, so the two ends of
        the range bound them. A driver moving both kinds would trace a path
        neither rule bounds, so it is refused rather than guessed at.
        """
        moving = [j for joints in self._hanging.values() for j in joints
                  if j.type in ('revolute', 'continuous', 'prismatic')]
        for j in moving:
            self._driver[j.name] = self._resolve_driver(j)
        parent_joint = {j.child: j for j in self._joints.values()}
        counts, kinds = {}, {}
        for j in moving:
            driver, multiplier, _ = self._driver[j.name]
            kinds.setdefault(driver, set()).add(j.type == 'prismatic')
            up = parent_joint.get(j.parent)
            while up is not None and up.name not in self._on_chain:
                if self._driver.get(up.name, (None,))[0] == driver:
                    break           # not the top of this driver's run
                up = parent_joint.get(up.parent)
            else:
                lo, hi = self._range(driver)
                speed, depth = self._coupling(j.child, driver)
                speed, depth = speed + abs(multiplier), depth + 1
                reach = self._reach(j.child) * speed ** 2 * (1.0 if depth == 1 else 2.0)
                step = (2.0 * np.arccos(1.0 - SWEEP_SAG / reach)
                        if reach > SWEEP_SAG else hi - lo)
                count = max(2, int(np.ceil((hi - lo) / step)) + 1)
                counts[driver] = max(counts.get(driver, 2), count)
        for driver, prismatic in kinds.items():
            if prismatic == {True, False}:
                raise RuntimeError(
                    f"'{driver}' drives both prismatic and revolute joints; LinkHull "
                    'cannot bound the path such a linkage traces')
            lo, hi = self._range(driver)
            count = 2 if prismatic == {True} else counts[driver]
            self._values[driver] = [lo + (hi - lo) * k / (count - 1) for k in range(count)]

    def _reach(self, link_name):
        """Bound how far a link's subtree reaches from its own origin, from above."""
        best = max((c.Norm() for c in self._local_corners(link_name)), default=0.0)
        for j in self._hanging.get(link_name, []):
            origin, _ = joint_origin_and_axis(j)
            travel = (max(abs(j.limit.lower), abs(j.limit.upper))
                      if j.type == 'prismatic' and j.limit else 0.0)
            best = max(best, origin.p.Norm() + travel + self._reach(j.child))
        return best

    def violation(self, fk_solver, q_jnt, lo, hi):
        """
        Worst corner outside the box [lo, hi]: (metres, link, axis, side).

        (0.0, None, None, None) when every corner is inside. `side` is -1
        for the low face (the floor, on z) and +1 for the high one.

        Vectorised - one FK per segment, then every corner at once - because
        this runs inside the Cartesian IK ladder and thousands of times per
        HOME plan. 2.6x faster than a per-corner loop, measured.
        """
        return self._wall(self._frames(fk_solver, q_jnt), lo, hi)

    def _wall(self, frames, lo, hi):
        """violation(), from frames _frames has already worked out."""
        if not self.names:
            return 0.0, None, None, None
        pts = self._points(frames)
        over = np.concatenate((lo - pts, pts - hi), axis=1)   # (n, 6)
        over[~self._floor_counts, 2] = -np.inf               # FLOOR_EXEMPT
        flat = int(np.argmax(over))
        corner, col = divmod(flat, 6)
        metres = float(over[corner, col])
        if metres <= 0.0:
            return 0.0, None, None, None
        return (metres, self.names[self.owner[corner]], col % 3,
                -1 if col < 3 else 1)

    def measure(self, fk_solver, q_jnt, lo, hi, check_self=True):
        """
        Both of the guard's tests from one FK: (violation(), check_self()).

        The self test reads (0.0, None, None) when `check_self` is false.
        """
        frames = self._frames(fk_solver, q_jnt)
        wall = self._wall(frames, lo, hi)
        mine = self._self(frames) if check_self else (0.0, None, None)
        return wall, mine

    def check_self(self, fk_solver, q_jnt):
        """
        Deepest overlap of two of the arm's own boxes: (metres, label, label).

        (0.0, None, None) when no pair choose_self_pairs kept overlaps. The
        depth is how far one box would have to move to come clear of the
        other, exact for two boxes: the least overlap along the 15 axes the
        separating-axis test tries (each box's 3 face normals, and the 9
        crossings of an edge of one with an edge of the other). It grows
        smoothly as they go deeper, so "no deeper than before" can be asked
        of it as of the walls. Each box is self_margin bigger all round.
        """
        return self._self(self._frames(fk_solver, q_jnt))

    def _self(self, frames):
        if not len(self.self_pairs):
            return 0.0, None, None
        depth = self._pair_depths(frames, self.self_pairs, self.self_margin)
        k = int(np.argmax(depth))
        if depth[k] <= 0.0:
            return 0.0, None, None
        a, b = self.self_pairs[k]
        return float(depth[k]), self.box_labels[a], self.box_labels[b]

    def _pair_depths(self, frames, pairs, margin):
        """
        Each pair's overlap depth, m: positive inside, <= 0 apart.

        Every pair in full, with no cheaper test first: a bounding-sphere
        one let 12 of the myCobot's 79 pairs through in the median random
        pose and never none (2026-11-30, its collision boxes), so the full
        test ran in every pose anyway.
        """
        rot, pos = frames
        seg = self._box_fk
        world_rot = np.matmul(rot[seg], self._box_rot)       # columns: box axes
        world_c = np.matmul(rot[seg], self._box_centre[:, :, None])[:, :, 0] + pos[seg]
        half = self._box_half + margin
        ia, ib = pairs[:, 0], pairs[:, 1]
        ha, hb = half[ia], half[ib]
        # In box a's frame (Ericson, Real-Time Collision Detection, 4.4.1):
        # c[i, j] = a_i . b_j, and tt = the centres' offset.
        at = np.transpose(world_rot[ia], (0, 2, 1))
        c = np.matmul(at, world_rot[ib])
        cabs = np.abs(c)
        tt = np.matmul(at, (world_c[ib] - world_c[ia])[:, :, None])[:, :, 0]
        # a's three face normals, then b's.
        over_a = ha + np.matmul(cabs, hb[:, :, None])[:, :, 0] - np.abs(tt)
        tb = np.matmul(tt[:, None, :], c)[:, 0, :]
        over_b = np.matmul(ha[:, None, :], cabs)[:, 0, :] + hb - np.abs(tb)
        # The nine a_i x b_j, each divided by its length, sqrt(1 - c_ij^2),
        # so every overlap is in metres. A pair of parallel edges gives no
        # axis: their cross is nothing, and a face normal covers it.
        c1, c2 = c[:, _NEXT, :], c[:, _AFTER, :]
        a1, a2 = cabs[:, _NEXT, :], cabs[:, _AFTER, :]
        ra = ha[:, _NEXT, None] * a2 + ha[:, _AFTER, None] * a1
        rb = hb[:, None, _NEXT] * cabs[:, :, _AFTER] + hb[:, None, _AFTER] * cabs[:, :, _NEXT]
        gap = np.abs(tt[:, _AFTER, None] * c1 - tt[:, _NEXT, None] * c2)
        length = np.sqrt(np.maximum(1.0 - c * c, 0.0))
        over_e = (ra + rb - gap) / np.maximum(length, 1e-6)
        over_e[length < 1e-6] = np.inf
        return np.minimum(np.minimum(over_a.min(axis=1), over_b.min(axis=1)),
                          over_e.reshape(-1, 9).min(axis=1))

    def choose_self_pairs(self, fk_solver, limits, ignore=(), margin=0.0,
                          samples=SELF_ALWAYS_SAMPLES, seed=0):
        """
        Choose which box pairs check_self tests. Returns what it left out.

        Every pair on two moving parts that are not neighbours, less:
          ignore  - pairs named by the caller: "a b", each a box label or a
                    link name (which stands for each of that link's boxes)
          always  - pairs that overlap in every one of `samples` poses drawn
                    across the joints' limits (seeded, so the same every
                    start). Two boxes that overlap whatever the arm does are
                    a box drawn bigger than its part, not a collision any
                    move could cause or cure: base_link's and link2's on the
                    myCobot, where joint 2 sits inside the base's box.
        Neighbours (parts either side of one moving joint) are left out
        without asking: their boxes meet at that joint in every pose.

        Returns (always, ignored), each a list of (label, label).
        """
        self.self_margin = float(margin)
        n_box = len(self._box_list)
        cand = [(a, b) for a in range(n_box) for b in range(a + 1, n_box)
                if abs(self._body[self._box_seg[a]] - self._body[self._box_seg[b]]) >= 2]
        words = [tuple(str(entry).split()) for entry in ignore]
        for w in words:
            if len(w) != 2:
                raise RuntimeError(
                    f'self_collision_ignore entry {" ".join(w)!r} is not two '
                    'names, "<box or link> <box or link>"')

        def named(k, name):
            return name in (self.box_labels[k], self._box_links[k])

        ignored, kept = [], []
        for a, b in cand:
            if any((named(a, x) and named(b, y)) or (named(a, y) and named(b, x))
                   for x, y in words):
                ignored.append((a, b))
            else:
                kept.append((a, b))
        pairs = np.array(kept, dtype=int).reshape(-1, 2)
        always = np.ones(len(pairs), dtype=bool)
        if len(pairs) and limits:
            rng = np.random.default_rng(seed)
            q = kdl.JntArray(len(limits))
            for _ in range(samples):
                for i, (lo, hi) in enumerate(limits):
                    q[i] = rng.uniform(lo, hi)
                always &= self._pair_depths(self._frames(fk_solver, q), pairs,
                                            self.self_margin) > 0.0
                if not always.any():
                    break
        else:
            always[:] = False
        self.self_pairs = pairs[~always]

        def label(pair):
            return (self.box_labels[pair[0]], self.box_labels[pair[1]])
        return [label(p) for p in pairs[always]], [label(p) for p in ignored]

    def points(self, fk_solver, q_jnt):
        """Return every corner in the base frame at `q_jnt`, one row each."""
        return self._points(self._frames(fk_solver, q_jnt))

    def _points(self, frames):
        rot, pos = frames
        return (np.einsum('nij,nj->ni', rot[self._corner_fk], self.corners)
                + pos[self._corner_fk])

    def _frames(self, fk_solver, q_jnt):
        """(rotations, positions) of every segment in _fk_segments, base frame."""
        f = self._frame
        rot = np.empty((len(self._fk_segments), 3, 3))
        pos = np.empty((len(self._fk_segments), 3))
        for k, seg in enumerate(self._fk_segments):
            if seg == 0:
                rot[k], pos[k] = np.eye(3), 0.0
                continue
            fk_solver.JntToCart(q_jnt, f, seg)
            m = f.M
            rot[k] = ((m[0, 0], m[0, 1], m[0, 2]),
                      (m[1, 0], m[1, 1], m[1, 2]),
                      (m[2, 0], m[2, 1], m[2, 2]))
            pos[k] = (f.p[0], f.p[1], f.p[2])
        return rot, pos

    def lowest(self, fk_solver, q_jnt):
        """
        Return (z, link) of the lowest corner of any link at `q_jnt`.

        Not of a FLOOR_EXEMPT link, whose height no pose changes.
        """
        if not self.names or not self._floor_counts.any():
            return float('inf'), None
        pts = self.points(fk_solver, q_jnt)
        corner = int(np.argmin(np.where(self._floor_counts, pts[:, 2], np.inf)))
        return float(pts[corner, 2]), self.names[self.owner[corner]]


def surface_name(axis, side):
    """Name the enclosure face an (axis, side) from LinkHull.violation is."""
    if axis == 2:
        return 'the floor' if side < 0 else 'the ceiling'
    return f"the {'+' if side > 0 else '-'}{'xy'[axis]} wall"


def build_chain(robot, base_link, tip_link):
    """KDL chain from base_link to tip_link, plus per-joint limits."""
    joints = chain_joints(robot, base_link, tip_link)

    chain = kdl.Chain()
    for j in joints:
        frame, axis = joint_origin_and_axis(j)
        # The joint origin MUST go into the kdl.Joint, not just the segment
        # frame, and the axis MUST be rotated into the parent frame.
        #
        # KDL evaluates a segment as Joint.pose(q) * frame - rotate, THEN
        # translate. URDF means the opposite: <origin> places the joint
        # BEFORE it turns. Passing Vector(0,0,0) as the joint origin (which
        # is the obvious-looking thing to do, and what this used to do)
        # therefore builds a chain whose link lengths are shifted by one
        # joint: every pitch joint rotates about an axis parked at the
        # previous joint's location. It stays self-consistent, so FK and IK
        # agree with each other and nothing errors - it is just a different
        # robot from the one in the URDF, by 0.22 m on average here.
        #
        # Giving the joint an origin of frame.p makes Joint.pose(q) a
        # rotation about a line through that point, and rotating the axis by
        # frame.M cancels the segment frame's own rotation, so the product
        # collapses to frame * Rot(axis, q) - which is what URDF means. This
        # mirrors kdl_parser's toKdl() exactly; there is no kdl_parser_py on
        # Jazzy to delegate to. See test/test_kinematics.py.
        if j.type in ('revolute', 'continuous'):
            kj = kdl.Joint(j.name, frame.p, axis, kdl.Joint.RotAxis)
        elif j.type == 'prismatic':
            kj = kdl.Joint(j.name, frame.p, axis, kdl.Joint.TransAxis)
        else:
            kj = kdl.Joint(j.name, kdl.Joint.Fixed)
        chain.addSegment(kdl.Segment(j.name, kj, frame))

    movable = [j for j in joints if j.type != 'fixed']
    names = [j.name for j in movable]
    limits = [(j.limit.lower, j.limit.upper) if j.limit else (-np.pi, np.pi)
              for j in movable]
    # Per-joint velocity ceilings, rad/s. Returned rather than hardcoded
    # downstream because they are a property of the ROBOT, and this package
    # now serves two of them with different limits (2.0 rad/s on the test arm,
    # 1.0 on the myCobot 280). A module constant here silently became a lie
    # the moment a second model appeared.
    velocities = [j.limit.velocity if j.limit and j.limit.velocity else None
                  for j in movable]
    return chain, names, limits, velocities


class CartesianTeleop(Node):
    def __init__(self, **kwargs):
        # kwargs go straight to rclpy's Node, which is what lets a test
        # hand in parameter_overrides (a robot_description above all) and
        # drive THIS class rather than a reimplementation of its tick loop.
        # test_head_mode.py does exactly that.
        super().__init__('cartesian_teleop', **kwargs)

        self.declare_parameter('robot_description', '')
        self.declare_parameter('base_link', 'base_link')
        self.declare_parameter('tip_link', 'ee_mount')
        # HEAD's Move controls follow this camera's picture: stick right is
        # right in its image. Empty, or a link the description lacks (no
        # camera mount), means a pretend camera fixed to the gripper instead
        # (control_frame.gripper_camera): up is the tip's -y, square to the
        # top of the gripper, and it rolls with the gripper's spin. Stay
        # upright (the gravity lock) overrides either with true world up.
        self.declare_parameter('camera_frame', 'wrist_optical_frame')
        # ALL FOUR speed scales below are the NORMAL speed level's;
        # _set_speed scales them for SLOW and FAST (SPEED_SHARES). They were
        # 0.37x their old values on 2026-10-01, and the factor was not a
        # choice - it is the ratio by which the URDF's joint velocity limit
        # fell when it was replaced with a measurement (1.0 estimated -> 0.37
        # rad/s). Since 2026-10-07 the limit is the measured 0.50 and NORMAL
        # uses 0.74 of its ceiling: the same 0.222 rad/s these were tuned to.
        #
        # Why scale them at all: the step ceiling is JOINT_SPEED_HEADROOM x
        # that limit, so it fell from 0.6 to 0.222 rad/s, while these stayed
        # at 0.5. Every input then asked for ~2.25x what the ceiling allows,
        # and the bisection in the IK loop clamps by halving - full, 1/2,
        # 1/4. At 2.25x, 1/2 is still too fast and 1/4 fits, and as the pose
        # moves the IK's joint rates drift across that 2x boundary, so the
        # speed JUMPS by a factor of two between ticks at 50 Hz. That is the
        # likeliest mechanism behind the first real teleop session's
        # "very jerky".
        #
        # Why exactly 0.37: the old scales sat at 83% of the old ceiling
        # (0.5 of 0.6). The same factor keeps them at 83% of the new one
        # (0.185 of 0.222), so teleop behaves identically relative to its
        # limits - just slower, by the operator's choice since 2026-10-01. It
        # applies to the Gazebo myCobot too, which moves at the speed teleop
        # drives the real arm.
        self.declare_parameter('linear_scale', 0.037)   # m/s at full deflection
        self.declare_parameter('angular_scale', 0.185)  # rad/s at full deflection
        # Re-seed IK from measured joint state every tick instead of chaining
        # our own commands. Off by default: against mock hardware the command
        # chain is exact and re-seeding only injects controller lag. Turn it
        # on for real servos, which do not arrive where they were told to.
        self.declare_parameter('closed_loop', False)
        # Relative weight LMA puts on orientation error vs position error.
        # KDL's own default is 0.01, i.e. hold position ~100x harder than
        # orientation, which is what you want for jogging: near a singularity
        # the solve gives up some wrist angle rather than failing outright.
        # Lower it further for the eventual GROUND_PARALLEL / GROUND_PERP
        # modes, where only one orientation axis needs to be held.
        self.declare_parameter('orientation_weight', 0.01)
        # Stopping tolerance of the EXACT IK rung (KDL LMA's eps). KDL's own
        # default, 1e-5, lets a solve stop with orientation ~1e-3 rad off,
        # and joint4 absorbs it as a staircase in its step size - Finding 4
        # in docs/mycobot-hardware.md section 12. On the real arm on
        # 2026-10-08, 1e-10 took teleop's step-to-step change from 29% (worst
        # 151%) to 0% (worst 3%) and held 50 Hz (worst interval 21.7 ms), so
        # it became the default that day, on the operator's word. It also
        # lets Normal reach its designed per-joint speed where the staircase
        # used to hold it under. 1e-5 restores the old behaviour. The relaxed
        # rungs keep KDL's default either way.
        self.declare_parameter('ik_eps', 1e-10)
        # Workspace box in base_link. Defaults are deliberately wide enough to
        # never bind; set them to something real before driving hardware.
        self.declare_parameter('ee_bounds_min', [-10.0, -10.0, -10.0])
        self.declare_parameter('ee_bounds_max', [10.0, 10.0, 10.0])
        # Box, in base_link, that every link's COLLISION geometry must stay
        # inside - the real walls, less a small margin. ee_bounds only ever
        # guarded one point, and the arm body went where that point could
        # not: an FK sweep of the myCobot found 6.9% of poses with the EE
        # inside ee_bounds had link3/4/5 below z = 0, in the floor. In Gazebo
        # that is a real collision, and the contact shoves the weak joints
        # round - which is what "the arm moves on its own" was. Enforced in
        # every mode. Same never-binding defaults as ee_bounds.
        self.declare_parameter('body_bounds_min', [-10.0, -10.0, -10.0])
        self.declare_parameter('body_bounds_max', [10.0, 10.0, 10.0])
        # m - the enclosure's floor in the base frame (enclosure.yaml,
        # interior_min z): what PARK's line keeps PARK_TABLE_CLEARANCE over,
        # and what a rest pose may not lie under. 0.0, the base's own
        # bottom, is the table the arm stood on before the enclosure.
        self.declare_parameter('floor_z', 0.0)
        # rad/s at full axis deflection in JOINT_EDIT. Slower than a joint
        # can go on purpose: this mode exists for careful untangling, not
        # for covering ground. It is capped again by max_step below, so it
        # can never command past the velocity the URDF permits however it
        # is set.
        self.declare_parameter('joint_jog_scale', 0.185)  # 0.37x; see linear_scale
        # Target pose for HOME, in this chain's joint order. Empty means
        # "wherever the arm was when this node seeded", which is right for
        # whichever model is loaded without anyone having to wire it up:
        # the URDF seeds each joint's initial_value from that model's own
        # initial_positions.yaml, so the startup pose IS the home pose.
        # Not on real hardware, where the startup pose is wherever the arm
        # powered on: the real myCobot sets this to its ready pose, from
        # arm_hardware/config/mycobot_teleop.yaml (robot.launch.xml).
        #
        # The caveat is restart. Restart this node while the arm is tangled
        # and it will happily adopt the tangle as home. Set the parameter
        # explicitly if that is a real risk for how you run it.
        #
        # SET HOME (D-044) saves a home per tool in park_store, under
        # home_positions_<end_effector> (home_positions with nothing
        # fitted), which wins over this; _adopt_stored_home.
        #
        # Declared by TYPE rather than with a [] default, which would be a
        # launch-time trap: rclpy infers an empty list as BYTE_ARRAY, so the
        # override documented above would be rejected as a type mismatch the
        # first time anyone actually used it. Unset reads back as None.
        self.declare_parameter('home_positions',
                               rclpy.Parameter.Type.DOUBLE_ARRAY)
        # Target pose for PARK, in the same order: a resting pose the arm
        # survives a power cut in. Unset means PARK does nothing, which is the
        # mock and Gazebo case; the real myCobot sets it in
        # arm_hardware/config/mycobot_teleop.yaml. Typed for the same reason
        # as home_positions.
        self.declare_parameter('park_positions',
                               rclpy.Parameter.Type.DOUBLE_ARRAY)
        # What is on the flange, as the description names it. With anything
        # fitted, PARK uses park_positions_<end_effector> instead: the bare
        # arm's resting pose lays its wrist on the table, and a gripper there
        # would be driven into it (docs/gripper-handoff.md). Fitted but with
        # no pose of its own, PARK does nothing rather than guess.
        self.declare_parameter('end_effector', 'none')
        # Where SET REST POSE keeps the poses it sets, one per park key
        # (D-035): a ROS parameter file outside the workspace, which arm_stack.sh
        # names for the real arm and, read only, for the screen arm. A pose
        # saved there for what is fitted wins over park_positions*. SET HOME
        # keeps its homes there too (D-044), and /arm_teleop/set_home answers
        # NO_STORE the same way without it. Empty or 'none' (robot.launch.xml's
        # default, the repo's word for nothing): nowhere, and
        # /arm_teleop/set_park answers NO_STORE, which is mock and Gazebo.
        self.declare_parameter('park_store', '')
        # The poses in park_store are used, and both SETs answer NO_STORE:
        # the station's screen arm goes to the real arm's home and rest pose,
        # and a pose set on it never becomes the real one's (D-035;
        # robot.launch.xml sets this for every arm but the real one).
        self.declare_parameter('park_store_read_only', False)
        # Whether JOINT_EDIT and HOME honour body_bounds. On by default. The
        # guard already allows any move that does not go further out, so it
        # cannot trap an arm that starts outside; this is for when the guard
        # itself is wrong (a collision shape that does not match the robot).
        # CARTESIAN always enforces it.
        self.declare_parameter('enforce_body_bounds_in_joint_edit', True)
        # rad/s at full deflection for HEAD mode's aim controls. Same
        # reasoning as joint_jog_scale, and capped by max_step the same way:
        # aiming is a deliberate act, not a way to cover ground.
        self.declare_parameter('head_jog_scale', 0.185)  # 0.37x; see linear_scale
        # Which joints HEAD mode's aim axes drive, in the order
        # [turn, nod, swing, spin]. A PARAMETER rather than four constants
        # because the role a joint plays is a property of the robot, not of
        # the index. On the myCobot 280 the defaults below are measured:
        # joint1 is a pure azimuth turn, joint4's axis is horizontal at every
        # pose (the nod), joint5 is always perpendicular to the heading (the
        # swing), joint6 is a pure spin about the heading. The test arm's
        # parallel triple is joint2/3/5 instead, so its nod is NOT joint4 -
        # hardcoding these would aim the wrong joints there, silently, and
        # the arm would still move, just not the way the label says.
        self.declare_parameter('head_aim_joints',
                               ['joint1', 'joint4', 'joint5', 'joint6'])
        # Mode to start in. CARTESIAN unless a launch says otherwise, so
        # nothing about the existing stack changes by adding HEAD. The
        # station's launches say HEAD (D-041).
        self.declare_parameter('default_mode', MODE_CARTESIAN)
        # Whether CARTESIAN, "Fly the hand" on the station, may be entered at
        # all. The station's launches pass false: retired for now, not
        # deleted (D-041). Off, every way into it - the head-mode toggle,
        # /arm_teleop/set_mode - is refused in _set_mode, so no input can
        # reach it. True here, so every other caller is unchanged.
        self.fly_the_hand = bool(self.declare_parameter('fly_the_hand', True).value)
        # Whether the enclosure's door holds this arm still while it is not
        # reported shut (D-061, amended 2026-11-30). Only the real arm's launch
        # passes true, and only where a board reads the door (flashlight.toml):
        # the screen arm flies with the door open.
        self.door_freeze = bool(self.declare_parameter('door_freeze', False).value)
        # Whether the workspace bounds bind at startup. Set false alongside a
        # world that has no enclosure in it - leaving the soft limit on there
        # would stop the arm at walls that do not exist. Toggled at runtime
        # with the enclosure button either way.
        self.declare_parameter('enforce_enclosure', True)
        # Whether the guard also keeps the arm's own parts out of each other
        # (LinkHull.check_self, SELF_ALWAYS_SAMPLES). On wherever the walls
        # are: it rides the same switch, so turning the enclosure off turns
        # this off too. False here is for when the boxes themselves are wrong.
        self.declare_parameter('self_collision', True)
        # m added all round each box for the self check. 0: the boxes are
        # each part's CAD box, already bigger than the part.
        self.declare_parameter('self_collision_margin', 0.0)
        # Pairs the self check leaves alone, each "<a> <b>", a box's label
        # (as the start-up log lists them) or a link's name for all its
        # boxes. Typed, not [] - see home_positions.
        self.declare_parameter('self_collision_ignore',
                               rclpy.Parameter.Type.STRING_ARRAY)
        # The boxes the self check uses for links whose meshes have one
        # (mesh_boxes.py, scripts/self_collision_boxes.py): empty for this
        # package's installed config/self_collision_boxes.yaml, "none" for
        # every link's collision boxes instead.
        self.declare_parameter('self_collision_boxes', '')

        urdf_xml = self.get_parameter('robot_description').value
        if not urdf_xml:
            raise RuntimeError(
                "the 'robot_description' parameter is empty - launch this node "
                'with the URDF, as arm_bringup/launch/robot.launch.xml does')

        base = self.base_link = self.get_parameter('base_link').value
        tip = self.tip_link = self.get_parameter('tip_link').value
        self.linear_scale = self.get_parameter('linear_scale').value
        self.angular_scale = self.get_parameter('angular_scale').value
        self.closed_loop = self.get_parameter('closed_loop').value
        w = float(self.get_parameter('orientation_weight').value)
        ik_eps = float(self.get_parameter('ik_eps').value)
        self.ee_min = np.array(self.get_parameter('ee_bounds_min').value, dtype=float)
        self.ee_max = np.array(self.get_parameter('ee_bounds_max').value, dtype=float)
        self.body_min = np.array(self.get_parameter('body_bounds_min').value,
                                 dtype=float)
        self.body_max = np.array(self.get_parameter('body_bounds_max').value,
                                 dtype=float)
        self.floor_z = float(self.get_parameter('floor_z').value)
        self.joint_jog_scale = float(self.get_parameter('joint_jog_scale').value)
        self.head_jog_scale = float(self.get_parameter('head_jog_scale').value)
        # As configured, which is NORMAL speed. The four attributes above are
        # what the ticks read, and _set_speed rescales them from these.
        self.normal_scales = (self.linear_scale, self.angular_scale,
                              self.joint_jog_scale, self.head_jog_scale)
        self.enforce_body_in_joint_edit = bool(
            self.get_parameter('enforce_body_bounds_in_joint_edit').value)
        try:
            home = self.get_parameter('home_positions').value
        except ParameterUninitializedException:
            # Declared by type and never given a value: the documented
            # "empty means the startup pose" case, filled in by the first
            # /joint_states rather than here.
            home = None
        self.home_q = [float(v) for v in (home or [])]
        self.end_effector = str(self.get_parameter('end_effector').value or 'none')
        park_param = ('park_positions' if self.end_effector == 'none'
                      else f'park_positions_{self.end_effector}')
        if park_param != 'park_positions':
            self.declare_parameter(park_param, rclpy.Parameter.Type.DOUBLE_ARRAY)
        try:
            park = self.get_parameter(park_param).value
        except ParameterUninitializedException:
            park = None
        self.park_q = [float(v) for v in (park or [])]
        self.park_param = park_param
        # The key SET HOME saves under in park_store (D-044). Only there:
        # unlike PARK, a fitted tool with no home of its own has the arm's.
        self.home_param = ('home_positions' if self.end_effector == 'none'
                           else f'home_positions_{self.end_effector}')

        robot = URDF.from_xml_string(urdf_xml)
        # Jaws for PARK to close before the arm moves (TOOL_REST_TOPIC).
        self.has_jaws = any(j.name == JAWS_JOINT for j in robot.joints)
        (self.chain, self.joint_names, urdf_limits,
         velocities) = build_chain(robot, base, tip)
        # Never command a joint onto its URDF stop - see JOINT_LIMIT_MARGIN.
        # Narrowed once, here, so every mode inherits it. Every mode reads
        # them through self.limits, which also lets a joint that starts
        # outside them come back but go no further (limits_holding).
        self.base_limits = [(lo + JOINT_LIMIT_MARGIN, hi - JOINT_LIMIT_MARGIN)
                            for lo, hi in urdf_limits]
        self.n = self.chain.getNrOfJoints()
        # The whole per-joint ceiling, which is FAST's. Every mode steps by
        # self.max_step instead, this times the speed level's share, set by
        # _set_speed at the end of __init__ - before anything can tick.
        self.full_step = joint_step_ceilings(velocities)
        self.speed = None
        self.hull = LinkHull(robot, base, tip, collision_names(urdf_xml),
                             self._load_mesh_boxes())
        camera = self.get_parameter('camera_frame').value
        self.tip_to_camera, why = (fixed_rotation(robot, base, tip, camera)
                                   if camera else (None, 'camera_frame is empty'))
        # Whether that camera is only the pretend one on the gripper.
        self.camera_is_pretend = self.tip_to_camera is None
        if self.camera_is_pretend:
            self.tip_to_camera = cf.gripper_camera()
            self.get_logger().info(
                f'HEAD moves follow the gripper, as a camera fixed to it '
                f'would see them: {why}')
        else:
            self.get_logger().info(
                f'HEAD moves follow the {camera} picture: right on the stick '
                'is right in that image')
        for link, kind in self.hull.skipped:
            self.get_logger().warn(
                f'{link}: {kind} collision geometry is not checked against '
                'body_bounds - only boxes, cylinders and spheres are')
        if self.home_q and len(self.home_q) != self.n:
            raise RuntimeError(
                f'home_positions has {len(self.home_q)} entries but this '
                f'chain has {self.n} joints {self.joint_names} - it is '
                'indexed in chain order, base to tip')
        self.park_store = str(self.get_parameter('park_store').value or '')
        if self.park_store == 'none':
            self.park_store = ''
        self.park_store_read_only = bool(
            self.get_parameter('park_store_read_only').value)
        stored = (load_park_pose(self.park_store, self.park_param)
                  if self.park_store else None)
        if stored is not None:
            why = self._park_unusable(stored)
            if why:
                self.get_logger().warn(
                    f'{self.park_store}: its {self.park_param} is not used, as '
                    f'{why}; PARK keeps {"the configured pose" if self.park_q else "none"}')
            else:
                self.park_q = stored
                self.get_logger().info(
                    f'PARK: {self.park_param} from {self.park_store}, set with SET '
                    f'REST POSE: {[round(v, 4) for v in stored]}')
        if self.park_q and len(self.park_q) == self.n:
            under = self._park_under_floor(self.park_q)
            if under:
                self.get_logger().warn(
                    f'PARK: {self.park_param} is not used, as {under}; PARK '
                    'does nothing until SET REST POSE saves one')
                self.park_q = []
        if self.park_q:
            if len(self.park_q) != self.n:
                raise RuntimeError(
                    f'{self.park_param} has {len(self.park_q)} entries but this '
                    f'chain has {self.n} joints {self.joint_names} - it is '
                    'indexed in chain order, base to tip')
            if not self.home_q:
                # The descent only ever starts from HOME. With HOME meaning
                # "wherever the arm started", that would be anywhere.
                raise RuntimeError(
                    f'{self.park_param} is set but home_positions is not: PARK '
                    'descends from HOME, so HOME has to be a fixed pose')
            # PARK's line runs without the body guard, so the joint limits
            # are all that bound it. Both ends inside them keeps the whole
            # straight line inside them.
            for name, v, (lo, hi) in zip(self.joint_names, self.park_q,
                                         self.base_limits):
                if not lo <= v <= hi:
                    raise RuntimeError(
                        f'{self.park_param} puts {name} at {v:.4f} rad, outside '
                        f'its limits [{lo:.4f}, {hi:.4f}]')

        # HEAD mode's aim axes, resolved from joint NAMES to chain indices
        # now rather than at every tick. Raising here is the point: an aim
        # control pointed at a joint this chain does not have would
        # otherwise be a key that silently does nothing.
        aim_names = list(self.get_parameter('head_aim_joints').value)
        aim_axes = (AXIS_HEAD_TURN, AXIS_HEAD_NOD,
                    AXIS_HEAD_SWING, AXIS_HEAD_SPIN)
        if len(aim_names) != len(aim_axes):
            raise RuntimeError(
                f'head_aim_joints needs {len(aim_axes)} names in the order '
                f'[turn, nod, swing, spin], got {aim_names}')
        missing = [n for n in aim_names if n not in self.joint_names]
        if missing:
            raise RuntimeError(
                f'head_aim_joints names {missing}, which this chain does '
                f'not have - it has {self.joint_names}')
        self.head_aim = {axis: self.joint_names.index(name)
                         for axis, name in zip(aim_axes, aim_names)}

        # Joint groups a heading lock may use to aim, tried narrowest first.
        # The wrist pair on its own is enough from 389 of 400 sampled poses,
        # so the arm almost never swings its shoulder to take a lock; the
        # wider rungs are there for the handful where the wrist cannot reach.
        # Built from chain indices rather than names so it follows whatever
        # head_aim_joints says, and widened toward the BASE because that is
        # the direction more elevation authority lies in.
        nod_i = self.head_aim[AXIS_HEAD_NOD]
        swing_i = self.head_aim[AXIS_HEAD_SWING]
        wrist = [nod_i, swing_i]
        self.lock_aim_ladder = [tuple(wrist)]
        for extra in range(nod_i - 1, 0, -1):
            wrist = wrist + [extra]
            self.lock_aim_ladder.append(tuple(wrist))
        # The two aim axes a heading lock has to switch off: both change the
        # heading's ELEVATION, which is the one thing a lock is holding, and
        # they do it with no IK in the loop to put it back. Under a lock they
        # do nothing, along with the tilt (_tick_head); until 2026-10-15
        # touching either RELEASED the lock instead, which on the gamepad's
        # Aim stick meant a lock almost never lasted. Turn and spin stay live
        # under a lock because neither touches elevation - that is measured
        # on the myCobot, not assumed.
        self.head_aim_tilts = (AXIS_HEAD_NOD, AXIS_HEAD_SWING)

        # PyKDL holds these by reference without owning them: a solver passed
        # as a temporary into another solver's constructor gets garbage
        # collected and the process segfaults later. Keep them as attributes.
        self.fk_solver = kdl.ChainFkSolverPos_recursive(self.chain)
        self._choose_self_pairs()
        # L weights the pose error as [x, y, z, rx, ry, rz]. LMA fixes its
        # weights at construction, so the relaxation ladder has to be a list
        # of solvers built up front rather than one solver retuned per tick.
        # self.ik_solvers[0] is the exact rung and is the only one normal
        # mid-workspace jogging ever uses.
        self.task_weights = np.array([1.0, 1.0, 1.0, w, w, w])
        self.ik_solvers = [
            kdl.ChainIkSolverPos_LMA(self.chain, np.array([1.0, 1.0, 1.0, w, w, w]),
                                     ik_eps)
        ] + [
            kdl.ChainIkSolverPos_LMA(self.chain, np.array([1.0, 1.0, 1.0, r, r, r]))
            for r in ORIENTATION_RELAXATION]
        self.ik_solver = self.ik_solvers[0]   # the exact rung
        # For planning a heading lock with the whole arm (_whole_arm_goal):
        # exact on position and on the tilt, free about WORLD vertical. A
        # turn about world vertical cannot change an elevation, so the lock
        # comes out exact while the head's compass direction (and, facing
        # down, its spin) goes wherever the arm reaches easiest. Pinning
        # them too made every level goal from the screen arm's start pose
        # turn the base, with the wrist turning back (2026-10-15).
        self.lock_ik_solver = kdl.ChainIkSolverPos_LMA(
            self.chain, np.array([1.0, 1.0, 1.0, w, w, 0.0]), ik_eps)
        # Only now: SET HOME's check needs the FK solver.
        self._adopt_stored_home()

        # Latest measured joint state, for closed_loop seeding, and a short
        # history of it for telling a stalled arm from a moving one.
        self.q_meas = None
        self.q_hist = deque()

        self.target = None      # kdl.Frame - the commanded EE pose
        self.q_cmd = None       # last commanded joint solution, and the IK seed
        self.axes = [0.0] * NUM_AXES
        self.last_joy_time = None
        self.last_js_time = None
        self.halted = False
        self.contact_hard = False      # the last /arm/contact said HARD
        # Whether a HARD contact stops the arm. On unless the station's
        # Options say otherwise (D-066, amended 2026-11-11): see
        # _on_set_contact_stop.
        self.contact_stop = True
        # The door (D-061, amended 2026-11-30): what the board last said, None
        # until it has said anything, which counts as not shut; whether the
        # station's Options use the sensor (DOOR SENSOR OFF turns it off); and
        # whether the two hold the arm now, which _tick obeys as it does halted.
        self.door_state = None
        self.door_stop = True
        self.door_frozen = False
        self.prev_buttons = []

        # HEAD mode state. frame_yaw is the azimuth the control frame falls
        # back on when the heading is too close to vertical to have one of
        # its own - see control_frame.sync_yaw, which advances it every tick.
        self.frame_yaw = 0.0
        self.levelled = False                  # gravity lock, off by default
        self.heading_lock = HEADING_LOCK_NONE
        self.basis = kdl.Rotation()            # this tick's control frame
        # The frame HEAD translation uses: the camera's picture (the pretend
        # one on the gripper when there is none), or `basis` when levelled.
        # Tilt and turn use it too, except under a heading lock - see
        # _candidate_target_head.
        self.move_basis = kdl.Rotation()
        self.frame_origin = kdl.Vector()
        self.frame_label = None                # last label put on the wire
        # Joint vector a freshly taken heading lock is walking to, or None.
        # See _set_heading_lock and _tick_lock_acquire.
        self.lock_goal = None
        # Whether trimming the lock with nothing held has stopped getting
        # anywhere, so it is no longer tried until something moves the arm or
        # the lock changes. See _tick_head.
        self.lock_trim_stuck = False
        # Whether the enclosure is enforced at all. See _set_enclosure.
        self.enclosure_on = bool(
            self.get_parameter('enforce_enclosure').value)
        # Whether the enclosure refused the last move that was asked for,
        # and whether it touched the attempt being tried right now. See
        # _set_blocked for exactly what counts.
        self.blocked = False
        self.guard_fired = False
        # Whether that refusal was the self check's, the arm's own parts and
        # not the walls (true only while blocked is), and whether the last
        # _body_ok refused for the self check. See _set_blocked.
        self.blocked_by_self = False
        self.refused_by_self = False
        # How far over its per-tick ceiling the worst joint was in the last
        # solve, or None if speed was not why it failed. Set by _solve, read
        # by _run_ik_ladder. See VELOCITY_RESCALE_MARGIN.
        self.overspeed = None
        # The step fraction the ladder last accepted, and on which tick, for
        # SCALE_RECOVERY_PER_TICK. tick_count counts every _tick.
        self.tick_count = 0
        self.ladder_scale = 1.0
        self.ladder_tick = None

        self.mode = MODE_CARTESIAN
        # Which of the two DRIVING modes to come back to. JOINT_EDIT and HOME
        # are somewhere you go and return from - an untangle, a trip home -
        # and they used to dump you in CARTESIAN however you got there, so
        # pressing h in HEAD mode silently changed which axes your keys meant.
        self.base_mode = MODE_CARTESIAN
        self.selected = 0            # index into joint_names, for AXIS_JOINT_JOG
        self.jog_goal = {}           # joint index -> absolute target, rad
        self.home_planner = None     # home_route.plan_home generator, while planning
        self.home_path = None        # waypoints still to reach, once planned
        self.home_valid = None       # the walls rule the path was planned with
        self.home_plan_ticks = 0
        # HOME's lifts (home_route): the whole frame, and the position alone
        # where the tool has to tilt. Attributes, not temporaries: PyKDL
        # keeps a solver's chain by reference.
        self.home_hold_ik_solver = kdl.ChainIkSolverPos_LMA(
            self.chain, np.array([1.0, 1.0, 1.0, 1.0, 1.0, 1.0]), ik_eps)
        self.home_free_ik_solver = kdl.ChainIkSolverPos_LMA(
            self.chain, np.array([1.0, 1.0, 1.0, 0.0, 0.0, 0.0]), ik_eps)
        self.park_descending = False  # PARK: HOME leg done, on the way down
        # PARK's way down from HOME (_tick_park): the planner while it plans,
        # the waypoints still to reach, and the walls rule they were planned
        # with (None on the straight line, which runs unguarded).
        self.park_planner = None
        self.park_path = None
        self.park_valid = None
        # PARK's first step (_rest_tool): the live ticks spent on it, whether
        # gripper_teleop has said the jaws are closed, and whether it is done.
        self.park_rest_ticks = 0
        self.park_jaws_closed = False
        self.park_tool_rested = False
        # SCAN (D-054): every pose it stops at, as (q, hold), the next one's
        # index, where it is with that one (SCAN_CHOOSING...), ticks spent
        # there, the search for its joint 6 (_scan_search), and the planner
        # and waypoints of the way to the first.
        self.scan_stops = []
        self.scan_index = 0
        self.scan_phase = None
        self.scan_ticks = 0
        self.scan_search = None
        self.scan_planner = None
        self.scan_path = None
        self.scan_valid = None

        # Assisted mode (D-053): the station's plan, the leg being travelled
        # and the planner making the next one, and the things on /objects it
        # is all planned against. See assist.py.
        self.assist = assist.Sequencer()
        self.assist_leg = None
        self.assist_planning = None
        self.assist_phase = assist.PHASE_IDLE
        self.assist_message = 'no waypoints yet'
        self.assist_paused = False
        self.things = {}
        # What only a fixed camera has placed, from /objects/vicinity (D-075):
        # a step to such a thing looks for it first (assist.Look), and this
        # is never planned to otherwise.
        self.rough_things = {}
        self.assist_look = None
        self._assist_published = None
        self._assist_replanned = None      # monotonic time of the last follow
        # Where the last leg's planning began: forward re-plans a leg the
        # arm has left, or a blocked step, only once the arm has moved.
        self._assist_planned_from = None
        # Arriving stops the arm: forward and back along the tool begin only
        # once the stick has been let go (2026-11-11, s17).
        self.assist_wait_release = False
        # How far above the held thing's centre the jaws closed, m: noted at a
        # PICK UP's confirm, so its PUT DOWN sets it down, not into what is under
        # it (the guard stops the jaws short of a block's centre).
        self.assist_grip = 0.0
        # Full weight on orientation: a leg points the tool straight down,
        # and the planner refuses an answer more than POINTING_TOL off.
        self.assist_ik_solver = kdl.ChainIkSolverPos_LMA(
            self.chain, np.array([1.0, 1.0, 1.0, 1.0, 1.0, 1.0]), ik_eps)
        self.assist_planner = assist.LegPlanner(
            fk=self._fk, ik=self._assist_ik, violation=self._assist_violation,
            joint_plan=lambda a, b, valid: plan_joint_path(
                a, b, self.limits, valid, random.Random(0)),
            ceiling=None, skin=BODY_SKIN, tolerance=BODY_TOLERANCE,
            limits=self.base_limits, seeds=[q for q in (self.home_q,) if q])

        self.traj_pub = self.create_publisher(
            JointTrajectory, '/arm_trajectory_controller/joint_trajectory', 10)
        # Best-effort, shallow queue. Reliable QoS is wrong for teleop: over a
        # lossy link it RETRANSMITS, so a dropped command arrives late instead
        # of not at all, and the arm acts on stale input. For both of these
        # topics the newest sample is the only one worth having.
        self.create_subscription(Joy, '/joy', self._on_joy,
                                 qos_profile_sensor_data)
        self.create_subscription(JointState, '/joint_states',
                                 self._on_joint_states, qos_profile_sensor_data)
        # Ring drags from joint_edit_markers. Sensor-data QoS for the same
        # reason as /joy: the newest displacement is the only one worth
        # having, and a retransmitted stale one is worse than a dropped one.
        self.create_subscription(JointJog, '/joint_jog', self._on_joint_jog,
                                 qos_profile_sensor_data)
        # A selection REQUEST from the marker node. This node is the
        # authority on what is selected and publishes the answer below;
        # keeping request and state on separate topics is what stops the
        # two ends from fighting over it.
        self.create_subscription(String, '/arm_teleop/select_joint',
                                 self._on_select_joint, 10)

        # Absolute SET topics, for the operator station's control panel
        # (docs/station-contracts.md section 4). These sit alongside the
        # /joy toggles rather than replacing them: an on-screen switch knows
        # which way it wants to be, whereas a button only knows "the other
        # way", and the two disagree the moment either misses an edge.
        #
        # Reliable and queued, unlike /joy: these are individual decisions,
        # not a stream where only the newest sample matters, and dropping
        # "halt on" is not something to be relaxed about.
        #
        # Every one of them calls the same private setter the button handler
        # calls, so the toggles keep working unchanged and there is only one
        # place per piece of state where anything actually happens.
        self.create_subscription(String, '/arm_teleop/set_mode',
                                 self._on_set_mode, 10)
        self.create_subscription(String, '/arm_teleop/set_heading_lock',
                                 self._on_set_heading_lock, 10)
        self.create_subscription(Bool, '/arm_teleop/set_gravity_lock',
                                 self._on_set_gravity_lock, 10)
        self.create_subscription(Bool, '/arm_teleop/set_enclosure',
                                 self._on_set_enclosure, 10)
        self.create_subscription(Bool, '/arm_teleop/set_halted',
                                 self._on_set_halted, 10)
        self.create_subscription(String, '/arm_teleop/set_speed',
                                 self._on_set_speed, 10)
        # SET REST POSE (D-035): a request, never latched - replayed to a
        # restarted node it would make wherever the arm then is the park pose.
        self.create_subscription(Empty, '/arm_teleop/set_park',
                                 self._on_set_park, 10)
        # SET HOME (D-044): the same, for HOME's pose.
        self.create_subscription(Empty, '/arm_teleop/set_home',
                                 self._on_set_home, 10)
        # gripper_teleop's answer to PARK's TOOL_REST_TOPIC: the jaws are
        # closed. Volatile, as the request is.
        self.create_subscription(Empty, TOOL_RESTED_TOPIC,
                                 self._on_tool_rested, 10)
        # Hard contact (D-036). VOLATILE, though the bridge latches it: a
        # restarted node must not act on a HARD from before it started, and
        # command a hold pose the arm may long since have left.
        self.create_subscription(ArmContact, '/arm/contact',
                                 self._on_contact, 10)

        # Mode and selection are state, not events: transient-local so RViz,
        # the marker node, or a shell that starts late still learns what is
        # going on without waiting for the next change.
        latched = QoSProfile(depth=1,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.mode_pub = self.create_publisher(String, '/arm_teleop/mode',
                                              latched)
        self.selected_pub = self.create_publisher(
            String, '/arm_teleop/selected_joint', latched)
        # The control-frame triad. Latched for the same reason: it is state,
        # and RViz is routinely started after this node. Only republished
        # when the LABEL changes - the arrows are constant geometry anchored
        # in a TF frame, so the broadcast below is what makes them move.
        self.frame_marker_pub = self.create_publisher(
            MarkerArray, '/arm_teleop/control_frame', latched)
        # Whether the workspace bounds are being enforced. Latched state,
        # like mode and selection, so the wall display picks it up whenever
        # it connects rather than only if it was listening at the toggle.
        self.enclosure_pub = self.create_publisher(
            Bool, '/arm_teleop/enclosure', latched)
        # Whether halt is latched on. gripper_teleop obeys it: halt has to
        # stop EVERYTHING, and this node is the one authority on it. A second
        # node keeping its own toggle off the same button would fall out of
        # step the first time either of them missed a best-effort press.
        self.halted_pub = self.create_publisher(
            Bool, '/arm_teleop/halted', latched)
        # Whether a HARD contact stops the arm (D-066, amended 2026-11-11).
        # The station's Options set it, LATCHED as the station sends it, so
        # a node started after the station - every SWITCH TO REAL ARM - still
        # has the grown-up's choice; with no station it stays on. Its state
        # is latched too, for the supervisor's words on a HARD.
        self.create_subscription(Bool, '/arm_teleop/set_contact_stop',
                                 self._on_set_contact_stop, latched)
        self.contact_stop_pub = self.create_publisher(
            Bool, '/arm_teleop/contact_stop', latched)
        # The door (D-061, amended 2026-11-30): its state from
        # flashlight_driver, and the station's DOOR SENSOR OFF, both LATCHED
        # as they are sent, so every SWITCH TO REAL ARM's new teleop has them.
        # Whether the door holds the arm, latched too, for gripper_teleop and
        # the station's MISSION LOG.
        self.create_subscription(String, DOOR_STATE_TOPIC,
                                 self._on_door_state, latched)
        self.create_subscription(Bool, DOOR_SET_TOPIC,
                                 self._on_set_door_stop, latched)
        self.door_stop_pub = self.create_publisher(
            Bool, DOOR_STOP_TOPIC, latched)
        self.door_frozen_pub = self.create_publisher(
            Bool, DOOR_FROZEN_TOPIC, latched)
        # Whether the enclosure guard refused the last move. Latched state
        # for the operator station, whose log strip is the only place a
        # child can learn the arm stopped at an invisible wall rather than
        # broke. The guard's reasons otherwise go only to this node's log.
        self.blocked_pub = self.create_publisher(
            Bool, '/arm_teleop/blocked', latched)
        # Whether what refused it was the self check, the arm's own parts
        # (LinkHull.check_self), and not the walls. Without it the station
        # told every hold as the invisible wall, and the operator, watching
        # the arm nowhere near one, said so (2026-12-04).
        self.blocked_self_pub = self.create_publisher(
            Bool, '/arm_teleop/blocked_by_self', latched)
        # The heading lock in force: 'none', 'ground-parallel' or
        # 'ground-facing', the same words /arm_teleop/set_heading_lock takes.
        # Latched state, so the station can light its lock buttons from the
        # arm rather than from a click. That matters more here than for any
        # other switch, because the lock also releases ITSELF - a pose that
        # cannot reach it drops it, and so does leaving HEAD.
        self.heading_lock_pub = self.create_publisher(
            String, '/arm_teleop/heading_lock', latched)
        # The speed level in force: 'slow', 'normal', 'fast' or 'fastest', the words
        # /arm_teleop/set_speed takes. Latched state, so the station lights
        # its speed row from the arm, never from its own click.
        self.speed_pub = self.create_publisher(
            String, '/arm_teleop/speed', latched)
        # The park pose in force, by joint name: empty when there is none,
        # which is mock and Gazebo. Latched state, so the station offers GO
        # TO REST POSE only where PARK has somewhere to go (D-035).
        self.park_pub = self.create_publisher(
            JointState, '/arm_teleop/park', latched)
        # What SET REST POSE came to, one of PARK_RESULTS. An answer, not
        # state: volatile, so a late listener is never told an old one.
        self.park_result_pub = self.create_publisher(
            String, '/arm_teleop/park_result', 10)
        # PARK's request that the fitted tool be put to rest (_rest_tool).
        self.tool_rest_pub = self.create_publisher(Empty, TOOL_REST_TOPIC, 10)
        # What SET HOME came to, one of HOME_RESULTS, the same way (D-044).
        self.home_result_pub = self.create_publisher(
            String, '/arm_teleop/home_result', 10)
        # How far a SCAN has got, 0 to 1: the share of its stops scanned
        # (D-054). Latched state, for the station's STOP SCAN button.
        self.scan_progress_pub = self.create_publisher(
            Float32, '/arm_teleop/scan/progress', latched)
        # What a press of SCAN came to, one of SCAN_RESULTS: an answer, not
        # state, so volatile, as home_result is.
        self.scan_result_pub = self.create_publisher(
            String, '/arm_teleop/scan_result', 10)
        # Assisted mode (D-053). The plan is the station's, latched, so a node
        # started after it still has it; the state is this node's, latched as
        # mode is. The gripper's open/close is a decision each time: volatile.
        self.create_subscription(AssistPlan, '/arm_teleop/assist/plan',
                                 self._on_assist_plan, latched)
        self.create_subscription(SceneObjects, '/objects', self._on_objects, 1)
        self.create_subscription(SceneObjects, '/objects/vicinity', self._on_vicinity, 1)
        self.assist_state_pub = self.create_publisher(
            AssistState, '/arm_teleop/assist/state', latched)
        self.gripper_command_pub = self.create_publisher(
            String, assist.GRIPPER_COMMAND_TOPIC, 10)
        self.tf_broadcaster = TransformBroadcaster(self)

        self.dt = 1.0 / TICK_RATE_HZ
        self.create_timer(self.dt, self._tick)

        self.get_logger().info(
            f'cartesian_teleop: {base} -> {tip}, {self.n} joints '
            f'{self.joint_names}, {TICK_RATE_HZ:.0f} Hz, '
            f'{self.linear_scale} m/s / {self.angular_scale} rad/s full scale '
            'at normal speed, '
            f'orientation_weight={w} ik_eps={ik_eps:g} '
            f'(+{len(ORIENTATION_RELAXATION)} relaxation rungs), '
            f'seeding={"closed-loop" if self.closed_loop else "open-loop"}. '
            'Waiting for /joint_states to seed the target pose.')

        # Set directly rather than through _set_mode: there is no q_cmd to
        # re-seed a target from yet, and the first /joint_states does that
        # for whichever mode we are in.
        wanted = self.get_parameter('default_mode').value
        if wanted not in (MODE_CARTESIAN, MODE_HEAD):
            raise RuntimeError(
                f"default_mode must be '{MODE_CARTESIAN}' or '{MODE_HEAD}', "
                f"not '{wanted}' - JOINT_EDIT and HOME are transient modes "
                'reached by a button, not places to start')
        if wanted == MODE_CARTESIAN and not self.fly_the_hand:
            raise RuntimeError(
                f"default_mode is '{MODE_CARTESIAN}', but fly_the_hand is "
                f"false, which refuses that mode - start in '{MODE_HEAD}' "
                '(D-041)')
        self.enclosure_pub.publish(Bool(data=self.enclosure_on))
        self.halted_pub.publish(Bool(data=self.halted))
        self.contact_stop_pub.publish(Bool(data=self.contact_stop))
        self.door_stop_pub.publish(Bool(data=self.door_stop))
        self.blocked_pub.publish(Bool(data=self.blocked))
        self.blocked_self_pub.publish(Bool(data=self.blocked_by_self))
        self._publish_heading_lock()
        self._publish_park()
        self._set_speed(SPEED_NORMAL)
        self.mode = self.base_mode = wanted
        # Held from the start where the door counts, until the board says it
        # is shut; said either way, over whatever an earlier teleop latched.
        self._update_door(first=True)
        if self.mode == MODE_HEAD:
            self.get_logger().info(
                'starting in HEAD mode: the translation keys move the end '
                'effector along the axes of the control frame drawn in RViz, '
                'not along the base axes.')
        self._publish_state()
        self._publish_assist_state(force=True)

    # ---- helpers ----------------------------------------------------------

    def _to_jnt(self, q):
        a = kdl.JntArray(self.n)
        for i, v in enumerate(q):
            a[i] = v
        return a

    def _fk(self, q):
        f = kdl.Frame()
        self.fk_solver.JntToCart(self._to_jnt(q), f)
        return f

    # ---- callbacks --------------------------------------------------------

    def _on_joy(self, msg: Joy):
        axes = list(msg.axes) + [0.0] * max(0, NUM_AXES - len(msg.axes))
        self.axes = axes[:NUM_AXES]
        self.last_joy_time = self.get_clock().now()

        if self._pressed(msg, BUTTON_HALT):
            self._set_halted(not self.halted)
        if self._pressed(msg, BUTTON_JOINT_EDIT):
            self._set_mode(self.base_mode if self.mode == MODE_JOINT_EDIT
                           else MODE_JOINT_EDIT)
        if self._pressed(msg, BUTTON_GO_HOME):
            # A second press cancels rather than restarting, so the same key
            # that sends the arm home also stops it going there.
            self._set_mode(self.base_mode if self.mode == MODE_HOME
                           else MODE_HOME)
        if self._pressed(msg, BUTTON_PARK):
            # Same shape as HOME: a second press cancels.
            if self.mode == MODE_PARK:
                self._set_mode(self.base_mode)
            elif not self.park_q:
                self.get_logger().warn(
                    'PARK: no park_positions are set for this arm, so there '
                    'is nowhere to park. Nothing moved.')
            else:
                self._set_mode(MODE_PARK)
        if self._pressed(msg, BUTTON_JOINT_PREV):
            self._select((self.selected - 1) % self.n)
        if self._pressed(msg, BUTTON_JOINT_NEXT):
            self._select((self.selected + 1) % self.n)
        if self._pressed(msg, BUTTON_HEAD_MODE):
            self._set_mode(MODE_CARTESIAN if self.mode == MODE_HEAD
                           else MODE_HEAD)
        if self._pressed(msg, BUTTON_GRAVITY_LOCK):
            self._set_gravity_lock(not self.levelled)
        if self._pressed(msg, BUTTON_ENCLOSURE):
            self._set_enclosure(not self.enclosure_on)
        if self._pressed(msg, BUTTON_LOCK_HORIZONTAL):
            self._set_heading_lock(HEADING_LOCK_HORIZONTAL)
        if self._pressed(msg, BUTTON_LOCK_DOWN):
            self._set_heading_lock(HEADING_LOCK_DOWN)
        if self._pressed(msg, BUTTON_LOCK_FREE):
            self._set_heading_lock(HEADING_LOCK_NONE)
        if self._pressed(msg, BUTTON_SPEED_SLOW):
            self._set_speed(SPEED_SLOW)
        if self._pressed(msg, BUTTON_SPEED_NORMAL):
            self._set_speed(SPEED_NORMAL)
        if self._pressed(msg, BUTTON_SPEED_FAST):
            self._set_speed(SPEED_FAST)
        if self._pressed(msg, BUTTON_SPEED_FASTEST):
            self._set_speed(SPEED_FASTEST)
        if self._pressed(msg, BUTTON_ASSIST_TOGGLE):
            self._toggle_assist()
        if self._pressed(msg, BUTTON_ASSIST_CONFIRM):
            self._assist_confirm()
        if self._pressed(msg, BUTTON_ASSIST_PREV):
            self._assist_step(-1)
        if self._pressed(msg, BUTTON_ASSIST_NEXT):
            self._assist_step(+1)
        if self._pressed(msg, BUTTON_ASSIST_LOOK):
            self._assist_look_around()
        if self._pressed(msg, BUTTON_LIDAR_SCAN):
            # HOME's shape: a second press stops it.
            if self.mode == MODE_SCAN:
                self._set_mode(self.base_mode)
            else:
                self._start_scan()

        self.prev_buttons = list(msg.buttons)

    def _pressed(self, msg, index):
        """
        Rising edge on one button, tolerating a device with fewer of them.

        The out-of-range default of 0 is what makes appending to the button
        contract backward-compatible: a driver that only sends the original
        seven reports "not pressed" for everything past halt, forever, which
        is exactly right.
        """
        now = msg.buttons[index] if len(msg.buttons) > index else 0
        was = (self.prev_buttons[index]
               if len(self.prev_buttons) > index else 0)
        return bool(now and not was)

    def _on_joint_jog(self, msg: JointJog):
        """
        Ring drags from RViz, turned into absolute per-joint goals.

        A displacement is read as relative to the joint's MEASURED position
        at arrival - "move it this far from where it is" - and converted to
        an absolute goal right here, once. _tick_joint_edit then walks q_cmd
        toward that goal and retires it on arrival.

        The obvious alternative - add the displacement to q_cmd every tick
        it stays fresh - is wrong, and was measured wrong: it treats a
        position error as a rate, so a single 0.35 rad drag was re-applied
        on every 50 Hz tick until the sender noticed the arm had arrived,
        and landed at 0.56. A goal cannot be double-counted: re-sending the
        same drag re-derives the same goal.

        Measured rather than commanded position is the anchor because it is
        what the sender computed the displacement against - the marker node
        only ever sees /joint_states - so the two cancel and the goal lands
        on the angle the operator dropped the ring at. (To within one
        /joint_states sample of motion if the joint is moving when the last
        drag event is sent - ~0.01 rad at full speed. Nobody aims a hand drag
        that finely, and the ring gives no visual reference to see it by.)

        A goal is NOT subject to the /joy staleness rule. Staleness exists
        so a dead input cannot latch a RATE and run the arm away; a goal is
        a finite, limit-clamped angle and cannot run anywhere. Requiring it
        to stay fresh is what forced the marker node to re-send at 30 Hz
        until the joint arrived - and a joint the enclosure guard would not
        let arrive never did, so the re-sending never stopped and the stale
        goal blocked every other input. See _tick_joint_edit for when a goal
        is dropped instead.

        Only accepted IN JOINT_EDIT. The ring is only drawn in that mode, so
        a drag arriving in any other is a message that was already in
        flight when the mode changed. This used to switch the mode INTO
        joint edit instead, and so dragged the operator straight back in
        97 ms after they pressed TAB to leave.
        """
        if self.q_cmd is None or self.mode != MODE_JOINT_EDIT:
            return
        anchor = self.q_meas if self.q_meas is not None else self.q_cmd
        for name, d in zip(msg.joint_names, msg.displacements):
            if name not in self.joint_names:
                self.get_logger().warn(
                    f"ignoring /joint_jog for '{name}': not in this chain "
                    f'{self.joint_names}', throttle_duration_sec=5.0)
                continue
            i = self.joint_names.index(name)
            lo, hi = self.limits[i]
            self.jog_goal[i] = min(max(anchor[i] + float(d), lo), hi)

    def _on_select_joint(self, msg: String):
        """Handle a joint clicked in RViz. Advisory - this node decides."""
        if msg.data not in self.joint_names:
            self.get_logger().warn(
                f"ignoring selection of '{msg.data}': not in this chain "
                f'{self.joint_names}')
            return
        self._select(self.joint_names.index(msg.data))

    def _select(self, index):
        """Point the jog axis and the RViz ring at one joint."""
        if index != self.selected:
            # A drag belongs to the ring it was made on, which just moved.
            self.jog_goal.clear()
        self.selected = index
        if self.mode != MODE_JOINT_EDIT:
            self._set_mode(MODE_JOINT_EDIT)   # publishes state itself
        else:
            self._publish_state()
        self.get_logger().info(f'editing {self.joint_names[index]}')

    def _publish_state(self):
        """Announce mode and selection. Latched, so late joiners get them."""
        self.mode_pub.publish(String(data=self.mode))
        self.selected_pub.publish(String(data=self.joint_names[self.selected]))

    # ---- absolute set topics ---------------------------------------------

    def _on_set_mode(self, msg):
        """
        Set the mode outright. An unknown value is ignored with a warning.

        Ignoring rather than raising is deliberate: this topic is reachable
        by anything on the network, and a typo in a shell must not take down
        the node that is holding the arm up.
        """
        wanted = msg.data.strip().upper()
        if wanted not in (MODE_CARTESIAN, MODE_HEAD, MODE_JOINT_EDIT, MODE_HOME, MODE_ASSIST):
            self.get_logger().warn(
                f'set_mode: ignoring unknown mode {msg.data!r}. Known modes '
                f'are {MODE_CARTESIAN}, {MODE_HEAD}, {MODE_JOINT_EDIT}, '
                f'{MODE_HOME} and {MODE_ASSIST}.')
            return
        if wanted == MODE_ASSIST and self.q_cmd is None:
            self.get_logger().warn("set_mode: assisted mode needs the arm's pose first")
            return
        self._set_mode(wanted)

    def _on_set_heading_lock(self, msg):
        """Set the heading lock outright. Unknown values ignored with a warning."""
        wanted = msg.data.strip().lower()
        if wanted not in (HEADING_LOCK_NONE, HEADING_LOCK_HORIZONTAL,
                          HEADING_LOCK_DOWN):
            self.get_logger().warn(
                f'set_heading_lock: ignoring unknown lock {msg.data!r}. Known '
                f'locks are {HEADING_LOCK_NONE!r}, '
                f'{HEADING_LOCK_HORIZONTAL!r} and {HEADING_LOCK_DOWN!r}.')
            return
        self._set_heading_lock(wanted)

    def _on_set_gravity_lock(self, msg):
        self._set_gravity_lock(bool(msg.data))

    def _on_set_enclosure(self, msg):
        if bool(msg.data) == self.enclosure_on:
            return          # idempotent: no relog, no republish
        self._set_enclosure(bool(msg.data))

    def _on_set_halted(self, msg):
        self._set_halted(bool(msg.data))

    def _on_set_contact_stop(self, msg):
        """
        Switch the stop on a HARD contact on or off (D-066, amended 2026-11-11).

        Off, a HARD is a notice like CONTACT: the station still shows it in
        red, and this node neither commands the hold nor halts. For if the
        detector turns out to stop the arm when nothing was hit. A HARD
        already in force when it is switched back on is not acted on; the
        next one is.
        """
        wanted = bool(msg.data)
        if wanted == self.contact_stop:
            return          # idempotent: no relog, no republish
        self.contact_stop = wanted
        self.contact_stop_pub.publish(Bool(data=wanted))
        if wanted:
            self.get_logger().info(
                'contact stop ON: a hard contact holds the arm and stops it.')
        else:
            self.get_logger().warn(
                'contact stop OFF (station Options): a hard contact is shown, '
                'and the arm is not stopped.')

    def _on_set_speed(self, msg):
        """Set the speed level outright. Unknown values ignored with a warning."""
        wanted = msg.data.strip().lower()
        if wanted not in SPEED_SHARES:
            self.get_logger().warn(
                f'set_speed: ignoring unknown speed {msg.data!r}. Known '
                f'speeds are {SPEED_SLOW!r}, {SPEED_NORMAL!r}, '
                f'{SPEED_FAST!r} and {SPEED_FASTEST!r}.')
            return
        self._set_speed(wanted)

    def _set_mode(self, mode):
        if mode == self.mode:
            return
        if self.door_frozen and mode in DOOR_CANCELS:
            # Entered now, it would set off on its own the moment the door
            # shut. The one door into every mode change, as below.
            self.get_logger().warn(
                f'{mode} refused: the enclosure door is not shut, so the arm '
                'is held still (D-061).')
            return
        if mode == MODE_CARTESIAN and not self.fly_the_hand:
            # The one door into every mode change, so refusing here covers
            # the toggle button and set_mode alike (D-041).
            self.get_logger().warn(
                f'{MODE_CARTESIAN} is switched off here (fly_the_hand is '
                f'false, D-041); staying in {self.mode}.')
            return
        previous, self.mode = self.mode, mode
        if mode in (MODE_CARTESIAN, MODE_HEAD):
            self.base_mode = mode

        if mode in (MODE_CARTESIAN, MODE_HEAD):
            # THE load-bearing line of this feature. self.target is a POSE,
            # and it went stale the moment a joint moved underneath it.
            # Resume without re-seeding and the first jog key snaps the arm
            # back to whatever it was aiming at before the edit - undoing
            # precisely the untangle the edit existed to perform.
            #
            # HEAD needs it for a second reason on top of that one: its whole
            # basis is derived from where the tool points, so arriving with a
            # stale target would aim the translation keys somewhere the head
            # is not looking.
            self._reseed_target()
        elif previous in (MODE_CARTESIAN, MODE_HEAD) and self.closed_loop \
                and self.q_meas:
            # Start editing from where the arm actually IS rather than where
            # it was last told to be. Under closed_loop those differ by real
            # tracking lag, and an untangle wants the real pose - the
            # operator is looking at the robot, not at q_cmd.
            self.q_cmd = list(self.q_meas)

        # A pending drag belongs to the mode it was made in.
        self.jog_goal.clear()
        # Likewise a HOME plan: it was made from the pose HOME started in.
        # PARK's descent goes with it: it may only start from a HOME leg
        # that this same PARK completed.
        self.home_planner = self.home_path = self.home_valid = None
        self.park_descending = False
        self.park_planner = self.park_path = self.park_valid = None
        # And the tool's rest: every PARK asks again, from its first tick.
        self.park_rest_ticks = 0
        self.park_jaws_closed = False
        self.park_tool_rested = False
        # And a SCAN: _start_scan fills it in again after entering.
        self.scan_stops = []
        self.scan_phase = None
        self.scan_search = None
        self.scan_planner = self.scan_path = self.scan_valid = None
        # And a half-finished lock acquisition, which was solved from the
        # pose it was requested in.
        self.lock_goal = None
        # An assisted leg was planned from where the arm was when it began:
        # leaving drops it, and coming back plans it again from wherever the
        # operator has left the arm (D-053).
        if mode == MODE_ASSIST:
            self.assist_paused = False
            self._start_assist_leg()
        elif previous == MODE_ASSIST:
            self.assist_leg = self.assist_planning = None
            # Looking for a thing begins again at its rough place (D-075).
            self.assist_look = None
            self.assist_paused = bool(self.assist.plan) and not self.assist.done
            self._assist_set(assist.PHASE_IDLE,
                             'paused: the arm is yours. Press assisted to go on')
        self._publish_state()
        self.get_logger().info(f'mode: {previous} -> {mode}')
        # A heading lock lives in HEAD (user, 2026-10-15). Every other mode
        # moves the head on purpose - HOME and PARK to their poses, JOINT_EDIT
        # a joint at a time - so a lock kept through one would light "Point
        # down" on the station over a head that is not, and coming back would
        # tip the head by itself. Free aim instead; the operator picks again.
        if previous == MODE_HEAD and self.heading_lock != HEADING_LOCK_NONE:
            self.get_logger().info(
                f'leaving {MODE_HEAD} lets go of the {self.heading_lock} '
                'heading lock - pick it again back in Point the head.')
            self._set_heading_lock(HEADING_LOCK_NONE)

    # ---- HEAD mode state --------------------------------------------------

    def _set_gravity_lock(self, levelled):
        """Level the control frame against gravity, or let it tilt again."""
        self.levelled = bool(levelled)
        self.get_logger().info(
            'gravity lock ON: forward is the heading flattened to horizontal, '
            'and up and down are true world up and down.' if self.levelled
            else 'gravity lock OFF: forward is exactly where the head is '
                 'looking, tilt included.')

    def _on_door_state(self, msg):
        """Take the board's word on the door: OPEN, CLOSED or UNKNOWN (D-061)."""
        self.door_state = str(msg.data)
        self._update_door()

    def _on_set_door_stop(self, msg):
        """
        Use the door sensor or not (DOOR SENSOR OFF, D-061, amended 2026-11-30).

        Off is for a broken sensor: the real arm then moves with the door
        open, as the screen arm always does. Idempotent, as the contact
        stop's is.
        """
        wanted = bool(msg.data)
        if wanted == self.door_stop:
            return
        self.door_stop = wanted
        self.door_stop_pub.publish(Bool(data=wanted))
        if wanted:
            self.get_logger().info(
                'door sensor ON: the arm is held still while the door is not shut.')
        else:
            self.get_logger().warn(
                'door sensor OFF (station Options): the arm moves with the door open.')
        self._update_door()

    def _update_door(self, first=False):
        """
        Hold the arm while the door is not shut, and let it go once it is.

        Not shut is anything but CLOSED: OPEN, UNKNOWN (the board silent,
        or still starting after TURN ARM ON) and nothing heard yet (the
        user, 2026-11-30). Holding stops publishing, as a halt does, and
        drops whatever would carry on with no stick held: a drag, HOME,
        PARK or a SCAN. Letting go moves nothing: the arm goes on only when
        it is driven again.
        """
        frozen = bool(self.door_freeze and self.door_stop
                      and self.door_state != DOOR_CLOSED)
        if frozen == self.door_frozen and not first:
            return
        self.door_frozen = frozen
        self.door_frozen_pub.publish(Bool(data=frozen))
        if frozen:
            self.jog_goal.clear()
            if self.mode in DOOR_CANCELS:
                was = self.mode
                self._set_mode(self.base_mode)
                self.get_logger().warn(f'{was} cancelled by the door.')
            self.get_logger().warn(
                f'DOOR {self.door_state or "not yet heard"}: the arm is held '
                'still until the door is shut (D-061).')
        elif not first:
            self.get_logger().info('the door no longer holds the arm: it can move.')

    def _on_contact(self, msg):
        """
        On a HARD contact, hold the arm where it is and stop until STOP.

        The operator's rule (D-036): a contact is only a notice, because
        picking things up is meant to touch them, but a hard one stops the
        arm until STOP is pressed again. Stopping alone would leave the last
        command in force - a goal already inside whatever was hit - and the
        servos pushing on it for as long as the halt lasts. So the pose the
        hardware measured is commanded first, which asks the servos for
        nothing, as _yield_if_diverged does for a stalled arm; then the halt.
        Once STOP is pressed again everything carries on from there.

        Acts once per HARD, on the change into it. Not in PARK, whose last
        stretch lays the arm on the table on purpose. Not while the station's
        Options have switched the stop off (_on_set_contact_stop).
        """
        hard = msg.level == CONTACT_HARD
        was_hard, self.contact_hard = self.contact_hard, hard
        if not hard or was_hard:
            return
        if not self.contact_stop:
            self.get_logger().warn(
                f'hard contact on {msg.joint or "a joint"} ({msg.why}) - the '
                'contact stop is switched off in the station Options, so '
                'the arm is not stopped.')
            return
        if self.mode == MODE_PARK:
            self.get_logger().warn(
                f'hard contact on {msg.joint or "a joint"} during PARK - '
                'the rest pose meets the table, so PARK carries on.')
            return
        hold = dict(zip(msg.hold_name, msg.hold_position))
        jump = None
        if all(name in hold for name in self.joint_names) \
                and self.q_cmd is not None:
            jump = max(abs(float(hold[name]) - q)
                       for name, q in zip(self.joint_names, self.q_cmd))
        if (jump is not None and jump > CONTACT_HOLD_MAX_JUMP
                and msg.why != CONTACT_REST):
            self.get_logger().error(
                f'hard contact: its hold pose is {math.degrees(jump):.0f} deg '
                'from the command, too far to be where the arm is - not '
                'commanded. Stopping where the command is.')
        elif jump is not None:
            self.q_cmd = [float(hold[name]) for name in self.joint_names]
            self._reseed_target()
            self.jog_goal.clear()
            if self.mode in (MODE_HOME, MODE_SCAN):
                self._set_mode(self.base_mode)
            self._publish(self.q_cmd)
        else:
            self.get_logger().error(
                'hard contact came without a pose for every joint; stopping '
                'without moving the command.')
        self._set_halted(True)
        self.get_logger().error(
            f'HARD CONTACT on {msg.joint or "a joint"} ({msg.why}) - the arm '
            'is stopped. Press STOP to go on.')

    def _set_halted(self, halted):
        """
        Latch the halt on or off.

        The button and /arm_teleop/set_halted both arrive here, so the two
        can never disagree about the state.

        Idempotent: re-sending the value it already has republishes nothing
        and clears no drag, which is what makes the absolute-set topic safe
        for a GUI to send on a timer.
        """
        halted = bool(halted)
        if halted == self.halted:
            return
        self.halted = halted
        self.halted_pub.publish(Bool(data=self.halted))
        # A drag pending at the moment of a halt must not resume the
        # instant the halt is released.
        self.jog_goal.clear()
        self.get_logger().warn(
            'HALTED - press again to resume' if self.halted else 'resuming')

    def _set_speed(self, level):
        """
        Put every way this node moves the arm at one speed level.

        Inputs and ceiling together, in every mode: the stick and slider
        scales, the joint-jog and aim scales, and the per-joint step ceiling
        that HOME, lock acquisition, ring drags and the IK ladder all step
        by. The inputs alone would leave FAST no faster wherever a joint's
        ceiling is what sets the speed, which is nearly everywhere, and SLOW
        no slower there either (SPEED_SHARES).

        Idempotent, like the other setters: the level it already has
        republishes nothing.
        """
        if level == self.speed:
            return
        share = SPEED_SHARES[level]
        ratio = share / SPEED_SHARES[SPEED_NORMAL]
        (self.linear_scale, self.angular_scale, self.joint_jog_scale,
         self.head_jog_scale) = [s * ratio for s in self.normal_scales]
        self.max_step = [s * share for s in self.full_step]
        previous, self.speed = self.speed, level
        self.speed_pub.publish(String(data=level))
        if previous is not None:
            self.get_logger().info(
                f'speed: {previous} -> {level}, joints at most '
                f'{np.degrees(max(self.max_step)) * TICK_RATE_HZ:.1f} deg/s')

    def _set_enclosure(self, enforced):
        """
        Turn the enclosure bounds on or off for every mode at once.

        Both boxes go together, which is what the operator asked for: the
        EE box is what actually caps reach, but leaving the body box on
        would still hold every link 20 mm off the floor and inside the wall
        planes, so half a release is not the "extend the arm fully" this
        exists for.

        Loud on the way off and quiet on the way back, because the dangerous
        direction is only one of them. Note what this does NOT do: in Gazebo
        the walls are real geometry, so turning the soft limit off lets the
        arm drive into them and be shoved around by the contact - which is
        the failure this guard was added for in the first place.
        """
        self.enclosure_on = bool(enforced)
        # Tell the display. Walls that stay drawn after the guard is off are
        # worse than no walls: the arm then stops somewhere near them for an
        # unrelated reason - running out of reach, usually - and it reads as
        # the toggle simply not working, which is exactly how it was
        # reported.
        self.enclosure_pub.publish(Bool(data=self.enclosure_on))
        if self.enclosure_on:
            self.get_logger().info(
                'enclosure ON - the arm is held inside the workspace box '
                'again. It may already be outside it, in which case every '
                'move that does not make things worse is still allowed.')
        else:
            # Nothing is guarding any more, so nothing can be refusing.
            self._set_blocked(False)
            self.get_logger().warn(
                'enclosure OFF - nothing is stopping the arm leaving the '
                'workspace box or putting a link in the floor. In the sim '
                'the walls are still solid and will shove it. Press b again '
                'to put the guard back.')

    def _set_blocked(self, blocked, by_self=False):
        """
        Record whether the enclosure refused the move just asked for.

        `by_self`: the self check refused it (LinkHull.check_self), the
        arm's own parts and not the walls. It goes out on
        /arm_teleop/blocked_by_self, before blocked, so the station can say
        which. The guard's callers pass refused_by_self, which _body_ok
        leaves; a planner that found no way at all cannot say which test
        stopped it, and leaves it false, as the walls.

        Called on ticks that COMMANDED something and never on idle ones:
        letting go of the key leaves the arm where the wall stopped it, so
        the answer stays true until a move gets through or the enclosure is
        switched off. A move the arm refuses
        for a reason of its own - a joint stop, running out of reach - sets
        it false, because the wall is not what stopped it.

        "Refused" includes a move the EE box clamp cut short. That is the
        common case: leaning on a key toward a wall puts the target ON the
        wall and IK then succeeds at it, so no rejection ever happens. A
        larger step the body guard turned away is NOT a refusal if a
        smaller one got through - that is the arm slowing into the wall,
        and it is still moving.

        Published only on change. It is latched state, and at the tick
        rate a republish every tick would just be noise to filter.
        """
        blocked = bool(blocked)
        by_self = blocked and bool(by_self)
        if by_self != self.blocked_by_self:
            self.blocked_by_self = by_self
            self.blocked_self_pub.publish(Bool(data=by_self))
        if blocked == self.blocked:
            return
        self.blocked = blocked
        self.blocked_pub.publish(Bool(data=blocked))

    def _set_heading_lock(self, lock):
        """
        Hold the heading at a fixed elevation, or release it.

        Worth being plain about the price, which is measured and on file in
        arm_teleop_README.md: a heading lock is for a PREDICTABLE gripper
        attitude, not for reach. Pinning the heading costs roughly a quarter
        of the summed jog range, because it spends the wrist travel the
        relaxation ladder would otherwise have had to trade away at a wall.
        """
        if lock == self.heading_lock:
            return
        if lock != HEADING_LOCK_NONE and self.mode != MODE_HEAD:
            # Refused rather than remembered (2026-10-15; it used to be kept
            # for later). A lock lives in HEAD and is let go on the way out
            # (_set_mode), so one remembered from another mode would light
            # "Point down" on the station over a head that is not.
            self.get_logger().warn(
                f'heading locks only apply in {MODE_HEAD} mode - ignoring '
                f'the {lock} heading lock. Ask again in Point the head.')
            return
        if lock != HEADING_LOCK_NONE and self.q_cmd is None:
            # Refused for the same reason: nothing can be solved without a
            # pose.
            self.get_logger().warn(
                f'no /joint_states yet - ignoring the {lock} heading lock. '
                'Ask again once the arm has reported where it is.')
            return
        self.heading_lock = lock
        self.lock_goal = None
        self.lock_trim_stuck = False
        self._publish_heading_lock()
        if lock == HEADING_LOCK_NONE:
            self.get_logger().info('heading lock released')
            return

        # Plan the joints that reach this elevation, ONCE, here, with a
        # clear path to them. _tick_lock_acquire then walks there.
        goal, why = self._plan_lock(HEADING_LOCK_ELEVATION[lock])
        if goal is None:
            self.get_logger().warn(
                f'cannot take the {lock} heading lock from this pose: {why}. '
                'Nothing moved. Move the arm somewhere with more room and '
                'try again.')
            self.heading_lock = HEADING_LOCK_NONE
            self._publish_heading_lock()
            return
        self.lock_goal = goal
        turns = ', '.join(
            f'{name} {g - q:+.2f}'
            for name, g, q in zip(self.joint_names, goal, self.q_cmd)
            if abs(g - q) > 1e-3)
        self.get_logger().info(
            f'heading lock: {lock}. Taking it by turning {turns} rad; hands '
            'off until it arrives.' if turns else
            f'heading lock: {lock}. The head is already there.')

    def _plan_lock(self, elevation):
        """
        Joints that put the heading at `elevation` by a clear path: (q, None).

        Or (None, why). Two goals, and the first whose straight joint-space
        walk stays inside the enclosure wins:

        1. The aim joints alone (control_frame.aim_joints_for_lock): the
           smallest move, and the measured choice wherever it fits. See that
           function for why it is a joint move rather than an IK slew.
        2. The whole arm, the tool tip settling nearby (_whole_arm_goal).
           Added 2026-10-15: with the flexible gripper in the station's
           enclosure, levelling the head on the wrist alone swings the
           gripper into a wall from BOTH homes - a finger 12.8 mm through
           the ceiling from the screen arm's start pose (the walk stopped at
           -3.5 deg and let go), and through the +x wall from the real arm's
           HOME after 4 deg. Stay upright was refused from HOME on both,
           after moving, which looked like the button not working.

        Every path is checked before anything moves, with HOME's rule:
        never further outside the box than where it started.
        """
        wrist = cf.aim_joints_for_lock(
            lambda q: cf.elevation(cf.heading(self._fk(q))),
            self.q_cmd, self.limits, elevation, self.lock_aim_ladder)
        why = None
        if wrist is not None:
            why = self._lock_path_blocked(wrist)
            if why is None:
                return wrist, None
        goal, whole_why = self._whole_arm_goal(elevation, wrist)
        if goal is not None:
            return goal, None
        return None, (why or whole_why
                      or 'no joint angles reach it within their stops')

    def _whole_arm_goal(self, elevation, wrist):
        """
        Find a whole-arm goal that takes the lock by a clear path: (q, None).

        Or (None, why). IK for the head on `elevation`, its compass direction
        left free (lock_ik_solver), with the tool tip at each LOCK_TIP_SHIFTS
        offset inside the tip's box, nearest first. The first clear goal that
        keeps the base still wins; one that turns the base is kept in case
        none does - it swings the whole arm round to aim the head where it
        already was, with the wrist turning back. Seeds: where the arm is,
        the wrist-only goal and HOME, because LMA from a level head cannot
        find a downward one by itself: from the level pose the real arm's
        HOME took, every tip position failed seeded from there alone
        (2026-10-15).
        """
        tip = self._fk(self.q_cmd)
        rot = cf.slew_toward_lock(tip.M, elevation, self.frame_yaw, math.pi)
        head = rot.UnitZ()
        azimuth = (self.frame_yaw if cf.is_near_vertical(head)
                   else cf.azimuth(head))
        ahead = kdl.Vector(math.cos(azimuth), math.sin(azimuth), 0.0)
        seeds = [q for q in (self.q_cmd, wrist, self.home_q) if q]
        limit = self._guard_limit(self.q_cmd)
        base = self.head_aim[AXIS_HEAD_TURN]
        offsets = sorted(((along, rise) for along in LOCK_TIP_SHIFTS
                          for rise in LOCK_TIP_SHIFTS),
                         key=lambda o: math.hypot(*o))
        # Path checks are most of the cost (642 of 743 ms in one measured
        # press, almost all on clear goals that turned the base), so only a
        # goal that keeps the base still is checked as it is found; the
        # others wait, in order, for none of those to be clear.
        turning, why = [], None
        for along, rise in offsets:
            where = tip.p + ahead * along + kdl.Vector(0.0, 0.0, rise)
            if self.enclosure_on and any(
                    not lo <= where[i] <= hi for i, (lo, hi)
                    in enumerate(zip(self.ee_min, self.ee_max))):
                continue
            for seed in seeds:
                q = self._solve_lock_pose(kdl.Frame(rot, where), seed,
                                          elevation)
                if q is None or (self.enclosure_on
                                 and self._guard_breach(q, limit)):
                    continue
                if abs(q[base] - self.q_cmd[base]) > LOCK_BASE_STILL:
                    turning.append(q)
                    continue
                blocked = self._lock_path_blocked(q)
                if blocked is None:
                    return q, None
                why = blocked
        for q in turning:
            blocked = self._lock_path_blocked(q)
            if blocked is None:
                return q, None
            why = blocked
        return None, why

    def _solve_lock_pose(self, target, seed, elevation):
        """Solve `target`, free about world vertical, within the stops."""
        q_out = kdl.JntArray(self.n)
        if self.lock_ik_solver.CartToJnt(self._to_jnt(seed), target,
                                         q_out) < 0:
            return None
        q = [q_out[i] for i in range(self.n)]
        if any(v < lo - LIMIT_CLAMP_TOL or v > hi + LIMIT_CLAMP_TOL
               for v, (lo, hi) in zip(q, self.limits)):
            return None
        q = [min(max(v, lo), hi) for v, (lo, hi) in zip(q, self.limits)]
        if abs(cf.elevation(cf.heading(self._fk(q))) - elevation) \
                > cf.LOCK_ACQUIRE_TOL:
            return None
        return q

    def _lock_path_blocked(self, goal):
        """
        Why the straight walk from q_cmd to `goal` would meet the box, or None.

        HOME's rule, anchored where the walk starts: a link already outside
        may stay as far out, never go further. Checked at PLAN_RESOLUTION,
        the same straight line step_toward walks.
        """
        if not self.enclosure_on:
            return None
        limit = self._guard_limit(self.q_cmd)
        found = []

        def valid(q):
            breach = self._guard_breach(q, limit)
            if breach is None:
                return True
            found.append(breach)
            return False

        checker = _segment_is_valid(self.q_cmd, goal, valid)
        try:
            while True:
                next(checker)
        except StopIteration as done:
            if done.value:
                return None
        over, who, where = found[-1]
        return f'on the way {who} would go {over * 1000:.2f} mm {where}'

    def _publish_heading_lock(self):
        """Announce the lock in force. Latched, so late joiners get it."""
        self.heading_lock_pub.publish(String(data=self.heading_lock))

    def _heading_lock_elevation(self):
        """Target heading elevation, rad, or None when nothing is locked."""
        return HEADING_LOCK_ELEVATION.get(self.heading_lock)

    def _lock_error(self):
        """How far, rad, the commanded heading still is from its lock."""
        target = self._heading_lock_elevation()
        if target is None:
            return 0.0
        return abs(cf.elevation(cf.heading(self.target)) - target)

    def _lock_is_pending(self):
        """Whether the held lock still has slewing left to do."""
        return (self._heading_lock_elevation() is not None
                and self._lock_error() > LOCK_SETTLED)

    def _moves_levelled(self):
        """
        Whether HEAD's moves follow gravity rather than the camera.

        The gravity lock asks for it, and so does Stay upright (the
        ground-parallel lock): a head held level should go straight up when
        the stick says up, even with the gripper spun (user, 2026-10-15).
        Point down keeps the camera's picture, which looking at the floor
        slides the gripper across it like a claw machine (the user's choice).
        """
        return self.levelled or self.heading_lock == HEADING_LOCK_HORIZONTAL

    def _lock_slip_limit(self):
        """
        How far, rad, a relaxed IK solve may leave the heading off its lock.

        None with no lock. LOCK_HOLD_TOL, or how far off the commanded pose
        already is if that is further: a head that is off its lock for some
        other reason (a contact's hold pose, a stalled arm) can still move,
        just not further off.
        """
        lock = self._heading_lock_elevation()
        if lock is None or self.q_cmd is None:
            return None
        now = abs(cf.elevation(cf.heading(self._fk(self.q_cmd))) - lock)
        return max(LOCK_HOLD_TOL, now)

    def _update_control_frame(self):
        """
        Rebuild this tick's control frame and put it on TF and in RViz.

        Built from FK(q_cmd) - the pose the arm is COMMANDED to - rather
        than from self.target or from q_meas, for one reason each. Not
        q_meas, because under closed_loop that trails the command by real
        tracking lag and the drawn frame would shiver. Not self.target,
        because that is only meaningful in the pose-integrating modes and
        goes stale in JOINT_EDIT and HOME, while this frame is computed in
        every mode. FK(q_cmd) is valid everywhere and differs from
        self.target only by LMA's own convergence residual, which is
        measured elsewhere in this file at well under a micrometre.

        Computed ONCE per tick and cached on self, which also matters: the
        bisection ladder in _tick_head calls _candidate_target_head several
        times per tick, and a basis that moved between attempts would change
        the direction of travel while it was deciding how far to go.
        """
        tip = self._fk(self.q_cmd)
        levelled = self._moves_levelled()
        self.frame_yaw = cf.sync_yaw(self.frame_yaw, cf.heading(tip))
        self.basis = cf.control_basis(tip, self.frame_yaw, levelled)
        self.move_basis = (self.basis if levelled
                           else cf.camera_basis(tip, self.tip_to_camera))
        self.frame_origin = tip.p

        transform = TransformStamped()
        transform.header.stamp = self.get_clock().now().to_msg()
        transform.header.frame_id = self.base_link
        transform.child_frame_id = cf.CONTROL_FRAME_ID
        transform.transform.translation.x = self.frame_origin[0]
        transform.transform.translation.y = self.frame_origin[1]
        transform.transform.translation.z = self.frame_origin[2]
        (transform.transform.rotation.x, transform.transform.rotation.y,
         transform.transform.rotation.z,
         transform.transform.rotation.w) = self._triad_rotation().GetQuaternion()
        self.tf_broadcaster.sendTransform(transform)

        label = self._control_frame_label()
        if label != self.frame_label:
            # The label leads with the mode, so this also runs on every mode
            # change - which is what swaps the triad in and out.
            self.frame_label = label
            if self.mode in (MODE_JOINT_EDIT, MODE_HOME, MODE_PARK, MODE_SCAN):
                self.frame_marker_pub.publish(cf.clear_markers())
            else:
                self.frame_marker_pub.publish(cf.frame_markers(
                    cf.CONTROL_FRAME_ID, 'control_frame', label))

    def _triad_rotation(self):
        """
        Where the triad's arrows point: where THIS mode's move controls go.

        The arrows are labelled forward, left and up, so they have to be
        the directions a push on the Move controls actually takes. That is
        base_link's own axes in CARTESIAN, which translates in the fixed
        base frame, and move_basis in HEAD. Until 2026-09-30 the HEAD frame
        was drawn in every mode "so you could see where forward points
        before switching", which on the station told a child flying in
        CARTESIAN that the stick went somewhere it did not. JOINT_EDIT and
        HOME have no Move controls, so there the triad is cleared - the TF
        is still broadcast, just with nothing drawn on it.
        """
        if self.mode == MODE_CARTESIAN:
            return kdl.Rotation()
        return self.move_basis

    def _control_frame_label(self):
        """One line of RViz text saying what the triad currently means."""
        bits = [self.mode, 'world' if self.mode == MODE_CARTESIAN
                else 'levelled' if self._moves_levelled()
                else 'gripper' if self.camera_is_pretend
                else 'camera']
        if self.heading_lock != HEADING_LOCK_NONE:
            bits.append(f'lock: {self.heading_lock}')
        if not self.enclosure_on:
            # Worth saying on screen rather than only in the log: an
            # enclosure that is drawn but not enforced is exactly the
            # "what you see and what the arm does disagree" trap.
            bits.append('ENCLOSURE OFF')
        return '   '.join(bits)

    @property
    def limits(self):
        """base_limits, widened to hold the last commanded q (limits_holding)."""
        return limits_holding(self.base_limits, getattr(self, 'q_cmd', None))

    def _on_joint_states(self, msg):
        """Record measured state, and seed the target pose from the first one."""
        try:
            q = [msg.position[msg.name.index(n)] for n in self.joint_names]
        except (ValueError, IndexError):
            return  # not all our joints in this message yet
        self.q_meas = q
        self.last_js_time = self.get_clock().now()
        self.q_hist.append((self.last_js_time, q))
        while ((self.last_js_time - self.q_hist[0][0]).nanoseconds
               > 2e9 * STALL_WINDOW):
            self.q_hist.popleft()
        if self.q_cmd is not None:
            return
        self.q_cmd = q
        self._reseed_target()
        if not self.home_q:
            self.home_q = list(q)
            self.get_logger().info(
                'home pose = the pose the arm started in, '
                f'{[round(v, 3) for v in self.home_q]} (set home_positions '
                'to override). This comes from the URDF initial_value, '
                "i.e. from this model's own initial_positions.yaml.")
        for name, v, (lo, hi) in zip(self.joint_names, q, self.base_limits):
            if not lo <= v <= hi:
                self.get_logger().warn(
                    f'{name} starts at {math.degrees(v):.1f} deg, outside its '
                    f'limits [{math.degrees(lo):.1f}, {math.degrees(hi):.1f}]: '
                    'it may move back inside them, not further out')
        p = self.target.p
        self.get_logger().info(
            f'seeded from /joint_states: EE at '
            f'({p[0]:.3f}, {p[1]:.3f}, {p[2]:.3f}). Ready to jog. '
            f'(this should agree with the {self.tip_link} frame in RViz - if it '
            f'does not, the kinematic chain is wrong)')

    def _reseed_target(self):
        """
        Aim the Cartesian target at where the arm is currently commanded.

        Called at startup and on every return to CARTESIAN. See _set_mode
        for why skipping it on that second path is the bug that eats the
        whole feature.

        A no-op until the first /joint_states, which calls this itself.
        Before then there is no commanded pose to aim at, and FK on None
        raised - so a mode switch that arrived in that window (the station
        draws its panel on /arm_teleop/mode, which is latched before any
        joint state exists; also the m key) killed the node outright, and
        the arm with it (2026-09-30).
        """
        if self.q_cmd is None:
            return
        self.target = self._fk(self.q_cmd)

    def _ik_seed(self):
        """
        Joint vector the IK solves FROM. Not what step limits measure against.

        Those were one function once, and conflating them is a real bug on a
        laggy plant. The step ceiling is a limit on how fast the COMMAND may
        move, so it belongs against q_cmd. Measuring it against q_meas instead
        - which is what closed_loop used to do - folds the plant's tracking
        error into the measurement of our own command velocity. Once a servo
        lags by more than one tick's ceiling, every bisection level and every
        relaxation rung is rejected together and the arm stutters, with
        "step exceeds the joint velocity limit" as the only clue. The myCobot
        280 lags far more than that: ~20 ms of firmware round-trip before the
        servo has even started moving.
        """
        if self.closed_loop and self.q_meas is not None:
            return self.q_meas
        return self.q_cmd

    def _age(self, stamp):
        if stamp is None:
            return None
        return (self.get_clock().now() - stamp).nanoseconds / 1e9

    def _feedback_is_stale(self):
        age = self._age(self.last_js_time)
        if age is None or age <= JOINT_STATE_TIMEOUT:
            return False
        self.get_logger().error(
            f'no /joint_states for {age:.1f} s - holding. The controller or '
            'the hardware has stopped reporting; commands are not being '
            'sent while that is true.', throttle_duration_sec=2.0)
        return True

    def _yield_if_diverged(self):
        """
        Handle a command the arm is not keeping up with. True skips the tick.

        Once the measured pose is more than MAX_COMMAND_DIVERGENCE off the
        command, stop adding to the command. Then, if the arm has STALLED
        (_joint_is_stalled), something is stopping it - an obstacle, a dead
        servo, a contact pinning it - so adopt the MEASURED pose as the
        command, publish it once, and carry on from there. If it is still
        moving, it is behind or coasting, and the only thing to do is wait:
        the gap closes on its own, or the arm stops and this lets go.

        This used to hold unconditionally: stop adding to q_cmd and wait for
        the arm to catch up. Against an obstacle it never does, so the hold
        was permanent - every mode was blocked, because this guard runs
        before any of them, and no key could clear it. One test run logged
        50 s of "holding" while the operator clicked joint after joint, each
        click registering and none of them able to move anything. It was
        also the less safe choice: the controller kept driving the servo
        toward a command 0.35 rad into whatever was blocking it, at full
        effort, for as long as the hold lasted. Commanding where the arm IS
        asks the servo for nothing.

        Pushing into the obstacle again just repeats this: the command leads
        until the gap trips and the arm stalls, then lets go again. Bounded,
        and never latched.
        """
        if not self.closed_loop or self.q_meas is None:
            return False
        gaps = [abs(a - b) for a, b in zip(self.q_cmd, self.q_meas)]
        worst = max(range(self.n), key=lambda i: gaps[i])
        if gaps[worst] <= MAX_COMMAND_DIVERGENCE:
            return False
        if not self._joint_is_stalled(worst):
            self.get_logger().warn(
                f'{self.joint_names[worst]} is {gaps[worst]:.2f} rad behind '
                'its command and still moving - waiting for it to catch up.',
                throttle_duration_sec=1.0)
            return True
        self.get_logger().warn(
            f'the arm is not following ({self.joint_names[worst]} is '
            f'{gaps[worst]:.2f} rad off the command) - something is blocking '
            'it. Command reset to where the arm actually is; jog away from '
            'whatever it hit.', throttle_duration_sec=1.0)
        self.q_cmd = list(self.q_meas)
        self._reseed_target()
        self.jog_goal.clear()
        if self.mode in (MODE_HOME, MODE_PARK, MODE_SCAN):
            self._set_mode(self.base_mode)
        self._publish(self.q_cmd)
        return True

    def _joint_is_stalled(self, i):
        """
        Report whether joint i moved under STALL_MOTION in the STALL_WINDOW.

        False until there is a full window of history to judge by, so a
        freshly started node never mistakes "no data yet" for "not moving".
        """
        if not self.q_hist:
            return False
        now = self.q_hist[-1][0]
        if (now - self.q_hist[0][0]).nanoseconds < 1e9 * STALL_WINDOW:
            return False
        recent = [q[i] for t, q in self.q_hist
                  if (now - t).nanoseconds <= 1e9 * STALL_WINDOW]
        return max(recent) - min(recent) < STALL_MOTION

    # ---- control loop -----------------------------------------------------

    def _tick(self):
        """Guard, then hand the tick to whichever mode is active."""
        self.tick_count += 1
        if self.q_cmd is None:
            return

        # Before the guards, not after: the control frame is a VIEW of where
        # the arm is pointing, and it stays truthful while the arm is halted,
        # stale or held. Hiding it exactly when something has gone wrong
        # would take away the one display that says which way "forward" is.
        self._update_control_frame()

        # A controller that stopped reporting gets a hard hold: nothing is
        # published, and the trajectory controller keeps its last point on
        # its own. There is no measurement to re-sync to, so holding is all
        # that can be done. A plant that reports fine but is not FOLLOWING
        # is the opposite case - there is a measurement, and the fix is to
        # adopt it. Both guard every mode.
        if self._feedback_is_stale() or self._yield_if_diverged():
            return

        axes = self.axes
        joy_age = self._age(self.last_joy_time)
        if self.halted or self.door_frozen \
                or (joy_age is not None and joy_age > JOY_STALE_TIMEOUT):
            axes = [0.0] * NUM_AXES

        # Halt has to stop every mode, not only the axis-driven ones. HOME
        # ramps from a computed delta and would otherwise keep driving the
        # arm straight through a halt, which is the single thing that button
        # exists to prevent. An open door holds every mode the same way.
        if self.halted or self.door_frozen:
            return

        if self.mode == MODE_JOINT_EDIT:
            self._tick_joint_edit(axes)
        elif self.mode == MODE_HOME:
            self._tick_home()
        elif self.mode == MODE_PARK:
            self._tick_park()
        elif self.mode == MODE_SCAN:
            self._tick_scan()
        elif self.mode == MODE_HEAD:
            self._tick_head(axes)
        elif self.mode == MODE_ASSIST:
            self._tick_assist(axes)
        else:
            self._tick_cartesian(axes)

    # ---- JOINT_EDIT and HOME ----------------------------------------------

    def _tick_joint_edit(self, axes):
        """
        Jog one joint directly. No IK, so this cannot fail to move.

        Every other joint keeps its angle relative to its own parent link
        bit-for-bit - not because anything here arranges that, but because
        that is what a joint angle MEANS. Changing q[k] swings the whole
        distal chain rigidly and leaves every other entry of q untouched.
        That is the property that untangles a pose the Cartesian loop cannot
        get out of, and test_joint_edit.py asserts it directly.
        """
        deltas = [0.0] * self.n

        # Keyboard, driving whichever joint is selected. Reaching for the
        # key is the operator taking that joint over, so it cancels any drag
        # still in progress on it rather than being summed with one.
        if axes[AXIS_JOINT_JOG]:
            self.jog_goal.pop(self.selected, None)
            deltas[self.selected] += (
                axes[AXIS_JOINT_JOG] * self.joint_jog_scale * self.dt)

        # Ring drags from RViz. The remaining distance is re-derived against
        # q_cmd EVERY tick, so it shrinks as the command advances and reaches
        # zero at the goal - see _on_joint_jog for why this is a goal and not
        # a repeated delta, and why it does not go stale.
        for i, goal in list(self.jog_goal.items()):
            if abs(goal - self.q_cmd[i]) <= GOAL_REACHED:
                del self.jog_goal[i]
            else:
                deltas[i] += goal - self.q_cmd[i]

        if not any(deltas):
            # Same rule as the Cartesian tick: nothing commanded, so publish
            # nothing. The trajectory controller holds its last point, and
            # streaming duplicates at it only fights that.
            return

        q_new = clamp_joint_step(self.q_cmd, deltas, self.limits,
                                 self.max_step)
        if q_new == self.q_cmd:
            # Every commanded joint is already parked against its stop in
            # the direction asked for. Not an error - just nothing to send.
            # A goal that cannot move is finished, not pending.
            self.jog_goal.clear()
            self._set_blocked(False)
            return

        ok, why = self._body_ok(q_new, self.q_cmd,
                                enforce=self.enforce_body_in_joint_edit)
        self._set_blocked(not ok, self.refused_by_self)
        if not ok:
            if self.jog_goal:
                # Drop the drag rather than keep pressing it. A goal the
                # guard will not let the joint reach would otherwise sit
                # here forever, and since the keyboard's delta is summed
                # with it, it would block the keys too - which is the
                # "freaks out and gets stuck" the first test run hit.
                self.jog_goal.clear()
                self.get_logger().warn(
                    f'stopped the drag: {why}. Drag the other way to back '
                    'off.')
            else:
                self.get_logger().warn(
                    f'holding: {why}. Jog the other way (w/s) to back off.',
                    throttle_duration_sec=1.0)
            return
        self._accept(q_new)

    def _tick_home(self):
        """
        Take the arm home, up and over whatever stands in the enclosure.

        Plans first (home_route.plan_home, D-076, a slice per tick,
        publishing nothing meanwhile), then walks the waypoints with
        step_toward at the speed level's step (max_step). Still the same
        tick-by-tick publish path as joint edit rather than a trajectory
        handed to the controller, so it stays interruptible on any tick: h
        again, SPACE, or TAB all stop it.
        """
        if self._step_home():
            self.get_logger().info('reached the home pose')
            self._set_mode(self.base_mode)

    def _step_home(self):
        """
        One tick of the way home. True once the arm is there.

        Shared by HOME and by PARK's first leg, so the leg PARK takes home is
        exactly HOME, guard and all. On a failed plan or a blocked step it
        has already handed control back to the base mode, which ends PARK
        too, and it returns False.
        """
        if self.home_path is None:
            if not self._advance_home_plan():
                return False
        while self.home_path and max(
                abs(w - q) for w, q in zip(self.home_path[0], self.q_cmd)
        ) <= GOAL_REACHED:
            self.home_path.pop(0)
        if not self.home_path:
            return True

        q_new = step_toward(self.q_cmd, self.home_path[0], self.max_step)
        # Belt and braces: the path was checked every PLAN_RESOLUTION, and
        # this is the check between those samples, against the walls rule
        # the plan was made with. The crossing's floor (home_route) chose
        # the path; it is not a guard, and is not checked here.
        if not self.home_valid(q_new):
            _, why = self._body_ok(q_new, self.q_cmd)
            self.get_logger().warn(
                f'HOME stopped: {why}. Jog clear by hand, then press h '
                'again.')
            self._set_blocked(True, self.refused_by_self)
            self._set_mode(self.base_mode)
            return False
        self._set_blocked(False)
        self._accept(q_new)
        return False

    def _park_unusable(self, q):
        """Why `q` cannot be the park pose, or None if it can."""
        if len(q) != self.n:
            return f'it has {len(q)} joints, not {self.n}'
        # The strict limits: a saved pose is a place the arm is SENT, and
        # limits_holding only spares a joint that already is out there.
        for name, v, (lo, hi) in zip(self.joint_names, q, self.base_limits):
            if not lo <= v <= hi:
                return f'{name} is at {v:.4f} rad, outside [{lo:.4f}, {hi:.4f}]'
        return self._park_under_floor(q)

    def _park_under_floor(self, q):
        """Why `q` lies under the floor, past PARK_BELOW_FLOOR, or None."""
        # Its own solver: the configured pose is checked in __init__ before
        # self.fk_solver is made.
        fk = kdl.ChainFkSolverPos_recursive(self.chain)
        z, link = self.hull.lowest(fk, self._to_jnt(q))
        if z < self.floor_z - PARK_BELOW_FLOOR:
            return (f'it puts {link} {(self.floor_z - z) * 1000:.0f} mm under '
                    f'the floor (floor_z {self.floor_z:.3f} m)')
        return None

    def _park_line_breach(self, q_park, q_home=None):
        """
        How far PARK's straight line from HOME into `q_park` dips too low, in metres.

        0.0 when it does not. Too low is below the LOWER of
        PARK_TABLE_CLEARANCE over floor_z and the lowest point of the arm at
        rest: the line may come down to 10 mm off the floor freely, and
        lower only as low as the operator's own rest pose goes. Any link or
        tool corner counts but link1's (FLOOR_EXEMPT), gripper jaws across
        their range, as for the body guard. From `q_home` instead of HOME's
        pose when given. PARK takes the line only when this is 0.0, and
        plans its way down otherwise (_tick_park); HOME goes back up it from
        the rest pose only then too (_advance_home_plan).
        """
        home = self.home_q if q_home is None else q_home
        z_rest, _ = self.hull.lowest(self.fk_solver, self._to_jnt(q_park))
        floor = min(self.floor_z + PARK_TABLE_CLEARANCE, z_rest)
        worst = 0.0
        for s in np.linspace(0.0, 1.0, PARK_LINE_SAMPLES):
            q = [h + s * (p - h) for h, p in zip(home, q_park)]
            z, _ = self.hull.lowest(self.fk_solver, self._to_jnt(q))
            worst = max(worst, floor - z)
        return worst

    def _on_set_park(self, _msg):
        result = self._set_park_here()
        self.park_result_pub.publish(String(data=result))

    def _set_park_here(self):
        """
        SET REST POSE (D-035): make where the arm is now the park pose.

        For what is fitted (park_param), saved in park_store so the next
        stack and arm_power use it too, and in force at once. Whether the
        arm stays put there when the power is cut is the operator's call.
        What is checked: the joint limits, and that it is not deeper under
        the floor than the arm can lie (_park_unusable). Not PARK's way
        there since 2026-11-30: PARK plans it when the straight line from
        HOME would dip (_tick_park). Returns one of PARK_RESULTS.
        """
        log = self.get_logger()
        if not self.park_store:
            log.warn('SET REST POSE: no park_store, so nowhere to keep it')
            return PARK_NO_STORE
        if self.park_store_read_only:
            log.warn('SET REST POSE: park_store is read only here; only the '
                     'real arm sets its rest pose')
            return PARK_NO_STORE
        if self.mode in (MODE_HOME, MODE_PARK, MODE_SCAN):
            log.warn(f'SET REST POSE: refused while {self.mode} is under way')
            return PARK_MOVING
        if self.q_meas is None or self._feedback_is_stale():
            log.warn('SET REST POSE: no fresh /joint_states to take the pose from')
            return PARK_NO_POSITION
        if not self.home_q:
            log.warn('SET REST POSE: PARK descends from HOME, and there is none')
            return PARK_NO_HOME
        q = [float(v) for v in self.q_meas]
        why = self._park_unusable(q)
        if why:
            log.warn(f'SET REST POSE: refused, {why}')
            return PARK_OUTSIDE_LIMITS
        try:
            save_park_pose(self.park_store, self.park_param, q)
        except OSError as error:
            log.error(f'SET REST POSE: could not write {self.park_store}: {error}')
            return PARK_NOT_SAVED
        self.park_q = q
        self._publish_park()
        log.info(f'SET REST POSE: {self.park_param} is now '
                 f'{[round(v, 4) for v in q]}, saved in {self.park_store}')
        return PARK_SET

    def _home_unusable(self, q):
        """
        (one of HOME_RESULTS, why) if `q` cannot be HOME's pose, or None.

        HOME is guarded (_advance_home_plan), so a home with any link outside
        the walls could never be reached from inside them. Anywhere inside
        them will do: PARK's way down from it into the rest pose is planned
        when the straight line would dip (_tick_park). Until 2026-11-30 a
        home that line dipped from was refused (PATH_TOO_LOW), which with the
        real floor 70 mm up refused even the shipped home with the magnet.
        A home with two of the arm's parts in each other, the same way
        (HOME_INTO_ITSELF).
        """
        why = self._park_unusable(q)
        if why:
            return HOME_OUTSIDE_LIMITS, why
        if self.enforce_body_in_joint_edit:
            wall, mine = self._guard(q)
            over, link, axis, side = wall
            if over > BODY_SKIN:
                return HOME_OUTSIDE_WALLS, (
                    f'{link} is {over * 1000:.1f} mm through '
                    f'{surface_name(axis, side)}')
            if mine[0] > BODY_SKIN:
                return HOME_INTO_ITSELF, (
                    f'{mine[1]} is {mine[0] * 1000:.1f} mm into {mine[2]}')
        return None

    def _adopt_stored_home(self):
        """At start: SET HOME's home for what is fitted, if there is a usable one."""
        stored = (load_park_pose(self.park_store, self.home_param)
                  if self.park_store else None)
        if stored is None:
            return
        refusal = self._home_unusable(stored)
        if refusal:
            self.get_logger().warn(
                f'{self.park_store}: its {self.home_param} is not used, as '
                f'{refusal[1]}; HOME keeps '
                f'{"the configured pose" if self.home_q else "the pose the arm starts in"}')
            return
        self.home_q = stored
        self.get_logger().info(
            f'HOME: {self.home_param} from {self.park_store}, set with SET '
            f'HOME: {[round(v, 4) for v in stored]}')

    def _on_set_home(self, _msg):
        result = self._set_home_here()
        self.home_result_pub.publish(String(data=result))

    def _set_home_here(self):
        """
        SET HOME (D-044): make where the arm is now HOME's pose.

        For what is fitted (home_param), saved in park_store beside the rest
        poses and in force at once, as _set_park_here does for PARK; checked
        by _home_unusable. HOME, PARK's first leg and TURN ARM ON's move
        out of the rest pose all go to it from then on. Returns one of
        HOME_RESULTS.
        """
        log = self.get_logger()
        if not self.park_store:
            log.warn('SET HOME: no park_store, so nowhere to keep it')
            return HOME_NO_STORE
        if self.park_store_read_only:
            log.warn('SET HOME: park_store is read only here; only the real '
                     'arm sets its home')
            return HOME_NO_STORE
        if self.mode in (MODE_HOME, MODE_PARK, MODE_SCAN):
            log.warn(f'SET HOME: refused while {self.mode} is under way')
            return HOME_MOVING
        if self.q_meas is None or self._feedback_is_stale():
            log.warn('SET HOME: no fresh /joint_states to take the pose from')
            return HOME_NO_POSITION
        q = [float(v) for v in self.q_meas]
        refusal = self._home_unusable(q)
        if refusal:
            log.warn(f'SET HOME: refused, {refusal[1]}')
            return refusal[0]
        try:
            save_park_pose(self.park_store, self.home_param, q)
        except OSError as error:
            log.error(f'SET HOME: could not write {self.park_store}: {error}')
            return HOME_NOT_SAVED
        self.home_q = q
        log.info(f'SET HOME: {self.home_param} is now '
                 f'{[round(v, 4) for v in q]}, saved in {self.park_store}')
        return HOME_SET

    def _publish_park(self):
        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        if self.park_q:
            msg.name = list(self.joint_names)
            msg.position = list(self.park_q)
        self.park_pub.publish(msg)

    def _tick_park(self):
        """
        PARK: the tool to rest, then HOME, then slowly down into park_positions.

        The tool first (_rest_tool): with jaws fitted the arm holds still
        until they have closed. HOME is guarded as ever. The park pose is a
        resting pose the arm survives a power cut in, or the operator's own
        from SET REST POSE (_set_park_here). On the real myCobot it lies
        OUTSIDE the body guard - link5 5.4 cm under the floor bound, the
        tool 7 mm below the base plane, 2026-10-11 - so a guarded move could
        never end there. The way down only ever starts from HOME, reached by
        this same PARK, rather than wherever the arm happens to be.

        The way down is one straight joint-space line, with the body guard
        off, when that line goes no lower than the rest pose or
        PARK_TABLE_CLEARANCE over the floor (_park_line_breach): the move
        the real arm was rehearsed with (D-024). The joint limits bound it:
        both ends were checked against them, and a straight joint-space
        line between two points of a box stays in the box.

        When the line would dip lower, the way down is planned instead
        (_advance_park_plan, 2026-11-30): up from HOME, across high, and
        straight down the rest pose's own column, every pose on it no
        further outside the walls than the rest pose itself. So HOME may be
        anywhere inside the walls. With the real floor 70 mm up
        (enclosure.yaml), the line from the shipped HOME into the
        operator's magnet rest pose dips 3 mm lower than that rest pose.

        At SLOW's step whatever the speed level, and interruptible like
        HOME: p again, SPACE or TAB.
        """
        if not self.park_tool_rested and not self._rest_tool():
            return
        if not self.park_descending:
            if not self._step_home():
                return
            gap = max(abs(h - q) for h, q in zip(self.home_q, self.q_cmd))
            if gap > PARK_START_TOLERANCE:
                self.get_logger().error(
                    f'PARK: HOME ended {gap:.2e} rad from home_positions, so '
                    'the descent would start somewhere it was never '
                    'rehearsed from. Not parking.')
                self._set_mode(self.base_mode)
                return
            self.park_descending = True
            if self._park_line_breach(self.park_q) <= PARK_LINE_TOLERANCE:
                self.park_path = [list(self.park_q)]
                self.get_logger().info('PARK: at home; going down to the park pose')
            else:
                self.get_logger().info(
                    'PARK: at home; the straight way down would dip lower '
                    'than the rest pose, so planning a way over and down '
                    'into it')

        if self.park_path is None and not self._advance_park_plan():
            return
        while self.park_path and max(
                abs(w - q) for w, q in zip(self.park_path[0], self.q_cmd)
        ) <= GOAL_REACHED:
            self.park_path.pop(0)
        if not self.park_path:
            self.get_logger().info('PARK: reached the park pose')
            self._set_mode(self.base_mode)
            return
        slow = [s * SPEED_SHARES[SPEED_SLOW] for s in self.full_step]
        q_new = step_toward(self.q_cmd, self.park_path[0], slow)
        # The planned way, between the samples it was checked at, against
        # the rule it was planned with, as HOME does (_step_home). The
        # straight line has no rule: it runs unguarded, as ever.
        if self.park_valid is not None and not self.park_valid(q_new):
            over, who, where = self._guard_breach(q_new, self.park_valid.limit)
            self.get_logger().warn(
                f'PARK stopped: {who} would go {over * 1000:.1f} mm {where}, '
                'further than at rest. Jog clear by hand, then press p again.')
            self._set_blocked(True)
            self._set_mode(self.base_mode)
            return
        self._accept(q_new)

    def _advance_park_plan(self):
        """
        Plan PARK's way down from HOME for up to PLAN_BUDGET_S. True once planned.

        home_route.plan_home aimed at the rest pose: the tool up from HOME,
        across no lower than the tops of both columns, and down the rest
        pose's column, the tool straight down into it. Every pose on the way
        is held no further outside the walls than the further of HOME and
        the rest pose: so never lower than the rest pose goes, a pose the
        arm has been in. Measured 2026-11-30 on the operator's magnet rest
        pose and the real floor, from 30 homes whose straight line dipped:
        a way over from every one, planned in 0.0-2.7 s, and by the meshes
        the arm never lower than at rest, 14.6 mm over the floor. On failure
        it logs why and hands control back, the arm still at HOME.
        """
        if self.park_planner is None:
            limit = self._guard_limit(self.q_cmd, self.park_q, skin=False)

            def valid(q):
                return self._guard_breach(q, limit) is None

            valid.limit = limit         # for PARK stopped's message
            self.park_valid = valid
            # No park_q: plan_home would take the arm along PARK's straight
            # line, the one this way down is instead of.
            self.park_planner = home_route.plan_home(
                self.q_cmd, self.park_q, self._fk, self._home_ik, valid,
                self._home_clearance, self._home_plan)

        deadline = time.monotonic() + PLAN_BUDGET_S
        try:
            while time.monotonic() < deadline:
                next(self.park_planner)
            return False
        except StopIteration as done:
            path, how, floor = done.value
        self.park_planner = None

        if path is None:
            self.get_logger().warn(
                'PARK found no way down from HOME into the rest pose that '
                'stays no lower than the rest pose itself, so the arm stays '
                'at HOME. SET HOME somewhere more nearly over the rest pose, '
                'then press p again.')
            self._set_mode(self.base_mode)
            return False
        self.park_path = [list(p) for p in path]
        if how == home_route.ROUTE_OVER:
            self.get_logger().info(
                'PARK: going down: the tool straight up first, then across '
                f'with the arm no lower than {floor * 100:.1f} cm, then '
                'straight down into the rest pose')
        elif how == home_route.ROUTE_DIRECT:
            self.get_logger().warn(
                'PARK: found no way across high up, so going a lower way, '
                'never lower than the rest pose: watch for anything in its '
                'way')
        return True

    def _rest_tool(self):
        """
        Put the fitted tool to rest, PARK's first step. True once the arm may move.

        Asks on TOOL_REST_TOPIC at PARK's first live tick, and every
        TOOL_REST_RESEND_S after while it waits. Without jaws that is all,
        and the arm moves on the same tick: magnet_teleop and lidar_teleop
        act on the one request. With jaws the arm holds still until
        gripper_teleop says they are closed, or JAWS_WAIT_S of live ticks
        have gone by. A halt stops the ticks, so it stops that clock too.
        """
        resend = max(1, round(TOOL_REST_RESEND_S * TICK_RATE_HZ))
        if self.park_rest_ticks % resend == 0:
            self.tool_rest_pub.publish(Empty())
        self.park_rest_ticks += 1
        if self.has_jaws and not self.park_jaws_closed:
            if self.park_rest_ticks < JAWS_WAIT_S * TICK_RATE_HZ:
                return False
            self.get_logger().warn(
                f'PARK: the jaws did not say they had closed within '
                f'{JAWS_WAIT_S:g} s; going to the rest pose as they are.')
        elif self.has_jaws:
            self.get_logger().info('PARK: jaws closed; going to the rest pose')
        self.park_tool_rested = True
        return True

    def _on_tool_rested(self, _msg):
        """gripper_teleop: the jaws PARK asked to close are closed."""
        if self.mode == MODE_PARK and not self.park_tool_rested:
            self.park_jaws_closed = True

    def _advance_home_plan(self):
        """
        Run the HOME planner for up to PLAN_BUDGET_S. True once it is done.

        home_route.plan_home (D-076): up, across no lower than both ends,
        and down into HOME; straight back along PARK's line, or when close
        by; the old way when the crossing cannot be planned. On success
        leaves the waypoints in home_path. On failure logs why and hands
        control back to the base mode.
        """
        if self.home_planner is None:
            if self.enforce_body_in_joint_edit:
                # Plan with the same "never further out" rule as everywhere
                # else, anchored on where HOME started: an arm that begins
                # 3 mm through the floor may stay 3 mm through it on the way
                # out, but never go deeper. The self check the same way.
                limit = self._guard_limit(self.q_cmd, skin=False)

                def valid(q):
                    return self._guard_breach(q, limit) is None
            else:
                def valid(q):
                    return True
            self.home_valid = valid
            # Back along PARK's straight line only if PARK would come down
            # it (_tick_park): from a rest pose it dips under, HOME goes up
            # and over like anywhere else. The check (~16 ms) only when the
            # arm is on that line at all, which is when plan_home asks.
            park_q = self.park_q or None
            if park_q and not (
                    home_route.near_line(self.q_cmd, self.home_q, park_q,
                                         home_route.PARK_LINE_NEAR)
                    and self._park_line_breach(park_q) <= PARK_LINE_TOLERANCE):
                park_q = None
            self.home_planner = home_route.plan_home(
                self.q_cmd, self.home_q, self._fk, self._home_ik, valid,
                self._home_clearance, self._home_plan, park_q=park_q)
            self.home_plan_ticks = 0

        deadline = time.monotonic() + PLAN_BUDGET_S
        try:
            while time.monotonic() < deadline:
                next(self.home_planner)
            # Say something if it is visibly taking a while, rather than
            # leaving the operator wondering why h did nothing. Checking
            # the straight line alone can take a few ticks, so not before.
            self.home_plan_ticks += 1
            if self.home_plan_ticks == int(0.5 * TICK_RATE_HZ):
                self.get_logger().info(
                    'planning the way home, up and over whatever stands in '
                    'the enclosure (press h again to cancel)...')
            return False
        except StopIteration as done:
            path, how, floor = done.value
        self.home_planner = None

        if path is None:
            self.get_logger().warn(
                'HOME found no way back from here that stays inside the '
                'enclosure. Jog clear by hand (TAB for joint edit), then '
                'press h again.')
            # Always the enclosure's doing: with the body guard off the
            # predicate accepts everything and the straight line is taken.
            self._set_blocked(True)
            self._set_mode(self.base_mode)
            return False
        self.home_path = [list(p) for p in path]
        if how == home_route.ROUTE_OVER:
            self.get_logger().info(
                'going home: the tool straight up first, then across with '
                f'the arm no lower than {floor * 100:.1f} cm, then straight '
                'down into HOME')
        elif how == home_route.ROUTE_DIRECT:
            self.get_logger().warn(
                'found no way home across high up from here, so going the '
                'direct way, low down: watch for anything in its way')
        return True

    def _home_ik(self, frame, seed, hold):
        """
        IK for one of HOME's lift samples (home_route), within the stops, or None.

        hold: the whole frame, and None unless the solver converged.
        Otherwise the position alone, whatever the solver says: home_route
        checks how near it came and how far the tool turned.
        """
        solver = self.home_hold_ik_solver if hold else self.home_free_ik_solver
        q_out = kdl.JntArray(self.n)
        if solver.CartToJnt(self._to_jnt(seed), frame, q_out) < 0 and hold:
            return None
        q = [q_out[i] for i in range(self.n)]
        if any(v < lo - LIMIT_CLAMP_TOL or v > hi + LIMIT_CLAMP_TOL
               for v, (lo, hi) in zip(q, self.limits)):
            return None
        return [min(max(v, lo), hi) for v, (lo, hi) in zip(q, self.limits)]

    def _home_clearance(self, q):
        """How high the arm is at q, m (home_route.clearance): every link and tool corner."""
        if not self.hull.names:
            return math.inf
        return home_route.clearance(self.hull.points(self.fk_solver, self._to_jnt(q)))

    def _home_plan(self, a, b, valid, max_iters):
        """Run plan_joint_path for home_route, seeded so a pose always plans the same way."""
        return plan_joint_path(a, b, self.limits, valid, random.Random(0), max_iters)

    # ---- SCAN (D-054) -------------------------------------------------------

    def _scan_stops(self, q, twist=None):
        """
        Every pose a SCAN from `q` stops at, as (pose, hold), in order.

        Joint 1 as `q` has it, SCAN_TWIST_JOINT at `twist` (as `q` has it
        when None), SCAN_BEND_JOINTS at SCAN_BEND, and SCAN_JOINT from
        SCAN_FROM to SCAN_TO by SCAN_STEP, held at each; then SCAN_JOINT back
        to SCAN_END, not held, so the head ends forward and the cord
        unwound; then, if `twist` turned it, SCAN_TWIST_JOINT back as `q`
        has it, not held.
        """
        index = {name: i for i, name in enumerate(self.joint_names)}
        base = [float(v) for v in q]
        for name, value in zip(SCAN_BEND_JOINTS, SCAN_BEND):
            base[index[name]] = value
        t = index[SCAN_TWIST_JOINT]
        if twist is not None:
            base[t] = float(twist)
        k = index[SCAN_JOINT]
        count = int(round((SCAN_TO - SCAN_FROM) / SCAN_STEP)) + 1
        stops = []
        for i in range(count):
            pose = list(base)
            pose[k] = min(SCAN_FROM + i * SCAN_STEP, SCAN_TO)
            stops.append((pose, True))
        end = list(base)
        end[k] = SCAN_END
        stops.append((end, False))
        if base[t] != float(q[t]):
            back = list(end)
            back[t] = float(q[t])
            stops.append((back, False))
        return stops

    @staticmethod
    def _scan_checks(stops):
        """
        Every pose to check before a SCAN with `stops` moves, cheapest refusal first.

        The stops, every fourth first and then the ones between, so a touch
        a few stops wide is found in a few checks. Not the walks between
        them: of 716 joint 6 angles on the station's arm (every 0.5 deg, two
        joint 1s), the walks, checked every 1 deg, were clear wherever the
        stops were (2026-12-04, docs/lidar.md s22), and checking them made
        the search 44 ticks long from the lidar HOME, where it is 13 without
        them, choosing the same joint 6. The walk's own guard still holds
        every step, and says STOPPED if it ends one. The way to the first
        stop is the planner's, which checks its own.
        """
        poses = [pose for pose, _ in stops]
        return [poses[i] for start in range(4) for i in range(start, len(poses), 4)]

    def _scan_pose_unusable(self, pose):
        """(SCAN_RESULTS word, why) if a SCAN may not pass `pose`, or None."""
        why = self._park_unusable(pose)
        if why:
            return SCAN_OUT_OF_REACH, f'it is out of reach: {why}'
        wall, mine = self._guard(pose)
        over, link = wall[:2]
        if over > BODY_TOLERANCE:
            return SCAN_OUTSIDE_WALLS, (f'it would put {link} '
                                        f'{over * 1000:.0f} mm outside the enclosure')
        over, part, other = mine
        if over > BODY_TOLERANCE:
            return SCAN_INTO_ITSELF, (f'it would put {part} {over * 1000:.0f} mm '
                                      f'into {other}')
        return None

    def _scan_unusable(self):
        """(SCAN_RESULTS word, why) if no SCAN can start now, or None."""
        if self.end_effector != 'lidar':
            return SCAN_NO_LIDAR, 'only the lidar scans, and it is not on the flange'
        missing = [n for n in (SCAN_JOINT, SCAN_TWIST_JOINT) + SCAN_BEND_JOINTS
                   if n not in self.joint_names]
        if missing:
            return SCAN_OUT_OF_REACH, f'this arm has no {", ".join(missing)}'
        if self.q_cmd is None:
            return SCAN_NO_POSITION, "the arm's pose is not known yet"
        return None

    def _scan_search(self, q):
        """
        Choose the SCAN_TWIST_JOINT a SCAN from `q` scans with: a generator.

        Yields after every pose it checks, so _tick_scan can spread it over
        ticks. Tries the joint as `q` has it, then SCAN_TWIST_STEP further
        each way, the nearest first, within its limits; returns (stops,
        None) for the first whose every pose clears (_scan_checks), or
        (None, (word, why)) with why the joint as it is did not.
        """
        t = self.joint_names.index(SCAN_TWIST_JOINT)
        here = float(q[t])
        lo, hi = self.limits[t]
        lo, hi = lo + JOINT_LIMIT_MARGIN, hi - JOINT_LIMIT_MARGIN
        twists = [here]
        k = 1
        while here + k * SCAN_TWIST_STEP <= hi or here - k * SCAN_TWIST_STEP >= lo:
            twists += [v for v in (here + k * SCAN_TWIST_STEP,
                                   here - k * SCAN_TWIST_STEP) if lo <= v <= hi]
            k += 1
        first = None
        for twist in twists:
            stops = self._scan_stops(q, twist)
            for pose in self._scan_checks(stops):
                unusable = self._scan_pose_unusable(pose)
                yield
                if unusable:
                    break
            else:
                return stops, None
            if first is None:
                first = unusable
        return None, first

    def _refuse_scan(self, word, why):
        """Say why a SCAN did not start, in the log and on scan_result."""
        self.get_logger().warn(f'SCAN: {why}. Nothing moved.')
        self.scan_result_pub.publish(String(data=word))

    def _start_scan(self):
        """
        Go into SCAN, if the lidar is on and where the arm is is known.

        Its joint 6 is chosen in SCAN_CHOOSING, over the next few ticks, and
        every pose of the scan is checked there before anything moves, so a
        scan that would hit a wall halfway refuses at the start rather than
        stopping at the wall with half a room scanned. True if it started.
        """
        unusable = self._scan_unusable()
        if unusable:
            self._refuse_scan(*unusable)
            return False
        self._set_mode(MODE_SCAN)
        if self.mode != MODE_SCAN:
            return False
        self.scan_stops = []
        self.scan_index = 0
        self.scan_phase = SCAN_CHOOSING
        self.scan_ticks = 0
        self.scan_search = self._scan_search(self.q_cmd)
        self._publish_scan_progress()
        return True

    def _advance_scan_search(self):
        """
        Go on choosing the scan's joint 6 (_scan_search). True once it is chosen.

        On a refusal, logs why, says it on scan_result and hands control
        back, with nothing moved.
        """
        deadline = time.monotonic() + PLAN_BUDGET_S
        try:
            while time.monotonic() < deadline:
                next(self.scan_search)
            return False
        except StopIteration as done:
            stops, unusable = done.value
        self.scan_search = None
        if stops is None:
            word, why = unusable
            self._refuse_scan(word, f'{why}, and turning {SCAN_TWIST_JOINT} '
                                    'clears it at no angle')
            self._set_mode(self.base_mode)
            return False
        self.scan_stops = stops
        self._publish_scan_progress()
        t = self.joint_names.index(SCAN_TWIST_JOINT)
        twist = stops[0][0][t]
        turn = ''
        if twist != float(self.q_cmd[t]):
            turn = (f', with {SCAN_TWIST_JOINT} at {math.degrees(twist):.0f} deg '
                    f'(it was {math.degrees(self.q_cmd[t]):.0f}) and turned back '
                    'after')
        held = sum(1 for _, hold in stops if hold)
        self.get_logger().info(
            f'SCAN: standing up, then {held} stops of {SCAN_JOINT} from '
            f'{math.degrees(SCAN_FROM):.0f} to {math.degrees(SCAN_TO):.0f} '
            f'deg, {SCAN_HOLD_S:g} s still at each{turn} (press SCAN again '
            'to stop)')
        self.scan_result_pub.publish(String(data=SCAN_STARTED))
        return True

    def _publish_scan_progress(self):
        held = [hold for _, hold in self.scan_stops]
        done = sum(held[:self.scan_index])
        self.scan_progress_pub.publish(
            Float32(data=float(done) / max(1, sum(held))))

    def _advance_scan_plan(self):
        """
        Plan the way to the first stop, HOME's way. True once it is planned.

        The same planner and the same "never further out" rule as HOME,
        anchored where the scan started. On failure, logs why and hands
        control back.
        """
        if self.scan_planner is None:
            if self.enforce_body_in_joint_edit:
                limit = self._guard_limit(self.q_cmd, skin=False)

                def valid(q):
                    return self._guard_breach(q, limit) is None
            else:
                def valid(q):
                    return True
            self.scan_valid = valid
            self.scan_planner = plan_joint_path(
                self.q_cmd, self.scan_stops[0][0], self.limits, valid,
                random.Random(0))
        deadline = time.monotonic() + PLAN_BUDGET_S
        try:
            while time.monotonic() < deadline:
                next(self.scan_planner)
            return False
        except StopIteration as done:
            path = done.value
        self.scan_planner = None
        if path is None:
            self.get_logger().warn(
                'SCAN found no way to its first pose that stays inside the '
                'enclosure. Jog clear by hand, then press SCAN again.')
            self.scan_result_pub.publish(String(data=SCAN_NO_WAY))
            self._set_blocked(True)
            self._set_mode(self.base_mode)
            return False
        self.scan_path = [list(w) for w in path]
        return True

    def _tick_scan(self):
        """
        One tick of SCAN: to the next stop, settle, hold still, repeat.

        The way to the first stop is planned as HOME's is; the rest are a
        few degrees of one joint apart and walked straight. Every step is
        checked against the rule the plan was made with, and a step it
        refuses ends the scan where it is. Still the tick-by-tick publish
        path, so SCAN again or TAB stop it on any tick, and SPACE pauses it.
        Before all of that, its joint 6 is chosen (_advance_scan_search).
        """
        if self.scan_phase == SCAN_CHOOSING:
            if not self._advance_scan_search():
                return
            self.scan_phase = SCAN_PLANNING
        if self.scan_phase == SCAN_PLANNING:
            if not self._advance_scan_plan():
                return
            self.scan_phase = SCAN_MOVING
        if self.scan_phase == SCAN_MOVING:
            while self.scan_path and max(
                    abs(w - q) for w, q in zip(self.scan_path[0], self.q_cmd)
            ) <= GOAL_REACHED:
                self.scan_path.pop(0)
            if self.scan_path:
                q_new = step_toward(self.q_cmd, self.scan_path[0],
                                    self.max_step)
                if not self.scan_valid(q_new):
                    _, why = self._body_ok(q_new, self.q_cmd)
                    self.get_logger().warn(
                        f'SCAN stopped: {why}. Jog clear by hand, then '
                        'press SCAN again.')
                    self.scan_result_pub.publish(String(data=SCAN_STOPPED))
                    self._set_blocked(True, self.refused_by_self)
                    self._set_mode(self.base_mode)
                    return
                self._set_blocked(False)
                self._accept(q_new)
                return
            if not self.scan_stops[self.scan_index][1]:
                self.scan_index += 1
                if self.scan_index < len(self.scan_stops):
                    # Passed, not held: joint 5 is forward again, and joint 6
                    # goes back to where the scan found it (_scan_stops).
                    self.scan_path = [list(self.scan_stops[self.scan_index][0])]
                    return
                self._publish_scan_progress()
                self.get_logger().info('SCAN: done')
                self._set_mode(self.base_mode)
                return
            self.scan_phase = SCAN_SETTLING
            self.scan_ticks = 0
        if self.scan_phase == SCAN_SETTLING:
            self.scan_ticks += 1
            settled = self.q_meas is None or max(
                abs(m - c) for m, c in zip(self.q_meas, self.q_cmd)
            ) <= SCAN_SETTLED
            if not settled and self.scan_ticks < SCAN_SETTLE_S * TICK_RATE_HZ:
                return
            self.scan_phase = SCAN_HOLDING
            self.scan_ticks = 0
        if self.scan_phase == SCAN_HOLDING:
            self.scan_ticks += 1
            if self.scan_ticks < SCAN_HOLD_S * TICK_RATE_HZ:
                return
            self.scan_index += 1
            self._publish_scan_progress()
            self.scan_path = [list(self.scan_stops[self.scan_index][0])]
            self.scan_phase = SCAN_MOVING

    # ---- ASSIST (D-053) -----------------------------------------------------

    def _assist_ik(self, frame, seed):
        """IK for a leg's pose, within the stops, or None. No speed limit: it plans."""
        q_out = kdl.JntArray(self.n)
        if self.assist_ik_solver.CartToJnt(self._to_jnt(seed), frame, q_out) < 0:
            return None
        q = [q_out[i] for i in range(self.n)]
        if any(v < lo - LIMIT_CLAMP_TOL or v > hi + LIMIT_CLAMP_TOL
               for v, (lo, hi) in zip(q, self.limits)):
            return None
        return [min(max(v, lo), hi) for v, (lo, hi) in zip(q, self.limits)]

    def _assist_violation(self, q):
        """Return the guard's two depths at q, for assist.LegPlanner (_guard_depths)."""
        return self._guard_depths(q) if self.enclosure_on else np.zeros(2)

    def _held_thing(self):
        """Return the thing in the jaws: a PICK UP's, else one grabbed by hand (assist.holding)."""
        if self.assist.held:
            return self.things.get(self.assist.held)
        if self.q_cmd is None:
            return None
        tcp = self._fk(self.q_cmd).p
        w = self.assist.current
        reaching = w.object if w is not None and w.action == assist.PICK_UP else ''
        return assist.holding(self.things, (tcp[0], tcp[1], tcp[2]), reaching)

    def _assist_grip(self):
        """Return how far above the held thing's centre the jaws are: noted, else measured now."""
        if self.assist.held:
            return self.assist_grip
        held = self._held_thing()
        if held is None:
            return 0.0
        return max(-held.sz / 2.0, self._fk(self.q_cmd).p[2] - held.z)

    def _assist_set(self, phase, message):
        self.assist_phase, self.assist_message = phase, message
        self._publish_assist_state()

    def _on_objects(self, msg):
        names = set(self.things)
        self.things = assist.things_from_msg(msg)
        look = self.assist_look
        found = look is not None and look.object in self.things
        if found:
            # The arm camera has placed it (D-075): its own leg, from here.
            self.assist_look = None
            self.get_logger().info(f'assisted mode: found {look.object}; going to it')
        if set(self.things) != names and self.assist.plan:
            # Something came into view or went: say again what can be reached.
            self._check_assist_plan()
            self._publish_assist_state()
        if found and self.mode == MODE_ASSIST:
            self._start_assist_leg()
            return
        self._follow_target()

    def _on_vicinity(self, msg):
        """Take what a fixed camera has placed, roughly (D-075): looked for, never gone to."""
        names = set(self.rough_things)
        self.rough_things = assist.things_from_msg(msg)
        if set(self.rough_things) != names and self.assist.plan:
            self._check_assist_plan()
            self._publish_assist_state()

    def _follow_target(self):
        """Plan the leg again if its target has moved, unless the arm is close to its stop."""
        w = self.assist.current
        if (self.mode != MODE_ASSIST or self.assist_planning is not None
                or self.assist_leg is None or w is None or self.assist_leg.approached
                or self.assist_look is not None):
            return
        moved = assist.moved_since_planned(self.assist_leg, self.things.get(w.object))
        if moved <= ASSIST_REPLAN_SHIFT:
            return
        held = self._held_thing()
        # A thing gone into the jaws still goes through _start_assist_leg,
        # which says its step is done, however close the arm is.
        if held is None or held.name != w.object:
            stop = self._fk(list(self.assist_leg.path[-1])).p
            if (stop - self._fk(self.q_cmd).p).Norm() <= ASSIST_CLOSE_ENOUGH:
                self.get_logger().info(
                    f'assisted mode: {w.object} is {moved * 1000:.0f} mm from where its leg '
                    'was planned, but the arm is close: keeping the leg',
                    throttle_duration_sec=5.0)
                return
        now = time.monotonic()
        if (self._assist_replanned is not None
                and now - self._assist_replanned < ASSIST_REPLAN_EVERY_S):
            return
        self._assist_replanned = now
        self.get_logger().info(f'assisted mode: {w.object} is {moved * 1000:.0f} mm from where '
                               'its leg was planned; planning again from here')
        self._start_assist_leg()

    def _on_assist_plan(self, msg):
        def key(w):
            return None if w is None else (w.id, w.object, w.action)
        before = key(self.assist.current)
        self.assist.set_plan([assist.Waypoint(int(w.id), str(w.object), str(w.action))
                              for w in msg.waypoints])
        self._check_assist_plan()
        if self.mode == MODE_ASSIST:
            if not self.assist.plan:
                # Assisted mode stays chosen with nothing to do (2026-10-30): it
                # is picked from the station's mode list, and left from there or
                # by PATH's EXIT, which clears the list and asks for HEAD.
                self.get_logger().info('assisted mode: the plan was cleared')
                self._start_assist_leg()
            elif key(self.assist.current) != before:
                self._start_assist_leg()
        elif not self.assist.plan:
            self.assist_paused = False
            self._assist_set(assist.PHASE_IDLE, 'no waypoints yet')
        else:
            self._assist_set(assist.PHASE_IDLE, f'{len(self.assist.plan)} waypoint(s): '
                             'press assisted to go')
        self._publish_assist_state(force=True)

    def _check_assist_plan(self):
        """Mark every waypoint whose end poses no IK answer reaches."""
        self.assist_planner.ceiling = self.ee_max[2] if self.enclosure_on else None
        self.assist_planner.floor = self.ee_min[2] if self.enclosure_on else None
        seeds = [q for q in (self.q_cmd, self.home_q) if q]
        self.assist.unreachable = {}
        if not seeds:
            return
        for w in self.assist.plan:
            if w.id in self.assist.reached:
                continue
            if w.object not in self.things and w.object in self.rough_things:
                continue            # it can be looked for (D-075)
            why = self.assist_planner.reachable(seeds, w, self.things, self._held_thing(),
                                                self._assist_grip())
            if why:
                self.assist.unreachable[w.id] = why

    def _toggle_assist(self):
        """Button 3: go along the plan, or pause it and fly by hand."""
        if self.mode == MODE_ASSIST:
            self.get_logger().info('assisted mode paused: the arm is yours')
            self._set_mode(self.base_mode)
        elif not self.assist.plan:
            self.get_logger().warn('assisted mode: there are no waypoints to go to')
        elif self.mode not in (MODE_CARTESIAN, MODE_HEAD) or self.q_cmd is None:
            self.get_logger().warn(f'assisted mode starts from flying the arm, not {self.mode}')
        else:
            self._set_mode(MODE_ASSIST)

    def _start_assist_leg(self):
        """Plan the leg from where the arm is to the current waypoint."""
        self.assist_leg = self.assist_planning = None
        self.assist_wait_release = False
        self._assist_planned_from = None if self.q_cmd is None else list(self.q_cmd)
        w = self.assist.current
        # A GO TO whose thing is already in the jaws, picked up by hand, is
        # done: the next step is where it goes (2026-10-30).
        held = self._held_thing() if w is not None else None
        while (w is not None and w.action == assist.MOVE_TO and held is not None
               and held.name == w.object):
            self.get_logger().info(f'assisted mode: {w.object} is in the jaws, so that '
                                   'step is done')
            self.assist.confirm()
            w = self.assist.current
        if w is None:
            self.assist_look = None
            if self.assist.done:
                self._assist_set(assist.PHASE_DONE, 'every waypoint is reached')
            else:
                self._assist_set(assist.PHASE_IDLE, 'no waypoints yet')
            return
        if w.object not in self.things and w.object in self.rough_things:
            self._start_look(w)
            return
        self.assist_look = None
        self.assist_planner.ceiling = self.ee_max[2] if self.enclosure_on else None
        self.assist_planner.floor = self.ee_min[2] if self.enclosure_on else None
        self.assist_planning = self.assist_planner.plan(
            list(self.q_cmd), w, self.things, self._held_thing(), self._assist_grip())
        self._assist_set(assist.PHASE_PLANNING, f'working out the way to {w.object}')

    # --- looking for a thing only a fixed camera has seen (D-075) ---------------

    def _start_look(self, w):
        """Look for `w`'s thing first: a fixed camera has placed it, but only roughly."""
        look = self.assist_look
        if look is None or look.waypoint_id != w.id or look.object != w.object:
            rough = self.rough_things[w.object]
            look = self.assist_look = assist.Look(w.id, w.object, (rough.x, rough.y))
            look.spots = assist.look_spots(look.centre, 0, self.ee_min, self.ee_max)
            self.get_logger().info(f'assisted mode: {w.object} is only roughly placed, by a '
                                   'fixed camera; looking for it with the arm camera first')
        self._plan_look()

    def _plan_look(self):
        """Plan the leg to the spot the look is at now, from where the arm is."""
        look, w = self.assist_look, self.assist.current
        rough = self.rough_things.get(look.object)
        if rough is None:
            # No camera has it any more: say so, as for any thing not seen.
            self.assist_look = None
            self._start_assist_leg()
            return
        if look.spot is None:
            self._look_not_found()
            return
        x, y = look.spot
        things = dict(self.things)
        things[look.object] = dataclasses.replace(rough, x=x, y=y)
        self.assist_leg = None
        self.assist_wait_release = False
        self._assist_planned_from = None if self.q_cmd is None else list(self.q_cmd)
        look.arrived_at = None
        self.assist_planner.ceiling = self.ee_max[2] if self.enclosure_on else None
        self.assist_planner.floor = self.ee_min[2] if self.enclosure_on else None
        self.assist_planning = self.assist_planner.plan(
            list(self.q_cmd), assist.Waypoint(w.id, look.object, assist.LOOK), things,
            self._held_thing(), self._assist_grip())
        self._assist_set(assist.PHASE_PLANNING, f'working out where to look for {look.object}')

    def _look_not_found(self):
        """Every spot of this round looked at, and the thing not seen: ask what next."""
        look = self.assist_look
        self.get_logger().info(f'assisted mode: {look.object} not seen from the '
                               f'{len(look.spots)} spot(s) of round {look.ring}')
        if assist.rings_left(look.centre, look.ring, self.ee_min, self.ee_max):
            self._assist_set(assist.PHASE_NOT_FOUND,
                             f'{look.object} was not where the arm looked: LOOK AROUND, '
                             'or FLY IT YOURSELF')
        else:
            self._assist_set(assist.PHASE_NOT_FOUND,
                             f'{look.object} was not found anywhere the arm looked: FLY IT '
                             'YOURSELF')

    def _assist_look_around(self):
        """Button 23, LOOK AROUND: the next ring of spots round where the thing was seen."""
        look = self.assist_look
        if (self.mode != MODE_ASSIST or look is None
                or self.assist_phase != assist.PHASE_NOT_FOUND):
            self.get_logger().info('assisted mode: nothing to look around for')
            return
        while True:
            if not assist.rings_left(look.centre, look.ring, self.ee_min, self.ee_max):
                self._look_not_found()
                return
            look.ring += 1
            look.spots = assist.look_spots(look.centre, look.ring, self.ee_min, self.ee_max)
            if look.spots:
                break
        look.index = 0
        self.get_logger().info(f'assisted mode: looking around for {look.object}, '
                               f'{len(look.spots)} spot(s) '
                               f'{look.ring * assist.LOOK_RING_M * 100:.0f} cm out')
        self._plan_look()

    def _advance_assist_plan(self):
        """Run the leg planner for up to PLAN_BUDGET_S, as HOME's runs."""
        deadline = time.monotonic() + PLAN_BUDGET_S
        try:
            while time.monotonic() < deadline:
                next(self.assist_planning)
            return
        except StopIteration as done:
            leg, why = done.value
        self.assist_planning = None
        w = self.assist.current
        look = self.assist_look
        if look is not None:
            # A spot the arm cannot look from is passed over, never a refusal.
            if leg is None:
                self.get_logger().info(f'assisted mode: cannot look for {look.object} from '
                                       f'spot {look.index + 1}: {why}')
                look.index += 1
                self._plan_look()
                return
            self.assist_leg = leg
            self._assist_set(assist.PHASE_LOOKING, f'push forward to look for {w.object}')
            return
        if leg is None:
            self.assist.unreachable[w.id] = why
            self.get_logger().warn(f'assisted mode: no way to {w.object}: {why}')
            self._assist_set(assist.PHASE_BLOCKED, f'cannot get to {w.object}: {why}')
            return
        self.assist.unreachable.pop(w.id, None)
        self.assist_leg = leg
        self._assist_set(assist.PHASE_TRAVELLING, f'push forward to go to {w.object}')

    def _tick_assist(self, axes):
        """
        Forward and back along the leg until the step, then along the head; Move at any time.

        Far away (a leg not yet arrived at) the stick goes along the leg and
        back along it, through the same guard as every move. Arriving stops
        it; once the stick has been let go, forward and back go straight
        along the tool's own axis, as Point the head's Forward and back,
        until NEXT or PREVIOUS plans the next leg. Move (left/right, up/down)
        slides the head as Point the head's does, at any time but while a
        leg is being planned. Done before arriving, that takes the arm off
        its leg, and forward then plans the way again from where the arm is;
        back does nothing until it has (docs/assisted-mode.md s17).
        """
        if self.assist_planning is not None:
            self._advance_assist_plan()
            return
        look = self.assist_look
        if (look is not None and look.arrived_at is not None
                and time.monotonic() - look.arrived_at >= ASSIST_LOOK_WAIT_S):
            # Not seen from this spot: on to the next, or ask.
            look.arrived_at = None
            look.index += 1
            self._plan_look()
            return
        a = max(-1.0, min(1.0, axes[AXIS_ASSIST]))
        if abs(a) < ASSIST_DEADZONE:
            a = 0.0
            self.assist_wait_release = False
        side = [max(-1.0, min(1.0, axes[i])) for i in (AXIS_ASSIST_SIDE, AXIS_ASSIST_UP)]
        side = [v if abs(v) >= ASSIST_DEADZONE else 0.0 for v in side]
        leg = self.assist_leg
        if leg is not None and leg.arrived:
            if self.assist_wait_release:
                a = 0.0
            if a or any(side):
                self._assist_by_hand(leg, a, side)
            return
        if any(side):
            self._assist_by_hand(leg, 0.0, side)
            return
        if not a:
            return
        if leg is None or not self._on_leg(leg):
            if a > 0 and self.assist.current is not None and self._moved_since_planned():
                self._start_assist_leg()
            return
        s_before = leg.s
        q_new = assist.advance(leg, a, [m * abs(a) for m in self.max_step])
        if max(abs(x - y) for x, y in zip(q_new, self.q_cmd)) < 1e-12:
            return
        ok, why = self._body_ok(q_new, self.q_cmd)
        if not ok:
            leg.s = s_before
            self._set_blocked(True, self.refused_by_self)
            self.get_logger().warn(f'assisted mode holding: {why}',
                                   throttle_duration_sec=1.0)
            return
        self._set_blocked(False)
        self._accept(q_new)
        w = self.assist.current
        if leg.arrived:
            # Arriving stops it: going on along the tool wants a fresh push.
            self.assist_wait_release = a > 0
            if look is not None:
                look.arrived_at = time.monotonic()
                self._assist_set(assist.PHASE_LOOKING, f'looking for {w.object}')
            else:
                self._assist_set(assist.PHASE_ARRIVED, self._arrived_message(w))
        elif look is not None:
            self._assist_set(assist.PHASE_LOOKING,
                             f'on the way to look for {w.object}' if a > 0
                             else f'backing away from where {w.object} may be')
        else:
            self._assist_set(assist.PHASE_TRAVELLING,
                             f'on the way to {w.object}' if a > 0
                             else f'backing away from {w.object}')

    def _on_leg(self, leg):
        """Whether the arm is where its leg says, so going along it moves it on, not back."""
        return max(abs(x - y) for x, y in zip(leg.at(leg.s), self.q_cmd)) <= ASSIST_OFF_LEG

    def _moved_since_planned(self):
        """Whether the arm has moved since the last leg's planning began."""
        start = self._assist_planned_from
        return start is None or max(abs(x - y) for x, y in zip(start, self.q_cmd)) > ASSIST_OFF_LEG

    @staticmethod
    def _arrived_message(w):
        if w.action == assist.MOVE_TO:
            return (f'at {w.object}: line up with Move, Forward and back goes closer; '
                    'NEXT when it is done')
        return f'at {w.object}: press confirm if it is right'

    def _assist_by_hand(self, leg, forward, side):
        """
        Move the head by hand in assisted mode: along its own axis, and Move's two ways.

        Forward and back go along the tool's own axis, as Point the head's
        Forward and back; `side` is Point the head's Move, left/right and
        up/down in the camera's picture (move_basis). The head's angle is
        held. Each axis at the stick's speed, or as much of it as the
        joints' step ceiling allows, as the IK ladder's velocity rescale
        does: going straight down over a block the elbow is the one that
        limits it (2026-10-30, joint 3 at 2.8x its ceiling for the full step
        at Normal). The walls stop what would go further out, and the rest
        of the move goes on, as Point the head's clamp does.

        At a step the arm has got to, the leg then stops following its
        target (`approached`), or a closer look would pull the arm back out
        to where it was planned to stop. Before it has got there, the arm is
        off its leg, and forward plans the way again from here (_tick_assist).

        Forward and Move pushed together that the guard refuses go on as
        Move alone: held down on a block, the jaws can still be slid along
        it, and the light says something stopped part of it.
        """
        # _body_ok leaves refused_by_self only when a step gets as far as it.
        self.refused_by_self = False
        q, walled, why = self._assist_hand_step(forward, side)
        by_self = self.refused_by_self
        if q is None and forward and any(side):
            self.refused_by_self = False
            q, walled, _ = self._assist_hand_step(0.0, side)
            by_self = by_self or self.refused_by_self
            walled = True
        if q is None:
            self._set_blocked(True, by_self)
            self.get_logger().warn(f'assisted mode holding: {why}', throttle_duration_sec=1.0)
            return
        self._set_blocked(walled, by_self)
        self._accept(q)
        w = self.assist.current
        if self.assist_look is not None:
            # Looking (D-075): the phase stays the look's; off the leg, say so.
            if not (leg is not None and leg.arrived) and w is not None:
                self._assist_set(assist.PHASE_LOOKING, 'moved by hand: push forward to look '
                                 f'for {w.object} from here')
            return
        if leg is not None and leg.arrived:
            leg.approached = True
            self._assist_set(assist.PHASE_ARRIVED, self._arrived_message(w))
        elif leg is not None and w is not None:
            self._assist_set(assist.PHASE_TRAVELLING,
                             f'moved by hand: push forward to go to {w.object} from here')

    def _assist_hand_step(self, forward, side):
        """Solve one tick of _assist_by_hand's move: (q or None, walls held part, why not)."""
        here = self._fk(self.q_cmd)
        way = (here.M.UnitZ() * forward
               + self.move_basis * kdl.Vector(0.0, side[0], side[1]))
        step = self.linear_scale * self.dt
        scale, walled = 1.0, False
        for _ in range(2):
            goal = here.p + way * (step * scale)
            if self.enclosure_on:
                held = clamp_not_further_out([goal[0], goal[1], goal[2]],
                                             [here.p[0], here.p[1], here.p[2]],
                                             self.ee_min, self.ee_max)
                walled = max(abs(h - g) for h, g in zip(held, goal)) > CLAMP_TOLERANCE
                goal = kdl.Vector(*held)
            if (goal - here.p).Norm() <= ASSIST_STILL:
                return None, walled, 'the walls: the arm can go no further that way'
            q = self._assist_ik(kdl.Frame(here.M, goal), self.q_cmd)
            if q is None:
                return None, walled, 'the arm can go no further that way'
            over = max(abs(a - b) / m for a, b, m in zip(q, self.q_cmd, self.max_step))
            if over <= 1.0:
                ok, why = self._body_ok(q, self.q_cmd)
                return (q, walled, '') if ok else (None, walled, why)
            scale *= VELOCITY_RESCALE_MARGIN / over
        return None, walled, 'the arm can go no further that way'

    def _assist_confirm(self):
        """Button 4: the waypoint is reached. A pick up closes the jaws, a put down opens them."""
        if self.mode != MODE_ASSIST or self.assist_leg is None or not self.assist_leg.arrived:
            self.get_logger().info('assisted mode: nothing to confirm until a waypoint is reached')
            return
        if self.assist_look is not None:
            self.get_logger().info(f'assisted mode: still looking for '
                                   f'{self.assist_look.object}: nothing to confirm yet')
            return
        w = self.assist.current
        thing = self.things.get(w.object)
        if w.action == assist.PICK_UP and thing is not None:
            self.assist_grip = self._fk(self.q_cmd).p[2] - thing.z
        grip = self.assist.confirm()
        if not self.assist.held:
            self.assist_grip = 0.0
        if grip:
            self.gripper_command_pub.publish(String(data=grip))
        self.get_logger().info(f'assisted mode: {w.action} at {w.object} confirmed'
                               + (f', gripper {grip}' if grip else ''))
        self._start_assist_leg()

    def _assist_step(self, delta):
        """
        Buttons 20 and 21: the previous or next waypoint becomes the target.

        NEXT at a GO TO the arm has arrived at is that step's Reached too
        (2026-10-30: the station's controls have PREVIOUS and NEXT where
        Reached was), so it is marked done.
        """
        w = self.assist.current
        leg = self.assist_leg
        if (delta > 0 and self.mode == MODE_ASSIST and w is not None
                and w.action == assist.MOVE_TO and leg is not None and leg.arrived
                and self.assist_look is None):
            self._assist_confirm()
            return
        if not self.assist.step(delta):
            self.get_logger().info(f'assisted mode: no {"next" if delta > 0 else "previous"} '
                                   'waypoint')
            return
        if self.mode == MODE_ASSIST:
            self._start_assist_leg()
        else:
            self._publish_assist_state(force=True)

    def _publish_assist_state(self, force=False):
        """Announce the plan's state, latched, when any of it has changed."""
        leg = self.assist_leg
        msg = AssistState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.active = self.mode == MODE_ASSIST
        msg.paused = self.assist_paused
        msg.target = self.assist.target
        msg.phase = self.assist_phase
        msg.progress = float(leg.progress) if leg is not None else 0.0
        msg.message = self.assist_message
        msg.ids = [w.id for w in self.assist.plan]
        msg.status = self.assist.statuses()
        msg.reasons = [self.assist.unreachable.get(w.id, '') for w in self.assist.plan]
        msg.held = self.assist.held
        key = (msg.active, msg.paused, msg.target, msg.phase, round(msg.progress, 2),
               msg.message, tuple(msg.status), tuple(msg.reasons), msg.held)
        if not force and key == self._assist_published:
            return
        self._assist_published = key
        self.assist_state_pub.publish(msg)

    def _body_violation(self, q):
        """(metres, link, axis, side) of the worst link corner outside body_bounds."""
        return self.hull.violation(self.fk_solver, self._to_jnt(q),
                                   self.body_min, self.body_max)

    def _choose_self_pairs(self):
        """Choose the self check's box pairs (LinkHull.choose_self_pairs), and say which."""
        self.self_collision = bool(self.get_parameter('self_collision').value)
        try:
            ignore = list(self.get_parameter('self_collision_ignore').value or [])
        except ParameterUninitializedException:
            ignore = []
        log = self.get_logger()
        if not self.self_collision:
            log.warn('self_collision is false: nothing stops the arm driving '
                     'one of its parts into another')
            return
        always, ignored = self.hull.choose_self_pairs(
            self.fk_solver, self.base_limits, ignore,
            float(self.get_parameter('self_collision_margin').value))
        log.info(
            f'self check: {len(self.hull.self_pairs)} box pairs; boxes from '
            f'the meshes for {self.hull.mesh_box_links or "no link"}; left out '
            f'as overlapping in every pose tried: {sorted(set(always)) or "none"}; '
            f'ignored: {sorted(set(ignored)) or "none"}')

    def _load_mesh_boxes(self):
        """Read the self check's mesh boxes (self_collision_boxes), or {} for none."""
        path = str(self.get_parameter('self_collision_boxes').value or '')
        if path == 'none':
            return {}
        try:
            return load_mesh_boxes(path or default_mesh_boxes_file())
        except Exception as error:      # any failure: the collision boxes stand in
            self.get_logger().warn(
                f'self check: no mesh boxes ({type(error).__name__}: {error}); '
                'every link is tested as its collision boxes, which on the '
                'myCobot are not where its meshes are')
            return {}

    def _guard(self, q):
        """Read the guard's two tests at q, from one FK: (walls, self). See LinkHull.measure."""
        return self.hull.measure(self.fk_solver, self._to_jnt(q),
                                 self.body_min, self.body_max,
                                 self.self_collision)

    def _guard_depths(self, q):
        """np.array([m outside body_bounds, m the arm's parts overlap]) at q."""
        wall, mine = self._guard(q)
        return np.array([wall[0], mine[0]])

    def _guard_limit(self, *refs, skin=True):
        """
        How far each test may read on a move anchored on `refs`.

        No further than the furthest of `refs` reads, plus BODY_TOLERANCE, and
        anywhere within BODY_SKIN when `skin`. Each test against its own
        anchor: an arm resting with two of its boxes overlapping a little may
        not spend that on going further through a wall, nor the other way.
        """
        limit = np.max([self._guard_depths(q) for q in refs], axis=0) + BODY_TOLERANCE
        return np.maximum(limit, BODY_SKIN) if skin else limit

    def _guard_breach(self, q, limit):
        """
        None if q reads within `limit` on both tests, else (m, who, where).

        `where` finishes "{who} would go {m} {where}": "through the +x wall",
        "into the floor", "into wrist_camera_mount_base:cable_relief". The
        walls are reported first when both are broken.
        """
        return self._breach_of(self._guard(q), limit)

    @staticmethod
    def _breach_of(tests, limit):
        """_guard_breach, from what _guard has already read."""
        wall, mine = tests
        if wall[0] > limit[0]:
            over, link, axis, side = wall
            verb = 'into' if axis == 2 and side < 0 else 'through'
            return over, link, f'{verb} {surface_name(axis, side)}'
        if mine[0] > limit[1]:
            return mine[0], mine[1], f'into {mine[2]}'
        return None

    def _body_ok(self, q_new, q_ref, enforce=True):
        """
        Keep every link inside the enclosure and out of the arm's own parts.

        (True, None) or (False, why). Rejects a step that puts any link's
        collision box outside body_bounds AND further outside than q_ref
        leaves it, or two of the arm's boxes deeper into each other than at
        q_ref (_guard_limit; LinkHull.check_self). The second clause is
        load-bearing: an arm that is already outside - shoved there by a
        contact, or started there - must still be allowed every move that
        does not make it worse, or the guard would trap the arm outside the
        box it exists to keep it inside. "Further" is compared with
        BODY_TOLERANCE of slack, so a move that slides along a wall, or turns
        a joint that does not touch the offending link, is allowed.

        This replaced a guard on the EE point alone, which let link3/4/5
        into the floor with the EE comfortably inside its own box.

        A refusal also sets guard_fired, which the IK ladder reads to tell
        a wall from every other reason a solve fails. See _set_blocked.
        And every call leaves refused_by_self: whether it refused for the
        self check rather than the walls.
        """
        self.refused_by_self = False
        if not enforce or not self.enclosure_on:
            return True, None
        tests = self._guard(q_new)
        if tests[0][0] <= BODY_SKIN and tests[1][0] <= BODY_SKIN:
            return True, None
        limit = self._guard_limit(q_ref)
        breach = self._breach_of(tests, limit)
        if breach is None:
            return True, None
        self.guard_fired = True
        # _breach_of names the walls first when both tests are broken.
        self.refused_by_self = tests[0][0] <= limit[0]
        over, who, where = breach
        # Two decimals, not zero. "would go 0 mm through the +y wall" was
        # the literal message an operator got while the keys did nothing,
        # and it is worse than no message: it says the guard fired AND that
        # nothing is in the way. Anything this rounds to 0.00 is now inside
        # BODY_SKIN and never reaches here.
        return False, f'{who} would go {over * 1000:.2f} mm {where}'

    # ---- CARTESIAN --------------------------------------------------------

    def _tick_cartesian(self, axes):
        # Nothing commanded. Don't republish - the trajectory controller
        # holds its last point on its own, and streaming duplicate points
        # at it only fights that.
        #
        # Only axes 0-5 count. This used to be a bare any(axes), which was
        # the same test back when the contract had exactly six; once HEAD
        # mode appended the aim axes, an arrow key pressed in CARTESIAN
        # would have passed that test and driven a whole zero-delta solve
        # through the ladder, publishing exactly the duplicate point the
        # paragraph above exists to avoid.
        if not any(axes[i] for i in AXIS_LINEAR + AXIS_ANGULAR):
            return

        self._run_ik_ladder(
            lambda scale: self._candidate_target(axes, scale),
            'Rotate the end effector (u/o, i/k, j/l) to free it - this arm '
            'has a single IK branch, so it cannot unwind itself. If that is '
            'not enough, TAB into JOINT_EDIT and move the blocking joint '
            'directly, or press h to go home.')

    def _run_ik_ladder(self, make_candidate, stuck_advice):
        """
        Solve one tick of EE motion, giving ground as needed. True if it moved.

        `make_candidate(scale)` builds the target pose for a fraction of the
        commanded step; CARTESIAN and HEAD differ ONLY in that callback -
        which basis the operator's keys were expressed in - because the wall
        this ladder exists to climb over belongs to the arm, not to the
        basis. Sharing it means a fix to the ladder reaches both modes,
        which is the whole reason it is not copied.

        Two nested ladders, tried in order, first success wins.

        Outer: how hard to hold orientation. Rung 0 is exact and is what
        normal jogging always uses. The looser rungs only run once the
        exact pose is unreachable at every step size - the parallel-pitch
        wall described at ORIENTATION_RELAXATION - and trade wrist angle to
        keep the EE moving along the commanded line.

        Inner: step size. Try the full commanded step, then progressively
        smaller fractions, accepting the largest one IK can reach within
        the per-joint step ceiling, so the arm slows into an awkward pose
        rather than stopping at it.
        """
        seed = self._ik_seed()
        lock_limit = self._lock_slip_limit()
        blocked = 'no reachable step in the commanded direction'
        # Whether the enclosure clamped or refused ANY attempt. Only read if
        # every attempt fails; an attempt that succeeds answers for itself.
        walled = False
        # And whether the self check refused any: what the hold is told as.
        held_self = False
        # A ladder that ran last tick may only speed up so far; one starting
        # fresh starts at the full step. See SCALE_RECOVERY_PER_TICK.
        if self.ladder_tick == self.tick_count - 1:
            cap = min(1.0, self.ladder_scale + SCALE_RECOVERY_PER_TICK)
        else:
            cap = 1.0
        for rung, solver in enumerate(self.ik_solvers):
            scale = 1.0
            for attempt in range(BISECT_ATTEMPTS):
                # Raised by the EE clamp inside make_candidate, or by the
                # body guard inside _solve, for this attempt alone.
                self.guard_fired = False
                self.refused_by_self = False
                self.overspeed = None
                cand = make_candidate(scale)
                q_new, why = self._solve(cand, seed, solver, self.q_cmd)
                walled = walled or self.guard_fired
                held_self = held_self or self.refused_by_self
                if q_new is None:
                    blocked = why
                    # Too fast is answered by exactly the slower step that
                    # fits; anything else (a wall, no convergence) by half.
                    # Never below the old ladder's smallest step.
                    if self.overspeed is not None:
                        scale *= VELOCITY_RESCALE_MARGIN / self.overspeed
                    else:
                        scale *= 0.5
                    scale = max(scale, 0.5 ** (BISECT_ATTEMPTS - 1))
                    continue

                # It fits, but faster than the recovery ramp allows: take the
                # ramp's step instead. Applied to the RESULT, not the first
                # attempt - starting the ladder at the cap instead made the
                # rescale undershoot and the ramp climb back, a fresh 3-tick
                # sawtooth wherever a joint was at its ceiling.
                if scale > cap + 1e-9:
                    scale = cap
                    continue

                # Under a heading lock, no rung may tip the head off it - not
                # even the exact one. A relaxed rung trades wrist angle away
                # on purpose, and _solve clamps a joint that overshoots its
                # stop by up to LIMIT_CLAMP_TOL, which bends the exact rung's
                # answer too: with joint4 on its stop, Stay upright driven
                # down crept 0.03 deg a tick to 15 deg (2026-10-15). So the
                # check is on where the joints PUT the head. See LOCK_HOLD_TOL.
                if lock_limit is not None and abs(
                        cf.elevation(cf.heading(self._fk(q_new)))
                        - self._heading_lock_elevation()) > lock_limit:
                    blocked = (f'it would tip the head off its '
                               f'{self.heading_lock} lock')
                    scale = max(scale * 0.5, 0.5 ** (BISECT_ATTEMPTS - 1))
                    continue

                if rung == 0:
                    # Track the pose we were AIMING for (cand), not FK(q_new).
                    # LMA converges to a tolerance, not exactly, so the two
                    # differ slightly each tick. Resyncing the target to
                    # FK(q_new) bakes that residual in and lets it compound;
                    # keeping the target in Cartesian space means a pure
                    # rotation leaves cand.p untouched by construction, so
                    # position stays exact however long the key is held.
                    # Measured over a 3 s roll: 0.0002 mm of EE translation.
                    self.target = cand
                    self._accept(q_new)
                    self.ladder_scale, self.ladder_tick = scale, self.tick_count
                    # It solved, so the body guard passed it: guard_fired
                    # here can only mean the clamp stopped it at a wall.
                    self._set_blocked(self.guard_fired)
                    return True

                # A relaxed rung deliberately misses the commanded
                # orientation. Refuse a big jump - that reads as the wrist
                # snapping round - and let the next smaller step try.
                reached = self._fk(q_new)
                slip = kdl.Rotation(reached.M.Inverse() * cand.M).GetRot().Norm()
                if slip > MAX_ORIENTATION_SLIP:
                    blocked = 'would need too much wrist rotation at once'
                    scale = max(scale * 0.5, 0.5 ** (BISECT_ATTEMPTS - 1))
                    continue
                # Keep the commanded POSITION as the target but resync the
                # orientation to what was actually achieved. Carrying the
                # missed orientation forward instead would leave a debt the
                # next exact solve has to repay, which fails, which relaxes
                # again - measured as 25 deg of orientation leaking into an
                # ordinary mid-workspace jog. Resyncing holds that to 0.6 deg.
                self.target = kdl.Frame(reached.M, cand.p)
                self._accept(q_new)
                self.ladder_scale, self.ladder_tick = scale, self.tick_count
                self._set_blocked(self.guard_fired)
                self.get_logger().info(
                    f'giving up wrist angle to keep moving ({np.degrees(slip):.1f} '
                    f'deg this tick): {blocked}',
                    throttle_duration_sec=2.0)
                return True

        # Nothing worked at any orientation weight or step size. Rate-limited
        # so a key held against a real limit doesn't spam the log, but often
        # enough that "why did it stop" is answerable by watching it.
        self._set_blocked(walled, held_self)
        self.get_logger().warn(
            f'holding: {blocked}.{self._reach_hint(blocked)} {stuck_advice}',
            throttle_duration_sec=1.0)
        return False

    def _reach_hint(self, blocked):
        """
        Name the arm's own reach when that is what actually stopped it.

        At the edge of the workspace a millimetre of end-effector motion
        costs an unbounded amount of joint motion, so the honest low-level
        reasons are "IK did not converge" and "<joint> would exceed its
        velocity limit". Both are true and neither is useful: read literally
        they suggest a solver tuning problem or a speed setting, when the
        arm has simply run out of arm.

        This matters most right after the enclosure is switched off, which
        is when an operator is deliberately pushing outward: the arm stops a
        few centimetres further on for a completely different reason, and
        with the walls still drawn nearby it reads as the toggle not having
        worked at all.
        """
        if 'converge' not in blocked and 'velocity limit' not in blocked:
            return ''
        reach = self.target.p.Norm()
        note = (f' The tool is {reach * 1000:.0f} mm from the base axis, '
                'which may simply be as far as this arm goes.')
        if not self.enclosure_on:
            note += ' (The enclosure guard is OFF, so this is not a wall.)'
        return note

    # ---- HEAD -------------------------------------------------------------

    def _tick_head(self, axes):
        """
        Jog the EE along the axes of the frame the tool is looking down.

        Two halves, and the aim half wins the tick when both are asked for.

        AIMING (arrows and , .) is a direct joint jog with no IK at all,
        which is not a shortcut - it is the requirement. Holding the EE
        orientation is precisely what the operator is asking to STOP doing
        when they reach for these keys: the head is supposed to turn, and
        links 5 and 6 are supposed to turn with it. Run them through IK and
        the solver would dutifully counter-rotate the wrist to preserve the
        orientation the aim was trying to change.

        MOVING (w/a/s/d/q/e and the tilt/yaw pair) is the ordinary IK
        ladder, with the deltas rotated into the control frame first.

        WHY AIMING PRE-EMPTS MOVING RATHER THAN MIXING WITH IT. A joint jog
        and an IK solve would both be writing q_cmd in the same tick, and
        the per-tick step ceiling is measured per joint against q_cmd - so
        a joint carrying both an aim delta and an IK delta could exceed the
        velocity limit without either half noticing. Splitting the budget
        between them is doable; it is not worth doing before anyone has
        complained. The visible consequence is that holding w while tapping
        an arrow key stutters the translation, and the fix if that grates is
        a shared step budget, not dropping the guard.
        """
        # ACQUIRING a lock owns the tick outright - it is a short automatic
        # move, like a small HOME, and mixing operator input into it would
        # only fight it.
        if self.lock_goal is not None:
            self._tick_lock_acquire()
            return

        locked = self.heading_lock != HEADING_LOCK_NONE

        # Under a lock, the controls that would tip the head do NOTHING: the
        # nod and the swing, which jog joints with no IK to put the elevation
        # back, and the tilt, which the lock would only fight. The user,
        # 2026-10-15: Point down and Stay upright hold until Free aim is
        # chosen, and the arm moves normally otherwise.
        #
        # Until then, reaching for the nod or the swing RELEASED the lock, as
        # the operator asking to point the head somewhere else. On the
        # gamepad the nod is the Aim stick's up and down, so a lock rarely
        # outlived its first push (the station's log, 2026-10-15: taken, and
        # released 4 s later). Refusing the two was the first design, and
        # read as the controls being missing; what is different now is a
        # Free aim on every input, the gamepad's X included, and a lit lock
        # button saying why. Routing the swing into the IK yaw is still wrong
        # for the reason it always was: it would duplicate the turn.
        if locked:
            held = [axis for axis in self.head_aim_tilts + (AXIS_HEAD_TILT,)
                    if axes[axis]]
            if held:
                axes = list(axes)
                for axis in held:
                    axes[axis] = 0.0
                self.get_logger().info(
                    f'the {self.heading_lock} heading lock is holding the '
                    'head - choose Free aim (0) to tip it.',
                    throttle_duration_sec=2.0)

        aim = {joint: axes[axis]
               for axis, joint in self.head_aim.items() if axes[axis]}

        if aim:
            self._tick_head_aim(aim)
            return

        # Same "publish nothing when nothing is commanded" rule as every
        # other mode, with one addition: a heading lock that has drifted off
        # its elevation IS a command, even with no key held - while trimming
        # it gets somewhere. At the edge of reach it cannot: the arm stops
        # there with the head up to LOCK_HOLD_TOL off, and an idle trim that
        # never arrived re-sent the same point every tick, or failed a whole
        # ladder every tick, with nothing held (2026-10-15). So one idle tick
        # that gets no closer stops the trimming until the next move, which
        # carries the slew in its own candidate anyway.
        moving = (any(axes[i] for i in AXIS_LINEAR)
                  or axes[AXIS_HEAD_TILT] or axes[AXIS_HEAD_YAW]
                  )
        if not moving:
            if not self._lock_is_pending() or self.lock_trim_stuck:
                return
            before = self._lock_error()

        moved = self._run_ik_ladder(
            lambda scale: self._candidate_target_head(axes, scale),
            'Under a heading lock the head cannot tip to get round it: '
            'choose Free aim (0) to let it, move the other way, or press h '
            'to go home.' if locked else
            'Aim the head somewhere else (arrow keys, or , and .) to free '
            'it - those jog joints directly and cannot fail the way an IK '
            'solve can. If that is not enough, TAB into JOINT_EDIT or press '
            'h to go home.')
        self.lock_trim_stuck = not moving and (
            not moved or self._lock_error() > before - LOCK_SETTLED)

    def _tick_lock_acquire(self):
        """
        Walk the aim joints to the pose that satisfies a freshly taken lock.

        Joint space, at the aim jog speed, using the same step_toward the
        HOME walk uses - so it is bounded by the URDF velocity ceiling and
        interruptible on any tick by halt or a mode change. The target came
        from control_frame.aim_joints_for_lock at the moment the button was
        pressed; see that function for why acquisition is a joint move and
        not an IK one.
        """
        if max(abs(a - b) for a, b in zip(self.lock_goal, self.q_cmd)) \
                <= GOAL_REACHED:
            self.lock_goal = None
            self._reseed_target()
            self.get_logger().info(
                f'{self.heading_lock} heading lock acquired - it will hold '
                'while you drive, until Free aim (0) is chosen.')
            return

        q_new = step_toward(self.q_cmd, self.lock_goal, self.max_step)
        ok, why = self._body_ok(q_new, self.q_cmd)
        self._set_blocked(not ok, self.refused_by_self)
        if not ok:
            self.get_logger().warn(
                f'stopped taking the heading lock: {why}. Move the arm '
                'somewhere with more room and press the lock again.')
            self.lock_goal = None
            self._set_heading_lock(HEADING_LOCK_NONE)
            return
        self._accept(q_new)
        self._reseed_target()

    def _tick_head_aim(self, aim):
        """Turn the head by jogging its joints. No IK, so it cannot refuse."""
        deltas = [0.0] * self.n
        for joint, value in aim.items():
            deltas[joint] = value * self.head_jog_scale * self.dt

        q_new = clamp_joint_step(self.q_cmd, deltas, self.limits,
                                 self.max_step)
        if q_new == self.q_cmd:
            self._set_blocked(False)
            return          # every aim joint already against its stop
        ok, why = self._body_ok(q_new, self.q_cmd)
        self._set_blocked(not ok, self.refused_by_self)
        if not ok:
            self.get_logger().warn(
                f'holding: {why}. Aim the other way to back off.',
                throttle_duration_sec=1.0)
            return
        self._accept(q_new)
        # The head moved, so the Cartesian target went stale underneath it -
        # exactly the _set_mode hazard, one tick wide. Skipping this would
        # make the next translation key snap the EE back to the pose it was
        # aiming at before the head turned, undoing the aim.
        self._reseed_target()

    def _candidate_target_head(self, axes, scale=1.0):
        """
        Integrate one tick of input into a new target pose, in the head frame.

        The only difference from _candidate_target: translation is rotated
        through self.move_basis first, so a key means a direction in the
        wrist camera's picture (or levelled against gravity, with the
        gravity lock or Stay upright on) rather than a fixed base axis. The
        tilt/yaw pair turn about the same frame's left and up (the triad's
        green and blue arrows) rather than about base y and z - except under
        a heading lock, where there is no tilt and the yaw is about world
        vertical; see below.

        The lock slew rides the same `scale` as everything else on purpose.
        It is a commanded rotation like any other, so when the ladder
        bisects its way down to a step the arm can actually reach, the lock
        has to come down with it - otherwise every bisection level would
        carry the same stubborn lock delta and they would all fail together.
        """
        cand = kdl.Frame(self.target)
        lin = kdl.Vector(*[axes[i] * self.linear_scale * self.dt * scale
                           for i in AXIS_LINEAR])
        # Moves follow the camera's picture (move_basis).
        cand.p = self._clamp_target_position(cand.p + self.move_basis * lin)

        step = self.angular_scale * self.dt * scale
        tilt = axes[AXIS_HEAD_TILT] * step
        yaw = axes[AXIS_HEAD_YAW] * step
        lock = self._heading_lock_elevation()
        # Tilt and turn about the move frame too, so they pitch and pan the
        # camera in its own picture (user request, 2026-09-30) - but NOT
        # under a heading lock, which owns the elevation. There the tilt does
        # nothing (_tick_head zeroes it too) and the turn is about WORLD
        # vertical, the one axis no rotation about can change an elevation:
        # under Stay upright it pans the level head, and under Point down it
        # spins the gripper on the spot. Until 2026-10-15 it turned about
        # self.basis' up, which is world up for a level head but HORIZONTAL
        # for one facing down, so under Point down it tipped the head and
        # the lock slewed it back every tick.
        if lock is not None:
            tilt = 0.0
            up = kdl.Vector(0.0, 0.0, 1.0)
        else:
            up = self.move_basis.UnitZ()
        # Pre-multiplied, like _candidate_target's RPY, because these axes
        # are expressed in base_link - move_basis' columns already are.
        if tilt:
            cand.M = kdl.Rotation.Rot(self.move_basis.UnitY(), tilt) * cand.M
        if yaw:
            cand.M = kdl.Rotation.Rot(up, yaw) * cand.M

        if lock is not None:
            cand.M = cf.slew_toward_lock(cand.M, lock, self.frame_yaw, step)
        return cand

    def _accept(self, q_new):
        """Commit a solved step: it becomes the next seed and goes on the wire."""
        self.q_cmd = q_new
        self._publish(q_new)

    def _candidate_target(self, axes, scale=1.0):
        """
        Integrate one tick of input into a new target pose.

        Translation is in the fixed base frame, so a key means the same
        physical direction no matter how the wrist is rotated. Rotation is
        pre-multiplied, i.e. also about fixed base axes. `scale` shrinks
        the step (see BISECT_ATTEMPTS) without changing its direction.
        """
        cand = kdl.Frame(self.target)
        lin = [axes[i] * self.linear_scale * self.dt * scale for i in AXIS_LINEAR]
        cand.p = cand.p + kdl.Vector(*lin)
        cand.p = self._clamp_target_position(cand.p)
        ang = [axes[i] * self.angular_scale * self.dt * scale for i in AXIS_ANGULAR]
        if any(ang):
            cand.M = kdl.Rotation.RPY(*ang) * cand.M
        return cand

    def _clamp_target_position(self, point):
        """
        Hold a candidate target position inside the workspace box.

        Clamp into the box before IK ever sees it, so an operator leaning on
        a key can't walk the target somewhere the arm shouldn't go. Clamping
        the target (not the solution) means the arm stops at the wall and
        resumes the moment you jog back, with no wind-up. "Not further out"
        rather than a plain clip: see clamp_not_further_out.

        Shared verbatim by _candidate_target and _candidate_target_head -
        the box is a property of the enclosure, and which basis a key was
        expressed in has nothing to do with where the walls are.

        Sets guard_fired when it actually moves the point, since a clamped
        target solves cleanly and would otherwise leave no trace that the
        wall stopped the arm. See _set_blocked.
        """
        if not self.enclosure_on:
            return kdl.Vector(point[0], point[1], point[2])
        cur = self.target.p
        wanted = [point[0], point[1], point[2]]
        held = clamp_not_further_out(wanted, [cur[0], cur[1], cur[2]],
                                     self.ee_min, self.ee_max)
        if max(abs(h - w) for h, w in zip(held, wanted)) > CLAMP_TOLERANCE:
            self.guard_fired = True
        return kdl.Vector(*held)

    def _solve(self, target, seed, solver, step_ref):
        """
        IK for target, seeded from `seed`. Returns (q, None) or (None, why).

        `step_ref` is what the per-tick step ceiling is measured against, and
        is deliberately a separate argument from `seed` - see _ik_seed().

        `why` names what stopped it, so the operator can be told which joint
        is against its stop rather than just that the arm won't move.
        """
        q_out = kdl.JntArray(self.n)
        if solver.CartToJnt(self._to_jnt(seed), target, q_out) < 0:
            return None, 'IK did not converge (near-singular pose)'
        q = [q_out[i] for i in range(self.n)]
        for i, (lo, hi) in enumerate(self.limits):
            # Clamp rather than reject inside LIMIT_CLAMP_TOL: past that the
            # joint really is against its stop, within it we are looking at
            # LMA's own convergence scatter. See LIMIT_CLAMP_TOL.
            if q[i] < lo - LIMIT_CLAMP_TOL or q[i] > hi + LIMIT_CLAMP_TOL:
                return None, (f'{self.joint_names[i]} is at its '
                              f'{"lower" if q[i] < lo else "upper"} limit '
                              f'({lo if q[i] < lo else hi:+.2f} rad)')
            q[i] = min(max(q[i], lo), hi)
        over = [abs(q[i] - step_ref[i]) / self.max_step[i]
                for i in range(self.n)]
        worst = max(range(self.n), key=lambda i: over[i])
        if over[worst] > 1.0:
            # Read by _run_ik_ladder to size its next attempt. See
            # VELOCITY_RESCALE_MARGIN.
            self.overspeed = over[worst]
            return None, (f'{self.joint_names[worst]} would exceed its '
                          f'velocity limit this tick')
        # Checked here, inside the ladder, so a step that would put a link
        # in the floor is retried smaller and at looser orientation like any
        # other rejection, and the operator is told which link and which
        # surface when nothing fits.
        ok, why = self._body_ok(q, step_ref)
        if not ok:
            return None, why
        return q, None

    def _publish(self, q):
        msg = JointTrajectory()
        msg.joint_names = self.joint_names
        pt = JointTrajectoryPoint()
        pt.positions = [float(v) for v in q]
        # ONE tick out: the controller (100 Hz) still interpolates toward the
        # point rather than stepping to it, and arrives just as the next one
        # lands. This used to be two ticks, and that doubled the tracking
        # lag, because every new point is interpolated from the arm's
        # MEASURED position, so with a two-tick horizon each point is only
        # half-reached before the next restarts from behind. Measured at
        # 0.5 rad/s: 0.108 rad of lag at two ticks, 0.058 at one. It matters
        # far more than it sounds - see JOINT_SPEED_HEADROOM for what lag
        # past ~0.08 rad does to the Gazebo arm.
        horizon = self.dt
        pt.time_from_start.sec = int(horizon)
        pt.time_from_start.nanosec = int((horizon % 1.0) * 1e9)
        msg.points = [pt]
        self.traj_pub.publish(msg)


def main():
    rclpy.init()
    node = CartesianTeleop()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
