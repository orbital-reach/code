#!/usr/bin/env python3
"""
Open and close the gripper from /joy.

  keyboard_teleop --/joy--> gripper_teleop --JointTrajectory--> gripper_controller

A separate node from cartesian_teleop, on purpose. That node keeps its four
modes in one process because it is the only writer of the arm's q_cmd, and a
mode switch must not hand a stale command across a topic boundary. None of
that reaches the gripper: it has its own joint, its own controller and its
own command, and nothing the arm does changes where the jaws are. Keeping it
out also leaves cartesian_teleop gripper-agnostic, so the bare arm
(end_effector:=none) runs exactly the node it always did.

Two controls, both appended to the /joy contract (arm_teleop_README.md):

  button 14  gripper_toggle   open fully, or close fully. A press while the
                              jaws are travelling reverses them.
  axis 9     gripper          hold to open (+) or close (-) gradually, at a
                              speed proportional to the deflection - a
                              gamepad trigger. Overrides a toggle in flight.

And PARK (cartesian_teleop, D-035 amended 2026-11-11) closes them before
the arm moves: it asks on TOOL_REST_TOPIC, they close fully, as a toggle
does, and once they are there (and REST_SETTLE_S after) this answers on
TOOL_RESTED_TOPIC, which is what PARK waits for. A halt, a toggle, a hold or
assisted mode's own command cancels the answer, as each cancels the other's
stroke; PARK asks again while it waits.

And it says what it is doing, on GRIPPER_STATE_TOPIC (latched, sent only
when it changes): OPENING or CLOSING while this node moves its command that
way, whatever moved it (the toggle, the hold, assisted mode, PARK), and IDLE
otherwise. The station lights OPEN or CLOSE from it. It is the COMMAND, not
the jaws, on purpose: with the jaws already round something, holding CLOSE
moves the command on toward closed with little or nothing to see (the user,
2026-11-21: "they are just squeezing it tighter"), and that is the case the
light is for. Once the command is at closed, holding on sends nothing more,
and it says IDLE. The real flexible gripper's jaws start 0.13-0.2 s after
each command and run ~0.27 s behind the station's stream (MEASURED
2026-10-13, docs/gripper-handoff.md, "The jaws, read while they move"), so
CLOSING should end about 0.27 s before they stop: inferred, as the two were
never timed together. The adaptive gripper's are not measured.

Why not button 5, "grasp": that stays reserved for the assisted-mode
sequencer's grasp STEP, which will want to decide for itself when to close.
Same precedent as button 3, which JOINT_EDIT and HEAD also stayed off.

It follows cartesian_teleop's rules rather than inventing its own:

  - halt (/arm_teleop/halted, latched, published by cartesian_teleop - the
    one authority on it) stops the jaws and cancels a toggle in flight;
  - stale /joy zeroes the hold axis but lets a toggle finish. A toggle is a
    GOAL, finite and limit-clamped, which is how cartesian_teleop treats
    HOME and ring drags: staleness exists so a dead input cannot latch a
    RATE, and a goal is not one;
  - stale /joint_states holds - nothing is published;
  - the command moves at speed_share of the URDF velocity limit, with a
    one-tick trajectory horizon. speed_share defaults to
    JOINT_SPEED_HEADROOM, for the reasons given there, and can be changed on
    a running node; the real flexible gripper's own is in
    arm_hardware/config/mycobot_teleop.yaml, from its measured jaws.

Where the joint's limits and speed come from: robot_description, never a
constant here, so re-measuring the gripper means editing its YAML only.
Closed is JOINT_LIMIT_MARGIN above the lower limit and open that far below
the upper, never the limits themselves - see that constant in
cartesian_teleop for why. That range
maps onto pymycobot's 0 = closed, 100 = open; the log reports "% open" on
that scale.

Physically HOLDING something in Gazebo is not solved here. gz does not
enforce <effort> on a position-commanded joint (docs/gazebo-physics.md
section 2), so closing on a rigid object pushes with unbounded force. The
jaws open and close correctly; grasping a simulated object is follow-up work.
"""
from arm_teleop.assist import GRIP_CLOSE, GRIP_OPEN, GRIPPER_COMMAND_TOPIC
from arm_teleop.cartesian_teleop import (DEFAULT_JOINT_VELOCITY, GOAL_REACHED,
                                         JOINT_LIMIT_MARGIN,
                                         JOINT_SPEED_HEADROOM,
                                         JOINT_STATE_TIMEOUT, JOY_STALE_TIMEOUT,
                                         TICK_RATE_HZ, TOOL_REST_TOPIC,
                                         TOOL_RESTED_TOPIC)
from rcl_interfaces.msg import SetParametersResult
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, qos_profile_sensor_data, QoSProfile
from sensor_msgs.msg import JointState, Joy
from std_msgs.msg import Bool, Empty, String
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint
from urdf_parser_py.urdf import URDF

# /joy indices this node consumes. cartesian_teleop's own button table notes
# that these are taken, so they are not handed out twice.
BUTTON_GRIPPER_TOGGLE = 14   # f
AXIS_GRIPPER = 9             # r opens (+), v closes (-)
# s - how long after the command reaches closed this tells PARK the jaws
# are closed. The real flexible gripper's jaws trail every command by
# 0.13-0.2 s (MEASURED 2026-10-13, docs/gripper-handoff.md, "The jaws, read
# while they move"); the adaptive gripper's are not measured.
REST_SETTLE_S = 0.2
# What this node is doing to the jaws' command, one word, latched: the
# station's OPEN and CLOSE are lit from it (control_panel's GRIPPER_LIT).
GRIPPER_STATE_TOPIC = '/arm_teleop/gripper_state'
GRIPPER_OPENING = 'OPENING'
GRIPPER_CLOSING = 'CLOSING'
GRIPPER_IDLE = 'IDLE'
GRIPPER_STATES = (GRIPPER_OPENING, GRIPPER_CLOSING, GRIPPER_IDLE)


def gripper_joint_limits(robot, name):
    """(lower, upper, velocity) of the commanded gripper joint, from the URDF."""
    joint = next((j for j in robot.joints if j.name == name), None)
    if joint is None:
        raise RuntimeError(
            f"robot_description has no joint '{name}' - is a gripper fitted? "
            'With end_effector:=none there is nothing for this node to drive, '
            'and the launch files do not start it.')
    if joint.type not in ('revolute', 'prismatic') or joint.limit is None:
        raise RuntimeError(
            f"'{name}' is a {joint.type} joint without limits - the gripper "
            'joint needs a range to know what open and closed mean')
    if joint.mimic is not None:
        raise RuntimeError(
            f"'{name}' mimics '{joint.mimic.joint}' and has no command "
            'interface - point this node at the joint it mimics')
    return joint.limit.lower, joint.limit.upper, joint.limit.velocity or None


class GripperTeleop(Node):
    """Turn a toggle button and a hold axis into gripper position commands."""

    def __init__(self, **kwargs):
        # kwargs go straight to rclpy's Node, as for CartesianTeleop, so a
        # test can hand in parameter_overrides.
        super().__init__('gripper_teleop', **kwargs)
        self.declare_parameter('robot_description', '')
        self.declare_parameter('joint', 'gripper_joint')
        self.declare_parameter('trajectory_topic',
                               '/gripper_controller/joint_trajectory')
        # The share of the URDF velocity limit the command moves at.
        self.declare_parameter('speed_share', JOINT_SPEED_HEADROOM)

        urdf_xml = self.get_parameter('robot_description').value
        if not urdf_xml:
            raise RuntimeError(
                "the 'robot_description' parameter is empty - launch this node "
                'with the URDF, as arm_gazebo/launch/sim_teleop.launch.xml does')
        self.joint = self.get_parameter('joint').value
        self.lower, self.upper, velocity = gripper_joint_limits(
            URDF.from_xml_string(urdf_xml), self.joint)
        if self.upper - self.lower <= 2.0 * JOINT_LIMIT_MARGIN:
            raise RuntimeError(
                f"'{self.joint}' has a range of {self.upper - self.lower:.4f} rad, "
                f'too small to keep {JOINT_LIMIT_MARGIN} rad off both limits')
        # The jaws shut ON the lower limit were the first joint seen to freeze
        # there in Gazebo - about 0.5 mm at the fingertips.
        self.closed = self.lower + JOINT_LIMIT_MARGIN
        self.open = self.upper - JOINT_LIMIT_MARGIN
        self.velocity = velocity if velocity else DEFAULT_JOINT_VELOCITY
        self.max_step = self._step(self.get_parameter('speed_share').value)
        self.add_on_set_parameters_callback(self._on_set_parameters)

        self.g_cmd = None          # last commanded position
        self.g_meas = None         # last measured position
        self.goal = None           # where a toggle is taking the jaws, or None
        self.holding = False       # whether the hold axis moved them last tick
        self.axis = 0.0
        # Stopped: a latched halt or the enclosure's door holding the arm
        # (/arm_teleop/door_frozen, D-061, amended 2026-11-30), either one.
        self.halted = False
        self.halt_latched = False
        self.door_frozen = False
        # PARK's close (TOOL_REST_TOPIC): whether one is under way, and the
        # ticks left before the answer, once the command is closed.
        self.resting = False
        self.rest_settle = None
        self.prev_buttons = []
        self.last_joy_time = None
        self.last_js_time = None

        self.traj_pub = self.create_publisher(
            JointTrajectory, self.get_parameter('trajectory_topic').value, 10)
        # Best-effort for the same reason cartesian_teleop gives: for both of
        # these only the newest sample is worth having.
        self.create_subscription(Joy, '/joy', self._on_joy,
                                 qos_profile_sensor_data)
        self.create_subscription(JointState, '/joint_states',
                                 self._on_joint_states, qos_profile_sensor_data)
        latched = QoSProfile(depth=1,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(Bool, '/arm_teleop/halted', self._on_halted,
                                 latched)
        # The door holds the jaws as it holds the arm: cartesian_teleop says
        # when, latched, and is the one authority on it, as on halt.
        self.create_subscription(Bool, '/arm_teleop/door_frozen',
                                 self._on_door_frozen, latched)
        # Assisted mode's grasp step (D-053): cartesian_teleop says 'close'
        # when a PICK UP is confirmed and 'open' for a PUT DOWN. The full
        # stroke, as the toggle's, and halt stops it the same way. Reliable
        # and volatile: one decision each, and never replayed to a restart.
        self.create_subscription(String, GRIPPER_COMMAND_TOPIC,
                                 self._on_command, 10)
        # PARK (cartesian_teleop): close before the arm moves, and say when.
        # Volatile both ways, for the same reason as the line above.
        self.create_subscription(Empty, TOOL_REST_TOPIC, self._on_rest, 10)
        self.rested_pub = self.create_publisher(Empty, TOOL_RESTED_TOPIC, 10)
        # What it is doing (GRIPPER_STATE_TOPIC). Latched, so a station opened
        # later hears it, and IDLE at once, so a restarted node puts out any
        # light the one before it left on.
        self.state = None
        self.state_pub = self.create_publisher(String, GRIPPER_STATE_TOPIC,
                                               latched)
        self._report(GRIPPER_IDLE)

        self.dt = 1.0 / TICK_RATE_HZ
        self.create_timer(self.dt, self._tick)
        self.get_logger().info(
            f'gripper_teleop: {self.joint} closed={self.closed:.3f} '
            f'open={self.open:.3f}, {self.max_step * TICK_RATE_HZ:.2f} rad/s. '
            f'/joy button {BUTTON_GRIPPER_TOGGLE} toggles, axis {AXIS_GRIPPER} '
            'opens (+) and closes (-) while held. Waiting for /joint_states.')

    def _step(self, share):
        """Return the per-tick step for a share of the velocity limit."""
        return float(share) * self.velocity / TICK_RATE_HZ

    def _on_set_parameters(self, params):
        """Take a new speed_share at once, so an A/B needs no restart."""
        for p in params:
            if p.name != 'speed_share':
                continue
            if not 0.0 < float(p.value) <= 1.0:
                return SetParametersResult(
                    successful=False, reason='speed_share must be in (0, 1]')
            self.max_step = self._step(p.value)
            self.get_logger().info(
                f'gripper speed now {self.max_step * TICK_RATE_HZ:.2f} rad/s')
        return SetParametersResult(successful=True)

    # ---- callbacks --------------------------------------------------------

    def _on_joy(self, msg: Joy):
        self.last_joy_time = self.get_clock().now()
        # Bounds-checked like every other /joy read: a device that sends
        # fewer axes or buttons reports "not held" and "not pressed".
        self.axis = (float(msg.axes[AXIS_GRIPPER])
                     if len(msg.axes) > AXIS_GRIPPER else 0.0)
        now = (msg.buttons[BUTTON_GRIPPER_TOGGLE]
               if len(msg.buttons) > BUTTON_GRIPPER_TOGGLE else 0)
        was = (self.prev_buttons[BUTTON_GRIPPER_TOGGLE]
               if len(self.prev_buttons) > BUTTON_GRIPPER_TOGGLE else 0)
        self.prev_buttons = list(msg.buttons)
        if now and not was:
            self._toggle()

    def _on_joint_states(self, msg: JointState):
        try:
            i = msg.name.index(self.joint)
        except ValueError:
            return
        if len(msg.position) <= i:
            return
        self.g_meas = float(msg.position[i])
        self.last_js_time = self.get_clock().now()
        if self.g_cmd is None:
            self.g_cmd = self.g_meas
            self.get_logger().info(
                f'gripper at {self.percent_open(self.g_cmd):.0f}% open. Ready.')

    def _on_halted(self, msg: Bool):
        self.halt_latched = bool(msg.data)
        self._stop_changed('HALTED')

    def _on_door_frozen(self, msg: Bool):
        self.door_frozen = bool(msg.data)
        self._stop_changed('DOOR NOT SHUT')

    def _stop_changed(self, why):
        self.halted = self.halt_latched or self.door_frozen
        if self.halted and (self.goal is not None or self.holding):
            self.get_logger().warn(
                f'{why} - gripper stopped at '
                f'{self.percent_open(self.g_cmd):.0f}% open')
        if self.halted:
            # Cancelled, not paused: a toggle pending at the moment of a halt
            # must not resume the instant the halt is released, exactly as
            # cartesian_teleop drops a pending ring drag.
            self.goal = None
            self.holding = False
            self._cancel_rest()

    # ---- control ----------------------------------------------------------

    def percent_open(self, position):
        """Position on pymycobot's scale: 0 = closed, 100 = open."""
        frac = (position - self.closed) / (self.open - self.closed)
        return 100.0 * min(1.0, max(0.0, frac))

    def _reseed(self):
        """
        Start a new motion from where the jaws ARE, not where they were told.

        A closed gripper stopped by an object sits short of its command, and
        a gripper moved by something else has a stale one. Starting from the
        command would make the first tick jump.
        """
        if self.g_meas is not None:
            self.g_cmd = self.g_meas

    def _on_command(self, msg: String):
        """'open' or 'close', fully, from assisted mode (D-053)."""
        word = str(msg.data)
        if word not in (GRIP_OPEN, GRIP_CLOSE):
            self.get_logger().warn(f'{GRIPPER_COMMAND_TOPIC}: "{word}" is not open or close')
            return
        if self.halted or self.g_cmd is None:
            return
        if self.goal is None and not self.holding:
            self._reseed()
        self._cancel_rest()
        self.goal = self.open if word == GRIP_OPEN else self.closed
        self.get_logger().info(f'gripper {"opening" if word == GRIP_OPEN else "closing"} '
                               '(assisted)')

    def _on_rest(self, _msg):
        """PARK: close fully, and answer once the jaws are closed."""
        if self.halted or self.g_cmd is None or self.resting:
            return
        if self.goal is None and not self.holding:
            self._reseed()
        self.goal = self.closed
        self.resting = True
        self.get_logger().info('gripper closing (rest pose)')

    def _cancel_rest(self):
        """Something else now decides where the jaws go: no answer to PARK."""
        self.resting = False
        self.rest_settle = None

    def _toggle(self):
        if self.halted or self.g_cmd is None:
            return
        if self.goal is None and not self.holding:
            self._reseed()
        self._cancel_rest()
        # Judge by where the jaws are HEADING, so a press mid-stroke
        # reverses them rather than repeating the stroke already under way.
        aim = self.goal if self.goal is not None else self.g_cmd
        opening = aim < (self.closed + self.open) / 2.0
        self.goal = self.open if opening else self.closed
        self.get_logger().info('gripper opening' if opening else 'gripper closing')

    def _age(self, stamp):
        if stamp is None:
            return None
        return (self.get_clock().now() - stamp).nanoseconds * 1e-9

    def _tick(self):
        self._report(self._drive())

    def _motion(self, before, after):
        """Which way one step moves the command, as a GRIPPER_STATES word."""
        if after == before:
            return GRIPPER_IDLE
        # By the direction, not by the distance to `closed`: a command
        # reseeded from jaws read past closed opens TOWARD it.
        if (after - before) * (self.closed - self.open) > 0.0:
            return GRIPPER_CLOSING
        return GRIPPER_OPENING

    def _report(self, state):
        """Say what the node is doing, when that changes."""
        if state != self.state:
            self.state = state
            self.state_pub.publish(String(data=state))

    def _drive(self):
        """
        Move the command one tick; return which way, a GRIPPER_STATES word.

        Judged from the step itself, after any _reseed: a hold's first tick
        starts from where the jaws are, and comparing with the command as
        it was before would give a stale command's way, not the hold's.
        """
        if self.g_cmd is None or self.halted:
            return GRIPPER_IDLE
        js_age = self._age(self.last_js_time)
        if js_age is None or js_age > JOINT_STATE_TIMEOUT:
            return GRIPPER_IDLE
        if self.rest_settle is not None:
            self.rest_settle -= 1
            if self.rest_settle <= 0:
                self._cancel_rest()
                self.rested_pub.publish(Empty())
                self.get_logger().info('gripper closed for the rest pose')

        joy_age = self._age(self.last_joy_time)
        axis = self.axis if joy_age is not None and joy_age <= JOY_STALE_TIMEOUT else 0.0
        axis = max(-1.0, min(1.0, axis))

        if axis:
            if not self.holding and self.goal is None:
                self._reseed()
            self.holding = True
            self.goal = None                  # the hold overrides a toggle
            self._cancel_rest()               # and PARK's close
            target = self.open if axis > 0.0 else self.closed
            if (target - self.g_cmd) * axis <= 0.0:
                # Already at or past that end. The jaws start AT `open` (the
                # description starts them one start_margin inside the URDF
                # limit, which is this same margin), so holding "open" there
                # must publish nothing at all rather than nudge them.
                return GRIPPER_IDLE
            step = abs(axis) * self.max_step
        else:
            if self.holding:
                self.holding = False
                self.get_logger().info(
                    f'gripper stopped at {self.percent_open(self.g_cmd):.0f}% open')
            if self.goal is None:
                return GRIPPER_IDLE
            target, step = self.goal, self.max_step

        new = self.g_cmd + max(-step, min(step, target - self.g_cmd))
        if abs(target - new) <= GOAL_REACHED:
            new = target
        moved = self._motion(self.g_cmd, new)
        if new != self.g_cmd:
            self.g_cmd = new
            self._publish(new)
        if self.goal is not None and self.g_cmd == self.goal:
            self.goal = None
            self.get_logger().info(
                'gripper open' if self.g_cmd == self.open else 'gripper closed')
            if self.resting and self.rest_settle is None:
                self.rest_settle = max(1, round(REST_SETTLE_S * TICK_RATE_HZ))
        return moved

    def _publish(self, position):
        msg = JointTrajectory()
        msg.joint_names = [self.joint]
        pt = JointTrajectoryPoint()
        pt.positions = [float(position)]
        # One tick out, as cartesian_teleop._publish does and for the same
        # reason: every point is interpolated from the MEASURED position, so a
        # longer horizon only multiplies the tracking lag.
        pt.time_from_start.sec = int(self.dt)
        pt.time_from_start.nanosec = int((self.dt % 1.0) * 1e9)
        msg.points = [pt]
        self.traj_pub.publish(msg)


def main():
    rclpy.init()
    node = GripperTeleop()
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
