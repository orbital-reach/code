"""The two top-level views.

P0 ships their layout skeleton with placeholder panels; later phases fill the
panels in. Neither view knows anything about the window containing it, which is
what lets the same widgets serve both the two-monitor and one-monitor layouts.
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QFrame, QLabel, QSplitter, QVBoxLayout, QWidget

from arm_station.ui.camera_view import CamerasPanel
from arm_station.ui.control_panel import ControlPanel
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

    def __init__(self, cameras=(), parent=None):
        super().__init__(parent)
        self.setObjectName('camerasView')

        # P4. The panel owns both the grid and the strip, because a tile
        # moves between them and splitting that across two widgets would put
        # the ownership question in the window.
        self.panel = CamerasPanel(cameras)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.panel, 1)

    def set_frame(self, camera_id, image) -> None:
        self.panel.set_frame(camera_id, image)

    def apply_liveness(self, liveness) -> None:
        self.panel.apply_liveness(liveness)


class OpsView(QWidget):

    def __init__(self, arm_view_side='left', mission_store=None,
                 contract=None, scheme=None, parent=None):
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
        # P3. Added as its own row rather than taking the ARM VIEW slot: that
        # panel is parked by D-012, not abandoned, and the embed is meant to
        # come back into it.
        self.control_panel = ControlPanel(contract, scheme)
        self.log_panel = LogStrip()

        self.split = QSplitter(Qt.Horizontal)
        if arm_view_side == 'left':
            self.split.addWidget(self.arm_panel)
            self.split.addWidget(self.mission_panel)
        else:
            self.split.addWidget(self.mission_panel)
            self.split.addWidget(self.arm_panel)
        self.split.setSizes([500, 500])

        # A splitter rather than fixed heights so an operator can decide how
        # much of the screen the controls get. The views are the same widgets
        # in either window layout, so this cannot be a window-level choice.
        self.rows = QSplitter(Qt.Vertical)
        self.rows.addWidget(self.split)
        self.rows.addWidget(self.control_panel)
        self.rows.setSizes([330, 350])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        layout.addWidget(self.rows, 1)
        layout.addWidget(self.log_panel)

    def apply_findings(self, findings) -> None:
        self.log_panel.apply_findings(findings)
