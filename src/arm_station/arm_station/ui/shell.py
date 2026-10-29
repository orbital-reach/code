"""Window assembly.

One set of views, two possible arrangements. A trailer with two monitors gets
two windows; a trailer with one gets both views side by side in a single
window. Because the views are plain widgets, that is a config flip rather than
a second implementation.
"""

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (QMainWindow, QMessageBox, QSplitter,
                             QStackedWidget, QWidget)

from arm_station.control import gamepad as gp
from arm_station.health import codes
from arm_station.lights import plan as lights_plan
from arm_station.power import shutdown as sd
from arm_station.ui import pin_dialog
from arm_station.ui.shutdown_page import ShutdownPage
from arm_station.ui.splash import SplashScreen
from arm_station.ui.views import CamerasView, OpsView

# How often a running SHUT DOWN checks on a node that has gone quiet.
SHUTDOWN_CHECK_MS = 1000

# What SHUT DOWN's confirmation says, built from what it will switch off.
SHUTDOWN_TITLE = 'Shut down'
SHUTDOWN_ASK = 'Shut the station down?'
# Off does not park the arm (D-043), so this is a warning: see the control
# panel's ARM_OFF_CONFIRM.
SHUTDOWN_ARM = ('The real arm switches off where it is. It does NOT move to '
                'its resting position first. With its power off it goes limp, '
                'so if it is not resting it may fall and damage itself. Keep '
                'hands clear of it. To rest it first, press No, then GO TO '
                'REST POSE in ARM POSES.')
SHUTDOWN_CAMERAS = 'The camera computer switches off.'
SHUTDOWN_LIGHTS = 'The room lights switch off.'
SHUTDOWN_CLOSES = 'Then the station closes. This takes a minute or two.'
SHUTDOWN_CLOSES_NOW = 'The station closes.'
# The icon switches the arm and the camera Pi back on (D-026).
SHUTDOWN_NEXT_TIME = ('Opening the station next time switches them back on '
                      'by itself.')

# The game controller's on/off events (D-027), as MISSION LOG lines. Going
# quiet while on is a WARN: someone was flying with it.
GAMEPAD_EVENTS = {
    gp.SWITCHED_ON: (codes.GAMEPAD_ON, codes.OK),
    gp.SWITCHED_OFF: (codes.GAMEPAD_OFF, codes.OK),
    gp.LOST: (codes.GAMEPAD_DISCONNECTED, codes.WARN),
}

# The physical control panel says the same three things (D-047).
PANEL_EVENTS = {
    gp.SWITCHED_ON: (codes.PANEL_ON, codes.OK),
    gp.SWITCHED_OFF: (codes.PANEL_OFF, codes.OK),
    gp.LOST: (codes.PANEL_DISCONNECTED, codes.WARN),
}

# And a block program, through block_bridge (D-050).
CODE_EVENTS = {
    gp.SWITCHED_ON: (codes.CODE_ON, codes.OK),
    gp.SWITCHED_OFF: (codes.CODE_OFF, codes.OK),
    gp.LOST: (codes.CODE_DISCONNECTED, codes.WARN),
}


class StationWindow(QMainWindow):
    """A window showing its splash until the stack reports ready.

    And SHUT DOWN's page while that runs, whatever readiness does: turning
    the arm off swaps the stack, and the splash coming and going over the
    page would hide what is happening.
    """

    def __init__(self, title: str, content: QWidget, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)

        self.splash = SplashScreen()
        self.shutdown_page = ShutdownPage()
        self._stack = QStackedWidget()
        self._stack.addWidget(self.splash)
        self._stack.addWidget(content)
        self._stack.addWidget(self.shutdown_page)
        self.setCentralWidget(self._stack)
        self.resize(1280, 800)
        self._ready = False
        self._shutting_down = False

    def set_ready(self, ready: bool) -> None:
        self._ready = bool(ready)
        self._show()

    def set_shutting_down(self, shutting_down: bool) -> None:
        self._shutting_down = bool(shutting_down)
        self._show()

    def _show(self) -> None:
        self._stack.setCurrentIndex(2 if self._shutting_down
                                    else 1 if self._ready else 0)

    @property
    def showing_shutdown(self) -> bool:
        return self._stack.currentIndex() == 2

    @property
    def showing_splash(self) -> bool:
        return self._stack.currentIndex() == 0


class ShellController:

    def __init__(self, layout: str = 'two_window', arm_view_side: str = 'left',
                 mission_store=None, contract=None, scheme=None,
                 cameras=(), on_closed=None):
        """`on_closed` ends the app: SHUT DOWN finished, or CLOSE ANYWAY."""
        self.layout = layout
        self.cameras_view = CamerasView(cameras)
        self.ops_view = OpsView(arm_view_side=arm_view_side,
                                mission_store=mission_store,
                                contract=contract, scheme=scheme)
        self.windows = self._build(layout)

        # The two windows meet here, so this is where one's events reach the
        # other's log: a camera going dark is on the cameras window, and the
        # MISSION LOG that says so is on the ops window.
        self._log = self.ops_view.log_panel
        self.cameras_view.panel.camera_live_changed.connect(self._log_camera)

        # SHUT DOWN (D-025). The arm is asked through the control panel, as
        # TURN ARM OFF asks, and the cameras through their panel's signal.
        # The lights (D-030) have no panel: station_app points
        # ask_lights_off at the bridge where lights.toml names their plug.
        panel = self.ops_view.control_panel
        self.ask_lights_off = lambda: None
        self.shutdown = sd.StationShutdown({
            sd.ARM: lambda: panel.switch_arm(False),
            sd.CAMERAS: self.cameras_view.panel.power_off_requested.emit,
            sd.LIGHTS: lambda: self.ask_lights_off(),
        })
        self._on_closed = on_closed or (lambda: None)
        self._closed = False
        self._shutdown_timer = QTimer()
        self._shutdown_timer.timeout.connect(self._check_shutdown)
        self.ops_view.shutdown_button.clicked.connect(
            lambda: self.request_shutdown())
        for window in self.windows:
            window.shutdown_page.back_requested.connect(self._back_from_shutdown)
            window.shutdown_page.close_requested.connect(self._close)

    def _build(self, layout: str) -> list[StationWindow]:
        if layout == 'single_window':
            split = QSplitter(Qt.Horizontal)
            split.addWidget(self.cameras_view)
            split.addWidget(self.ops_view)
            split.setSizes([700, 900])
            return [StationWindow('Arm Station', split)]

        return [
            StationWindow('Arm Station - Cameras', self.cameras_view),
            StationWindow('Arm Station - Operations', self.ops_view),
        ]

    def set_ready(self, ready: bool) -> None:
        for window in self.windows:
            window.set_ready(ready)

    def apply_findings(self, findings) -> None:
        self.ops_view.apply_findings(findings)

    def set_camera_pi_power(self, state: str) -> None:
        """camera_pi_power's report: to the RESTART button, and the log."""
        self._shutdown_heard(sd.CAMERAS, state)
        if state == self.cameras_view.panel.camera_pi_power:
            return
        self.cameras_view.set_camera_pi_power(state)
        self._log.note_power(state)

    def set_arm_power(self, state: str) -> None:
        """arm_power's report: to TURN ARM ON / OFF and SWITCH, and the log."""
        panel = self.ops_view.control_panel
        self._shutdown_heard(sd.ARM, state)
        if state == panel.arm_power:
            return
        self.ops_view.set_arm_power(state)
        self._log.note_arm_power(state)

    def set_lights_power(self, state: str) -> None:
        """The lights node's report, for SHUT DOWN only. station_app connects
        it only where lights.toml names a plug; NOT_CONFIGURED (no password)
        is a node that cannot switch it, so it is not in the run either."""
        if state == lights_plan.NOT_CONFIGURED:
            return
        self._shutdown_heard(sd.LIGHTS, state)

    def note_gamepad(self, event: str) -> None:
        """The game controller switched on or off, or went quiet while on."""
        line = GAMEPAD_EVENTS.get(event)
        if line is not None:
            self._log.note(codes.SUBSYSTEM_GAMEPAD, *line)

    def note_panel(self, event: str) -> None:
        """The physical control panel switched on or off with T5, or went quiet."""
        line = PANEL_EVENTS.get(event)
        if line is not None:
            self._log.note(codes.SUBSYSTEM_PANEL, *line)

    def note_code(self, event: str) -> None:
        """A block program began or stopped driving, or block_bridge went quiet."""
        line = CODE_EVENTS.get(event)
        if line is not None:
            self._log.note(codes.SUBSYSTEM_CODE, *line)

    def note_code_mode(self, on: bool) -> None:
        """BLOCK CODE was switched on or off (D-050)."""
        self._log.note(codes.SUBSYSTEM_CODE,
                       codes.CODE_MODE_ON if on else codes.CODE_MODE_OFF, codes.OK)

    def _log_camera(self, camera_id: str, live: bool) -> None:
        tile = self.cameras_view.panel.tile(camera_id)
        label = tile.camera.label if tile is not None else camera_id
        self._log.note(codes.SUBSYSTEM_CAMERAS,
                       codes.CAMERA_ON if live else codes.CAMERA_OFF,
                       codes.OK if live else codes.WARN,
                       camera=label.upper())

    def show_all(self) -> None:
        for window in self.windows:
            window.show()

    # --- SHUT DOWN (D-025) -----------------------------------------------------

    def request_shutdown(self) -> bool:
        """Ask, then switch off what is on, then close. False if not started."""
        if not self.shutdown.can_start():
            return False
        if not pin_dialog.require(self.windows[0] if self.windows else None,
                                  'shut the station down'):
            return False
        if not self._confirm_shutdown(self.shutdown.plan()):
            return False
        # The box ran the event loop, so a node may have got busy while it
        # was up: then nothing starts, and no page is left with no run.
        if not self.shutdown.start():
            return False
        for window in self.windows:
            window.set_shutting_down(True)
        self._shutdown_timer.start(SHUTDOWN_CHECK_MS)
        self._draw_shutdown()
        return True

    def shutdown_text(self, plan) -> str:
        """The confirmation, saying only what this station will switch off."""
        parts = [SHUTDOWN_ASK]
        if sd.ARM in plan:
            parts.append(SHUTDOWN_ARM)
        if sd.CAMERAS in plan:
            parts.append(SHUTDOWN_CAMERAS)
        if sd.LIGHTS in plan:
            parts.append(SHUTDOWN_LIGHTS)
        if plan:
            parts += [SHUTDOWN_CLOSES, SHUTDOWN_NEXT_TIME]
        else:
            parts.append(SHUTDOWN_CLOSES_NOW)
        return '\n\n'.join(parts)

    def _confirm_shutdown(self, plan) -> bool:
        # A warning box when the arm is in it: it switches off where it is.
        ask = QMessageBox.warning if sd.ARM in plan else QMessageBox.question
        answer = ask(
            self.windows[-1], SHUTDOWN_TITLE, self.shutdown_text(plan),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return answer == QMessageBox.Yes

    def _shutdown_heard(self, device, state) -> None:
        """A power node reported: to the run, and SHUT DOWN's availability."""
        self.shutdown.reported(device, state)
        self.ops_view.shutdown_button.set_available(self.shutdown.can_start())
        self._draw_shutdown()

    def _check_shutdown(self) -> None:
        self.shutdown.check()
        self._draw_shutdown()

    def _draw_shutdown(self) -> None:
        if not any(window.showing_shutdown for window in self.windows):
            return
        for window in self.windows:
            window.shutdown_page.draw(self.shutdown)
        if not self.shutdown.running:
            self._shutdown_timer.stop()
        if self.shutdown.finished:
            self._close()

    def _back_from_shutdown(self) -> None:
        self._shutdown_timer.stop()
        self.shutdown.reset()
        for window in self.windows:
            window.set_shutting_down(False)
        self.ops_view.shutdown_button.set_available(self.shutdown.can_start())

    def _close(self) -> None:
        self._shutdown_timer.stop()
        if self._closed:
            return
        self._closed = True
        self._on_closed()
