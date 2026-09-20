"""The MISSION panel: choosing a mission to fly.

The first thing in this panel that is not a placeholder. It is the visible half
of `missions/`, which was built and tested first precisely so that everything
hard - what matches a search, what "easiest first" does with a tie, what a
corrupt mission costs - was already settled before a widget existed.

So this file deliberately decides nothing. Filtering and ordering are
`search.select`; reading and writing are `MissionStore`. What is left here is
which words go on screen and which signal fires, both of which a headless test
can drive.

Two rules that are about seven-year-olds rather than about Qt:

- Nothing here is modal. A dialog is a thing to dismiss before a child can
  carry on, and it is the one part of a widget a headless test cannot drive.
  Problems appear as a line in the panel.
- A mission that will not load never stops the others being shown. The store
  already guarantees one bad directory costs exactly one mission (D-007); this
  panel's job is to not undo that by refusing to draw a list that has any
  problem in it.
"""

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox,
                             QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QVBoxLayout, QWidget)

from arm_station.missions import search
from arm_station.missions.model import MAX_DIFFICULTY, MIN_DIFFICULTY

# In the order the dropdown lists them, which is search.SORTS' order so the
# two cannot drift. The words are the child-facing ones, not the constants.
SORT_LABELS = {
    search.SORT_NAME: 'A to Z',
    search.SORT_EASIEST: 'Easiest first',
    search.SORT_HARDEST: 'Hardest first',
    search.SORT_NEWEST: 'Newest first',
}

FILLED_STAR = '★'
EMPTY_STAR = '☆'

EMPTY_TEXT = 'No missions yet. Ask a grown-up to make one.'
NO_MATCH_TEXT = 'No missions match what you typed.'
NO_STORE_TEXT = 'The mission folder could not be opened.'
SEARCH_PLACEHOLDER = 'Search missions...'
HIDDEN_LABEL = 'Hidden'
HIDDEN_MARK = '(hidden)'


def difficulty_stars(difficulty: int) -> str:
    """Difficulty as stars, always five wide so the column stays straight."""
    clamped = max(MIN_DIFFICULTY, min(MAX_DIFFICULTY, int(difficulty)))
    return FILLED_STAR * clamped + EMPTY_STAR * (MAX_DIFFICULTY - clamped)


def mission_line(mission) -> str:
    """One row of the list: stars, name, and whether it is hidden.

    Hidden missions are only ever in the list when someone asked to see them,
    but they still say so - a teacher who has just hidden one needs to be able
    to tell it worked.
    """
    line = f'{difficulty_stars(mission.difficulty)}   {mission.name}'
    return line if mission.visible else f'{line}   {HIDDEN_MARK}'


class MissionView(QWidget):
    """Pick a mission. Emits `mission_chosen` with the chosen `Mission`.

    A page inside `MissionPanel`'s stack, not a panel itself: the frame, the
    title and the back button belong to the panel, which is what lets the
    title change to the mission's name once one is chosen.
    """

    mission_chosen = pyqtSignal(object)

    def __init__(self, store=None, parent=None):
        super().__init__(parent)

        self._store = store
        self._missions = ()
        self._problems = ()
        self._shown = []

        self.search_box = QLineEdit()
        self.search_box.setObjectName('missionSearch')
        self.search_box.setPlaceholderText(SEARCH_PLACEHOLDER)
        self.search_box.setClearButtonEnabled(True)
        self.search_box.textChanged.connect(self.refresh)

        self.sort_box = QComboBox()
        self.sort_box.setObjectName('missionSort')
        for key in search.SORTS:
            self.sort_box.addItem(SORT_LABELS[key], key)
        self.sort_box.currentIndexChanged.connect(self.refresh)

        self.hidden_box = QCheckBox(HIDDEN_LABEL)
        self.hidden_box.setObjectName('missionHidden')
        self.hidden_box.stateChanged.connect(self.refresh)

        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(6)
        controls.addWidget(self.search_box, 1)
        controls.addWidget(self.sort_box)
        controls.addWidget(self.hidden_box)

        self.list_widget = QListWidget()
        self.list_widget.setObjectName('missionList')
        self.list_widget.setSelectionMode(QAbstractItemView.SingleSelection)
        # Children click once. Double-click as the only way in would lose them,
        # and Qt still delivers itemActivated for Return, so the keyboard works.
        self.list_widget.itemClicked.connect(self._on_item_chosen)
        self.list_widget.itemActivated.connect(self._on_item_chosen)

        self.status_label = QLabel()
        self.status_label.setObjectName('missionStatus')
        self.status_label.setAlignment(Qt.AlignCenter)
        self.status_label.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addLayout(controls)
        layout.addWidget(self.list_widget, 1)
        layout.addWidget(self.status_label)

        self.reload()

    # --- data -------------------------------------------------------------

    def set_store(self, store) -> None:
        self._store = store
        self.reload()

    def reload(self) -> None:
        """Re-read the library from disk, then redraw.

        Every failure is soft. A station that will not start because a mission
        folder is unreadable is worse than one that starts with an empty list
        and says so - the same argument `config.load_config` makes.
        """
        if self._store is None:
            self._missions, self._problems = (), ()
        else:
            try:
                library = self._store.load_all()
                self._missions, self._problems = library.missions, library.problems
            except OSError:
                self._missions, self._problems = (), ()
        self.refresh()

    def refresh(self) -> None:
        """Redraw from missions already in memory. No disk, so it is cheap."""
        previous = self.selected_mission
        self._shown = search.select(self._missions,
                                    query=self.search_box.text(),
                                    sort=self.sort_box.currentData(),
                                    include_hidden=self.hidden_box.isChecked())

        self.list_widget.clear()
        for mission in self._shown:
            item = QListWidgetItem(mission_line(mission))
            item.setData(Qt.UserRole, mission.id)
            if mission.read_only:
                item.setToolTip('Made by a newer station, so it cannot be edited here.')
            self.list_widget.addItem(item)

        self._restore_selection(previous)
        self._render_status()

    def _restore_selection(self, previous) -> None:
        """Keep the same mission selected across a retype, if it is still shown.

        Without this, typing a second letter drops the selection and a child
        who was half-way through choosing has to start again.
        """
        if previous is None:
            return
        for row, mission in enumerate(self._shown):
            if mission.id == previous.id:
                self.list_widget.setCurrentRow(row)
                return

    def _render_status(self) -> None:
        """The line under the list: why it is empty, or what failed to load."""
        parts = []
        if self._store is None:
            parts.append(NO_STORE_TEXT)
        elif not self._shown:
            parts.append(EMPTY_TEXT if not self._missions else NO_MATCH_TEXT)
        if self._problems:
            parts.append(f'{len(self._problems)} mission '
                         f'{"folder" if len(self._problems) == 1 else "folders"} '
                         f'could not be read.')
        self.status_label.setText('  '.join(parts))
        self.status_label.setVisible(bool(parts))

    # --- selection --------------------------------------------------------

    @property
    def missions_shown(self) -> list:
        """The missions currently listed, in listed order."""
        return list(self._shown)

    @property
    def problems(self) -> tuple:
        return self._problems

    @property
    def selected_mission(self):
        row = self.list_widget.currentRow()
        if 0 <= row < len(self._shown):
            return self._shown[row]
        return None

    def select_row(self, row: int) -> None:
        self.list_widget.setCurrentRow(row)

    def _on_item_chosen(self, item) -> None:
        mission_id = item.data(Qt.UserRole)
        for mission in self._shown:
            if mission.id == mission_id:
                self.mission_chosen.emit(mission)
                return
