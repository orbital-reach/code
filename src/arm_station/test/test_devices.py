"""Device lines: which devices the log says are answering (D-046).

The rules are pure and tested with no node. The pinging thread is tested with
a fake ping, so nothing here needs the arm, the camera computer or the lights
to be on a network.
"""

import time

from arm_station.health import codes
from arm_station.health.assessment import Observation, assess, is_ready
from arm_station.health.reachability import Reachability, answers

ACTIVE = {'joint_state_broadcaster': 'active', 'arm_trajectory_controller': 'active'}


def healthy(**overrides) -> Observation:
    base = dict(controller_states=dict(ACTIVE), joint_states_age_s=0.01,
                joy_age_s=0.05, teleop_publishers=1, halted=False)
    base.update(overrides)
    return Observation(**base)


def finding_for(findings, subsystem):
    return next((f for f in findings if f.subsystem == subsystem), None)


def test_no_device_is_checked_until_it_is_probed():
    findings = assess(healthy())
    assert len(findings) == 3
    assert finding_for(findings, codes.SUBSYSTEM_ARM_NETWORK) is None


def test_an_answering_arm_is_connected():
    finding = finding_for(assess(healthy(devices={'arm': True})),
                          codes.SUBSYSTEM_ARM_NETWORK)
    assert finding.code == codes.ARM_NETWORK_UP
    assert finding.level == codes.OK


def test_a_silent_arm_is_no_contact_and_a_warning_not_an_error():
    finding = finding_for(assess(healthy(devices={'arm': False})),
                          codes.SUBSYSTEM_ARM_NETWORK)
    assert finding.code == codes.ARM_NETWORK_DOWN
    assert finding.level == codes.WARN


def test_each_device_gets_its_own_line_and_its_own_code():
    findings = assess(healthy(devices={'arm': True, 'camera_pi': False,
                                       'lights': True}))
    assert finding_for(findings, codes.SUBSYSTEM_ARM_NETWORK).code == codes.ARM_NETWORK_UP
    assert (finding_for(findings, codes.SUBSYSTEM_CAMERA_NETWORK).code
            == codes.CAMERA_NETWORK_DOWN)
    assert (finding_for(findings, codes.SUBSYSTEM_LIGHTS_NETWORK).code
            == codes.LIGHTS_NETWORK_UP)


def test_a_silent_device_never_pulls_the_splash_back():
    findings = assess(healthy(devices={'arm': False, 'camera_pi': False,
                                       'lights': False}))
    assert is_ready(findings)


def test_a_silent_arm_with_a_dead_teleop_keeps_the_arm_error_on_top():
    # The arm line says the teleop is gone; the device line says why it might
    # be. Both show, and the worst line is still the arm's own error.
    findings = assess(healthy(teleop_publishers=0, devices={'arm': False}))
    worst = max(findings, key=lambda f: {codes.OK: 0, codes.WARN: 1,
                                          codes.STALE: 2, codes.ERROR: 3}[f.level])
    assert worst.code == codes.ARM_NOT_RESPONDING
    assert finding_for(findings, codes.SUBSYSTEM_ARM_NETWORK).code == codes.ARM_NETWORK_DOWN


def test_the_device_codes_are_all_published_codes():
    for code in codes.DEVICE_CODES:
        assert code in codes.ALL_CODES


def test_a_reachability_thread_keeps_the_latest_answer_for_each_target():
    answers_by_host = {'10.0.0.1': True, '10.0.0.2': False}
    pinged = []

    def fake_ping(host):
        pinged.append(host)
        return answers_by_host[host]

    reach = Reachability({'arm': '10.0.0.1', 'camera_pi': '10.0.0.2'},
                         ping=fake_ping, period_s=0.01)
    assert reach.snapshot() == {}
    reach.start()
    try:
        deadline = time.monotonic() + 5
        while reach.snapshot() != {'arm': True, 'camera_pi': False}:
            assert time.monotonic() < deadline, reach.snapshot()
            time.sleep(0.01)
    finally:
        reach.stop()
    assert set(pinged) == {'10.0.0.1', '10.0.0.2'}


def test_a_real_ping_reaches_loopback_and_not_a_missing_host():
    assert answers('127.0.0.1') is True
    assert answers('no-such-host.invalid') is False
