"""The station's Volume slider, in the CONTROLS panel (2026-11-11).

The user: "can we add a slider in the controls gui that controls volume of
the gui?". It sits beside the flashlight's, under the sticks, and is the
same slider (ui/flashlight.py) in another colour. For the same reason it
**holds its value** and sends nothing on /joy: it asks for a level on
/station/sound/volume, and the sound node owns the speakers (contracts
invariant 5). sound/volume.py says what the level
does there: every sound the station makes, and nothing else on the machine.

`level_changed` goes out at every step of a drag, so the sound follows the
finger. `level_kept` goes out once the slider has been still for KEEP_AFTER_MS,
and the station saves that one (sound/volume.py's file), so a drag is one
write, not dozens.

Like the other controls it has a programmatic API that the mouse also
calls, `set_level`, for the tests and for the physical panel's volume
slider (docs/control-panel.md s3, Pot 1).
"""

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy

from arm_station.sound import volume
from arm_station.ui.flashlight import LevelSlider

TITLE = 'Volume'
OFF_TEXT = 'OFF'
# Sky blue, the knob's own colour: not the flashlight's yellow, so the two
# bars are not read as one thing.
SOUND_COLOUR = '#7dd3fc'
KEEP_AFTER_MS = 500


def level_text(level: float) -> str:
    """What the slider reads: OFF, or a percentage of the station's normal levels."""
    return OFF_TEXT if level <= 0.0 else f'{round(level * 100)}%'


class VolumeControl(QFrame):
    """The slider in a box with its name and its level."""

    # The operator moved it (or something did, through set_level).
    level_changed = pyqtSignal(float)
    # It has been still for KEEP_AFTER_MS at this level: keep it.
    level_kept = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        # The stick groups' box, so it reads as one of the controls.
        self.setObjectName('controlCluster')
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

        self.title_label = QLabel(TITLE)
        self.title_label.setObjectName('controlCaption')
        self.slider = LevelSlider(colour=SOUND_COLOUR)
        self.value_label = QLabel()
        self.value_label.setObjectName('controlCaption')
        self.value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        # Wide enough for "100%", so the slider does not shift as it reads.
        self.value_label.setMinimumWidth(
            self.value_label.fontMetrics().horizontalAdvance('100%') + 8)

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(10)
        row.addWidget(self.title_label)
        row.addWidget(self.slider, 1)
        row.addWidget(self.value_label)

        self._keep = QTimer(self)
        self._keep.setSingleShot(True)
        self._keep.setInterval(KEEP_AFTER_MS)
        self._keep.timeout.connect(self.keep_now)

        # The station's normal levels until the station says otherwise
        # (station_app.py sets the kept level before it listens).
        self.slider.set_level(volume.DEFAULT_LEVEL)
        self.value_label.setText(level_text(self.slider.level))
        self.slider.moved.connect(self._on_moved)

    @property
    def level(self) -> float:
        return self.slider.level

    def set_level(self, level: float) -> None:
        """Move the slider, as a finger on it does."""
        self.slider.set_level(level)

    @property
    def keeping(self) -> bool:
        """A level is waiting to be kept."""
        return self._keep.isActive()

    def keep_now(self) -> None:
        """Keep the level now rather than after the wait."""
        self._keep.stop()
        self.level_kept.emit(self.slider.level)

    def _on_moved(self, level: float) -> None:
        self.value_label.setText(level_text(level))
        self.level_changed.emit(level)
        self._keep.start()
