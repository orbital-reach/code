"""The mission pane's first page: the ORBITAL REACH logo, and the way in.

The station opens on it, and BACK on the mission list returns to it, so a
teacher can put it up again between groups. It decides nothing: CHOOSE A
MISSION only says it was pressed, and `MissionPanel` does the navigating.

**Called "welcome", never "home".** HOME is already the arm's home pose
(GO HOME in the ARM VIEW's ARM POSES), and a mission-pane button with that word on it
would read as one that moves the arm.

The logo is the operator's (2026-10-15), cut from their 1672 x 940 picture
to x 251-1402, y 114-807 - the artwork with a little sky round it - and its
edges faded to transparent over 60 px at the sides and 20 px top and bottom,
so its black sky melts into the page rather than ending in a hard line. A
new logo needs no code change: replace the PNG. A missing one draws the
name as text instead, as a missing mission picture does.
"""

from pathlib import Path

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QPushButton, QVBoxLayout

from arm_station.ui.pictures import PictureLabel

LOGO_PATH = (Path(__file__).resolve().parent.parent
             / 'resources' / 'branding' / 'orbital_reach_logo.png')

WELCOME_TITLE = 'WELCOME'
LOGO_TEXT = 'ORBITAL REACH'
CHOOSE_TEXT = 'CHOOSE A MISSION'


class WelcomePage(QFrame):
    """The logo, as large as the pane allows, with one button under it."""

    choose_requested = pyqtSignal()

    def __init__(self, logo=LOGO_PATH, parent=None):
        super().__init__(parent)
        self.setObjectName('welcomePage')

        self.logo = PictureLabel(LOGO_TEXT)
        self.logo.setObjectName('welcomeLogo')
        self.logo.set_path(logo)

        self.choose_button = QPushButton(CHOOSE_TEXT)
        self.choose_button.setObjectName('welcomeChooseButton')
        self.choose_button.clicked.connect(self.choose_requested)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(self.choose_button)
        button_row.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 16)
        layout.setSpacing(12)
        layout.addWidget(self.logo, 1)
        layout.addLayout(button_row)
