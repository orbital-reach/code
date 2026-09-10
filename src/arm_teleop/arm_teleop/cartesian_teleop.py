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
from sensor_msgs.msg import JointState, Joy
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint
from urdf_parser_py.urdf import URDF

# /joy axis indices - see the contract table in arm_teleop_README.md.
# Every input device in this package agrees on this layout.
AXIS_LINEAR = (0, 1, 2)   # x, y, z
AXIS_ANGULAR = (3, 4, 5)  # roll, pitch, yaw
NUM_AXES = 6

TICK_RATE_HZ = 50.0
JOY_STALE_TIMEOUT = 0.5   # s - dead input must stop the arm, not latch it

# Reject an IK solution needing a bigger joint step than this in one tick.
# 0.04 rad per 20 ms tick is 2.0 rad/s, matching the URDF's joint velocity
# limit. It does two jobs: enforcing that speed limit, and catching LMA
# converging onto a different IK branch (an elbow flip), which shows up as
# a large discontinuous step.
MAX_JOINT_STEP = 0.04

# When the full per-tick step doesn't fit under MAX_JOINT_STEP, retry at
# half the Cartesian delta, then a quarter, etc., accepting the largest one
# that does fit - so the arm slows down near a kinematically awkward pose
# instead of freezing at it. With a correctly built chain this rarely
# triggers mid-workspace (a 3 s jog from the home pose needs it on 0 of 150
# ticks); it earns its keep at the edges of the reachable set, where holding
# orientation fixed genuinely costs a lot of joint motion per millimetre.
BISECT_ATTEMPTS = 8  # scales tried: 1, 1/2, 1/4, ..., down to 1/128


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
    return chain, names, limits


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
        self.chain, self.joint_names, self.limits = build_chain(robot, base, tip)
        self.n = self.chain.getNrOfJoints()

        # PyKDL holds these by reference without owning them: a solver passed
        # as a temporary into another solver's constructor gets garbage
        # collected and the process segfaults later. Keep them as attributes.
        self.fk_solver = kdl.ChainFkSolverPos_recursive(self.chain)
        # L weights the pose error as [x, y, z, rx, ry, rz].
        self.task_weights = np.array([1.0, 1.0, 1.0, w, w, w])
        self.ik_solver = kdl.ChainIkSolverPos_LMA(self.chain, self.task_weights)

        # Latest measured joint state, for closed_loop seeding.
        self.q_meas = None

        self.target = None      # kdl.Frame - the commanded EE pose
        self.q_cmd = None       # last commanded joint solution, and the IK seed
        self.axes = [0.0] * NUM_AXES
        self.last_joy_time = None

        self.traj_pub = self.create_publisher(
            JointTrajectory, '/arm_trajectory_controller/joint_trajectory', 10)
        self.create_subscription(Joy, '/joy', self._on_joy, 10)
        self.create_subscription(
            JointState, '/joint_states', self._on_joint_states, 10)

        self.dt = 1.0 / TICK_RATE_HZ
        self.create_timer(self.dt, self._tick)

        self.get_logger().info(
            f'cartesian_teleop: {base} -> {tip}, {self.n} joints '
            f'{self.joint_names}, {TICK_RATE_HZ:.0f} Hz, '
            f'{self.linear_scale} m/s / {self.angular_scale} rad/s full scale, '
            f'orientation_weight={w}, '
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

    def _on_joint_states(self, msg):
        """Record measured state, and seed the target pose from the first one."""
        try:
            q = [msg.position[msg.name.index(n)] for n in self.joint_names]
        except (ValueError, IndexError):
            return  # not all our joints in this message yet
        self.q_meas = q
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

    def _seed(self):
        """Joint vector the IK solves from, and that step limits measure against."""
        if self.closed_loop and self.q_meas is not None:
            return self.q_meas
        return self.q_cmd

    # ---- control loop -----------------------------------------------------

    def _tick(self):
        if self.q_cmd is None:
            return

        axes = self.axes
        if self.last_joy_time is not None:
            age = (self.get_clock().now() - self.last_joy_time).nanoseconds / 1e9
            if age > JOY_STALE_TIMEOUT:
                axes = [0.0] * NUM_AXES

        if not any(axes):
            # Nothing commanded. Don't republish - the trajectory controller
            # holds its last point on its own, and streaming duplicate points
            # at it only fights that.
            return

        # Try the full commanded step first, then progressively smaller
        # fractions of it, accepting the largest one IK can actually reach
        # within MAX_JOINT_STEP. Only holds position if even the smallest
        # fraction is unreachable (a real joint limit or IK failure).
        seed = self._seed()
        for attempt in range(BISECT_ATTEMPTS):
            scale = 0.5 ** attempt
            cand = self._candidate_target(axes, scale)
            q_new = self._solve(cand, seed)
            if q_new is not None:
                # Track the pose we were AIMING for (cand), not FK(q_new).
                # LMA converges to a tolerance, not exactly, so the two
                # differ slightly each tick. Resyncing the target to
                # FK(q_new) bakes that residual in and lets it compound;
                # keeping the target in Cartesian space means a pure
                # rotation leaves cand.p untouched by construction, so
                # position stays exact however long the key is held.
                # Measured over a 3 s roll: 0.0002 mm of EE translation.
                self.target = cand
                self.q_cmd = q_new
                self._publish(q_new)
                return

        # Every bisection level failed - held position. Rate-limited so a
        # key held against a real limit doesn't spam the log, but frequent
        # enough that "why did it stop" is answerable by watching it.
        self.get_logger().warn(
            'holding: no reachable step in the commanded direction '
            '(joint limit or local kinematic singularity)',
            throttle_duration_sec=1.0)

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

    def _solve(self, target, seed):
        """IK for target, seeded from `seed`. None if unusable."""
        q_out = kdl.JntArray(self.n)
        if self.ik_solver.CartToJnt(self._to_jnt(seed), target, q_out) < 0:
            return None
        q = [q_out[i] for i in range(self.n)]
        for i, (lo, hi) in enumerate(self.limits):
            if q[i] < lo or q[i] > hi:
                return None
        if max(abs(q[i] - seed[i]) for i in range(self.n)) > MAX_JOINT_STEP:
            return None
        return q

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
