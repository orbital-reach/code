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

from pathlib import Path

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (QAbstractItemView, QActionGroup, QCheckBox,
                             QComboBox, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QMenu, QPushButton,
                             QTabBar, QVBoxLayout, QWidget)

from arm_station import contact_stop
from arm_station import door
from arm_station import manual
from arm_station.lander.scores import Board as LanderBoard
from arm_station.lights import idle as idle_lights
from arm_station.missions import search
from arm_station.missions.model import (MAX_DIFFICULTY, MIN_DIFFICULTY,
                                        MissionError)
from arm_station.sound import library, object_sounds
from arm_station.ui import lighting_editor, pin_dialog
from arm_station.ui.icons import MenuIconStyle, opens_window_icon, switch_icon
from arm_station.ui.mission_editor import ask_for_music

# In the order the dropdown lists them, which is search.SORTS' order so the
# two cannot drift. The words are the child-facing ones, not the constants.
SORT_LABELS = {
    search.SORT_NAME: 'A to Z',
    search.SORT_EASIEST: 'Easiest first',
    search.SORT_HARDEST: 'Hardest first',
    search.SORT_NEWEST: 'Newest first',
}

# The tabs above the list, in search.GROUPS' order for the same reason.
TAB_LABELS = {
    search.GROUP_ALL: 'All missions',
    search.GROUP_SIMULATION: 'Simulation missions',
    search.GROUP_CUSTOM: 'Custom missions',
}
SIMULATION_TAB_TIP = 'Missions made for the simulation, each with its own scene.'
CUSTOM_TAB_TIP = 'Missions a grown-up made in Options.'

FILLED_STAR = '★'
EMPTY_STAR = '☆'

EMPTY_TEXT = 'No missions yet. Ask a grown-up to make one.'
NO_MATCH_TEXT = 'No missions match what you typed.'
# The simulation tab with none at all: a grown-up cannot make one in
# Options (the editor does not offer a scene), so not EMPTY_TEXT's words.
NO_SIMULATION_TEXT = 'There are no simulation missions here.'
# The custom tab with none at all: a grown-up can make one, unlike above.
NO_CUSTOM_TEXT = 'No custom missions yet. Ask a grown-up to make one.'
NO_STORE_TEXT = 'The mission folder could not be opened.'
SEARCH_PLACEHOLDER = 'Search missions...'
HIDDEN_LABEL = 'Hidden'
HIDDEN_MARK = '(hidden)'

# Back to the welcome page (the logo). BACK, as on the panel's other pages;
# never HOME, which is the arm's home pose on the controls.
BACK_TEXT = 'BACK'
OPTIONS_TEXT = 'Options'
# A line that opens a window ends in "...", and wears a blue window with an
# arrow coming out of it; one that switches something on or off wears a
# sliding switch, green and to the right while on; one that does its thing
# at once wears nothing (2026-11-11, the operator: "some options are just
# check boxes and some take you to a new screen, but they all just look
# like words until you click"; then, of a tick box beside a small window,
# "look very similar"). icons.py draws them.
CHANGE_PIN_TEXT = 'Change the station PIN...'
NEW_TEXT = 'Make a new mission...'
EDIT_TEXT = 'Change this mission...'
DELETE_TEXT = 'Delete this mission'
UNDO_TEXT = 'UNDO'
DELETED_TEMPLATE = 'Deleted \u201c{name}\u201d.'
DELETE_FAILED_TEMPLATE = 'Could not delete \u201c{name}\u201d.'
UNDO_FAILED_TEXT = 'It could not be put back - a mission with that name exists again.'

# The message strip under the list closes at its X, and a plain message
# (one that says what just happened) also goes by itself after
# NOTE_SHOW_MS. One with UNDO never times out: D-014 rejected a timed undo,
# because a child reading at seven would lose it before finishing the
# sentence; it stays until X, the UNDO itself, or the next message. The
# pointer resting on the strip holds a message up while it is read.
CLOSE_NOTE_TEXT = '✕'
CLOSE_NOTE_TIP = 'Close this message'
NOTE_SHOW_MS = 8000
NOTE_HOVER_RECHECK_MS = 1500

# The song for between missions (D-033).
IDLE_MUSIC_TEXT = 'Music between missions'
NO_MUSIC_TEXT = 'No music'
ADD_SONG_TEXT = 'Add a song from a file...'
SONGS_FOLDER_TEMPLATE = 'Songs are kept in {folder}'
IDLE_CHOSEN_TEMPLATE = '“{title}” now plays between missions.'
IDLE_NONE_TEXT = 'No music plays between missions now.'

# The lighting between missions (D-030, 2026-10-30): the mission editor's
# lighting section, in a window of its own.
IDLE_LIGHTING_TEXT = 'Lighting between missions...'
IDLE_LIGHTING_SAVED_TEXT = 'The new lighting now shows between missions.'
IDLE_LIGHTING_NONE_TEXT = 'The usual dim white now shows between missions.'
IDLE_LIGHTING_FAILED_TEMPLATE = 'The lighting between missions could not be saved ({error}).'

# Lunar Lander's high scores (D-034): children type names, and a grown-up
# needs a way to wipe a board full of silly ones.
CLEAR_SCORES_TEXT = 'Clear the Exploration Descent high scores'
# The teachers' window for things with printed tags on them (D-052).
OBJECTS_TEXT = 'Objects and tags...'
# The teachers' manual (2026-12-01), in the desktop's browser: the copy
# built on this computer, else the website (manual.py).
MANUAL_TEXT = "Open the teachers' manual..."
MANUAL_OPENED_TEXT = "The teachers' manual opened in a window of its own."
MANUAL_ONLINE_TEXT = ("The manual's copy on this computer has not been built, so its "
                      "website opened. That needs internet.")
MANUAL_FAILED_TEXT = 'The manual could not be opened: this computer has no xdg-open.'
SCORES_CLEARED_TEXT = 'The Exploration Descent high scores were cleared.'
# The music (D-033, amended 2026-11-18): every song, in a mission and
# between them, on unless a grown-up mutes it here.
MUSIC_MUTE_TEXT = 'Mute the background music'
MUSIC_MUTED_TEXT = 'The background music is muted. Untick it in Options to hear it.'
MUSIC_ON_TEXT = 'The background music is on.'
MUSIC_MUTE_FAILED_TEMPLATE = 'The background music could not be changed ({error}).'
# The objects' sounds (D-062): on unless a grown-up mutes them here.
OBJECT_SOUNDS_MUTE_TEXT = "Mute the objects' sounds"
OBJECT_SOUNDS_MUTED_TEXT = "The objects' sounds are muted. Untick it in Options to hear them."
OBJECT_SOUNDS_ON_TEXT = "The objects' sounds are on."
OBJECT_SOUNDS_FAILED_TEMPLATE = "The objects' sounds could not be changed ({error})."
SCORES_NOT_CLEARED_TEXT = 'The Exploration Descent high scores could not be cleared.'
# The arm's own stop on a hard hit (D-066, amended 2026-11-11): on unless a
# grown-up ticks this, for if the detector stops the arm when nothing was
# hit. The hits still show in red.
CONTACT_STOP_OFF_TEXT = "Don't stop the arm when it hits hard"
CONTACT_STOP_OFF_DONE_TEXT = ('The arm will not stop itself when it hits something hard. '
                              'Hits still show in red.')
CONTACT_STOP_ON_DONE_TEXT = 'The arm stops itself again when it hits something hard.'
CONTACT_STOP_FAILED_TEMPLATE = "The arm's stop could not be changed ({error})."
# DOOR SENSOR OFF (D-061, amended 2026-11-30): the real arm holds still while
# the enclosure's door is not shut, unless a grown-up ticks this, for a
# broken sensor. The screen arm is never held.
DOOR_SENSOR_OFF_TEXT = "Don't stop the arm when the door is open"
DOOR_SENSOR_OFF_DONE_TEXT = ('The real arm will move with the door open. '
                             'Keep hands out of the way.')
DOOR_SENSOR_ON_DONE_TEXT = 'The real arm stays still again while the door is open.'
DOOR_SENSOR_FAILED_TEMPLATE = "The door's stop could not be changed ({error})."
# Block code's say block: the station's phrases only, or typed words too,
# through a filter (D-068). Not kept: every start is phrases only.
CODE_TYPING_TEXT = 'Let block code say typed words'
CODE_TYPING_ON_TEXT = ('Block code can say typed words until the station closes. '
                       'Rude words are refused, but no filter catches everything.')
CODE_TYPING_OFF_TEXT = "Block code says only the say block's own phrases again."


def song_title(path) -> str:
    """A song as the menu names it: its file name, no ending, spaces for underscores.

    A song added from Options was given a lower-case file name, to be safe on
    any USB stick; that one is shown in capitals, "Space Song", as it was
    most likely called. A name a grown-up typed with capitals is kept.
    """
    title = Path(path).stem.replace('_', ' ')
    return title.title() if title == title.lower() else title


def difficulty_stars(difficulty: int) -> str:
    """Difficulty as stars, always five wide so the column stays straight."""
    clamped = max(MIN_DIFFICULTY, min(MAX_DIFFICULTY, int(difficulty)))
    return FILLED_STAR * clamped + EMPTY_STAR * (MAX_DIFFICULTY - clamped)


def mission_line(mission) -> str:
    """One row of the list: stars, name, and whether it is hidden.

    Hidden missions are only ever in the list when someone asked to see them,
    but they still say so - a teacher who has just hidden one needs to be able
    to tell it worked. The tick box on the row says the same thing; the words
    are here because a tick box alone is not obvious to everyone.
    """
    line = f'{difficulty_stars(mission.difficulty)}   {mission.name}'
    return line if mission.visible else f'{line}   {HIDDEN_MARK}'


class MissionView(QWidget):
    """Pick a mission. Emits `mission_chosen` with the chosen `Mission`.

    A page inside `MissionPanel`'s stack, not a panel itself: the frame, the
    title and the back button belong to the panel, which is what lets the
    title change to the mission's name once one is chosen. The BACK under
    the list is this page's, but it only asks, as New and Change do:
    `back_requested`, and the panel shows the welcome page.
    """

    mission_chosen = pyqtSignal(object)
    back_requested = pyqtSignal()
    library_changed = pyqtSignal()
    new_requested = pyqtSignal()
    # OBJECTS AND TAGS, after the PIN (D-052).
    objects_requested = pyqtSignal()
    edit_requested = pyqtSignal(object)
    # The song for between missions was changed in Options (D-033).
    idle_music_changed = pyqtSignal()
    # Options muted every song, or let them play again (2026-11-18).
    music_muted_changed = pyqtSignal(bool)
    # Options muted the objects' sounds, or let them play again (D-062).
    objects_muted_changed = pyqtSignal(bool)
    # Options switched the arm's stop on a hard hit on or off: True is on.
    contact_stop_changed = pyqtSignal(bool)
    # Options switched the door's hold on the real arm on or off: True is on.
    door_stop_changed = pyqtSignal(bool)
    # Options let block code say typed words, or only its phrases (D-068).
    code_typing_changed = pyqtSignal(bool)
    # The lighting between missions: saved, or its window closed without
    # saving (so a TEST LIGHTS there is undone); and its TEST LIGHTS.
    idle_lighting_changed = pyqtSignal()
    idle_lighting_test_requested = pyqtSignal(object)

    def __init__(self, store=None, parent=None):
        super().__init__(parent)

        self._store = store
        # The file picker for "Add a song", replaced in tests as the
        # editor's is: a modal dialog is the one thing they cannot drive.
        self.pick_music = ask_for_music
        # The lighting window, shown and waited for; True if saved. Replaced
        # in tests for the same reason. The strips come from set_light_strips.
        self.run_lighting_dialog = lighting_editor.run_dialog
        self._light_strips = ()
        self._can_test_lights = False
        self._missions = ()
        self._problems = ()
        self.premade = frozenset()   # MissionStore.premade(), set by reload
        self._shown = []
        # True while refresh() is filling the list. Setting an item's check
        # state emits itemChanged exactly as a click does, and without this
        # every redraw would write every mission's visibility back to disk.
        self._populating = False
        # (trash path, name) of the last delete, for UNDO. One deep: a second
        # delete replaces it, because an undo stack a child can walk backwards
        # through is a bigger idea than this panel needs.
        self._last_deleted = None

        # All missions, only the pre-made ones with a scene of their own
        # (asked for 2026-11-05), or only the ones a grown-up made (asked
        # for 2026-11-12). Above the search row, not in it: that row
        # sets the pane's narrowest width. Search, sort and Hidden all work
        # inside whichever tab is showing.
        self.tab_bar = QTabBar()
        self.tab_bar.setObjectName('missionTabs')
        self.tab_bar.setDrawBase(False)
        self.tab_bar.setExpanding(False)
        for key in search.GROUPS:
            index = self.tab_bar.addTab(TAB_LABELS[key])
            self.tab_bar.setTabData(index, key)
            if key == search.GROUP_SIMULATION:
                self.tab_bar.setTabToolTip(index, SIMULATION_TAB_TIP)
            elif key == search.GROUP_CUSTOM:
                self.tab_bar.setTabToolTip(index, CUSTOM_TAB_TIP)
        self.tab_bar.currentChanged.connect(self.refresh)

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
        self.options_button = QPushButton(OPTIONS_TEXT)
        self.options_button.setObjectName('missionOptions')
        self.options_menu = QMenu(self.options_button)
        self.new_action = self.options_menu.addAction(NEW_TEXT)
        self.new_action.triggered.connect(self._request_new)
        self.edit_action = self.options_menu.addAction(EDIT_TEXT)
        self.edit_action.triggered.connect(self._request_edit)
        self.options_menu.addSeparator()
        self.delete_action = self.options_menu.addAction(DELETE_TEXT)
        self.delete_action.triggered.connect(self.delete_selected)
        # The song for between missions (D-033): filled each time it opens,
        # so a song a grown-up copied into the folder shows up without a
        # restart. Choosing one asks for the PIN, as New and Delete do.
        self.options_menu.addSeparator()
        self.music_menu = self.options_menu.addMenu(IDLE_MUSIC_TEXT)
        self.music_menu.aboutToShow.connect(self.fill_music_menu)
        self.lighting_action = self.options_menu.addAction(IDLE_LIGHTING_TEXT)
        self.lighting_action.triggered.connect(self.choose_idle_lighting)
        self.clear_scores_action = self.options_menu.addAction(CLEAR_SCORES_TEXT)
        self.clear_scores_action.triggered.connect(self.clear_lander_scores)
        self.objects_action = self.options_menu.addAction(OBJECTS_TEXT)
        self.objects_action.triggered.connect(self.request_objects)
        self.manual_action = self.options_menu.addAction(MANUAL_TEXT)
        self.manual_action.triggered.connect(self.open_manual)
        # The music's mute and the objects': each off unless a grown-up
        # ticks it (D-033 amended, D-062), and each tick is kept.
        self.music_mute_action = self.options_menu.addAction(MUSIC_MUTE_TEXT)
        self.music_mute_action.setCheckable(True)
        self.music_mute_action.setChecked(library.read_music_muted())
        self.music_mute_action.triggered.connect(self.set_music_muted)
        self.objects_mute_action = self.options_menu.addAction(OBJECT_SOUNDS_MUTE_TEXT)
        self.objects_mute_action.setCheckable(True)
        self.objects_mute_action.setChecked(object_sounds.read_muted())
        self.objects_mute_action.triggered.connect(self.set_objects_muted)
        # The arm's stop on a hard hit: ticked is OFF (D-066, amended
        # 2026-11-11), and the tick is kept.
        self.contact_stop_off_action = self.options_menu.addAction(CONTACT_STOP_OFF_TEXT)
        self.contact_stop_off_action.setCheckable(True)
        self.contact_stop_off_action.setChecked(not contact_stop.read_stop_on())
        self.contact_stop_off_action.triggered.connect(self.set_contact_stop_off)
        # DOOR SENSOR OFF: ticked is OFF, like the line above, and kept.
        self.door_sensor_off_action = self.options_menu.addAction(DOOR_SENSOR_OFF_TEXT)
        self.door_sensor_off_action.setCheckable(True)
        self.door_sensor_off_action.setChecked(not door.read_sensor_on())
        self.door_sensor_off_action.triggered.connect(self.set_door_sensor_off)
        self.code_typing_action = self.options_menu.addAction(CODE_TYPING_TEXT)
        self.code_typing_action.setCheckable(True)
        self.code_typing_action.triggered.connect(self.set_code_typing)
        # The PIN that guards the grown-up actions above, and the station's
        # others (D-032). Changing it asks for it first.
        self.options_menu.addSeparator()
        self.pin_action = self.options_menu.addAction(CHANGE_PIN_TEXT)
        self.pin_action.triggered.connect(lambda: pin_dialog.change(self))
        self.options_button.setMenu(self.options_menu)
        self._mark_options()

        controls.addWidget(self.search_box, 1)
        controls.addWidget(self.sort_box)
        controls.addWidget(self.hidden_box)
        controls.addWidget(self.options_button)

        self.list_widget = QListWidget()
        self.list_widget.setObjectName('missionList')
        self.list_widget.setSelectionMode(QAbstractItemView.SingleSelection)
        # Children click once. Double-click as the only way in would lose them,
        # and Qt still delivers itemActivated for Return, so the keyboard works.
        self.list_widget.itemClicked.connect(self._on_item_chosen)
        self.list_widget.itemActivated.connect(self._on_item_chosen)
        self.list_widget.itemChanged.connect(self._on_item_checked)
        self.list_widget.currentRowChanged.connect(self._update_options)

        self.undo_label = QLabel()
        self.undo_label.setObjectName('missionUndoText')
        self.undo_button = QPushButton(UNDO_TEXT)
        self.undo_button.setObjectName('missionUndo')
        self.undo_button.clicked.connect(self.undo_delete)
        self.close_note_button = QPushButton(CLOSE_NOTE_TEXT)
        self.close_note_button.setObjectName('missionUndoClose')
        self.close_note_button.setToolTip(CLOSE_NOTE_TIP)
        self.close_note_button.setFocusPolicy(Qt.NoFocus)
        self.close_note_button.clicked.connect(self._hide_undo)

        self.undo_strip = QWidget()
        self.undo_strip.setObjectName('missionUndoStrip')
        undo_layout = QHBoxLayout(self.undo_strip)
        undo_layout.setContentsMargins(8, 4, 4, 4)
        undo_layout.setSpacing(8)
        undo_layout.addWidget(self.undo_label, 1)
        undo_layout.addWidget(self.undo_button)
        undo_layout.addWidget(self.close_note_button)
        self.undo_strip.setVisible(False)

        self.note_timer = QTimer(self)
        self.note_timer.setSingleShot(True)
        self.note_timer.timeout.connect(self._note_timed_out)

        self.status_label = QLabel()
        self.status_label.setObjectName('missionStatus')
        self.status_label.setAlignment(Qt.AlignCenter)
        self.status_label.setWordWrap(True)

        # BACK to the welcome page, bottom left, where BACK is on the
        # panel's other pages. Not in the search row: that row is what sets
        # the pane's narrowest width, and a button there widened it.
        self.back_button = QPushButton(BACK_TEXT)
        self.back_button.setObjectName('missionBackButton')
        self.back_button.clicked.connect(self.back_requested)
        back_row = QHBoxLayout()
        back_row.setContentsMargins(0, 0, 0, 0)
        back_row.addWidget(self.back_button)
        back_row.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.tab_bar)
        layout.addLayout(controls)
        layout.addWidget(self.list_widget, 1)
        layout.addWidget(self.undo_strip)
        layout.addWidget(self.status_label)
        layout.addLayout(back_row)

        self.fill_music_menu()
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
            self.premade = frozenset()
        else:
            try:
                library = self._store.load_all()
                self._missions, self._problems = library.missions, library.problems
            except OSError:
                self._missions, self._problems = (), ()
            self.premade = self._store.premade()
        self.refresh()

    def refresh(self) -> None:
        """Redraw from missions already in memory. No disk, so it is cheap."""
        previous = self.selected_mission
        self._shown = search.select(self._missions,
                                    query=self.search_box.text(),
                                    sort=self.sort_box.currentData(),
                                    include_hidden=self.hidden_box.isChecked(),
                                    group=self.group,
                                    premade=self.premade)

        self._populating = True
        try:
            self.list_widget.clear()
            for mission in self._shown:
                item = QListWidgetItem(mission_line(mission))
                item.setData(Qt.UserRole, mission.id)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if mission.visible else Qt.Unchecked)
                if mission.read_only:
                    item.setToolTip(
                        'Made by a newer station, so it cannot be changed here.')
                    item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)
                else:
                    item.setToolTip('Untick to hide this mission from the list.')
                self.list_widget.addItem(item)
        finally:
            self._populating = False

        self._restore_selection(previous)
        self._update_options()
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
            if not self._missions:
                parts.append(EMPTY_TEXT)
            elif not any(search.in_group(m, self.group, self.premade)
                         for m in self._missions):
                parts.append(NO_CUSTOM_TEXT if self.group == search.GROUP_CUSTOM
                             else NO_SIMULATION_TEXT)
            else:
                parts.append(NO_MATCH_TEXT)
        if self._problems:
            parts.append(f'{len(self._problems)} mission '
                         f'{"folder" if len(self._problems) == 1 else "folders"} '
                         f'could not be read.')
        self.status_label.setText('  '.join(parts))
        self.status_label.setVisible(bool(parts))

    # --- changing the library ---------------------------------------------

    def _mission_by_id(self, mission_id):
        for mission in self._shown:
            if mission.id == mission_id:
                return mission
        return None

    def _on_item_checked(self, item) -> None:
        """A row's tick box changed: hide or show that mission.

        Ignored while refresh() is filling the list - see `_populating`.
        Hiding is not destructive and needs no undo: the Hidden filter brings
        it straight back.
        """
        if self._populating or self._store is None:
            return
        mission = self._mission_by_id(item.data(Qt.UserRole))
        wanted = item.checkState() == Qt.Checked
        if mission is None or mission.visible == wanted:
            return
        try:
            self._store.set_visible(mission.id, wanted)
        except (OSError, MissionError):
            pass                       # reload below puts the tick box back
        self.reload()
        self.library_changed.emit()

    def delete_selected(self) -> None:
        """Move the selected mission to the trash, and offer UNDO.

        No confirmation box. The station has no modal dialogs (a thing to
        dismiss in front of a child is worse UX, and a modal is the one part
        of this widget a headless test could not drive), and a delete that can
        be undone is worth more than a confirmation clicked through by habit.
        `MissionStore.delete` is a rename into trash/, so nothing is destroyed.
        """
        mission = self.selected_mission
        if mission is None or self._store is None:
            return
        if not pin_dialog.require(self, 'delete this mission'):
            return
        try:
            trashed = self._store.delete(mission.id)
        except (OSError, MissionError):
            self._show_undo(None, DELETE_FAILED_TEMPLATE.format(name=mission.name))
            return
        self._last_deleted = (trashed, mission.name)
        self.reload()
        self._show_undo(self._last_deleted,
                        DELETED_TEMPLATE.format(name=mission.name))
        self.library_changed.emit()

    def undo_delete(self) -> None:
        """Put the last deleted mission back where it was."""
        if self._last_deleted is None or self._store is None:
            return
        trashed, name = self._last_deleted
        try:
            self._store.restore(trashed)
        except (OSError, MissionError):
            self._show_undo(None, UNDO_FAILED_TEXT)
            return
        self._last_deleted = None
        self.reload()
        self._hide_undo()
        self.library_changed.emit()

    def _show_undo(self, undoable, text: str) -> None:
        self.undo_label.setText(text)
        self.undo_button.setVisible(undoable is not None)
        self.undo_strip.setVisible(True)
        # Each new message gets its own full time, so one that replaces
        # another is never cut short by the old one's clock, and an UNDO
        # that replaces a plain message is not taken by its clock either.
        if undoable is None:
            self.note_timer.start(NOTE_SHOW_MS)
        else:
            self.note_timer.stop()

    def _hide_undo(self) -> None:
        self.note_timer.stop()
        self.undo_strip.setVisible(False)

    def _note_timed_out(self) -> None:
        if self.undo_strip.underMouse():
            self.note_timer.start(NOTE_HOVER_RECHECK_MS)
            return
        self._hide_undo()

    @property
    def undo_offered(self) -> bool:
        """Whether an UNDO a user could press is on screen."""
        return not self.undo_strip.isHidden() and not self.undo_button.isHidden()

    def _request_new(self) -> None:
        if pin_dialog.require(self, 'make a new mission'):
            self.new_requested.emit()

    def request_objects(self) -> None:
        if pin_dialog.require(self, 'change the objects and their tags'):
            self.objects_requested.emit()

    def open_manual(self) -> None:
        """The teachers' manual, behind the PIN: a browser is a way off the station."""
        if not pin_dialog.require(self, "open the teachers' manual"):
            return
        where = manual.open_manual()
        if where is None:
            self._show_undo(None, MANUAL_FAILED_TEXT)
        elif where == manual.ONLINE:
            self._show_undo(None, MANUAL_ONLINE_TEXT)
        else:
            self._show_undo(None, MANUAL_OPENED_TEXT)

    def _request_edit(self) -> None:
        mission = self.selected_mission
        if mission is not None and pin_dialog.require(self, 'edit this mission'):
            self.edit_requested.emit(mission)

    def _update_options(self) -> None:
        """Edit and delete only mean something with a mission picked.

        A read-only mission - one written by a newer station - can still be
        opened in the editor, which refuses to save it and says why. That is
        more use than a greyed-out menu item that explains nothing.
        """
        mission = self.selected_mission
        has_store = self._store is not None
        self.new_action.setEnabled(has_store)
        self.edit_action.setEnabled(mission is not None and has_store)
        self.delete_action.setEnabled(
            mission is not None and has_store
            and not getattr(mission, 'read_only', False))

    # --- music between missions (D-033) -----------------------------------

    def _music_root(self):
        """The data folder whose music/ holds the songs: the store's own."""
        return self._store.root if self._store is not None else None

    def _mark_options(self) -> None:
        """A window on each line that opens one, a switch on each that turns on or off.

        The icon is shown whatever the desktop says about icons in menus
        (setIconVisibleInMenu), as the menu is the only place it says so,
        and 24 px across, not a menu's 16 (MenuIconStyle, parented to the
        menu so it lives as long as the menu does).
        """
        self._menu_style = MenuIconStyle()
        self._menu_style.setParent(self.options_menu)
        self.options_menu.setStyle(self._menu_style)
        window, switch = opens_window_icon(), switch_icon()
        for action in self.options_menu.actions():
            if action.isSeparator() or action.menu() is not None:
                continue
            if action.isCheckable():
                action.setIcon(switch)
            elif action.text().endswith('...'):
                action.setIcon(window)
            else:
                continue
            action.setIconVisibleInMenu(True)

    def fill_music_menu(self) -> None:
        """No music, then each song in the folder A to Z, the chosen one ticked."""
        self.music_menu.clear()
        group = QActionGroup(self.music_menu)
        group.setExclusive(True)
        found = library.songs(self._music_root())
        chosen = library.read_idle_choice()
        if chosen not in [path.name for path in found]:
            chosen = None

        def add(text, name):
            action = self.music_menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(name == chosen)
            action.setActionGroup(group)
            action.triggered.connect(lambda _=False: self.choose_idle_song(name))
            return action
        add(NO_MUSIC_TEXT, None)
        for path in found:
            add(song_title(path), path.name)

        self.music_menu.addSeparator()
        self.add_song_action = self.music_menu.addAction(ADD_SONG_TEXT)
        self.add_song_action.triggered.connect(self.add_idle_song)
        folder = str(library.music_dir(self._music_root()))
        home = str(Path.home())
        if folder.startswith(home + '/'):
            folder = '~' + folder[len(home):]
        where = self.music_menu.addAction(SONGS_FOLDER_TEMPLATE.format(folder=folder))
        where.setEnabled(False)

    def choose_idle_song(self, name) -> None:
        """Play `name`, a file in the music folder, between missions; None for none."""
        if not pin_dialog.require(self, 'change the music between missions'):
            self.fill_music_menu()       # the tick goes back where it was
            return
        try:
            library.save_idle_choice(name)
        except (OSError, ValueError) as error:
            self._show_undo(None, str(error))
            return
        self._show_undo(None, IDLE_CHOSEN_TEMPLATE.format(title=song_title(name))
                        if name else IDLE_NONE_TEXT)
        self.fill_music_menu()
        self.idle_music_changed.emit()

    def add_idle_song(self) -> None:
        """Copy a song into the music folder and play it between missions."""
        if not pin_dialog.require(self, 'add music'):
            return
        chosen = self.pick_music(self)
        if not chosen:
            return
        try:
            added = library.add_song(chosen, self._music_root())
            library.save_idle_choice(added.name)
        except (library.SongError, OSError) as error:
            self._show_undo(None, str(error))
            return
        self._show_undo(None, IDLE_CHOSEN_TEMPLATE.format(title=song_title(added)))
        self.fill_music_menu()
        self.idle_music_changed.emit()

    # --- lighting between missions (D-030, 2026-10-30) ----------------------

    def set_light_strips(self, strips, can_test: bool) -> None:
        """This station's strips as (id, label), from lights.toml, and whether
        TEST LIGHTS can show anything (the lights node needs ROS)."""
        self._light_strips = tuple(strips)
        self._can_test_lights = bool(can_test)

    def choose_idle_lighting(self) -> None:
        """Set the lighting between missions, in a window like the editor's section."""
        if not pin_dialog.require(self, 'change the lighting between missions'):
            return
        dialog = lighting_editor.IdleLightingDialog(
            self._light_strips, self._can_test_lights, idle_lights.read_idle_lighting(),
            self.window())
        dialog.test_requested.connect(self.idle_lighting_test_requested.emit)
        if self.run_lighting_dialog(dialog):
            chosen = dialog.value()
            try:
                idle_lights.save_idle_lighting(chosen)
            except OSError as error:
                self._show_undo(None, IDLE_LIGHTING_FAILED_TEMPLATE.format(
                    error=error.strerror or error))
            else:
                self._show_undo(None, IDLE_LIGHTING_SAVED_TEXT if chosen is not None
                                else IDLE_LIGHTING_NONE_TEXT)
        dialog.deleteLater()
        # After CANCEL too: the room goes back to what is saved, so a TEST
        # LIGHTS in the window does not outlast it.
        self.idle_lighting_changed.emit()

    # --- Lunar Lander's high scores (D-034) --------------------------------

    def lander_board(self):
        """The game's board, in the same data folder as the missions."""
        return LanderBoard(self._store.root if self._store is not None else None)

    def set_music_muted(self, muted: bool) -> None:
        """Mute every song, or let them play (D-033, amended 2026-11-18). Asks for the PIN."""
        muted = bool(muted)
        if not pin_dialog.require(self, 'change the background music'):
            self.music_mute_action.setChecked(not muted)         # the tick goes back
            return
        try:
            library.save_music_muted(muted)
        except OSError as error:
            self.music_mute_action.setChecked(not muted)
            self._show_undo(None, MUSIC_MUTE_FAILED_TEMPLATE.format(error=error.strerror))
            return
        self.music_mute_action.setChecked(muted)
        self._show_undo(None, MUSIC_MUTED_TEXT if muted else MUSIC_ON_TEXT)
        self.music_muted_changed.emit(muted)

    def set_objects_muted(self, muted: bool) -> None:
        """Mute every object's sound, or let them play (D-062). Asks for the PIN."""
        muted = bool(muted)
        if not pin_dialog.require(self, "change the objects' sounds"):
            self.objects_mute_action.setChecked(not muted)       # the tick goes back
            return
        try:
            object_sounds.save_muted(muted)
        except OSError as error:
            self.objects_mute_action.setChecked(not muted)
            self._show_undo(None, OBJECT_SOUNDS_FAILED_TEMPLATE.format(error=error.strerror))
            return
        self.objects_mute_action.setChecked(muted)
        self._show_undo(None, OBJECT_SOUNDS_MUTED_TEXT if muted else OBJECT_SOUNDS_ON_TEXT)
        self.objects_muted_changed.emit(muted)

    def set_contact_stop_off(self, off: bool) -> None:
        """Switch the arm's stop on a hard hit off, or back on. Asks for the PIN."""
        off = bool(off)
        if not pin_dialog.require(self, "change the arm's stop on a hard hit"):
            self.contact_stop_off_action.setChecked(not off)     # the tick goes back
            return
        try:
            contact_stop.save_stop_on(not off)
        except OSError as error:
            self.contact_stop_off_action.setChecked(not off)
            self._show_undo(None, CONTACT_STOP_FAILED_TEMPLATE.format(error=error.strerror))
            return
        self.contact_stop_off_action.setChecked(off)
        self._show_undo(None, CONTACT_STOP_OFF_DONE_TEXT if off else CONTACT_STOP_ON_DONE_TEXT)
        self.contact_stop_changed.emit(not off)

    def set_door_sensor_off(self, off: bool) -> None:
        """Let the real arm move with the door open, or not. Asks for the PIN."""
        off = bool(off)
        if not pin_dialog.require(self, "change the arm's stop when the door is open"):
            self.door_sensor_off_action.setChecked(not off)     # the tick goes back
            return
        try:
            door.save_sensor_on(not off)
        except OSError as error:
            self.door_sensor_off_action.setChecked(not off)
            self._show_undo(None, DOOR_SENSOR_FAILED_TEMPLATE.format(error=error.strerror))
            return
        self.door_sensor_off_action.setChecked(off)
        self._show_undo(None, DOOR_SENSOR_OFF_DONE_TEXT if off else DOOR_SENSOR_ON_DONE_TEXT)
        self.door_stop_changed.emit(not off)

    def set_code_typing(self, on: bool) -> None:
        """
        Let block code say typed words, or only its phrases (D-068).

        Switching on asks for the PIN; back to phrases only does not, as
        it only makes the station safer. Nothing is saved.
        """
        on = bool(on)
        if on and not pin_dialog.require(self, 'let block code say typed words'):
            self.code_typing_action.setChecked(False)     # the tick goes back
            return
        self.code_typing_action.setChecked(on)
        self._show_undo(None, CODE_TYPING_ON_TEXT if on else CODE_TYPING_OFF_TEXT)
        self.code_typing_changed.emit(on)

    def clear_lander_scores(self) -> None:
        if not pin_dialog.require(self, 'clear the Exploration Descent high scores'):
            return
        try:
            self.lander_board().clear()
        except OSError:
            self._show_undo(None, SCORES_NOT_CLEARED_TEXT)
            return
        self._show_undo(None, SCORES_CLEARED_TEXT)

    # --- selection --------------------------------------------------------

    @property
    def group(self) -> str:
        """The tab showing, one of search.GROUPS."""
        return self.tab_bar.tabData(self.tab_bar.currentIndex()) or search.GROUP_ALL

    def set_group(self, group: str) -> None:
        """Show `group`'s tab, which redraws the list."""
        self.tab_bar.setCurrentIndex(list(search.GROUPS).index(group))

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
