"""The page both windows show while SHUT DOWN runs (D-025).

It covers everything else, the controls included, so nothing is pressed while
the arm and the rest switch off. It is drawn from a
`power.shutdown.StationShutdown` and nothing else: a line for each device in
the run, in the words its own panel already uses for each state.

After a failure it offers the ways out, and decides none: the shell goes
back to the station, forces the rest off, or closes it. While a plain run
waits it offers FORCE SHUT DOWN, and while a forced one runs, CLOSE ANYWAY
(D-051).
"""

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                             QVBoxLayout, QWidget)

from arm_station.lights import plan as lights
from arm_station.power import shutdown as sd
from arm_station.ui.camera_view import POWER_STATUS
from arm_station.ui.control_panel import ARM_POWER_STATUS

# The button, in the mission pane's top-right corner, red (the operator's
# choice, 2026-10-12). It only says it was pressed; the shell asks first,
# because only it knows what is on and what the confirmation has to say.
SHUTDOWN_TEXT = 'SHUT DOWN'
# Only while a shut down is under way, behind its page. Never greyed for a
# busy node: pressing it says what is busy (D-051).
SHUTDOWN_BUSY_TIP = 'The station is already shutting down.'

TITLE = 'ARM STATION'
RUNNING_HEADLINE = 'SHUTTING DOWN'
FAILED_HEADLINE = 'COULD NOT SHUT DOWN'
DONE_HEADLINE = 'GOODBYE'
CLOSING_LINE = 'Then the station closes.'
FORCED_LINE = 'Forcing everything off. Then the station closes.'
FAILED_MESSAGE = ('The station is still open. A grown-up can go back to it, '
                  'force the rest off, or close it and leave the rest as it is.')
FORCED_FAILED_MESSAGE = ('Not everything could be switched off. A grown-up can '
                         'go back to the station, or close it and leave the '
                         'rest as it is.')
BACK_TEXT = 'BACK TO THE STATION'
CLOSE_TEXT = 'CLOSE ANYWAY'
FORCE_TEXT = 'FORCE SHUT DOWN'

DEVICE_NAMES = {sd.ARM: 'Real arm', sd.CAMERAS: 'Cameras', sd.LIGHTS: 'Room lights'}
PHASE_WORDS = {
    sd.WAITING: 'Waiting...',
    sd.OFF: 'Off.',
    sd.SKIPPED: 'Already off.',
}
SWITCHING_WORDS = 'Switching off...'
# Busy with something else when its turn came (D-051): switched off once
# that is done. Followed by the node's own words for what it is doing.
HOLDING_WORDS = 'Waiting for it to finish first.'
# A device whose turn never came, because the run stopped before it.
LEFT_WORDS = 'Not switched off.'
NO_ANSWER_WORDS = 'Its power control did not answer. Ask a grown-up.'
# Each device's panel words for its node's states.
# The lights have no panel of their own, so their words are here (D-030).
LIGHTS_POWER_STATUS = {
    lights.POWERING_OFF: 'Switching off...',
    lights.POWERING_ON: 'Switching on...',
    lights.OFF: 'Off.',
    lights.FAILED_OFF: 'Their plug did not switch off. Ask a grown-up.',
    lights.FAILED_ON: 'Their plug did not switch on. Ask a grown-up.',
}
STATUS = {sd.ARM: ARM_POWER_STATUS, sd.CAMERAS: POWER_STATUS,
          sd.LIGHTS: LIGHTS_POWER_STATUS}


def device_line(run, device) -> str:
    """`Real arm: Off.`, or '' for a device that is not in the run."""
    phase = run.phase(device)
    if phase is None:
        return ''
    if phase == sd.FAILED:
        state = run.failed_state(device)
        words = (NO_ANSWER_WORDS if state == sd.NO_ANSWER
                 else STATUS[device].get(state) or NO_ANSWER_WORDS)
    elif phase == sd.WAITING and run.failure is not None and not run.running:
        words = LEFT_WORDS
    elif phase == sd.HOLDING:
        doing = STATUS[device].get(run.report(device))
        words = f'{HOLDING_WORDS} {doing}' if doing else HOLDING_WORDS
    elif phase == sd.SWITCHING:
        # The node's own words once it has started; before, or for a state
        # with no words (the arm's last ON), a plain one.
        words = STATUS[device].get(run.report(device)) or SWITCHING_WORDS
    else:
        words = PHASE_WORDS[phase]
    return f'{DEVICE_NAMES[device]}: {words}'


class ShutdownButton(QPushButton):

    def __init__(self, parent=None):
        super().__init__(SHUTDOWN_TEXT, parent)
        self.setObjectName('shutdownButton')

    def set_available(self, available) -> None:
        """Pressable, or not while a power node is busy: it would ignore us."""
        self.setEnabled(bool(available))
        self.setToolTip('' if available else SHUTDOWN_BUSY_TIP)


class ShutdownPage(QWidget):

    back_requested = pyqtSignal()
    close_requested = pyqtSignal()
    force_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        # The splash's look: the same full-window page, a different message.
        self.setObjectName('splash')

        title = QLabel(TITLE)
        title.setObjectName('splashTitle')
        title.setAlignment(Qt.AlignCenter)

        rule = QFrame()
        rule.setObjectName('splashRule')
        rule.setFrameShape(QFrame.HLine)

        self.headline = QLabel(RUNNING_HEADLINE)
        self.headline.setObjectName('splashHeadline')
        self.headline.setAlignment(Qt.AlignCenter)

        self.lines = {}
        for device in sd.ORDER:
            line = QLabel('')
            line.setObjectName('shutdownLine')
            line.setAlignment(Qt.AlignCenter)
            line.setWordWrap(True)
            self.lines[device] = line

        self.message = QLabel(CLOSING_LINE)
        self.message.setObjectName('splashMessage')
        self.message.setAlignment(Qt.AlignCenter)
        self.message.setWordWrap(True)

        self.back_button = QPushButton(BACK_TEXT)
        self.back_button.setObjectName('shutdownChoice')
        self.back_button.clicked.connect(self.back_requested)
        self.force_button = QPushButton(FORCE_TEXT)
        self.force_button.setObjectName('shutdownChoice')
        self.force_button.clicked.connect(self.force_requested)
        self.close_button = QPushButton(CLOSE_TEXT)
        self.close_button.setObjectName('shutdownChoice')
        self.close_button.clicked.connect(self.close_requested)
        choices = QHBoxLayout()
        choices.addStretch(1)
        choices.addWidget(self.back_button)
        choices.addSpacing(16)
        choices.addWidget(self.force_button)
        choices.addSpacing(16)
        choices.addWidget(self.close_button)
        choices.addStretch(1)

        layout = QVBoxLayout(self)
        layout.addStretch(1)
        layout.addWidget(title)
        layout.addSpacing(20)
        layout.addWidget(rule)
        layout.addSpacing(20)
        layout.addWidget(self.headline)
        layout.addSpacing(16)
        for device in sd.ORDER:
            layout.addWidget(self.lines[device])
        layout.addSpacing(12)
        layout.addWidget(self.message)
        layout.addSpacing(16)
        layout.addLayout(choices)
        layout.addStretch(1)

        self._show_choices(back=False, force=False, close=False)

    def draw(self, run) -> None:
        failed = run.failure is not None and not run.running
        self.headline.setText(FAILED_HEADLINE if failed
                              else DONE_HEADLINE if run.finished
                              else RUNNING_HEADLINE)
        for device, line in self.lines.items():
            text = device_line(run, device)
            line.setText(text)
            line.setVisible(bool(text))
        if failed:
            self.message.setText(FORCED_FAILED_MESSAGE if run.forced else FAILED_MESSAGE)
        else:
            self.message.setText(FORCED_LINE if run.forced else CLOSING_LINE)
        running = run.running
        self._show_choices(back=failed,
                           force=(running or failed) and not run.forced,
                           close=failed or (running and run.forced))

    def _show_choices(self, back, force, close) -> None:
        self.back_button.setVisible(back)
        self.force_button.setVisible(force)
        self.close_button.setVisible(close)
