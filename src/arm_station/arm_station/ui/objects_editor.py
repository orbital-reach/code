"""OBJECTS AND TAGS: where a teacher makes the things students scan (D-052).

Opened from the mission list's OPTIONS menu, behind the PIN, as a window of
its own. A list of every object on the left; on the right the one being
edited: its tag number (picked for it, and never changed: it is on paper),
name, what kind of thing it is, facts (one per line), a picture, and the
size its tag prints at.

**SAVE TAG AS, PRINT IT ELSEWHERE, THEN MEASURE THE BAR.** The station host
has no printer (no internet in the trailer; the operator, 2026-10-29), so
SAVE TAG AS... saves the object and writes its tag's PDF wherever the
teacher chooses, a USB stick most likely, and keeps a copy beside the
object (objects/store.py) to save again later. The page has a 100 mm bar;
the teacher prints it on another computer, measures the bar and types the
number in, and the tag's real size follows (objects/model.py). Changing the
print size forgets the measurement: it was of another page.

**WHEN THE NUMBERS RUN OUT** (499, 1 to 499), NEW OBJECT offers the number
of the object deleted longest ago, with a warning that its old printed tags
would now open the new card, so they go in the bin. If every number belongs
to a live object, it says to delete one first. Deleted numbers are not
otherwise reused (objects/store.py).

**A 3D MODEL IS OPTIONAL**: an STL or OBJ exported from a CAD program, for
assisted mode (objects/shape.py). The form shows its size in mm in the
units chosen, so a teacher can see a units mistake against the real thing,
and asks where on it the tag is: which face, which way the tag's top points
along that face, and how far its centre is from the face's centre, right
and up as someone looking at the tag sees them (arm_vision/placement.py).
PLACE THE TAG ON THE MODEL... (ui/tag_placer.py, 2026-10-30) shows the model
from that face with the tag's square on it, to drag where it is and turn;
its OK fills in those three.
Without a model, assisted mode can go to the tag and put things on it, but
not pick it up: nobody has said how big the thing is.

**A SOUND IS OPTIONAL TOO** (D-062): any file a mission's song may be. It
plays in full when the tag is scanned and its card opens. With the box
ticked (the usual), it is heard before that as well: faint once a camera
has seen the tag, louder as the arm comes near (sound/object_sounds.py).

The file pickers, the confirmations and the reuse question are injected, as
in mission_editor.py: a modal is the one thing a headless test cannot drive.
"""

from pathlib import Path
import tempfile

from PyQt5.QtCore import pyqtSignal, Qt
from arm_vision import placement
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                             QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMessageBox, QPlainTextEdit,
                             QPushButton, QVBoxLayout, QWidget)

from arm_station.objects import model, printing, shape
from arm_station.objects.store import TagsUsedUp
from arm_station.sound import library as sound_library
from arm_station.ui import tag_placer
from arm_station.ui.pictures import PictureError, PictureLabel, import_picture

WINDOW_TITLE = 'Objects and tags'
NEW_TEXT = 'NEW OBJECT'
SAVE_TEXT = 'SAVE'
SAVE_TAG_TEXT = 'SAVE TAG AS...'
DELETE_TEXT = 'DELETE'
CHOOSE_PICTURE_TEXT = 'Choose a picture'
REMOVE_PICTURE_TEXT = 'Remove picture'
FACTS_HINT = 'One fact per line. A student can have them read aloud.'
BAR_HINT = 'e.g. 94.9'
NOT_MEASURED = ('Not measured yet: distances assume the tag printed at exactly '
                '{size:g} mm. Print it, measure the bar along its bottom, and type '
                'what it measured here.')
MEASURED = 'Its tag really is {size:.2f} mm across; distances use that.'
# #501 (model.STATION_OBJECT_TAGS): its paper was printed and measured
# before it had an object, and arm_vision's tags.yaml holds that size.
STATION_TAG = ('Tag {tag} is already printed (the size test sheet) and its size '
               'measured, so it is not printed again here.')
NOTHING_CHOSEN = 'Choose an object on the left, or make a NEW OBJECT.'
SAVED = 'Saved.'
PICTURE_FILTER = 'Pictures (*.png *.jpg *.jpeg *.gif *.bmp)'
PDF_FILTER = 'PDF (*.pdf)'
MODEL_FILTER = '3D models (*.stl *.STL *.obj *.OBJ)'
CHOOSE_MODEL_TEXT = 'Choose a 3D model'
REMOVE_MODEL_TEXT = 'Remove model'
PLACE_TEXT = 'PLACE THE TAG ON THE MODEL...'
NO_MODEL = ('None (optional: an STL or OBJ from a CAD program, for assisted mode. '
            'Without one, the arm can go to it but not pick it up)')
UP_TEXT = "the tag's top points to its {up}"
USUAL = ' (the usual way)'
OFFSET_TEXT = "Its centre from the face's centre, looking at the tag:"
MAX_OFFSET_MM = 300.0
ALL_USED = ('Every tag number from 1 to 499 belongs to an object. Delete one '
            'you no longer use, then make the new one.')
CHOOSE_SOUND_TEXT = 'Choose a sound'
REMOVE_SOUND_TEXT = 'Remove sound'
NO_SOUND = 'None (optional: it plays in full when the tag is scanned)'
HAS_SOUND = 'Its sound ({kind}). It plays in full when the tag is scanned.'
CHOSEN_SOUND = '{name}, saved with SAVE. It plays in full when the tag is scanned.'
SOUND_NEAR_TEXT = ('Heard before it is scanned too: faint once a camera sees its tag, '
                   'louder as the arm comes near')
SOUND_FILTER = 'Sounds ({})'.format(' '.join(f'*{e}' for e in model.MUSIC_EXTENSIONS))


def pick_picture(parent):
    path, _ = QFileDialog.getOpenFileName(parent, CHOOSE_PICTURE_TEXT, str(Path.home()),
                                          PICTURE_FILTER)
    return path or None


def pick_model(parent):
    path, _ = QFileDialog.getOpenFileName(parent, CHOOSE_MODEL_TEXT, str(Path.home()),
                                          MODEL_FILTER)
    return path or None


def pick_sound(parent):
    path, _ = QFileDialog.getOpenFileName(parent, CHOOSE_SOUND_TEXT, str(Path.home()),
                                          SOUND_FILTER)
    return path or None


def save_pdf_as(parent, suggested):
    path, _ = QFileDialog.getSaveFileName(parent, SAVE_TAG_TEXT,
                                          str(Path.home() / suggested), PDF_FILTER)
    return path or None


def confirm_reuse(parent, tag, old_name) -> bool:
    answer = QMessageBox.question(
        parent, 'All tag numbers are used',
        f'Every tag number has been used. Tag {tag} belonged to "{old_name}", '
        f'which was deleted.\n\nUse tag {tag} for the new object? Any old printed '
        f'copies of tag {tag} would open the new card, so throw them away.',
        QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    return answer == QMessageBox.Yes


def suggested_name(obj) -> str:
    """'weather_satellite_tag_12.pdf': what the save box starts with."""
    stem = ''.join(c if c.isalnum() else '_' for c in obj.name.lower()).strip('_')
    return f'{stem or "object"}_tag_{obj.tag}.pdf'


def confirm_delete(parent, obj) -> bool:
    answer = QMessageBox.question(
        parent, 'Delete object',
        f'Delete "{obj.name}" (tag {obj.tag})?\n\nIts tag will no longer open a '
        'card. It goes to the trash folder, where a grown-up can get it back.',
        QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    return answer == QMessageBox.Yes


def list_text(obj) -> str:
    return f'{obj.tag:>3}   {obj.name}'


class ObjectsEditor(QWidget):
    """The teacher's window for tagged objects."""

    # After any save or delete: the station re-reads names and cards.
    changed = pyqtSignal()

    def __init__(self, store, reserved=(), pick_file=pick_picture, save_as=save_pdf_as,
                 confirm=confirm_delete, reuse=confirm_reuse, pick_model=pick_model,
                 place_tag=tag_placer.ask, pick_sound=pick_sound, parent=None):
        super().__init__(parent, Qt.Window)
        self.setObjectName('objectsEditor')
        self.setWindowTitle(WINDOW_TITLE)
        self.resize(980, 780)
        self._store = store
        self._reserved = tuple(reserved)
        self._pick_file = pick_file
        self._save_as = save_as
        self._confirm = confirm
        self._reuse = reuse
        self._pick_model = pick_model
        self._place_tag = place_tag
        self._pick_sound = pick_sound
        # Removed with the editor, as mission_editor's is.
        self._scratch = tempfile.TemporaryDirectory(prefix='arm_station_objects_')
        self._object = None          # the one being edited, as last saved
        self._new = False
        self._new_picture = None     # a shrunk copy waiting for SAVE
        self._remove_picture = False
        self._new_model = None       # a chosen model file, waiting for SAVE
        self._remove_model = False
        self._new_sound = None       # a chosen sound file, waiting for SAVE
        self._remove_sound = False

        self.list_widget = QListWidget()
        self.list_widget.setObjectName('objectsList')
        self.list_widget.currentRowChanged.connect(self._on_row)
        self.new_button = QPushButton(NEW_TEXT)
        self.new_button.setObjectName('editorPictureButton')
        self.new_button.clicked.connect(self.new_object)
        left = QVBoxLayout()
        left.addWidget(self.list_widget, 1)
        left.addWidget(self.new_button)

        self.tag_label = QLabel('')
        self.tag_label.setObjectName('editorCaption')
        self.name_edit = QLineEdit()
        self.name_edit.setObjectName('editorName')
        self.name_edit.setMaxLength(model.MAX_NAME)
        self.name_edit.setPlaceholderText('e.g. Weather satellite')
        self.kind_edit = QLineEdit()
        self.kind_edit.setObjectName('editorName')
        self.kind_edit.setMaxLength(model.MAX_KIND)
        self.kind_edit.setPlaceholderText('e.g. A satellite that watches clouds from space')
        self.facts_edit = QPlainTextEdit()
        self.facts_edit.setObjectName('editorText')
        self.facts_edit.setPlaceholderText(FACTS_HINT)
        self.picture = PictureLabel('No picture')
        self.picture.setMaximumHeight(160)
        self.choose_picture = QPushButton(CHOOSE_PICTURE_TEXT)
        self.choose_picture.setObjectName('editorPictureButton')
        self.choose_picture.clicked.connect(self._on_choose_picture)
        self.remove_picture = QPushButton(REMOVE_PICTURE_TEXT)
        self.remove_picture.setObjectName('editorPictureButton')
        self.remove_picture.clicked.connect(self._on_remove_picture)
        pictures = QHBoxLayout()
        pictures.addWidget(self.choose_picture)
        pictures.addWidget(self.remove_picture)
        pictures.addStretch(1)
        self.model_label = QLabel(NO_MODEL)
        self.model_label.setObjectName('editorCaption')
        self.model_label.setWordWrap(True)
        self.choose_model = QPushButton(CHOOSE_MODEL_TEXT)
        self.choose_model.setObjectName('editorPictureButton')
        self.choose_model.clicked.connect(self._on_choose_model)
        self.remove_model = QPushButton(REMOVE_MODEL_TEXT)
        self.remove_model.setObjectName('editorPictureButton')
        self.remove_model.clicked.connect(self._on_remove_model)
        self.units_box = QComboBox()
        self.units_box.setObjectName('editorDifficulty')
        for key, words in shape.UNIT_NAMES.items():
            self.units_box.addItem(f'its units: {words}', key)
        self.units_box.activated.connect(lambda _: self._show_model())
        self.face_box = QComboBox()
        self.face_box.setObjectName('editorDifficulty')
        for key, axis in shape.FACES.items():
            self.face_box.addItem(f'the tag is on its {key} ({axis})', key)
        # Any change of face, the form's own on loading too: a turn left from
        # the last face may not lie along this one.
        self.face_box.currentIndexChanged.connect(lambda _: self._fill_ups())
        self.up_box = QComboBox()
        self.up_box.setObjectName('editorDifficulty')
        self.right_box = self._offset_box(' mm right')
        self.up_offset_box = self._offset_box(' mm up')
        self.place_button = QPushButton(PLACE_TEXT)
        self.place_button.setObjectName('editorPictureButton')
        self.place_button.clicked.connect(self._on_place_tag)
        self.offset_label = QLabel(OFFSET_TEXT)
        self.offset_label.setObjectName('editorCaption')
        offsets = QHBoxLayout()
        offsets.addWidget(self.offset_label)
        offsets.addWidget(self.right_box)
        offsets.addWidget(self.up_offset_box)
        offsets.addStretch(1)
        models = QHBoxLayout()
        models.addWidget(self.choose_model)
        models.addWidget(self.remove_model)
        models.addWidget(self.units_box)
        models.addStretch(1)
        self.size_box = QComboBox()
        self.size_box.setObjectName('editorDifficulty')
        for size in model.PRINT_SIZES_MM:
            self.size_box.addItem(f'{size:g} mm', size)
        self.size_box.activated.connect(self._on_size_changed)
        self.bar_edit = QLineEdit()
        self.bar_edit.setObjectName('editorName')
        self.bar_edit.setPlaceholderText(BAR_HINT)
        self.bar_edit.setMaximumWidth(140)
        self.bar_edit.textEdited.connect(self._show_size)
        self.size_status = QLabel('')
        self.size_status.setObjectName('editorCaption')
        self.size_status.setWordWrap(True)

        self.sound_label = QLabel(NO_SOUND)
        self.sound_label.setObjectName('editorCaption')
        self.sound_label.setWordWrap(True)
        self.choose_sound = QPushButton(CHOOSE_SOUND_TEXT)
        self.choose_sound.setObjectName('editorPictureButton')
        self.choose_sound.clicked.connect(self._on_choose_sound)
        self.remove_sound = QPushButton(REMOVE_SOUND_TEXT)
        self.remove_sound.setObjectName('editorPictureButton')
        self.remove_sound.clicked.connect(self._on_remove_sound)
        sound_buttons = QHBoxLayout()
        sound_buttons.addWidget(self.choose_sound)
        sound_buttons.addWidget(self.remove_sound)
        sound_buttons.addStretch(1)
        self.sound_near_box = QCheckBox(SOUND_NEAR_TEXT)
        self.sound_near_box.setObjectName('editorCaption')

        self.form = QFormLayout()
        self.form.addRow('Tag number', self.tag_label)
        self.form.addRow('Name', self.name_edit)
        self.form.addRow('What it is', self.kind_edit)
        self.form.addRow('Facts', self.facts_edit)
        self.form.addRow('Picture', self.picture)
        self.form.addRow('', pictures)
        self.form.addRow('Sound', self.sound_label)
        self.form.addRow('', sound_buttons)
        self.form.addRow('', self.sound_near_box)
        self.form.addRow('Tag prints at', self.size_box)
        self.form.addRow('The 100 mm bar measured', self.bar_edit)
        self.form.addRow('', self.size_status)
        self.form.addRow('3D model', self.model_label)
        self.form.addRow('', models)
        self.form.addRow('', self.place_button)
        self.form.addRow('', self.face_box)
        self.form.addRow('', self.up_box)
        self.form.addRow('', offsets)

        self.problems_label = QLabel('')
        self.problems_label.setObjectName('editorProblems')
        self.problems_label.setWordWrap(True)
        self.problems_label.setVisible(False)
        self.save_button = QPushButton(SAVE_TEXT)
        self.save_button.setObjectName('missionGoButton')
        self.save_button.clicked.connect(self.save)
        self.save_tag_button = QPushButton(SAVE_TAG_TEXT)
        self.save_tag_button.setObjectName('missionGoButton')
        self.save_tag_button.clicked.connect(self.save_tag)
        self.delete_button = QPushButton(DELETE_TEXT)
        self.delete_button.setObjectName('missionBackButton')
        self.delete_button.clicked.connect(self.delete)
        buttons = QHBoxLayout()
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.save_tag_button)
        buttons.addStretch(1)
        buttons.addWidget(self.delete_button)

        self.editor = QWidget()
        right = QVBoxLayout(self.editor)
        right.addLayout(self.form)
        right.addWidget(self.problems_label)
        right.addLayout(buttons)
        self.empty_label = QLabel(NOTHING_CHOSEN)
        self.empty_label.setObjectName('missionStatus')
        self.empty_label.setAlignment(Qt.AlignCenter)

        layout = QHBoxLayout(self)
        layout.addLayout(left, 1)
        layout.addWidget(self.editor, 2)
        layout.addWidget(self.empty_label, 2)
        self.refresh()

    # --- the list ----------------------------------------------------------

    @property
    def objects(self) -> tuple:
        return self._objects

    def refresh(self, select=None) -> None:
        """Re-read the store; select tag `select`, or nothing."""
        self._objects, self.problems = self._store.load_all()
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for obj in self._objects:
            item = QListWidgetItem(list_text(obj))
            item.setData(Qt.UserRole, obj.tag)
            self.list_widget.addItem(item)
        self.list_widget.blockSignals(False)
        tags = [o.tag for o in self._objects]
        if select in tags:
            self.list_widget.setCurrentRow(tags.index(select))
            self._edit(self._objects[tags.index(select)], new=False)
        else:
            self._edit(None)

    def _on_row(self, row: int) -> None:
        if 0 <= row < len(self._objects):
            self._edit(self._objects[row], new=False)

    def new_object(self) -> bool:
        try:
            tag = self._store.next_free_tag(self._reserved)
        except TagsUsedUp as used:
            if not used.reusable:
                self._edit(None)
                self.empty_label.setText(ALL_USED)
                return False
            tag, old_name, _ = used.reusable[0]
            if not self._reuse(self, tag, old_name or f'tag {tag}'):
                return False
        self.list_widget.clearSelection()
        self._edit(model.ScanObject(tag=tag, name=''), new=True)
        self.name_edit.setFocus()
        return True

    # --- the form -----------------------------------------------------------

    def _edit(self, obj, new=False) -> None:
        self._object, self._new = obj, new
        self._new_picture, self._remove_picture = None, False
        self._new_model, self._remove_model = None, False
        self._new_sound, self._remove_sound = None, False
        self._say('')
        self.editor.setVisible(obj is not None)
        self.empty_label.setVisible(obj is None)
        if obj is None:
            return
        self.tag_label.setText(f'{obj.tag}' + ('  (new)' if new else ''))
        self.name_edit.setText(obj.name)
        self.kind_edit.setText(obj.kind)
        self.facts_edit.setPlainText('\n'.join(obj.facts))
        self.picture.set_path(self._store.picture_file(obj) if obj.picture else None)
        self.size_box.setCurrentIndex(model.PRINT_SIZES_MM.index(obj.printed_mm))
        self.bar_edit.setText('' if obj.bar_mm is None else f'{obj.bar_mm:g}')
        self.units_box.setCurrentIndex(list(shape.UNITS_MM).index(obj.model_units))
        self.face_box.setCurrentIndex(list(shape.FACES).index(obj.tag_face))
        self._fill_ups(obj.placement.up_face)
        self.right_box.setValue(obj.tag_offset_mm[0])
        self.up_offset_box.setValue(obj.tag_offset_mm[1])
        self.delete_button.setEnabled(not new)
        station = obj.tag in model.STATION_OBJECT_TAGS
        for widget in (self.save_tag_button, self.size_box, self.bar_edit):
            widget.setEnabled(not station)
        self.sound_near_box.setChecked(obj.sound_near)
        self._show_size()
        self._show_model()
        self._show_sound()

    def _say(self, text: str) -> None:
        """The line under the form: what went wrong, or what just happened."""
        self.problems_label.setText(text)
        self.problems_label.setVisible(bool(text))

    def _bar(self):
        """The bar as typed: (mm or None, problem or '')."""
        text = self.bar_edit.text().strip().replace(',', '.')
        if not text:
            return None, ''
        try:
            return float(text), ''
        except ValueError:
            return None, f'"{text}" is not a number of millimetres'

    def _printed(self) -> float:
        return self.size_box.currentData()

    def _on_size_changed(self, _index) -> None:
        # A measurement belongs to the page it was made on.
        self.bar_edit.setText('')
        self._show_size()

    def _show_size(self, _text=None) -> None:
        if self._object is not None and self._object.tag in model.STATION_OBJECT_TAGS:
            self.size_status.setText(STATION_TAG.format(tag=self._object.tag))
            return
        bar, _ = self._bar()
        if bar is None:
            self.size_status.setText(NOT_MEASURED.format(size=self._printed()))
        else:
            self.size_status.setText(MEASURED.format(size=self._printed() * bar / model.BAR_MM))

    def _on_choose_picture(self) -> None:
        path = self._pick_file(self)
        if not path:
            return
        try:
            self._new_picture = import_picture(path, self._scratch.name)
        except PictureError as error:
            self._say(str(error))
            return
        self._remove_picture = False
        self.picture.set_path(self._new_picture)

    def _model_path(self):
        """The model the form would save: chosen now, or already kept, or None."""
        if self._new_model is not None:
            return self._new_model
        if self._remove_model or self._object is None:
            return None
        return self._store.model_file(self._object)

    def _show_model(self) -> None:
        path = self._model_path()
        has = path is not None
        self.remove_model.setEnabled(has)
        self.units_box.setEnabled(has)
        for box in (self.face_box, self.up_box, self.right_box, self.up_offset_box,
                    self.place_button):
            box.setEnabled(has)
        if not has:
            self.model_label.setText(NO_MODEL)
            return
        try:
            x, y, z = shape.size_mm(path, self.units_box.currentData())
        except shape.ShapeError as error:
            self.model_label.setText(str(error))
            return
        words = f'{Path(path).name}: {x:g} x {y:g} x {z:g} mm'
        problem = shape.check_size((x, y, z))
        self.model_label.setText(f'{words}. Check: {problem}.' if problem
                                 else f'{words}. Does that match the real thing?')

    def _offset_box(self, suffix):
        box = QDoubleSpinBox()
        box.setObjectName('editorLightingInterval')
        box.setRange(-MAX_OFFSET_MM, MAX_OFFSET_MM)
        box.setDecimals(1)
        box.setSuffix(suffix)
        return box

    def _fill_ups(self, choose=None) -> None:
        """The ways the tag's top can point on the face chosen; keep the one shown if it still can."""
        face = self.face_box.currentData()
        keep = choose or self.up_box.currentData()
        self.up_box.clear()
        for up in placement.ups(face):
            usual = USUAL if up == placement.DEFAULT_UP[face] else ''
            self.up_box.addItem(UP_TEXT.format(up=up) + usual, up)
        i = self.up_box.findData(keep)
        self.up_box.setCurrentIndex(i if i >= 0 else self.up_box.findData(placement.DEFAULT_UP[face]))

    def _on_choose_model(self) -> None:
        path = self._pick_model(self)
        if not path:
            return
        try:
            shape.bounds(path)
        except shape.ShapeError as error:
            self._say(str(error))
            return
        self._new_model, self._remove_model = path, False
        self._show_model()

    def form_placement(self):
        """Where the form says the tag is, as placement.py has it."""
        return placement.Placement(self.face_box.currentData(), self.up_box.currentData() or '',
                                   (self.right_box.value(), self.up_offset_box.value()))

    def set_placement(self, placed) -> None:
        """Fill in the face, the tag's turn and its offset."""
        self.face_box.setCurrentIndex(self.face_box.findData(placed.face))
        self._fill_ups(choose=placed.up_face)
        self.right_box.setValue(placed.offset_mm[0])
        self.up_offset_box.setValue(placed.offset_mm[1])

    def _on_place_tag(self) -> None:
        path = self._model_path()
        if path is None:
            return
        bar, _ = self._bar()
        tag_mm = self._printed() * (bar / model.BAR_MM if bar else 1.0)
        try:
            placed = self._place_tag(self, self.name_edit.text().strip(), path,
                                     self.units_box.currentData(), tag_mm,
                                     self.form_placement())
        except shape.ShapeError as error:
            self._say(str(error))
            return
        if placed is not None:
            self.set_placement(placed)

    def _on_remove_model(self) -> None:
        self._new_model, self._remove_model = None, True
        self._show_model()

    def _on_remove_picture(self) -> None:
        self._new_picture, self._remove_picture = None, True
        self.picture.set_path(None)

    def _sound_kept(self) -> bool:
        """Whether the form would save a sound: chosen now, or already kept."""
        if self._new_sound is not None:
            return True
        return bool(self._object is not None and self._object.sound and not self._remove_sound)

    def _show_sound(self) -> None:
        if self._new_sound is not None:
            self.sound_label.setText(CHOSEN_SOUND.format(name=Path(self._new_sound).name))
        elif self._sound_kept():
            self.sound_label.setText(HAS_SOUND.format(
                kind=Path(self._object.sound).suffix[1:].upper()))
        else:
            self.sound_label.setText(NO_SOUND)
        has = self._sound_kept()
        self.remove_sound.setEnabled(has)
        self.sound_near_box.setEnabled(has)

    def _on_choose_sound(self) -> None:
        path = self._pick_sound(self)
        if not path:
            return
        try:
            sound_library.check_song(path, what='sounds')
        except sound_library.SongError as error:
            self._say(str(error))
            return
        self._new_sound, self._remove_sound = path, False
        self._show_sound()

    def _on_remove_sound(self) -> None:
        self._new_sound, self._remove_sound = None, True
        self._show_sound()

    def form_object(self):
        """The object the form describes, or None with the problems shown."""
        if self._object is None:
            return None
        bar, problem = self._bar()
        facts = tuple(line.strip() for line in self.facts_edit.toPlainText().splitlines()
                      if line.strip())
        obj = model.ScanObject(
            tag=self._object.tag, name=self.name_edit.text().strip(),
            kind=self.kind_edit.text().strip(), facts=facts,
            picture=self._object.picture, printed_mm=self._printed(), bar_mm=bar,
            model_file=self._object.model_file, model_units=self.units_box.currentData(),
            model_size_mm=self._object.model_size_mm,
            model_centre_mm=self._object.model_centre_mm, tag_face=self.face_box.currentData(),
            tag_up=self.up_box.currentData() or '',
            tag_offset_mm=(self.right_box.value(), self.up_offset_box.value()),
            sound=self._object.sound, sound_near=self.sound_near_box.isChecked(),
            created=self._object.created, extra=self._object.extra)
        problems = ([problem] if problem else []) + model.validate(obj)
        if problems:
            self._say('Please fix: ' + '; '.join(problems) + '.')
            return None
        return obj

    # --- the buttons ---------------------------------------------------------

    def save(self) -> bool:
        obj = self.form_object()
        if obj is None:
            return False
        try:
            saved = self._store.save(obj, self._new_picture, new=self._new,
                                     remove_picture=self._remove_picture,
                                     new_model=self._new_model,
                                     remove_model=self._remove_model,
                                     new_sound=self._new_sound,
                                     remove_sound=self._remove_sound)
        except (model.ObjectError, OSError) as error:
            self._say(f'Could not save: {error}')
            return False
        self.refresh(select=saved.tag)
        self._say(SAVED)
        self.changed.emit()
        return True

    def save_tag(self) -> bool:
        """Save the object, then its tag's PDF where the teacher chooses."""
        if not self.save():
            return False
        chosen = self._save_as(self, suggested_name(self._object))
        if not chosen:
            self._say('Saved. The tag was not saved anywhere.')
            return False
        target = Path(chosen)
        if target.suffix.lower() != '.pdf':
            target = target.with_name(target.name + '.pdf')
        try:
            pdf = printing.tag_pdf(self._object)
            self._store.write_tag_pdf(self._object.tag, pdf)
            target.write_bytes(pdf)
        except (printing.PrintError, OSError, ValueError) as error:
            self._say(f'Could not save the tag: {error}')
            return False
        self._say(
            f'Its tag is saved as {target}. Print it at 100% ("Actual size"), cut '
            'along the grey line, then measure the bar and type it in above.')
        return True

    def delete(self) -> bool:
        obj = self._object
        if obj is None or self._new or not self._confirm(self, obj):
            return False
        self._store.delete(obj.tag)
        self.refresh()
        self.changed.emit()
        return True
