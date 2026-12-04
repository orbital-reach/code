"""The two top-level views.

P0 ships their layout skeleton with placeholder panels; later phases fill the
panels in. Neither view knows anything about the window containing it, which is
what lets the same widgets serve both the two-monitor and one-monitor layouts.
"""

import math

from PyQt5.QtCore import pyqtSignal, QSize, Qt
from PyQt5.QtGui import QFontMetricsF
from PyQt5.QtWidgets import (QActionGroup, QComboBox, QHBoxLayout, QLabel, QMenu,
                             QMessageBox, QPushButton, QSizePolicy, QSplitter,
                             QStyle, QStyleOptionComboBox, QVBoxLayout, QWidget)

from arm_station.health import codes
from arm_station.health.log_model import short_name
from arm_station import lidar_mode
from arm_station.panel import startup
from arm_station.power import arm_sequence
from arm_station.ui import pin_dialog
from arm_station.ui.arm_view import ArmViewDrawer
from arm_station.ui.camera_view import DEFAULT_GRID_SLOTS, CamerasPanel
from arm_station.ui.control_panel import ARM_POWER_STATUS, ControlPanel
from arm_station.ui.log_strip import LogStrip
from arm_station.ui.mission_panel import MissionPanel
from arm_station.ui.rviz_view import EmbeddedRvizView
from arm_station.ui.shutdown_page import ShutdownButton
from arm_station.assist import waypoints as wp
from arm_station.cameras import things as thing_views
from arm_station.ui.waypoints_panel import WaypointsPanel


# PATH's width beside the cameras: its buttons' words fit, and the grid keeps
# the rest.
WAYPOINTS_WIDTH = 330

# PATH opens from a tab down the cameras window's right edge (the operator,
# 2026-11-11: "the "path" button in the camera views really should be a
# labeled arrow on the right side of the screen that when clicked expands
# the path pane like the path button already does"). It was a PATH button
# in the cameras' title row. Its letters stand one under another, so they
# read without tipping your head, and its arrow points the way the pane
# goes: out to the left to open, back to the right to shut.
PATH_LETTERS = '\n'.join('PATH')
PATH_TAB_OPEN_TEXT = '\u25c0\n\n' + PATH_LETTERS
PATH_TAB_SHUT_TEXT = '\u25b6\n\n' + PATH_LETTERS
PATH_TAB_OPEN_TIP = 'Show the path: waypoints for the arm to follow'
PATH_TAB_SHUT_TIP = 'Hide the path'
PATH_TAB_WIDTH = 34


class PathTab(QPushButton):
    """The tab on the cameras window's right edge that opens and shuts PATH.

    Checked is open. As tall as the window, so it is the window's edge
    rather than one more button to find.
    """

    def __init__(self, parent=None):
        super().__init__(PATH_TAB_OPEN_TEXT, parent)
        self.setObjectName('pathTab')
        self.setCheckable(True)
        self.setFixedWidth(PATH_TAB_WIDTH)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.toggled.connect(self._draw)
        self._draw(False)

    def _draw(self, open_: bool) -> None:
        self.setText(PATH_TAB_SHUT_TEXT if open_ else PATH_TAB_OPEN_TEXT)
        self.setToolTip(PATH_TAB_SHUT_TIP if open_ else PATH_TAB_OPEN_TIP)


class ToolBox(QComboBox):
    """A dropdown as wide as the item it shows, its list as wide as its longest.

    QComboBox sizes itself to its widest item whatever its size policy, and
    in the ARM VIEW's title row every pixel of it is a pixel the ARM VIEW
    can no longer be dragged narrower (TOOL_CHOICES).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.currentIndexChanged.connect(lambda _index: self.updateGeometry())

    def sizeHint(self) -> QSize:
        """Qt 5's own hint for the one item shown: test_arm_view holds it
        equal to a plain QComboBox holding that item alone."""
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        metrics = self.fontMetrics()
        text = QSize(metrics.boundingRect(self.currentText()).width(),
                     max(math.ceil(QFontMetricsF(self.font()).height()), 14) + 2)
        return self.style().sizeFromContents(QStyle.CT_ComboBox, option, text, self)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def showPopup(self) -> None:
        view = self.view()
        view.setMinimumWidth(view.sizeHintForColumn(0) + 2 * view.frameWidth()
                             + self.style().pixelMetric(QStyle.PM_ScrollBarExtent))
        super().showPopup()


class CamerasView(QWidget):

    def __init__(self, cameras=(), grid_slots=None, parent=None):
        super().__init__(parent)
        self.setObjectName('camerasView')

        # P4. The panel owns both the grid and the strip, because a tile
        # moves between them and splitting that across two widgets would put
        # the ownership question in the window.
        self.panel = CamerasPanel(
            cameras, grid_slots if grid_slots is not None else DEFAULT_GRID_SLOTS)
        # PATH (D-053): the assisted-mode waypoints, right of the cameras, where
        # the things they name are seen. Hidden until its tab is pressed.
        self.waypoints = WaypointsPanel()
        self.waypoints.setFixedWidth(WAYPOINTS_WIDTH)
        self.waypoints.setVisible(False)
        self.path_tab = PathTab()
        self.path_tab.toggled.connect(self.waypoints.setVisible)
        # Right-click a thing to make it a waypoint (D-053, stage 3); the
        # things wear the list's numbers.
        self.panel.object_menu_requested.connect(self._on_object_menu)
        self.waypoints.plan_changed.connect(self.panel.set_waypoints)
        # EXIT PATH shuts it; the station puts the arm in Point the head.
        self.waypoints.exit_requested.connect(lambda: self.show_path(False))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.panel, 1)
        layout.addWidget(self.path_tab)
        layout.addWidget(self.waypoints)

    def show_path(self, shown=True) -> None:
        """Open (or shut) PATH, as its tab does, and turn the tab's arrow."""
        self.path_tab.setChecked(shown)

    def mode_chosen(self, mode: str) -> None:
        """Assisted mode picked from the mode list opens PATH at once (2026-10-30)."""
        if mode == 'ASSIST':
            self.show_path(True)

    def mode_shown(self, mode: str) -> None:
        """The arm's mode changed: PATH open in Assisted mode, shut in any other.

        The operator, 2026-11-12: "closed by default unless assisted mode is
        on, then it opens by default, and closes again when at a different
        mode (obviously it can be opend and closed manually)". So each
        change of mode puts PATH back to that mode's default, and its tab
        opens or shuts it by hand until the next change. Its list is kept
        either way. Until then PATH opened in Assisted mode and stayed open.
        """
        self.show_path(mode == 'ASSIST')

    def mission_opened(self, mission) -> None:
        """A mission that brings waypoints (D-053, stage 4) puts them in PATH.

        PATH itself stays as the arm's mode has it (mode_shown): the
        mission's first path step asks for Assisted mode, which opens it.
        Until 2026-11-12 opening such a mission opened PATH whatever the
        mode.
        """
        if mission is not None and mission.waypoints:
            self.waypoints.load(mission.waypoints, source=mission.id)

    def mission_closed(self) -> None:
        """Closing it takes its waypoints away again, edited or not; a list of the child's own stays."""
        self.waypoints.unload(self.waypoints.source)

    def thing_label(self, name: str) -> str:
        """A thing's name as a child reads it: a tag's from tags.yaml, else its own."""
        tag = thing_views.tag_of(name)
        if tag is not None:
            from arm_station.cameras import tags as tag_views
            return tag_views.label(tag, self.panel.tag_names)
        return wp.label(name)

    def menu_entries(self, name: str, kind: str) -> list:
        """(text, do) for a right-click on `name`: the purposes it can have, and its waypoints to remove."""
        label = self.thing_label(name)
        out = [(f'{wp.ACTION_WORDS[action]} {label}',
                lambda a=action: self.add_waypoint(name, a))
               for action in self.waypoints.list.actions_for(kind, name)]
        for number, w in enumerate(self.waypoints.list.items, start=1):
            if w.object == name:
                out.append((f'Remove step {number}', lambda i=w.id: self.waypoints.remove(i)))
        return out

    def add_waypoint(self, name: str, action: str):
        """Add a waypoint at the end of PATH, and open PATH to show it."""
        w = self.waypoints.add(name, action)
        self.show_path(True)
        return w

    def _on_object_menu(self, camera_id, name, kind, where) -> None:
        menu = QMenu(self)
        for text, do in self.menu_entries(name, kind):
            menu.addAction(text).triggered.connect(lambda _=False, do=do: do())
        menu.exec_(where)

    def set_frame(self, camera_id, image) -> None:
        self.panel.set_frame(camera_id, image)

    def apply_liveness(self, liveness) -> None:
        self.panel.apply_liveness(liveness)

    def set_camera_pi_power(self, state) -> None:
        self.panel.set_camera_pi_power(state)


# The lidar's point cloud is in the ARM VIEW (docs/lidar.md section 10), so
# the way to start it over is too: in the SCAN OPTIONS menu since D-054, beside how
# the lidar scans, because three buttons for the lidar did not fit the title
# row (docs/lidar.md s12). The cameras window's LIDAR side has its own.
# Its words, SCAN OPTIONS since 2026-11-02: the operator asked for "scan
# mode or scan options" in place of LIDAR, and it holds Clear scan as well
# as the modes. It makes the title row 63 px wider, and the title row is how
# narrow the ARM VIEW can be dragged: with ARM POSES showing, 57 px under an
# even split at 1920x1080, from 120 (docs/station-gui-testing.md s4).
LIDAR_MENU_TEXT = 'SCAN OPTIONS'
LIDAR_MENU_TOOLTIP = 'How the lidar scans, and starting its scan over'
LIDAR_CLEAR_TEXT = 'Clear scan'
LIDAR_CLEAR_TOOLTIP = 'Forget the lidar\'s points and start a new scan'

# What is on the flange (D-031): the station's words for arm_power's tools
# (power/tool.py), in the order the dropdown lists them. The flexible
# gripper is the Digger and the adaptive gripper the Gripper (the user,
# 2026-12-04; D-063, amended); until then each was named as Elephant names
# it. The box is as wide as the one it shows (ToolBox): sized to the
# longest name of then, "Adaptive gripper", it cost the ARM VIEW's title
# row 59 px with every tool, and with the lidar in Automatic the row's 891
# px floor would have been 950, past the 948 px of an even split at
# 1920x1080 (offscreen, 2026-11-06, docs/adaptive-gripper.md).
TOOL_CHOICES = (('Digger', 'flexible_gripper'),
                ('Gripper', 'adaptive_gripper'), ('Lidar', 'lidar'),
                ('Magnet', 'magnet'), ('Nothing', 'none'))
TOOL_LABEL = 'TOOL'
# While block code has given the arm on the screen a tool of its own (D-057),
# the dropdown still says what the real arm has, and this says why the
# screen shows something else.
TOOL_SCREEN_TOOLTIP = ('The real arm has: {fitted}. Block code has given the '
                       'arm on the screen: {flown}, until BLOCK CODE is '
                       'switched off.')
TOOL_CONFIRM = ('Change what is on the arm to: {name}?\n\n'
                'The station restarts the arm\'s controls with it. The arm '
                'stays where it is. Only do this with that tool fitted.')
# Where no real arm is configured (D-083) the arm on the screen is the only
# arm, and nothing has to be fitted by hand.
TOOL_CONFIRM_SCREEN = ('Change what the arm on the screen has to: {name}?\n\n'
                       'The station restarts the arm\'s controls with it. '
                       'The arm stays where it is.')
# The arm's poses for the tool fitted, its home and its rest, in one menu
# (D-044): four buttons did not fit the ARM VIEW's title row beside the
# others. GO HOME is offered on either arm, once the controls are; the rest
# and the SETs, grown-ups' items, only while the real arm is connected.
# Named "ARM POSES" wherever the station tells someone to pick one of them.
POSES_TEXT = 'ARM POSES'
POSES_TOOLTIP = ('Send the arm home or to rest, or make where it is now its '
                 'home or its rest pose')
# HOME's pose (D-044). SET makes it where the arm is now; GO presses HOME,
# as the gamepad's Back does, on the screen arm too. Both in ARM POSES: GO
# HOME was a button of its own in the title row from 2026-10-22 to
# 2026-10-29, when the operator put it back ("it does not make sense for it
# to get its own button when the rest pose doesnt either").
HOME_SET_TEXT = 'SET HOME'
HOME_SET_TOOLTIP = 'Make where the arm is now its home with this tool'
HOME_GO_TEXT = 'GO HOME'
HOME_GO_TOOLTIP = 'Send the arm to its home. Press again to stop it on the way.'
HOME_CONFIRM = ('Make where the arm is now its home with: {name}?\n\n'
                'Every GO HOME will bring the arm here from now on, and so '
                'will TURN ARM ON. GO TO REST POSE comes here first, then '
                'goes down into the rest pose, up and over first if the '
                'straight way would pass lower than it rests.')
HOME_TITLE = 'Home'
# What teleop answered (cartesian_teleop.HOME_RESULTS), in words.
HOME_RESULTS = {
    'SET': 'Saved. Home with {name} is here from now on.',
    'NO_STORE': 'Home can only be set on the real arm.',
    'MOVING': 'The arm is going home or to rest. Wait for it to stop, then try again.',
    'NO_POSITION': 'The station cannot tell where the arm is right now, so nothing '
                   'was changed.',
    'OUTSIDE_LIMITS': 'A joint is at the end of its travel. Move it back a little '
                      'and try again. Nothing was changed.',
    'OUTSIDE_WALLS': 'Not saved: part of the arm is outside its invisible walls '
                     'here, where going home could never take it. Move it back '
                     'inside and try again.',
    'INTO_ITSELF': 'Not saved: two parts of the arm are touching each other here, '
                   'where going home could never take it. Turn the wrist back '
                   'and try again.',
    'NOT_SAVED': 'Home could not be saved. Nothing was changed.',
}
# The arm's resting pose for the tool fitted (D-035). SET makes it where the
# arm is now; GO presses PARK. In ARM POSES since D-044; they were two
# buttons of their own. GO works on the screen arm too since 2026-11-02,
# which has the real arm's poses; the SETs are the real arm's alone.
REST_SET_TEXT = 'SET REST POSE'
REST_SET_TOOLTIP = 'Make where the arm is now its resting pose with this tool'
REST_GO_TEXT = 'GO TO REST POSE'
REST_GO_TOOLTIP = 'Send the arm home, then down into its resting pose'
REST_CONFIRM = ('Make where the arm is now its rest pose with: {name}?\n\n'
                'GO TO REST POSE will bring the arm here from now on, home '
                'first and then down. TURN ARM OFF and SHUT DOWN '
                'switch it off wherever it is, and SWITCH TO SIMULATION '
                'leaves it wherever it is. Whether it stays put here when its '
                'power is cut is up to you.')
REST_TITLE = 'Rest pose'
REST_TOOL_WORDS = {'flexible_gripper': 'the digger',
                   'adaptive_gripper': 'the gripper', 'lidar': 'the lidar',
                   'magnet': 'the magnet', 'none': 'no tool'}
# Above SET HOME and SET REST POSE while they cannot be pressed: a pose is
# set on the real arm only, so one set on the screen arm never becomes the
# real one's (D-035). The operator, 2026-11-02, chose to see them greyed
# with the reason on the screen arm rather than not at all.
POSES_REAL_ONLY = {
    arm_sequence.ON_SCREEN: 'Real arm only: SWITCH TO REAL ARM first',
    arm_sequence.OFF: 'Real arm only: TURN ARM ON first',
}
POSES_REAL_ONLY_WAIT = 'Real arm only: it is not ready yet'
POSES_REAL_ONLY_TEXT = 'Real arm only'
# What teleop answered (cartesian_teleop.PARK_RESULTS), in words.
REST_RESULTS = {
    'SET': 'Saved. The arm will rest here with {name} from now on.',
    'NO_STORE': 'The rest pose can only be set on the real arm.',
    'MOVING': 'The arm is going home or to rest. Wait for it to stop, then try again.',
    'NO_POSITION': 'The station cannot tell where the arm is right now, so nothing '
                   'was changed.',
    'NO_HOME': 'This arm has no home pose to come down from, so nothing was changed.',
    'OUTSIDE_LIMITS': 'A joint is at the end of its travel. Move it back a little '
                      'and try again. Nothing was changed.',
    'NOT_SAVED': 'The rest pose could not be saved. Nothing was changed.',
}
# Which arm the controls fly (D-028): the real one, or the one on the screen
# while the real one stays switched on. In the ARM VIEW because that is the
# arm it changes (the operator's choice, 2026-10-20; it was FLY ON THE SCREEN
# / USE THE REAL ARM in the CONTROLS title row). It only asks, and what it
# says follows arm_power's report. "Switch to" says it is where the button
# goes, not where you are.
#
# To the screen is a grown-up's, like TURN ARM OFF (D-045): the PIN, then a
# warning, because the real arm is left wherever it is, not parked, and an
# arm that is not resting falls if its power goes. Back to the real arm asks
# no PIN, like TURN ARM ON: since D-039 it is how every day reaches the arm.
SCREEN_TO_TEXT = 'SWITCH TO SIMULATION'
SCREEN_BACK_TEXT = 'SWITCH TO REAL ARM'
SCREEN_TO_TOOLTIP = 'Control the arm on the screen; the real arm stays on, where it is'
SCREEN_BACK_TOOLTIP = 'Connect the real arm again, where it is'
SCREEN_TO_TITLE = 'Switch to simulation'
SCREEN_BACK_TITLE = 'Switch to the real arm'
SCREEN_TO_CONFIRM = ('Switch to the simulation?\n\n'
                     'The controls move the arm on the screen. The real arm '
                     'stays switched on where it is. It does NOT move to its '
                     'resting position first. If its power goes while it is not '
                     'resting - TURN ARM OFF, SHUT DOWN or a power cut - it goes '
                     'limp and may fall and damage itself. Keep hands clear of it.'
                     '\n\nTo rest it first, press No, then GO TO REST POSE in '
                     'ARM POSES.')
SCREEN_BACK_CONFIRM = ('Switch to the real arm?\n\n'
                       'The station connects to it again, where it is now. It '
                       'does not move by itself, and nothing you did on the '
                       'screen is repeated.')
# Why SWITCH is greyed, under the ARM VIEW's title row and as its tooltip.
# Until 2026-11-02 the button was hidden whenever it could not be pressed,
# and the CONTROLS' line saying why is folded away as the station opens.
# The operator: "there should still be the button to switch to real arm,
# but it should have some sort of inidcation that it cant be chosen because
# the real arm is not up yet". A state not here (a failure) says what the
# CONTROLS' line says.
SCREEN_WAIT = {
    arm_sequence.UNKNOWN: 'Checking whether the real arm is on...',
    arm_sequence.CHECKING: 'Checking the real arm...',
    arm_sequence.STARTING: ('The real arm is switching on. This takes about '
                            'two minutes. Until then you control the arm on the '
                            'screen.'),
    arm_sequence.CONNECTING: 'Connecting to the real arm...',
    arm_sequence.TO_SCREEN: 'Switching to the arm on the screen...',
    arm_sequence.STOPPING: 'The real arm is switching off.',
    arm_sequence.CHANGING_TOOL: 'Changing what is on the arm...',
    arm_sequence.OFF: ('The real arm is off. TURN ARM ON, in CONTROLS, '
                       'switches it on.'),
}
# How the lidar scans (D-054), beside TOOL while the lidar is fitted. The
# lidar reads well only while the arm is still, and only still scans are
# kept whichever is picked: they differ in who does the stopping.
SCAN_MODE_CHOICES = (
    ('Manual scan', lidar_mode.SCAN_MANUAL,
     'You move the arm and stop it. Each time it stops, the lidar scans.'),
    ('Semi-auto scan', lidar_mode.SCAN_SEMI,
     'You move the arm, and it stops by itself every little while to scan.'),
    ('Automatic scan', lidar_mode.SCAN_AUTO,
     'Press SCAN THE ROOM: the arm stands up and turns its wrist round, '
     'stopping to scan as it goes.'),
)
SCAN_ROOM_TEXT = 'SCAN THE ROOM'
SCAN_ROOM_TOOLTIP = ('The arm stands up and turns its wrist round, stopping '
                     'to scan as it goes. Keep hands clear of it.')
# While teleop's SCAN runs: the same button stops it, and says how far it is.
SCAN_STOP_TEXT = 'STOP SCAN  {percent}%'
# How many sweeps the cloud remembers (D-078), under the scan modes: the
# user's "only see the most recent X sweeps". The counts are lidar_mode's.
KEEP_EVERY_TEXT = 'Remember every sweep'
KEEP_EVERY_TOOLTIP = 'Every point the lidar scans stays until Clear scan.'
KEEP_LAST_TEXT = 'Remember only the last {n} sweeps'
KEEP_LAST_TOOLTIP = ('The lidar forgets as it goes, so its points show what '
                     'its last {n} sweeps saw. A sweep is one turn of the '
                     'lidar, a tenth of a second, while the arm is still.')


class OpsView(QWidget):

    # Asks the lidar's cloud_builder to start over. Only asks: the cloud in
    # the ARM VIEW emptying is the answer.
    lidar_clear_requested = pyqtSignal()
    # Asks arm_power to restart with another tool on the flange (D-031), or
    # screen_tool where no real arm is configured (D-083). Only asks: the
    # dropdown moves when the node says the tool did.
    tool_requested = pyqtSignal(str)
    # Manual, Semi-auto or Automatic scanning (lidar_mode.SCAN_MODES): the
    # operator's choice, saved by station_app (D-054).
    scan_mode_changed = pyqtSignal(str)
    # How many sweeps the cloud remembers, 0 for all (lidar_mode.KEEP_SWEEPS):
    # the operator's choice, saved and sent latched by station_app (D-078).
    keep_sweeps_changed = pyqtSignal(int)
    # SCAN THE ROOM, or STOP SCAN while one runs. Only asks: it is a press of
    # /joy's lidar_scan, and the button follows teleop's mode.
    scan_room_requested = pyqtSignal()
    # SET REST POSE (after the PIN and a yes) and GO TO REST POSE (D-035).
    # Only ask: teleop answers SET, and GO is a PARK press on /joy.
    rest_set_requested = pyqtSignal()
    rest_go_requested = pyqtSignal()
    # SET HOME and GO HOME (D-044), the same way: GO is a HOME press.
    home_set_requested = pyqtSignal()
    home_go_requested = pyqtSignal()

    def __init__(self, arm_view_side='left', mission_store=None,
                 contract=None, scheme=None, arm_body=None, parent=None):
        super().__init__(parent)
        self.setObjectName('opsView')
        self.arm_view_side = arm_view_side

        # The real rviz2, adopted into the panel (D-018). It starts nothing
        # until station_app calls start() on the first ready, and under a
        # non-X11 platform - every test - it only says it needs X11.
        # Injectable so a test can hand the drawer something lighter.
        self.arm_body = arm_body if arm_body is not None else EmbeddedRvizView()
        self.arm_panel = ArmViewDrawer(self.arm_body, side=arm_view_side)
        # Shown only while a lidar cloud exists: with no lidar it would be a
        # button that does nothing, which is worse than no button.
        # TOOL: hidden until arm_power says what is fitted, or, where no
        # real arm is configured, screen_tool says what the arm on the
        # screen has (D-083). With neither there is nobody to ask.
        self._tool = None
        # Whether this machine can have the real arm (run_station.sh's
        # ARM_STATION_REAL_ARM, set by station_app): the confirmation's words.
        self.real_arm_possible = True
        # What the real arm has (D-057), when arm_power says; None until then,
        # and the dropdown follows the tool flown, as before it said.
        self._fitted = None
        self.tool_label = QLabel(TOOL_LABEL)
        self.tool_label.setObjectName('toolLabel')
        self.tool_box = ToolBox()
        self.tool_box.setObjectName('toolChoice')
        for name, tool in TOOL_CHOICES:
            self.tool_box.addItem(name, tool)
        self.tool_box.activated.connect(self._on_tool_picked)
        # SCAN OPTIONS (D-054): how it scans, three ticks of which one is on;
        # under a line, how many sweeps the cloud remembers (D-078), four
        # more; and Clear scan under another. Shown with the lidar fitted, or
        # while anything builds a cloud (a lidar run by hand); the modes only
        # with the lidar fitted, Clear scan only while there is a cloud. The
        # sweeps whenever the menu shows: they are the cloud's, and a
        # builder that starts later hears the choice.
        self._lidar_available = False
        self.lidar_button = QPushButton(f'{LIDAR_MENU_TEXT} \u25be')
        self.lidar_button.setObjectName('lidarMenu')
        self.lidar_button.setToolTip(LIDAR_MENU_TOOLTIP)
        self.lidar_menu = QMenu(self.lidar_button)
        self.lidar_menu.setToolTipsVisible(True)
        self._scan_mode_group = QActionGroup(self.lidar_menu)
        self._scan_mode_group.setExclusive(True)
        self.scan_mode_actions = {}
        for name, mode, tip in SCAN_MODE_CHOICES:
            action = self.lidar_menu.addAction(name)
            action.setCheckable(True)
            action.setToolTip(tip)
            action.setActionGroup(self._scan_mode_group)
            action.triggered.connect(
                lambda _=False, m=mode: self._on_scan_mode_picked(m))
            self.scan_mode_actions[mode] = action
        self.scan_mode_actions[lidar_mode.DEFAULT_SCAN_MODE].setChecked(True)
        self.lidar_menu.addSeparator()
        self._keep_sweeps_group = QActionGroup(self.lidar_menu)
        self._keep_sweeps_group.setExclusive(True)
        self.keep_sweeps_actions = {}
        for sweeps in lidar_mode.KEEP_SWEEPS:
            every = sweeps == lidar_mode.KEEP_EVERY_SWEEP
            action = self.lidar_menu.addAction(
                KEEP_EVERY_TEXT if every else KEEP_LAST_TEXT.format(n=sweeps))
            action.setCheckable(True)
            action.setToolTip(
                KEEP_EVERY_TOOLTIP if every else KEEP_LAST_TOOLTIP.format(n=sweeps))
            action.setActionGroup(self._keep_sweeps_group)
            action.triggered.connect(
                lambda _=False, n=sweeps: self.keep_sweeps_changed.emit(n))
            self.keep_sweeps_actions[sweeps] = action
        self.keep_sweeps_actions[lidar_mode.DEFAULT_KEEP_SWEEPS].setChecked(True)
        self.lidar_menu.addSeparator()
        self.lidar_clear_action = self.lidar_menu.addAction(LIDAR_CLEAR_TEXT)
        self.lidar_clear_action.setToolTip(LIDAR_CLEAR_TOOLTIP)
        self.lidar_clear_action.triggered.connect(self.lidar_clear_requested)
        self.lidar_button.setMenu(self.lidar_menu)
        # SCAN THE ROOM in Automatic, STOP SCAN n% while one runs: the one
        # lidar control on the row itself, since it is the one pressed often.
        self.scan_room_button = QPushButton(SCAN_ROOM_TEXT)
        self.scan_room_button.setObjectName('lidarScanRoom')
        self.scan_room_button.setToolTip(SCAN_ROOM_TOOLTIP)
        self.scan_room_button.clicked.connect(self.scan_room_requested)
        self._scanning = False
        for widget in (self.tool_label, self.tool_box, self.lidar_button,
                       self.scan_room_button):
            widget.setVisible(False)
            self.arm_panel.add_header_widget(widget)
        # The confirmation, a seam: tests answer it without a dialog.
        self.confirm_tool = self._confirm_tool
        # ARM POSES (D-044): home and rest (D-035). The GOs are HOME and PARK
        # on /joy, through the panel like every press, offered once the
        # controls are, which is once teleop has said its mode, on either
        # arm: the screen arm has the real arm's poses (2026-11-02). GO TO
        # REST POSE is live only once teleop has a pose to go to. The SETs
        # after a line: they are behind the PIN, and live only while the real
        # arm is connected, greyed under a line saying why otherwise. The
        # seams below let a test answer without a dialog.
        self._arm_connected = False
        self._rest_known = False
        # Which arm SWITCH offers, kept through a busy state: the one the
        # controls are not flying (set_arm_power).
        self._flying_real = False
        # The arrow says it opens; Qt's own indicator is hidden (space.qss).
        self.poses_button = QPushButton(f'{POSES_TEXT} \u25be')
        self.poses_button.setObjectName('armPoses')
        self.poses_button.setToolTip(POSES_TOOLTIP)
        self.poses_menu = QMenu(self.poses_button)
        self.poses_menu.setToolTipsVisible(True)

        def item(text, tooltip, slot):
            action = self.poses_menu.addAction(text)
            action.setToolTip(tooltip)
            action.triggered.connect(slot)
            return action
        self.home_go_action = item(HOME_GO_TEXT, HOME_GO_TOOLTIP, self.home_go_requested)
        self.rest_go_action = item(REST_GO_TEXT, REST_GO_TOOLTIP, self.rest_go_requested)
        self.poses_separator = self.poses_menu.addSeparator()
        # Not an item to press: why the SETs below it are greyed.
        self.poses_note = self.poses_menu.addAction(POSES_REAL_ONLY_TEXT)
        self.poses_note.setEnabled(False)
        self.home_set_action = item(HOME_SET_TEXT, HOME_SET_TOOLTIP, self._on_home_set)
        self.rest_set_action = item(REST_SET_TEXT, REST_SET_TOOLTIP, self._on_rest_set)
        self.poses_button.setMenu(self.poses_menu)
        self.poses_button.setVisible(False)
        self.arm_panel.add_header_widget(self.poses_button)
        self.confirm_rest = self._confirm_rest
        self.confirm_home = self._confirm_home
        self.tell = self._tell
        # SWITCH TO SIMULATION / SWITCH TO REAL ARM (D-028): shown once
        # arm_power has said anything, pressable while the real arm is on and
        # nothing is under way, greyed with the reason under the title row
        # otherwise. The confirmation is a seam, as the rest pose's is.
        self.screen_button = QPushButton(SCREEN_TO_TEXT)
        self.screen_button.setObjectName('armPowerButton')
        self.screen_button.setToolTip(SCREEN_TO_TOOLTIP)
        self.screen_button.clicked.connect(self.request_screen)
        self.screen_button.setVisible(False)
        self.arm_panel.add_header_widget(self.screen_button)
        self.confirm_screen = self._confirm_screen
        # P2. Takes the store rather than opening one itself, so a test can
        # hand it a tmp_path and station_app can decide what happens when the
        # real data directory is unusable.
        self.mission_panel = MissionPanel(mission_store)
        # SHUT DOWN (D-025): the window's top-right corner, which is the
        # mission pane's while the arm view is on the left.
        self.shutdown_button = ShutdownButton()
        self.mission_panel.set_corner(self.shutdown_button)
        # P3. Added as its own row rather than taking the ARM VIEW slot,
        # which is where the RViz embed lives (D-018).
        self.control_panel = ControlPanel(contract, scheme)
        self.control_panel.mode_shown.connect(lambda mode: self._draw_poses())
        self._draw_poses()
        self.log_panel = LogStrip()
        # Where a mission is, in the log, so the history reads as a story:
        # which mission, which step, and when it was finished.
        self.mission_panel.mission_started.connect(
            lambda mission: self.log_panel.note(
                codes.SUBSYSTEM_MISSION, codes.MISSION_STARTED,
                mission=short_name(mission.name)))
        self.mission_panel.step_changed.connect(self._log_step)
        self.mission_panel.mission_completed.connect(
            lambda _mission: self.log_panel.note(
                codes.SUBSYSTEM_MISSION, codes.MISSION_COMPLETE))

        self.split = QSplitter(Qt.Horizontal)
        if arm_view_side == 'left':
            self.split.addWidget(self.arm_panel)
            self.split.addWidget(self.mission_panel)
        else:
            self.split.addWidget(self.mission_panel)
            self.split.addWidget(self.arm_panel)
        self.split.setSizes([500, 500])
        # A retracted drawer must not be dragged back open by the splitter,
        # and must not be stretched when the window grows.
        self.split.setCollapsible(0, False)
        self.split.setCollapsible(1, False)
        self.arm_panel.retracted_changed.connect(self._on_arm_view_retracted)

        # A splitter rather than fixed heights so an operator can decide how
        # much of the screen the controls get. The views are the same widgets
        # in either window layout, so this cannot be a window-level choice.
        self.rows = QSplitter(Qt.Vertical)
        self.rows.addWidget(self.split)
        self.rows.addWidget(self.control_panel)
        self.rows.setSizes([330, 350])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        layout.addWidget(self.rows, 1)
        layout.addWidget(self.log_panel)

        # The station opens on the welcome page with only the mission pane
        # out (the operator's choice, 2026-10-15): the arm view tucked to its
        # tab, the controls folded to their title row - which keeps TURN ARM
        # ON / OFF - and the log at its one-line strip, as it always starts.
        # CHOOSE A MISSION brings the arm view out. The controls stay folded
        # until someone opens them, or a game controller picks a mode.
        self.arm_panel.set_retracted(True)
        self.control_panel.set_collapsed(True)
        self.mission_panel.welcome_page.choose_requested.connect(
            lambda: self.arm_panel.set_retracted(False))

    def set_tool(self, tool) -> None:
        """arm_power reported the tool the station flies with now: the scan
        controls follow it, and the dropdown too until a fitted tool is heard."""
        if self.tool_box.findData(tool) < 0:
            return
        self._tool = tool
        self._show_tool()
        self._show_scan_controls()

    def set_fitted_tool(self, tool) -> None:
        """arm_power reported the tool on the real arm: the dropdown's (D-057)."""
        if self.tool_box.findData(tool) < 0:
            return
        self._fitted = tool
        self._show_tool()

    def _fitted_tool(self):
        return self._fitted if self._fitted is not None else self._tool

    def _show_tool(self) -> None:
        fitted = self._fitted_tool()
        self.tool_box.setCurrentIndex(self.tool_box.findData(fitted))
        self.tool_label.setVisible(True)
        self.tool_box.setVisible(True)
        names = dict((t, n) for n, t in TOOL_CHOICES)
        self.tool_box.setToolTip(
            TOOL_SCREEN_TOOLTIP.format(fitted=names.get(fitted, fitted).lower(),
                                       flown=names.get(self._tool, self._tool).lower())
            if self._tool is not None and self._tool != fitted else '')

    def scan_mode(self) -> str:
        """Return the scanning mode picked (lidar_mode.SCAN_MODES)."""
        for mode, action in self.scan_mode_actions.items():
            if action.isChecked():
                return mode
        return lidar_mode.DEFAULT_SCAN_MODE

    def step_active(self) -> bool:
        """Return True when held motion should go out in steps: Semi-auto."""
        return (self._tool == 'lidar'
                and self.scan_mode() == lidar_mode.SCAN_SEMI)

    def _show_scan_controls(self) -> None:
        lidar = self._tool == 'lidar'
        self.lidar_button.setVisible(lidar or self._lidar_available)
        for action in self.scan_mode_actions.values():
            action.setEnabled(lidar)
        self.lidar_clear_action.setEnabled(self._lidar_available)
        # A scan already running stays stoppable whatever mode is picked.
        self.scan_room_button.setVisible(
            lidar and (self.scan_mode() == lidar_mode.SCAN_AUTO or self._scanning))

    def keep_sweeps(self) -> int:
        """Return how many sweeps the cloud is to remember, 0 for all (D-078)."""
        for sweeps, action in self.keep_sweeps_actions.items():
            if action.isChecked():
                return sweeps
        return lidar_mode.DEFAULT_KEEP_SWEEPS

    def set_keep_sweeps(self, sweeps: int) -> None:
        """Show the saved count, without announcing it as a change."""
        action = self.keep_sweeps_actions.get(sweeps)
        if action is not None:
            action.setChecked(True)          # setChecked does not trigger

    def _on_scan_mode_picked(self, mode: str) -> None:
        self._show_scan_controls()
        self.scan_mode_changed.emit(mode)

    def set_scanning(self, scanning: bool, progress: float = 0.0) -> None:
        """Teleop's SCAN runs or not: the button stops it, and says how far."""
        self._scanning = bool(scanning)
        self.scan_room_button.setText(
            SCAN_STOP_TEXT.format(percent=int(round(100 * max(0.0, min(1.0, progress)))))
            if self._scanning else SCAN_ROOM_TEXT)
        self._show_scan_controls()

    def set_tool_busy(self, busy: bool) -> None:
        """No picking while arm_power is changing something already."""
        self.tool_box.setEnabled(not busy)

    def set_scan_mode(self, mode: str) -> None:
        """Show the saved choice, without announcing it as a change."""
        action = self.scan_mode_actions.get(mode)
        if action is None:
            return
        action.setChecked(True)          # setChecked does not trigger
        self._show_scan_controls()

    def _on_tool_picked(self, index: int) -> None:
        tool = self.tool_box.itemData(index)
        # Back to what is fitted: it moves when arm_power says so, not when
        # the operator picks, as the mode dropdown does.
        current = self.tool_box.findData(self._fitted_tool())
        if current >= 0:
            self.tool_box.setCurrentIndex(current)
        if tool is None or tool == self._fitted_tool():
            return
        if not pin_dialog.require(self, 'change the tool on the arm'):
            return
        if self.confirm_tool(tool):
            self.tool_requested.emit(tool)

    def _confirm_tool(self, tool) -> bool:
        name = dict((t, n) for n, t in TOOL_CHOICES).get(tool, tool)
        text = TOOL_CONFIRM if self.real_arm_possible else TOOL_CONFIRM_SCREEN
        answer = QMessageBox.question(
            self, 'Change the tool', text.format(name=name),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return answer == QMessageBox.Yes

    # --- ARM POSES: home (D-044) and rest (D-035) ---------------------------

    def set_arm_connected(self, connected: bool) -> None:
        """arm_power says the real arm is (or is not) connected."""
        self._arm_connected = bool(connected)
        self._draw_poses()

    def set_rest_pose_known(self, known: bool) -> None:
        """Teleop has (or has not) a park pose for what is fitted."""
        self._rest_known = bool(known)
        self._draw_poses()

    def _draw_poses(self) -> None:
        """The GOs are offered while the controls are: a panel that can send,
        and an arm that has said its mode, on either arm. The SETs whenever
        the menu is, live only while the real arm is connected, and greyed
        under a line saying why otherwise. The button while either has
        anything."""
        panel = self.control_panel
        can_go_home = panel.ready and panel.mode is not None
        for action in (self.home_go_action, self.rest_go_action,
                       self.poses_separator):
            action.setVisible(can_go_home)
        self.rest_go_action.setEnabled(self._rest_known)
        for action in (self.home_set_action, self.rest_set_action):
            action.setEnabled(self._arm_connected)
        self.poses_note.setText(self._real_only_text())
        self.poses_note.setVisible(not self._arm_connected)
        self.poses_button.setVisible(can_go_home or self._arm_connected)

    def _real_only_text(self) -> str:
        """Why the SETs cannot be pressed, from arm_power's last report."""
        state = self.control_panel.arm_power
        if state in POSES_REAL_ONLY:
            return POSES_REAL_ONLY[state]
        if state == arm_sequence.UNKNOWN or state in arm_sequence.BUSY:
            return POSES_REAL_ONLY_WAIT
        return POSES_REAL_ONLY_TEXT

    def _tool_name(self) -> str:
        return REST_TOOL_WORDS.get(self._tool, self._tool or 'no tool')

    def _on_rest_set(self) -> None:
        # A greyed item still fires on trigger() (Qt 5.15).
        if not self._arm_connected:
            return
        if not pin_dialog.require(self, 'set the arm\'s rest pose'):
            return
        if self.confirm_rest(self._tool_name()):
            self.rest_set_requested.emit()

    def _confirm_rest(self, name) -> bool:
        answer = QMessageBox.question(
            self, REST_TITLE, REST_CONFIRM.format(name=name),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return answer == QMessageBox.Yes

    def show_rest_result(self, code) -> None:
        """What teleop said to SET REST POSE, in words, to whoever pressed it."""
        words = REST_RESULTS.get(code, f'The arm said: {code}.')
        self.tell(REST_TITLE, words.format(name=self._tool_name()))

    def _on_home_set(self) -> None:
        if not self._arm_connected:
            return
        if not pin_dialog.require(self, 'set the arm\'s home'):
            return
        if self.confirm_home(self._tool_name()):
            self.home_set_requested.emit()

    def _confirm_home(self, name) -> bool:
        answer = QMessageBox.question(
            self, HOME_TITLE, HOME_CONFIRM.format(name=name),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return answer == QMessageBox.Yes

    def show_home_result(self, code) -> None:
        """What teleop said to SET HOME, in words, to whoever pressed it."""
        words = HOME_RESULTS.get(code, f'The arm said: {code}.')
        self.tell(HOME_TITLE, words.format(name=self._tool_name()))

    def _tell(self, title, text) -> None:
        QMessageBox.information(self, title, text)

    # --- which arm the controls fly (D-028) ---------------------------------

    def set_arm_power(self, state) -> None:
        """arm_power reported: to the controls' TURN ARM ON / OFF, SWITCH,
        and why ARM POSES' SETs are greyed.

        SWITCH is drawn from this alone, offering whichever arm the controls
        are not flying - the one they flew last while something is under
        way. It can be pressed while the real arm is on, and is greyed
        otherwise, with the reason under the ARM VIEW's title row. It asks
        through the control panel, which keeps the report, because the
        panel has to know the request was this button's: coming back from
        the screen, nobody asked the arm to go home.
        """
        self.control_panel.set_arm_power(state)
        if state in arm_sequence.CONNECTED or state == arm_sequence.FAILED_SCREEN:
            self._flying_real = True
        elif state not in arm_sequence.BUSY:
            self._flying_real = False
        usable = state in arm_sequence.POWERED
        why = ('' if usable or state is None
               else SCREEN_WAIT.get(state, ARM_POWER_STATUS.get(state, '')))
        self.screen_button.setVisible(state is not None)
        self.screen_button.setEnabled(usable)
        self.screen_button.setText(
            SCREEN_TO_TEXT if self._flying_real else SCREEN_BACK_TEXT)
        self.screen_button.setToolTip(why or (
            SCREEN_TO_TOOLTIP if self._flying_real else SCREEN_BACK_TOOLTIP))
        self.arm_panel.set_notice(why)
        self._draw_poses()

    def request_screen(self) -> bool:
        """Ask, after a confirmation, for whatever SWITCH offers.

        To the screen asks for the PIN first (D-045); back to the real arm
        does not.
        """
        state = self.control_panel.arm_power
        if state not in arm_sequence.POWERED:
            return False
        to_screen = state != arm_sequence.ON_SCREEN
        if to_screen and not pin_dialog.require(self, 'switch to the simulation'):
            return False
        if not self.confirm_screen(to_screen):
            return False
        self.control_panel.switch_screen(to_screen)
        return True

    def confirm_arm_switch(self, want_real) -> bool:
        """The screen's switch 5, on CONTROLS' Startup switches (D-072): the
        questions the buttons it stands for ask, for what it will do now.

        TURN ARM ON's question, SWITCH TO REAL ARM's, or SWITCH TO
        SIMULATION's PIN and warning (D-045). True with nothing to ask: the
        arm is already the one wanted, or this machine has no arm_power.
        The panel's own switch asks nothing: the switch is a person asking.
        """
        state = self.control_panel.arm_power
        action = startup.arm_action(want_real, state) if startup.settled(state) else None
        if action == startup.TURN_ON:
            return self.control_panel._confirm_arm_power(True)
        if action == startup.TO_REAL:
            return self.confirm_screen(False)
        if action == startup.TO_SCREEN:
            return (pin_dialog.require(self, 'switch to the simulation')
                    and self.confirm_screen(True))
        return True

    def _confirm_screen(self, to_screen) -> bool:
        # To the screen is a warning box, as TURN ARM OFF's is (D-045).
        ask = QMessageBox.warning if to_screen else QMessageBox.question
        answer = ask(
            self, SCREEN_TO_TITLE if to_screen else SCREEN_BACK_TITLE,
            SCREEN_TO_CONFIRM if to_screen else SCREEN_BACK_CONFIRM,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return answer == QMessageBox.Yes

    def set_lidar_available(self, available: bool) -> None:
        """Offer Clear scan while something publishes the lidar's cloud."""
        self._lidar_available = bool(available)
        self._show_scan_controls()

    def _on_arm_view_retracted(self, retracted: bool) -> None:
        """Give the freed width to the mission panel, and take it back.

        A splitter keeps its old sizes when a child shrinks, which would
        leave a blank column where the arm view used to be. Restoring puts
        the panels back at even width rather than at whatever the operator
        last dragged them to - remembering that is a preference, and
        preferences live in config.py, not here.
        """
        arm_at = 0 if self.arm_view_side == 'left' else 1
        total = sum(self.split.sizes()) or 1000
        if retracted:
            sizes = [0, 0]
            sizes[arm_at] = self.arm_panel.width()
            sizes[1 - arm_at] = max(total - self.arm_panel.width(), 1)
        else:
            sizes = [total // 2, total // 2]
        self.split.setSizes(sizes)

    def _log_step(self, index: int) -> None:
        mission = self.mission_panel.mission
        if mission is None:
            return
        self.log_panel.note(codes.SUBSYSTEM_MISSION, codes.MISSION_STEP,
                            step=index + 1, steps=len(mission.steps))

    def apply_findings(self, findings) -> None:
        self.log_panel.apply_findings(findings)
