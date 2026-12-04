"""What the observations mean. No ROS, no Qt, no clock, no I/O.

Everything that decides a level or a code lives here, as one pure function over
a frozen snapshot. supervisor.py does nothing but gather that snapshot and
publish the result. The split exists so every rule below is testable without
spinning a node, which is the only way this stays honest on a headless Pi.

The deliberate asymmetry worth knowing: **readiness follows the controllers and
nothing else.** A quiet joystick or a pressed stop button is reported in the
log strip, but it must never pull the splash back over a child's mission. See
`is_ready`.
"""

from dataclasses import dataclass, field

from arm_station.health import codes

# joint_state_broadcaster and arm_trajectory_controller are in every bringup
# path. gripper_controller is NOT required: it is spawned only when a gripper
# is fitted (end_effector != none), so requiring it would leave a gripperless
# arm permanently on the splash. ros2_controllers.yaml says as much.
DEFAULT_REQUIRED_CONTROLLERS = ('joint_state_broadcaster', 'arm_trajectory_controller')

# /joint_states runs at 100 Hz on the mock stack, /joy at 20 Hz from
# keyboard_teleop (which publishes every tick whether or not a key is down, so
# silence really does mean the publisher is gone). Both thresholds are many
# periods wide so ordinary jitter never trips them.
JOINT_STATES_TIMEOUT_S = 1.0

# The levels of /arm/contact (arm_interfaces/ArmContact, D-036) that are news.
# NONE and OFF are not: OFF only says detection is not running.
CONTACT_TOUCHING = 'CONTACT'
CONTACT_HARD = 'HARD'
JOY_TIMEOUT_S = 2.0

# The devices the station pings (D-046): name, the subsystem its line goes
# under, and the code for answering and for silent. Only the first name is
# the key Observation.devices uses, so the supervisor and this table agree.
DEVICE_LINES = (
    ('arm', codes.SUBSYSTEM_ARM_NETWORK,
     codes.ARM_NETWORK_UP, codes.ARM_NETWORK_DOWN),
    ('camera_pi', codes.SUBSYSTEM_CAMERA_NETWORK,
     codes.CAMERA_NETWORK_UP, codes.CAMERA_NETWORK_DOWN),
    ('lights', codes.SUBSYSTEM_LIGHTS_NETWORK,
     codes.LIGHTS_NETWORK_UP, codes.LIGHTS_NETWORK_DOWN),
)


@dataclass(frozen=True)
class Observation:
    """One snapshot of the world. `None` means "not known yet", not "zero"."""

    controller_states: dict | None = None
    """name -> state string from list_controllers; None if unreachable."""

    joint_states_age_s: float | None = None
    joy_age_s: float | None = None
    """Seconds since the last message; None if one has never arrived."""

    teleop_publishers: int = 0
    """Publishers on /arm_teleop/mode. cartesian_teleop latches it, so this
    drops to zero when that node dies - a graph fact, not a process check."""

    halted: bool = False

    blocked: bool = False
    """Latched /arm_teleop/blocked: the enclosure refused the last move
    asked for. It stays true after the key is let go, until a move gets
    through - cartesian_teleop's _set_blocked says exactly what counts."""
    blocked_by_self: bool = False
    """Latched /arm_teleop/blocked_by_self: what refused it was teleop's self
    check, the arm's own parts, and not the walls."""
    contact: str | None = None
    """Latched /arm/contact level (D-036): NONE, CONTACT, HARD or OFF. None
    when nothing publishes it, as on mock hardware and in Gazebo."""
    contact_stop: bool = True
    """Latched /arm_teleop/contact_stop: whether teleop stops the arm on a
    HARD contact. True when nothing has said so, which is teleop's own
    default (D-066, amended 2026-11-11)."""
    parking: bool = False
    """/arm_teleop/mode is PARK, whose last stretch lays the arm on the table
    on purpose: contact then is not news."""

    required_controllers: tuple = DEFAULT_REQUIRED_CONTROLLERS
    joint_states_timeout_s: float = JOINT_STATES_TIMEOUT_S
    joy_timeout_s: float = JOY_TIMEOUT_S

    devices: dict = field(default_factory=dict)
    """Device name (one of DEVICE_LINES) -> True if its last ping was
    answered, False if not. A device missing from the dict is not checked:
    not configured here, or not probed yet. It gets no line at all (D-046)."""

    power_cut: object = None
    """A power_cut.PowerCut while the devices' power is cut (D-080), else
    None."""
    power_back: bool = False
    """A cut has been seen and is over: every device in it answers again."""


@dataclass(frozen=True)
class Finding:
    subsystem: str
    level: str
    code: str
    values: dict = field(default_factory=dict)


def _assess_controllers(obs: Observation) -> Finding:
    if obs.controller_states is None:
        return Finding(codes.SUBSYSTEM_CONTROLLERS, codes.WARN,
                       codes.WAITING_FOR_CONTROLLERS,
                       {'controller_manager': 'unreachable'})

    missing = [name for name in obs.required_controllers
               if obs.controller_states.get(name) != 'active']
    if not missing:
        return Finding(codes.SUBSYSTEM_CONTROLLERS, codes.OK,
                       codes.CONTROLLERS_READY,
                       {'active': ','.join(obs.required_controllers)})

    # Not yet loaded is startup; loaded but not active is a real failure. The
    # spawners take seconds, and calling that an error would paint every boot
    # red for the first few seconds.
    unloaded = [name for name in missing if name not in obs.controller_states]
    if len(unloaded) == len(missing):
        return Finding(codes.SUBSYSTEM_CONTROLLERS, codes.WARN,
                       codes.WAITING_FOR_CONTROLLERS,
                       {'waiting_for': ','.join(unloaded)})

    inactive = {name: obs.controller_states.get(name, 'unloaded') for name in missing}
    return Finding(codes.SUBSYSTEM_CONTROLLERS, codes.ERROR,
                   codes.CONTROLLER_NOT_ACTIVE,
                   {'controller_state': ','.join(f'{k}={v}' for k, v in inactive.items())})


def _assess_arm(obs: Observation) -> Finding:
    # Ordered by what a child can act on. A dead teleop node outranks a stale
    # halt latch, because with the node gone the stop button cannot clear it.
    if obs.teleop_publishers == 0:
        return Finding(codes.SUBSYSTEM_ARM, codes.ERROR, codes.ARM_NOT_RESPONDING,
                       {'teleop_publishers': '0'})

    if obs.joint_states_age_s is None:
        return Finding(codes.SUBSYSTEM_ARM, codes.STALE, codes.ARM_FEEDBACK_LOST,
                       {'age_s': 'never'})
    if obs.joint_states_age_s > obs.joint_states_timeout_s:
        return Finding(codes.SUBSYSTEM_ARM, codes.ERROR, codes.ARM_FEEDBACK_LOST,
                       {'age_s': f'{obs.joint_states_age_s:.2f}'})

    # Above the stop and the wall (D-036). The arm pushing on something is
    # what the operator asked to see first, in red, whatever else is true. A
    # HARD contact has also latched the halt, so its text says how to go on;
    # unless Options switched the stop off, when the arm carries on and the
    # words must not say it stopped.
    if not obs.parking:
        if obs.contact == CONTACT_HARD:
            return Finding(codes.SUBSYSTEM_ARM, codes.ERROR,
                           codes.ARM_HIT_HARD if obs.contact_stop
                           else codes.ARM_PUSHING_HARD, {})
        if obs.contact == CONTACT_TOUCHING:
            return Finding(codes.SUBSYSTEM_ARM, codes.ERROR,
                           codes.ARM_TOUCHING, {})

    if obs.halted:
        return Finding(codes.SUBSYSTEM_ARM, codes.WARN, codes.ARM_STOPPED, {})

    # Below halt: nothing moves while halted, so a wall latched before the
    # halt is old news, and "press stop again" is what the child needs first.
    # WARN rather than OK so it surfaces as the strip's one collapsed line -
    # the guard is working, but the child pushing into it needs to know why
    # the arm stopped.
    # Told apart since 2026-12-04: the self check's holds read as the wall,
    # and the operator could see the arm was nowhere near one.
    if obs.blocked:
        return Finding(codes.SUBSYSTEM_ARM, codes.WARN,
                       codes.ARM_INTO_ITSELF if obs.blocked_by_self
                       else codes.ARM_AT_WALL, {})

    return Finding(codes.SUBSYSTEM_ARM, codes.OK, codes.ARM_READY,
                   {'age_s': f'{obs.joint_states_age_s:.2f}'})


def _assess_input(obs: Observation) -> Finding:
    if obs.joy_age_s is None:
        return Finding(codes.SUBSYSTEM_INPUT, codes.STALE,
                       codes.CONTROLS_DISCONNECTED, {'age_s': 'never'})
    if obs.joy_age_s > obs.joy_timeout_s:
        return Finding(codes.SUBSYSTEM_INPUT, codes.WARN,
                       codes.CONTROLS_DISCONNECTED,
                       {'age_s': f'{obs.joy_age_s:.2f}'})
    return Finding(codes.SUBSYSTEM_INPUT, codes.OK, codes.CONTROLS_READY,
                   {'age_s': f'{obs.joy_age_s:.2f}'})


def _assess_devices(obs: Observation) -> list[Finding]:
    """One line per device that is checked here, answering or not (D-046).

    A silent device is a WARN and never an ERROR: the station cannot tell a
    switched-off device from a dead network, and the camera computer is
    switched off on purpose between sessions. The line says both.
    """
    findings = []
    for name, subsystem, up, down in DEVICE_LINES:
        if name not in obs.devices:
            continue
        if obs.devices[name]:
            findings.append(Finding(subsystem, codes.OK, up))
        else:
            findings.append(Finding(subsystem, codes.WARN, down))
    return findings


def _assess_power(obs: Observation) -> list[Finding]:
    """The power cut while it lasts, and the power back after it (D-080).

    No line before the first cut, as an unchecked device has none. After one
    the line stays, saying the power is back, so that the next cut changes
    the code and the MISSION LOG logs it too: it logs a line per change.
    """
    cut = obs.power_cut
    if cut is not None:
        return [Finding(codes.SUBSYSTEM_POWER, codes.ERROR, codes.POWER_CUT,
                        {'cut': ','.join(cut.devices), 'off': ','.join(cut.off),
                         'at': f'{cut.at:.3f}'})]
    if obs.power_back:
        return [Finding(codes.SUBSYSTEM_POWER, codes.OK, codes.POWER_BACK)]
    return []


def assess(obs: Observation) -> list[Finding]:
    """A power cut first, while one lasts or once one has been seen; then
    the controllers, arm and input subsystems, always, in a stable order; then
    one line for each device that is checked (see _assess_devices).

    The cut is first because it is why the others are wrong: the log strip's
    one line is the first of the worst, and a cut is an ERROR.
    """
    return [*_assess_power(obs), _assess_controllers(obs), _assess_arm(obs),
            _assess_input(obs), *_assess_devices(obs)]


def is_ready(findings) -> bool:
    """Readiness is the controllers subsystem being OK - nothing else.

    Widening this is a mistake that looks like a fix. If the arm subsystem
    counted, a child who triggered the stop button would watch the whole
    interface vanish behind the splash; if input counted, so would unplugging
    a joystick. Those belong in the log strip. The splash means "the stack
    is not up yet", and only the controllers can answer that.
    """
    return any(f.subsystem == codes.SUBSYSTEM_CONTROLLERS and f.level == codes.OK
               for f in findings)
