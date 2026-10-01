#!/usr/bin/env python3
"""
Publish the real myCobot 280's joint angles as sensor_msgs/JointState.

THIS NODE CANNOT MOVE THE ARM, and that is enforced rather than intended -
test_mycobot_state_bridge.py asserts that no write call appears in this file
at all. It is the read-only half of the bridge D-020 chose, and it exists
before the command half for three reasons:

  1. With no command path there is no mechanical risk to get wrong.
  2. It unblocks the one hard gate on Cartesian control. docs/mycobot-hardware.md
     section 5 is still unverified: nobody has watched this arm's angles against
     the model. Elephant's own code for this model converts get_angles() to
     radians with no negations and no offsets, but their URDF uses different
     joint names and ours was re-derived from a third-party cleanup, so two
     chains can agree on the numbers and disagree about which physical joint
     each number belongs to. Run this, open RViz, jog a joint, and a sign error
     is obvious. Joint jogging is immune to that error; Cartesian is not.
  3. The read collapse is the biggest open question on this arm - reads drop
     from ~100 Hz idle to 2.6-11 Hz while it moves - and this node is the thing
     that lives or dies on it. It measures its own achieved rate for that
     reason.

THE MESSAGE LENGTH IS A LOADED GUN, which is why read_pose refuses rather than
publishes on a bad read. D-020 names it: a state message of the wrong length
throws std::out_of_range INSIDE controller_manager's read, taking down the whole
stack rather than this process. The arm returns None, [], or a short list often
enough that this is not theoretical - get_basic_version() returns -1 on this
unit every single time.

RATE. D-020 requires the state reads be decimated. The vendor relay accepts ONE
client and sustained 55.6 Hz of round trips, while cartesian_teleop publishes at
50 Hz, so state at 50 Hz plus commands at 50 Hz needs 100 Hz on one socket -
nearly double the ceiling. 25 Hz of state is the default here to leave the
command half room that it will need.

RUNNING IT. pymycobot has no rosdep key and lives in a venv on the station host,
because Ubuntu 24.04 is PEP 668 marked. The venv is python3.12, the same as the
system interpreter, so its site-packages on sys.path is enough:

    export MYCOBOT_PYTHONPATH=~/.venvs/mycobot/lib/python3.12/site-packages
    ros2 run arm_hardware mycobot_state_bridge

That variable belongs in ~/.config/arm_station/ros.env beside MYCOBOT_HOST,
which scripts/station_env.sh already exports. Nothing system-wide is modified
and the undo is deleting the venv.
"""
import glob
import math
import os
import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import JointState

JOINT_COUNT = 6
DEFAULT_JOINTS = ['joint%d' % i for i in range(1, JOINT_COUNT + 1)]

# Decimated on purpose; see RATE in the module docstring.
DEFAULT_RATE_HZ = 25.0

# A read that returns something unusable is normal on this arm, so the node
# has to tolerate a run of them without either publishing rubbish or dying.
# Past this many consecutive bad reads it says so loudly, once.
BAD_READ_COMPLAINT = 10

# Reads attempted at startup before refusing to run. A TCP connect to the
# vendor relay succeeds even when another client already owns it, so this is
# the only thing that distinguishes "connected" from "will actually work".
STARTUP_READ_TRIES = 5
STARTUP_READ_GAP = 0.3

# Where pymycobot lives when MYCOBOT_PYTHONPATH is not set. This fallback
# exists because the variable's absence took a confusing route to the
# operator on 2026-09-30: it was appended to ~/.config/arm_station/ros.env
# while their terminal was already open, so ~/.bashrc had sourced the older
# file, the bridge could not import pymycobot and exited in half a second,
# robot_state_publisher then had no joint angles, and what they saw was RViz
# complaining about missing transforms between the links. Four steps from
# cause to symptom, all of them correct behaviour.
#
# A glob rather than a literal path: the version component moves with the
# system Python, and the venv only works at all while it matches, so pinning
# 3.12 here would turn a future upgrade into the same silent failure.
VENV_GLOB = '.venvs/mycobot/lib/python3.*/site-packages'


def venv_candidates():
    """
    Where to look for pymycobot, best guess first.

    MYCOBOT_PYTHONPATH wins when set, so the explicit answer is always
    available and this stays overridable. Otherwise the conventional venv
    location is tried, which is what makes a stale shell survivable.
    """
    explicit = os.environ.get('MYCOBOT_PYTHONPATH')
    if explicit:
        return [explicit]
    return sorted(glob.glob(os.path.join(os.path.expanduser('~'), VENV_GLOB)))


def import_pymycobot(name, log=None):
    """
    Import one pymycobot class, or say how to get it. Never a traceback.

    A ModuleNotFoundError three frames down tells an operator nothing, and
    this is the most likely first failure: the package is in a venv, and a
    colcon-installed entry point runs under the system interpreter.

    A fallback path is reported rather than used silently. Implicit search is
    worth having here, but an operator debugging the wrong pymycobot version
    needs to know which one was loaded, and "it found one somewhere" is how
    that becomes an hour.
    """
    for path in venv_candidates():
        if os.path.isdir(path) and path not in sys.path:
            sys.path.insert(0, path)
            if log and not os.environ.get('MYCOBOT_PYTHONPATH'):
                log('MYCOBOT_PYTHONPATH is unset; found pymycobot at %s'
                    % path)
            break
    try:
        import pymycobot
    except ImportError:
        sys.exit(
            'pymycobot is not importable, so no state can be published.\n'
            'It has no rosdep key and lives in a venv on the station host, '
            'because Ubuntu 24.04 is PEP 668 marked.\n'
            'Looked in: %s\n'
            'Either create the venv:\n'
            '    python3 -m venv --system-site-packages ~/.venvs/mycobot\n'
            '    ~/.venvs/mycobot/bin/pip install pymycobot\n'
            'or point the node at an existing one with MYCOBOT_PYTHONPATH, '
            'which belongs in ~/.config/arm_station/ros.env beside '
            'MYCOBOT_HOST. NOTE that ~/.bashrc reads that file at shell '
            'startup, so a terminal opened before the edit will not have it. '
            'See docs/mycobot-hardware.md section 8.'
            % (', '.join(venv_candidates()) or 'nowhere - no candidate paths'))
    return getattr(pymycobot, name)


def to_radians(degrees, signs, offsets_deg):
    """
    Map the firmware's degrees onto the URDF's radians.

    Elephant's own listen_real.py for this model does nothing but deg -> rad,
    with no negations and no offsets, so identity is not a guess about what
    the firmware might do - it is what the vendor does with the same numbers
    on the same hardware. It is still UNVERIFIED against this URDF's joint
    assignment, which is what section 5 is about, and this is the one place a
    correction goes when the RViz comparison finds one. Not the URDF: the URDF
    describes the robot, not the firmware's opinion of it.
    """
    return [math.radians(d * s + o)
            for d, s, o in zip(degrees, signs, offsets_deg)]


class MycobotStateBridge(Node):
    """Read the arm's angles over the relay and publish them as JointState."""

    def __init__(self):
        """Declare parameters, connect to the arm, and start the timer."""
        super().__init__('mycobot_state_bridge')

        self.declare_parameter('host', '')
        self.declare_parameter('port', 0)
        self.declare_parameter('device', '/dev/ttyTHS1')
        self.declare_parameter('baud', 1000000)
        self.declare_parameter('rate', DEFAULT_RATE_HZ)
        self.declare_parameter('topic', 'joint_states')
        self.declare_parameter('joint_names', DEFAULT_JOINTS)
        # Identity until the RViz comparison in section 5 says otherwise.
        # Exposed as parameters so a flip can be confirmed at the bench
        # without an edit, and only then written into a config file.
        self.declare_parameter('signs', [1.0] * JOINT_COUNT)
        self.declare_parameter('offsets_deg', [0.0] * JOINT_COUNT)

        self.joint_names = list(
            self.get_parameter('joint_names').value or DEFAULT_JOINTS)
        if len(self.joint_names) != JOINT_COUNT:
            raise ValueError(
                'joint_names must name exactly %d joints, got %d. A state '
                'message of the wrong length throws std::out_of_range inside '
                "controller_manager's read and takes down the whole stack."
                % (JOINT_COUNT, len(self.joint_names)))

        self.signs = [float(s) for s in self.get_parameter('signs').value]
        self.offsets = [float(o)
                        for o in self.get_parameter('offsets_deg').value]
        for name, seq in (('signs', self.signs), ('offsets_deg', self.offsets)):
            if len(seq) != JOINT_COUNT:
                raise ValueError('%s must have %d entries, got %d'
                                 % (name, JOINT_COUNT, len(seq)))

        self.pub = self.create_publisher(
            JointState, self.get_parameter('topic').value,
            qos_profile_sensor_data)

        self.arm = self.connect()
        self.verify_readable()

        self.published = 0
        self.bad_reads = 0
        self.consecutive_bad = 0
        self.complained = False
        self.started = time.monotonic()
        self.last_report = self.started

        rate = float(self.get_parameter('rate').value)
        self.create_timer(1.0 / rate, self.tick)
        self.get_logger().info(
            'publishing %s at %.1f Hz; this node cannot command the arm'
            % (self.get_parameter('topic').value, rate))

    def connect(self):
        """Open the relay, or serial if running on the arm's own Jetson."""
        host = self.get_parameter('host').value \
            or os.environ.get('MYCOBOT_HOST')
        port = self.get_parameter('port').value \
            or int(os.environ.get('MYCOBOT_PORT', 9000))
        if host:
            socket_cls = import_pymycobot('MyCobot280Socket',
                                          self.get_logger().info)
            try:
                arm = socket_cls(host, port)
            except ConnectionRefusedError:
                sys.exit(
                    'Nothing is listening on %s:%d, so there is no state to '
                    'publish.\nStart the relay:\n'
                    "    ssh er@%s '/usr/bin/python3 -' "
                    '< scripts/jetson_relay.py' % (host, port, host))
            except OSError as exc:
                sys.exit('Cannot reach %s:%d - %s.' % (host, port, exc))
            self.get_logger().info('connected to the relay at %s:%d'
                                   % (host, port))
        else:
            device = self.get_parameter('device').value
            if not os.path.exists(device):
                sys.exit(
                    'No %s here and no MYCOBOT_HOST set, so there is no arm '
                    'to read.' % device)
            serial_cls = import_pymycobot('MyCobot280',
                                          self.get_logger().info)
            arm = serial_cls(device, self.get_parameter('baud').value)
            self.get_logger().info('connected over serial on %s' % device)
        time.sleep(0.5)
        return arm

    def verify_readable(self):
        """
        Prove the arm actually answers before claiming to be a state source.

        A successful TCP connect to the vendor relay means nothing. The relay
        is `listen(1)`, single-client, and single-threaded: if another client
        already holds it, a second connection is ACCEPTED by the kernel's
        backlog and then never serviced. So connect() succeeds, every read
        times out, and without this check the node sits there logging
        "connected" and publishing nothing.

        That is the worst possible failure mode and it is not hypothetical -
        it happened on 2026-09-30. A leftover background bridge held the
        relay, the operator launched the conventions check, and what they saw
        was RViz saying "Fixed Frame [base_link] does not exist" with no arm
        on screen. Nothing in the output said the arm was unreachable; they
        had to work back from an RViz frame error to a socket two machines
        away. Failing loudly here, at startup, is what turns that into one
        sentence.
        """
        for attempt in range(STARTUP_READ_TRIES):
            if self.read_pose() is not None:
                return
            time.sleep(STARTUP_READ_GAP)
        sys.exit(
            'Connected to the arm but it did not answer %d reads, so nothing '
            'would ever be published.\n'
            '\n'
            'On the vendor relay this almost always means SOMETHING ELSE IS '
            'ALREADY CONNECTED. The relay is single-client and '
            'single-threaded, so a second connection is accepted by the '
            'kernel and then never serviced - which is why connecting '
            'succeeded and reading did not.\n'
            '\n'
            'Find the other client:\n'
            "    ssh er@$MYCOBOT_HOST \"ss -tnp | grep ':9000'\"\n"
            'The usual culprits are scripts/mycobot_jog.py, another copy of '
            'this bridge, or a launch file still running. On this machine:\n'
            "    pgrep -af 'mycobot_state_brid[g]e'\n"
            '(the bracket stops the pattern matching its own shell)\n'
            '\n'
            'If nothing holds it, the arm itself may be off or the relay may '
            'have died - scripts/mycobot_probe.py check will say which.'
            % STARTUP_READ_TRIES)

    def read_pose(self):
        """
        Return six floats, or None. Never a short list, never garbage.

        The caller must be able to trust the length without checking, because
        the consumer of this topic crashes controller_manager on a wrong one.
        """
        try:
            angles = self.arm.get_angles()
        except (OSError, ValueError, TypeError) as exc:
            self.get_logger().warning('read failed: %s' % exc)
            return None
        # isinstance BEFORE len, because pymycobot signals failure by
        # returning a bare int. -1 is truthy, so a `not angles` check passes
        # it straight through to len(-1) and TypeError. That is not a
        # hypothetical: it crashed this node on 2026-09-30, on the very first
        # run where another client held the relay, and it got past a
        # parametrised test covering None, [], five angles, seven angles, a
        # string and a list containing None - every shape except the one this
        # arm actually uses. get_basic_version() answers -1 here on every
        # single call, and that was written down twice before this bug.
        if not isinstance(angles, (list, tuple)):
            return None
        if len(angles) != JOINT_COUNT:
            return None
        try:
            return [float(a) for a in angles]
        except (TypeError, ValueError):
            return None

    def tick(self):
        """Read once and publish, or count the failure and publish nothing."""
        degrees = self.read_pose()
        if degrees is None:
            self.bad_reads += 1
            self.consecutive_bad += 1
            if self.consecutive_bad >= BAD_READ_COMPLAINT \
                    and not self.complained:
                self.complained = True
                self.get_logger().error(
                    '%d reads in a row returned nothing usable. Publishing '
                    'nothing rather than a short message, which would crash '
                    "controller_manager's read. Is the relay still up?"
                    % self.consecutive_bad)
            return
        self.consecutive_bad = 0
        self.complained = False

        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.name = list(self.joint_names)
        msg.position = to_radians(degrees, self.signs, self.offsets)
        self.pub.publish(msg)
        self.published += 1

        now = time.monotonic()
        if now - self.last_report >= 5.0:
            window = now - self.last_report
            self.get_logger().info(
                'achieved %.1f Hz over the last %.0f s (%d bad reads total). '
                'Idle reads measured ~100 Hz and 2.6-11 Hz while moving, so '
                'this number IS the open question.'
                % (self.published / window, window, self.bad_reads))
            self.published = 0
            self.last_report = now


def main(argv=None):
    """Spin the bridge until interrupted."""
    rclpy.init(args=argv)
    node = MycobotStateBridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
