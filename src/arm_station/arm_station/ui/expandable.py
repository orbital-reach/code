"""A titled panel that can grow to show more.

Written as a base class because three panels in the Ops window want the same
behaviour and the roadmap asks for one implementation of it, not three. The
mission panel and the arm view inherit this later.

Expanding hides and shows a detail widget rather than animating a height.
There is no animation on purpose: it is one less thing to be mid-flight when a
test asserts, and the Pi has better uses for its frames.
"""

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                             QVBoxLayout, QWidget)

# Qt's own "no maximum". Set literally because QWIDGETSIZE_MAX is not exposed
# through PyQt5's Python API.
UNLIMITED_HEIGHT = 16777215

EXPAND_GLYPH = '▲'     # up triangle: "grow upward"
COLLAPSE_GLYPH = '▼'


class ExpandablePanel(QFrame):

    expanded_changed = pyqtSignal(bool)

    def __init__(self, title: str, collapsed_height: int = 140, parent=None):
        super().__init__(parent)
        self.setObjectName('panel')

        self._collapsed_height = collapsed_height
        self._expanded = False
        self._detail_widget = None

        self.title_label = QLabel(title)
        self.title_label.setObjectName('panelTitle')

        self.expand_button = QPushButton(EXPAND_GLYPH)
        self.expand_button.setObjectName('panelButton')
        self.expand_button.setFlat(True)
        self.expand_button.clicked.connect(self.toggle_expanded)

        self._header = QHBoxLayout()
        self._header.setContentsMargins(0, 0, 8, 0)
        self._header.setSpacing(4)
        self._header.addWidget(self.title_label)
        self._header.addStretch(1)
        self._header.addWidget(self.expand_button)

        self._body = QVBoxLayout()
        self._body.setContentsMargins(10, 0, 10, 8)
        self._body.setSpacing(6)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addLayout(self._header)
        outer.addLayout(self._body, 1)

        self._apply_expanded()

    # --- assembly, for subclasses ----------------------------------------

    def add_header_button(self, text: str, name: str = 'panelButton') -> QPushButton:
        """Add a button left of the expand button, which stays rightmost."""
        button = QPushButton(text)
        button.setObjectName(name)
        button.setFlat(True)
        self.add_header_widget(button)
        return button

    def add_header_widget(self, widget: QWidget) -> QWidget:
        """Add any widget left of the expand button, which stays rightmost."""
        self._header.insertWidget(self._header.count() - 1, widget)
        return widget

    def set_summary_widget(self, widget: QWidget) -> None:
        """Always visible, expanded or not."""
        self._body.insertWidget(0, widget)

    def set_detail_widget(self, widget: QWidget) -> None:
        """Visible only when expanded."""
        self._detail_widget = widget
        self._body.addWidget(widget, 1)
        self._apply_expanded()

    # --- state ------------------------------------------------------------

    @property
    def expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool) -> None:
        expanded = bool(expanded)
        if expanded == self._expanded:
            return
        self._expanded = expanded
        self._apply_expanded()
        self.expanded_changed.emit(expanded)

    def toggle_expanded(self) -> None:
        self.set_expanded(not self._expanded)

    def _apply_expanded(self) -> None:
        if self._detail_widget is not None:
            self._detail_widget.setVisible(self._expanded)
        self.setMaximumHeight(
            UNLIMITED_HEIGHT if self._expanded else self._collapsed_height)
        self.expand_button.setText(
            COLLAPSE_GLYPH if self._expanded else EXPAND_GLYPH)
        self.expand_button.setToolTip(
            'Show less' if self._expanded else 'Show more')
