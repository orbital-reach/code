"""The MISSION panel: choosing a mission, then flying it.

Six pages in a stack - welcome, select, briefing, step, complete, edit - and
the rules for moving between them. `WelcomePage` owns the first, `MissionView`
the second and `MissionEditor` the last; this file owns the three in the
middle and all the navigation.

**The station opens on the welcome page**, the ORBITAL REACH logo
(2026-10-15). CHOOSE A MISSION leads to the list and BACK on the list leads
back to it. Neither is a mission opening or closing, so neither emits a
signal: the lights and the music between missions are the same on both.

**Advancing a step is a method, not a button handler.** `next_step()` and
`previous_step()` are public and take no arguments, because the contract
reserves `/joy` button 4 for exactly this (station-contracts.md section 2) and
assisted mode will eventually drive the same flow from the joystick. A child
using the touchscreen and a child using the controller have to end up in the
same place, so there is one implementation and the buttons are just one caller.

The three signals - `mission_started`, `step_changed`, `mission_completed` -
exist for the same reason. `/station/mission_event` is a P5 stub, and when it
lands it subscribes here rather than reaching inside the widgets.

Nothing here is modal, and no page can dead-end: every page has a way back,
including the completion page, or a child who finishes a mission is stuck
looking at a picture. The one dialog in the station is the editor's file
picker, and it is injected rather than imported - see `mission_editor`.

Opening the editor clears the mission being flown, which is what makes
`next_step()` safely inert on the edit page: a teacher typing a step's text
cannot be pushed into a briefing by someone leaning on the controller.

**LISTEN reads the page aloud (D-033).** Each flying page has one; it asks
the sound node through `speak_requested`, and is drawn from the node's
answer (`set_sound_state`): hidden while there is no voice, STOP while it
reads. Leaving a page stops the reading, so a child who presses NEXT halfway
through hears the new page's words or none, never the old page's.

**A finished mission calls the teacher (D-034).** `attention_changed` goes
true when MISSION ACCOMPLISHED comes up and false when it is left, and the
station publishes it as `/station/attention` for a teacher's light. Where the
mission's editor ticked it, the page also offers PLAY LUNAR LANDER for the
wait: `game_requested` asks the station to open the game's window, and
leaving the page closes it again (station_app).
"""

from PyQt5.QtCore import QSize, Qt, pyqtSignal
from PyQt5.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                             QScrollArea, QSizePolicy, QStackedWidget,
                             QVBoxLayout, QWidget)

from arm_station.missions import search
from arm_station.sound import state as sound_state
from arm_station.sound.director import page_words
from arm_station.ui.icons import ICON_SIZE, speaker_icon, stop_icon
from arm_station.ui.mission_editor import MissionEditor
from arm_station.ui.mission_view import MissionView
from arm_station.ui.pictures import PictureLabel
from arm_station.ui.welcome_page import WELCOME_TITLE, WelcomePage

PAGE_WELCOME = 0
PAGE_SELECT = 1
PAGE_BRIEFING = 2
PAGE_STEP = 3
PAGE_COMPLETE = 4
PAGE_EDIT = 5

PANEL_TITLE = 'MISSION'
COMPLETE_HEADLINE = 'MISSION ACCOMPLISHED'
COMPLETE_TITLE = 'WELL DONE'

START_TEXT = 'START MISSION'
NEXT_TEXT = 'NEXT'
FINISH_TEXT = 'FINISH'
BACK_TEXT = 'BACK'
DONE_TEXT = 'CHOOSE ANOTHER MISSION'
GAME_TEXT = 'PLAY EXPLORATION DESCENT'
LISTEN_TEXT = 'LISTEN'
STOP_LISTENING_TEXT = 'STOP'

NO_PICTURE_TEXT = ''

# How tall a mission's picture is drawn inside the scrolling page. It needs a
# definite height or it would either collapse to nothing or stretch to fill
# whatever is left - and it is the thing that scrolls away first, so it has to
# be a real size rather than "whatever is spare".
PICTURE_HEIGHT = 260

SPEAK_BUTTON_WIDTH = 128


def step_counter(index: int, total: int) -> str:
    """`STEP 2 OF 4`, one-based, because nobody counts steps from zero."""
    return f'STEP {index + 1} OF {total}'


class _FlowPage(QWidget):
    """A scrolling page of picture and words, with the buttons pinned below.

    **The whole page scrolls, not just the text.** A long briefing pushes the
    picture up and out of view, which is what reading it should do - the
    picture is context for the first sentence, not a header that has to stay.

    **The buttons do not scroll.** They sit outside the scroll area, always in
    the same place. A child who has read to the bottom must not then have to
    find NEXT, and a child who has not read at all must still be able to press
    it. Those are different people and the buttons have to work for both.

    The same shape serves all three flying pages, which is also what keeps the
    picture the same size from one step to the next so the panel does not jump
    as a child steps through a mission.

    **No picture, no box.** A page whose mission has no picture for it - none
    chosen, or one that would not load - hides the picture altogether, and
    its words move up into the space. An empty frame reads as something
    broken (asked for 2026-10-15).
    """

    def __init__(self, parent=None):
        super().__init__(parent)

        self.picture = PictureLabel(NO_PICTURE_TEXT)
        self.picture.setMinimumHeight(PICTURE_HEIGHT)
        self.picture.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self.heading = QLabel()
        self.heading.setObjectName('missionHeading')
        self.heading.setAlignment(Qt.AlignCenter)
        self.heading.setWordWrap(True)

        self.body = QLabel()
        self.body.setObjectName('missionBody')
        self.body.setWordWrap(True)
        self.body.setAlignment(Qt.AlignCenter)
        # Top-aligned inside its own space: text that centred vertically
        # would drift as a step's wording got longer or shorter.
        self.body.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

        self.page = QWidget()
        page_layout = QVBoxLayout(self.page)
        page_layout.setContentsMargins(2, 2, 2, 2)
        page_layout.setSpacing(8)
        page_layout.addWidget(self.picture)
        page_layout.addWidget(self.heading)
        page_layout.addWidget(self.body)
        page_layout.addStretch(1)

        self.scroll = QScrollArea()
        self.scroll.setObjectName('missionPageScroll')
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidget(self.page)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.buttons = QHBoxLayout()
        self.buttons.setContentsMargins(0, 0, 0, 0)
        self.buttons.setSpacing(8)

        # LISTEN, first in the row and no wider than it needs: the buttons
        # that move between pages keep the rest. Hidden until the sound node
        # says there is a voice to read with (D-033).
        self.speak_button = QPushButton(LISTEN_TEXT)
        self.speak_button.setObjectName('missionSpeakButton')
        self.speak_button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.speak_button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        # LISTEN's own width, measured in the theme: STOP is narrower, and
        # without this BACK would jump sideways each time it changed.
        self.speak_button.setMinimumWidth(SPEAK_BUTTON_WIDTH)
        self.buttons.addWidget(self.speak_button)
        self.show_voice(available=False, speaking=False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.scroll, 1)
        layout.addLayout(self.buttons)

    def show_picture(self, path) -> None:
        """Show the picture at `path`, or no picture box at all."""
        self.picture.set_path(path)
        self.picture.setVisible(self.picture.has_picture)

    def set_body(self, text: str) -> None:
        """Show `text`, and put the page back at the top.

        Scrolling to the top matters on every page change: arriving at step 3
        already scrolled to where step 2 was left would hide the picture the
        new step just supplied.
        """
        self.body.setText(text)
        self.scroll.verticalScrollBar().setValue(0)

    def words(self) -> str:
        """What LISTEN reads: the page's heading, then its words."""
        return page_words(self.heading.text(), self.body.text())

    def show_voice(self, available: bool, speaking: bool) -> None:
        """Draw LISTEN from the sound node's state: hidden, LISTEN or STOP."""
        self.speak_button.setVisible(available)
        self.speak_button.setText(STOP_LISTENING_TEXT if speaking else LISTEN_TEXT)
        self.speak_button.setIcon(stop_icon() if speaking else speaker_icon())

    @property
    def scrolls(self) -> bool:
        """Whether this page is taller than the space it has."""
        bar = self.scroll.verticalScrollBar()
        return bar.maximum() > bar.minimum()

    @property
    def scroll_position(self) -> int:
        return self.scroll.verticalScrollBar().value()

    def add_button(self, text: str, name: str = 'missionButton') -> QPushButton:
        button = QPushButton(text)
        button.setObjectName(name)
        self.buttons.addWidget(button)
        return button


class MissionPanel(QFrame):
    """The whole MISSION panel: the select list plus the flow through one."""

    mission_started = pyqtSignal(object)
    step_changed = pyqtSignal(int)
    mission_completed = pyqtSignal(object)
    # Back on the mission list, by any route: BACK, DONE, or leaving the
    # editor. The room's lighting goes back to dim white on it (D-030).
    mission_closed = pyqtSignal()
    # LISTEN and STOP (D-033): the words to read, and stop reading them.
    speak_requested = pyqtSignal(str)
    stop_speaking_requested = pyqtSignal()
    # The teacher is wanted: true on MISSION ACCOMPLISHED, false once it is
    # left. Emitted only when it changes (D-034).
    attention_changed = pyqtSignal(bool)
    # PLAY LUNAR LANDER, on a finished mission that offers it (D-034).
    game_requested = pyqtSignal()

    def __init__(self, store=None, parent=None):
        super().__init__(parent)
        self.setObjectName('panel')

        self._store = store
        self._mission = None
        self._step = 0
        # The sound node's last word (sound/state.py), and whether LISTEN was
        # pressed since it last finished: until the node says SPEAKING, only
        # this knows a page may be being read when the page changes.
        self._sound_state = sound_state.NO_VOICE
        self._asked_to_speak = False
        self._attention = False

        self.title_label = QLabel(PANEL_TITLE)
        self.title_label.setObjectName('panelTitle')

        self.welcome_page = WelcomePage()
        self.welcome_page.choose_requested.connect(self.show_missions)

        self.select_view = MissionView(store)
        self.select_view.mission_chosen.connect(self.start_mission)
        self.select_view.new_requested.connect(self.create_mission)
        self.select_view.edit_requested.connect(self.edit_mission)
        self.select_view.back_requested.connect(self.show_welcome)

        self.editor = MissionEditor(store)
        self.editor.saved.connect(self._on_saved)
        self.editor.cancelled.connect(self.back_to_select)

        self.briefing_page = _FlowPage()
        self.briefing_back = self.briefing_page.add_button(BACK_TEXT, 'missionBackButton')
        self.briefing_back.clicked.connect(self.back_to_select)
        self.start_button = self.briefing_page.add_button(START_TEXT, 'missionGoButton')
        self.start_button.clicked.connect(self.next_step)

        self.step_page = _FlowPage()
        self.step_back = self.step_page.add_button(BACK_TEXT, 'missionBackButton')
        self.step_back.clicked.connect(self.previous_step)
        self.next_button = self.step_page.add_button(NEXT_TEXT, 'missionGoButton')
        self.next_button.clicked.connect(self.next_step)

        self.complete_page = _FlowPage()
        self.game_button = self.complete_page.add_button(GAME_TEXT, 'missionGameButton')
        self.game_button.clicked.connect(self.game_requested)
        self.game_button.setVisible(False)
        self.done_button = self.complete_page.add_button(DONE_TEXT, 'missionGoButton')
        self.done_button.clicked.connect(self.back_to_select)

        self.flow_pages = (self.briefing_page, self.step_page, self.complete_page)
        for page in self.flow_pages:
            page.speak_button.clicked.connect(
                lambda _=False, page=page: self._on_speak_clicked(page))

        self.stack = QStackedWidget()
        for page in (self.welcome_page, self.select_view, self.briefing_page,
                     self.step_page, self.complete_page, self.editor):
            self.stack.addWidget(page)

        # The title row's right-hand end is a corner for things that are not
        # a mission's: the station's SHUT DOWN (D-025), which OpsView puts
        # there, and BLOCK CODE (D-050) beside it, which station_app does.
        # Outside the stack, so they stay put on every page.
        self._header = QHBoxLayout()
        self._header.setContentsMargins(0, 0, 0, 0)
        self._header.setSpacing(6)
        self._header.addWidget(self.title_label, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 8)
        layout.setSpacing(6)
        layout.addLayout(self._header)
        layout.addWidget(self.stack, 1)

        self.show_welcome()

    def set_corner(self, widget) -> None:
        """Put `widget` at the right-hand end of the title row."""
        self._header.addWidget(widget)

    def add_beside_corner(self, widget) -> None:
        """Put `widget` in the title row just left of the corner's, which
        keeps its end of the row."""
        self._header.insertWidget(self._header.indexOf(self.title_label) + 1, widget)

    # --- where we are -----------------------------------------------------

    @property
    def page(self) -> int:
        return self.stack.currentIndex()

    @property
    def mission(self):
        """The mission being flown, or None on the welcome and select pages."""
        return self._mission

    @property
    def step_index(self) -> int:
        """Which step is showing. Meaningless unless page is PAGE_STEP."""
        return self._step

    # --- navigation -------------------------------------------------------

    def show_welcome(self) -> None:
        """The logo page. From inside a mission, it leaves it as BACK does."""
        if self.page not in (PAGE_WELCOME, PAGE_SELECT):
            self.back_to_select()
        self.title_label.setText(WELCOME_TITLE)
        self.stack.setCurrentIndex(PAGE_WELCOME)

    def show_missions(self) -> None:
        """CHOOSE A MISSION: the list, reloaded, as leaving a mission does.

        From inside a mission it is `back_to_select`, so it is safe anywhere.
        """
        if self.page not in (PAGE_WELCOME, PAGE_SELECT):
            self.back_to_select()
            return
        self.title_label.setText(PANEL_TITLE)
        self.select_view.reload()
        self.stack.setCurrentIndex(PAGE_SELECT)

    def start_mission(self, mission) -> None:
        """Show `mission`'s briefing. The only way in."""
        self._stop_reading()
        self._mission = mission
        self._step = 0
        self.title_label.setText(mission.name.upper())
        self._render_briefing()
        self.stack.setCurrentIndex(PAGE_BRIEFING)
        self.mission_started.emit(mission)

    def next_step(self) -> None:
        """Briefing -> step 1 -> ... -> complete. Safe to call on any page.

        Doing nothing on the welcome, select and complete pages matters: this
        is what `/joy` button 4 will call, and a child leaning on the
        controller while choosing a mission must not fall into one.
        """
        if self._mission is None or self.page in (PAGE_WELCOME, PAGE_SELECT,
                                                  PAGE_COMPLETE):
            return
        if self.page == PAGE_BRIEFING:
            self._show_step(0)
            return
        if self._step + 1 < len(self._mission.steps):
            self._show_step(self._step + 1)
        else:
            self._complete()

    def previous_step(self) -> None:
        """Step N -> step N-1, and step 1 -> the briefing."""
        if self._mission is None or self.page != PAGE_STEP:
            return
        if self._step == 0:
            self._stop_reading()
            self.stack.setCurrentIndex(PAGE_BRIEFING)
        else:
            self._show_step(self._step - 1)

    def back_to_select(self) -> None:
        """Leave the mission. Reloads, so an edit made elsewhere shows up."""
        self._stop_reading()
        self._mission = None
        self._step = 0
        self.title_label.setText(PANEL_TITLE)
        self.select_view.reload()
        self.stack.setCurrentIndex(PAGE_SELECT)
        self._set_attention(False)
        self.mission_closed.emit()

    # --- authoring --------------------------------------------------------

    def create_mission(self) -> None:
        self._open_editor(None)

    def edit_mission(self, mission) -> None:
        self._open_editor(mission)

    def _open_editor(self, mission) -> None:
        self._stop_reading()
        self._mission = None
        self.editor.load(mission)
        self.title_label.setText(self.editor.title)
        self.stack.setCurrentIndex(PAGE_EDIT)

    def _on_saved(self, mission) -> None:
        """Back to the list, with the saved mission picked out in it.

        A mission made in Options has no scene, so the simulation tab would
        not list it: the list turns to All missions to show it. The custom
        tab lists it, and stays.
        """
        self.back_to_select()
        if not search.in_group(mission, self.select_view.group,
                               self.select_view.premade):
            self.select_view.set_group(search.GROUP_ALL)
        for row, shown in enumerate(self.select_view.missions_shown):
            if shown.id == mission.id:
                self.select_view.select_row(row)
                return

    # --- drawing ----------------------------------------------------------

    def _image_path(self, relative):
        """Absolute path of one of this mission's pictures, or None.

        None whenever anything is missing rather than raising: a mission that
        arrived on a USB stick without its pictures still has to be flyable,
        and PictureLabel already draws nothing gracefully.
        """
        if self._store is None or self._mission is None or not relative:
            return None
        return self._store.image_file(self._mission, relative)

    def _render_briefing(self) -> None:
        self.briefing_page.show_picture(
            self._image_path(self._mission.briefing_image))
        self.briefing_page.heading.setText(self._mission.name)
        self.briefing_page.set_body(self._mission.briefing_text)

    def _show_step(self, index: int) -> None:
        self._stop_reading()
        step = self._mission.steps[index]
        self._step = index
        self.step_page.show_picture(
            self._image_path(step.images[0] if step.images else None))
        self.step_page.heading.setText(
            step_counter(index, len(self._mission.steps)))
        self.step_page.set_body(step.text)
        # The last step says FINISH, so nobody is surprised by the end.
        last = index + 1 >= len(self._mission.steps)
        self.next_button.setText(FINISH_TEXT if last else NEXT_TEXT)
        self.stack.setCurrentIndex(PAGE_STEP)
        self.step_changed.emit(index)

    def _complete(self) -> None:
        self._stop_reading()
        self.complete_page.show_picture(
            self._image_path(self._mission.complete_image))
        self.complete_page.heading.setText(COMPLETE_HEADLINE)
        self.complete_page.set_body(self._mission.name)
        self.title_label.setText(COMPLETE_TITLE)
        self.game_button.setVisible(bool(getattr(self._mission, 'lander_game', False)))
        self.stack.setCurrentIndex(PAGE_COMPLETE)
        self._set_attention(True)
        self.mission_completed.emit(self._mission)

    # --- calling the teacher (D-034) --------------------------------------

    @property
    def wants_attention(self) -> bool:
        """Whether this panel is asking for the teacher now."""
        return self._attention

    def _set_attention(self, on: bool) -> None:
        if on != self._attention:
            self._attention = on
            self.attention_changed.emit(on)

    # --- reading aloud (D-033) --------------------------------------------

    def set_sound_state(self, code: str) -> None:
        """The sound node's state, a sound/state.py code: draws every LISTEN."""
        if code not in sound_state.STATES:
            code = sound_state.NO_VOICE
        if code != sound_state.SPEAKING and self._sound_state == sound_state.SPEAKING:
            self._asked_to_speak = False
        self._sound_state = code
        for page in self.flow_pages:
            page.show_voice(available=code in sound_state.VOICE_STATES,
                            speaking=code == sound_state.SPEAKING)

    @property
    def speaking(self) -> bool:
        """Whether the sound node says it is reading a page now."""
        return self._sound_state == sound_state.SPEAKING

    def _on_speak_clicked(self, page) -> None:
        if self.speaking:
            self._stop_reading()
            return
        self._asked_to_speak = True
        self.speak_requested.emit(page.words())

    def _stop_reading(self) -> None:
        """STOP, or a page left: whatever is being read stops."""
        if self._asked_to_speak or self.speaking:
            self._asked_to_speak = False
            self.stop_speaking_requested.emit()

    # --- passthrough ------------------------------------------------------

    def reload(self) -> None:
        self.select_view.reload()

    def set_store(self, store) -> None:
        self._store = store
        self.select_view.set_store(store)
        self.editor._store = store
