"""The MISSION LOG strip along the bottom of the Ops window.

Collapsed it shows what is wrong right now, or that all is well, and under
that the newest thing that happened. Expanded it shows the history of
everything that has changed, each line with the time it happened.

Every message explains itself. A click on the line at the top, on the
newest line under it, or on any line of the history shows what THAT message
means, in words that tell a child what to DO, in a box under the line at the
top; a second click on the same message hides it. The history line being
explained stays lit. Until 2026-11-11 a ? button in the title row explained
only the line at the top (the operator: "it only tells what the current
message means. is there a way to instead select a specific message in the
log to read what it means?"). The title row says to click instead.

Two kinds of line reach the history: changes in the supervisor's diagnostics
(`apply_findings`), and events the station sees for itself - cameras coming
and going, the camera computer restarting, mission steps (`note`). See
health/log_model.py.

Help is inline rather than a dialog. A modal box in front of a seven-year-old
mid-mission is a thing to dismiss before they can carry on, and it would also
be the one part of this widget a headless test could not drive.
"""

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QBrush, QColor
from PyQt5.QtWidgets import QLabel, QListWidget, QVBoxLayout, QWidget

from arm_station.health import codes
from arm_station.health.log_model import LogModel, clock_text
from arm_station.ui.expandable import ExpandablePanel
from arm_station.ui.theme import PALETTE

IDLE_TEXT = 'Waiting for the arm...'

# In the title row, where the ? button was.
HINT_TEXT = 'Click a message to see what it means'
MESSAGE_TIP = 'Click to see what this means'
STARTING_UP_TEXT = 'The station is still starting up.'

# What the help box explains: the line at the top, whatever it says now.
# Anything else it explains is the LogEntry that was clicked.
CURRENT = object()

# Where a history row keeps its LogEntry.
ENTRY_ROLE = Qt.UserRole

# The history's newest row is drawn in this, the rest in the list's grey,
# so what just happened stands out from what went before (2026-11-21; the
# newest line under the line at the top is lit the same way, in space.qss).
# The row carries its own colour because a stylesheet selector cannot pick
# one row of a QListWidget; it is the palette's, so the theme still owns it.
NEWEST_COLOUR = PALETTE['text']


class ClickableLabel(QLabel):
    """A line of text that says when it is clicked, and looks it."""

    clicked = pyqtSignal()

    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(MESSAGE_TIP)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            event.accept()
            self.clicked.emit()
            return
        super().mousePressEvent(event)


class FittingLabel(QLabel):
    """A word-wrapped label that keeps the height all its lines need.

    A box layout gives a wrapped QLabel no more than one line's height when
    a sibling has the stretch: with the MISSION LOG expanded, the history
    list took the room and the help box got 29 px where its two lines needed
    45 (measured offscreen at 700 px wide, 2026-11-11, at HEAD as well).
    """

    def setText(self, text) -> None:
        super().setText(text)
        self._fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        need = self.heightForWidth(self.width())
        if need > 0 and need != self.minimumHeight():
            self.setMinimumHeight(need)


class LogStrip(ExpandablePanel):

    def __init__(self, catalog=None, clock=None, parent=None):
        super().__init__('MISSION LOG', collapsed_height=140, parent=parent)

        self.model = (LogModel(catalog) if clock is None
                      else LogModel(catalog, clock=clock))
        self._current_entry = None
        # CURRENT, a LogEntry, or None while the help box is shut.
        self._explained = None

        self.hint_label = QLabel(HINT_TEXT)
        self.hint_label.setObjectName('logHint')
        self.add_header_widget(self.hint_label)

        self.message_label = ClickableLabel(IDLE_TEXT)
        self.message_label.setObjectName('logMessage')
        self.message_label.setWordWrap(True)
        self.message_label.clicked.connect(self.explain_current)
        self._set_level(codes.OK)

        # The newest line in the history, so that what is going on is
        # visible without expanding - a camera dropping out or a mission step
        # changing, not only what the supervisor thinks of the arm.
        self.latest_label = ClickableLabel('')
        self.latest_label.setObjectName('logLatest')
        self.latest_label.clicked.connect(self.explain_latest)

        self.help_label = FittingLabel()
        self.help_label.setObjectName('logHelp')
        self.help_label.setWordWrap(True)
        self.help_label.setVisible(False)

        summary = QWidget()
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(0, 0, 0, 0)
        summary_layout.setSpacing(4)
        summary_layout.addWidget(self.message_label)
        summary_layout.addWidget(self.latest_label)
        summary_layout.addWidget(self.help_label)
        self.set_summary_widget(summary)

        self.history = QListWidget()
        self.history.setObjectName('logHistory')
        # One row lit at a time: the one the help box explains.
        self.history.setSelectionMode(QListWidget.SingleSelection)
        self.history.setFocusPolicy(Qt.NoFocus)
        self.history.viewport().setCursor(Qt.PointingHandCursor)
        self.history.setToolTip(MESSAGE_TIP)
        self.history.itemClicked.connect(self._on_row_clicked)
        self.set_detail_widget(self.history)

    # --- input ------------------------------------------------------------

    def apply_findings(self, findings) -> None:
        """Fold in one diagnostics message and render the result."""
        self._add_to_history(self.model.update(findings))

        worst = self.model.worst()
        if worst is None:
            return

        self._current_entry = worst
        self.message_label.setText(worst.title)
        self._set_level(worst.level)
        if self.help_visible and self._explained is CURRENT:
            self._render_help()

    def note(self, subsystem: str, code: str, level: str = codes.OK,
             **values) -> None:
        """Log something the station saw happen. History only."""
        self._add_to_history([self.model.note(subsystem, code, level, **values)])

    def note_power(self, state: str) -> None:
        """Log a camera Pi power state, if it is one worth a line."""
        entry = self.model.note_power(state)
        if entry is not None:
            self._add_to_history([entry])

    def note_arm_power(self, state: str) -> None:
        """Log a real-arm power state, if it is worth a line and is news."""
        entry = self.model.note_arm_power(state)
        if entry is not None:
            self._add_to_history([entry])

    @staticmethod
    def line_for(entry) -> str:
        """One history row: `2:05 PM   STEP 2 OF 5`."""
        return f'{clock_text(entry.at)}   {entry.title}'

    def _add_to_history(self, entries) -> None:
        for entry in entries:
            # Newest first: the thing that just happened is the thing a child
            # is looking for, and it is then never below the fold.
            self.history.insertItem(0, self.line_for(entry))
            self.history.item(0).setData(ENTRY_ROLE, entry)
        while self.history.count() > len(self.model.entries):
            self.history.takeItem(self.history.count() - 1)
        self._light_newest()
        if self.model.entries:
            self.latest_label.setText(self.line_for(self.model.entries[-1]))

    def _light_newest(self) -> None:
        """Draw row 0 in NEWEST_COLOUR, and every older row in the list's own."""
        newest = QBrush(QColor(NEWEST_COLOUR))
        for row in range(self.history.count()):
            self.history.item(row).setData(
                Qt.ForegroundRole, newest if row == 0 else None)

    def entry_at(self, row: int):
        """The LogEntry history row `row` shows (0 is the newest)."""
        item = self.history.item(row)
        return None if item is None else item.data(ENTRY_ROLE)

    # --- help -------------------------------------------------------------

    @property
    def help_visible(self) -> bool:
        """Whether help is switched on, which is not the same as on screen.

        isVisible() is false whenever ANY ancestor is unshown, so it answers
        "is this on a visible window" rather than "did someone open this".
        Using it here made apply_findings quietly stop refreshing the help
        text, and it reported the wrong thing for every widget built before
        its window is shown.
        """
        return not self.help_label.isHidden()

    @property
    def explained(self):
        """CURRENT, the LogEntry the help box explains, or None when shut."""
        return self._explained if self.help_visible else None

    def explain(self, what) -> None:
        """Explain `what` (CURRENT or a LogEntry); explaining it again shuts the box.

        `is`, not `==`: two lines with the same words at the same minute
        are still two lines, and a click on the other one explains it.
        """
        if what is None or (self.help_visible and self._explained is what):
            self.set_help_visible(False)
            return
        self._explained = what
        self._render_help()
        self.help_label.setVisible(True)
        self._light_row()

    def explain_current(self) -> None:
        """The line at the top was clicked."""
        self.explain(CURRENT)

    def explain_latest(self) -> None:
        """The newest line, under it, was clicked."""
        if self.model.entries:
            self.explain(self.model.entries[-1])

    def explain_row(self, row: int) -> None:
        """History row `row` was clicked (0 is the newest)."""
        entry = self.entry_at(row)
        if entry is not None:
            self.explain(entry)

    def _on_row_clicked(self, item) -> None:
        self.explain_row(self.history.row(item))

    def toggle_help(self) -> None:
        """Explain the line at the top, or shut the box, as the ? button did."""
        self.set_help_visible(not self.help_visible)

    def set_help_visible(self, visible: bool) -> None:
        if visible:
            if not self.help_visible:
                self.explain(CURRENT)
            return
        self._explained = None
        self.help_label.setVisible(False)
        self._light_row()

    def _light_row(self) -> None:
        """Light the history row being explained, and no other."""
        wanted = self.explained
        self.history.clearSelection()
        if wanted is None or wanted is CURRENT:
            return
        for row in range(self.history.count()):
            if self.entry_at(row) is wanted:
                self.history.item(row).setSelected(True)
                return

    def _render_help(self) -> None:
        current = self._explained is CURRENT
        entry = self._current_entry if current else self._explained
        if entry is None:
            self.help_label.setText(STARTING_UP_TEXT)
            return

        text = entry.detail or f'No help has been written for {entry.code} yet.'
        if entry.manual_page is not None:
            text = f'{text}  (Manual page {entry.manual_page})'
        # A line from the history is not the one just above the box: say
        # which it is.
        if not current:
            text = f'{entry.title}: {text}'
        self.help_label.setText(text)

    # --- presentation -----------------------------------------------------

    def _set_level(self, level: str) -> None:
        """Drive colour from a Qt property so the palette stays in the qss.

        Qt does not restyle on a property change by itself - the widget has to
        be unpolished and repolished or the new selector never applies. That
        silence is exactly the failure test_theme.py exists to catch.
        """
        self.message_label.setProperty('level', level)
        self.message_label.style().unpolish(self.message_label)
        self.message_label.style().polish(self.message_label)

    @property
    def level(self) -> str:
        return self.message_label.property('level')
