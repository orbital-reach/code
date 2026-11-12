#!/usr/bin/env python3
"""
A joint-selector column and a drag ring, as RViz interactive markers.

    RViz --/joint_jog--> cartesian_teleop --JointTrajectory--> controller

This is an INPUT DEVICE, in the same sense keyboard_teleop is. It holds no
opinion about what the arm should do: it reports "the operator asked for
joint4 to be at this angle" and lets cartesian_teleop decide whether that
is allowed, how fast to get there, and which mode is live. Mode and
selection are read back off latched topics rather than tracked locally, so
this node and the keyboard cannot disagree about which joint is selected.

A column of joint names stands beside the base, base joint at the bottom,
and each name is a button. Clicking one selects that joint, which is also what
switches cartesian_teleop into JOINT_EDIT. The selected joint then carries
a rotation ring, on the arm, at the joint itself, labelled with its name.

WHY THE BUTTONS ARE NOT ON THE JOINTS
-------------------------------------
They started out there - a sphere at each joint origin - and it cannot work
on the arm this was built for. Seen in RViz, measured, on the myCobot 280:

  - Every joint origin sits inside its link housing (~40-50 mm across), so
    an 18-26 mm sphere there is fully buried in the mesh: invisible, and
    RViz cannot pick what it does not draw.
  - joint1 and joint2 share one origin exactly, (0, 0, 131.6) mm. Even
    visible, their two spheres would be one click target.
  - Pushing each sphere out along its own joint axis does not rescue joint1:
    that axis runs up the middle of the column, through link1 and on into
    link2, and the only clear stretch of it is under the floor.

A column in base_link has none of those problems on any arm - nothing can
bury, stack or occlude it into uselessness - and its labels say which joint
is which, which a row of identical spheres never could. The ring still goes
on the real joint, so selecting is abstract but moving is not.

WHY THE RING IS ANCHORED IN THE PARENT LINK
-------------------------------------------
The ring sits at the joint's URDF origin, expressed in the joint's PARENT
link frame, and is frame_locked so TF carries it along with the arm. Unlike
a button, a ring is large enough (RING_SCALE) to clear the housing.

Anchoring in the parent rather than the child is the load-bearing choice.
The parent frame does not rotate when this joint turns, so the ring stays
put while the joint spins underneath it. Anchor in the child instead and
the ring rides the joint it is driving: dragging moves the arm, which moves
the ring, which reports a new pose, which moves the arm - the marker chases
the cursor and the joint runs away. It is also why marker poses never need
republishing here.

The ring spins about the joint's axis rotated into the parent frame, which
is exactly what build_chain() hands the kdl.Joint. Both come from
joint_origin_and_axis() rather than being worked out twice. Mind the frame
the control's orientation is written in, though - see ring_orientation().
"""
from arm_teleop.cartesian_teleop import (chain_joints, joint_origin_and_axis,
                                         MODE_JOINT_EDIT)
from control_msgs.msg import JointJog
from geometry_msgs.msg import Pose
from interactive_markers import InteractiveMarkerServer
import PyKDL as kdl
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, qos_profile_sensor_data, QoSProfile
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from urdf_parser_py.urdf import URDF
from visualization_msgs.msg import InteractiveMarker
from visualization_msgs.msg import InteractiveMarkerControl
from visualization_msgs.msg import InteractiveMarkerFeedback
from visualization_msgs.msg import Marker

# One JointJog goes out per drag event and none in between. There used to be
# a 30 Hz timer re-sending the pending angle until the joint arrived, because
# cartesian_teleop let a goal go stale 0.2 s after its last message, and RViz
# only emits POSE_UPDATE while the mouse is moving. That timer was the worst
# bug in the first user test: when the enclosure guard refused to let the
# joint arrive, it never arrived, so the re-sending never stopped, and the
# goal it kept alive blocked the keyboard too. cartesian_teleop now keeps a
# goal until it is reached or refused, so a still hand strands nothing and
# this node has nothing to keep asking for.

LABEL_HEIGHT = 0.016      # m, text height of an unselected joint's button
LABEL_HEIGHT_SELECTED = 0.021
RING_SCALE = 0.10         # m, drives the size of RViz's generated ring
WHITE = (0.92, 0.92, 0.92, 1.0)
GREEN = (0.30, 0.85, 0.40, 0.95)


def frame_to_pose(frame):
    """Convert a kdl.Frame to a geometry_msgs/Pose."""
    pose = Pose()
    pose.position.x, pose.position.y, pose.position.z = (
        frame.p[0], frame.p[1], frame.p[2])
    (pose.orientation.x, pose.orientation.y,
     pose.orientation.z, pose.orientation.w) = frame.M.GetQuaternion()
    return pose


def pose_to_frame(pose):
    """Convert a geometry_msgs/Pose to a kdl.Frame."""
    return kdl.Frame(
        kdl.Rotation.Quaternion(pose.orientation.x, pose.orientation.y,
                                pose.orientation.z, pose.orientation.w),
        kdl.Vector(pose.position.x, pose.position.y, pose.position.z))


def axis_quaternion(axis):
    """
    Build a quaternion taking local +x onto `axis`.

    RViz's ROTATE_AXIS control turns about its own local x, so this is what
    aims the ring at the joint. The second basis vector is arbitrary - the
    ring is symmetric about its axis, so only x matters visually - but it
    has to be well conditioned, hence picking the seed vector that is least
    parallel to the axis.
    """
    x = kdl.Vector(axis[0], axis[1], axis[2])
    x.Normalize()
    seed = kdl.Vector(0, 0, 1) if abs(x[2]) < 0.9 else kdl.Vector(1, 0, 0)
    y = seed * x           # cross product
    y.Normalize()
    z = x * y
    return kdl.Rotation(x, y, z).GetQuaternion()


def ring_orientation(marker_frame, axis):
    """
    Build the ROTATE_AXIS control orientation for a ring about `axis`.

    `axis` is in the PARENT link frame, as joint_origin_and_axis() returns
    it. RViz reads a control's orientation RELATIVE TO ITS MARKER'S POSE,
    and the marker pose is the joint origin, which already carries the
    origin's rotation. So the axis has to be taken back into the marker's
    own frame first. Aiming the control at the parent-frame axis directly
    applies that rotation twice - which is what the first version did, and
    it drew the joint2, joint5 and joint6 rings 90 deg off their joints.
    A drag on those read as zero, so those rings did nothing at all, while
    joint1, joint3 and joint4 (origins that do not tilt the axis) worked.
    """
    return axis_quaternion(marker_frame.M.Inverse() * axis)


def turn_about_axis(reference, dragged, axis):
    """
    Signed angle, rad, that `dragged` is turned from `reference` about `axis`.

    Taking the rotation VECTOR of the delta and projecting it onto the axis
    gives the sign for free, which GetRotAngle's always-positive angle does
    not. RViz's ROTATE_AXIS constrains the drag to this one axis, so the
    projection discards nothing real.

    Module-level and pure because this is the fiddliest arithmetic in the
    node and the one place a sign error would be invisible in review - it
    would simply make every ring drag the joint backwards.
    """
    delta = reference.M.Inverse() * dragged.M
    local_axis = reference.M.Inverse() * axis
    return kdl.dot(delta.GetRot(), local_axis)


class JointEditMarkers(Node):
    def __init__(self):
        super().__init__('joint_edit_markers')

        self.declare_parameter('robot_description', '')
        self.declare_parameter('base_link', 'base_link')
        self.declare_parameter('tip_link', 'ee_mount')
        # Where the selector column stands, in base_link, and the gap between
        # buttons. The default is off to +y because both shipped arms run
        # their lateral offsets toward -y, and inside the enclosure (whose
        # interior is +/-0.30 m) with room for the labels beyond it.
        self.declare_parameter('selector_origin', [0.0, 0.14, 0.03])
        self.declare_parameter('selector_spacing', 0.035)

        urdf_xml = self.get_parameter('robot_description').value
        if not urdf_xml:
            raise RuntimeError(
                "the 'robot_description' parameter is empty - launch this "
                'node with the URDF, as arm_gazebo/launch/sim_teleop.launch.xml '
                'does')
        base = self.get_parameter('base_link').value
        tip = self.get_parameter('tip_link').value
        self.base = base
        self.selector_origin = [float(v) for v in
                                self.get_parameter('selector_origin').value]
        self.selector_spacing = float(
            self.get_parameter('selector_spacing').value)

        robot = URDF.from_xml_string(urdf_xml)
        # Same walk cartesian_teleop's kinematics come from, so the ring the
        # operator grabs and the index the solver moves cannot drift apart.
        self.joints = [j for j in chain_joints(robot, base, tip)
                       if j.type in ('revolute', 'continuous')]
        self.joint_names = [j.name for j in self.joints]
        self.frames, self.axes, self.limits = [], [], []
        for j in self.joints:
            frame, axis = joint_origin_and_axis(j)
            self.frames.append(frame)
            self.axes.append(axis)
            self.limits.append((j.limit.lower, j.limit.upper) if j.limit
                               else (-3.15, 3.15))

        self.q = {}                # joint name -> measured position
        self.mode = None
        self.selected = self.joint_names[0]
        self.rendered = None       # (mode, selected) currently on the wire
        # The dragged joint's angle when THIS drag began. See _on_feedback
        # for why it is captured once rather than read fresh per update.
        self.drag_anchor = None

        self.jog_pub = self.create_publisher(JointJog, '/joint_jog',
                                             qos_profile_sensor_data)
        self.select_pub = self.create_publisher(
            String, '/arm_teleop/select_joint', 10)

        latched = QoSProfile(depth=1,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(String, '/arm_teleop/mode', self._on_mode,
                                 latched)
        self.create_subscription(String, '/arm_teleop/selected_joint',
                                 self._on_selected, latched)
        self.create_subscription(JointState, '/joint_states',
                                 self._on_joint_states, qos_profile_sensor_data)

        self.server = InteractiveMarkerServer(self, 'joint_edit_markers')
        self._render()

        self.get_logger().info(
            f'joint_edit_markers: {len(self.joints)} joints '
            f"{self.joint_names}. Click a joint's name in the column "
            'beside the base to select it (that also switches to '
            'JOINT_EDIT), then drag the ring that appears on it. Add an '
            "InteractiveMarkers display on '/joint_edit_markers' if RViz "
            'is not showing them.')

    # ---- state in ---------------------------------------------------------

    def _on_mode(self, msg: String):
        self.mode = msg.data
        if self.mode != MODE_JOINT_EDIT:
            # A drag in progress belongs to the mode it started in.
            self.drag_anchor = None
        self._render()

    def _on_selected(self, msg: String):
        if msg.data in self.joint_names and msg.data != self.selected:
            self.selected = msg.data
            self.drag_anchor = None
            self._render()

    def _on_joint_states(self, msg: JointState):
        for name, position in zip(msg.name, msg.position):
            self.q[name] = position

    # ---- markers ----------------------------------------------------------

    def _render(self):
        """
        Update the marker set in place, only when it would actually differ.

        Every marker - all six buttons AND all six rings - is created once,
        on the first call, and from then on only ever UPDATED, never erased
        or re-created. A ring that should not show gets no controls, which
        RViz draws as nothing and cannot be grabbed.

        That is not tidiness. interactive_markers ignores all feedback for a
        marker's first second of life (MarkerContext starts with its
        last-feedback time at creation and an empty client id, and the
        server drops feedback from any other client within 1 s of that).
        This used to server.clear() and re-create everything on every
        selection change, so clicking a second joint name, or grabbing the
        new ring, within a second of the last click was silently thrown
        away. Updating an existing name keeps its context, and its
        lockout expired long before anyone could reach for it.
        """
        state = (self.mode, self.selected)
        if state == self.rendered:
            return
        self.rendered = state

        for i, joint in enumerate(self.joints):
            selected = joint.name == self.selected
            self.server.insert(self._select_marker(i, selected),
                               feedback_callback=self._on_feedback)
            self.server.insert(
                self._ring_marker(i, active=selected
                                  and self.mode == MODE_JOINT_EDIT),
                feedback_callback=self._on_feedback)
        self.server.applyChanges()

    def _base_marker(self, index, name, scale):
        im = InteractiveMarker()
        # Anchored in the PARENT link - see the module docstring. Stamp left
        # at zero so RViz uses the latest transform rather than trying to
        # look one up at a time that has already passed.
        im.header.frame_id = self.joints[index].parent
        im.name = name
        im.scale = scale
        im.pose = frame_to_pose(self.frames[index])
        return im

    def _select_marker(self, index, selected):
        """
        Build one button in the selector column beside the base.

        Anchored in base_link, not on the joint - see the module docstring
        for what went wrong on the joint. Joint `index` stands `index`
        spacings up from the column origin, so the column reads in the same
        order as the arm, base joint at the bottom.

        The button IS the joint's name - no separate dot. RViz picks text,
        so the name is its own click target, and a dot beside it was worse
        than useless: a label offset sideways from its dot drifts relative
        to it as the camera orbits, and from an oblique view the selected
        joint3 dot sat level with the joint4 label. Nothing can be paired
        wrongly with itself.
        """
        im = InteractiveMarker()
        im.header.frame_id = self.base
        im.name = f'select_{self.joint_names[index]}'
        im.scale = LABEL_HEIGHT_SELECTED
        x, y, z = self.selector_origin
        im.pose.position.x = x
        im.pose.position.y = y
        im.pose.position.z = z + index * self.selector_spacing
        im.pose.orientation.w = 1.0

        control = InteractiveMarkerControl()
        control.interaction_mode = InteractiveMarkerControl.BUTTON
        control.always_visible = True
        control.name = 'select'

        label = Marker()
        label.type = Marker.TEXT_VIEW_FACING
        label.text = self.joint_names[index]
        label.scale.z = LABEL_HEIGHT_SELECTED if selected else LABEL_HEIGHT
        # Its space width (control_frame.LABEL_SPACE says why): joint names
        # have no spaces today, and a label that gains one stays readable.
        label.scale.x = 0.4 * label.scale.z
        label.pose.orientation.w = 1.0
        (label.color.r, label.color.g,
         label.color.b, label.color.a) = GREEN if selected else WHITE
        control.markers.append(label)

        im.controls.append(control)
        return im

    def _ring_marker(self, index, active):
        im = self._base_marker(index, f'jog_{self.joint_names[index]}',
                               RING_SCALE)
        if not active:
            # Present but inert: one NONE-mode control holding a speck with
            # zero alpha, so nothing is drawn and nothing can be grabbed.
            # Not erased (see _render), and not left with NO controls either:
            # RViz treats a control-less interactive marker as empty, and
            # with six of them in the set it showed no markers at all - the
            # joint names vanished along with the rings.
            hidden = InteractiveMarkerControl()
            hidden.interaction_mode = InteractiveMarkerControl.NONE
            hidden.name = 'hidden'
            speck = Marker()
            speck.type = Marker.SPHERE
            speck.scale.x = speck.scale.y = speck.scale.z = 0.001
            speck.pose.orientation.w = 1.0
            speck.color.a = 0.0
            hidden.markers.append(speck)
            im.controls.append(hidden)
            return im
        im.description = self.joint_names[index]

        control = InteractiveMarkerControl()
        control.interaction_mode = InteractiveMarkerControl.ROTATE_AXIS
        control.always_visible = True
        control.name = 'jog'
        (control.orientation.x, control.orientation.y,
         control.orientation.z,
         control.orientation.w) = ring_orientation(self.frames[index],
                                                   self.axes[index])
        # No markers of our own: RViz draws its standard rotation ring, which
        # is already the handle every ROS user recognises.
        im.controls.append(control)
        return im

    # ---- drag -------------------------------------------------------------

    def _on_feedback(self, feedback: InteractiveMarkerFeedback):
        if feedback.event_type == InteractiveMarkerFeedback.BUTTON_CLICK:
            name = feedback.marker_name.removeprefix('select_')
            if name in self.joint_names:
                # A request, not a decision: cartesian_teleop owns selection
                # and will publish the answer back on the latched topic.
                self.select_pub.publish(String(data=name))
            return

        if not feedback.marker_name.startswith('jog_'):
            return
        name = feedback.marker_name.removeprefix('jog_')
        if name not in self.joint_names or name != self.selected:
            # Only the selected joint's ring has a control; anything else is
            # a late event from a ring that was just switched off.
            return
        index = self.joint_names.index(name)

        if feedback.event_type == InteractiveMarkerFeedback.MOUSE_DOWN:
            # Capture the anchor now, while the arm is still. See below.
            self.drag_anchor = self.q.get(name)
            return

        if feedback.event_type == InteractiveMarkerFeedback.MOUSE_UP:
            # Snap the ring back to its anchor so the next drag starts from
            # zero instead of accumulating. Invisible to the operator: the
            # ring is symmetric about its own axis. A joint still travelling
            # when the mouse is released finishes the move anyway -
            # cartesian_teleop holds the goal, not this node.
            self.server.setPose(feedback.marker_name,
                                frame_to_pose(self.frames[index]))
            self.server.applyChanges()
            self.drag_anchor = None
            return

        if feedback.event_type != InteractiveMarkerFeedback.POSE_UPDATE:
            return

        turned = turn_about_axis(self.frames[index],
                                 pose_to_frame(feedback.pose),
                                 self.axes[index])

        # `turned` is the TOTAL rotation since the drag began - the ring
        # only resets on MOUSE_UP - so it must be added to the joint's angle
        # at that same moment, not to its angle now. RViz streams
        # POSE_UPDATE all through a drag while the joint is already moving
        # toward the last one; adding total rotation to the CURRENT angle
        # counts every bit of progress twice, and a continuous drag runs
        # away from the cursor.
        #
        # Normally set on MOUSE_DOWN. Falling back to the first POSE_UPDATE
        # covers a client that never sends MOUSE_DOWN; the joint has not
        # started moving by then, so the fallback is exact too.
        if self.drag_anchor is None:
            self.drag_anchor = self.q.get(name)
        if self.drag_anchor is None:
            self.get_logger().warn(
                f'no /joint_states for {name} yet - ignoring the drag',
                throttle_duration_sec=5.0)
            return

        if self.mode != MODE_JOINT_EDIT:
            return
        low, high = self.limits[index]
        target = min(max(self.drag_anchor + turned, low), high)

        msg = JointJog()
        # Wall clock, and deliberately ignored by the consumer, which stamps
        # arrival with its own. This node runs on wall time while
        # cartesian_teleop may be on sim time; see the comment on the
        # keyboard node in sim_teleop.launch.xml.
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.joint_names = [name]
        # Relative to the angle this node sees now, which is also what
        # cartesian_teleop anchors it on - see _on_joint_jog there.
        msg.displacements = [float(target - self.q[name])]
        self.jog_pub.publish(msg)


def main():
    rclpy.init()
    node = JointEditMarkers()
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
