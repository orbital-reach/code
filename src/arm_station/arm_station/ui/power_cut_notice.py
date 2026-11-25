"""THE POWER WAS CUT: the notice across the top of both windows (D-080).

Above each window's pages, so it shows over the splash and the SHUT DOWN
page as well as the views: while the arm's stack is swapped the splash
comes up, and a notice inside the views would go with them. Not modal,
and it never closes itself: it shows while power/restart.py says so, and
draws what it says. RESTART EVERYTHING and NOT NOW only ask; the shell
decides.
"""

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                             QVBoxLayout)

from arm_station.power import restart as rs


class PowerCutNotice(QFrame):

    restart_requested = pyqtSignal()
    dismiss_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('powerCutNotice')

        self.title = QLabel(rs.TITLE)
        self.title.setObjectName('powerCutTitle')
        self.text = QLabel()
        self.text.setObjectName('powerCutText')
        self.text.setWordWrap(True)

        self.restart_button = QPushButton(rs.RESTART_TEXT)
        self.restart_button.setObjectName('powerCutRestart')
        self.restart_button.clicked.connect(self.restart_requested.emit)
        self.not_now_button = QPushButton(rs.NOT_NOW_TEXT)
        self.not_now_button.setObjectName('powerCutDismiss')
        self.not_now_button.clicked.connect(self.dismiss_requested.emit)

        words = QVBoxLayout()
        words.setSpacing(6)
        words.addWidget(self.title)
        words.addWidget(self.text)
        buttons = QVBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.restart_button)
        buttons.addWidget(self.not_now_button)
        buttons.addStretch(1)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(16)
        layout.addLayout(words, 1)
        layout.addLayout(buttons, 0)
        self.setVisible(False)

    def draw(self, model, askable) -> None:
        """Show what `model` (a RestartModel) says; `askable` is the devices
        the station can ask."""
        self.setVisible(model.visible)
        if not model.visible:
            return
        self.text.setText(model.text(askable))
        self.restart_button.setEnabled(model.can_restart(askable))
