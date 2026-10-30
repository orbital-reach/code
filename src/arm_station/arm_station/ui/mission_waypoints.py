"""A mission's waypoints, in the mission editor (D-053, stage 4).

The operator: "for certain simulated missions, waypoints should already be
generated (obviously you should still be able to edit them like normal)
that way the user (likely a younger student) mostly just has to move the
joystick to move along the path and accept waypoints as they are reached."

So a mission can bring a list for PATH: rows of a thing and what to do
there, in visiting order. The things offered are its simulation scene's
(assist/waypoints.scene_things); a name can be typed too, `tag_12` say, for
a real-arm mission's tagged thing. When the mission opens PATH takes them,
and the child can still change them there.
"""

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QPushButton,
                             QVBoxLayout, QWidget)

from arm_station.assist import waypoints as wp

CAPTION = 'Waypoints for assisted mode (PATH)'
HINT = ('Optional. The arm visits them in this order when a student follows the '
        'path; the student can still change them.')
ADD_TEXT = 'Add a waypoint'
REMOVE_TEXT = 'Remove'


class WaypointRow(QWidget):
    removed = pyqtSignal(object)

    def __init__(self, things, obj='', action=wp.MOVE_TO, parent=None):
        super().__init__(parent)
        self.thing_box = QComboBox()
        self.thing_box.setObjectName('editorDifficulty')
        self.thing_box.setEditable(True)
        for name, _kind in things:
            self.thing_box.addItem(wp.label(name), name)
        if obj:
            i = self.thing_box.findData(obj)
            if i >= 0:
                self.thing_box.setCurrentIndex(i)
            else:
                self.thing_box.setEditText(obj)
        self.action_box = QComboBox()
        self.action_box.setObjectName('editorDifficulty')
        for a in wp.ACTIONS:
            self.action_box.addItem(wp.ACTION_WORDS[a], a)
        self.action_box.setCurrentIndex(wp.ACTIONS.index(action) if action in wp.ACTIONS else 0)
        self.remove_button = QPushButton(REMOVE_TEXT)
        self.remove_button.setObjectName('editorClearButton')
        self.remove_button.clicked.connect(lambda: self.removed.emit(self))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.action_box, 1)
        layout.addWidget(self.thing_box, 2)
        layout.addWidget(self.remove_button)

    def value(self):
        """(thing, action): a chosen thing by its /objects name, a typed one as a name ('Tag 12' -> tag_12)."""
        text = self.thing_box.currentText().strip()
        i = self.thing_box.findText(text)
        thing = self.thing_box.itemData(i) if i >= 0 else '_'.join(text.lower().split())
        return thing, self.action_box.currentData()


class MissionWaypoints(QWidget):
    """The editor's section: rows of (purpose, thing), add and remove."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._things = ()
        self.rows = []
        caption = QLabel(CAPTION)
        caption.setObjectName('editorCaption')
        hint = QLabel(HINT)
        hint.setObjectName('editorCaption')
        hint.setWordWrap(True)
        self.rows_box = QVBoxLayout()
        self.rows_box.setContentsMargins(0, 0, 0, 0)
        self.rows_box.setSpacing(4)
        self.add_button = QPushButton(ADD_TEXT)
        self.add_button.setObjectName('editorAddStep')
        self.add_button.clicked.connect(lambda: self.add_row())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(caption)
        layout.addWidget(hint)
        layout.addLayout(self.rows_box)
        layout.addWidget(self.add_button)

    def set_things(self, things) -> None:
        """((name, kind), ...) to offer: the mission's scene's."""
        self._things = tuple(things)

    def load(self, waypoints) -> None:
        for row in list(self.rows):
            self._remove(row)
        for obj, action in waypoints:
            self.add_row(obj, action)

    def add_row(self, obj='', action=wp.MOVE_TO) -> WaypointRow:
        row = WaypointRow(self._things, obj, action)
        row.removed.connect(self._remove)
        self.rows.append(row)
        self.rows_box.addWidget(row)
        return row

    def _remove(self, row) -> None:
        self.rows.remove(row)
        self.rows_box.removeWidget(row)
        row.deleteLater()

    def value(self) -> tuple:
        """((thing, action), ...), leaving out rows with no thing named."""
        return tuple(v for v in (row.value() for row in self.rows) if v[0])
