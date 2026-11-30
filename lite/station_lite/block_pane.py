"""
BLOCK CODE in Station Lite: a program of blocks, made in the window's right half. D-069.

The user, 2026-11-28: "you dont have to use turbo warp -- whatever we use,
i want it to be in the right side of the screen where mission stuff
normally is, and the arm view still be on the left side ... ultimately i
leave that decision up to you", and then: "add all the blocks that existed
befor that pertained to our system, including the background change stuff.
the code blocks should also be well organized, including sections for
general blocks like while and if and sections for arm specific blocks".

On the station, block code is TurboWarp, a program in a window of its own
(docs/block-coding.md). Lite draws its own blocks instead, here, with Qt
alone: no second program to install or approve, no browser engine (Qt's
would bring a copy of Chromium and want a graphics card, against s1 and s5
of docs/station-lite.md), and no socket. What a block does is the
station's: block_engine.py runs each through arm_station's own
blocks/runner.py and the scene's own changes. Which blocks there are, and
in which section, is block_catalogue.py.

    the title row   BLOCK CODE, RUN, STOP, CLEAR and MISSIONS (back to them)
    two lines       what the arm last said, in the station's words; the
                    program's variables while it runs
    the sections    each a colour, as Scratch's: click one to scroll there
    the palette     the blocks, by section
    the program     the steps, in order. Drag one in from the palette, or
                    click it to add it at the end; drag one to move it; its
                    x takes it away. A loop or an "if" holds steps of its
                    own. A value block (rounded) or a yes-or-no block
                    (square) is dragged into a block's slot, and its x
                    takes it out again.

The program is kept in Lite's folder (PROGRAM_FILE) at every change, and
read back at the next start; what this window cannot show is left out
(block_catalogue.sound).
"""

import copy
import itertools
import json
import os
from pathlib import Path

from PyQt5.QtCore import QMimeData, QPoint, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QDrag
from PyQt5.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from arm_station.ui.theme import PALETTE
from station_lite import block_catalogue as cat
from station_lite.block_catalogue import BLOCKS, BOOLEAN, C, C_ELSE, REPORTER, VALUE_SHAPES

PROGRAM_FILE = 'block_program.json'
NEW_MIME = 'application/x-lite-new-block'
MOVE_MIME = 'application/x-lite-move-block'
EMPTY_TEXT = 'Drag blocks here, or click one to add it.'
TITLE = 'BLOCK CODE'
RUN_TEXT = '▶ RUN'
STOP_TEXT = '■ STOP'
BACK_TEXT = 'MISSIONS'
CLEAR_TEXT = 'CLEAR'
ELSE_TEXT = 'else'
PALETTE_THING = 'thing'      # what a thing's list shows in the palette
FIELD_MIN_WIDTH = 30
PALETTE_MAX = 320            # px


def _style(kind) -> str:
    colour, darker = cat.colours_of(kind)
    shape = BLOCKS[kind][1]
    # A value block's ends round, a yes-or-no's square. Over half the block's
    # height (about 22 px), Qt rounds no corner at all.
    radius = 9 if shape == REPORTER else 2 if shape == BOOLEAN else 7
    return (f'QFrame#liteBlock {{ background: {colour}; border: 1px solid {darker}; '
            f'border-radius: {radius}px; }}'
            f'QFrame#liteBlock[running="true"] {{ border: 3px solid {PALETTE["warn"]}; }}'
            'QWidget#liteBlockRow { background: transparent; }'
            'QLabel#liteBlockWord { color: white; font-weight: bold; background: transparent; }'
            'QComboBox#liteBlockField, QLineEdit#liteBlockField { background: white; '
            'color: #222; border-radius: 9px; padding: 1px 6px; min-height: 20px; }'
            f'QLabel#liteBoolSlot {{ background: {darker}; border-radius: 3px; '
            'min-width: 34px; min-height: 18px; }'
            'QFrame#liteSlot { background: transparent; }'
            'QPushButton#liteBlockDelete { color: white; background: transparent; '
            'border: none; font-weight: bold; }'
            'QWidget#liteInside { background: transparent; }'
            'QLabel#liteMouth { background: rgba(0, 0, 0, 40); border-radius: 3px; }')


def _words(text):
    """A block's words, split into ('word', text) and ('field', name)."""
    out = []
    for part in text.split(' '):
        if part.startswith('{') and part.endswith('}'):
            out.append(('field', part[1:-1]))
        elif part:
            out.append(('word', part))
    return out


def _typed(text, kind):
    """What was typed in a slot: a number where it is one and the slot is for numbers."""
    if kind != 'number':
        return text
    try:
        number = float(text)
    except ValueError:
        return text
    return int(number) if number.is_integer() else number


class _Slot(QFrame):
    """One field of a block: an editor, or a value block dropped into it."""

    def __init__(self, block, name, spec, pane, live, parent=None):
        super().__init__(parent)
        self.setObjectName('liteSlot')
        self.block, self.name, self.spec, self.pane, self.live = block, name, spec, pane, live
        self.layout_ = QHBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.widget = None          # the editor, while there is no value block
        self.value_block = None     # the BlockWidget dropped in
        self.setAcceptDrops(live)
        current = block.get(name)
        if isinstance(current, dict):
            self._put(BlockWidget(current, pane, live=live))
        else:
            self._edit()

    # The editor ---------------------------------------------------------------------

    def _edit(self):
        kind, value = self.spec[0], self.block.get(self.name)
        if kind == 'bool':
            editor = QLabel('')
            editor.setObjectName('liteBoolSlot')
        elif kind in ('number', 'text'):
            editor = QLineEdit('' if value is None else str(value))
            editor.setAlignment(Qt.AlignCenter)
            editor.textChanged.connect(lambda text: self._set(_typed(text, kind)))
            editor.textChanged.connect(lambda _t: self._fit(editor))
            self._fit(editor)
        else:
            editor = QComboBox()
            editor.setEditable(kind == 'var')
            if kind == 'choice':
                for item, label in self.spec[1]:
                    editor.addItem(label, item)
            elif kind == 'colour':
                colours = (cat.THING_COLOURS if self.block['kind'] == 'add_thing'
                           else cat.COLOURS)
                for item, label in colours:
                    editor.addItem(label, item)
            elif value:
                editor.addItem(str(value), value)
            elif not self.live and kind == 'thing':
                editor.addItem(PALETTE_THING, '')
            index = editor.findData(value)
            if index >= 0:
                editor.setCurrentIndex(index)
            if kind == 'var':
                editor.setEditText(str(value or cat.DEFAULT_VARIABLE))
                editor.lineEdit().textChanged.connect(lambda text: self._set(text.strip()))
            else:
                editor.activated.connect(lambda _i: self._set(editor.currentData()))
        editor.setObjectName('liteBlockField')
        if not self.live:
            editor.setEnabled(False)
            editor.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.widget = editor
        self.layout_.addWidget(editor)

    @staticmethod
    def _fit(editor):
        width = editor.fontMetrics().horizontalAdvance(editor.text() or '0') + 22
        editor.setFixedWidth(max(FIELD_MIN_WIDTH, width))

    def _set(self, value):
        self.block[self.name] = value
        self.pane.changed(refresh=False)

    def offer(self, items):
        """A list's choices: what the scene (or program) says now, and the one chosen."""
        box = self.widget
        if not isinstance(box, QComboBox):
            return
        chosen = self.block.get(self.name)
        wanted = list(items)
        if chosen and all(v != chosen for v, _l in wanted):
            wanted.append((chosen, str(chosen)))
        have = [(box.itemData(i), box.itemText(i)) for i in range(box.count())]
        if have == wanted:
            return
        box.blockSignals(True)
        text = box.currentText()
        box.clear()
        for value, label in wanted:
            box.addItem(label, value)
        if self.spec[0] == 'var':
            box.setEditText(text)
        else:
            box.setCurrentIndex(max(0, box.findData(chosen)))
        box.blockSignals(False)
        if not chosen and wanted and self.spec[0] != 'var':
            self.block[self.name] = wanted[0][0]

    # A value block in it --------------------------------------------------------------

    def accepts(self, kind) -> bool:
        shape = BLOCKS[kind][1]
        if self.spec[0] == 'bool':
            return shape == BOOLEAN
        if self.spec[0] in ('number', 'text', 'thing', 'phrase', 'colour'):
            return shape in VALUE_SHAPES
        return False

    def _put(self, widget):
        if self.widget is not None:
            self.layout_.removeWidget(self.widget)
            self.widget.deleteLater()
            self.widget = None
        self.value_block = widget
        widget.slot = self
        self.block[self.name] = widget.block
        self.layout_.addWidget(widget)

    def take_value(self):
        """Take the value block out, and put the editor back at its first value."""
        widget = self.value_block
        if widget is None:
            return None
        self.layout_.removeWidget(widget)
        widget.slot = None
        self.value_block = None
        self.block[self.name] = cat.default_value(self.spec)
        self._edit()
        return widget

    def dragEnterEvent(self, event):  # noqa: N802 - Qt's name
        kind = _dragged_kind(event.mimeData(), self.pane)
        if kind is not None and self.accepts(kind):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):  # noqa: N802
        self.dragEnterEvent(event)

    def dropEvent(self, event):  # noqa: N802
        data = event.mimeData()
        if data.hasFormat(NEW_MIME):
            self.pane.fill(self, bytes(data.data(NEW_MIME)).decode())
        elif data.hasFormat(MOVE_MIME):
            self.pane.move_value(int(bytes(data.data(MOVE_MIME)).decode()), self)
        event.acceptProposedAction()


def _dragged_kind(data, pane):
    if data.hasFormat(NEW_MIME):
        kind = bytes(data.data(NEW_MIME)).decode()
        return kind if kind in BLOCKS else None
    if data.hasFormat(MOVE_MIME):
        widget = pane.by_ident(int(bytes(data.data(MOVE_MIME)).decode()))
        return widget.kind if widget is not None else None
    return None


def _drag(widget, mime, text):
    data = QMimeData()
    data.setData(mime, text.encode())
    drag = QDrag(widget)
    drag.setMimeData(data)
    drag.setPixmap(widget.grab())
    drag.setHotSpot(QPoint(10, 10))
    drag.exec_(Qt.MoveAction | Qt.CopyAction)


class BlockWidget(QFrame):
    """One block: a step in the program (with its x, and its insides if it holds
    steps), a value block in a slot, or, with `palette`, one to take."""

    clicked = pyqtSignal(str)

    def __init__(self, block, pane, live=True, palette=False, parent=None):
        super().__init__(parent)
        self.block, self.pane, self.live, self.palette = block, pane, live, palette
        self.kind = block['kind']
        self.shape = BLOCKS[self.kind][1]
        self.ident = next(pane.counter)
        self.slot = None
        pane.known[self.ident] = self
        self.setObjectName('liteBlock')
        self.setStyleSheet(_style(self.kind))
        self.setSizePolicy(QSizePolicy.Maximum if self.shape in VALUE_SHAPES
                           else QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.setCursor(Qt.OpenHandCursor)
        outer = QVBoxLayout(self)
        tight = self.shape in VALUE_SHAPES
        outer.setContentsMargins(6 if tight else 8, 2 if tight else 4, 4 if tight else 6,
                                 2 if tight else 4)
        outer.setSpacing(3)
        row = QWidget()
        row.setObjectName('liteBlockRow')
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(4)
        self.fields = []
        _section, _shape, words, specs = BLOCKS[self.kind]
        for what, text in _words(words):
            if what == 'word':
                label = QLabel(text)
                label.setObjectName('liteBlockWord')
                line.addWidget(label)
            else:
                slot = _Slot(block, text, specs[text], pane, live=live and not palette)
                self.fields.append(slot)
                line.addWidget(slot)
        line.addStretch(1)
        self.delete_button = None
        if live and not palette:
            self.delete_button = QPushButton('✕')
            self.delete_button.setObjectName('liteBlockDelete')
            self.delete_button.setFixedWidth(18)
            self.delete_button.setFocusPolicy(Qt.NoFocus)
            self.delete_button.setToolTip('Take this block away')
            self.delete_button.clicked.connect(lambda: pane.remove(self))
            line.addWidget(self.delete_button)
        outer.addWidget(row)
        self.inner = self.otherwise = None
        if self.shape in (C, C_ELSE) and not palette:
            self.inner = ScriptList(block.setdefault('body', []), pane, nested=True)
            outer.addWidget(self.inner)
            if self.shape == C_ELSE:
                label = QLabel(ELSE_TEXT)
                label.setObjectName('liteBlockWord')
                outer.addWidget(label)
                self.otherwise = ScriptList(block.setdefault('else', []), pane, nested=True)
                outer.addWidget(self.otherwise)
        elif self.shape in (C, C_ELSE):
            for _ in range(1 if self.shape == C else 2):
                gap = QLabel('')
                gap.setObjectName('liteMouth')
                gap.setFixedHeight(10)
                outer.addWidget(gap)
        self._pressed = None

    def lists(self):
        return [x for x in (self.inner, self.otherwise) if x is not None]

    def all_slots(self):
        """Its slots, and those of every value block in them (not its insides' steps)."""
        out = []
        for slot in self.fields:
            out.append(slot)
            if slot.value_block is not None:
                out += slot.value_block.all_slots()
        return out

    def mousePressEvent(self, event):  # noqa: N802 - Qt's name
        self._pressed = event.pos()
        event.accept()

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._pressed is None or (event.pos() - self._pressed).manhattanLength() < 8:
            return
        self._pressed = None
        if self.palette:
            _drag(self, NEW_MIME, self.kind)
        elif self.live:
            _drag(self, MOVE_MIME, str(self.ident))

    def mouseReleaseEvent(self, event):  # noqa: N802
        if self._pressed is not None and self.palette:
            self.clicked.emit(self.kind)
        self._pressed = None

    def set_running(self, running: bool):
        if self.property('running') != running:
            self.setProperty('running', running)
            self.style().unpolish(self)
            self.style().polish(self)


class ScriptList(QWidget):
    """A list of steps, the program's or a block's insides, that takes steps dropped on it."""

    def __init__(self, program, pane, nested=False, parent=None):
        super().__init__(parent)
        self.setObjectName('liteInside')
        self.program, self.pane, self.nested = program, pane, nested
        self.setAcceptDrops(True)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(16 if nested else 0, 0, 0, 0)
        self.layout_.setSpacing(3)
        self.empty = QLabel(EMPTY_TEXT if not nested else '')
        self.empty.setObjectName('controlCaption')
        self.empty.setMinimumHeight(14 if nested else 40)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet('background: rgba(255, 255, 255, 22); border-radius: 5px;')
        self.layout_.addWidget(self.empty)
        self.layout_.addStretch(1)
        for index, block in enumerate(program):
            self.layout_.insertWidget(index, BlockWidget(block, pane))
        self._show_empty()

    def blocks(self) -> list:
        return [self.layout_.itemAt(i).widget() for i in range(self.layout_.count())
                if isinstance(self.layout_.itemAt(i).widget(), BlockWidget)]

    def insert(self, index, widget):
        index = max(0, min(index, len(self.program)))
        self.program.insert(index, widget.block)
        self.layout_.insertWidget(index, widget)
        self._show_empty()

    def take(self, widget):
        self.program[:] = [b for b in self.program if b is not widget.block]
        self.layout_.removeWidget(widget)
        self._show_empty()

    def _show_empty(self):
        self.empty.setVisible(not self.program)

    def index_at(self, y) -> int:
        for i, widget in enumerate(self.blocks()):
            if y < widget.geometry().center().y():
                return i
        return len(self.program)

    def dragEnterEvent(self, event):  # noqa: N802 - Qt's name
        kind = _dragged_kind(event.mimeData(), self.pane)
        if kind is not None and BLOCKS[kind][1] not in VALUE_SHAPES:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):  # noqa: N802
        self.dragEnterEvent(event)

    def dropEvent(self, event):  # noqa: N802
        data = event.mimeData()
        index = self.index_at(event.pos().y())
        if data.hasFormat(NEW_MIME):
            self.pane.add(bytes(data.data(NEW_MIME)).decode(), self, index)
        elif data.hasFormat(MOVE_MIME):
            self.pane.move(int(bytes(data.data(MOVE_MIME)).decode()), self, index)
        event.acceptProposedAction()


class BlockPane(QFrame):
    """BLOCK CODE's half of the window: the title row, the sections, the palette, the program."""

    back_requested = pyqtSignal()

    def __init__(self, engine, home: Path, parent=None):
        super().__init__(parent)
        self.setObjectName('panel')
        self.engine = engine
        self.path = Path(home) / PROGRAM_FILE
        self.counter = itertools.count(1)
        self.known = {}
        self.program = self._read()
        self._seen = None

        title = QLabel(TITLE)
        title.setObjectName('panelTitle')
        self.run_button = QPushButton(RUN_TEXT)
        self.run_button.setObjectName('liteRun')
        self.run_button.clicked.connect(self.run)
        self.stop_button = QPushButton(STOP_TEXT)
        self.stop_button.setObjectName('liteStop')
        self.stop_button.clicked.connect(self.stop)
        self.clear_button = QPushButton(CLEAR_TEXT)
        self.clear_button.setObjectName('liteClear')
        self.clear_button.setToolTip('Take every block away')
        self.clear_button.clicked.connect(self.clear)
        self.back_button = QPushButton(BACK_TEXT)
        self.back_button.setObjectName('liteBackToMissions')
        self.back_button.clicked.connect(self.back_requested.emit)
        buttons = (self.run_button, self.stop_button, self.clear_button, self.back_button)
        for button in buttons:
            button.setFocusPolicy(Qt.NoFocus)
        self.setStyleSheet(
            f'QPushButton#liteRun {{ background: {PALETTE["ok"]}; color: {PALETTE["bg_deep"]};'
            ' font-weight: bold; padding: 5px 12px; border-radius: 6px; }'
            f'QPushButton#liteStop {{ background: {PALETTE["danger"]}; color: '
            f'{PALETTE["bg_deep"]}; font-weight: bold; padding: 5px 12px; border-radius: 6px; }}'
            'QPushButton#liteSection { text-align: left; padding: 3px 6px; border: none; '
            'background: transparent; font-weight: bold; }'
            f'QLabel#liteSectionTitle {{ color: {PALETTE["muted"]}; font-weight: bold; '
            'padding-top: 6px; background: transparent; }')
        header = QHBoxLayout()
        header.setSpacing(6)
        header.addWidget(title)
        header.addStretch(1)
        for button in buttons:
            header.addWidget(button)

        self.said = QLabel('')
        self.said.setObjectName('controlCaption')
        self.said.setWordWrap(True)
        self.variables = QLabel('')
        self.variables.setObjectName('controlCaption')
        self.variables.setWordWrap(True)
        self.variables.hide()

        # The palette, by section, and a column of the sections to go to.
        palette = QWidget()
        palette.setObjectName('liteInside')
        column = QVBoxLayout(palette)
        column.setContentsMargins(0, 0, 6, 0)
        column.setSpacing(4)
        self.palette_blocks = []
        self.section_titles = {}
        for section, _colour, _darker in cat.SECTIONS:
            heading = QLabel(section.upper())
            heading.setObjectName('liteSectionTitle')
            column.addWidget(heading)
            self.section_titles[section] = heading
            for kind in (k for k in BLOCKS if cat.section_of(k) == section):
                block = BlockWidget(cat.new_block(kind), self, palette=True)
                block.clicked.connect(self._palette_clicked)
                column.addWidget(block, 0, Qt.AlignLeft)
                self.palette_blocks.append(block)
        column.addStretch(1)
        self.palette_scroll = QScrollArea()
        self.palette_scroll.setWidget(palette)
        self.palette_scroll.setWidgetResizable(True)
        self.palette_scroll.setFrameShape(QFrame.NoFrame)
        self.palette_scroll.setMinimumWidth(250)
        # The widest blocks scroll sideways: the program has the room.
        self.palette_scroll.setMaximumWidth(min(palette.sizeHint().width() + 20, PALETTE_MAX))

        sections = QWidget()
        sections.setObjectName('liteInside')
        nav = QVBoxLayout(sections)
        nav.setContentsMargins(0, 0, 0, 0)
        nav.setSpacing(2)
        self.section_buttons = {}
        for section, colour, _darker in cat.SECTIONS:
            button = QPushButton(f'● {section}')
            button.setObjectName('liteSection')
            button.setStyleSheet(f'QPushButton#liteSection {{ color: {colour}; }}')
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(lambda _c=False, s=section: self.show_section(s))
            nav.addWidget(button)
            self.section_buttons[section] = button
        nav.addStretch(1)

        self.script = ScriptList(self.program, self)
        script_scroll = QScrollArea()
        script_scroll.setWidget(self.script)
        script_scroll.setWidgetResizable(True)
        script_scroll.setFrameShape(QFrame.NoFrame)
        script_scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        script_scroll.setMinimumWidth(200)

        body = QHBoxLayout()
        body.setSpacing(8)
        body.addWidget(sections)
        body.addWidget(self.palette_scroll)
        body.addWidget(script_scroll, 1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 8, 12, 10)
        outer.setSpacing(4)
        outer.addLayout(header)
        outer.addWidget(self.said)
        outer.addWidget(self.variables)
        outer.addLayout(body, 1)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(100)
        from PyQt5.QtWidgets import QApplication
        if QApplication.instance() is not None:
            QApplication.instance().aboutToQuit.connect(self._timer.stop)
        self.refresh()

    # --- the program ---------------------------------------------------------

    def by_ident(self, ident):
        widget = self.known.get(ident)
        try:
            widget.isVisible()          # one taken away and deleted by Qt raises here
        except (AttributeError, RuntimeError):
            return None
        return widget

    def widgets(self, where=None) -> list:
        """Every step's BlockWidget, depth first, in program order."""
        out = []
        for widget in (where or self.script).blocks():
            out.append(widget)
            for inside in widget.lists():
                out += self.widgets(inside)
        return out

    def show_section(self, section):
        heading = self.section_titles[section]
        self.palette_scroll.verticalScrollBar().setValue(heading.y())

    def _palette_clicked(self, kind):
        if BLOCKS[kind][1] not in VALUE_SHAPES:
            self.add(kind, self.script, len(self.program))

    def add(self, kind, into, index):
        if kind not in BLOCKS or BLOCKS[kind][1] in VALUE_SHAPES:
            return
        into.insert(index, BlockWidget(cat.new_block(kind), self))
        self.changed()

    def fill(self, slot, kind):
        """A new value block of `kind` into `slot`."""
        if kind not in BLOCKS or not slot.accepts(kind):
            return
        slot.take_value()
        slot._put(BlockWidget(cat.new_block(kind), self))
        self.changed()

    def move(self, ident, into, index):
        widget = self.by_ident(ident)
        if widget is None or widget.shape in VALUE_SHAPES or _inside(into, widget):
            return
        source = widget.parent()
        if source is into and into.program.index(widget.block) < index:
            index -= 1
        source.take(widget)
        into.insert(index, widget)
        self.changed()

    def move_value(self, ident, slot):
        widget = self.by_ident(ident)
        if widget is None or widget.slot is None or widget.slot is slot \
                or not slot.accepts(widget.kind) or _inside(slot, widget):
            return
        widget.slot.take_value()
        slot.take_value()
        slot._put(widget)
        self.changed()

    def remove(self, widget):
        if widget.slot is not None:
            widget.slot.take_value()
        else:
            widget.parent().take(widget)
        widget.deleteLater()
        self.changed()

    def clear(self):
        for widget in self.script.blocks():
            self.script.take(widget)
            widget.deleteLater()
        self.changed()

    def changed(self, refresh=True):
        self._write()
        if refresh:
            # Blocks just made have had no report: draw this one for them too.
            self._seen = None
            self.refresh()

    def _read(self) -> list:
        try:
            program = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return []
        return [b for b in program if cat.sound(b)] if isinstance(program, list) else []

    def _write(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + '.tmp')
            tmp.write_text(json.dumps(self.program, indent=1), encoding='utf-8')
            os.replace(tmp, self.path)
        except OSError:
            pass

    def variable_names(self) -> list:
        names = {cat.DEFAULT_VARIABLE}
        for widget in self.widgets():
            for slot in widget.all_slots():
                if slot.spec[0] == 'var' and slot.block.get(slot.name):
                    names.add(str(slot.block[slot.name]))
        return sorted(names)

    # --- running it ----------------------------------------------------------------

    def with_ids(self) -> list:
        """The program as the engine runs it: a copy, each step with its block's id."""
        ids = {id(w.block): w.ident for w in self.widgets()}

        def stamp(blocks, copies):
            for block, copied in zip(blocks, copies):
                copied['id'] = ids.get(id(block))
                for inside in ('body', 'else'):
                    if inside in block:
                        stamp(block[inside], copied[inside])
            return copies
        return stamp(self.program, copy.deepcopy(self.program))

    def run(self):
        self.engine.run(self.with_ids())

    def stop(self):
        self.engine.stop()

    def refresh(self):
        report = self.engine.report()
        if report == self._seen:
            return
        self._seen = report
        self.said.setText(report['said'] if report['ready'] else report['gate'])
        values = report.get('variables') or {}
        self.variables.setText('   '.join(f'{k} = {v}' for k, v in sorted(values.items())))
        self.variables.setVisible(bool(values))
        self.run_button.setEnabled(report['ready'])
        running = report['block'] if report['running'] else None
        offers = {'thing': report.get('things', []), 'kind': report.get('kinds', []),
                  'phrase': [(p, p) for p in report.get('phrases', [])],
                  'var': [(n, n) for n in self.variable_names()]}
        for widget in self.widgets():
            widget.set_running(widget.ident == running)
            for slot in widget.all_slots():
                if slot.spec[0] in offers:
                    slot.offer(offers[slot.spec[0]])


def _inside(target, widget) -> bool:
    """Whether `target` is `widget` or inside it (a block dropped into itself)."""
    parent = target
    while parent is not None:
        if parent is widget:
            return True
        parent = parent.parent()
    return False


# --- in the window ------------------------------------------------------------------

BUTTON_TEXT = 'BLOCK CODE'
BUTTON_TIP = 'Make a program of blocks that moves the arm'
# The ARM VIEW's share of the width while the blocks are out: the palette
# and the program need more than the mission pane's half (at 1366 wide,
# the program had about 200 px of it, 2026-11-28).
ARM_VIEW_SHARE = 0.4


def add_to(shell, engine, home, switch=lambda: None) -> BlockPane:
    """The pane in the mission pane's place, shown by BLOCK CODE in that pane's title row.

    `switch()` is the station's own BLOCK CODE (arm_station's ui/block_code.py),
    whose button Lite hides (laptop.py): it is what lets the program's feed
    reach the CONTROLS, and it is switched on and off with the pane. Asked
    for at each press, not here: station_app makes it after the window is
    first shown, which is when this runs. Going to the blocks brings the
    ARM VIEW out on the left, as CHOOSE A MISSION does, and folds CONTROLS
    to its title row, for the pane's room; MISSIONS puts CONTROLS back as it
    was, and stops a program running.
    """
    ops = shell.ops_view
    split, missions = ops.split, ops.mission_panel
    pane = BlockPane(engine, home)
    split.insertWidget(split.indexOf(missions) + 1, pane)
    split.setCollapsible(split.indexOf(pane), False)
    pane.hide()
    button = QPushButton(BUTTON_TEXT)
    button.setObjectName('liteBlockCode')
    button.setToolTip(BUTTON_TIP)
    button.setFocusPolicy(Qt.NoFocus)
    missions.add_beside_corner(button)
    state = {'controls_folded': None, 'sizes': None}

    def fit_split(_retracted=None):
        """The ARM VIEW ARM_VIEW_SHARE of the width, or its tab's, and the blocks the rest.

        Also after the station's own _on_arm_view_retracted, which evens the
        splitter out for its two panes whenever the ARM VIEW is folded or
        unfolded, and knows nothing of this third one.
        """
        try:
            if not pane.isVisible():
                return
        except RuntimeError:        # Qt has destroyed it: the window is closing
            return
        total = sum(split.sizes())
        sizes = [0] * split.count()
        arm = split.indexOf(ops.arm_panel)
        sizes[arm] = (ops.arm_panel.width() if ops.arm_panel.retracted
                      else int(total * ARM_VIEW_SHARE))
        sizes[split.indexOf(pane)] = total - sizes[arm]
        split.setSizes(sizes)

    def show(blocks: bool):
        if pane.isVisible() == blocks:
            return
        if blocks:
            state['sizes'] = split.sizes()
        missions.setVisible(not blocks)
        pane.setVisible(blocks)
        station = switch()
        if station is not None and station.on != blocks:
            station.toggle()
        panel = ops.control_panel
        if blocks:
            # The arm on the left, as CHOOSE A MISSION brings it out.
            ops.arm_panel.set_retracted(False)
            fit_split()
            state['controls_folded'] = panel.collapsed
            panel.set_collapsed(True)
        else:
            if state['sizes'] is not None:
                split.setSizes(state['sizes'])
            engine.stop()
            if state['controls_folded'] is not None:
                panel.set_collapsed(state['controls_folded'])
    ops.arm_panel.retracted_changed.connect(lambda r: QTimer.singleShot(0, fit_split))
    button.clicked.connect(lambda: show(True))
    pane.back_requested.connect(lambda: show(False))
    pane.show_blocks = show
    pane.open_button = button
    return pane
