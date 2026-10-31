"""The mission editor's lighting section: how the room is lit for a mission.

D-030 has the design; docs/led-strips/ the hardware. A mission has no
lighting of its own unless the teacher ticks "Give this mission its own
lighting": then it saves none, and follows the station's dim white, including
after that is retuned inside the enclosure. Missions only store colours
somebody chose.

**The colour picker is injected**, like the editor's file picker: a modal
dialog is the one thing a headless test cannot drive, so `pick_color` is a
plain callable defaulting to QColorDialog, and tests hand in their own.

**No blink faster than half a second a cycle.** The interval box stops at
0.5 s, because faster flashing can trigger seizures in people with
photosensitive epilepsy, and this is a whole room of children. The mission
file, the lights node and the firmware each refuse it as well.

**Strips this station does not have are kept.** A mission made in a trailer
with a ceiling strip, edited on a machine without one, still has the
ceiling's lighting when it goes back.

**The same section sets the lighting between missions**, in a window of its
own from the mission list's Options (`IdleLightingDialog`, 2026-10-30). Only
the tick box and the notes are worded differently.
"""

from PyQt5.QtCore import pyqtSignal, Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QCheckBox, QColorDialog, QDialog, QDialogButtonBox,
                             QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                             QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from arm_station.missions import model

SECTION_LABEL = 'Room lighting'
OWN_LIGHTING_TEXT = 'Give this mission its own lighting'
SAME_FOR_ALL_TEXT = 'Same for all strips'
ALL_STRIPS_LABEL = 'All strips'
BLINK_TEXT = 'Blink'
FADE_TEXT = 'Smooth fade'
CUSTOM_COLOR_TEXT = 'Custom...'
TEST_TEXT = 'TEST LIGHTS'
DEFAULT_NOTE = 'Off: the room is the station\'s usual dim white during this mission.'
NO_STRIPS_NOTE = ('This station has no LED strips set up. The lighting is still '
                  'saved, and shown on a station that has them.')

# The lighting between missions, from Options (2026-10-30).
IDLE_WINDOW_TITLE = 'Lighting between missions'
IDLE_OWN_TEXT = 'Choose the lighting between missions'
IDLE_DEFAULT_NOTE = 'Off: the room is the station\'s usual dim white between missions.'
IDLE_NO_STRIPS_NOTE = ('This station has no LED strips set up, so there is nothing '
                       'to light between missions.')

# The swatches offered first. ESTIMATED: chosen on a screen, and LEDs show
# colour differently, so check each on the real strips and adjust.
PRESETS = (
    ('White', (255, 255, 255)),
    ('Red', (255, 0, 0)),
    ('Orange', (255, 128, 0)),
    ('Yellow', (255, 220, 0)),
    ('Green', (0, 200, 0)),
    ('Teal', (0, 200, 200)),
    ('Blue', (0, 0, 255)),
    ('Purple', (150, 0, 255)),
    ('Pink', (255, 80, 160)),
)


def _ask_for_a_color(parent, current):
    """The real colour picker. Replaced wholesale in tests.

    Qt's own dialog, on the top-level window. GNOME's native one froze the
    station on 2026-10-12: it attached itself to the inner panel that asked
    (a native window, because the ARM VIEW embeds RViz), GNOME stacked it
    behind the Operations window, and the station sat waiting on a dialog
    nobody could see. docs/station-gui-testing.md section 4.
    """
    color = QColorDialog.getColor(
        QColor(*current), parent.window() if parent is not None else None,
        'Choose a colour', QColorDialog.DontUseNativeDialog)
    return (color.red(), color.green(), color.blue()) if color.isValid() else None


def _swatch_style(rgb) -> str:
    # The one colour named in widget code, because it is the content: the
    # colour being chosen. Borders and the rest are space.qss's.
    return 'background-color: #{:02X}{:02X}{:02X};'.format(*rgb)


class StripLightingRow(QWidget):
    """One strip's lighting, or every strip's at once."""

    changed = pyqtSignal()

    def __init__(self, label: str, pick_color, parent=None):
        super().__init__(parent)
        self.setObjectName('editorLightingRow')
        # A plain QWidget subclass paints no stylesheet background without this.
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._pick_color = pick_color
        self._color = model.DEFAULT_LIGHT_COLOR

        self.caption = QLabel(label)
        self.caption.setObjectName('editorCaption')
        self.swatch = QLabel()
        self.swatch.setObjectName('editorLightingSwatch')
        self.swatch.setFixedSize(28, 20)

        self.preset_buttons = []
        presets = QHBoxLayout()
        presets.setSpacing(3)
        for name, rgb in PRESETS:
            button = QPushButton()
            button.setObjectName('editorLightingPreset')
            button.setToolTip(name)
            button.setFixedSize(22, 22)
            button.setStyleSheet(_swatch_style(rgb))
            button.clicked.connect(lambda _checked=False, c=rgb: self.set_color(c))
            presets.addWidget(button)
            self.preset_buttons.append((name, button))
        self.custom_button = QPushButton(CUSTOM_COLOR_TEXT)
        self.custom_button.setObjectName('editorClearButton')
        self.custom_button.clicked.connect(self._choose_color)
        presets.addWidget(self.custom_button)
        presets.addStretch(1)

        self.brightness_box = QSpinBox()
        self.brightness_box.setObjectName('editorLightingBrightness')
        self.brightness_box.setRange(0, 100)
        self.brightness_box.setSuffix(' %')
        self.brightness_box.setToolTip('0 % is off')
        self.blink_box = QCheckBox(BLINK_TEXT)
        self.blink_box.setObjectName('editorLightingCheck')
        self.interval_box = QDoubleSpinBox()
        self.interval_box.setObjectName('editorLightingInterval')
        self.interval_box.setRange(model.MIN_BLINK_INTERVAL_S, model.MAX_BLINK_INTERVAL_S)
        self.interval_box.setSingleStep(0.5)
        self.interval_box.setDecimals(1)
        self.interval_box.setSuffix(' s')
        self.interval_box.setToolTip('One full on-and-off. Never faster than 0.5 s.')
        self.fade_box = QCheckBox(FADE_TEXT)
        self.fade_box.setObjectName('editorLightingCheck')
        self.blink_box.toggled.connect(self._blink_toggled)
        for box in (self.brightness_box, self.interval_box):
            box.valueChanged.connect(lambda _v: self.changed.emit())
        for box in (self.blink_box, self.fade_box):
            box.toggled.connect(lambda _on: self.changed.emit())

        settings = QHBoxLayout()
        settings.setSpacing(8)
        brightness_label = QLabel('Brightness')
        brightness_label.setObjectName('editorLightingLabel')
        settings.addWidget(brightness_label)
        settings.addWidget(self.brightness_box)
        settings.addSpacing(10)
        settings.addWidget(self.blink_box)
        settings.addWidget(self.interval_box)
        settings.addWidget(self.fade_box)
        settings.addStretch(1)

        header = QHBoxLayout()
        header.addWidget(self.swatch)
        header.addWidget(self.caption, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)
        layout.addLayout(header)
        layout.addLayout(presets)
        layout.addLayout(settings)
        self.set_value(model.StripLighting())

    @property
    def color(self) -> tuple[int, int, int]:
        return self._color

    def set_color(self, rgb) -> None:
        self._color = tuple(int(c) for c in rgb)
        self.swatch.setStyleSheet(_swatch_style(self._color))
        self.changed.emit()

    def _choose_color(self) -> None:
        chosen = self._pick_color(self, self._color)
        if chosen is not None:
            self.set_color(chosen)

    def _blink_toggled(self, on: bool) -> None:
        self.interval_box.setEnabled(on)
        self.fade_box.setEnabled(on)
        self.changed.emit()

    def set_value(self, lit: model.StripLighting) -> None:
        self.set_color(lit.color)
        self.brightness_box.setValue(round(lit.brightness * 100))
        self.interval_box.setValue(lit.blink.interval_s)
        self.fade_box.setChecked(lit.blink.fade)
        self.blink_box.setChecked(lit.blink.enabled)
        self._blink_toggled(lit.blink.enabled)

    def value(self) -> model.StripLighting:
        return model.StripLighting(
            color=self._color,
            brightness=self.brightness_box.value() / 100,
            blink=model.Blink(enabled=self.blink_box.isChecked(),
                              interval_s=round(self.interval_box.value(), 1),
                              fade=self.fade_box.isChecked()))


class LightingEditor(QWidget):
    """The whole lighting section. `strips` are (id, label) from lights.toml."""

    test_requested = pyqtSignal(object)   # a model.Lighting, or None

    def __init__(self, strips=(), parent=None, own_text=OWN_LIGHTING_TEXT,
                 default_note=DEFAULT_NOTE, no_strips_note=NO_STRIPS_NOTE):
        super().__init__(parent)
        self.pick_color = _ask_for_a_color
        self._strips = ()
        self._other_strips = ()   # in the mission, but not on this station
        self._default_note = default_note
        self._no_strips_note = no_strips_note

        self.section_caption = QLabel(SECTION_LABEL)
        self.section_caption.setObjectName('editorCaption')
        self.own_box = QCheckBox(own_text)
        self.own_box.setObjectName('editorLightingCheck')
        self.own_box.toggled.connect(self._refresh)
        self.note = QLabel()
        self.note.setObjectName('editorLightingNote')
        self.note.setWordWrap(True)
        self.same_box = QCheckBox(SAME_FOR_ALL_TEXT)
        self.same_box.setObjectName('editorLightingCheck')
        self.same_box.setChecked(True)
        self.same_box.toggled.connect(self._refresh)
        self.all_row = StripLightingRow(ALL_STRIPS_LABEL, self._pick)
        self.strip_rows = {}
        self._rows_box = QVBoxLayout()
        self._rows_box.setContentsMargins(0, 0, 0, 0)
        self._rows_box.setSpacing(10)
        self.test_button = QPushButton(TEST_TEXT)
        self.test_button.setObjectName('editorLightingTest')
        self.test_button.setToolTip('Show this lighting on the strips now, saved or not.')
        self.test_button.clicked.connect(lambda: self.test_requested.emit(self.value()))
        self._test_available = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.section_caption)
        layout.addWidget(self.own_box)
        layout.addWidget(self.note)
        layout.addWidget(self.same_box)
        layout.addWidget(self.all_row)
        layout.addLayout(self._rows_box)
        buttons = QGridLayout()
        buttons.addWidget(self.test_button, 0, 0)
        buttons.setColumnStretch(1, 1)
        layout.addLayout(buttons)

        self.set_strips(strips)
        self.load(None)

    def _pick(self, parent, current):
        # Late-bound, so a test that replaces pick_color after construction wins.
        return self.pick_color(parent, current)

    def set_strips(self, strips) -> None:
        """The strips this station has, as (id, label). Rebuilds the rows."""
        current = self.value() if hasattr(self, 'strip_rows') and self.strip_rows else None
        for row in self.strip_rows.values():
            self._rows_box.removeWidget(row)
            row.deleteLater()
        self._strips = tuple((str(i), str(label)) for i, label in strips)
        self.strip_rows = {}
        for strip_id, label in self._strips:
            row = StripLightingRow(label, self._pick)
            self._rows_box.addWidget(row)
            self.strip_rows[strip_id] = row
        if current is not None:
            self.load(current)
        self._refresh()

    def set_test_available(self, available: bool) -> None:
        """Whether this station can show lighting: it has a lights.toml."""
        self._test_available = bool(available)
        self._refresh()

    def load(self, lighting) -> None:
        """Fill the section from a mission's lighting; None means it has none."""
        own = lighting is not None
        lighting = lighting or model.Lighting()
        mine = {strip_id for strip_id, _ in self._strips}
        given = dict(lighting.strips)
        self._other_strips = tuple((i, lit) for i, lit in lighting.strips if i not in mine)
        self.all_row.set_value(lighting.all)
        for strip_id, row in self.strip_rows.items():
            row.set_value(given.get(strip_id, lighting.all))
        self.same_box.setChecked(lighting.same_for_all or not self._strips)
        self.own_box.setChecked(own)
        self._refresh()

    def value(self):
        """The mission's lighting, or None to follow the station's dim white."""
        if not self.own_box.isChecked():
            return None
        strips = tuple((i, row.value()) for i, row in self.strip_rows.items())
        return model.Lighting(
            same_for_all=self.same_box.isChecked() or not self._strips,
            all=self.all_row.value(),
            strips=strips + self._other_strips)

    def _refresh(self) -> None:
        own = self.own_box.isChecked()
        same = self.same_box.isChecked()
        self.note.setText(self._default_note if not own else (
            self._no_strips_note if not self._strips else ''))
        self.note.setVisible(bool(self.note.text()))
        self.same_box.setVisible(own and bool(self._strips))
        self.all_row.setVisible(own and (same or not self._strips))
        for row in self.strip_rows.values():
            row.setVisible(own and not same)
        self.test_button.setVisible(self._test_available)


class IdleLightingDialog(QDialog):
    """Options' lighting between missions: the lighting section, SAVE and CANCEL.

    Qt's own window on the top-level window, as every dialog here must be
    (docs/station-gui-testing.md section 4, "A native dialog hides behind the
    station"). Scrolls, because six strips each with their own row are taller
    than a small screen.
    """

    test_requested = pyqtSignal(object)   # a model.Lighting, or None

    def __init__(self, strips, can_test, lighting, parent=None):
        super().__init__(parent)
        self.setWindowTitle(IDLE_WINDOW_TITLE)
        self.editor = LightingEditor(strips, own_text=IDLE_OWN_TEXT,
                                     default_note=IDLE_DEFAULT_NOTE,
                                     no_strips_note=IDLE_NO_STRIPS_NOTE)
        self.editor.set_test_available(can_test)
        self.editor.load(lighting)
        self.editor.test_requested.connect(self.test_requested.emit)

        body = QWidget()
        inner = QVBoxLayout(body)
        inner.setContentsMargins(12, 12, 12, 12)
        inner.addWidget(self.editor)
        inner.addStretch(1)
        scroll = QScrollArea()
        scroll.setObjectName('editorScroll')   # the mission editor's look
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(body)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.save_button = self.buttons.button(QDialogButtonBox.Save)
        self.save_button.setText('SAVE')
        self.save_button.setObjectName('missionGoButton')
        self.cancel_button = self.buttons.button(QDialogButtonBox.Cancel)
        self.cancel_button.setText('CANCEL')
        self.cancel_button.setObjectName('missionBackButton')
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(scroll, 1)
        layout.addWidget(self.buttons)
        self.resize(720, 640)

    def value(self):
        """The lighting chosen, or None for the usual dim white."""
        return self.editor.value()


def run_dialog(dialog) -> bool:
    """Show `dialog` and wait for it: True if saved. Replaced wholesale in tests,
    because a modal window cannot be clicked headless."""
    return dialog.exec_() == QDialog.Accepted
