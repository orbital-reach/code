"""Window assembly.

One set of views, two possible arrangements: two windows (the default), or
both views side by side in one window (`layout = "single_window"` in
station.toml). Because the views are plain widgets, that is a config flip
rather than a second implementation.

With two windows and a monitor for each, each opens maximized on its own
monitor: the cameras on the leftmost, the operations window on the next
(show_all). With one monitor they open at WINDOW_SIZE on it, as before.
"""

from PyQt5.QtCore import QEvent, Qt, QTimer
from PyQt5.QtGui import QGuiApplication
from PyQt5.QtWidgets import (QMainWindow, QMessageBox, QSplitter,
                             QStackedWidget, QVBoxLayout, QWidget)

from arm_station import door
from arm_station import flashlight
from arm_station import lidar_state
from arm_station.control import gamepad as gp
from arm_station.health import codes
from arm_station.lights import plan as lights_plan
from arm_station.power import arm_sequence as arm_states
from arm_station.power import restart as rs
from arm_station.power import sequence as camera_states
from arm_station.power import shutdown as sd
from arm_station.ui import pin_dialog
from arm_station.ui.control_panel import ARM_OFF_REST_FIRST, ARM_OFF_REST_FIRST_SCREEN
from arm_station.ui.power_cut_notice import PowerCutNotice
from arm_station.ui.shutdown_page import ShutdownPage
from arm_station.ui.splash import SplashScreen
from arm_station.ui.views import CamerasView, OpsView

# How often a running SHUT DOWN checks on a node that has gone quiet.
SHUTDOWN_CHECK_MS = 1000

# A window's size when it is not maximized: on one monitor, and after someone
# un-maximizes one on two.
WINDOW_SIZE = (1280, 800)

# What SHUT DOWN's confirmation says, built from what it will switch off.
SHUTDOWN_TITLE = 'Shut down'
SHUTDOWN_ASK = 'Shut the station down?'
# Off does not park the arm (D-043), so this is a warning: see the control
# panel's ARM_OFF_CONFIRM.
SHUTDOWN_ARM = ('The real arm switches off where it is. It does NOT move to '
                'its resting position first. With its power off it goes limp, '
                'so if it is not resting it may fall and damage itself. Keep '
                'hands clear of it.')
SHUTDOWN_CAMERAS = 'The camera computer switches off.'
SHUTDOWN_LIGHTS = 'The room lights switch off.'
SHUTDOWN_CLOSES = 'Then the station closes. This takes a minute or two.'
SHUTDOWN_CLOSES_NOW = 'The station closes.'
# The icon switches the arm and the camera Pi back on (D-026).
SHUTDOWN_NEXT_TIME = ('Opening the station next time switches them back on '
                      'by itself.')

# When something is busy as SHUT DOWN is pressed (D-051): what each one is
# doing, and the two ways on. A busy node would ignore a plain request, so
# SHUT DOWN either waits for it or forces it.
BUSY_TITLE = 'Shut down: something is still busy'
BUSY_INTRO = 'Something is still busy, so SHUT DOWN cannot start straight away:'
BUSY_WORDS = {
    sd.ARM: {
        arm_states.UNKNOWN: 'The real arm has not said yet whether it is on.',
        arm_states.CHECKING: 'The real arm is checking its power.',
        arm_states.STOPPING: 'The real arm is switching off.',
        arm_states.STARTING: ('The real arm is switching on. This takes about '
                              'two minutes.'),
        arm_states.CONNECTING: 'The station is connecting to the real arm.',
        arm_states.TO_SCREEN: 'The station is switching to the arm on the screen.',
        arm_states.CHANGING_TOOL: 'The real arm is changing its tool.',
    },
    sd.CAMERAS: {
        camera_states.UNKNOWN: 'The camera computer has not said yet whether it is on.',
        camera_states.CHECKING: 'The camera computer is getting ready to restart.',
        camera_states.STOPPING: 'The camera computer is shutting down.',
        camera_states.WAKING: 'The camera computer is switching on.',
        camera_states.BOOTING: ('The camera computer is starting up. This takes '
                                'about a minute.'),
    },
    sd.LIGHTS: {
        lights_plan.UNKNOWN: 'The room lights have not said yet whether they are on.',
        lights_plan.POWERING_ON: 'The room lights are switching on.',
        lights_plan.POWERING_OFF: 'The room lights are switching off.',
    },
}
BUSY_SOMETHING = 'Something is switching.'
WAIT_TEXT = 'WAIT, THEN SHUT DOWN'
FORCE_TEXT = 'FORCE SHUT DOWN'
CANCEL_TEXT = 'Cancel'
BUSY_WAIT = (f'{WAIT_TEXT}: the station shuts each one down as soon as it '
             'has finished. Nothing is cut short.')
BUSY_FORCE = (f'{FORCE_TEXT}: stops what they are doing and switches their '
              'power off now.')
# SHUT DOWN has asked for the PIN since D-032, whichever way it goes.
BUSY_PIN = 'Either way, the station PIN comes next.'
# The choices the busy box returns.
CHOSE_WAIT = 'wait'
CHOSE_FORCE = 'force'

# A forced shut down's confirmation (D-051).
FORCE_TITLE = 'Force shut down'
FORCE_ASK = 'Force the station off now?'
FORCE_WHAT = ('Whatever the arm, the camera computer and the lights are doing '
              'is stopped, and their power is switched off. Each computer is '
              'still asked to shut down first, for up to a minute and a '
              'half; if it cannot, its power is cut anyway, which can damage '
              'its memory card.')
FORCE_ARM = ('The real arm goes limp where it is: if it is not resting it may '
             'fall and damage itself. Keep hands clear of it.')
FORCE_CLOSES = ('Then the station closes. Whatever could not be switched off '
                'is shown first.')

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

# The flashlight's ESP32 answering or not (D-056). Not answering is a WARN,
# as the lights' silence is: its slider does nothing to the real light.
FLASHLIGHT_EVENTS = {
    flashlight.ONLINE: (codes.FLASHLIGHT_CONNECTED, codes.OK),
    flashlight.OFFLINE: (codes.FLASHLIGHT_DISCONNECTED, codes.WARN),
}

# The real lidar's scans arriving or not (docs/lidar.md s22). Not arriving is
# a WARN, as the flashlight's silence is: the 3D view stops gaining dots.
LIDAR_EVENTS = {
    lidar_state.ONLINE: (codes.LIDAR_CONNECTED, codes.OK),
    lidar_state.OFFLINE: (codes.LIDAR_DISCONNECTED, codes.WARN),
}

# The enclosure door, as the flashlight's ESP32 reads it (D-061). Open is a
# WARN: the arm may move with a hand inside. UNKNOWN logs nothing, since the
# flashlight's own line already says the board is not answering.
DOOR_EVENTS = {
    door.OPEN: (codes.DOOR_OPEN, codes.WARN),
    door.CLOSED: (codes.DOOR_CLOSED, codes.OK),
}


def screens_for(windows, screens):
    """
    Choose a monitor for each window, or None.

    Left to right as the desktop arranges them (GNOME's Displays settings);
    top first where they are stacked. None with one window (single_window
    gets no monitor of its own), and with fewer monitors than windows. The
    windows come in ShellController's order, cameras first, so the cameras
    get the leftmost monitor.
    """
    if len(windows) < 2 or len(screens) < len(windows):
        return None
    ordered = sorted(screens, key=lambda s: (s.geometry().x(), s.geometry().y()))
    return ordered[:len(windows)]


class StationWindow(QMainWindow):
    """A window showing its splash until the stack reports ready.

    And SHUT DOWN's page while that runs, whatever readiness does: turning
    the arm off swaps the stack, and the splash coming and going over the
    page would hide what is happening.

    THE POWER WAS CUT's notice (D-080) is above all three, so it shows
    whichever is up.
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
        self.power_cut_notice = PowerCutNotice()
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.power_cut_notice, 0)
        column.addWidget(self._stack, 1)
        self.setCentralWidget(holder)
        self.resize(*WINDOW_SIZE)
        self._ready = False
        self._shutting_down = False
        # The window show_maximized_on waits on, until its first expose.
        self._maximize_on_expose = None

    def show_maximized_on(self, screen) -> None:
        """
        Open maximized on `screen`, a QScreen.

        The desktop maximizes a window on the monitor it stands on, so it is
        first moved there, its normal size centred on the monitor's free
        area: un-maximized, it stays on that monitor.

        The maximize waits for the window's first expose. GNOME's Mutter on
        the station host left a window shown with showMaximized() at its
        normal size, and maximized one asked 0.7 s after show() (2026-11-16,
        two probe windows that took no focus, on DP-1 and DP-2;
        docs/station-gui-testing.md s4, "Lessons from two monitors").
        """
        area = screen.availableGeometry()
        self.move(area.x() + max(0, (area.width() - self.width()) // 2),
                  area.y() + max(0, (area.height() - self.height()) // 2))
        self.winId()
        self._maximize_on_expose = self.windowHandle()
        self._maximize_on_expose.installEventFilter(self)
        self.show()

    def eventFilter(self, watched, event) -> bool:
        if (watched is self._maximize_on_expose
                and event.type() == QEvent.Expose and watched.isExposed()):
            watched.removeEventFilter(self)
            self._maximize_on_expose = None
            QTimer.singleShot(0, self.showMaximized)
        return super().eventFilter(watched, event)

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
        # What flashlight_driver last said, so a latched repeat is not logged.
        self._flashlight_state = None
        self._lidar_state = None
        self._door_state = None
        # Whether teleop last said the door holds the arm: a latched repeat,
        # or a new teleop saying False at its start, logs nothing.
        self._door_frozen = False

        # SHUT DOWN (D-025). The arm is asked through the control panel, as
        # TURN ARM OFF asks, and the cameras through their panel's signal.
        # The lights (D-030) have no panel: station_app points
        # ask_lights_off at the bridge where lights.toml names their plug.
        # A forced SHUT DOWN (D-051) asks each power node for its forced off;
        # station_app points these at the bridge. The lights have none: their
        # node takes a request whenever it comes, so they are asked as ever.
        panel = self.ops_view.control_panel
        self.ask_lights_off = lambda: None
        self.ask_arm_force_off = lambda: None
        self.ask_cameras_force_off = lambda: None
        self.shutdown = sd.StationShutdown({
            sd.ARM: lambda: panel.switch_arm(False),
            sd.CAMERAS: self.cameras_view.panel.power_off_requested.emit,
            sd.LIGHTS: lambda: self.ask_lights_off(),
        }, force={
            sd.ARM: lambda: self.ask_arm_force_off(),
            sd.CAMERAS: lambda: self.ask_cameras_force_off(),
        })
        self._on_closed = on_closed or (lambda: None)
        self._closed = False
        # A switch asked for the SHUT DOWN under way: the station leaves
        # this file as it closes, and panel_keeper opens it again if both
        # switches are on by then (panel/keeper.py, control-panel.md s15).
        # None: nothing is left (no keeper here, and the tests).
        self.closed_by_switch_file = None
        self._switch_asked = False
        self._shutdown_timer = QTimer()
        self._shutdown_timer.timeout.connect(self._check_shutdown)
        self.ops_view.shutdown_button.clicked.connect(
            lambda: self.request_shutdown())
        for window in self.windows:
            window.shutdown_page.back_requested.connect(self._back_from_shutdown)
            window.shutdown_page.close_requested.connect(self._close)
            window.shutdown_page.force_requested.connect(
                lambda: self.force_shutdown())

        # THE POWER WAS CUT and RESTART EVERYTHING (D-080). station_app puts
        # an ask for each device the station can switch back on here, by
        # the supervisor's names (power/restart.py's ARM, CAMERA_PI, LIGHTS).
        self.restart = rs.RestartModel()
        self.ask_restart = {}
        self.confirm_restart = self._confirm_restart
        for window in self.windows:
            window.power_cut_notice.restart_requested.connect(
                lambda: self.restart_everything())
            window.power_cut_notice.dismiss_requested.connect(self._dismiss_power_cut)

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
        self.restart.apply_findings(findings)
        self._draw_power_cut()

    def set_camera_pi_power(self, state: str) -> None:
        """camera_pi_power's report: to the RESTART button, and the log."""
        self._restart_heard(rs.CAMERA_PI, state)
        self._shutdown_heard(sd.CAMERAS, state)
        if state == self.cameras_view.panel.camera_pi_power:
            return
        self.cameras_view.set_camera_pi_power(state)
        self._log.note_power(state)

    def set_arm_power(self, state: str) -> None:
        """arm_power's report: to TURN ARM ON / OFF and SWITCH, and the log."""
        panel = self.ops_view.control_panel
        self._restart_heard(rs.ARM, state)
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
        self._restart_heard(rs.LIGHTS, state)
        self._shutdown_heard(sd.LIGHTS, state)

    def note_gamepad(self, event: str) -> None:
        """The game controller switched on or off, or went quiet while on."""
        line = GAMEPAD_EVENTS.get(event)
        if line is not None:
            self._log.note(codes.SUBSYSTEM_GAMEPAD, *line)

    def note_panel(self, event: str) -> None:
        """The control panel heard, ignored (THE SCREEN IS IN CHARGE), or quiet."""
        line = PANEL_EVENTS.get(event)
        if line is not None:
            self._log.note(codes.SUBSYSTEM_PANEL, *line)

    def note_screen_mode(self, on: bool) -> None:
        """The control panel's SCREEN MODE switched on or off (D-079)."""
        self._log.note(codes.SUBSYSTEM_PANEL,
                       codes.SCREEN_MODE_ON if on else codes.SCREEN_MODE_OFF, codes.OK)

    def note_code(self, event: str) -> None:
        """A block program began or stopped driving, or block_bridge went quiet."""
        line = CODE_EVENTS.get(event)
        if line is not None:
            self._log.note(codes.SUBSYSTEM_CODE, *line)

    def note_flashlight(self, state: str) -> None:
        """The flashlight's ESP32 began or stopped answering: to its slider,
        and to the log when it changed."""
        self.ops_view.control_panel.flashlight.set_state(state)
        line = FLASHLIGHT_EVENTS.get(state)
        if line is None or state == self._flashlight_state:
            return
        self._flashlight_state = state
        self._log.note(codes.SUBSYSTEM_FLASHLIGHT, *line)

    def note_lidar(self, state: str) -> None:
        """The real lidar's scans began or stopped arriving: to the log when it changed."""
        line = LIDAR_EVENTS.get(state)
        if line is None or state == self._lidar_state:
            return
        self._lidar_state = state
        self._log.note(codes.SUBSYSTEM_LIDAR, *line)

    def note_scan_result(self, word: str) -> None:
        """
        A press of SCAN THE ROOM did not start, or a scan stopped partway: to the log.

        Before 2026-12-04 only teleop's log said so, and the button just
        seemed dead (docs/lidar.md s22). STARTED says nothing: the button
        turning into STOP SCAN says it. Nor NO_LIDAR: SCAN THE ROOM is shown
        only with the lidar on, and the log's words are about moving the arm.
        """
        if word in (lidar_state.SCAN_STARTED, lidar_state.SCAN_NO_LIDAR):
            return
        if word == lidar_state.SCAN_STOPPED:
            self._log.note(codes.SUBSYSTEM_LIDAR, codes.SCAN_STOPPED, codes.WARN)
        else:
            self._log.note(codes.SUBSYSTEM_LIDAR, codes.SCAN_NOT_STARTED, codes.WARN)

    def note_door(self, state: str) -> None:
        """The enclosure door opened or shut: to the log when it changed.

        An UNKNOWN in between is remembered, so the door is logged again
        once the board answers, even if it did not move.
        """
        if state not in (door.OPEN, door.CLOSED, door.UNKNOWN):
            return
        if state == self._door_state:
            return
        self._door_state = state
        line = DOOR_EVENTS.get(state)
        if line is not None:
            self._log.note(codes.SUBSYSTEM_DOOR, *line)

    def note_door_frozen(self, frozen: bool) -> None:
        """The door began, or stopped, holding the real arm (D-061, amended 2026-11-30)."""
        frozen = bool(frozen)
        if frozen == self._door_frozen:
            return
        self._door_frozen = frozen
        if frozen:
            self._log.note(codes.SUBSYSTEM_DOOR, codes.ARM_DOOR_HELD, codes.WARN)
        else:
            self._log.note(codes.SUBSYSTEM_DOOR, codes.ARM_DOOR_FREED, codes.OK)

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

    def show_all(self, screens=None) -> None:
        """
        Show every window, each on a monitor of its own if there are enough.

        Maximized there, the cameras' on the leftmost (screens_for);
        otherwise as the desktop places them. `screens` is for tests; the
        station's are QGuiApplication's, read once here, so a monitor
        plugged in later moves nothing.
        """
        if screens is None:
            screens = QGuiApplication.screens()
        own = screens_for(self.windows, screens)
        for i, window in enumerate(self.windows):
            if own is None:
                window.show()
            else:
                window.show_maximized_on(own[i])

    # --- THE POWER WAS CUT (D-080) ----------------------------------------------

    def restart_everything(self) -> bool:
        """RESTART EVERYTHING: a yes, then ask each device the cut left off.
        False if nothing was asked."""
        if not self.restart.can_restart(self.ask_restart):
            return False
        asked = self.restart.to_ask(self.ask_restart)
        if not self.confirm_restart(self.restart.confirm_text(asked)):
            return False
        # The cut may have ended, or a device come back, while the box was up.
        asked = self.restart.to_ask(self.ask_restart)
        if not asked:
            return False
        self.restart.pressed(asked)
        for name in asked:
            self.ask_restart[name]()
        self._draw_power_cut()
        return True

    def _confirm_restart(self, text) -> bool:
        answer = QMessageBox.question(
            self.windows[-1], rs.CONFIRM_TITLE, text,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return answer == QMessageBox.Yes

    def _dismiss_power_cut(self) -> None:
        self.restart.dismiss()
        self._draw_power_cut()

    def _restart_heard(self, device, state) -> None:
        self.restart.reported(device, state)
        self._draw_power_cut()

    def _draw_power_cut(self) -> None:
        for window in self.windows:
            window.power_cut_notice.draw(self.restart, self.ask_restart)

    # --- SHUT DOWN (D-025) -----------------------------------------------------

    def request_shutdown(self) -> bool:
        """Ask, then switch off what is on, then close. False if not started.

        Something busy is never a reason to refuse (D-051): the operator is
        told what, and chooses to wait for it or to force it.
        """
        if not self.shutdown.can_start():
            return False
        blockers = self.shutdown.blockers()
        choice = CHOSE_WAIT
        if blockers:
            choice = self._ask_when_busy(self.busy_text(blockers))
            if choice not in (CHOSE_WAIT, CHOSE_FORCE):
                return False
        force = choice == CHOSE_FORCE
        if not pin_dialog.require(self.windows[0] if self.windows else None,
                                  'force the station off' if force
                                  else 'shut the station down'):
            return False
        confirmed = (self._confirm_force(self.shutdown.plan()) if force
                     else self._confirm_shutdown(self.shutdown.plan()))
        if not confirmed:
            return False
        # A node may have got busy while the boxes were up: a plain run then
        # waits for it, which is what it would have been told.
        if not self.shutdown.start(force=force):
            return False
        for window in self.windows:
            window.set_shutting_down(True)
        self._shutdown_timer.start(SHUTDOWN_CHECK_MS)
        self._draw_shutdown()
        return True

    def shutdown_from_switch(self) -> bool:
        """SHUT DOWN, asked by the control panel's switch 1 or 2 turning off
        (D-072). False if one is already under way.

        No PIN and no question: the switch is a person asking, as the
        2026-10-15 plan has it for T1 (control-panel.md s3). Anything busy
        is waited for, never forced: forcing is a grown-up's, on the page.

        One already under way counts as the switch's too (s15): turned back
        on before it ends, the switches open the station again.
        """
        if not self.shutdown.can_start():
            if self.shutdown.running:
                self._switch_asked = True
            return False
        if not self.shutdown.start(force=False):
            return False
        self._switch_asked = True
        for window in self.windows:
            window.set_shutting_down(True)
        self._shutdown_timer.start(SHUTDOWN_CHECK_MS)
        self._draw_shutdown()
        return True

    def force_shutdown(self) -> bool:
        """FORCE SHUT DOWN on the page: the run under way, or the one that
        failed, made a forced one. PIN and a yes first. False if not."""
        if not self.shutdown.phase_any() or self.shutdown.forced:
            return False
        if not pin_dialog.require(self.windows[0] if self.windows else None,
                                  'force the station off'):
            return False
        if not self._confirm_force(self.shutdown.plan_left()):
            return False
        if not self.shutdown.force():
            return False
        # A grown-up's, on the page: the switches do not open it again.
        self._switch_asked = False
        self._shutdown_timer.start(SHUTDOWN_CHECK_MS)
        self._draw_shutdown()
        return True

    def busy_text(self, blockers) -> str:
        """The busy box: what each busy one is doing, and the two ways on."""
        lines = [BUSY_INTRO]
        for device in blockers:
            words = BUSY_WORDS[device].get(self.shutdown.report(device), BUSY_SOMETHING)
            lines.append(f'  \u2022 {words}')
        return '\n\n'.join(['\n'.join(lines), BUSY_WAIT, BUSY_FORCE, BUSY_PIN])

    def force_text(self, plan) -> str:
        """A forced shut down's confirmation."""
        parts = [FORCE_ASK, FORCE_WHAT]
        if sd.ARM in plan:
            parts.append(FORCE_ARM)
        parts += [FORCE_CLOSES, SHUTDOWN_NEXT_TIME]
        return '\n\n'.join(parts)

    def _ask_when_busy(self, text) -> str:
        box = QMessageBox(QMessageBox.Warning, BUSY_TITLE, text,
                          parent=self.windows[-1])
        wait = box.addButton(WAIT_TEXT, QMessageBox.AcceptRole)
        force = box.addButton(FORCE_TEXT, QMessageBox.DestructiveRole)
        cancel = box.addButton(CANCEL_TEXT, QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec_()
        clicked = box.clickedButton()
        return (CHOSE_WAIT if clicked is wait
                else CHOSE_FORCE if clicked is force else None)

    def _confirm_force(self, plan) -> bool:
        answer = QMessageBox.warning(
            self.windows[-1], FORCE_TITLE, self.force_text(plan),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return answer == QMessageBox.Yes

    def shutdown_text(self, plan) -> str:
        """The confirmation, saying only what this station will switch off."""
        parts = [SHUTDOWN_ASK]
        if sd.ARM in plan:
            # GO TO REST POSE rests the arm the controls fly: on the screen
            # arm, that is the one on the screen (2026-11-02).
            on_screen = self.ops_view.control_panel.arm_power == arm_states.ON_SCREEN
            parts.append(f'{SHUTDOWN_ARM} '
                         f'{ARM_OFF_REST_FIRST_SCREEN if on_screen else ARM_OFF_REST_FIRST}')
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
        # A forced run that could not switch everything off says so first.
        if self.shutdown.finished and self.shutdown.failure is None:
            self._close()

    def _back_from_shutdown(self) -> None:
        self._shutdown_timer.stop()
        self._switch_asked = False
        self.shutdown.reset()
        for window in self.windows:
            window.set_shutting_down(False)
        self.ops_view.shutdown_button.set_available(self.shutdown.can_start())

    def _close(self) -> None:
        self._shutdown_timer.stop()
        if self._closed:
            return
        self._closed = True
        if self._switch_asked and self.closed_by_switch_file is not None:
            try:
                self.closed_by_switch_file.touch()
            except OSError as error:
                print(f'station: {self.closed_by_switch_file} not left ({error}): '
                      'the switches will not open the station again by themselves')
        self._on_closed()
