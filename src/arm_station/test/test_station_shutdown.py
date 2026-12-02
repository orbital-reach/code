"""SHUT DOWN: the real arm off, then the cameras, then the station closes (D-025).

All offscreen, and nothing is switched: the power nodes' reports are played
in by hand. What the nodes themselves do is test_arm_power.py and
test_camera_pi_power.py. The parts worth more than the rest: the cameras are
never asked before the arm is OFF, a device counts as off only after its node
took the request up, and a failure leaves the station open.
"""
from pathlib import Path

import pytest
import rclpy
from rclpy.qos import DurabilityPolicy
import yaml

from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.power import arm_sequence as arm
from arm_station.power import plug
from arm_station.power import sequence as camera
from arm_station.power import shutdown as sd
from arm_station.ui import shutdown_page as page
from arm_station.ui.control_panel import (ARM_OFF_REST_FIRST, ARM_OFF_REST_FIRST_SCREEN,
                                          ARM_OFF_TEXT)
from arm_station.ui.shell import (BUSY_FORCE, BUSY_WAIT, BUSY_WORDS, CHOSE_FORCE,
                                  CHOSE_WAIT, FORCE_ARM, SHUTDOWN_ARM,
                                  SHUTDOWN_CAMERAS, SHUTDOWN_CLOSES_NOW,
                                  ShellController)
from arm_station.ui.views import POSES_TEXT, REST_GO_TEXT, SCREEN_BACK_TEXT

TELEOP_CONTRACT = (Path(__file__).resolve().parents[2]
                   / 'arm_teleop' / 'config' / 'joy_contract.yaml')


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make_run():
    asked = []
    clock = Clock()
    run = sd.StationShutdown({sd.ARM: lambda: asked.append(sd.ARM),
                              sd.CAMERAS: lambda: asked.append(sd.CAMERAS)},
                             now=clock)
    return run, asked, clock


def play(run, device, *states):
    for state in states:
        run.reported(device, state)


# --- the run ---------------------------------------------------------------------

def test_the_arm_goes_off_first_and_the_cameras_only_after():
    run, asked, _ = make_run()
    play(run, sd.ARM, arm.ON)
    play(run, sd.CAMERAS, camera.UP)
    assert run.plan() == (sd.ARM, sd.CAMERAS)
    assert run.start()
    assert asked == [sd.ARM]
    play(run, sd.ARM, arm.CHECKING, arm.STOPPING)
    assert asked == [sd.ARM], 'the cameras were asked before the arm was off'
    play(run, sd.ARM, arm.OFF)
    assert asked == [sd.ARM, sd.CAMERAS]
    assert not run.finished
    play(run, sd.CAMERAS, camera.STOPPING, camera.OFF)
    assert run.finished and run.failure is None
    assert run.phase(sd.ARM) == sd.OFF and run.phase(sd.CAMERAS) == sd.OFF


def test_a_device_counts_as_off_only_after_its_node_took_the_request_up():
    """A camera Pi that merely stopped answering ping still has its plug on."""
    run, asked, _ = make_run()
    play(run, sd.CAMERAS, camera.UP)
    run.start()
    play(run, sd.CAMERAS, camera.OFF)          # the monitor, not the run
    assert not run.finished
    play(run, sd.CAMERAS, camera.STOPPING, camera.OFF)
    assert run.finished


def test_a_failure_held_from_before_is_not_this_runs_failure():
    """A node keeps a FAILED_* up for 30 s; a repeat of it is old news."""
    run, asked, _ = make_run()
    play(run, sd.ARM, arm.FAILED_SILENT)
    run.start()
    play(run, sd.ARM, arm.FAILED_SILENT)
    assert run.running
    play(run, sd.ARM, arm.CHECKING, arm.FAILED_SILENT)
    assert run.failure == (sd.ARM, arm.FAILED_SILENT)


@pytest.mark.parametrize('state', sorted(arm.FAILED))
def test_a_failure_stops_the_run_where_it_stands(state):
    run, asked, _ = make_run()
    play(run, sd.ARM, arm.ON)
    play(run, sd.CAMERAS, camera.UP)
    run.start()
    play(run, sd.ARM, arm.CHECKING, state)
    assert run.failure == (sd.ARM, state)
    assert not run.running and not run.finished
    assert asked == [sd.ARM], 'went on to the cameras after the arm failed'
    assert run.phase(sd.CAMERAS) == sd.WAITING


def test_devices_already_off_or_absent_are_skipped():
    run, asked, _ = make_run()
    play(run, sd.ARM, arm.OFF)
    play(run, sd.CAMERAS, camera.UP)
    assert run.plan() == (sd.CAMERAS,)
    run.start()
    assert asked == [sd.CAMERAS]
    assert run.phase(sd.ARM) == sd.SKIPPED


def test_with_no_power_nodes_it_is_finished_at_once():
    """The simulator, and --no-ros: SHUT DOWN only closes the station."""
    run, asked, _ = make_run()
    assert run.plan() == ()
    assert run.start()
    assert run.finished and asked == []
    assert run.phase(sd.ARM) is None and run.phase(sd.CAMERAS) is None


def test_a_device_that_went_off_while_it_waited_is_skipped():
    run, asked, _ = make_run()
    play(run, sd.ARM, arm.ON)
    play(run, sd.CAMERAS, camera.UP)
    run.start()
    play(run, sd.CAMERAS, camera.OFF)
    play(run, sd.ARM, arm.CHECKING, arm.OFF)
    assert run.finished
    assert asked == [sd.ARM]
    assert run.phase(sd.CAMERAS) == sd.SKIPPED


@pytest.mark.parametrize('device, state', [
    (sd.ARM, arm.UNKNOWN), (sd.CAMERAS, camera.UNKNOWN),
    *[(sd.ARM, s) for s in sorted(arm.BUSY)],
    *[(sd.CAMERAS, s) for s in sorted(camera.BUSY)],
])
def test_a_busy_node_is_held_then_asked_once_it_finishes(device, state):
    """It would ignore a request now (D-051): asked the moment it is done."""
    run, asked, _ = make_run()
    play(run, device, state)
    assert run.blockers() == (device,)
    assert run.can_start() and run.start()
    assert run.phase(device) == sd.HOLDING and asked == []
    play(run, device, arm.ON if device == sd.ARM else camera.UP)
    assert run.phase(device) == sd.SWITCHING and asked == [device]


def test_a_held_node_that_finishes_off_is_skipped():
    run, asked, _ = make_run()
    play(run, sd.ARM, arm.STOPPING)
    play(run, sd.CAMERAS, camera.UP)
    run.start()
    play(run, sd.ARM, arm.OFF)
    assert run.phase(sd.ARM) == sd.SKIPPED
    assert asked == [sd.CAMERAS]


def test_a_held_node_that_never_finishes_is_given_up_on():
    run, asked, clock = make_run()
    play(run, sd.ARM, arm.STARTING)
    run.start()
    clock.t = sd.ANSWER_S + 1
    run.check()
    assert run.running, 'a hold was judged by the answer limit'
    clock.t = sd.LIMIT_S[sd.ARM] + 1
    run.check()
    assert run.failure == (sd.ARM, sd.NO_ANSWER) and asked == []


def test_only_a_run_under_way_stops_another():
    run, _, _ = make_run()
    play(run, sd.ARM, arm.ON)
    run.start()
    assert not run.can_start() and not run.start()


def test_a_node_that_never_takes_the_request_up_is_given_up_on():
    run, _, clock = make_run()
    play(run, sd.ARM, arm.ON)
    run.start()
    clock.t = sd.ANSWER_S - 1
    run.check()
    assert run.running
    clock.t = sd.ANSWER_S + 1
    run.check()
    assert run.failure == (sd.ARM, sd.NO_ANSWER)


def test_a_node_that_goes_quiet_part_way_is_given_up_on():
    run, _, clock = make_run()
    play(run, sd.ARM, arm.ON)
    run.start()
    play(run, sd.ARM, arm.CHECKING, arm.STOPPING)
    clock.t = sd.LIMIT_S[sd.ARM] - 1
    run.check()
    assert run.running, 'a slow shutdown was cut short'
    clock.t = sd.LIMIT_S[sd.ARM] + 1
    run.check()
    assert run.failure == (sd.ARM, sd.NO_ANSWER)


def test_the_limits_never_cut_a_slow_but_working_node_short():
    """Each limit is above its node's worst case: every wait to its timeout.
    The literal timeouts are arm_power.py's subprocess calls (stack_mode 30 s,
    swap_stack 180 s, ssh 30 s) and camera_pi_power.py's ssh (30 s)."""
    chip = plug.CHIP_TOOL_TIMEOUT_S
    arm_worst = (chip + 30 + 180 + 30 + arm.STOP_TIMEOUT_S
                 + arm.HALT_SETTLE_S + arm.PLUG_TRIES * chip
                 + 4 * arm.POLL_S)
    camera_worst = (chip + 30 + camera.STOP_TIMEOUT_S + camera.HALT_SETTLE_S
                    + camera.PLUG_TRIES * chip + 2 * camera.POLL_S)
    assert sd.LIMIT_S[sd.ARM] > arm_worst
    assert sd.LIMIT_S[sd.CAMERAS] > camera_worst


def test_back_to_the_station_asks_nothing_and_can_start_again():
    run, asked, _ = make_run()
    play(run, sd.ARM, arm.ON)
    run.start()
    play(run, sd.ARM, arm.CHECKING, arm.FAILED_SILENT)
    run.reset()
    assert not run.running and run.failure is None
    assert run.phase(sd.ARM) is None
    assert asked == [sd.ARM]
    play(run, sd.ARM, arm.ON)
    assert run.can_start()


# --- the page's words ------------------------------------------------------------

@pytest.mark.parametrize('device, state', [
    *[(sd.ARM, s) for s in sorted(arm.FAILED)],
    *[(sd.CAMERAS, s) for s in sorted(camera.FAILED)],
])
def test_every_failure_has_its_own_words(device, state):
    assert page.STATUS[device].get(state), f'{device} {state} has no words'


def test_a_failure_line_says_what_failed():
    run, _, _ = make_run()
    play(run, sd.ARM, arm.ON)
    run.start()
    play(run, sd.ARM, arm.CHECKING, arm.FAILED_SHUTDOWN)
    line = page.device_line(run, sd.ARM)
    assert line == f"Real arm: {page.STATUS[sd.ARM][arm.FAILED_SHUTDOWN]}"


def test_a_device_the_run_never_reached_is_not_said_to_be_waiting():
    run, _, _ = make_run()
    play(run, sd.ARM, arm.ON)
    play(run, sd.CAMERAS, camera.UP)
    run.start()
    assert page.device_line(run, sd.CAMERAS) == f"Cameras: {page.PHASE_WORDS[sd.WAITING]}"
    play(run, sd.ARM, arm.CHECKING, arm.FAILED_SILENT)
    assert page.device_line(run, sd.CAMERAS) == f'Cameras: {page.LEFT_WORDS}'


def test_while_switching_the_line_is_the_nodes_own_words():
    run, _, _ = make_run()
    play(run, sd.ARM, arm.ON)
    run.start()
    assert page.device_line(run, sd.ARM) == f'Real arm: {page.SWITCHING_WORDS}'
    play(run, sd.ARM, arm.CHECKING, arm.STOPPING)
    assert 'switching off' in page.device_line(run, sd.ARM)


# --- the station -----------------------------------------------------------------

@pytest.fixture(scope='module')
def contract():
    return JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding='utf-8')))


class Station:
    """A two-window shell with the power nodes' requests caught."""

    def __init__(self, contract, monkeypatch, confirm=True):
        self.closed = []
        self.shell = ShellController(
            contract=contract, scheme=sch.load(sch.DEFAULT_SCHEME, contract=contract),
            on_closed=lambda: self.closed.append(True))
        self.panel = self.shell.ops_view.control_panel
        self.panel.set_mode('CARTESIAN')
        self.arm_asked = []
        self.cameras_asked = []
        self.panel.arm_power_requested.connect(self.arm_asked.append)
        self.shell.cameras_view.panel.power_off_requested.connect(
            lambda: self.cameras_asked.append(True))
        self.confirmations = []

        def confirm_shutdown(plan):
            self.confirmations.append(self.shell.shutdown_text(plan))
            return confirm
        monkeypatch.setattr(self.shell, '_confirm_shutdown', confirm_shutdown)

    def pressed(self, contract):
        payloads = []
        self.panel.joy_ready.connect(lambda axes, buttons: payloads.append(buttons))
        self.panel.tick()
        buttons = payloads[-1]
        return {s for s in contract.button_semantics()
                if buttons[contract.button_index(s)]}

    @property
    def showing_shutdown(self):
        shown = {w.showing_shutdown for w in self.shell.windows}
        assert len(shown) == 1, 'the windows disagree'
        return shown.pop()


@pytest.fixture
def station(contract, monkeypatch, qapp):
    made = Station(contract, monkeypatch)
    made.shell.set_ready(True)
    made.shell.set_arm_power(arm.ON)
    made.shell.set_camera_pi_power(camera.UP)
    return made


def test_the_button_is_red_and_in_the_mission_panes_top_right_corner(station):
    """Where the operator asked for it (2026-10-12): the window's top-right
    while the arm view is on the left, on every mission page."""
    ops = station.shell.ops_view
    button = ops.shutdown_button
    assert button.text() == page.SHUTDOWN_TEXT
    assert button.objectName() == 'shutdownButton'      # the red style
    missions = ops.mission_panel
    assert button.parent() is missions
    header = missions.layout().itemAt(0).layout()
    assert header.indexOf(missions.title_label) == 0
    assert header.indexOf(button) == header.count() - 1
    assert button not in station.panel.findChildren(type(button))
    for show in (missions.show_welcome, missions.create_mission,
                 missions.back_to_select):
        show()
        assert button.isVisibleTo(missions)
    station.panel.set_collapsed(True)
    assert button.isVisibleTo(missions) and button.isEnabled()


def test_block_code_sits_beside_it_and_it_keeps_the_corner(station):
    """BLOCK CODE went to the mission pane's title row, next to SHUT DOWN
    (the operator, 2026-10-29). SHUT DOWN stays at the right-hand end."""
    from arm_station.ui.block_code import BlockCode
    ops = station.shell.ops_view
    missions = ops.mission_panel
    code = BlockCode(real_arm_possible=False)
    missions.add_beside_corner(code.button)
    header = missions.layout().itemAt(0).layout()
    assert header.indexOf(missions.title_label) == 0
    assert header.indexOf(code.button) == header.count() - 2
    assert header.indexOf(ops.shutdown_button) == header.count() - 1
    assert not ops.arm_panel.isAncestorOf(code.button)
    for show in (missions.show_welcome, missions.create_mission,
                 missions.back_to_select):
        show()
        assert code.button.isVisibleTo(missions)


def test_the_red_is_the_themes_danger_colour():
    from arm_station.ui.theme import PALETTE, load_stylesheet
    sheet = load_stylesheet()
    rule = sheet[sheet.index('QPushButton#shutdownButton {'):]
    rule = rule[:rule.index('}')]
    assert f"color: {PALETTE['danger']}" in rule


def test_saying_no_asks_nothing_of_anyone(contract, monkeypatch, qapp):
    station = Station(contract, monkeypatch, confirm=False)
    station.shell.set_arm_power(arm.ON)
    station.shell.set_camera_pi_power(camera.UP)
    station.shell.ops_view.shutdown_button.click()
    assert station.confirmations
    assert station.arm_asked == [] and station.cameras_asked == []
    assert not station.showing_shutdown
    assert station.closed == []


def test_a_whole_shut_down_from_the_button(station, contract):
    station.shell.ops_view.shutdown_button.click()
    assert station.showing_shutdown
    assert station.arm_asked == [False]
    assert station.cameras_asked == []

    station.shell.set_arm_power(arm.CHECKING)
    # Nothing is pressed: OFF switches the arm off where it is (D-043).
    assert 'park' not in station.pressed(contract)
    station.shell.set_arm_power(arm.STOPPING)
    assert station.cameras_asked == []
    station.shell.set_arm_power(arm.OFF)
    assert station.cameras_asked == [True]
    assert station.closed == []

    station.shell.set_camera_pi_power(camera.STOPPING)
    station.shell.set_camera_pi_power(camera.OFF)
    assert station.closed == [True]
    # Later reports change nothing: it closes once.
    station.shell.set_camera_pi_power(camera.OFF)
    assert station.closed == [True]


def test_readiness_does_not_lift_the_page(station):
    """Turning the arm off swaps the stack, and readiness drops and returns."""
    station.shell.ops_view.shutdown_button.click()
    station.shell.set_ready(False)
    assert station.showing_shutdown
    station.shell.set_ready(True)
    assert station.showing_shutdown


def test_a_failure_keeps_the_station_open_and_offers_both_ways_out(station):
    station.shell.ops_view.shutdown_button.click()
    station.shell.set_arm_power(arm.CHECKING)
    station.shell.set_arm_power(arm.FAILED_SILENT)
    assert station.cameras_asked == []
    assert station.closed == []
    for window in station.shell.windows:
        shown = window.shutdown_page
        assert shown.headline.text() == page.FAILED_HEADLINE
        assert shown.back_button.isVisibleTo(shown)
        assert shown.close_button.isVisibleTo(shown)

    station.shell.windows[0].shutdown_page.back_button.click()
    assert not station.showing_shutdown
    assert station.closed == []
    # The arm's own button offers the same again, though SHUT DOWN asked.
    assert station.panel.power_button.text() == ARM_OFF_TEXT
    assert station.shell.ops_view.shutdown_button.isEnabled()


def test_close_anyway_closes(station):
    station.shell.ops_view.shutdown_button.click()
    station.shell.set_arm_power(arm.CHECKING)
    station.shell.set_arm_power(arm.FAILED_SHUTDOWN)
    station.shell.windows[1].shutdown_page.close_button.click()
    assert station.closed == [True]


def test_with_no_power_nodes_it_only_closes(contract, monkeypatch, qapp):
    station = Station(contract, monkeypatch)
    station.shell.ops_view.shutdown_button.click()
    assert SHUTDOWN_CLOSES_NOW in station.confirmations[0]
    assert SHUTDOWN_ARM not in station.confirmations[0]
    assert station.closed == [True]
    assert station.arm_asked == [] and station.cameras_asked == []


@pytest.mark.parametrize('report', [
    ('arm', arm.STARTING), ('arm', arm.UNKNOWN),
    ('cameras', camera.BOOTING), ('cameras', camera.UNKNOWN),
])
def test_busy_it_is_never_greyed_and_says_what_is_busy(station, monkeypatch, report):
    device, state = report
    if device == 'arm':
        station.shell.set_arm_power(state)
    else:
        station.shell.set_camera_pi_power(state)
    assert station.shell.ops_view.shutdown_button.isEnabled()
    said = []
    monkeypatch.setattr(station.shell, '_ask_when_busy',
                        lambda text: said.append(text))     # Cancel: None
    assert not station.shell.request_shutdown()
    words = BUSY_WORDS[sd.ARM if device == 'arm' else sd.CAMERAS][state]
    assert words in said[0] and BUSY_WAIT in said[0] and BUSY_FORCE in said[0]
    assert station.confirmations == [] and not station.showing_shutdown
    assert station.arm_asked == [] and station.cameras_asked == []


def test_nothing_busy_asks_no_busy_question(station, monkeypatch):
    monkeypatch.setattr(station.shell, '_ask_when_busy',
                        lambda text: pytest.fail('asked with nothing busy'))
    assert station.shell.request_shutdown()


def test_wait_shuts_each_one_down_once_it_has_finished(station, monkeypatch):
    station.shell.set_arm_power(arm.STARTING)
    monkeypatch.setattr(station.shell, '_ask_when_busy', lambda text: CHOSE_WAIT)
    assert station.shell.request_shutdown()
    assert station.showing_shutdown and station.arm_asked == []
    line = station.shell.windows[0].shutdown_page.lines[sd.ARM].text()
    assert page.HOLDING_WORDS in line
    station.shell.set_arm_power(arm.ON_SCREEN)
    assert station.arm_asked == [False]


def test_force_from_the_busy_box_asks_the_forced_offs(station, monkeypatch):
    forced = []
    station.shell.ask_arm_force_off = lambda: forced.append(sd.ARM)
    station.shell.ask_cameras_force_off = lambda: forced.append(sd.CAMERAS)
    station.shell.set_arm_power(arm.STARTING)
    monkeypatch.setattr(station.shell, '_ask_when_busy', lambda text: CHOSE_FORCE)
    texts = []
    monkeypatch.setattr(station.shell, '_confirm_force',
                        lambda plan: texts.append(station.shell.force_text(plan)) or True)
    assert station.shell.request_shutdown()
    assert forced == [sd.ARM] and station.arm_asked == []
    assert FORCE_ARM in texts[0] and station.confirmations == []
    station.shell.set_arm_power(arm.OFF)
    assert forced == [sd.ARM, sd.CAMERAS]
    station.shell.set_camera_pi_power(camera.OFF)
    assert station.closed == [True]


def test_force_needs_the_pin(station, monkeypatch):
    from arm_station.ui import pin_dialog
    asked = []
    monkeypatch.setattr(pin_dialog, 'require',
                        lambda parent, what: asked.append(what) or False)
    station.shell.set_arm_power(arm.STARTING)
    monkeypatch.setattr(station.shell, '_ask_when_busy', lambda text: CHOSE_FORCE)
    assert not station.shell.request_shutdown()
    assert asked == ['force the station off'] and not station.showing_shutdown


def test_a_forced_run_that_could_not_switch_one_off_says_so_first(station, monkeypatch):
    station.shell.ask_arm_force_off = lambda: None
    station.shell.ask_cameras_force_off = lambda: None
    monkeypatch.setattr(station.shell, '_ask_when_busy', lambda text: CHOSE_FORCE)
    monkeypatch.setattr(station.shell, '_confirm_force', lambda plan: True)
    station.shell.set_arm_power(arm.STARTING)
    station.shell.request_shutdown()
    shown = station.shell.windows[0].shutdown_page
    assert shown.close_button.isVisibleTo(shown), 'no way out of a forced run'
    assert not shown.force_button.isVisibleTo(shown)
    station.shell.set_arm_power(arm.FAILED_NO_PLUG)
    station.shell.set_camera_pi_power(camera.OFF)
    assert station.closed == [], 'closed without saying the arm is still on'
    assert shown.headline.text() == page.FAILED_HEADLINE
    assert shown.message.text() == page.FORCED_FAILED_MESSAGE
    shown.close_button.click()
    assert station.closed == [True]


def test_force_on_the_page_takes_over_a_run_that_waits(station, monkeypatch):
    forced = []
    station.shell.ask_arm_force_off = lambda: forced.append(sd.ARM)
    station.shell.set_arm_power(arm.STARTING)
    monkeypatch.setattr(station.shell, '_ask_when_busy', lambda text: CHOSE_WAIT)
    station.shell.request_shutdown()
    shown = station.shell.windows[1].shutdown_page
    assert shown.force_button.isVisibleTo(shown)
    monkeypatch.setattr(station.shell, '_confirm_force', lambda plan: False)
    shown.force_button.click()
    assert forced == [] and not station.shell.shutdown.forced
    monkeypatch.setattr(station.shell, '_confirm_force', lambda plan: True)
    shown.force_button.click()
    assert forced == [sd.ARM] and station.shell.shutdown.forced


def test_force_on_the_page_after_a_failure(station, monkeypatch):
    forced = []
    station.shell.ask_arm_force_off = lambda: forced.append(sd.ARM)
    monkeypatch.setattr(station.shell, '_confirm_force', lambda plan: True)
    station.shell.ops_view.shutdown_button.click()
    station.shell.set_arm_power(arm.CHECKING)
    station.shell.set_arm_power(arm.FAILED_SILENT)
    shown = station.shell.windows[0].shutdown_page
    assert shown.force_button.isVisibleTo(shown)
    shown.force_button.click()
    assert forced == [sd.ARM]


def test_a_node_busy_by_the_time_yes_is_pressed_is_waited_for(station, monkeypatch):
    """The box runs the event loop; a report can land while it is up."""
    def confirm_while_the_cameras_restart(plan):
        station.shell.set_camera_pi_power(camera.CHECKING)
        return True
    monkeypatch.setattr(station.shell, '_confirm_shutdown',
                        confirm_while_the_cameras_restart)
    assert station.shell.request_shutdown()
    assert station.arm_asked == [False] and station.cameras_asked == []
    station.shell.set_arm_power(arm.STOPPING)
    station.shell.set_arm_power(arm.OFF)
    assert station.shell.shutdown.phase(sd.CAMERAS) == sd.HOLDING
    station.shell.set_camera_pi_power(camera.UP)
    assert station.cameras_asked == [True]


def test_the_confirmation_names_only_what_is_on(station):
    assert SHUTDOWN_ARM in station.shell.shutdown_text((sd.ARM, sd.CAMERAS))
    assert SHUTDOWN_CAMERAS in station.shell.shutdown_text((sd.ARM, sd.CAMERAS))
    cameras_only = station.shell.shutdown_text((sd.CAMERAS,))
    assert SHUTDOWN_ARM not in cameras_only and SHUTDOWN_CAMERAS in cameras_only


def test_the_arm_part_warns_that_it_may_fall_and_says_how_to_rest_it(station):
    """The arm is switched off where it is: nothing parks it first (D-043).
    GO TO REST POSE rests the arm the controls fly, so from the screen arm,
    where it works too since 2026-11-02, SWITCH TO REAL ARM comes first."""
    assert 'may fall' in SHUTDOWN_ARM
    flown = station.shell.shutdown_text((sd.ARM,))
    assert f'{SHUTDOWN_ARM} {ARM_OFF_REST_FIRST}' in flown
    assert REST_GO_TEXT in flown and POSES_TEXT in flown
    station.shell.set_arm_power(arm.ON_SCREEN)
    on_screen = station.shell.shutdown_text((sd.ARM,))
    assert f'{SHUTDOWN_ARM} {ARM_OFF_REST_FIRST_SCREEN}' in on_screen
    assert SCREEN_BACK_TEXT in on_screen


def test_a_shutdown_with_the_arm_in_it_asks_in_a_warning_box(station, monkeypatch):
    from PyQt5.QtWidgets import QMessageBox
    boxes = []
    monkeypatch.setattr(QMessageBox, 'warning',
                        lambda *args: boxes.append('warning') or QMessageBox.No)
    monkeypatch.setattr(QMessageBox, 'question',
                        lambda *args: boxes.append('question') or QMessageBox.No)
    # The class's own confirmation, past the fixture's stand-in.
    assert not ShellController._confirm_shutdown(station.shell, (sd.ARM, sd.CAMERAS))
    assert not ShellController._confirm_shutdown(station.shell, (sd.CAMERAS,))
    assert boxes == ['warning', 'question']


# --- the request topic -----------------------------------------------------------

@pytest.fixture
def private_ros():
    """A graph of its own, so nothing here could reach a live camera_pi_power."""
    rclpy.init(domain_id=97)
    yield
    if rclpy.ok():
        rclpy.shutdown()


def test_the_cameras_request_is_its_own_topic_and_never_latched(qapp, private_ros):
    from arm_station.ros.bridge import StationBridge
    bridge = StationBridge(node_name='station_shutdown_request_test')
    bridge.start()
    try:
        pub = bridge._camera_off_pub
        assert pub.topic_name == '/station/camera_pi/shutdown'
        # A latched request would turn the Pi off when camera_pi_power restarted.
        assert pub.qos_profile.durability != DurabilityPolicy.TRANSIENT_LOCAL
        sent = []
        pub.publish = sent.append        # caught: nothing leaves this process
        bridge.request_camera_pi_shutdown()
        assert len(sent) == 1
    finally:
        bridge.stop()


# --- the room's lights, last (D-030) ----------------------------------------------

from arm_station.lights import plan as lights  # noqa: E402
from arm_station.lights.power import SWITCH_TRIES  # noqa: E402
from arm_station.ui.shell import SHUTDOWN_LIGHTS  # noqa: E402


def make_run_with_lights():
    asked = []
    clock = Clock()
    run = sd.StationShutdown({d: (lambda d=d: asked.append(d)) for d in sd.ORDER},
                             now=clock)
    return run, asked, clock


def test_the_lights_go_last_so_the_room_is_lit_while_the_arm_parks():
    run, asked, _ = make_run_with_lights()
    play(run, sd.ARM, arm.ON)
    play(run, sd.CAMERAS, camera.UP)
    play(run, sd.LIGHTS, lights.ONLINE)
    assert run.plan() == (sd.ARM, sd.CAMERAS, sd.LIGHTS)
    assert run.start()
    play(run, sd.ARM, arm.CHECKING, arm.OFF)
    play(run, sd.CAMERAS, camera.STOPPING)
    assert asked == [sd.ARM, sd.CAMERAS], 'the lights went before the cameras were off'
    play(run, sd.CAMERAS, camera.OFF)
    assert asked == [sd.ARM, sd.CAMERAS, sd.LIGHTS]
    play(run, sd.LIGHTS, lights.POWERING_OFF, lights.OFF)
    assert run.finished and run.phase(sd.LIGHTS) == sd.OFF


def test_lights_that_never_reported_are_not_in_the_run():
    run, asked, _ = make_run_with_lights()
    play(run, sd.ARM, arm.OFF)
    play(run, sd.CAMERAS, camera.OFF)
    assert run.plan() == ()
    assert run.start() and run.finished and asked == []


def test_a_lights_plug_that_will_not_switch_off_stops_the_run():
    run, _, _ = make_run_with_lights()
    play(run, sd.LIGHTS, lights.ONLINE)
    assert run.start()
    play(run, sd.LIGHTS, lights.POWERING_OFF, lights.FAILED_OFF)
    assert run.failure == (sd.LIGHTS, lights.FAILED_OFF) and not run.finished
    assert page.device_line(run, sd.LIGHTS) == (
        'Room lights: Their plug did not switch off. Ask a grown-up.')


def test_lights_switching_are_held_then_asked():
    run, asked, _ = make_run_with_lights()
    play(run, sd.LIGHTS, lights.POWERING_ON)
    assert run.blockers() == (sd.LIGHTS,)
    run.start()
    assert run.phase(sd.LIGHTS) == sd.HOLDING and asked == []
    play(run, sd.LIGHTS, lights.ONLINE)
    assert asked == [sd.LIGHTS]


def test_the_lights_limit_never_cuts_a_slow_but_working_plug_short():
    worst = SWITCH_TRIES * plug.CHIP_TOOL_TIMEOUT_S + plug.CHIP_TOOL_TIMEOUT_S  # + a lock wait
    assert sd.LIMIT_S[sd.LIGHTS] > worst


def test_the_confirmation_says_the_lights_go_off(station):
    assert SHUTDOWN_LIGHTS in station.shell.shutdown_text((sd.LIGHTS,))
    assert SHUTDOWN_LIGHTS not in station.shell.shutdown_text((sd.ARM,))


def test_a_lights_node_with_no_password_is_left_out(station):
    station.shell.set_lights_power(lights.NOT_CONFIGURED)
    assert station.shell.shutdown.report(sd.LIGHTS) is None
    station.shell.set_lights_power(lights.ONLINE)
    assert sd.LIGHTS in station.shell.shutdown.plan()


def test_a_whole_shut_down_with_the_lights_closes_only_once_they_are_off(station, contract):
    lights_asked = []
    station.shell.ask_lights_off = lambda: lights_asked.append(True)
    station.shell.set_lights_power(lights.ONLINE)
    station.shell.ops_view.shutdown_button.click()
    station.shell.set_arm_power(arm.CHECKING)
    station.shell.set_arm_power(arm.STOPPING)
    station.shell.set_arm_power(arm.OFF)
    station.shell.set_camera_pi_power(camera.STOPPING)
    assert lights_asked == []
    station.shell.set_camera_pi_power(camera.OFF)
    assert lights_asked == [True] and station.closed == []
    station.shell.set_lights_power(lights.POWERING_OFF)
    station.shell.set_lights_power(lights.OFF)
    assert station.closed == [True]


# --- a forced run (D-051) ------------------------------------------------------

def make_forced_run():
    asked, forced = [], []
    clock = Clock()
    run = sd.StationShutdown(
        {d: (lambda d=d: asked.append(d)) for d in sd.ORDER},
        now=clock,
        force={sd.ARM: lambda: forced.append(sd.ARM),
               sd.CAMERAS: lambda: forced.append(sd.CAMERAS)})
    return run, asked, forced, clock


def test_a_forced_run_asks_the_forced_offs_busy_or_not():
    run, asked, forced, _ = make_forced_run()
    play(run, sd.ARM, arm.STARTING)
    play(run, sd.CAMERAS, camera.BOOTING)
    play(run, sd.LIGHTS, lights.ONLINE)
    assert run.start(force=True)
    assert forced == [sd.ARM] and run.phase(sd.ARM) == sd.SWITCHING
    # OFF counts however the node got there: its state may never have changed.
    play(run, sd.ARM, arm.OFF)
    assert forced == [sd.ARM, sd.CAMERAS]
    play(run, sd.CAMERAS, camera.OFF)
    # The lights have no forced off: asked the plain way.
    assert asked == [sd.LIGHTS]
    play(run, sd.LIGHTS, lights.POWERING_OFF, lights.OFF)
    assert run.finished and run.failure is None


def test_a_forced_run_goes_on_past_a_failure():
    run, _, forced, _ = make_forced_run()
    play(run, sd.ARM, arm.ON)
    play(run, sd.CAMERAS, camera.UP)
    run.start(force=True)
    play(run, sd.ARM, arm.STOPPING, arm.FAILED_NO_PLUG)
    assert forced == [sd.ARM, sd.CAMERAS] and run.running
    assert page.device_line(run, sd.ARM) == (
        f'Real arm: {page.STATUS[sd.ARM][arm.FAILED_NO_PLUG]}')
    assert page.device_line(run, sd.CAMERAS) == f'Cameras: {page.SWITCHING_WORDS}'
    play(run, sd.CAMERAS, camera.STOPPING, camera.OFF)
    assert run.finished and run.failure == (sd.ARM, arm.FAILED_NO_PLUG)
    assert not run.running


def test_a_forced_device_that_never_answers_is_left_for_the_next():
    run, _, forced, clock = make_forced_run()
    play(run, sd.ARM, arm.STARTING)
    play(run, sd.CAMERAS, camera.UP)
    run.start(force=True)
    clock.t = sd.ANSWER_S + 1
    run.check()
    assert forced == [sd.ARM], 'a force was given up on at the answer limit'
    clock.t = sd.FORCE_LIMIT_S[sd.ARM] + 1
    run.check()
    assert run.failed_state(sd.ARM) == sd.NO_ANSWER
    assert forced == [sd.ARM, sd.CAMERAS]


def test_force_takes_over_a_run_that_waits_keeping_what_is_off():
    run, asked, forced, _ = make_forced_run()
    play(run, sd.ARM, arm.ON)
    play(run, sd.CAMERAS, camera.BOOTING)
    run.start()
    play(run, sd.ARM, arm.CHECKING, arm.STOPPING, arm.OFF)
    assert run.phase(sd.CAMERAS) == sd.HOLDING
    assert run.plan_left() == (sd.CAMERAS,)
    assert run.force()
    assert run.phase(sd.ARM) == sd.OFF
    assert forced == [sd.CAMERAS] and asked == [sd.ARM]
    assert not run.force(), 'forced twice'


def test_force_after_a_failure_asks_again_from_the_failed_one():
    run, _, forced, _ = make_forced_run()
    play(run, sd.ARM, arm.ON)
    play(run, sd.CAMERAS, camera.UP)
    run.start()
    play(run, sd.ARM, arm.CHECKING, arm.FAILED_SILENT)
    assert not run.running
    assert run.force() and run.running and run.failure is None
    assert forced == [sd.ARM]


def test_the_force_limits_never_cut_a_slow_but_working_force_short():
    """Each node may first finish the one blocking call it was in (the arm's
    stack swap, 180 s, or a plug switch's tries; the Pi's), then runs
    force_off to every timeout. The lights finish a switch on, then off."""
    chip = plug.CHIP_TOOL_TIMEOUT_S
    arm_worst = (max(180, arm.PLUG_TRIES * chip) + chip + 30 + 30
                 + arm.FORCE_STOP_TIMEOUT_S + arm.HALT_SETTLE_S
                 + arm.PLUG_TRIES * chip + 4 * arm.POLL_S
                 + 2.0)                                  # the magnet's wait
    camera_worst = (max(30, camera.PLUG_TRIES * chip) + chip + 30
                    + camera.FORCE_STOP_TIMEOUT_S + camera.HALT_SETTLE_S
                    + camera.PLUG_TRIES * chip + 2 * camera.POLL_S)
    lights_worst = 2 * SWITCH_TRIES * chip + chip
    assert sd.FORCE_LIMIT_S[sd.ARM] > arm_worst
    assert sd.FORCE_LIMIT_S[sd.CAMERAS] > camera_worst
    assert sd.FORCE_LIMIT_S[sd.LIGHTS] > lights_worst


def test_every_busy_state_has_words_for_the_busy_box():
    for device, states in ((sd.ARM, arm.BUSY | {arm.UNKNOWN}),
                           (sd.CAMERAS, camera.BUSY | {camera.UNKNOWN}),
                           (sd.LIGHTS, lights.BUSY | {lights.UNKNOWN})):
        for state in states:
            assert BUSY_WORDS[device].get(state), f'{device} {state}'


# --- the file panel_keeper reads: a switch asked for this close (control-panel.md s15) ----------

def _switch_everything_off(station):
    station.shell.set_arm_power(arm.CHECKING)
    station.shell.set_arm_power(arm.STOPPING)
    station.shell.set_arm_power(arm.OFF)
    station.shell.set_camera_pi_power(camera.STOPPING)
    station.shell.set_camera_pi_power(camera.OFF)


def test_a_switchs_run_leaves_the_file_as_it_closes(station, tmp_path):
    station.shell.closed_by_switch_file = tmp_path / 'closed_by_switch'
    assert station.shell.shutdown_from_switch()
    assert not station.shell.closed_by_switch_file.exists()      # only as it closes
    _switch_everything_off(station)
    assert station.closed == [True]
    assert station.shell.closed_by_switch_file.exists()


def test_the_buttons_run_leaves_no_file(station, tmp_path):
    """Closed on the screen, it stays closed (panel/keeper.py)."""
    station.shell.closed_by_switch_file = tmp_path / 'closed_by_switch'
    station.shell.ops_view.shutdown_button.click()
    _switch_everything_off(station)
    assert station.closed == [True]
    assert not station.shell.closed_by_switch_file.exists()


def test_a_switch_turned_off_during_the_buttons_run_counts(station, tmp_path):
    station.shell.closed_by_switch_file = tmp_path / 'closed_by_switch'
    station.shell.ops_view.shutdown_button.click()
    assert not station.shell.shutdown_from_switch()              # one under way
    _switch_everything_off(station)
    assert station.closed == [True]
    assert station.shell.closed_by_switch_file.exists()


def test_a_run_forced_on_the_page_leaves_no_file(station, tmp_path, monkeypatch):
    """Forcing is a grown-up's, on the page: the switches do not open it."""
    from arm_station.ui import pin_dialog
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: True)
    monkeypatch.setattr(station.shell, '_confirm_force', lambda plan: True)
    station.shell.ask_arm_force_off = lambda: None
    station.shell.ask_cameras_force_off = lambda: None
    station.shell.closed_by_switch_file = tmp_path / 'closed_by_switch'
    station.shell.set_arm_power(arm.STARTING)
    assert station.shell.shutdown_from_switch()
    assert station.shell.force_shutdown()
    _switch_everything_off(station)
    assert station.closed == [True]
    assert not station.shell.closed_by_switch_file.exists()
