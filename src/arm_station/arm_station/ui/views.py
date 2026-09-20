"""The two top-level views.

P0 ships their layout skeleton with placeholder panels; later phases fill the
panels in. Neither view knows anything about the window containing it, which is
what lets the same widgets serve both the two-monitor and one-monitor layouts.
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QFrame, QLabel, QSplitter, QVBoxLayout, QWidget

from arm_station.ui.log_strip import LogStrip
from arm_station.ui.mission_panel import MissionPanel


def placeholder_panel(title: str, note: str) -> QFrame:
    frame = QFrame()
    frame.setObjectName('panel')

    heading = QLabel(title)
    heading.setObjectName('panelTitle')

    body = QLabel(note)
    body.setObjectName('panelPlaceholder')
    body.setAlignment(Qt.AlignCenter)

    layout = QVBoxLayout(frame)
    layout.setContentsMargins(8, 4, 8, 8)
    layout.addWidget(heading)
    layout.addWidget(body, 1)
    return frame


class CamerasView(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('camerasView')

        self.main_grid = placeholder_panel('CAMERA VIEWS', 'Four-up grid arrives in P4.')
        self.thumbnail_strip = placeholder_panel('STANDBY FEEDS', 'Thumbnail strip arrives in P4.')
        self.thumbnail_strip.setMaximumHeight(140)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        layout.addWidget(self.main_grid, 1)
        layout.addWidget(self.thumbnail_strip)


class OpsView(QWidget):

    def __init__(self, arm_view_side='left', mission_store=None, parent=None):
        super().__init__(parent)
        self.setObjectName('opsView')
        self.arm_view_side = arm_view_side

        # Stays a placeholder until D-012 is revisited: the RViz embed was
        # pulled out of P1 because the Pi's Wayland session cannot reparent it.
        self.arm_panel = placeholder_panel('ARM VIEW', 'Arm view is parked - see D-012.')
        # P2. Takes the store rather than opening one itself, so a test can
        # hand it a tmp_path and station_app can decide what happens when the
        # real data directory is unusable.
        self.mission_panel = MissionPanel(mission_store)
        self.log_panel = LogStrip()

        self.split = QSplitter(Qt.Horizontal)
        if arm_view_side == 'left':
            self.split.addWidget(self.arm_panel)
            self.split.addWidget(self.mission_panel)
        else:
            self.split.addWidget(self.mission_panel)
            self.split.addWidget(self.arm_panel)
        self.split.setSizes([500, 500])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        layout.addWidget(self.split, 1)
        layout.addWidget(self.log_panel)

    def apply_findings(self, findings) -> None:
        self.log_panel.apply_findings(findings)
