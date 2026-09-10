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
"""
import numpy as np
import PyKDL as kdl
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import JointState, Joy
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint
from urdf_parser_py.urdf import URDF

# /joy axis indices - see the contract table in arm_teleop_README.md.
# Every input device in this package agrees on this layout.
AXIS_LINEAR = (0, 1, 2)   # x, y, z
AXIS_ANGULAR = (3, 4, 5)  # roll, pitch, yaw
NUM_AXES = 6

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

# rad - how far the plant may fall behind the command before we stop adding
# to it. Sized well above normal tracking lag (a myCobot 280 at full jog
# speed sits around 0.02-0.05 rad behind, most of it the ~20 ms firmware
# round-trip) and well below anything that reads as "the arm is not doing
# what it was told". Only consulted when closed_loop is on, since open-loop
# has no measurement to compare against.
MAX_COMMAND_DIVERGENCE = 0.35

# /joy button index that halts the arm. Latching: press once to stop, again
# to resume. A hold-to-run deadman is the safer pattern for a real pendant,
# but on a keyboard it would mean holding a key for every second of every
# jog, and an operator who tapes that key down is worse than no deadman.
BUTTON_HALT = 6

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

# When the full per-tick step doesn't fit under the step ceiling, retry at
# half the Cartesian delta, then a quarter, etc., accepting the largest one
# that does fit - so the arm slows down near a kinematically awkward pose
# instead of freezing at it. With a correctly built chain this rarely
# triggers mid-workspace (a 3 s jog from the home pose needs it on 0 of 150
# ticks); it earns its keep at the edges of the reachable set, where holding
# orientation fixed genuinely costs a lot of joint motion per millimetre.
BISECT_ATTEMPTS = 8  # scales tried: 1, 1/2, 1/4, ..., down to 1/128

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


def build_chain(robot, base_link, tip_link):
    """
    KDL chain from base_link to tip_link, plus per-joint limits.

    Walks tip -> base through the URDF's child->joint map, which is
    unambiguous (a link has exactly one parent joint) unlike walking
    downward from the base.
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

    chain = kdl.Chain()
    for j in joints:
        xyz = j.origin.xyz if j.origin and j.origin.xyz else [0.0, 0.0, 0.0]
        rpy = j.origin.rpy if j.origin and j.origin.rpy else [0.0, 0.0, 0.0]
        frame = kdl.Frame(kdl.Rotation.RPY(*rpy), kdl.Vector(*xyz))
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
            kj = kdl.Joint(j.name, frame.p, frame.M * kdl.Vector(*j.axis),
                           kdl.Joint.RotAxis)
        elif j.type == 'prismatic':
            kj = kdl.Joint(j.name, frame.p, frame.M * kdl.Vector(*j.axis),
                           kdl.Joint.TransAxis)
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
    def __init__(self):
        super().__init__('cartesian_teleop')

        self.declare_parameter('robot_description', '')
        self.declare_parameter('base_link', 'base_link')
        self.declare_parameter('tip_link', 'ee_mount')
        self.declare_parameter('linear_scale', 0.10)    # m/s at full deflection
        self.declare_parameter('angular_scale', 0.5)    # rad/s at full deflection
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
        # Workspace box in base_link. Defaults are deliberately wide enough to
        # never bind; set them to something real before driving hardware.
        self.declare_parameter('ee_bounds_min', [-10.0, -10.0, -10.0])
        self.declare_parameter('ee_bounds_max', [10.0, 10.0, 10.0])

        urdf_xml = self.get_parameter('robot_description').value
        if not urdf_xml:
            raise RuntimeError(
                "the 'robot_description' parameter is empty - launch this node "
                'with the URDF, as arm_bringup/launch/teleop.launch.py does')

        base = self.get_parameter('base_link').value
        tip = self.get_parameter('tip_link').value
        self.linear_scale = self.get_parameter('linear_scale').value
        self.angular_scale = self.get_parameter('angular_scale').value
        self.closed_loop = self.get_parameter('closed_loop').value
        w = float(self.get_parameter('orientation_weight').value)
        self.ee_min = np.array(self.get_parameter('ee_bounds_min').value, dtype=float)
        self.ee_max = np.array(self.get_parameter('ee_bounds_max').value, dtype=float)

        robot = URDF.from_xml_string(urdf_xml)
        (self.chain, self.joint_names, self.limits,
         velocities) = build_chain(robot, base, tip)
        self.n = self.chain.getNrOfJoints()
        self.max_step = [(v if v else DEFAULT_JOINT_VELOCITY) / TICK_RATE_HZ
                         for v in velocities]

        # PyKDL holds these by reference without owning them: a solver passed
        # as a temporary into another solver's constructor gets garbage
        # collected and the process segfaults later. Keep them as attributes.
        self.fk_solver = kdl.ChainFkSolverPos_recursive(self.chain)
        # L weights the pose error as [x, y, z, rx, ry, rz]. LMA fixes its
        # weights at construction, so the relaxation ladder has to be a list
        # of solvers built up front rather than one solver retuned per tick.
        # self.ik_solvers[0] is the exact rung and is the only one normal
        # mid-workspace jogging ever uses.
        self.task_weights = np.array([1.0, 1.0, 1.0, w, w, w])
        self.ik_solvers = [
            kdl.ChainIkSolverPos_LMA(self.chain, np.array([1.0, 1.0, 1.0, r, r, r]))
            for r in (w,) + ORIENTATION_RELAXATION]
        self.ik_solver = self.ik_solvers[0]   # the exact rung

        # Latest measured joint state, for closed_loop seeding.
        self.q_meas = None

        self.target = None      # kdl.Frame - the commanded EE pose
        self.q_cmd = None       # last commanded joint solution, and the IK seed
        self.axes = [0.0] * NUM_AXES
        self.last_joy_time = None
        self.last_js_time = None
        self.halted = False
        self.prev_halt_button = 0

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

        self.dt = 1.0 / TICK_RATE_HZ
        self.create_timer(self.dt, self._tick)

        self.get_logger().info(
            f'cartesian_teleop: {base} -> {tip}, {self.n} joints '
            f'{self.joint_names}, {TICK_RATE_HZ:.0f} Hz, '
            f'{self.linear_scale} m/s / {self.angular_scale} rad/s full scale, '
            f'orientation_weight={w} '
            f'(+{len(ORIENTATION_RELAXATION)} relaxation rungs), '
            f'seeding={"closed-loop" if self.closed_loop else "open-loop"}. '
            'Waiting for /joint_states to seed the target pose.')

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

        halt = msg.buttons[BUTTON_HALT] if len(msg.buttons) > BUTTON_HALT else 0
        if halt and not self.prev_halt_button:
            self.halted = not self.halted
            self.get_logger().warn(
                'HALTED - press again to resume' if self.halted
                else 'resuming')
        self.prev_halt_button = halt

    def _on_joint_states(self, msg):
        """Record measured state, and seed the target pose from the first one."""
        try:
            q = [msg.position[msg.name.index(n)] for n in self.joint_names]
        except (ValueError, IndexError):
            return  # not all our joints in this message yet
        self.q_meas = q
        self.last_js_time = self.get_clock().now()
        if self.q_cmd is not None:
            return
        self.q_cmd = q
        self.target = self._fk(q)
        p = self.target.p
        self.get_logger().info(
            f'seeded from /joint_states: EE at '
            f'({p[0]:.3f}, {p[1]:.3f}, {p[2]:.3f}). Ready to jog. '
            f'(this should agree with the ee_mount frame in RViz - if it '
            f'does not, the kinematic chain is wrong)')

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

    def _plant_has_diverged(self):
        """Stop adding to a command the arm is visibly not following."""
        if not self.closed_loop or self.q_meas is None:
            return False
        gap = max(abs(a - b) for a, b in zip(self.q_cmd, self.q_meas))
        if gap <= MAX_COMMAND_DIVERGENCE:
            return False
        self.get_logger().error(
            f'commanded and measured joints differ by {gap:.2f} rad - '
            'holding. The arm is not following; check for a stalled servo, a '
            'collision, or a saturated bus.', throttle_duration_sec=2.0)
        return True

    # ---- control loop -----------------------------------------------------

    def _tick(self):
        if self.q_cmd is None:
            return

        # Both watchdogs stop us ADDING to the command; they deliberately do
        # not publish anything. The trajectory controller holds its last point
        # on its own, which is the right thing for a position-controlled arm.
        if self._feedback_is_stale() or self._plant_has_diverged():
            return

        axes = self.axes
        joy_age = self._age(self.last_joy_time)
        if self.halted or (joy_age is not None and joy_age > JOY_STALE_TIMEOUT):
            axes = [0.0] * NUM_AXES

        if not any(axes):
            # Nothing commanded. Don't republish - the trajectory controller
            # holds its last point on its own, and streaming duplicate points
            # at it only fights that.
            return

        # Two nested ladders, tried in order, first success wins.
        #
        # Outer: how hard to hold orientation. Rung 0 is exact and is what
        # normal jogging always uses. The looser rungs only run once the
        # exact pose is unreachable at every step size - the parallel-pitch
        # wall described at ORIENTATION_RELAXATION - and trade wrist angle to
        # keep the EE moving along the commanded line.
        #
        # Inner: step size. Try the full commanded step, then progressively
        # smaller fractions, accepting the largest one IK can reach within
        # the per-joint step ceiling, so the arm slows into an awkward pose
        # rather than stopping at it.
        seed = self._ik_seed()
        blocked = 'no reachable step in the commanded direction'
        for rung, solver in enumerate(self.ik_solvers):
            for attempt in range(BISECT_ATTEMPTS):
                cand = self._candidate_target(axes, 0.5 ** attempt)
                q_new, why = self._solve(cand, seed, solver, self.q_cmd)
                if q_new is None:
                    blocked = why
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
                    return

                # A relaxed rung deliberately misses the commanded
                # orientation. Refuse a big jump - that reads as the wrist
                # snapping round - and let the next smaller step try.
                reached = self._fk(q_new)
                slip = kdl.Rotation(reached.M.Inverse() * cand.M).GetRot().Norm()
                if slip > MAX_ORIENTATION_SLIP:
                    blocked = 'would need too much wrist rotation at once'
                    continue

                # Keep the commanded POSITION as the target but resync the
                # orientation to what was actually achieved. Carrying the
                # missed orientation forward instead would leave a debt the
                # next exact solve has to repay, which fails, which relaxes
                # again - measured as 25 deg of orientation leaking into an
                # ordinary mid-workspace jog. Resyncing holds that to 0.6 deg.
                self.target = kdl.Frame(reached.M, cand.p)
                self._accept(q_new)
                self.get_logger().info(
                    f'giving up wrist angle to keep moving ({np.degrees(slip):.1f} '
                    f'deg this tick): {blocked}',
                    throttle_duration_sec=2.0)
                return

        # Nothing worked at any orientation weight or step size. Rate-limited
        # so a key held against a real limit doesn't spam the log, but often
        # enough that "why did it stop" is answerable by watching it.
        self.get_logger().warn(
            f'holding: {blocked}. Rotate the end effector (u/o, i/k, j/l) to '
            'free it - this arm has a single IK branch, so it cannot unwind '
            'itself.',
            throttle_duration_sec=1.0)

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
        # Clamp into the workspace box before IK ever sees it, so an operator
        # leaning on a key can't walk the target somewhere the arm shouldn't
        # go. Clamping the target (not the solution) means the arm stops at
        # the wall and resumes the moment you jog back, with no wind-up.
        p = np.clip([cand.p[0], cand.p[1], cand.p[2]], self.ee_min, self.ee_max)
        cand.p = kdl.Vector(*p)
        ang = [axes[i] * self.angular_scale * self.dt * scale for i in AXIS_ANGULAR]
        if any(ang):
            cand.M = kdl.Rotation.RPY(*ang) * cand.M
        return cand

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
        for i in range(self.n):
            if abs(q[i] - step_ref[i]) > self.max_step[i]:
                return None, (f'{self.joint_names[i]} would exceed its '
                              f'velocity limit this tick')
        return q, None

    def _publish(self, q):
        msg = JointTrajectory()
        msg.joint_names = self.joint_names
        pt = JointTrajectoryPoint()
        pt.positions = [float(v) for v in q]
        # Two ticks out, so the controller interpolates toward the point
        # rather than stepping to it.
        horizon = 2.0 * self.dt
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
