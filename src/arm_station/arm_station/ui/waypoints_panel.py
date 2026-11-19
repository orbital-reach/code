"""PATH: the assisted-mode steps, beside the cameras (D-053, stage 2).

The list a child makes, STEPS ALONG THE PATH: numbered in visiting order,
each a thing to GO TO (the only kind offered since 2026-10-30,
assist/waypoints.py). Up and down move a step in the order, which is its
number; DELETE and CLEAR ALL take them away. Every change sends the whole
list to teleop (bridge.publish_assist_plan), and teleop says how each
stands: the one it is going to, the reached ones, and the ones it cannot
reach and why, which is what the rows are drawn from.

**GO TO ➜ sits beside the step the arm goes to next** (the operator,
2026-10-30: "there should be something that somehow implies that the
current selected waypoint is the next destination to head towards -- maybe
like have a "go to ->" caption that moves to be next to each of the
selected waypoints"). It is each row's icon, one width on every row, so it
moves down the list as steps are reached, and with PREVIOUS and NEXT. ✓
marks a step reached, ✗ one the arm cannot reach, with why in its tooltip.

**Its buttons are /joy buttons**, pressed through the control panel's own
frame, peers of the gamepad and the physical panel and never a private
channel (contracts section 1): FOLLOW THE PATH (assisted_toggle), shown
only while the arm is not following it; PREVIOUS and NEXT (assist_prev,
assist_next), and NEXT at a step the arm has reached marks it done, so
there is no REACHED (2026-10-30). They are drawn from teleop's state,
never from the click. There is no FLY BY HAND (the operator, 2026-10-30:
"not necessary in the path pane"): the controls' mode list leaves Follow
a path as it enters it, and keeps the steps.

**LOOK AROUND and FLY IT YOURSELF come up only when a thing was not
found** (D-075, the operator, 2026-11-18). A step to a thing only a fixed
camera has seen sends the arm to look for it with the arm camera first;
when it was not where the arm looked, teleop's phase is `not_found`, and
these two sit under its words: LOOK AROUND (assist_look) looks again a
ring further out, as often as asked, and FLY IT YOURSELF is
assisted_toggle, which gives the arm back.

**It says where the arm is going** (target_changed, target_text): "Step 3
of 6: Green block", for the controls' Going to beside the sliders.

**The first step puts the arm in Follow a path** (the operator,
2026-11-10: "if a path is selected for the assisted mode gui (like go to
object x), tehn it should (initially) automatically switch to assisted
mode, although the user can switch off assisted mode manually"). When the
list goes from no steps to some, by a right-click's Go to, ADD or a
mission's own, it asks (mode_wanted) for ASSIST, but only while the arm is
flown by hand (FOLLOW_FROM): never over Going home, Parking or a scan.
Steps added after that leave the mode alone, so one picked by hand stays.

**EXIT PATH ends it** (the operator: "an exit button for this path/waypoint
mode that closes the path panel and switches to the point head mode as
default. note that this gets rid of waypoints"): it clears the list and
asks (exit_requested) for PATH shut and the arm in Point the head.

A thing is added by right-clicking it in a camera view (stage 3), or from
the row at the bottom: what is on /objects.
"""

from PyQt5.QtCore import QRect, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PyQt5.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QListWidget,
                             QListWidgetItem, QProgressBar, QPushButton, QVBoxLayout)

from arm_station.assist import waypoints as wp
from arm_station.ui.theme import PALETTE

TITLE = 'PATH'
EXIT_TEXT = 'EXIT PATH'
STEPS_CAPTION = 'STEPS ALONG THE PATH'
FOLLOW_TEXT = 'FOLLOW THE PATH'
PREVIOUS_TEXT = '◀ PREVIOUS'
NEXT_TEXT = 'NEXT ▶'
UP_TEXT = '▲'
DOWN_TEXT = '▼'
DELETE_TEXT = 'DELETE'
CLEAR_TEXT = 'CLEAR ALL'
ADD_TEXT = 'ADD'
EMPTY_TEXT = ('No steps yet. Right-click something in a camera view, '
              'or pick it below and ADD it.')
NOTHING_SEEN = 'Nothing to go to: no simulation scene or tagged thing is in view.'
NO_STEPS_TARGET = 'No steps yet'
ALL_DONE_TARGET = 'Every step is done'

# The arm's modes (teleop's words) a path's first step takes it out of, into
# Follow a path: the ones the operator flies by hand. Going home, Parking and
# a scan are the arm moving on its own, and are left to finish.
FOLLOW_FROM = ('CARTESIAN', 'HEAD', 'JOINT_EDIT')
FOLLOW_MODE = 'ASSIST'

# The /joy buttons, by contract semantic.
TOGGLE = 'assisted_toggle'
PREVIOUS = 'assist_prev'
NEXT = 'assist_next'
LOOK = 'assist_look'

# When a thing only a fixed camera has seen was not where the arm looked
# (teleop's phase, D-075): what the student may do then.
NOT_FOUND = 'not_found'
LOOK_AROUND_TEXT = 'LOOK AROUND'
FLY_TEXT = 'FLY IT YOURSELF'

# Beside each row, by teleop's word for it: the caption that moves to the
# step gone to next, and the marks of the rest.
MARKERS = {wp.CURRENT: ('GO TO ➜', 'accent'), wp.REACHED: ('✓', 'ok'),
           wp.UNREACHABLE: ('✗', 'danger')}
MARKER_SIZE = QSize(78, 18)


def marker_icon(status) -> QIcon:
    """Return a row's icon: its marker's words in its colour, or blank, all one size."""
    pixmap = QPixmap(MARKER_SIZE)
    pixmap.fill(Qt.transparent)
    text, colour = MARKERS.get(status, ('', None))
    if text:
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.TextAntialiasing)
        font = QFont()
        font.setBold(True)
        font.setPixelSize(13)
        painter.setFont(font)
        painter.setPen(QColor(PALETTE[colour]))
        painter.drawText(QRect(0, 0, MARKER_SIZE.width(), MARKER_SIZE.height()),
                         int(Qt.AlignLeft | Qt.AlignVCenter), text)
        painter.end()
    return QIcon(pixmap)


class WaypointsPanel(QFrame):
    """The steps along the path, and the assisted-mode buttons."""

    # The whole list, as waypoints.Waypoint, every time it changes.
    plan_changed = pyqtSignal(object)
    # A /joy button semantic for the control panel to press.
    press_requested = pyqtSignal(str)
    # EXIT PATH: shut PATH and put the arm in Point the head.
    exit_requested = pyqtSignal()
    # Where the arm is going, in words, whenever that changes (target_text).
    target_changed = pyqtSignal(str)
    # A mode for the arm: Follow a path, when a path's first step goes in.
    mode_wanted = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('waypointsPanel')
        self.list = wp.WaypointList()
        # The mission whose waypoints these are, or None (stage 4).
        self.source = None
        self._state = wp.PlanState()
        self._objects = ()
        self._target = None
        # The mode the arm reports (set_mode), and whether the list had steps
        # the last time it changed: the first step is what asks for ASSIST.
        self._mode = None
        self._had_steps = False

        title = QLabel(TITLE)
        title.setObjectName('controlCaption')
        self.exit_button = QPushButton(EXIT_TEXT)
        self.exit_button.setObjectName('waypointsEdit')
        self.exit_button.clicked.connect(self.exit_path)
        title_row = QHBoxLayout()
        title_row.addWidget(title)
        title_row.addStretch(1)
        title_row.addWidget(self.exit_button)
        self.status_label = QLabel('')
        self.status_label.setObjectName('waypointsStatus')
        self.status_label.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setObjectName('waypointsProgress')
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)

        self.toggle_button = self._button(FOLLOW_TEXT, 'waypointsGo', TOGGLE)
        self.look_button = self._button(LOOK_AROUND_TEXT, 'waypointsGo', LOOK)
        self.fly_button = self._button(FLY_TEXT, 'waypointsStep', TOGGLE)
        asked_row = QHBoxLayout()
        asked_row.addWidget(self.look_button)
        asked_row.addWidget(self.fly_button)
        self.previous_button = self._button(PREVIOUS_TEXT, 'waypointsStep', PREVIOUS)
        self.next_button = self._button(NEXT_TEXT, 'waypointsStep', NEXT)
        go_row = QHBoxLayout()
        go_row.addWidget(self.toggle_button)
        step_row = QHBoxLayout()
        step_row.addWidget(self.previous_button)
        step_row.addWidget(self.next_button)

        steps_caption = QLabel(STEPS_CAPTION)
        steps_caption.setObjectName('controlCaption')
        self.list_widget = QListWidget()
        self.list_widget.setObjectName('waypointsList')
        self.list_widget.setIconSize(MARKER_SIZE)
        self.list_widget.currentRowChanged.connect(lambda _: self._draw_buttons())
        self.empty_label = QLabel(EMPTY_TEXT)
        self.empty_label.setObjectName('missionStatus')
        self.empty_label.setWordWrap(True)

        self.up_button = QPushButton(UP_TEXT)
        self.down_button = QPushButton(DOWN_TEXT)
        self.delete_button = QPushButton(DELETE_TEXT)
        self.clear_button = QPushButton(CLEAR_TEXT)
        edit_row = QHBoxLayout()
        for b in (self.up_button, self.down_button, self.delete_button, self.clear_button):
            b.setObjectName('waypointsEdit')
            edit_row.addWidget(b)
        self.up_button.clicked.connect(lambda: self.move_selected(-1))
        self.down_button.clicked.connect(lambda: self.move_selected(+1))
        self.delete_button.clicked.connect(self.delete_selected)
        self.clear_button.clicked.connect(self.clear)

        self.object_box = QComboBox()
        self.object_box.setObjectName('waypointsObject')
        self.add_button = QPushButton(ADD_TEXT)
        self.add_button.setObjectName('waypointsEdit')
        self.add_button.clicked.connect(self.add_chosen)
        add_row = QHBoxLayout()
        add_row.addWidget(self.object_box, 3)
        add_row.addWidget(self.add_button, 1)
        self.nothing_label = QLabel(NOTHING_SEEN)
        self.nothing_label.setObjectName('missionStatus')
        self.nothing_label.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        layout.addLayout(title_row)
        layout.addWidget(self.status_label)
        layout.addWidget(self.progress)
        layout.addLayout(asked_row)
        layout.addLayout(go_row)
        layout.addLayout(step_row)
        layout.addWidget(steps_caption)
        layout.addWidget(self.list_widget, 1)
        layout.addWidget(self.empty_label)
        layout.addLayout(edit_row)
        layout.addLayout(add_row)
        layout.addWidget(self.nothing_label)
        self._redraw()

    def _button(self, text, name, semantic):
        b = QPushButton(text)
        b.setObjectName(name)
        b.clicked.connect(lambda: self.press_requested.emit(semantic))
        return b

    # --- the list ------------------------------------------------------------

    def _changed(self, select_id=None):
        self._redraw(select_id)
        self.plan_changed.emit(self.list.items)
        started = bool(self.list.items) and not self._had_steps
        self._had_steps = bool(self.list.items)
        # After the plan, so teleop has the steps when the mode comes.
        if started and self._mode in FOLLOW_FROM:
            self.mode_wanted.emit(FOLLOW_MODE)

    def load(self, waypoints, source=None) -> None:
        """Replace the list with ((thing, action), ...), a mission's (stage 4).

        New ids, as any added waypoint gets, so nothing a teleop remembers of
        an earlier list carries over. `source` (the mission's id) is kept, so
        closing that mission can take its list away again.
        """
        self.list.clear()
        for obj, action in waypoints:
            self.list.add(obj, action)
        self.source = source
        items = self.list.items
        self._changed(items[0].id if items else None)

    def unload(self, source) -> bool:
        """Clear the list if it came from `source` (the mission now closing)."""
        if source is None or self.source != source:
            return False
        self.source = None
        self.list.clear()
        self._changed()
        return True

    def add(self, obj, action=wp.MOVE_TO, at=None):
        """Add a step (stage 3's right-click calls this too)."""
        w = self.list.add(obj, action, at)
        self._changed(w.id)
        return w

    def add_chosen(self) -> bool:
        obj = self.object_box.currentData()
        if not obj:
            return False
        self.add(obj[0], wp.MOVE_TO)
        return True

    def selected_id(self):
        row = self.list_widget.currentRow()
        items = self.list.items
        return items[row].id if 0 <= row < len(items) else None

    def select(self, waypoint_id) -> None:
        i = self.list.index_of(waypoint_id)
        if i >= 0:
            self.list_widget.setCurrentRow(i)

    def move_selected(self, delta) -> bool:
        w = self.selected_id()
        if w is None or not self.list.move(w, delta):
            return False
        self._changed(w)
        return True

    def renumber(self, waypoint_id, number) -> bool:
        """Give a step number `number` (1 is first): the order follows."""
        if not self.list.move_to(waypoint_id, number - 1):
            return False
        self._changed(waypoint_id)
        return True

    def remove(self, waypoint_id) -> bool:
        """Take one step away, by id (a tile's right-click calls this)."""
        if not self.list.remove(waypoint_id):
            return False
        self._changed(self.selected_id())
        return True

    def delete_selected(self) -> bool:
        w = self.selected_id()
        if w is None:
            return False
        row = self.list_widget.currentRow()
        self.list.remove(w)
        items = self.list.items
        self._changed(items[min(row, len(items) - 1)].id if items else None)
        return True

    def clear(self) -> bool:
        if not self.list.clear():
            return False
        self._changed()
        return True

    def exit_path(self) -> None:
        """EXIT PATH: the steps go, a mission's too, and PATH asks to be shut."""
        self.source = None
        self.list.clear()
        self._changed()
        self.exit_requested.emit()

    # --- from teleop and /objects -----------------------------------------------

    def set_mode(self, mode) -> None:
        """The mode the arm reports: whether a first step should ask for Follow a path."""
        self._mode = mode

    def set_state(self, state) -> None:
        """Teleop's AssistState (waypoints.PlanState): what the rows and buttons show."""
        self._state = state
        self._redraw(self.selected_id())

    def set_objects(self, objects) -> None:
        """((name, kind), ...) from /objects: what can be added."""
        self._objects = tuple(objects)
        chosen = self.object_box.currentData()
        self.object_box.blockSignals(True)
        self.object_box.clear()
        for name, kind in sorted(self._objects):
            self.object_box.addItem(wp.label(name), (name, kind))
        if chosen in self._objects:
            self.object_box.setCurrentIndex(list(sorted(self._objects)).index(chosen))
        self.object_box.blockSignals(False)
        self._draw_add()

    # --- drawing --------------------------------------------------------------

    def row_states(self):
        """(text, status, why) for each row, as drawn."""
        out = []
        for n, w in enumerate(self.list.items, start=1):
            status, why = self._state.status_of(w.id)
            out.append((wp.step_text(n, w), status, why))
        return out

    def target_text(self) -> str:
        """'Step 3 of 6: Green block', the step teleop is going to; or none, or all done."""
        items = self.list.items
        if not items:
            return NO_STEPS_TARGET
        states = self.row_states()
        for n, (w, (_, status, _)) in enumerate(zip(items, states), start=1):
            if status == wp.CURRENT:
                return f'Step {n} of {len(items)}: {wp.label(w.object)}'
        if all(status == wp.REACHED for _, status, _ in states):
            return ALL_DONE_TARGET
        return ''

    def row_markers(self):
        """Return the words beside each row: GO TO ➜ by the next step, ✓, ✗ or nothing."""
        return [MARKERS.get(status, ('', None))[0] for _, status, _ in self.row_states()]

    def _redraw(self, select_id=None) -> None:
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for w, (text, status, why) in zip(self.list.items, self.row_states()):
            item = QListWidgetItem(marker_icon(status), text)
            item.setData(Qt.UserRole, w.id)
            if status == wp.UNREACHABLE:
                item.setForeground(QColor(PALETTE['danger']))
                item.setToolTip(why)
            elif status == wp.REACHED:
                item.setForeground(QColor(PALETTE['muted']))
            elif status == wp.CURRENT:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.list_widget.addItem(item)
        if select_id is not None:
            i = self.list.index_of(select_id)
            if i >= 0:
                self.list_widget.setCurrentRow(i)
        self.list_widget.blockSignals(False)
        self.empty_label.setVisible(not self.list.items)
        self.status_label.setText(self._state.message if self.list.items else '')
        self.progress.setValue(int(round(100 * self._state.progress)) if self._state.active else 0)
        self.progress.setVisible(self._state.active)
        self._draw_buttons()
        target = self.target_text()
        if target != self._target:
            self._target = target
            self.target_changed.emit(target)

    def _draw_buttons(self) -> None:
        have = bool(self.list.items)
        self.toggle_button.setVisible(not self._state.active)
        asked = have and self._state.active and self._state.phase == NOT_FOUND
        self.look_button.setVisible(asked)
        self.fly_button.setVisible(asked)
        self.toggle_button.setEnabled(have)
        self.previous_button.setEnabled(len(self.list) > 1)
        self.next_button.setEnabled(len(self.list) > 1)
        selected = self.selected_id() is not None
        self.up_button.setEnabled(selected and self.list_widget.currentRow() > 0)
        self.down_button.setEnabled(selected and self.list_widget.currentRow() < len(self.list) - 1)
        self.delete_button.setEnabled(selected)
        self.clear_button.setEnabled(have)

    def _draw_add(self) -> None:
        seen = bool(self._objects)
        for w in (self.object_box, self.add_button):
            w.setEnabled(seen)
        self.nothing_label.setVisible(not seen)
