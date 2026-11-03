"""The ARM VIEW drawer: a panel that folds against the side of the window.

The arm view is the one panel whose usefulness changes minute to minute. Lining
a grasp up, it wants half the screen; reading a mission's instructions, it wants
none. So it retracts against whichever edge it lives on - `arm_view_side`, the
same setting that already decides which side it sits on - and a tab stays behind
to pull it back out.

**It folds sideways, not downwards**, which is why this is not the control
panel's collapse. The controls sit in a row of their own and folding them
upward gives their height to the mission panel; the arm view shares a row, so
the space it gives up has to go to its neighbour horizontally.

**The tab stays on the edge the panel came from.** An operator who retracted it
on the left looks for it on the left. That sounds obvious and is exactly the
kind of thing that gets lost when a panel is rebuilt rather than hidden - so
the drawer hides its body and keeps the tab, rather than being removed from the
splitter and put back.

**Nothing here knows what is inside it.** The body is whatever widget it was
handed - the RViz embed since D-018, and D-004's custom `/joint_states` view if
that is ever needed instead. That is the whole reason this is a drawer around a
widget rather than a drawer that draws an arm.
"""

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                             QSizePolicy, QVBoxLayout, QWidget)

# The glyph points the way the panel will go, which is the convention the log
# strip and the control panel already use for up and down.
RETRACT_LEFT = '◀'     # left triangle
RETRACT_RIGHT = '▶'

# What is left when it is retracted: enough to grab, not enough to matter.
TAB_WIDTH = 26

PANEL_TITLE = 'ARM VIEW'
TAB_TOOLTIP_OUT = 'Show the arm view'
TAB_TOOLTIP_IN = 'Tuck the arm view away'

SIDES = ('left', 'right')


class ArmViewDrawer(QFrame):
    """A titled panel that retracts against `side` and leaves a tab behind."""

    retracted_changed = pyqtSignal(bool)

    def __init__(self, body=None, side: str = 'left', title: str = PANEL_TITLE,
                 parent=None):
        super().__init__(parent)
        self.setObjectName('panel')

        self.side = side if side in SIDES else 'left'
        self._retracted = False

        self.title_label = QLabel(title)
        self.title_label.setObjectName('panelTitle')

        self.toggle_button = QPushButton()
        self.toggle_button.setObjectName('drawerTab')
        self.toggle_button.setFlat(True)
        self.toggle_button.setFixedWidth(TAB_WIDTH - 6)
        self.toggle_button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.toggle_button.clicked.connect(self.toggle_retracted)

        self.body = body if body is not None else QWidget()

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(4)
        header.addWidget(self.title_label)
        header.addStretch(1)
        self._header = header

        # A line under the title row, for whoever fills the drawer to say
        # something about the controls they put in it - why one is greyed,
        # say. Hidden while there is nothing to say.
        self.notice_label = QLabel('')
        self.notice_label.setObjectName('armViewNotice')
        self.notice_label.setWordWrap(True)
        self.notice_label.setVisible(False)

        self.content = QWidget()
        content_layout = QVBoxLayout(self.content)
        content_layout.setContentsMargins(8, 4, 8, 8)
        content_layout.setSpacing(6)
        content_layout.addLayout(header)
        content_layout.addWidget(self.notice_label)
        content_layout.addWidget(self.body, 1)

        # The tab is OUTSIDE the content, so hiding the content leaves it.
        # That is what keeps the handle on the edge it was pulled from.
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        if self.side == 'left':
            outer.addWidget(self.content, 1)
            outer.addWidget(self.toggle_button)
        else:
            outer.addWidget(self.toggle_button)
            outer.addWidget(self.content, 1)

        self._apply()

    # --- state ------------------------------------------------------------

    @property
    def retracted(self) -> bool:
        return self._retracted

    def set_retracted(self, retracted: bool) -> None:
        retracted = bool(retracted)
        if retracted == self._retracted:
            return
        self._retracted = retracted
        self._apply()
        self.retracted_changed.emit(retracted)

    def toggle_retracted(self) -> None:
        self.set_retracted(not self._retracted)

    def add_header_widget(self, widget) -> None:
        """Put `widget` at the right of the title row.

        The drawer still knows nothing of what it holds: whoever fills it
        brings their own controls, as the station does with CLEAR SCAN.
        """
        self._header.addWidget(widget)

    def set_notice(self, text: str) -> None:
        """Say `text` under the title row; an empty one hides the line."""
        self.notice_label.setText(text)
        self.notice_label.setVisible(bool(text))

    def set_body(self, body) -> None:
        """Swap what is inside, without touching the drawer around it."""
        layout = self.content.layout()
        layout.replaceWidget(self.body, body)
        self.body.setParent(None)
        self.body.deleteLater()
        self.body = body

    # --- drawing ----------------------------------------------------------

    def _apply(self) -> None:
        self.content.setVisible(not self._retracted)
        if self._retracted:
            self.setFixedWidth(TAB_WIDTH)
        else:
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)      # Qt's own "no maximum"

        # Pointing the way it will GO, not the way it came from: retracted,
        # the arrow points back out into the window.
        if self.side == 'left':
            glyph = RETRACT_RIGHT if self._retracted else RETRACT_LEFT
        else:
            glyph = RETRACT_LEFT if self._retracted else RETRACT_RIGHT
        self.toggle_button.setText(glyph)
        self.toggle_button.setToolTip(
            TAB_TOOLTIP_OUT if self._retracted else TAB_TOOLTIP_IN)
