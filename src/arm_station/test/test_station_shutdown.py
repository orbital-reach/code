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
from arm_station.ui.control_panel import ARM_OFF_TEXT
from arm_station.ui.shell import (SHUTDOWN_ARM, SHUTDOWN_CAMERAS,
                                  SHUTDOWN_CLOSES_NOW, ShellController)
from arm_station.ui.views import POSES_TEXT, REST_GO_TEXT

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
def test_it_cannot_start_while_a_node_is_busy_or_has_not_looked(device, state):
    """The node would ignore the request, and the run would wait for nothing."""
    run, asked, _ = make_run()
    play(run, device, state)
    assert not run.can_start()
    assert not run.start()
    assert asked == []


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
def test_it_is_greyed_while_a_power_node_is_busy(station, report):
    device, state = report
    if device == 'arm':
        station.shell.set_arm_power(state)
    else:
        station.shell.set_camera_pi_power(state)
    assert not station.shell.ops_view.shutdown_button.isEnabled()
    assert not station.shell.request_shutdown()
    assert station.confirmations == []


def test_a_node_busy_by_the_time_yes_is_pressed_starts_nothing(station, monkeypatch):
    """The box runs the event loop; a report can land while it is up."""
    def confirm_while_the_cameras_restart(plan):
        station.shell.set_camera_pi_power(camera.CHECKING)
        return True
    monkeypatch.setattr(station.shell, '_confirm_shutdown',
                        confirm_while_the_cameras_restart)
    assert not station.shell.request_shutdown()
    assert not station.showing_shutdown, 'a page was left up with no run'
    assert station.arm_asked == [] and station.cameras_asked == []


def test_the_confirmation_names_only_what_is_on(station):
    assert SHUTDOWN_ARM in station.shell.shutdown_text((sd.ARM, sd.CAMERAS))
    assert SHUTDOWN_CAMERAS in station.shell.shutdown_text((sd.ARM, sd.CAMERAS))
    cameras_only = station.shell.shutdown_text((sd.CAMERAS,))
    assert SHUTDOWN_ARM not in cameras_only and SHUTDOWN_CAMERAS in cameras_only


def test_the_arm_part_warns_that_it_may_fall():
    """The arm is switched off where it is: nothing parks it first (D-043)."""
    assert 'may fall' in SHUTDOWN_ARM and REST_GO_TEXT in SHUTDOWN_ARM
    assert POSES_TEXT in SHUTDOWN_ARM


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


def test_it_cannot_start_while_the_lights_plug_is_switching():
    run, _, _ = make_run_with_lights()
    play(run, sd.LIGHTS, lights.POWERING_ON)
    assert not run.can_start()
    play(run, sd.LIGHTS, lights.OFFLINE)
    assert run.can_start()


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
