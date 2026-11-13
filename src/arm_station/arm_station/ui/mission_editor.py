"""Making and changing a mission: the only page in the station a grown-up uses.

Everything else is built for a seven-year-old. This is a form, and it is the
one place the station takes typing seriously.

**The file picker is injected, not imported.** `pick_file` is a plain callable
defaulting to `QFileDialog.getOpenFileName`. A modal dialog is the one thing a
headless test cannot drive, and nearly everything here has to be provable with
no display, so tests hand in a function that returns a path. That also keeps
the single modal in the whole station at arm's length from the logic.

**Pictures are shrunk when they are chosen, not when the mission is saved.**
A teacher's picture is usually a phone photo of several megabytes;
`pictures.import_picture` puts a bounded copy in this editor's scratch
directory straight away, so nothing large is ever held in memory and a mission
folder never grows past what a USB stick should carry. Nothing reaches the
mission directory until Save, and `MissionStore.save` puts it there in one
atomic swap.

**Validation is inline and lists every problem at once.** `model.validate`
already returns them all, and a teacher fixing a form should not have to save
four times to find four mistakes. No dialog, same reason as everywhere else.

**Music is copied whole, not shrunk** (D-033): there is nothing to re-encode
it with here, and the GUI never plays it - the sound node does. It is checked
on the way in (`sound/library.check_song`) and staged like a picture, under
the name the teacher's file had, so the mission folder says what it is.
A mission has two such slots: its background music, and a song for the
finished page that takes over at MISSION ACCOMPLISHED (amended 2026-11-11).

**Lunar Lander is a tick box** (D-034): ticked, the finished page offers
PLAY LUNAR LANDER for the wait for the teacher. Off for a new mission, so a
mission only offers a game when someone chose that it should.
"""

from pathlib import Path
import shutil
import tempfile
import uuid

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel,
                             QLineEdit, QPlainTextEdit, QPushButton,
                             QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from arm_station.assist import waypoints as wp
from arm_station.missions import model
from arm_station.sound import library
from arm_station.ui.lighting_editor import LightingEditor
from arm_station.ui.mission_waypoints import MissionWaypoints
from arm_station.ui.pictures import PictureError, import_picture

NEW_TITLE = 'NEW MISSION'
EDIT_TITLE = 'EDIT MISSION'

SAVE_TEXT = 'SAVE'
CANCEL_TEXT = 'CANCEL'
ADD_STEP_TEXT = 'Add a step'
REMOVE_STEP_TEXT = 'Remove'
CHOOSE_PICTURE_TEXT = 'Choose a picture'
CHANGE_PICTURE_TEXT = 'Change picture'
CLEAR_PICTURE_TEXT = 'Remove picture'
CHOOSE_MUSIC_TEXT = 'Choose music'
CHANGE_MUSIC_TEXT = 'Change music'
CLEAR_MUSIC_TEXT = 'Remove music'

NAME_LABEL = 'Mission name'
DIFFICULTY_LABEL = 'How hard is it?'
BRIEFING_LABEL = 'What is this mission about?'
BRIEFING_PICTURE_LABEL = 'Picture shown with the briefing'
STEPS_LABEL = 'Steps'
COMPLETE_LABEL = 'Picture shown when the mission is finished'
MUSIC_LABEL = 'Background music, played over and over while this mission is open'
COMPLETE_MUSIC_LABEL = ('Music for the finished page, played over and over from '
                        'MISSION ACCOMPLISHED until the students choose another '
                        'mission. With none, the background music carries on')
LANDER_LABEL = ('Offer Exploration Descent on the finished page, for students '
                'waiting for the teacher')

PICTURE_FILTER = 'Pictures (*.png *.jpg *.jpeg *.gif *.bmp)'

READ_ONLY_TEXT = ('This mission was made by a newer station. It can be read '
                  'here but not changed.')

# Where a chosen picture is shrunk to before Save. One per editor, cleaned up
# with it, and never inside the mission directory.
SCRATCH_PREFIX = 'arm_station_editor_'


def _ask_for_a_picture(parent):
    """The real file picker. Replaced wholesale in tests - see the module docstring.

    Qt's own dialog, on the top-level window, never GNOME's native one: that
    attaches itself to whichever inner panel asked, GNOME then stacks it
    BEHIND the station, and the station waits on a dialog nobody can see.
    It happened with the colour picker on 2026-10-12 (lighting_editor.py).
    """
    path, _ = QFileDialog.getOpenFileName(
        parent.window() if parent is not None else None, 'Choose a picture',
        str(Path.home()), PICTURE_FILTER, options=QFileDialog.DontUseNativeDialog)
    return path or None


def ask_for_music(parent):
    """The real picker for a song: Qt's own dialog, for the reason above."""
    path, _ = QFileDialog.getOpenFileName(
        parent.window() if parent is not None else None, 'Choose music',
        str(Path.home()), library.FILE_FILTER, options=QFileDialog.DontUseNativeDialog)
    return path or None


class PictureField(QWidget):
    """A button that owns one picture slot: choose it, change it, clear it.

    Holds either a relative path already inside the mission, or a file staged
    in the editor's scratch directory, and knows which. The editor reads both
    at Save. The mission's two music slots, its own and the finished
    page's, are ones too, with their own words.
    """

    changed = pyqtSignal()

    def __init__(self, label: str, parent=None, choose_text=CHOOSE_PICTURE_TEXT,
                 change_text=CHANGE_PICTURE_TEXT, clear_text=CLEAR_PICTURE_TEXT):
        super().__init__(parent)

        self.relative = None       # already in the mission directory
        self.staged = None         # a shrunk file waiting for Save
        self._choose_text = choose_text
        self._change_text = change_text

        self.caption = QLabel(label)
        self.caption.setObjectName('editorCaption')
        self.caption.setWordWrap(True)

        self.choose_button = QPushButton(choose_text)
        self.choose_button.setObjectName('editorPictureButton')
        self.clear_button = QPushButton(clear_text)
        self.clear_button.setObjectName('editorClearButton')
        self.clear_button.clicked.connect(self.clear)

        self.name_label = QLabel()
        self.name_label.setObjectName('editorPictureName')
        self.name_label.setWordWrap(True)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(self.choose_button)
        row.addWidget(self.clear_button)
        row.addWidget(self.name_label, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        layout.addWidget(self.caption)
        layout.addLayout(row)
        self._render()

    @property
    def has_picture(self) -> bool:
        return self.relative is not None or self.staged is not None

    def set_relative(self, relative) -> None:
        self.relative = relative
        self.staged = None
        self._render()

    def stage(self, path) -> None:
        self.staged = Path(path)
        self._render()
        self.changed.emit()

    def clear(self) -> None:
        self.relative = None
        self.staged = None
        self._render()
        self.changed.emit()

    def _render(self) -> None:
        if self.staged is not None:
            shown = self.staged.name
        elif self.relative is not None:
            shown = Path(self.relative).name
        else:
            shown = ''
        self.name_label.setText(shown)
        self.choose_button.setText(
            self._change_text if self.has_picture else self._choose_text)
        self.clear_button.setVisible(self.has_picture)


class StepRow(QWidget):
    """One step: what it says, and optionally a picture."""

    removed = pyqtSignal(object)

    def __init__(self, number: int, parent=None):
        super().__init__(parent)
        self.setObjectName('editorStep')

        self.heading = QLabel()
        self.heading.setObjectName('editorStepHeading')
        self.set_number(number)

        self.remove_button = QPushButton(REMOVE_STEP_TEXT)
        self.remove_button.setObjectName('editorClearButton')
        self.remove_button.clicked.connect(lambda: self.removed.emit(self))

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.addWidget(self.heading)
        header.addStretch(1)
        header.addWidget(self.remove_button)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setObjectName('editorText')
        self.text_edit.setPlaceholderText('Tell the pilot what to do...')
        self.text_edit.setFixedHeight(64)

        self.picture = PictureField('')
        self.picture.caption.setVisible(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(4)
        layout.addLayout(header)
        layout.addWidget(self.text_edit)
        layout.addWidget(self.picture)

    def set_number(self, number: int) -> None:
        self.heading.setText(f'STEP {number}')

    @property
    def text(self) -> str:
        return self.text_edit.toPlainText().strip()


class MissionEditor(QWidget):
    """Create or change one mission. A page inside `MissionPanel`'s stack."""

    saved = pyqtSignal(object)
    cancelled = pyqtSignal()
    # TEST LIGHTS: the lighting being edited, model.Lighting or None (D-030).
    test_lights_requested = pyqtSignal(object)

    def __init__(self, store=None, parent=None):
        super().__init__(parent)

        self._store = store
        self._mission = None
        self._scratch = tempfile.TemporaryDirectory(prefix=SCRATCH_PREFIX)
        self.pick_file = _ask_for_a_picture
        self.pick_music = ask_for_music

        self.name_edit = QLineEdit()
        self.name_edit.setObjectName('editorName')
        self.name_edit.setPlaceholderText('Satellite Panel Pickup')

        self.difficulty_box = QComboBox()
        self.difficulty_box.setObjectName('editorDifficulty')
        for level in range(model.MIN_DIFFICULTY, model.MAX_DIFFICULTY + 1):
            self.difficulty_box.addItem('★' * level, level)

        self.briefing_edit = QPlainTextEdit()
        self.briefing_edit.setObjectName('editorText')
        self.briefing_edit.setPlaceholderText('Say what the mission is about...')
        self.briefing_edit.setFixedHeight(76)

        self.briefing_picture = self._picture_field(BRIEFING_PICTURE_LABEL)
        self.complete_picture = self._picture_field(COMPLETE_LABEL)
        self.lander_box = QCheckBox(LANDER_LABEL)
        self.lander_box.setObjectName('editorLanderGame')
        # Assisted mode's waypoints the mission brings for PATH (D-053).
        self.waypoints = MissionWaypoints()

        # Background music (D-033): one song, or none for a silent mission.
        self.music = PictureField(MUSIC_LABEL, choose_text=CHOOSE_MUSIC_TEXT,
                                  change_text=CHANGE_MUSIC_TEXT,
                                  clear_text=CLEAR_MUSIC_TEXT)
        self.music.choose_button.clicked.connect(lambda: self._choose_music_into(self.music))
        # And one for the finished page (D-033, amended 2026-11-11): none
        # leaves the background music playing to the end.
        self.complete_music = PictureField(COMPLETE_MUSIC_LABEL,
                                           choose_text=CHOOSE_MUSIC_TEXT,
                                           change_text=CHANGE_MUSIC_TEXT,
                                           clear_text=CLEAR_MUSIC_TEXT)
        self.complete_music.choose_button.clicked.connect(
            lambda: self._choose_music_into(self.complete_music))

        # Room lighting (D-030). Which strips this station has is told to it
        # later, by set_light_strips: the editor does not read lights.toml.
        self.lighting = LightingEditor()
        self.lighting.test_requested.connect(self.test_lights_requested.emit)

        self.steps_box = QVBoxLayout()
        self.steps_box.setContentsMargins(0, 0, 0, 0)
        self.steps_box.setSpacing(6)
        self.step_rows = []

        self.add_step_button = QPushButton(ADD_STEP_TEXT)
        self.add_step_button.setObjectName('editorAddStep')
        self.add_step_button.clicked.connect(lambda: self.add_step())

        self.problems_label = QLabel()
        self.problems_label.setObjectName('editorProblems')
        self.problems_label.setWordWrap(True)
        self.problems_label.setVisible(False)

        self.cancel_button = QPushButton(CANCEL_TEXT)
        self.cancel_button.setObjectName('missionBackButton')
        self.cancel_button.clicked.connect(self.cancelled.emit)
        self.save_button = QPushButton(SAVE_TEXT)
        self.save_button.setObjectName('missionGoButton')
        self.save_button.clicked.connect(self.save)

        self._build_layout()
        self.load(None)

    # --- assembly ---------------------------------------------------------

    def _picture_field(self, label: str) -> PictureField:
        field = PictureField(label)
        field.choose_button.clicked.connect(lambda: self._choose_into(field))
        return field

    def _labelled(self, text: str, widget) -> QWidget:
        holder = QWidget()
        caption = QLabel(text)
        caption.setObjectName('editorCaption')
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        layout.addWidget(caption)
        layout.addWidget(widget)
        return holder

    def _build_layout(self) -> None:
        inner = QWidget()
        form = QVBoxLayout(inner)
        form.setContentsMargins(2, 2, 2, 2)
        form.setSpacing(10)
        form.addWidget(self._labelled(NAME_LABEL, self.name_edit))
        form.addWidget(self._labelled(DIFFICULTY_LABEL, self.difficulty_box))
        form.addWidget(self._labelled(BRIEFING_LABEL, self.briefing_edit))
        form.addWidget(self.briefing_picture)

        steps_caption = QLabel(STEPS_LABEL)
        steps_caption.setObjectName('editorCaption')
        form.addWidget(steps_caption)
        form.addLayout(self.steps_box)
        form.addWidget(self.add_step_button)
        form.addWidget(self.complete_picture)
        form.addWidget(self.lander_box)
        form.addWidget(self.waypoints)
        form.addWidget(self.music)
        form.addWidget(self.complete_music)
        form.addWidget(self.lighting)
        form.addStretch(1)

        self.scroll = QScrollArea()
        self.scroll.setObjectName('editorScroll')
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(inner)
        self.scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(8)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.problems_label)
        layout.addLayout(buttons)

    # --- loading ----------------------------------------------------------

    def load(self, mission=None) -> None:
        """Fill the form from `mission`, or blank it for a new one."""
        self._mission = mission
        self.problems_label.setVisible(False)
        self.name_edit.setText(mission.name if mission else '')
        difficulty = mission.difficulty if mission else model.MIN_DIFFICULTY
        self.difficulty_box.setCurrentIndex(difficulty - model.MIN_DIFFICULTY)
        self.briefing_edit.setPlainText(mission.briefing_text if mission else '')
        self.briefing_picture.set_relative(mission.briefing_image if mission else None)
        self.complete_picture.set_relative(mission.complete_image if mission else None)
        self.music.set_relative(mission.music if mission else None)
        self.complete_music.set_relative(mission.complete_music if mission else None)
        self.lander_box.setChecked(bool(mission and mission.lander_game))
        self.lighting.load(mission.lighting if mission else None)
        self.waypoints.set_things(wp.scene_things(mission.sim_scene if mission else None))
        self.waypoints.load(mission.waypoints if mission else ())

        self._clear_steps()
        for step in (mission.steps if mission else ()):
            row = self.add_step()
            row.text_edit.setPlainText(step.text)
            if step.images:
                row.picture.set_relative(step.images[0])
        if not self.step_rows:
            self.add_step()

        read_only = bool(mission and mission.read_only)
        self.save_button.setEnabled(not read_only)
        if read_only:
            self._show_problems([READ_ONLY_TEXT])

    def set_light_strips(self, strips, can_test: bool) -> None:
        """This station's LED strips, as (id, label), and whether TEST LIGHTS works."""
        self.lighting.set_strips(strips)
        self.lighting.set_test_available(can_test)

    @property
    def is_new(self) -> bool:
        return self._mission is None

    @property
    def title(self) -> str:
        return NEW_TITLE if self.is_new else EDIT_TITLE

    # --- steps ------------------------------------------------------------

    def add_step(self) -> StepRow:
        row = StepRow(len(self.step_rows) + 1)
        row.removed.connect(self.remove_step)
        row.picture.choose_button.clicked.connect(
            lambda _=False, field=row.picture: self._choose_into(field))
        self.step_rows.append(row)
        self.steps_box.addWidget(row)
        self._renumber()
        return row

    def remove_step(self, row) -> None:
        """Take a step out. The last one stays: a mission needs at least one."""
        if len(self.step_rows) <= 1:
            return
        self.step_rows.remove(row)
        self.steps_box.removeWidget(row)
        row.setParent(None)
        row.deleteLater()
        self._renumber()

    def _clear_steps(self) -> None:
        for row in list(self.step_rows):
            self.step_rows.remove(row)
            self.steps_box.removeWidget(row)
            row.setParent(None)
            row.deleteLater()

    def _renumber(self) -> None:
        for index, row in enumerate(self.step_rows, start=1):
            row.set_number(index)
            row.remove_button.setVisible(len(self.step_rows) > 1)

    # --- pictures ---------------------------------------------------------

    def _choose_into(self, field) -> None:
        """Ask for a file, shrink it into scratch, and hand it to `field`.

        A file that is not a picture Qt can draw is reported in the same inline
        line as every other problem. It is a common case, not an exception: the
        formats phones produce - HEIC, WebP - are exactly the ones Qt5 on the
        Pi cannot decode.
        """
        chosen = self.pick_file(self)
        if not chosen:
            return
        try:
            staged = import_picture(chosen, self._scratch.name)
        except (PictureError, OSError) as error:
            self._show_problems([str(error)])
            return
        self.problems_label.setVisible(False)
        field.stage(staged)

    def _choose_music_into(self, field) -> None:
        """Ask for a song, check it, and copy it into scratch for `field`.

        A file that is not a song the station plays is reported in the
        problems line, as a picture that will not draw is.
        """
        chosen = self.pick_music(self)
        if not chosen:
            return
        try:
            library.check_song(chosen)
            # Its own folder, so it keeps the teacher's file name.
            folder = Path(self._scratch.name) / uuid.uuid4().hex
            folder.mkdir()
            staged = folder / Path(chosen).name
            shutil.copyfile(chosen, staged)
        except (library.SongError, OSError) as error:
            self._show_problems([str(error)])
            return
        self.problems_label.setVisible(False)
        field.stage(staged)

    # --- saving -----------------------------------------------------------

    def _collect(self, mission_id: str):
        """Build the Mission and the {relative path: source file} to copy in,
        pictures and music apart.

        Relative paths for staged pictures are worked out here rather than when
        the file was chosen, because a new mission has no id until it is named.
        """
        new_images = {}
        taken = set()

        def resolve(field):
            if field.staged is None:
                return field.relative
            relative = self._store.new_image_path(
                mission_id, field.staged.name, taken)
            taken.add(relative)
            new_images[relative] = field.staged
            return relative

        briefing_image = resolve(self.briefing_picture)
        steps = tuple(model.Step(text=row.text,
                                 images=tuple(p for p in [resolve(row.picture)] if p))
                      for row in self.step_rows)
        complete_image = resolve(self.complete_picture)

        # Two songs may be staged at once, and may share a file name: `taken`
        # keeps the second from landing on the first's path.
        new_music = {}
        songs_taken = set()

        def resolve_song(field):
            if field.staged is None:
                return field.relative
            relative = self._store.new_music_path(
                mission_id, field.staged.name, songs_taken)
            songs_taken.add(relative)
            new_music[relative] = field.staged
            return relative

        music = resolve_song(self.music)
        complete_music = resolve_song(self.complete_music)

        mission = model.Mission(
            id=mission_id,
            name=self.name_edit.text().strip(),
            difficulty=self.difficulty_box.currentData(),
            visible=self._mission.visible if self._mission else True,
            created=self._mission.created if self._mission else '',
            briefing_text=self.briefing_edit.toPlainText().strip(),
            briefing_image=briefing_image,
            steps=steps,
            complete_image=complete_image,
            lighting=self.lighting.value(),
            music=music,
            complete_music=complete_music,
            lander_game=self.lander_box.isChecked(),
            # Not on the form (D-038): a pre-made mission's scene survives a
            # teacher's edit, and a new mission has the default.
            sim_scene=self._mission.sim_scene if self._mission else None,
            waypoints=self.waypoints.value(),
        )
        return mission, new_images, new_music

    def save(self) -> bool:
        """Validate and write. Returns whether it was saved.

        The name is checked before an id is derived from it, because
        `slugify('')` is 'mission' - a blank name would otherwise save happily
        into a folder nobody asked for.
        """
        if self._store is None:
            self._show_problems(['There is nowhere to save missions on this station.'])
            return False
        if self._mission is not None and self._mission.read_only:
            self._show_problems([READ_ONLY_TEXT])
            return False

        name = self.name_edit.text().strip()
        if not name:
            self._show_problems(['Give the mission a name.'])
            return False

        is_new = self.is_new
        mission_id = self._store.unique_id(name) if is_new else self._mission.id
        mission, new_images, new_music = self._collect(mission_id)

        problems = model.validate(mission)
        if problems:
            self._show_problems(problems)
            return False

        try:
            written = self._store.save(mission, new_images, new=is_new,
                                       new_music=new_music)
        except (model.MissionError, OSError) as error:
            problems = getattr(error, 'problems', None) or [str(error)]
            self._show_problems(list(problems))
            return False

        self.problems_label.setVisible(False)
        self.saved.emit(written)
        return True

    @property
    def problems(self) -> list:
        if self.problems_label.isHidden():
            return []
        return [line for line in self.problems_label.text().split('\n') if line]

    def _show_problems(self, problems) -> None:
        self.problems_label.setText('\n'.join(problems))
        self.problems_label.setVisible(True)
