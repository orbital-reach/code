"""The card a scan opens: a window of its own over the cameras (D-052).

A student taps a green tag on a camera tile (`camera_view.CamerasPanel.scan`)
and this window comes up over the cameras window with what a teacher wrote
about the thing (objects/model.py): its name, what kind of thing it is, its
picture, a few facts, and where it was found. LISTEN reads it aloud through
the sound node, as a mission page's does (D-033). CLOSE, or another scan,
replaces it; there is only ever one card.

**A tag nobody has written about still gets a card**, the name from
arm_vision's tags.yaml and a line saying so: a scan that answered nothing
would read as broken.

**Its object's sound plays while it is open** (D-062): `shown` and
`closed` reach the sound node, which plays it once in full from the start,
quiets every other object's, and after CLOSE keeps it quiet until it is
scanned again.
"""

from PyQt5.QtCore import QSize, Qt, pyqtSignal
from PyQt5.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                             QSizePolicy, QVBoxLayout, QWidget)

from arm_station.cameras import tags as tag_views
from arm_station.objects import model
from arm_station.sound import state as sound_state
from arm_station.ui.icons import ICON_SIZE, speaker_icon, stop_icon
from arm_station.ui.pictures import PictureLabel

WINDOW_TITLE = 'Scanned!'
LISTEN_TEXT = 'LISTEN'
STOP_TEXT = 'STOP'
CLOSE_TEXT = 'CLOSE'
NOTHING_WRITTEN = 'Nobody has written about this one yet.'
CARD_SIZE = QSize(720, 640)


def found_line(scan) -> str:
    """'Found by the Wrist camera, 23 cm away.' The distance only when measured."""
    words = f'Found by the {scan.camera_label} camera'
    if scan.distance_m is not None:
        words += f', {tag_views.distance_text(scan.distance_m)} away'
    return words + '.'


class ObjectCard(QWidget):
    """One scanned thing, in its own window."""

    speak_requested = pyqtSignal(str)
    stop_speaking_requested = pyqtSignal()
    # A scan put tag N's card up (each scan, even of the one already up),
    # and the card was closed (D-062).
    shown = pyqtSignal(int)
    closed = pyqtSignal()

    def __init__(self, parent=None):
        # A window of its own, kept above its parent (the cameras window).
        super().__init__(parent, Qt.Window | Qt.WindowStaysOnTopHint)
        self.setObjectName('objectCard')
        self.setWindowTitle(WINDOW_TITLE)
        self.resize(CARD_SIZE)
        self._scan = None
        self._object = None
        self._sound = sound_state.NO_VOICE

        self.name_label = QLabel('')
        self.name_label.setObjectName('objectName')
        self.name_label.setWordWrap(True)
        self.kind_label = QLabel('')
        self.kind_label.setObjectName('objectKind')
        self.kind_label.setWordWrap(True)
        self.picture = PictureLabel()
        self.picture.setObjectName('objectPicture')
        self.facts_label = QLabel('')
        self.facts_label.setObjectName('objectFacts')
        self.facts_label.setWordWrap(True)
        self.facts_label.setTextFormat(Qt.PlainText)
        self.facts_label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.facts_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        self.found_label = QLabel('')
        self.found_label.setObjectName('objectFound')
        self.found_label.setWordWrap(True)

        self.speak_button = QPushButton(LISTEN_TEXT)
        self.speak_button.setObjectName('objectSpeak')
        self.speak_button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.speak_button.clicked.connect(self._on_speak)
        self.close_button = QPushButton(CLOSE_TEXT)
        self.close_button.setObjectName('objectClose')
        self.close_button.clicked.connect(self.close)

        frame = QFrame()
        frame.setObjectName('objectCardFrame')
        inner = QVBoxLayout(frame)
        inner.setContentsMargins(18, 14, 18, 14)
        inner.setSpacing(8)
        inner.addWidget(self.name_label)
        inner.addWidget(self.kind_label)
        inner.addWidget(self.picture, 1)
        inner.addWidget(self.facts_label)
        inner.addWidget(self.found_label)
        buttons = QHBoxLayout()
        buttons.addWidget(self.speak_button)
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)
        inner.addLayout(buttons)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(frame)
        self._draw_voice()

    # --- what it shows ------------------------------------------------------

    @property
    def scan(self):
        return self._scan

    def show_scan(self, scan, obj=None, picture_path=None) -> None:
        """Fill the card for `scan` (cameras/tags.Scan) and bring it up.

        `obj` is the teacher's ScanObject for that tag, or None.
        """
        if self._sound == sound_state.SPEAKING:
            self.stop_speaking_requested.emit()
        self._scan, self._object = scan, obj
        self.name_label.setText(obj.name if obj else scan.name)
        kind = obj.kind if obj else ''
        self.kind_label.setText(kind)
        self.kind_label.setVisible(bool(kind))
        self.picture.set_path(picture_path)
        self.picture.setVisible(self.picture.has_picture)
        facts = obj.facts if obj else ()
        self.facts_label.setText('\n\n'.join(facts) if facts else NOTHING_WRITTEN)
        self.found_label.setText(found_line(scan))
        self.setWindowTitle(f'{WINDOW_TITLE}  {self.name_label.text()}')
        self.show()
        self.raise_()
        self.activateWindow()
        self.shown.emit(int(scan.tag_id))

    def words(self) -> str:
        """What LISTEN reads."""
        if self._scan is None:
            return ''
        if self._object is not None:
            return model.card_words(self._object, found_line(self._scan))
        return f'{self._scan.name}. {NOTHING_WRITTEN} {found_line(self._scan)}'

    # --- LISTEN, as mission_panel's ------------------------------------------

    def set_sound_state(self, state: str) -> None:
        self._sound = state
        self._draw_voice()

    def _draw_voice(self) -> None:
        speaking = self._sound == sound_state.SPEAKING
        self.speak_button.setVisible(self._sound in sound_state.VOICE_STATES)
        self.speak_button.setText(STOP_TEXT if speaking else LISTEN_TEXT)
        self.speak_button.setIcon(stop_icon() if speaking else speaker_icon())

    def _on_speak(self) -> None:
        if self._sound == sound_state.SPEAKING:
            self.stop_speaking_requested.emit()
        else:
            self.speak_requested.emit(self.words())

    def closeEvent(self, event):                                     # noqa: N802
        if self._sound == sound_state.SPEAKING:
            self.stop_speaking_requested.emit()
        if self.isVisible():
            self.closed.emit()
        super().closeEvent(event)
