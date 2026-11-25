"""THE POWER WAS CUT: when the devices' silences are the emergency stop's (D-080).

The watch is pure and fed by hand, a look at a time, on a stepped clock, so
nothing here pings anything or waits.
"""

import pytest

from arm_station.health import codes
from arm_station.health.assessment import DEVICE_LINES, Observation, assess, is_ready
from arm_station.health.log_model import LogModel
from arm_station.health.power_cut import (CONFIRM_S, DEVICES, on_purpose,
                                          PowerCut, PowerCutWatch, WINDOW_S)
from arm_station.lights import plan as lights_plan
from arm_station.power import arm_sequence as arm_states
from arm_station.power import sequence as camera_states

ALL_UP = {'arm': True, 'camera_pi': True, 'lights': True}
ALL_DOWN = {'arm': False, 'camera_pi': False, 'lights': False}


class Clock:
    """The wall clock a cut is named by: a count, so each cut differs."""

    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return 1000.0 + self.calls


def watch():
    return PowerCutWatch(wall=Clock())


def looks(w, start, end, answers, step=0.5, purposeful=frozenset()):
    """Look every `step` seconds from `start` to `end`, as the supervisor's
    2 Hz tick does; the last look's answer."""
    t, last = start, None
    while t <= end + 1e-9:
        last = w.update(t, dict(answers), purposeful)
        t += step
    return last


def test_the_devices_are_the_ones_the_supervisor_pings():
    assert DEVICES == tuple(line[0] for line in DEVICE_LINES)


def test_everything_silent_at_once_is_a_cut_once_it_has_lasted():
    w = watch()
    looks(w, 0, 10, ALL_UP)
    assert looks(w, 10.5, 10.5 + CONFIRM_S - 1, ALL_DOWN) is None, \
        'one missed ping on each is not yet a cut'
    cut = looks(w, 10.5 + CONFIRM_S - 0.5, 10.5 + CONFIRM_S + 1, ALL_DOWN)
    assert isinstance(cut, PowerCut)
    assert cut.devices == ('arm', 'camera_pi', 'lights')
    assert cut.off == cut.devices


def test_two_of_three_are_a_cut():
    """A device not on the stop's side would never join; the cut is still one."""
    w = watch()
    looks(w, 0, 10, ALL_UP)
    cut = looks(w, 10.5, 30, {'arm': False, 'camera_pi': False, 'lights': True})
    assert cut.devices == ('arm', 'camera_pi')


def test_one_device_going_silent_is_never_a_cut():
    w = watch()
    looks(w, 0, 10, ALL_UP)
    assert looks(w, 10.5, 600, {'arm': True, 'camera_pi': False, 'lights': True}) is None
    assert not w.back


def test_one_missed_ping_on_two_at_once_is_not_a_cut():
    w = watch()
    looks(w, 0, 10, ALL_UP)
    assert looks(w, 10.5, 10.5 + CONFIRM_S - 2, ALL_DOWN) is None
    assert looks(w, 10.5 + CONFIRM_S - 1.5, 60, ALL_UP) is None
    assert not w.back


def test_devices_seen_silent_a_few_seconds_apart_are_still_one_cut():
    """Reachability pings one device after another, so one cut is seen in
    steps across a round."""
    w = watch()
    looks(w, 0, 10, ALL_UP)
    looks(w, 10.5, 13, {'arm': False, 'camera_pi': True, 'lights': True})
    looks(w, 13.5, 17, {'arm': False, 'camera_pi': False, 'lights': True})
    cut = looks(w, 17.5, 40, ALL_DOWN)
    assert cut.devices == ('arm', 'camera_pi', 'lights')


def test_silences_further_apart_than_the_window_are_not_together():
    w = watch()
    looks(w, 0, 10, ALL_UP)
    looks(w, 10.5, 10.5 + WINDOW_S + 1, {'arm': False, 'camera_pi': True, 'lights': True})
    assert looks(w, 11.5 + WINDOW_S + 0.5, 200,
                 {'arm': False, 'camera_pi': False, 'lights': True}) is None


def test_a_device_silent_long_before_does_not_join_a_later_cut():
    """The camera Pi off for an hour, then the stop: the cut is the other two."""
    w = watch()
    looks(w, 0, 10, ALL_UP)
    looks(w, 10.5, 3600, {'arm': True, 'camera_pi': False, 'lights': True})
    cut = looks(w, 3600.5, 3630, ALL_DOWN)
    assert cut.devices == ('arm', 'lights')
    # And it never joins while the cut lasts.
    cut = looks(w, 3630.5, 3700, ALL_DOWN)
    assert cut.devices == ('arm', 'lights')


@pytest.mark.parametrize('states', [
    {'arm': arm_states.STOPPING, 'camera_pi': camera_states.STOPPING,
     'lights': lights_plan.POWERING_OFF},
    {'arm': arm_states.CHECKING, 'camera_pi': camera_states.WAKING,
     'lights': lights_plan.OFF},
])
def test_devices_the_station_is_switching_off_are_never_a_cut(states):
    """TURN ARM OFF and RESTART CAMERAS pressed together, say: they go quiet
    together, and each node said it was switching first."""
    w = watch()
    looks(w, 0, 10, ALL_UP)
    assert looks(w, 10.5, 300, ALL_DOWN, purposeful=on_purpose(states)) is None
    assert not w.back


def test_shut_down_one_device_after_another_is_never_a_cut():
    """SHUT DOWN asks one device after another, plain or forced
    (power/shutdown.py), so their silences are tens of seconds apart: never
    together, whatever their nodes say. Each node says so as well; that
    alone is held by the test above, whose devices go together."""
    w = watch()
    looks(w, 0, 10, ALL_UP)
    up = dict(ALL_UP)
    states = {'arm': None, 'camera_pi': None, 'lights': None}
    t = 10.5
    for name, saying, then in (('arm', arm_states.STOPPING, arm_states.OFF),
                               ('camera_pi', camera_states.STOPPING, camera_states.OFF),
                               ('lights', lights_plan.POWERING_OFF, lights_plan.OFF)):
        states[name] = saying
        up[name] = False
        assert looks(w, t, t + 30, up, purposeful=on_purpose(states)) is None
        states[name] = then
        assert looks(w, t + 30.5, t + 45, up, purposeful=on_purpose(states)) is None
        t += 45.5


def test_one_switched_off_on_purpose_leaves_the_cut_to_the_others():
    w = watch()
    looks(w, 0, 10, ALL_UP)
    states = {'arm': arm_states.STOPPING, 'camera_pi': camera_states.UP,
              'lights': lights_plan.ONLINE}
    cut = looks(w, 10.5, 40, ALL_DOWN, purposeful=on_purpose(states))
    assert cut.devices == ('camera_pi', 'lights')


def test_a_device_never_seen_answering_is_never_part_of_one():
    """A station opened with the stop pressed in says nothing."""
    w = watch()
    assert looks(w, 0, 300, ALL_DOWN) is None


def test_the_cut_lasts_until_every_device_in_it_answers():
    w = watch()
    looks(w, 0, 10, ALL_UP)
    cut = looks(w, 10.5, 30, ALL_DOWN)
    at = cut.at
    # The camera Pi's plug comes back on by itself; it answers first.
    cut = looks(w, 30.5, 90, {'arm': False, 'camera_pi': True, 'lights': False})
    assert cut.off == ('arm', 'lights') and cut.devices == ('arm', 'camera_pi', 'lights')
    assert cut.at == at, 'the same cut, by its name'
    cut = looks(w, 90.5, 100, {'arm': False, 'camera_pi': True, 'lights': True})
    assert cut.off == ('arm',) and not w.back
    assert looks(w, 100.5, 101, ALL_UP) is None
    assert w.back


def test_the_next_cut_is_a_new_one():
    w = watch()
    looks(w, 0, 10, ALL_UP)
    first = looks(w, 10.5, 30, ALL_DOWN)
    looks(w, 30.5, 60, ALL_UP)
    assert w.back
    second = looks(w, 60.5, 80, ALL_DOWN)
    assert second is not None and second.at != first.at
    assert not w.back


def test_on_purpose_reads_each_nodes_own_words():
    assert on_purpose({'arm': arm_states.STOPPING, 'camera_pi': camera_states.UP,
                       'lights': None}) == {'arm'}
    assert on_purpose({'arm': arm_states.OFF, 'camera_pi': camera_states.OFF,
                       'lights': lights_plan.OFFLINE}) == frozenset(), \
        "OFF from an idle check is what a cut looks like, not a switch-off"
    assert on_purpose({'lights': lights_plan.OFF}) == {'lights'}, \
        'the lights say OFF only once their plug was switched off'


# --- what the supervisor publishes ---------------------------------------------

ACTIVE = {'joint_state_broadcaster': 'active', 'arm_trajectory_controller': 'active'}


def healthy(**overrides):
    base = dict(controller_states=dict(ACTIVE), joint_states_age_s=0.01,
                joy_age_s=0.05, teleop_publishers=1, devices=dict(ALL_UP))
    base.update(overrides)
    return Observation(**base)


def power_line(findings):
    return [f for f in findings if f.subsystem == codes.SUBSYSTEM_POWER]


def test_no_power_line_until_a_cut_has_been_seen():
    assert power_line(assess(healthy())) == []


def test_a_cut_is_an_error_line_first_saying_what_went_and_what_is_off():
    cut = PowerCut(devices=('arm', 'camera_pi', 'lights'), off=('arm', 'lights'), at=1234.5)
    findings = assess(healthy(devices=dict(ALL_DOWN), power_cut=cut))
    assert findings[0].subsystem == codes.SUBSYSTEM_POWER
    assert findings[0].code == codes.POWER_CUT and findings[0].level == codes.ERROR
    assert findings[0].values == {'cut': 'arm,camera_pi,lights', 'off': 'arm,lights',
                                  'at': '1234.500'}


def test_a_cut_never_pulls_the_splash_down_or_up():
    cut = PowerCut(devices=('arm', 'lights'), off=('arm', 'lights'), at=1.0)
    assert is_ready(assess(healthy(power_cut=cut)))


def test_after_a_cut_the_power_is_back_so_the_next_cut_is_logged_too():
    log = LogModel(clock=lambda: 0.0)
    cut = PowerCut(devices=('arm', 'lights'), off=('arm', 'lights'), at=1.0)
    for obs in (healthy(power_cut=cut), healthy(power_back=True),
                healthy(power_cut=PowerCut(devices=('arm', 'lights'),
                                           off=('arm', 'lights'), at=2.0))):
        log.update(assess(obs))
    power = [e.code for e in log.entries if e.subsystem == codes.SUBSYSTEM_POWER]
    assert power == [codes.POWER_CUT, codes.POWER_BACK, codes.POWER_CUT]


def test_the_strips_one_line_is_the_cut():
    cut = PowerCut(devices=('arm', 'lights'), off=('arm', 'lights'), at=1.0)
    log = LogModel(clock=lambda: 0.0)
    # The arm's teleop gone too: also an ERROR, and the cut is still first.
    log.update(assess(healthy(teleop_publishers=0, power_cut=cut)))
    assert log.worst().code == codes.POWER_CUT


def test_the_power_codes_are_published_codes():
    for code in codes.POWER_CODES:
        assert code in codes.ALL_CODES
