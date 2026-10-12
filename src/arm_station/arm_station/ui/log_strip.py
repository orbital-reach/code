"""The MISSION LOG strip along the bottom of the Ops window.

Collapsed it shows what is wrong right now, or that all is well, and under
that the newest thing that happened. Expanded it shows the history of
everything that has changed, each line with the time it happened. The help
button explains the current line in words that tell a child what to DO.

Two kinds of line reach the history: changes in the supervisor's diagnostics
(`apply_findings`), and events the station sees for itself - cameras coming
and going, the camera computer restarting, mission steps (`note`). See
health/log_model.py.

Help is inline rather than a dialog. A modal box in front of a seven-year-old
mid-mission is a thing to dismiss before they can carry on, and it would also
be the one part of this widget a headless test could not drive.
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QLabel, QListWidget, QVBoxLayout, QWidget

from arm_station.health import codes
from arm_station.health.log_model import LogModel, clock_text
from arm_station.ui.expandable import ExpandablePanel

IDLE_TEXT = 'Waiting for the arm...'

HELP_GLYPH = '?'


class LogStrip(ExpandablePanel):

    def __init__(self, catalog=None, clock=None, parent=None):
        super().__init__('MISSION LOG', collapsed_height=140, parent=parent)

        self.model = (LogModel(catalog) if clock is None
                      else LogModel(catalog, clock=clock))
        self._current_entry = None

        self.help_button = self.add_header_button(HELP_GLYPH, 'panelHelpButton')
        self.help_button.setToolTip('What does this mean?')
        self.help_button.clicked.connect(self.toggle_help)

        self.message_label = QLabel(IDLE_TEXT)
        self.message_label.setObjectName('logMessage')
        self.message_label.setWordWrap(True)
        self._set_level(codes.OK)

        # The newest line in the history, so that what is going on is
        # visible without expanding - a camera dropping out or a mission step
        # changing, not only what the supervisor thinks of the arm.
        self.latest_label = QLabel('')
        self.latest_label.setObjectName('logLatest')

        self.help_label = QLabel()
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
        self.history.setSelectionMode(QListWidget.NoSelection)
        self.history.setFocusPolicy(Qt.NoFocus)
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
        if self.help_visible:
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
        while self.history.count() > len(self.model.entries):
            self.history.takeItem(self.history.count() - 1)
        if self.model.entries:
            self.latest_label.setText(self.line_for(self.model.entries[-1]))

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

    def toggle_help(self) -> None:
        self.set_help_visible(not self.help_visible)

    def set_help_visible(self, visible: bool) -> None:
        if visible:
            self._render_help()
        self.help_label.setVisible(bool(visible))

    def _render_help(self) -> None:
        entry = self._current_entry
        if entry is None:
            self.help_label.setText('The station is still starting up.')
            return

        text = entry.detail or f'No help has been written for {entry.code} yet.'
        if entry.manual_page is not None:
            text = f'{text}  (Manual page {entry.manual_page})'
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
