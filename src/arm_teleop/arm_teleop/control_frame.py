#!/usr/bin/env python3
"""
The swivelling control frame HEAD mode steers in.

CARTESIAN mode translates along fixed base_link axes: `w` means "+x in the
world" however the gripper is pointing. HEAD mode instead treats link6 as a
head, and expresses translation, tilt and yaw in a frame carried by where
that head is LOOKING. This module is the frame itself - pure functions, no
rclpy, so every claim below is checked offline in test_control_frame.py
rather than by driving the arm.

WHICH AXIS IS THE HEADING, AND WHY THESE JOINTS
-----------------------------------------------
The tip frame's own +z is the pointing direction: ee_mount hangs 75 mm out
along link6's +z, so "where the head looks" is exactly `frame.M.UnitZ()`.

Measured on the myCobot 280 over 4000 random in-limit poses (the numbers
matter, because the mode's controls are chosen from them):

    joint6   pure SPIN about the heading    max |axis x heading| = 0.0
             and the EE does not move       0.0 mm per jog
    joint1   pure AZIMUTH turn              elevation unchanged, 1:1 in azimuth
    joint4   the reliable NOD               max |axis . worldZ| = 3.7e-06
    joint5   turns the head 1:1             max |axis . heading| = 3.7e-06
             but in a POSE-DEPENDENT plane  (sideways at the home pose)

So joint5 is a neck joint, but it is the "shake", not the "nod" - joint4 is
the nod, and it is the one whose axis is horizontal at every pose. joint6
being a pure spin about the heading is what makes the control frame below
independent of gripper twist: the frame is built from the heading ALONE,
never from the tip's local x/y, so spinning the gripper cannot roll it.

TWO FRAME VARIANTS
------------------
    head (default)    forward = the heading, tilt included. Pressing forward
                      at the home pose drives forward AND 52 deg downward,
                      because that is where the head is looking.
    levelled          forward = the heading flattened to horizontal, up =
                      true world up. Pressing forward never changes height.
                      This is what the gravity-lock button selects.

Both are right-handed (forward, left, up) - x-forward, y-left, z-up, the
same body-frame convention as REP-103, so the TF this gets broadcast on
reads correctly in RViz with no axis remapping.

A THIRD: THE CAMERA (2026-09-30)
--------------------------------
HEAD's translation keys - and its tilt and yaw, unless a heading lock is
on - no longer use either variant when a wrist camera is fitted and the
gravity lock is off. They use camera_basis, which follows the
camera's picture and so DOES roll when joint6 spins - the opposite of the
guarantee above, on purpose, because the camera rolls too, and controls
that stayed put no longer matched what the operator was looking at. The
guarantee above still holds for control_basis, which HEAD's tilt and yaw
used while a heading lock was on. Since 2026-10-15 a lock has no tilt and
turns about world vertical instead, because the lock owns the elevation
and this frame's up is horizontal when the head faces down. The levelled
variant is also what Stay upright (the ground-parallel lock) moves in.

AND WITH NO CAMERA, A PRETEND ONE ON THE GRIPPER (2026-10-13)
------------------------------------------------------------
With no camera in the description, HEAD used to fall back on control_basis,
so its left and up never rolled when the gripper spun. The user asked for
them to roll: a camera is coming, it will ride on the end effector, and
"up" on the Move stick should then be up in its picture. Until it is in the
URDF, gripper_camera stands in for it: a camera whose optical frame IS the
tip frame, so it looks along the heading and up in its picture is the
tip's -y. Spin the gripper and the controls roll with it. When a real
camera is added, its own rotation replaces this one.

Why -y: the user asked for the up arrow to stand square to the top of the
gripper. The flexible gripper's tcp lies along the housing's axes (x
across the jaws, y through its thickness), turned half a turn on it
(tcp_yaw in its YAML), so its -y is the face AWAY from the rectangular
boss. It was the boss face until 2026-10-20, when the gripper turned out
to be fitted half a turn from how it was drawn; the operator chose for the
stick to move the real arm as it did, so the tcp turned back. The adaptive
gripper has the same tcp turn on link6, and since 2026-11-16 so do the
lidar, the magnet and the bare flange (arm.urdf.xacro's tool_tcp_yaw):
before, theirs was link6's own, and their arrows sat 45 deg round from
the grippers'.

Superseded the same day: the first version rolled the pretend camera so
its picture was upright at HOME. But the station's HOME points the head
straight down, where "upright" has no meaning: the heading frame there
falls back on a held compass direction (sync_yaw), which on the flexible
gripper's 45 deg mount left the up arrow 45 deg off both of its faces.

THE VERTICAL SINGULARITY IS REAL AND IS HANDLED HERE
----------------------------------------------------
Point the head straight down - which is exactly what the GROUND_PERP
heading lock asks for - and BOTH variants lose a degree of freedom:

  - the levelled frame has no horizontal part of the heading left to
    flatten, so it cannot derive an azimuth at all;
  - the head frame's up = normalize(z - (z.f)f) goes to 0/0, because world
    up is parallel to the heading and nothing of it survives the projection.

Neither is a numerical wobble that a tolerance sweeps away; azimuth is
genuinely undefined for a vertical heading. The fix is to carry the azimuth
as STATE (the caller's frame_yaw, advanced through sync_yaw), re-syncing it
from the heading whenever the heading is more than VERTICAL_HOLD_MARGIN off
vertical and holding the last good value otherwise.

That held value is not an approximation, it is the exact limit. Approaching
straight down along azimuth psi, write f = (sin t cos psi, sin t sin psi,
-cos t) and the projection comes out as

    z - (z.f)f = (cos t sin t cos psi, cos t sin t sin psi, sin^2 t)

whose direction tends to (cos psi, sin psi, 0) as t -> 0.

The band where it is USED matters as much as the value. Inside
VERTICAL_HOLD_MARGIN, control_basis builds up by projecting the held
azimuth rather than world up. Both give the same direction - they agree to
1e-6 deg everywhere both are defined - but projecting world up near
vertical divides out an almost-zero horizontal component of the heading, so
its direction is set by noise: measured against the 0.04 deg of scatter a
solve really produces, it swings 44-82 deg from one tick to the next.

That spin was not cosmetic. It rotated left and up under the operator's
hands every tick, so holding a translation key walked the end effector
round a small circle instead of along a line. It reached the user as "when
the arm is pointing at the ground I cannot move it side to side". The
earlier version switched formulas only within 1e-6 of exactly vertical,
which left the whole unstable band using the noisy one.
"""
import math

from geometry_msgs.msg import Point
import PyKDL as kdl
from visualization_msgs.msg import Marker, MarkerArray

# TF frame the control basis is broadcast on, and the frame the triad
# markers are anchored in. One name, defined once, imported by the node -
# a marker anchored in a frame nobody broadcasts is invisible with no error.
CONTROL_FRAME_ID = 'control_frame'

# rad - how close to vertical the heading may come before its azimuth stops
# being trusted. 10 deg, not a numerical epsilon, ON PURPOSE: an almost
# vertical heading has a real but tiny horizontal part, and its azimuth
# swings arbitrarily fast for an arbitrarily small tilt. Re-syncing from it
# there would spin the control frame under the operator's hands while the
# arm barely moved. See sync_yaw.
VERTICAL_HOLD_MARGIN = math.radians(10.0)

# Length of what survives projecting world up perpendicular to the heading,
# below which the projection is noise rather than direction. Far tighter
# than VERTICAL_HOLD_MARGIN because this one IS a numerical guard: by the
# time it trips, the held azimuth and the projected direction agree to
# within this same tolerance (see the module docstring's limit), so which
# branch runs is not observable.
UP_SINGULARITY_TOL = 1e-6

# Target heading ELEVATIONS, rad, for the two heading locks. Positive is up.
LOCK_HORIZONTAL = 0.0            # parallel to the ground  (GROUND_PARALLEL)
LOCK_DOWN = -math.pi / 2.0       # facing the ground       (GROUND_PERP)

# rad - how close aim_joints_for_lock must get before a solution counts.
# Finer than anyone can see on a gripper, and the IK that maintains the lock
# afterwards trims the remainder anyway.
LOCK_ACQUIRE_TOL = math.radians(0.5)

# rad - finite-difference step for aim_joints_for_lock's gradient, and the
# nudge it uses to step off a flat spot where elevation is momentarily
# insensitive to every joint it is allowed to move.
GRADIENT_STEP = 1e-5
FLAT_SPOT_NUDGE = 0.05

# Triad appearance. Colours follow the RViz axis convention (x red, y green,
# z blue) so the arrows and an Axes display on the same frame agree.
#
# Enlarged and made opaque on 2026-09-30, when the station's arm view dropped
# its debugging Axes and this became the one thing there saying which way
# the controls go. Forward used to be twice the length of the others,
# because it was the one to read at a glance; since HEAD's moves follow the
# camera, the Move stick is left/right and up/down and forward is only the
# slider, so the side arrows are nearly as long now.
FORWARD_COLOR = (0.95, 0.25, 0.25, 1.0)
LEFT_COLOR = (0.30, 0.85, 0.40, 1.0)
UP_COLOR = (0.30, 0.55, 0.95, 1.0)
FORWARD_LENGTH = 0.30            # m
SIDE_LENGTH = 0.25               # m
SHAFT_DIAMETER = 0.02            # m
HEAD_DIAMETER = 0.045            # m
LABEL_HEIGHT = 0.29              # m above the frame origin: clear of the up arrow
LABEL_SIZE = 0.022               # m of text height
# The label's space width, in scale.x. Left at 0, RViz keeps the one it set
# when it first drew the marker, as wide as a letter A 1 m tall, and the
# label's words land far apart and mostly off the view (2026-10-13, fixed
# 2026-11-11; station-gui-testing.md s4). 0.4 of the height, chosen by eye.
LABEL_SPACE = 0.4 * LABEL_SIZE   # m


def heading(frame):
    """
    Where the head is looking: the tip frame's own +z, in its parent frame.

    ee_mount is 75 mm out along link6's +z, so this is the axis the tool
    points down and the axis joint6 spins about. Takes a kdl.Frame; for a
    bare kdl.Rotation, call .UnitZ() on it directly.
    """
    return frame.M.UnitZ()


def azimuth(v):
    """Compass angle of `v`, rad, from +x toward +y. Meaningless if vertical."""
    return math.atan2(v[1], v[0])


def elevation(v):
    """Angle of `v` above the horizontal, rad. -pi/2 is straight down."""
    norm = v.Norm()
    if norm < UP_SINGULARITY_TOL:
        return 0.0
    return math.asin(max(-1.0, min(1.0, v[2] / norm)))


def is_near_vertical(v, margin=VERTICAL_HOLD_MARGIN):
    """Whether `v` is close enough to vertical that its azimuth is junk."""
    return (math.pi / 2.0) - abs(elevation(v)) < margin


def sync_yaw(prev_yaw, head, margin=VERTICAL_HOLD_MARGIN):
    """
    Track the heading's azimuth, holding it through the vertical singularity.

    Called every tick with the previous value. Away from vertical this is
    just the heading's own azimuth. Within `margin` of vertical it returns
    `prev_yaw` unchanged, because there is no azimuth to read there - and
    that held value is what keeps both frame variants continuous while the
    GROUND_PERP lock drives the head straight down.

    Holding rather than freezing at the boundary matters on the way back
    out: the operator tips the head up again along roughly the azimuth it
    went down at, so the held value is still the right one to resume from.
    """
    if is_near_vertical(head, margin):
        return prev_yaw
    return azimuth(head)


def control_basis(tip_frame, yaw, levelled):
    """
    Build the control frame: a kdl.Rotation with columns (forward, left, up).

    `yaw` is the caller's held azimuth (see sync_yaw); `levelled` selects the
    gravity-locked variant. Right-handed and orthonormal in both variants -
    left is derived as up x forward from two perpendicular unit vectors, so
    it cannot come out skewed however degenerate the inputs were.

    Note what is NOT read: the tip frame's local x and y. Only its +z (the
    heading) is used, which is precisely why spinning joint6 - a pure
    rotation about that +z - leaves this frame untouched.
    """
    world_up = kdl.Vector(0.0, 0.0, 1.0)

    if levelled:
        # No projection to go singular: forward comes straight from the held
        # azimuth and up is world up exactly, so this variant is well
        # conditioned at every heading, vertical included.
        forward = kdl.Vector(math.cos(yaw), math.sin(yaw), 0.0)
        up = world_up
    else:
        forward = tip_frame.M.UnitZ()
        if is_near_vertical(forward):
            # Project the HELD azimuth rather than world up. Both give the
            # same direction - they agree to 1e-6 deg everywhere both are
            # defined, so switching between them is continuous - but only
            # this one is STABLE here.
            #
            # Projecting world up near vertical divides out an almost-zero
            # horizontal component of the heading, so its direction is set
            # by whatever noise is in that component. Measured against the
            # 0.04 deg of orientation scatter a solve actually produces, the
            # world-up projection swings 44-82 deg tick to tick while this
            # one stays inside 7. That spin was not cosmetic: it rotated
            # left and up under the operator's hands every tick, so holding
            # a translation key walked the end effector round a tiny circle
            # instead of along a line, and "I can't move sideways while
            # facing the ground" was the result.
            #
            # `yaw` is frozen through this whole band by sync_yaw, which is
            # what makes it stable - the two use the same test on purpose.
            held = kdl.Vector(math.cos(yaw), math.sin(yaw), 0.0)
            raw_up = held - forward * kdl.dot(held, forward)
            if forward[2] > 0.0:
                # Heading above the horizon rather than below it: flip to
                # the sense world up would have given, so the frame does not
                # invert at the hand-over.
                #
                # The test is on FORWARD's vertical component, not on
                # raw_up's. raw_up[2] is the obvious-looking choice and it
                # is exactly wrong here: it goes as sin(t)cos(t) in the tilt
                # t away from vertical, so at the pole it is zero plus
                # noise and its sign flips from one tick to the next. That
                # inverted `left` and `up` every tick, which cancelled the
                # motion to a net 0.01 mm over 12 ticks - the arm buzzing in
                # place instead of translating. forward[2] is +/-1 in this
                # whole band, so it cannot flip on noise.
                raw_up = kdl.Vector(-raw_up[0], -raw_up[1], -raw_up[2])
        else:
            raw_up = world_up - forward * kdl.dot(world_up, forward)

        if raw_up.Norm() < UP_SINGULARITY_TOL:
            up = kdl.Vector(math.cos(yaw), math.sin(yaw), 0.0)
        else:
            up = raw_up / raw_up.Norm()

    left = up * forward          # cross product; see REP-103 x-fwd y-left z-up
    left.Normalize()
    return kdl.Rotation(forward, left, up)


def camera_basis(tip_frame, tip_to_camera):
    """
    Build the MOVE frame from the wrist camera: columns (forward, left, up).

    forward is the camera's line of sight, left is left in its picture and
    up is up in its picture, so a push on the Move stick goes the way it
    looks on the cameras window. `tip_to_camera` is the fixed rotation from
    the tip frame to the camera's optical frame (REP-103 optical: +z looks,
    +x is image right, +y is image DOWN), taken from the URDF once.

    This is deliberately the opposite choice from control_basis, which reads
    only the heading so that spinning joint6 cannot roll it. The camera
    rolls with joint6, so a frame that did not roll with it disagreed with
    the picture the moment the head was spun (user request, 2026-09-30).
    It is also never singular: it comes from a rotation, not a projection,
    so pointing straight down needs no held azimuth.
    """
    cam = tip_frame.M * tip_to_camera
    x, y, z = cam.UnitX(), cam.UnitY(), cam.UnitZ()
    return kdl.Rotation(z, -x, -y)


def gripper_camera():
    """
    Stand a camera on the gripper, for a description that has none.

    Returns its tip -> optical rotation: none at all. The tip frame read as
    an optical frame (REP-103: +z looks, +x is image right, +y is image
    down) looks along the heading with the tip's -y as up in its picture,
    which on the flexible gripper points out of the face away from its
    boss. See the module docstring for why that axis.
    """
    return kdl.Rotation()


def aim_joints_for_lock(elevation_of, q, limits, lock, ladder,
                        iterations=80, max_step=0.15):
    """
    Find joint angles that put the heading at elevation `lock`, or None.

    This is how a heading lock is ACQUIRED, and it is deliberately not an
    IK problem. Acquiring one by asking IK to rotate the tool while holding
    the EE position exactly is what the first version did, and on this arm
    it does not work: holding position pins the parallel-pitch joint, the
    ladder bisects down to a step so small the arm would take minutes to
    arrive, and the ground-parallel lock at the home pose simply stalls
    about 14 deg short with joint4 against its +2.88 stop. Measured.

    Driving the joints that AIM the head has no such failure mode - there is
    no IK to fail. One joint is not enough, though: the nod's axis is not
    perpendicular to the heading in general, so it sweeps a small circle,
    and from the myCobot's home pose that circle bottoms out at -84 deg. A
    nod-only acquisition of the ground-facing lock runs to the joint stop
    without ever reaching -90.

    Newton on elevation, with a MINIMUM-NORM step, rather than a search over
    a grid. The grid came first and was bad at both jobs it had: 423 ms per
    press - twenty control ticks, inside the /joy callback - and it still
    failed to find a solution for the level lock from 38 of 60 sampled
    poses, which is exactly the "sometimes I have to move the arm first"
    the operator reported. It was not a reachability limit: Newton solves
    400 of 400 of the same poses using the same two joints, in 1.3 ms.

    Minimum-norm is what keeps the move small without having to search for
    the smallest one: the step is spread across the allowed joints in
    proportion to how much each actually changes elevation, so the wrist -
    which changes it most per radian - does most of the work.

    `ladder` is a sequence of joint-index groups tried in order, widening
    only when a narrower one fails. Measured over 400 poses, the wrist pair
    alone suffices 389 times, so the arm almost never swings its shoulder
    to take a lock; the wider rungs exist for the handful of poses where the
    wrist genuinely cannot get there.
    """
    for joints in ladder:
        reached = _newton_to_elevation(elevation_of, q, limits, lock, joints,
                                       iterations, max_step)
        if reached is not None:
            return reached
    return None


def _newton_to_elevation(elevation_of, q, limits, lock, joints,
                         iterations, max_step):
    """One rung of aim_joints_for_lock's ladder. None if it does not land."""
    current = list(q)
    for _ in range(iterations):
        here = elevation_of(current)
        error = lock - here
        if abs(error) <= LOCK_ACQUIRE_TOL:
            return current

        # Numeric gradient of elevation wrt each allowed joint. Cheap - one
        # FK per joint per iteration, against the ~98000 the grid needed.
        gradient = []
        for j in joints:
            probe = list(current)
            probe[j] += GRADIENT_STEP
            gradient.append((elevation_of(probe) - here) / GRADIENT_STEP)

        norm = sum(g * g for g in gradient)
        if norm < 1e-10:
            # Elevation is momentarily insensitive to every allowed joint -
            # a flat spot, not necessarily a dead end. Nudge off it rather
            # than dividing by nothing, and let the next iteration look
            # again.
            for j in joints:
                current[j] = min(max(current[j] + FLAT_SPOT_NUDGE,
                                     limits[j][0]), limits[j][1])
            continue

        scale = error / norm
        for j, g in zip(joints, gradient):
            step = min(max(scale * g, -max_step), max_step)
            current[j] = min(max(current[j] + step, limits[j][0]),
                             limits[j][1])

    return current if abs(lock - elevation_of(current)) <= LOCK_ACQUIRE_TOL \
        else None


def slew_toward_lock(rot, lock, yaw, max_angle):
    """
    Turn `rot` up to `max_angle` toward a heading elevation of `lock`.

    A heading lock is a SLEW, not a snap. Engaging one 38 deg away - which
    is what LOCK_DOWN is from the myCobot's home pose - and demanding it in
    a single tick asks for far more joint motion than the per-tick step
    ceiling permits, so every bisection level and every relaxation rung in
    _tick_head would be rejected together and the arm would simply refuse
    to move. Handing back a bounded step instead lets the lock ride the same
    ladder as any other commanded rotation, and lets that ladder shrink it
    further if even this step does not fit.

    Only ELEVATION is driven. Azimuth is read off `rot`'s own heading and
    reproduced in the target, so a joint1 turn (measured: pure azimuth,
    elevation untouched) still swings the head freely under an active lock.
    `yaw` stands in for that azimuth only while the heading is too close to
    vertical to have one - the pass a LOCK_DOWN engagement has to make.

    Tool spin survives because the result is `delta * rot` with delta a
    rotation about an axis perpendicular to the heading: the whole frame is
    carried rigidly, so the twist about its own +z is never singled out.
    """
    head = rot.UnitZ()
    az = yaw if is_near_vertical(head) else azimuth(head)
    horizontal = math.cos(lock)
    target = kdl.Vector(math.cos(az) * horizontal,
                        math.sin(az) * horizontal,
                        math.sin(lock))

    angle = math.acos(max(-1.0, min(1.0, kdl.dot(head, target))))
    if angle < UP_SINGULARITY_TOL:
        return rot                      # already there; pin it

    axis = head * target
    if axis.Norm() < UP_SINGULARITY_TOL:
        # Exactly antiparallel - head straight up under LOCK_DOWN, say. The
        # cross product cannot name an axis, but any axis perpendicular to
        # the heading turns it the full 180 deg eventually; which one only
        # picks the side it swings through. Same least-parallel-seed trick
        # joint_edit_markers.axis_quaternion uses.
        seed = kdl.Vector(0, 0, 1) if abs(head[2]) < 0.9 else kdl.Vector(1, 0, 0)
        axis = head * seed
    axis.Normalize()

    return kdl.Rotation.Rot(axis, min(angle, max_angle)) * rot


def _arrow(frame_id, ns, marker_id, direction, length, rgba):
    """One triad arrow, from the frame origin along a local axis."""
    marker = Marker()
    marker.header.frame_id = frame_id
    marker.ns = ns
    marker.id = marker_id
    marker.type = Marker.ARROW
    marker.action = Marker.ADD
    marker.frame_locked = True
    marker.points = [
        Point(x=0.0, y=0.0, z=0.0),
        Point(x=direction[0] * length,
              y=direction[1] * length,
              z=direction[2] * length),
    ]
    # In the two-point form scale is (shaft diameter, head diameter, head
    # length); a head length of 0 means "pick one", which is what we want.
    marker.scale.x = SHAFT_DIAMETER
    marker.scale.y = HEAD_DIAMETER
    marker.scale.z = 0.0
    (marker.color.r, marker.color.g,
     marker.color.b, marker.color.a) = rgba
    return marker


def clear_markers():
    """Build a MarkerArray that removes the triad and its label."""
    marker = Marker()
    marker.action = Marker.DELETEALL
    return MarkerArray(markers=[marker])


def frame_markers(frame_id, ns, label):
    """
    Build the control-frame triad and its state label as a MarkerArray.

    Everything here is anchored at the ORIGIN of `frame_id` and points along
    that frame's OWN axes, so the arrows are constant geometry and the TF
    broadcast is the only thing that has to move. That is why this takes a
    label and nothing else about the pose: republish it when the text
    changes, and let TF carry the turning.

    Same conventions as arm_teleop's enclosure_markers - one namespace,
    integer ids, frame_locked, and a zero stamp meaning "use the latest
    transform" rather than a stamp that can fall outside the TF buffer.
    """
    markers = [
        _arrow(frame_id, ns, 0, (1.0, 0.0, 0.0), FORWARD_LENGTH, FORWARD_COLOR),
        _arrow(frame_id, ns, 1, (0.0, 1.0, 0.0), SIDE_LENGTH, LEFT_COLOR),
        _arrow(frame_id, ns, 2, (0.0, 0.0, 1.0), SIDE_LENGTH, UP_COLOR),
    ]

    text = Marker()
    text.header.frame_id = frame_id
    text.ns = ns
    text.id = 3
    text.type = Marker.TEXT_VIEW_FACING
    text.action = Marker.ADD
    text.frame_locked = True
    text.pose.position.z = LABEL_HEIGHT
    text.pose.orientation.w = 1.0
    text.scale.x = LABEL_SPACE
    text.scale.z = LABEL_SIZE
    text.color.r = text.color.g = text.color.b = 0.95
    text.color.a = 0.95
    text.text = label
    markers.append(text)

    return MarkerArray(markers=markers)
