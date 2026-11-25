"""THE POWER WAS CUT's notice, and RESTART EVERYTHING (D-080).

All offscreen, and nothing is switched: the supervisor's findings and the
power nodes' reports are played in by hand. What the nodes do with the
requests is test_arm_power.py (back_on) and test_camera_pi_power.py. What
matters most: nothing is asked without a yes, only what the cut left off is
asked, and the arm comes back on the screen arm with nothing pressed.
"""

from pathlib import Path
import types

from builtin_interfaces.msg import Time
import pytest
import yaml

from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.health import codes
from arm_station.health.assessment import Finding, Observation, assess
from arm_station.health.power_cut import PowerCut
from arm_station.health.supervisor import Supervisor
from arm_station.lights import plan as lights_plan
from arm_station.power import arm_sequence as arm
from arm_station.power import restart as rs
from arm_station.power import sequence as camera
from arm_station.ros.bridge import findings_from_diagnostics
from arm_station.ui.shell import ShellController

TELEOP_CONTRACT = (Path(__file__).resolve().parents[2]
                   / 'arm_teleop' / 'config' / 'joy_contract.yaml')

ALL = ('arm', 'camera_pi', 'lights')
ACTIVE = {'joint_state_broadcaster': 'active', 'arm_trajectory_controller': 'active'}


def wire(findings):
    """The findings as the supervisor sends them and the bridge reads them."""
    sent = []
    node = types.SimpleNamespace(
        diagnostics_pub=types.SimpleNamespace(publish=sent.append),
        get_clock=lambda: types.SimpleNamespace(now=lambda: types.SimpleNamespace(
            to_msg=lambda: Time())))
    Supervisor._publish_diagnostics(node, findings)
    return findings_from_diagnostics(sent[0])


def cut_findings(devices=ALL, off=None, at=1000.0):
    cut = PowerCut(devices=tuple(devices), off=tuple(devices if off is None else off),
                   at=at)
    return wire(assess(Observation(controller_states=dict(ACTIVE),
                                   joint_states_age_s=0.01, joy_age_s=0.05,
                                   teleop_publishers=1, power_cut=cut)))


def back_findings():
    return wire(assess(Observation(controller_states=dict(ACTIVE),
                                   joint_states_age_s=0.01, joy_age_s=0.05,
                                   teleop_publishers=1, power_back=True)))


# --- the model ---------------------------------------------------------------------

def test_the_cut_crosses_the_wire_whole():
    cut = rs.cut_from(cut_findings(off=('arm', 'lights')))
    assert cut == rs.Cut(devices=ALL, off=('arm', 'lights'), at='1000.000')


def test_no_cut_no_notice():
    model = rs.RestartModel()
    model.apply_findings(back_findings())
    assert model.cut is None and not model.visible and model.text() == ''


def test_not_now_hides_this_cut_and_not_the_next():
    model = rs.RestartModel()
    model.apply_findings(cut_findings(at=1000.0))
    assert model.visible
    model.dismiss()
    assert not model.visible
    model.apply_findings(cut_findings(at=1000.0))
    assert not model.visible, 'the same cut, ticking on'
    model.apply_findings(back_findings())
    model.apply_findings(cut_findings(at=2000.0))
    assert model.visible


def test_only_what_is_still_off_and_can_be_asked_is_asked():
    model = rs.RestartModel()
    model.apply_findings(cut_findings(off=('arm', 'lights')))
    assert model.to_ask(ALL) == ('arm', 'lights')
    assert model.to_ask(('arm', 'camera_pi')) == ('arm',), \
        'no plug for the lights: nothing can switch them on'
    assert not model.can_restart(('camera_pi',))


def test_before_the_press_it_says_what_went_what_to_do_and_what_is_off():
    model = rs.RestartModel()
    model.apply_findings(cut_findings(off=('arm', 'lights')))
    text = model.text(ALL)
    assert text.startswith('The real arm, the camera computer and the room lights '
                           'stopped answering at the same moment.')
    assert rs.WHAT_TO_DO in text and rs.ARM_STAYS_STILL in text
    assert text.endswith('Still off: the real arm and the room lights.')


def test_the_arm_sentence_only_when_the_arm_will_be_asked():
    model = rs.RestartModel()
    model.apply_findings(cut_findings(devices=('camera_pi', 'lights')))
    assert rs.ARM_STAYS_STILL not in model.text(ALL)


def test_after_the_press_it_says_it_is_switching_and_waits_while_busy():
    model = rs.RestartModel()
    model.apply_findings(cut_findings())
    model.pressed(model.to_ask(ALL))
    assert rs.RESTARTING_ARM in model.text(ALL) and rs.WHAT_TO_DO not in model.text(ALL)
    model.reported('arm', arm.STARTING)
    assert model.busy() and not model.can_restart(ALL)
    model.reported('arm', arm.ON_SCREEN)
    assert not model.busy() and model.can_restart(ALL), \
        'the lights and the cameras may still be off'


def test_a_failure_after_the_press_says_why_and_offers_it_again():
    model = rs.RestartModel()
    model.apply_findings(cut_findings())
    model.reported('arm', arm.FAILED_NO_PLUG)          # before the press: not this one's
    model.pressed(model.to_ask(ALL))
    assert 'did not come back' not in model.text(ALL)
    model.reported('arm', arm.CHECKING)
    model.reported('arm', arm.FAILED_NO_PLUG)
    model.reported('lights', lights_plan.FAILED_ON)
    text = model.text(ALL)
    assert 'The real arm did not come back: its plug did not answer.' in text
    assert 'The room lights did not come back: their plug did not answer.' in text
    assert rs.TRY_AGAIN in text
    assert model.can_restart(ALL)


@pytest.mark.parametrize('device, failed', [
    *[('arm', s) for s in sorted(arm.FAILED)],
    *[('camera_pi', s) for s in sorted(camera.FAILED)],
    *[('lights', s) for s in sorted(lights_plan.FAILED)],
])
def test_every_failure_has_words(device, failed):
    model = rs.RestartModel()
    model.apply_findings(cut_findings())
    model.pressed((device,))
    model.reported(device, failed)
    assert 'did not come back' in model.text(ALL)


def test_the_yes_says_only_what_will_be_asked():
    model = rs.RestartModel()
    text = model.confirm_text(('camera_pi', 'lights'))
    assert text.startswith(rs.CONFIRM_ASK)
    assert rs.CONFIRM_WHAT['lights'] in text and rs.CONFIRM_WHAT['arm'] not in text


def test_every_device_is_named_in_the_supervisors_words():
    from arm_station.health.power_cut import DEVICES
    assert rs.DEVICES == DEVICES
    assert set(rs.NAMES) == set(rs.CONFIRM_WHAT) == set(DEVICES)


# --- the station --------------------------------------------------------------------

@pytest.fixture(scope='module')
def contract():
    return JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding='utf-8')))


class Station:
    """A two-window shell, its RESTART EVERYTHING asks caught."""

    def __init__(self, contract):
        self.shell = ShellController(
            contract=contract, scheme=sch.load(sch.DEFAULT_SCHEME, contract=contract))
        self.panel = self.shell.ops_view.control_panel
        self.panel.set_mode('CARTESIAN')
        self.asked = []
        self.shell.ask_restart = {name: (lambda name=name: self.asked.append(name))
                                  for name in ALL}
        self.confirmations = []
        # What the yes/no box answers; a test sets [False] for a no.
        self.answer = [True]

        def confirm(text):
            self.confirmations.append(text)
            return self.answer[0]
        self.shell.confirm_restart = confirm

    @property
    def notices(self):
        return [w.power_cut_notice for w in self.shell.windows]

    def shown(self):
        """Whether the notices show, in windows shown or not: isVisibleTo
        reads the parents too, as isHidden() does not."""
        states = {w.power_cut_notice.isVisibleTo(w) for w in self.shell.windows}
        assert len(states) == 1, 'the windows disagree'
        return states.pop()

    def pressed(self, contract):
        payloads = []
        self.panel.joy_ready.connect(lambda axes, buttons: payloads.append(buttons))
        self.panel.tick()
        buttons = payloads[-1]
        return {s for s in contract.button_semantics()
                if buttons[contract.button_index(s)]}


@pytest.fixture
def station(contract, qapp):
    made = Station(contract)
    made.shell.set_ready(True)
    made.shell.set_arm_power(arm.ON)
    made.shell.set_camera_pi_power(camera.UP)
    made.shell.set_lights_power(lights_plan.ONLINE)
    return made


def test_both_windows_have_the_notice_hidden_until_a_cut(station):
    assert len(station.notices) == 2
    assert not station.shown()
    station.shell.apply_findings(back_findings())
    assert not station.shown()


def test_a_cut_shows_it_in_both_windows_over_the_splash_too(station):
    station.shell.apply_findings(cut_findings())
    assert station.shown()
    station.shell.set_ready(False)       # the stack swapped: the splash is up
    assert station.shown()
    for notice in station.notices:
        assert notice.title.text() == rs.TITLE
        assert notice.restart_button.text() == rs.RESTART_TEXT
        assert notice.restart_button.isEnabled()


def test_restart_everything_asks_each_device_still_off_after_a_yes(station):
    station.shell.apply_findings(cut_findings(off=('arm', 'lights')))
    station.notices[1].restart_button.click()
    assert len(station.confirmations) == 1
    assert station.confirmations[0] == station.shell.restart.confirm_text(('arm', 'lights'))
    assert station.asked == ['arm', 'lights']


def test_saying_no_asks_nothing(station):
    station.answer[0] = False
    station.shell.apply_findings(cut_findings())
    station.notices[0].restart_button.click()
    assert station.confirmations and station.asked == []
    assert station.notices[0].restart_button.isEnabled()


def test_it_waits_while_the_arm_switches_on_and_says_so(station):
    station.shell.apply_findings(cut_findings(off=('arm',)))
    station.notices[0].restart_button.click()
    station.shell.set_arm_power(arm.CHECKING)
    station.shell.set_arm_power(arm.STARTING)
    for notice in station.notices:
        assert not notice.restart_button.isEnabled()
        assert rs.RESTARTING_ARM in notice.text.text()
    assert not station.shell.restart_everything(), 'a second press while it switches'
    assert station.asked == ['arm']


def test_a_failure_shows_and_the_button_comes_back(station):
    station.shell.apply_findings(cut_findings(off=('arm',)))
    station.notices[0].restart_button.click()
    station.shell.set_arm_power(arm.CHECKING)
    station.shell.set_arm_power(arm.FAILED_NO_PLUG)
    notice = station.notices[0]
    assert 'its plug did not answer' in notice.text.text()
    assert rs.TRY_AGAIN in notice.text.text()
    assert notice.restart_button.isEnabled()


def test_the_arm_coming_back_on_the_screen_presses_nothing(station, contract):
    """back_on never says CONNECTING, so HOME is never pressed (D-026)."""
    station.shell.apply_findings(cut_findings(off=('arm',)))
    station.shell.set_arm_power(arm.OFF)
    station.notices[0].restart_button.click()
    for state in (arm.CHECKING, arm.TO_SCREEN, arm.STARTING, arm.ON_SCREEN):
        station.shell.set_arm_power(state)
    assert 'go_home' in contract.button_semantics(), 'the name checked is the real one'
    assert 'go_home' not in station.pressed(contract)


def test_the_notice_goes_when_the_power_is_back(station):
    station.shell.apply_findings(cut_findings())
    assert station.shown()
    station.shell.apply_findings(back_findings())
    assert not station.shown()


def test_not_now_in_one_window_hides_both(station):
    station.shell.apply_findings(cut_findings())
    station.notices[0].not_now_button.click()
    assert not station.shown()
    station.shell.apply_findings(cut_findings())
    assert not station.shown()
    assert station.asked == []


def test_a_cut_with_nothing_the_station_can_ask_offers_no_button(station):
    station.shell.ask_restart = {'arm': lambda: None}
    station.shell.apply_findings(cut_findings(devices=('camera_pi', 'lights')))
    assert station.shown()
    assert not station.notices[0].restart_button.isEnabled()


def test_the_finding_is_an_error_in_the_log_strip(station):
    station.shell.apply_findings(cut_findings())
    log = station.shell.ops_view.log_panel
    assert log.model.worst().code == codes.POWER_CUT


def test_a_finding_type_the_notice_reads_is_the_supervisors():
    assert rs.cut_from([Finding(codes.SUBSYSTEM_POWER, codes.ERROR, codes.POWER_CUT,
                                {'cut': 'arm,lights', 'off': 'lights', 'at': '5.000'})]) \
        == rs.Cut(devices=('arm', 'lights'), off=('lights',), at='5.000')
