"""OBJECTS AND TAGS: where a teacher makes the things students scan (D-052).

Opened from the mission list's OPTIONS menu, behind the PIN, as a window of
its own. A list of every object on the left; on the right the one being
edited: its tag number (picked for it, and never changed: it is on paper),
name, what kind of thing it is, facts (one per line), a picture, and the
size its tag prints at.

**PRINT TAG, THEN MEASURE THE BAR.** Printing saves the object, writes its
tag's PDF beside it (objects/store.py) and opens it in the desktop's PDF
viewer to print. The page has a 100 mm bar; the teacher measures it and
types the number in, and the tag's real size follows (objects/model.py).
Changing the print size forgets the measurement: it was of another page.

The file picker, the PDF opener and the delete confirmation are injected,
as in mission_editor.py: a modal is the one thing a headless test cannot
drive.
"""

from pathlib import Path
import tempfile

from PyQt5.QtCore import pyqtSignal, Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QHBoxLayout,
                             QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QPlainTextEdit, QPushButton,
                             QVBoxLayout, QWidget)

from arm_station.objects import model, printing
from arm_station.ui.pictures import PictureError, PictureLabel, import_picture

WINDOW_TITLE = 'Objects and tags'
NEW_TEXT = 'NEW OBJECT'
SAVE_TEXT = 'SAVE'
PRINT_TEXT = 'PRINT TAG'
DELETE_TEXT = 'DELETE'
CHOOSE_PICTURE_TEXT = 'Choose a picture'
REMOVE_PICTURE_TEXT = 'Remove picture'
FACTS_HINT = 'One fact per line. A student can have them read aloud.'
BAR_HINT = 'e.g. 94.9'
NOT_MEASURED = ('Not measured yet: distances assume the tag printed at exactly '
                '{size:g} mm. Print it, measure the bar along its bottom, and type '
                'what it measured here.')
MEASURED = 'Its tag really is {size:.2f} mm across; distances use that.'
NOTHING_CHOSEN = 'Choose an object on the left, or make a NEW OBJECT.'
SAVED = 'Saved.'
PICTURE_FILTER = 'Pictures (*.png *.jpg *.jpeg *.gif *.bmp)'


def pick_picture(parent):
    path, _ = QFileDialog.getOpenFileName(parent, CHOOSE_PICTURE_TEXT, str(Path.home()),
                                          PICTURE_FILTER)
    return path or None


def open_in_viewer(path) -> bool:
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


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

    def __init__(self, store, reserved=(), pick_file=pick_picture, open_file=open_in_viewer,
                 confirm=confirm_delete, parent=None):
        super().__init__(parent, Qt.Window)
        self.setObjectName('objectsEditor')
        self.setWindowTitle(WINDOW_TITLE)
        self.resize(980, 640)
        self._store = store
        self._reserved = tuple(reserved)
        self._pick_file = pick_file
        self._open_file = open_file
        self._confirm = confirm
        # Removed with the editor, as mission_editor's is.
        self._scratch = tempfile.TemporaryDirectory(prefix='arm_station_objects_')
        self._object = None          # the one being edited, as last saved
        self._new = False
        self._new_picture = None     # a shrunk copy waiting for SAVE
        self._remove_picture = False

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

        self.form = QFormLayout()
        self.form.addRow('Tag number', self.tag_label)
        self.form.addRow('Name', self.name_edit)
        self.form.addRow('What it is', self.kind_edit)
        self.form.addRow('Facts', self.facts_edit)
        self.form.addRow('Picture', self.picture)
        self.form.addRow('', pictures)
        self.form.addRow('Tag prints at', self.size_box)
        self.form.addRow('The 100 mm bar measured', self.bar_edit)
        self.form.addRow('', self.size_status)

        self.problems_label = QLabel('')
        self.problems_label.setObjectName('editorProblems')
        self.problems_label.setWordWrap(True)
        self.problems_label.setVisible(False)
        self.save_button = QPushButton(SAVE_TEXT)
        self.save_button.setObjectName('missionGoButton')
        self.save_button.clicked.connect(self.save)
        self.print_button = QPushButton(PRINT_TEXT)
        self.print_button.setObjectName('missionGoButton')
        self.print_button.clicked.connect(self.print_tag)
        self.delete_button = QPushButton(DELETE_TEXT)
        self.delete_button.setObjectName('missionBackButton')
        self.delete_button.clicked.connect(self.delete)
        buttons = QHBoxLayout()
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.print_button)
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

    def new_object(self) -> None:
        tag = self._store.next_free_tag(self._reserved)
        self.list_widget.clearSelection()
        self._edit(model.ScanObject(tag=tag, name=''), new=True)
        self.name_edit.setFocus()

    # --- the form -----------------------------------------------------------

    def _edit(self, obj, new=False) -> None:
        self._object, self._new = obj, new
        self._new_picture, self._remove_picture = None, False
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
        self.delete_button.setEnabled(not new)
        self._show_size()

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

    def _on_remove_picture(self) -> None:
        self._new_picture, self._remove_picture = None, True
        self.picture.set_path(None)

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
                                     remove_picture=self._remove_picture)
        except (model.ObjectError, OSError) as error:
            self._say(f'Could not save: {error}')
            return False
        self.refresh(select=saved.tag)
        self._say(SAVED)
        self.changed.emit()
        return True

    def print_tag(self) -> bool:
        """Save, write the tag's PDF beside it, and open it to print."""
        if not self.save():
            return False
        try:
            path = self._store.write_tag_pdf(self._object.tag, printing.tag_pdf(self._object))
        except (printing.PrintError, OSError, ValueError) as error:
            self._say(f'Could not make the tag: {error}')
            return False
        self._open_file(path)
        self._say(
            f'Its tag is in {path}. Print it at 100% ("Actual size"), cut along the '
            'grey line, then measure the bar and type it in above.')
        return True

    def delete(self) -> bool:
        obj = self._object
        if obj is None or self._new or not self._confirm(self, obj):
            return False
        self._store.delete(obj.tag)
        self.refresh()
        self.changed.emit()
        return True
