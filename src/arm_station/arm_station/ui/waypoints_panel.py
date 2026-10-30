"""PATH: the assisted-mode waypoints, beside the cameras (D-053, stage 2).

The list a child makes: numbered, in visiting order, each one a thing to
MOVE TO, PICK UP or PUT DOWN ON, its colour its purpose. Up and down move a
waypoint in the order, which is its number; DELETE and CLEAR ALL take them
away. Every change sends the whole list to teleop (bridge.publish_assist_plan),
and teleop says how each stands: the current one, the reached ones, and the
ones it cannot reach and why, which is what the rows are drawn from.

**The four buttons are /joy buttons**, pressed through the control panel's
own frame, so they are peers of the gamepad and the physical panel and never
a private channel (contracts section 1): FOLLOW THE PATH / FLY BY HAND
(assisted_toggle), REACHED (next_step), PREVIOUS and NEXT (assist_prev,
assist_next). They are drawn from teleop's state, never from the click.

**Until the camera views can be clicked (stage 3)** a thing is added from
the row at the bottom: what is on /objects, and only the purposes it can
have there (waypoints.WaypointList.actions_for).
"""

from PyQt5.QtCore import QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt5.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QListWidget,
                             QListWidgetItem, QProgressBar, QPushButton, QVBoxLayout)

from arm_station.assist import waypoints as wp
from arm_station.ui.theme import PALETTE

TITLE = 'PATH'
FOLLOW_TEXT = 'FOLLOW THE PATH'
BY_HAND_TEXT = 'FLY BY HAND'
REACHED_TEXT = 'REACHED'
PREVIOUS_TEXT = '◀ PREVIOUS'
NEXT_TEXT = 'NEXT ▶'
UP_TEXT = '▲'
DOWN_TEXT = '▼'
DELETE_TEXT = 'DELETE'
CLEAR_TEXT = 'CLEAR ALL'
ADD_TEXT = 'ADD'
EMPTY_TEXT = 'No waypoints yet. Pick something below and ADD it.'
NOTHING_SEEN = 'Nothing to go to: no simulation scene or tagged thing is in view.'

# The /joy buttons, by contract semantic.
TOGGLE = 'assisted_toggle'
REACHED = 'next_step'
PREVIOUS = 'assist_prev'
NEXT = 'assist_next'

# A waypoint's colour is its purpose: the theme's accent, warn and ok.
PURPOSE_COLOURS = {wp.MOVE_TO: PALETTE['accent'], wp.PICK_UP: PALETTE['warn'],
                   wp.PUT_DOWN: PALETTE['ok']}
STATUS_MARKS = {wp.CURRENT: '▶ ', wp.REACHED: '✓ ', wp.UNREACHABLE: '✗ '}


def purpose_icon(action, size=14) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor(PURPOSE_COLOURS.get(action, PALETTE['muted'])))
    painter.setPen(Qt.NoPen)
    painter.drawEllipse(1, 1, size - 2, size - 2)
    painter.end()
    return QIcon(pixmap)


def row_text(number, waypoint, status) -> str:
    return f'{STATUS_MARKS.get(status, "")}{number}. {wp.describe(waypoint)}'


class WaypointsPanel(QFrame):
    """The waypoint list and the four assisted-mode buttons."""

    # The whole list, as waypoints.Waypoint, every time it changes.
    plan_changed = pyqtSignal(object)
    # A /joy button semantic for the control panel to press.
    press_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('waypointsPanel')
        self.list = wp.WaypointList()
        # The mission whose waypoints these are, or None (stage 4).
        self.source = None
        self._state = wp.PlanState()
        self._objects = ()

        title = QLabel(TITLE)
        title.setObjectName('controlCaption')
        self.status_label = QLabel('')
        self.status_label.setObjectName('waypointsStatus')
        self.status_label.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setObjectName('waypointsProgress')
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)

        self.toggle_button = self._button(FOLLOW_TEXT, 'waypointsGo', TOGGLE)
        self.reached_button = self._button(REACHED_TEXT, 'waypointsReached', REACHED)
        self.previous_button = self._button(PREVIOUS_TEXT, 'waypointsStep', PREVIOUS)
        self.next_button = self._button(NEXT_TEXT, 'waypointsStep', NEXT)
        go_row = QHBoxLayout()
        go_row.addWidget(self.toggle_button, 2)
        go_row.addWidget(self.reached_button, 1)
        step_row = QHBoxLayout()
        step_row.addWidget(self.previous_button)
        step_row.addWidget(self.next_button)

        self.list_widget = QListWidget()
        self.list_widget.setObjectName('waypointsList')
        self.list_widget.setIconSize(QSize(14, 14))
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
        self.object_box.currentIndexChanged.connect(lambda _: self._fill_actions())
        self.action_box = QComboBox()
        self.action_box.setObjectName('waypointsAction')
        self.add_button = QPushButton(ADD_TEXT)
        self.add_button.setObjectName('waypointsEdit')
        self.add_button.clicked.connect(self.add_chosen)
        add_row = QHBoxLayout()
        add_row.addWidget(self.object_box, 2)
        add_row.addWidget(self.action_box, 2)
        add_row.addWidget(self.add_button, 1)
        self.nothing_label = QLabel(NOTHING_SEEN)
        self.nothing_label.setObjectName('missionStatus')
        self.nothing_label.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(title)
        layout.addWidget(self.status_label)
        layout.addWidget(self.progress)
        layout.addLayout(go_row)
        layout.addLayout(step_row)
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

    def add(self, obj, action, at=None):
        """Add a waypoint (stage 3's right-click calls this too)."""
        w = self.list.add(obj, action, at)
        self._changed(w.id)
        return w

    def add_chosen(self) -> bool:
        obj, action = self.object_box.currentData(), self.action_box.currentData()
        if not obj or not action:
            return False
        self.add(obj[0], action)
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
        """Give a waypoint number `number` (1 is first): the order follows."""
        if not self.list.move_to(waypoint_id, number - 1):
            return False
        self._changed(waypoint_id)
        return True

    def remove(self, waypoint_id) -> bool:
        """Take one waypoint away, by id (a tile's right-click calls this)."""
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

    # --- from teleop and /objects -----------------------------------------------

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
        self._fill_actions()
        self._draw_add()

    def _fill_actions(self) -> None:
        chosen = self.object_box.currentData()
        self.action_box.clear()
        if chosen:
            name, kind = chosen
            for action in self.list.actions_for(kind, name):
                self.action_box.addItem(purpose_icon(action), wp.ACTION_WORDS[action], action)

    # --- drawing --------------------------------------------------------------

    def row_states(self):
        """(text, status, why) for each row, as drawn."""
        out = []
        for n, w in enumerate(self.list.items, start=1):
            status, why = self._state.status_of(w.id)
            out.append((row_text(n, w, status), status, why))
        return out

    def _redraw(self, select_id=None) -> None:
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for w, (text, status, why) in zip(self.list.items, self.row_states()):
            item = QListWidgetItem(purpose_icon(w.action), text)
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
        self._fill_actions()

    def _draw_buttons(self) -> None:
        have = bool(self.list.items)
        self.toggle_button.setText(BY_HAND_TEXT if self._state.active else FOLLOW_TEXT)
        self.toggle_button.setEnabled(have)
        self.reached_button.setEnabled(self._state.active and self._state.phase == 'arrived')
        self.previous_button.setEnabled(len(self.list) > 1)
        self.next_button.setEnabled(len(self.list) > 1)
        selected = self.selected_id() is not None
        self.up_button.setEnabled(selected and self.list_widget.currentRow() > 0)
        self.down_button.setEnabled(selected and self.list_widget.currentRow() < len(self.list) - 1)
        self.delete_button.setEnabled(selected)
        self.clear_button.setEnabled(have)

    def _draw_add(self) -> None:
        seen = bool(self._objects)
        for w in (self.object_box, self.action_box, self.add_button):
            w.setEnabled(seen)
        self.nothing_label.setVisible(not seen)
