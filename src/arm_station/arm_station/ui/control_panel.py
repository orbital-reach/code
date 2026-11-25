"""The CONTROLS panel: the on-screen surface that drives the arm.

It builds its widgets from a scheme (`control/scheme.py`), turns what they
report into a `/joy` payload (`control/contract.py`), and relayouts itself when
the arm changes mode. It knows no axis or button indices of its own - those
come from `arm_teleop/config/joy_contract.yaml`, which that package's tests
hold against its constants.

**Mode comes from the arm, not from the dropdown.** Picking a mode publishes
`/arm_teleop/set_mode` and then *waits*: the panel relayouts when
`/arm_teleop/mode` comes back saying the arm agrees. Contracts section 4 is
explicit that the latched state topics are the confirmation channel and the
GUI never assumes a set took effect. A panel that relayouted on the click
would show HEAD controls over an arm still flying CARTESIAN - every stick
doing something other than its label - which is worse than a dropdown that
takes a moment to move.

**Picking another mode asks for the station's PIN first** (D-032, the
user, 2026-11-24): the arm's own mode, Startup switches and the way back
from it do not. A refused PIN puts the list back and asks the arm nothing.
Only the list asks: the gamepad's, the physical panel's and block code's
mode presses, and PATH's own, come in through `request_mode` as before.

**Everything centres when it is not being touched.** Relayouting, losing the
window, or switching mode all release every stick. A child's hand leaves the
screen and the arm stops; anything else is the worst failure this panel has.

**Collapsing releases the sticks too**, and that is not a nicety. A panel that
folded away with an axis still held would leave the arm moving with the
controls off the screen and nothing to let go of. `set_collapsed` goes through
`release_all` for exactly that reason, and `test_collapsing_releases_the_sticks`
pins it.

**The gripper's control is two buttons, OPEN and CLOSE** (D-059), each
holding the gripper axis while pressed, so a release, a fold or a relayout
lets it go as it does a stick. They sit where its slider was, one above the
other in a box of their own: in the button column they pushed it 11-24 px
past the panel's 299 px, measured offscreen at the station's 1260 x 350
(2026-11-05), and a scroll bar came on. Their words follow the tool on the arm
(`set_tool`, from /station/arm/tool): Open and Close for the gripper,
Magnet off and Magnet on, Pause scan and Record scan; and CLOSE is lit from
the state its tool names (`set_state`: magnet_on, lidar_recording). With a
gripper fitted, OPEN or CLOSE is lit while gripper_teleop moves the jaws
that way, whatever moved them: these buttons, a gamepad, the physical
panel, assisted mode or PARK (`set_gripper`, from /arm_teleop/gripper_state;
the user, 2026-11-21, for jaws already round something, where closing more
shows little or nothing).

**Laid out like a game controller** (2026-10-20, the operator found the old
one "like all the buttons were just dumped in the panel"). The sticks and
sliders sit on the left, in groups - a stick and the slider straight after
it in the scheme are one group, as Move and Forward and back are. The
buttons are a column on the right, at most two to a row, with the always-on
ones (STOP first) at its top: STOP is in the same place on every screen,
whatever the mode puts under it. When the window is too narrow for both
side by side, the column goes under the sticks.

**Startup switches is in the mode list and is not a mode** (D-072, the
user's ask of 2026-11-18). Under a line at the list's end, it puts the
control panel's startup switches and lights (`ui/startup_page.py`) where
the controls were, and asks the arm nothing. Picking a mode brings the
controls back. Meanwhile the sticks are let go, as a fold lets them go,
and a gamepad or the panel goes on driving them unseen.
"""

from PyQt5.QtCore import QEvent, Qt, pyqtSignal
from PyQt5.QtWidgets import (QBoxLayout, QComboBox, QFrame, QGridLayout,
                             QHBoxLayout, QLabel, QMessageBox, QPushButton,
                             QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from arm_station.control import scheme as sch
from arm_station.power import arm_sequence as arm_power
from arm_station.control.contract import JoyFrame
from arm_station.ui import controls as ctl
from arm_station.ui.flashlight import FlashlightControl
from arm_station.ui import startup_page
from arm_station.ui.startup_page import StartupPage
from arm_station.ui.volume import VolumeControl
from arm_station.ui import pin_dialog
from arm_station.ui.expandable import UNLIMITED_HEIGHT

PANEL_TITLE = 'CONTROLS'

COLLAPSE_GLYPH = '\u25bc'      # down triangle: "fold this away"
EXPAND_GLYPH = '\u25b2'
COLLAPSED_HEIGHT = 44
NO_SCHEME_TEXT = 'The control panel could not be set up.'
# The mode list's last item, which is not a mode (D-072): its data.
STARTUP_PAGE = 'STARTUP_SWITCHES'
WAITING_TEXT = 'Waiting for the arm...'

# Child-facing names for the arm's modes. The arm's own words are shouted
# constants; these go under a seven-year-old's finger. Manual mode, Assisted
# mode and Single joint mode since 2026-11-11 (the operator); they were Point
# the head, Follow a path and One joint, the names most comments and docs
# from before then use.
MODE_LABELS = {
    'CARTESIAN': 'Fly the hand',
    'HEAD': 'Manual mode',
    'JOINT_EDIT': 'Single joint mode',
    'HOME': 'Going home',
    'PARK': 'Parking',
    'ASSIST': 'Assisted mode',
    'SCAN': 'Scanning the room',
}

# The real arm's power, as arm_power reports it (D-024). Like the camera
# button, this one only ASKS: what it says and whether it can be pressed
# follow the node's report, never the click. With no report at all there is
# no arm_power on this machine - a station without the real arm - and the
# button is not shown.
ARM_ON_TEXT = 'TURN ARM ON'
ARM_OFF_TEXT = 'TURN ARM OFF'
ARM_WAIT_TEXT = 'PLEASE WAIT...'
ARM_ON_CONFIRM = ('Turn the real arm on?\n\n'
                  'It takes about two minutes. Then the arm moves to its home '
                  'position by itself. Keep hands clear of it.')
# Off does not park the arm (D-043): it goes limp where it stands. So the
# confirmation is a warning, and says how to rest it first: GO TO REST POSE
# in the ARM VIEW's ARM POSES (D-044) rests the arm the controls fly, so
# from the screen arm, where it rests the arm on the screen, SWITCH TO REAL
# ARM comes first.
ARM_OFF_CONFIRM = ('Turn the real arm off?\n\n'
                   'It switches off where it is. It does NOT move to its '
                   'resting position first. With its power off it goes limp, '
                   'so if it is not resting it may fall and damage itself. '
                   'Keep hands clear of it.')
ARM_OFF_REST_FIRST = ('To rest it first, press No, then GO TO REST POSE '
                      'in ARM POSES.')
ARM_OFF_REST_FIRST_SCREEN = ('To rest it first, press No, then SWITCH TO REAL '
                             'ARM and GO TO REST POSE in ARM POSES.')
# The arm the icon switched on (D-026) comes up in its resting position and
# stays there: nobody asked for it to move. Said until the arm reports a HOME
# move, whichever input asked for it.
ARM_AT_REST_TEXT = ('The arm is on, in its resting position. Press GO HOME '
                    'in ARM POSES when you are ready to start.')
# Said beside STOP for as long as the arm moves by itself: going home,
# or to its rest pose, which goes home first (the user, 2026-11-21: warn
# students "when they are homing to be careful ... make sure it is not gonna
# hit something as it automatically moves", and GO TO REST POSE the same,
# with no PIN). Drawn from the mode the arm reports, not from a press: the
# physical panel's Go home and the gamepad's Back reach teleop on /joy and
# the station never sees them, and TURN ARM ON and block code send it home
# too. On either arm. STOP does stop both moves: teleop's tick returns while
# halted, before HOME's and PARK's. SCAN also moves by itself, and was not
# asked for.
AUTO_MOVE_MODES = ('HOME', 'PARK')
AUTO_MOVE_WARNING = ('Careful! The arm is moving by itself.\n'
                     'Watch it, and make sure it will not hit anything. '
                     'If it might, press STOP.')
ARM_POWER_STATUS = {
    # As the station opens, reading the arm's plug: 47 s on 2026-11-02
    # (arm_power's log, UNKNOWN to "plug reads ON"). Said nothing until then.
    arm_power.UNKNOWN: 'Checking whether the real arm is on...',
    arm_power.ON: '',
    arm_power.ON_PARKED: 'The arm is on. It is moving to its home position.',
    arm_power.OFF: ('The real arm is off. You are controlling the arm on the '
                    'screen.'),
    # Left where it was, not parked (D-045): it may be standing up.
    arm_power.ON_SCREEN: ('The real arm is on, left where it was. You are '
                          'controlling the arm on the screen.'),
    arm_power.TO_SCREEN: 'Switching to the arm on the screen...',
    arm_power.CHECKING: 'Getting ready...',
    # Whether the servos hold between the halt and the cut is not measured
    # (mycobot-hardware.md s13), so not "when its power goes".
    arm_power.STOPPING: ('The arm is switching off. Keep hands clear: it may go '
                         'limp as it does.'),
    arm_power.STARTING: 'The arm is switching on. This takes about two minutes.',
    arm_power.CONNECTING: 'Connecting to the arm...',
    arm_power.FAILED_NO_PLUG: "Could not switch the arm: its power switch is not answering.",
    arm_power.FAILED_SILENT: ('Could not switch the arm off: its computer is not '
                              'answering. It may still be starting. Ask a grown-up.'),
    arm_power.FAILED_SHUTDOWN: ('Could not switch the arm off: its computer would '
                                'not shut down. Ask a grown-up.'),
    arm_power.FAILED_BOOT: 'The arm did not start up. Ask a grown-up.',
    arm_power.FAILED_CONNECT: ('The arm is on, but the station could not connect '
                               'to it. Ask a grown-up.'),
    arm_power.FAILED_SCREEN: ('Could not switch to the arm on the screen. You are '
                              'still controlling the real arm.'),
    arm_power.CHANGING_TOOL: 'Changing what is on the arm...',
    arm_power.FAILED_TOOL: ('Could not start the arm with that tool. '
                            'Ask a grown-up.'),
}

# The arm's heading lock, as /arm_teleop/heading_lock reports it, against the
# choice-row button that should be lit for it. The keys are cartesian_teleop's
# HEADING_LOCK_* words and the values are joy_contract semantics;
# test_control_panel.py holds both sides against their sources.
HEADING_LOCK_SEMANTICS = {
    'none': 'heading_lock_free',
    'ground-parallel': 'heading_lock_horizontal',
    'ground-facing': 'heading_lock_down',
}

# The arm's speed, as /arm_teleop/speed reports it, against the button of the
# speed row to light. Keys are cartesian_teleop's SPEED_* words; the same
# test holds both sides.
SPEED_SEMANTICS = {
    'slow': 'speed_slow',
    'normal': 'speed_normal',
    'fast': 'speed_fast',
    'fastest': 'speed_fastest',
}

# What gripper_teleop says it is doing (/arm_teleop/gripper_state), against
# the state each word lights: OPEN's and CLOSE's while a gripper is fitted
# (default.yaml's tool_lit_by). Keys are gripper_teleop's GRIPPER_* words;
# test_control_panel.py holds them against it.
GRIPPER_LIT = {
    'OPENING': 'gripper_opening',
    'CLOSING': 'gripper_closing',
}

# Every family of choice buttons the arm reports on. Each choice row is lit
# from its own family, so the arm reporting its speed cannot unlight the
# heading lock, or the other way round.
CHOICE_FAMILIES = (frozenset(HEADING_LOCK_SEMANTICS.values()),
                   frozenset(SPEED_SEMANTICS.values()))

# How many buttons sit side by side in the button column before wrapping.
BUTTON_COLUMNS = 2
# The button column's width, the same in every mode so that STOP is the same
# size in the same place on every screen. Narrower and three choices do not
# fit their words; wider and Point the head's sticks no longer fit beside it
# in the station's default window.
BUTTONS_WIDTH = 350
# The gripper's OPEN and CLOSE (D-059): wide enough for their longest words,
# "Record scan", lit and so bold, which measured 118 px offscreen in the
# station's theme (2026-11-05). test_control_panel.py checks every one.
HOLD_WIDTH = 124
UNLIMITED_WIDTH = 16777215     # QWIDGETSIZE_MAX
ZONE_SPACING = 12
# The least space between two groups of sticks; more is shared out evenly.
GROUP_GAP = 10
# Wide enough for six joints' buttons to be finger-sized.
JOINT_PICKER_WIDTH = 360
CONTROL_SLOT = max(ctl.JOYSTICK_SIZE, ctl.SLIDER_LENGTH)


def _cell(widget, label=None) -> QWidget:
    """One control in its group, centred, with its words under it.

    Sticks and sliders are drawn shapes with no text of their own, and an
    unlabelled one is a guess. Every control sits in a slot as tall as the
    tallest kind, with its caption straight under the slot, so a group's
    captions sit on one line whatever the shapes above them. A joint picker
    brings its own caption, so it has none here.
    """
    slot = QWidget()
    slot.setObjectName('controlCell')
    slot.setFixedHeight(CONTROL_SLOT)
    slot_layout = QVBoxLayout(slot)
    slot_layout.setContentsMargins(0, 0, 0, 0)
    slot_layout.addWidget(widget, 0, Qt.AlignCenter)

    holder = QWidget()
    holder.setObjectName('controlCell')
    layout = QVBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    layout.addStretch(1)
    layout.addWidget(slot)
    if label is not None:
        caption = QLabel(label)
        caption.setObjectName('controlCaption')
        caption.setAlignment(Qt.AlignHCenter)
        layout.addWidget(caption)
    layout.addStretch(1)
    return holder


def _groups(widgets) -> list:
    """The sticks and sliders, grouped: a slider straight after a stick is
    that stick's, and hold buttons next to each other are one group (D-059).
    Anything else is a group of its own."""
    groups = []
    for widget in widgets:
        kind = widget.control.kind
        if (kind == sch.KIND_SLIDER and groups and len(groups[-1]) == 1
                and groups[-1][0].control.kind == sch.KIND_JOYSTICK):
            groups[-1].append(widget)
        elif (kind == sch.KIND_HOLD and groups
                and groups[-1][-1].control.kind == sch.KIND_HOLD):
            groups[-1].append(widget)
        else:
            groups.append([widget])
    return groups


def _hold_column(widgets) -> QWidget:
    """Hold buttons one above the other, as wide as their longest words."""
    column = QWidget()
    column.setObjectName('controlCell')
    layout = QVBoxLayout(column)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)
    for widget in widgets:
        layout.addWidget(widget)
    column.setFixedWidth(HOLD_WIDTH)
    return column


def _button_rows(widgets) -> list:
    """The buttons, BUTTON_COLUMNS to a row, in scheme order.

    A choice row and a danger switch (STOP) take a whole row each, and a
    button left over before one of them, or at the end, takes the whole of
    its row rather than leaving half of it empty.
    """
    rows, pair = [], []
    for widget in widgets:
        if widget.control.kind == sch.KIND_CHOICE or widget.control.danger:
            if pair:
                rows.append(pair)
                pair = []
            rows.append([widget])
            continue
        pair.append(widget)
        if len(pair) == BUTTON_COLUMNS:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    return rows


class ControlPanel(QFrame):
    """Virtual controls, laid out from a scheme, per mode."""

    # One assembled /joy payload is ready to send.
    joy_ready = pyqtSignal(list, list)
    # The operator asked for a mode. The panel does NOT change until the arm
    # confirms on /arm_teleop/mode.
    mode_requested = pyqtSignal(str)
    # The operator picked a joint. Like a mode, the panel does not light it
    # until the arm confirms on /arm_teleop/selected_joint.
    joint_requested = pyqtSignal(str)
    collapsed_changed = pyqtSignal(bool)
    # The operator asked for the real arm on (True) or off (False), and said
    # yes to the confirmation. The button changes only on arm_power's report.
    arm_power_requested = pyqtSignal(bool)
    # The operator asked to fly the arm on the screen (True) or the real arm
    # again (False), with the ARM VIEW's SWITCH button, and said yes. It
    # asks through switch_screen, below.
    screen_requested = pyqtSignal(bool)
    # The arm reported a new mode, and its controls are drawn. GO HOME in the
    # ARM VIEW's ARM POSES is offered from the first one, as the Go home
    # button here was until 2026-10-22.
    mode_shown = pyqtSignal(str)

    def __init__(self, contract=None, scheme=None, parent=None):
        super().__init__(parent)
        self.setObjectName('panel')

        self._contract = contract
        self._scheme = scheme
        self._frame = JoyFrame(contract) if contract is not None else None
        self._mode = None
        self._widgets = []
        # semantic -> the widgets lit from a latched state topic.
        self._switches = {}
        # The latest of every latched state, for a widget drawn after it came:
        # the hold buttons, whose state changes with the tool (D-059).
        self._lit_states = {}
        # The hold buttons drawn now, the one holding each axis, and the tool
        # on the arm, which says their words (D-059).
        self._holds = []
        self._holding = {}
        self._tool = None
        self._choices = []
        self._pickers = []
        self._readouts = {}
        # What each readout says, kept across a relayout as the choices are.
        self._readout_texts = {}
        # The lit choice per family (CHOICE_FAMILIES), kept for the same
        # reason as the joints below: a relayout rebuilds the rows, and the
        # new ones must come up lit - including a row that was not on screen
        # when the arm reported, like the heading lock outside HEAD.
        self._chosen = {}
        # What the arm last said, kept here because a relayout throws the
        # picker away and the next one has to be drawn from it at once.
        self._joints = []
        self._joint_palette = None
        self._selected_joint = None
        # arm_power's last report, and which way the operator last asked.
        self._arm_power = None
        self._arm_power_wanted = None
        # On, at rest, and not yet sent home (ARM_AT_REST_TEXT).
        self._at_rest = False
        # The last arm request was the SWITCH button's: coming back from the
        # screen ends ON_PARKED after CONNECTING, as TURN ARM ON does, but
        # nobody asked for HOME.
        self._screen_asked = False

        self.title_label = QLabel(PANEL_TITLE)
        self.title_label.setObjectName('panelTitle')

        self.mode_box = QComboBox()
        self.mode_box.setObjectName('modeBox')
        self.mode_box.activated.connect(self._on_mode_picked)

        # Same glyphs and the same meaning as the log strip's expander, so
        # the two folding things in the Ops window behave alike. This panel
        # does not inherit ExpandablePanel because that one hides a DETAIL
        # widget under a summary; here the whole body folds and there is no
        # summary to leave behind.
        self.collapse_button = QPushButton(COLLAPSE_GLYPH)
        self.collapse_button.setObjectName('panelButton')
        self.collapse_button.setFlat(True)
        self.collapse_button.setToolTip('Hide the controls')
        self.collapse_button.clicked.connect(self.toggle_collapsed)

        self.power_button = QPushButton(ARM_ON_TEXT)
        self.power_button.setObjectName('armPowerButton')
        self.power_button.clicked.connect(self.request_arm_power)
        self.power_button.setVisible(False)
        self.power_label = QLabel('')
        # The camera panel's power line wears the same.
        self.power_label.setObjectName('controlCaption')
        self.power_label.setWordWrap(True)
        self.power_label.setVisible(False)
        # AUTO_MOVE_WARNING, while the arm goes home or to rest.
        self.auto_move_label = QLabel(AUTO_MOVE_WARNING)
        self.auto_move_label.setObjectName('autoMoveWarning')
        self.auto_move_label.setWordWrap(True)
        self.auto_move_label.setVisible(False)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        header.addWidget(self.title_label)
        header.addStretch(1)
        header.addWidget(self.power_button)
        header.addWidget(self.mode_box)
        header.addWidget(self.collapse_button)

        self.status_label = QLabel(WAITING_TEXT)
        self.status_label.setObjectName('missionStatus')
        self.status_label.setAlignment(Qt.AlignCenter)
        self.status_label.setWordWrap(True)

        # Sticks and sliders have FIXED sizes; buttons stretch. Putting both
        # in one grid made the sticks collide with the full-width rows and
        # get clipped, so they are laid out separately: the axis controls
        # in one zone, the buttons in another (the module docstring).
        self.sticks_zone = QWidget()
        self.sticks_zone.setObjectName('controlZone')
        self.sticks_layout = QHBoxLayout(self.sticks_zone)
        self.sticks_layout.setContentsMargins(0, 0, 0, 0)
        self.sticks_layout.setSpacing(GROUP_GAP)

        self.buttons_zone = QWidget()
        self.buttons_zone.setObjectName('controlZone')
        self.buttons_zone.setMinimumWidth(BUTTONS_WIDTH)
        self.buttons_layout = QVBoxLayout(self.buttons_zone)
        self.buttons_layout.setContentsMargins(0, 0, 0, 0)
        self.buttons_layout.setSpacing(12)

        # The flashlight's slider (D-056), under the sticks in every mode.
        # Not from the scheme and not on /joy: it holds its level where the
        # sticks centre (ui/flashlight.py), so no relayout touches it. A
        # mode with no sticks hides the sticks zone, not this column.
        self.flashlight = FlashlightControl()
        # And the station's Volume (2026-11-11) beside it, held the same way
        # and for the same reason, sent to the sound node (ui/volume.py).
        # One row, not two: under the flashlight, the panel needed scrolling
        # at the station's 1260x350. Side by side the row needs 635 px, 775
        # with the flashlight's "on the screen only", in a left zone 876
        # wide (measured offscreen in the station's theme, 2026-11-11).
        self.volume = VolumeControl()
        self.left_zone = QWidget()
        self.left_zone.setObjectName('controlZone')
        left_layout = QVBoxLayout(self.left_zone)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(GROUP_GAP)
        # Where the sticks are, in the two modes that have none, so it sits
        # beside STOP: above the controls it pushed STOP 39 px down while
        # the arm went home (offscreen at 1260x350, 2026-11-21), and STOP
        # keeps its place in every mode (default.yaml's always).
        left_layout.addWidget(self.auto_move_label, 0)
        left_layout.addWidget(self.sticks_zone, 1)
        self.sliders_row = QHBoxLayout()
        self.sliders_row.setContentsMargins(0, 0, 0, 0)
        self.sliders_row.setSpacing(GROUP_GAP)
        self.sliders_row.addWidget(self.flashlight, 1)
        self.sliders_row.addWidget(self.volume, 1)
        left_layout.addLayout(self.sliders_row, 0)

        # Side by side, the zones are one row as tall as the taller (the
        # buttons, usually), and the stick boxes stretch to it: the panel's
        # contents end on one line instead of a ragged edge. The stretch
        # under the row keeps it from growing with the panel.
        self.zones = QBoxLayout(QBoxLayout.LeftToRight)
        self.zones.setContentsMargins(0, 0, 0, 0)
        self.zones.setSpacing(ZONE_SPACING)
        self.zones.addWidget(self.left_zone, 1)
        self.zones.addWidget(self.buttons_zone, 0)

        body = QWidget()
        body.setObjectName('controlBody')
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(2, 2, 2, 2)
        body_layout.addLayout(self.zones)
        body_layout.addStretch(1)

        # The panel shares a window with the mission and the log strip, so it
        # cannot assume it got the height it wants. Scrolling is what stops a
        # control being silently unreachable on a smaller screen.
        self.scroll = QScrollArea()
        self.scroll.setObjectName('controlScroll')
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(body)
        self.scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        # Without this the scroll area squeezes the axis row instead of
        # scrolling, and the sticks are drawn with their tops cut off - which
        # a headless test cannot see, only a screenshot can.
        self.scroll.setMinimumHeight(200)
        # Side by side or stacked is decided by the room the scroll area
        # actually shows, not by the body's own width: the body is never
        # made narrower than it asks for, so it could not tell.
        self.scroll.viewport().installEventFilter(self)

        # Startup switches (D-072), in the controls' place when picked.
        self.startup_page = StartupPage()
        self.startup_scroll = QScrollArea()
        self.startup_scroll.setObjectName('controlScroll')
        self.startup_scroll.setWidgetResizable(True)
        self.startup_scroll.setWidget(self.startup_page)
        self.startup_scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.startup_scroll.setVisible(False)
        self._on_startup = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 8)
        layout.setSpacing(6)
        layout.addLayout(header)
        layout.addWidget(self.power_label)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.startup_scroll, 1)
        layout.addWidget(self.status_label)

        self._collapsed = False
        self._fill_mode_box()
        self._render()

    # --- folding away -----------------------------------------------------

    @property
    def collapsed(self) -> bool:
        return self._collapsed

    def set_collapsed(self, collapsed: bool) -> None:
        """Fold the controls away, or bring them back.

        Releases every stick on the way down. A panel that folded with an
        axis still held would leave the arm moving with nothing on screen to
        let go of.
        """
        collapsed = bool(collapsed)
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        if collapsed:
            self.release_all()
        self.scroll.setVisible(not collapsed and not self._on_startup)
        self.startup_scroll.setVisible(not collapsed and self._on_startup)
        self.mode_box.setVisible(not collapsed)
        self.power_label.setVisible(not collapsed and bool(self.power_label.text()))
        self.status_label.setVisible(
            not collapsed and bool(self.status_label.text()) and not self.ready
            and not self._on_startup)
        self.setMaximumHeight(COLLAPSED_HEIGHT if collapsed else UNLIMITED_HEIGHT)
        self.collapse_button.setText(
            EXPAND_GLYPH if collapsed else COLLAPSE_GLYPH)
        self.collapse_button.setToolTip(
            'Show the controls' if collapsed else 'Hide the controls')
        self.collapsed_changed.emit(collapsed)

    def toggle_collapsed(self) -> None:
        self.set_collapsed(not self._collapsed)

    # --- setup ------------------------------------------------------------

    def set_scheme(self, contract, scheme) -> None:
        self._contract = contract
        self._scheme = scheme
        self._frame = JoyFrame(contract)
        self._fill_mode_box()
        self._render()

    def _fill_mode_box(self) -> None:
        self.mode_box.blockSignals(True)
        self.mode_box.clear()
        # Offered, not every mode: a hidden one (Fly the hand, D-041) keeps
        # its layout but is not in the list.
        for mode in (self._scheme.offered if self._scheme else ()):
            self.mode_box.addItem(MODE_LABELS.get(mode, mode), mode)
        if self.mode_box.count():
            self.mode_box.insertSeparator(self.mode_box.count())
            self.mode_box.addItem(startup_page.PAGE_TITLE, STARTUP_PAGE)
        self.mode_box.blockSignals(False)
        self.mode_box.setEnabled(self.mode_box.count() > 0)

    @property
    def ready(self) -> bool:
        return self._scheme is not None and self._contract is not None

    @property
    def mode(self):
        """The mode the ARM says it is in, which is what is drawn."""
        return self._mode

    @property
    def widgets(self) -> list:
        return list(self._widgets)

    # --- the arm talking to us -------------------------------------------

    def set_mode(self, mode: str) -> None:
        """The arm reported its mode. This is the only thing that relayouts."""
        if mode == self._mode:
            return
        self._mode = mode
        if mode == 'HOME' and self._at_rest:
            self._at_rest = False
            self._draw_arm_power()
        self._draw_auto_move()
        self._render()
        index = self.mode_box.findData(mode)
        if index >= 0 and not self._on_startup:
            self.mode_box.blockSignals(True)
            self.mode_box.setCurrentIndex(index)
            self.mode_box.blockSignals(False)
        self.mode_shown.emit(mode)

    def set_readout(self, name: str, text: str) -> None:
        """What the readouts showing `name` say, now and when next drawn."""
        self._readout_texts[name] = text
        for widget in self._readouts.get(name, ()):
            widget.setText(text)

    def set_state(self, semantic: str, on: bool) -> None:
        """Light a switch from a latched state topic. Never from a click."""
        self._lit_states[semantic] = bool(on)
        for widget in self._switches.get(semantic, ()):
            widget.set_lit(on)
        for widget in self._holds:
            if widget.control.lit_for(self._tool) == semantic:
                widget.set_lit(on)

    @property
    def tool(self):
        return self._tool

    def set_tool(self, tool) -> None:
        """The tool on the arm (/station/arm/tool): the hold buttons' words."""
        self._tool = tool or None
        for widget in self._holds:
            self._dress_hold(widget)

    def _dress_hold(self, widget) -> None:
        widget.setText(widget.control.label_for(self._tool))
        key = widget.control.lit_for(self._tool)
        widget.set_lit(bool(key) and self._lit_states.get(key, False))

    def set_choice(self, semantic) -> None:
        """Light one button of its choice row, from the arm's reported state.

        Only the row whose family the semantic belongs to changes; None
        unlights every row.
        """
        for family in CHOICE_FAMILIES:
            if semantic is None or semantic in family:
                self._choose(family, semantic)

    def _choose(self, family, semantic) -> None:
        family = frozenset(family)
        self._chosen[family] = semantic
        for row in self._choices:
            if family & set(row.semantics):
                row.set_chosen(semantic)

    def set_heading_lock(self, lock: str) -> None:
        """The arm reported its heading lock. Unknown words light nothing."""
        self._choose(HEADING_LOCK_SEMANTICS.values(),
                     HEADING_LOCK_SEMANTICS.get(lock))

    def set_speed(self, level: str) -> None:
        """The arm reported its speed. Unknown words light nothing."""
        self._choose(SPEED_SEMANTICS.values(), SPEED_SEMANTICS.get(level))

    def set_gripper(self, state) -> None:
        """gripper_teleop said what it is doing. Unknown words light nothing."""
        for word, semantic in GRIPPER_LIT.items():
            self.set_state(semantic, state == word)

    def set_joint_palette(self, palette) -> None:
        """Colors for the joint buttons, from `joints.load_palette`."""
        self._joint_palette = list(palette) if palette else None
        for picker in self._pickers:
            picker.set_joints(self._joints, self._joint_palette)

    def set_joints(self, names) -> None:
        """The arm's joints, base first, from `/robot_description`."""
        self._joints = list(names)
        for picker in self._pickers:
            picker.set_joints(self._joints, self._joint_palette)

    def set_selected_joint(self, name: str) -> None:
        """The arm reported its selected joint. Never set from a click."""
        self._selected_joint = name
        for picker in self._pickers:
            picker.set_selected(name)

    # --- the real arm's power (D-024) ---------------------------------------

    @property
    def arm_power(self):
        """arm_power's last report, or None if it never has reported."""
        return self._arm_power

    def set_arm_power(self, state) -> None:
        """arm_power reported. The button and its line are drawn from this alone.

        One report also PRESSES something, and only when seen happen live:
        CONNECTING becoming ON_PARKED presses HOME - but only when this panel
        asked for ON, because that confirmation said the arm would move. An
        arm the icon switched on was asked by nobody, and stays at rest
        (D-026). A FIRST report is history replayed from a latched topic - a
        restarted station - and never presses anything. Until D-045
        (2026-10-22) entering PARKING pressed PARK too, for SWITCH TO
        SIMULATION; nothing parks the arm by itself now.
        """
        previous, self._arm_power = self._arm_power, state
        live = previous is not None
        if state in arm_power.BUSY:
            # Every stack swap is under a BUSY report, and stops the
            # gripper_teleop that was lighting OPEN or CLOSE wherever it was.
            # The next one says IDLE as it starts; this covers the gap.
            self.set_gripper(None)
        if state == arm_power.ON_PARKED:
            asked = (live and previous == arm_power.CONNECTING
                     and self._arm_power_wanted is True
                     and not self._screen_asked)
            if asked:
                self._on_fired('go_home')
            self._at_rest = not asked
        elif state not in arm_power.POWERED:
            self._at_rest = False
        self._draw_arm_power()

    def _draw_arm_power(self) -> None:
        state = self._arm_power
        self.power_button.setVisible(state is not None)
        busy = state in arm_power.BUSY or state in (None, arm_power.UNKNOWN)
        if busy:
            self.power_button.setText(ARM_WAIT_TEXT)
        elif state in arm_power.POWERED:
            self.power_button.setText(ARM_OFF_TEXT)
        elif state == arm_power.OFF:
            self.power_button.setText(ARM_ON_TEXT)
        else:
            # A failure: offer the same thing again.
            self.power_button.setText(
                ARM_OFF_TEXT if self._arm_power_wanted is False else ARM_ON_TEXT)
        self.power_button.setEnabled(not busy)
        text = ARM_POWER_STATUS.get(state, '') if state is not None else ''
        if self._at_rest and state in arm_power.CONNECTED:
            text = ARM_AT_REST_TEXT
        self.power_label.setText(text)
        self.power_label.setVisible(bool(text) and not self._collapsed)

    def _draw_auto_move(self) -> None:
        """AUTO_MOVE_WARNING while the arm moves by itself.

        It is in the controls' scroll area, so folded, or with the Startup
        switches in the controls' place, it is hidden with them, as STOP is.
        """
        self.auto_move_label.setVisible(self._mode in AUTO_MOVE_MODES)

    def can_switch_arm(self) -> bool:
        return (self._arm_power is not None and self._arm_power != arm_power.UNKNOWN
                and self._arm_power not in arm_power.BUSY)

    def request_arm_power(self) -> bool:
        """Ask, after a confirmation, for whatever the button offers."""
        if not self.can_switch_arm():
            return False
        on = self.power_button.text() == ARM_ON_TEXT
        # Off is a grown-up's (D-032); on is not: it only moves the arm home.
        if not on and not pin_dialog.require(self, 'turn the arm off'):
            return False
        if not self._confirm_arm_power(on):
            return False
        self.switch_arm(on)
        return True

    def switch_arm(self, on) -> None:
        """Ask for the arm on or off, with no confirmation: the caller asked.

        SHUT DOWN's way in. Kept here so that the button offers the same
        again after a failure, whichever way the request came.
        """
        self._arm_power_wanted = bool(on)
        self._screen_asked = False
        self.arm_power_requested.emit(bool(on))

    # --- the arm on the screen while the real one is on (D-028) -------------

    def switch_screen(self, to_screen) -> None:
        """Ask for the screen arm (True) or the real arm (False), no question.

        The ARM VIEW's SWITCH button asks through here, after its yes. The
        button is not in this panel, but the request has to be: it is what
        tells set_arm_power not to send the arm home when it comes back.
        """
        self._screen_asked = True
        self.screen_requested.emit(bool(to_screen))

    def arm_power_confirm_text(self, on) -> str:
        """What TURN ARM ON / TURN ARM OFF's confirmation says, now."""
        if on:
            return ARM_ON_CONFIRM
        rest_first = (ARM_OFF_REST_FIRST_SCREEN
                      if self._arm_power == arm_power.ON_SCREEN
                      else ARM_OFF_REST_FIRST)
        return f'{ARM_OFF_CONFIRM}\n\n{rest_first}'

    def _confirm_arm_power(self, on) -> bool:
        # Off is a warning box, so it does not read like on's routine question.
        ask = QMessageBox.question if on else QMessageBox.warning
        answer = ask(
            self, 'Turn the arm on' if on else 'Turn the arm off',
            self.arm_power_confirm_text(on),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return answer == QMessageBox.Yes

    # --- the operator talking to the arm ----------------------------------

    def _on_mode_picked(self, index: int) -> None:
        mode = self.mode_box.itemData(index)
        if mode is None:
            return
        if mode == STARTUP_PAGE:
            self.show_startup(True)
            return
        # Another mode is a grown-up's choice: the PIN first (D-032, the
        # user, 2026-11-24). The arm's own mode asks the arm for nothing
        # new (teleop's _set_mode returns at once), and Startup switches is
        # not a mode, so neither asks. Refused, the list goes back to what
        # it showed and nothing else changes. Only this list asks:
        # request_mode, which the gamepad, the physical panel and block code
        # call through gamepad_input, and PATH calls going into and out of
        # Assisted mode, does not.
        if mode != self._mode and not pin_dialog.require(
                self, 'switch to ' + MODE_LABELS.get(mode, mode)):
            # Blank when the arm's mode is not in the list (none reported
            # yet, or HOME, PARK, SCAN): findData(None) is the line's row.
            was = STARTUP_PAGE if self._on_startup else self._mode
            self.mode_box.blockSignals(True)
            self.mode_box.setCurrentIndex(
                -1 if was is None else self.mode_box.findData(was))
            self.mode_box.blockSignals(False)
            return
        # From Startup switches, the mode the arm is in only brings its
        # controls back: asking for it again would ask the arm for nothing.
        back_to_same = self._on_startup and mode == self._mode
        self.show_startup(False)
        # Put the dropdown back where the arm is. It moves when the arm does,
        # not when the operator picks - see this module's docstring.
        current = self.mode_box.findData(self._mode)
        if current >= 0:
            self.mode_box.blockSignals(True)
            self.mode_box.setCurrentIndex(current)
            self.mode_box.blockSignals(False)
        self.release_all()
        if not back_to_same:
            self.mode_requested.emit(mode)

    # --- Startup switches (D-072) --------------------------------------------

    @property
    def showing_startup(self) -> bool:
        return self._on_startup

    def show_startup(self, on: bool) -> None:
        """Startup switches in the controls' place, or the controls back."""
        on = bool(on)
        if on == self._on_startup:
            return
        self._on_startup = on
        if on:
            self.release_all()
        self.scroll.setVisible(not on and not self._collapsed)
        self.startup_scroll.setVisible(on and not self._collapsed)
        self.status_label.setVisible(
            not on and not self._collapsed and bool(self.status_label.text())
            and (not self.ready or self._mode is None))
        index = self.mode_box.findData(STARTUP_PAGE if on else self._mode)
        self.mode_box.blockSignals(True)
        self.mode_box.setCurrentIndex(index)
        self.mode_box.blockSignals(False)

    def _on_axis_pair(self, widget, x: float, y: float) -> None:
        """Send a stick's position on /joy, in /joy's convention.

        The widget reports in screen terms, right = +x, because that is
        what its knob is drawn from. /joy is the other way round: a gamepad
        stick pushed LEFT reads +1, and the keyboard follows suit (`a` and
        the left arrow send +1, `d` and the right arrow -1). The panel sent
        the widget's x unchanged until 2026-09-30, so every stick's left
        and right drove the arm opposite to the keyboard - reported on Move
        and Aim. Up is +1 on both, which is why only left/right was wrong.
        """
        first, second = widget.semantics
        self._frame.set_axis(first, -x, self._mode)
        self._frame.set_axis(second, y, self._mode)

    def _on_axis(self, widget, value: float) -> None:
        self._frame.set_axis(widget.semantic_name, value, self._mode)

    def _on_hold(self, widget, held: bool) -> None:
        """Hold the axis at the button's value; let go only if it still has it."""
        semantic = widget.control.semantic
        if held:
            self._holding[semantic] = widget
            self._frame.set_axis(semantic, widget.control.value, self._mode)
        elif self._holding.get(semantic) is widget:
            del self._holding[semantic]
            self._frame.set_axis(semantic, 0.0, self._mode)

    def _on_joint_picked(self, name: str) -> None:
        # Centre the sticks first: a jog held while the selection moves would
        # carry straight on into the NEW joint, which nobody asked for.
        self.release_all()
        self.joint_requested.emit(name)

    def _on_fired(self, semantic: str) -> None:
        if self._frame is not None:
            self._frame.press(semantic)

    # --- a gamepad talking to the arm, through this panel (D-027) ----------

    def drive_axes(self, values: dict) -> None:
        """Hold axis semantics at values, moving the on-screen control for each.

        In /joy's convention (left and up positive), which is what a gamepad
        reader sends. A joystick widget is moved as a whole, keeping its other
        axis where it is when only one of its two is given. A semantic no
        on-screen control carries goes straight into the frame, so a scheme
        that draws less than the gamepad drives still sends it.
        """
        if self._frame is None:
            return
        left = dict(values)
        for widget in self._widgets:
            kind = widget.control.kind
            if kind == sch.KIND_JOYSTICK:
                first, second = widget.semantics
                if first not in left and second not in left:
                    continue
                x, y = widget.value
                # The widget is in screen terms, right = +x; /joy is left = +1.
                widget.set_value(-left.pop(first, -x), left.pop(second, y))
            elif kind == sch.KIND_SLIDER and widget.control.semantic in left:
                widget.set_value(left.pop(widget.control.semantic))
            elif kind == sch.KIND_HOLD and widget.control.semantic in left:
                # Shown pressed while the gamepad holds its value (D-059);
                # the value itself goes into the frame below.
                widget.setDown(left[widget.control.semantic]
                               == widget.control.value)
        for semantic, value in left.items():
            self._frame.set_axis(semantic, value, self._mode)

    def press(self, semantic: str) -> None:
        """Press a button by its semantic, as an on-screen button would."""
        self._on_fired(semantic)

    def request_mode(self, mode: str) -> None:
        """Ask for a mode as the dropdown does, and bring the controls into view.

        The panel still relayouts only when the arm confirms the mode.
        """
        self.set_collapsed(False)
        self.release_all()
        self.mode_requested.emit(mode)

    def request_joint(self, name: str) -> None:
        """Ask for a joint as its on-screen button does."""
        self._on_joint_picked(name)

    # --- sending ----------------------------------------------------------

    def tick(self) -> None:
        """Assemble and emit one `/joy` payload. Called at the send rate.

        Emitted every tick even when nothing is held, because
        `cartesian_teleop` drops input older than its stale timeout: a panel
        that went quiet when centred would read as controls unplugged, and
        `station_supervisor` would say so in the log strip.
        """
        if self._frame is None:
            return
        self.joy_ready.emit(self._frame.axes(), self._frame.take_buttons())

    def release_all(self) -> None:
        """Centre every stick. Relayout, mode change, hide, lost focus."""
        for widget in self._widgets:
            if hasattr(widget, 'release'):
                widget.release()
        self._holding = {}
        if self._frame is not None:
            self._frame.clear_axes()

    def hideEvent(self, event):                                  # noqa: N802
        self.release_all()
        super().hideEvent(event)

    # --- drawing ----------------------------------------------------------

    @property
    def side_by_side(self) -> bool:
        """True when the buttons are beside the sticks, not under them."""
        return self.zones.direction() == QBoxLayout.LeftToRight

    def eventFilter(self, watched, event):                       # noqa: N802
        if watched is self.scroll.viewport() and event.type() == QEvent.Resize:
            self._arrange()
        return super().eventFilter(watched, event)

    def _arrange(self) -> None:
        """Buttons beside the sticks when both fit, under them when not.

        No loop: going under brings in the vertical scroll bar, which only
        narrows the room further, and going beside takes it away.
        """
        room = self.scroll.viewport().width() - 4    # the body's margins
        # The sticks, or with none in this mode the two sliders alone.
        sticks = self.left_zone.minimumSizeHint().width() + ZONE_SPACING
        beside = room - sticks >= BUTTONS_WIDTH
        self.zones.setDirection(
            QBoxLayout.LeftToRight if beside else QBoxLayout.TopToBottom)
        # Under the sticks, the column has the whole width.
        self.buttons_zone.setMaximumWidth(
            BUTTONS_WIDTH if beside else UNLIMITED_WIDTH)

    def _clear_grid(self) -> None:
        self.release_all()
        self._widgets = []
        self._switches = {}
        self._holds = []
        self._choices = []
        self._pickers = []
        self._readouts = {}
        # Each zone holds only groups and stretches; a group takes its
        # controls with it.
        for layout in (self.sticks_layout, self.buttons_layout):
            while layout.count():
                item = layout.takeAt(0)
                widget = item.widget()
                if widget is not None:
                    widget.setParent(None)
                    widget.deleteLater()

    def _build(self, controls) -> list:
        built = []
        for control in controls:
            widget = ctl.build(control, self._contract)
            if widget is None:
                continue
            self._connect(widget, control)
            self._widgets.append(widget)
            built.append(widget)
        return built

    def _render(self) -> None:
        self._clear_grid()

        if not self.ready:
            self.status_label.setText(NO_SCHEME_TEXT)
            self.status_label.setVisible(not self._on_startup)
            return
        if self._mode is None:
            self.status_label.setText(WAITING_TEXT)
            self.status_label.setVisible(not self._on_startup)
            return

        self.status_label.setVisible(False)
        # The mode's own first, then the always-on: the order controls_for
        # gives, and so the order of `widgets`.
        own = self._build(self._scheme.modes.get(self._mode, ()))
        shared = self._build(self._scheme.always)

        sticks = [w for w in own if w.control.kind not in sch.BUTTON_KINDS]
        self._lay_sticks(sticks)
        self.sticks_zone.setVisible(bool(sticks))

        # The always-on buttons on top, so STOP is in the same place on
        # every screen; the mode's own under a line.
        self.buttons_layout.addWidget(self._button_group(
            [w for w in shared if w.control.kind in sch.BUTTON_KINDS]))
        mine = [w for w in own if w.control.kind in sch.BUTTON_KINDS]
        if mine:
            line = QFrame()
            line.setObjectName('controlDivider')
            line.setFrameShape(QFrame.HLine)
            line.setFixedHeight(1)
            self.buttons_layout.addWidget(line)
            self.buttons_layout.addWidget(self._button_group(mine))
        self.buttons_layout.addStretch(1)
        self._arrange()

    def _lay_sticks(self, widgets) -> None:
        """Each group in its own box, the boxes spread evenly across."""
        self.sticks_layout.addStretch(1)
        for group in _groups(widgets):
            # Tight on purpose: at the station's default window width (1280)
            # Point the head's four groups fit beside the buttons by 23 px
            # (offscreen, 2026-10-20). Wider margins put the buttons under the sticks
            # there; test_at_the_stations_size_the_buttons_are_beside_the_sticks
            # says so if they do.
            box = QFrame()
            box.setObjectName('controlCluster')
            row = QHBoxLayout(box)
            row.setContentsMargins(10, 10, 10, 8)
            row.setSpacing(10)
            if group[0].control.kind == sch.KIND_HOLD:
                # Their own words are on them: no caption under. Narrower
                # sides than a stick's box: at the default 10, Point the head
                # needed 908 px before it scrolled sideways, against 892
                # with the slider; at 4, 896 (offscreen, in 4 px steps,
                # 2026-11-05).
                row.setContentsMargins(4, 10, 4, 8)
                row.addWidget(_cell(_hold_column(group)))
                self.sticks_layout.addWidget(box)
                self.sticks_layout.addStretch(1)
                continue
            for widget in group:
                if widget.control.kind == sch.KIND_JOINT_PICKER:
                    widget.setMinimumWidth(JOINT_PICKER_WIDTH)
                    row.addWidget(_cell(widget))
                else:
                    row.addWidget(_cell(widget, widget.control.label))
            self.sticks_layout.addWidget(box)
            self.sticks_layout.addStretch(1)

    def _button_group(self, widgets) -> QWidget:
        group = QWidget()
        group.setObjectName('controlGroup')
        grid = QGridLayout(group)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(10)
        for column in range(BUTTON_COLUMNS):
            grid.setColumnStretch(column, 1)
        for row, buttons in enumerate(_button_rows(widgets)):
            span = BUTTON_COLUMNS // len(buttons)
            for index, widget in enumerate(buttons):
                grid.addWidget(widget, row, index * span, 1, span)
        return group

    def _connect(self, widget, control) -> None:
        if control.kind == sch.KIND_JOYSTICK:
            widget.moved.connect(
                lambda x, y, w=widget: self._on_axis_pair(w, x, y))
        elif control.kind == sch.KIND_SLIDER:
            widget.semantic_name = control.semantic
            widget.moved.connect(
                lambda value, w=widget: self._on_axis(w, value))
        elif control.kind == sch.KIND_CHOICE:
            widget.fired.connect(self._on_fired)
            for family, semantic in self._chosen.items():
                if family & set(widget.semantics):
                    widget.set_chosen(semantic)
            self._choices.append(widget)
        elif control.kind == sch.KIND_HOLD:
            widget.held.connect(lambda on, w=widget: self._on_hold(w, on))
            self._holds.append(widget)
            self._dress_hold(widget)
        elif control.kind == sch.KIND_READOUT:
            widget.setText(self._readout_texts.get(control.shows, ''))
            self._readouts.setdefault(control.shows, []).append(widget)
        elif control.kind == sch.KIND_JOINT_PICKER:
            widget.picked.connect(self._on_joint_picked)
            widget.set_joints(self._joints, self._joint_palette)
            widget.set_selected(self._selected_joint)
            self._pickers.append(widget)
        else:
            widget.fired.connect(self._on_fired)
            if control.kind == sch.KIND_SWITCH:
                key = control.lit_by or control.semantic
                self._switches.setdefault(key, []).append(widget)
