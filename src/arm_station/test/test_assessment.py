"""The rules that decide what a child is told, and when the splash lifts.

All pure, so every rule is checked with no node, no display and no waiting.
"""

from arm_station.health import codes
from arm_station.health.assessment import Observation, assess, is_ready

ACTIVE = {'joint_state_broadcaster': 'active', 'arm_trajectory_controller': 'active'}


def healthy(**overrides) -> Observation:
    base = dict(controller_states=dict(ACTIVE), joint_states_age_s=0.01,
                joy_age_s=0.05, teleop_publishers=1, halted=False)
    base.update(overrides)
    return Observation(**base)


def code_for(findings, subsystem):
    return next(f.code for f in findings if f.subsystem == subsystem)


def level_for(findings, subsystem):
    return next(f.level for f in findings if f.subsystem == subsystem)


def test_every_subsystem_is_always_reported():
    for obs in (Observation(), healthy()):
        assert {f.subsystem for f in assess(obs)} == set(codes.SUBSYSTEMS)


def test_a_cold_stack_is_not_ready():
    assert not is_ready(assess(Observation()))


def test_a_healthy_stack_is_ready():
    assert is_ready(assess(healthy()))


# --- controllers ---------------------------------------------------------

def test_no_controller_manager_is_waiting_not_failure():
    findings = assess(Observation(controller_states=None))
    assert code_for(findings, codes.SUBSYSTEM_CONTROLLERS) == codes.WAITING_FOR_CONTROLLERS
    assert level_for(findings, codes.SUBSYSTEM_CONTROLLERS) == codes.WARN


def test_controllers_not_loaded_yet_is_waiting():
    # Spawners take seconds. Calling this an error paints every boot red.
    findings = assess(healthy(controller_states={}))
    assert code_for(findings, codes.SUBSYSTEM_CONTROLLERS) == codes.WAITING_FOR_CONTROLLERS
    assert level_for(findings, codes.SUBSYSTEM_CONTROLLERS) == codes.WARN


def test_a_loaded_but_inactive_controller_is_an_error():
    # Loaded and not active is a real failure, not slow startup.
    states = dict(ACTIVE, arm_trajectory_controller='inactive')
    findings = assess(healthy(controller_states=states))
    assert code_for(findings, codes.SUBSYSTEM_CONTROLLERS) == codes.CONTROLLER_NOT_ACTIVE
    assert level_for(findings, codes.SUBSYSTEM_CONTROLLERS) == codes.ERROR
    assert not is_ready(findings)


def test_a_missing_gripper_controller_does_not_hold_the_splash():
    # gripper_controller is spawned only when a gripper is fitted. Requiring
    # it would strand a gripperless arm on the splash forever.
    assert is_ready(assess(healthy(controller_states=dict(ACTIVE))))


def test_required_controllers_are_configurable():
    findings = assess(healthy(required_controllers=('some_other_controller',)))
    assert not is_ready(findings)


# --- arm -----------------------------------------------------------------

def test_teleop_gone_reports_arm_not_responding():
    # The P1 demo: pkill -f cartesian_teleop.
    findings = assess(healthy(teleop_publishers=0))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_NOT_RESPONDING
    assert level_for(findings, codes.SUBSYSTEM_ARM) == codes.ERROR


def test_stale_joint_states_report_lost_feedback():
    findings = assess(healthy(joint_states_age_s=5.0))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_FEEDBACK_LOST
    assert level_for(findings, codes.SUBSYSTEM_ARM) == codes.ERROR


def test_never_seeing_joint_states_is_stale_not_error():
    # Never-arrived and stopped-arriving are different problems.
    findings = assess(healthy(joint_states_age_s=None))
    assert level_for(findings, codes.SUBSYSTEM_ARM) == codes.STALE


def test_halt_is_reported_as_a_warning():
    findings = assess(healthy(halted=True))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_STOPPED
    assert level_for(findings, codes.SUBSYSTEM_ARM) == codes.WARN


def test_a_dead_teleop_outranks_a_stale_halt_latch():
    # With the node gone the stop button cannot clear the latch, so saying
    # "press stop again" would be advice a child cannot act on.
    findings = assess(healthy(teleop_publishers=0, halted=True))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_NOT_RESPONDING


def test_the_enclosure_refusing_a_move_is_reported_as_a_warning():
    # WARN, not OK: an OK line never surfaces while the strip is collapsed,
    # and the child leaning on the wall is exactly who needs to see it.
    findings = assess(healthy(blocked=True))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_AT_WALL
    assert level_for(findings, codes.SUBSYSTEM_ARM) == codes.WARN


def test_a_hold_by_the_arms_own_parts_is_not_told_as_the_wall():
    # 2026-12-04: the operator saw ARM AT THE INVISIBLE WALL with the real
    # arm nowhere near one; teleop's self check had held it off its own
    # wrist plate. The same WARN, with its own words.
    findings = assess(healthy(blocked=True, blocked_by_self=True))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_INTO_ITSELF
    assert level_for(findings, codes.SUBSYSTEM_ARM) == codes.WARN


def test_a_stale_self_flag_says_nothing_once_the_arm_moves_on():
    # blocked_by_self is only ever true while blocked is, but the two are
    # separate topics: unblocked is ready, whatever the other one says.
    findings = assess(healthy(blocked=False, blocked_by_self=True))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_READY


def test_a_halt_outranks_the_arms_own_parts_too():
    findings = assess(healthy(halted=True, blocked=True, blocked_by_self=True))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_STOPPED


def test_a_halt_outranks_the_wall():
    # Nothing moves while halted, so steering away from the wall is advice
    # that cannot work until the stop button is pressed again.
    findings = assess(healthy(halted=True, blocked=True))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_STOPPED


def test_a_dead_teleop_outranks_a_stale_wall_latch():
    # The latch outlives the node that set it, like the halt latch does.
    findings = assess(healthy(teleop_publishers=0, blocked=True))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_NOT_RESPONDING


# --- the asymmetry that protects a child's mission -----------------------

def test_the_stop_button_never_pulls_the_splash_back():
    assert is_ready(assess(healthy(halted=True)))


def test_the_wall_never_pulls_the_splash_back():
    assert is_ready(assess(healthy(blocked=True)))


def test_a_dead_arm_never_pulls_the_splash_back():
    # It belongs in the log strip. Hiding the whole interface would lose a
    # child's mission over something a grown-up has to fix anyway.
    assert is_ready(assess(healthy(teleop_publishers=0, joint_states_age_s=99.0)))


def test_unplugged_controls_never_pull_the_splash_back():
    assert is_ready(assess(healthy(joy_age_s=99.0)))


# --- input ---------------------------------------------------------------

def test_silent_joy_reports_disconnected_controls():
    # keyboard_teleop publishes every tick whether or not a key is held, so
    # silence really does mean the publisher is gone.
    findings = assess(healthy(joy_age_s=99.0))
    assert code_for(findings, codes.SUBSYSTEM_INPUT) == codes.CONTROLS_DISCONNECTED


def test_a_quiet_joystick_within_the_timeout_is_fine():
    assert code_for(assess(healthy(joy_age_s=0.5)), codes.SUBSYSTEM_INPUT) == codes.CONTROLS_READY


# --- the arm pushing on something (D-036) --------------------------------

def test_contact_is_a_red_notice():
    # The operator asked for it big and red: ERROR is $danger in the strip.
    findings = assess(healthy(contact='CONTACT'))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_TOUCHING
    assert level_for(findings, codes.SUBSYSTEM_ARM) == codes.ERROR


def test_a_hard_contact_says_the_arm_stopped_and_outranks_the_halt():
    # Teleop latches the halt on HARD; "press stop" alone would hide why.
    findings = assess(healthy(contact='HARD', halted=True))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_HIT_HARD
    assert level_for(findings, codes.SUBSYSTEM_ARM) == codes.ERROR


def test_contact_outranks_the_stop_button_and_the_wall():
    findings = assess(healthy(contact='CONTACT', halted=True, blocked=True))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_TOUCHING


def test_contact_while_parking_is_not_news():
    # PARK's last stretch lays the arm on the table on purpose.
    for level in ('CONTACT', 'HARD'):
        findings = assess(healthy(contact=level, parking=True))
        assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_READY


def test_no_contact_and_detection_off_say_nothing():
    for level in (None, 'NONE', 'OFF'):
        findings = assess(healthy(contact=level))
        assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_READY


def test_a_dead_teleop_outranks_a_stale_contact():
    findings = assess(healthy(teleop_publishers=0, contact='HARD'))
    assert code_for(findings, codes.SUBSYSTEM_ARM) == codes.ARM_NOT_RESPONDING


def test_contact_never_pulls_the_splash_back():
    for level in ('CONTACT', 'HARD'):
        assert is_ready(assess(healthy(contact=level)))
